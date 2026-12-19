"""Automatic, verified and rotated copies of inventory.db.

Copies use the SQLite online backup API, so they are consistent while the
application runs. Rotation only ever deletes files whose names this module
created; nothing else in the backup folder is touched.
"""

import configparser
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import time

from flask import request


SETTINGS_FILE = "magazynier.ini"  # local, git-ignored, next to inventory.db
REASONS = ("startup", "auto", "pre-delete")
NAME = re.compile(r"^inventory-(\d{8}-\d{6})(?:-(\d+))?-(startup|auto|pre-delete)\.db$")
KEEP_RECENT = 10          # newest copies of any kind
KEEP_DAILY_DAYS = 14      # newest copy of each day
KEEP_MONTHLY = 12         # newest copy of each month
KEEP_PRE_DELETE_DAYS = 90 # copies made right before deleting a pallet
AUTH_COPY = "auth-latest.sqlite3"  # one rolling copy of the account database


class BackupError(RuntimeError):
    pass


@dataclass(frozen=True)
class Entry:
    path: Path
    created: datetime
    reason: str


def entries(directory: Path) -> list[Entry]:
    """Backups created by this module, newest first."""
    found = []
    try:
        names = os.listdir(directory)
    except OSError:
        return []  # missing, unplugged or not a folder: reported when a copy is attempted
    for name in names:
        match = NAME.fullmatch(name)
        if match:
            created = datetime.strptime(match.group(1), "%Y%m%d-%H%M%S")
            found.append(Entry(directory / name, created, match.group(3)))
    return sorted(found, key=lambda e: (e.created, e.path.name), reverse=True)


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(1024 * 1024):
            sha.update(chunk)
    return sha.hexdigest()


def prune(directory: Path, now: datetime | None = None) -> list[Path]:
    """Keep recent, daily, monthly and pre-delete copies; delete the rest."""
    now = now or datetime.now()
    found = entries(directory)
    keep = set(found[:KEEP_RECENT])
    days, months = set(), set()
    for entry in found:  # newest first: the first seen per day/month is kept
        if (now.date() - entry.created.date()).days <= KEEP_DAILY_DAYS and entry.created.date() not in days:
            days.add(entry.created.date())
            keep.add(entry)
        month = (entry.created.year, entry.created.month)
        if month not in months and len(months) < KEEP_MONTHLY:
            months.add(month)
            keep.add(entry)
        if entry.reason == "pre-delete" and now - entry.created <= timedelta(days=KEEP_PRE_DELETE_DAYS):
            keep.add(entry)
    removed = []
    for entry in found:
        if entry not in keep:
            try:
                entry.path.unlink()
                removed.append(entry.path)
            except OSError:
                pass  # e.g. a sync client holds the file; try again next time
    return removed


def _new_name(directory: Path, reason: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = directory / f"inventory-{stamp}-{reason}.db"
    counter = 2
    while candidate.exists():
        candidate = directory / f"inventory-{stamp}-{counter}-{reason}.db"
        counter += 1
    return candidate


def _online_copy(source: Path, directory: Path, prefix: str) -> Path:
    """A consistent, verified and flushed copy of a live SQLite file, as a temporary file."""
    descriptor, temporary = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=directory)
    os.close(descriptor)
    temporary = Path(temporary)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=30)) as src, \
                closing(sqlite3.connect(temporary)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise BackupError("Kopia nie przeszła kontroli integralności bazy.")
        with open(temporary, "rb+") as stream:
            os.fsync(stream.fileno())
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def _copy_auth(app, directory: Path):
    """Refresh the single copy of the password and sessions database."""
    source = app.config["AUTH_DATABASE_PATH"]
    if source.exists():
        temporary = _online_copy(source, directory, ".auth-")
        try:
            os.replace(temporary, directory / AUTH_COPY)
        finally:
            temporary.unlink(missing_ok=True)


def create_backup(app, reason: str) -> Path | None:
    """Copy, verify and publish one backup. Raises BackupError on any failure."""
    if reason not in REASONS:
        raise ValueError(reason)
    state = app.extensions["inventory_backup"]
    directory = app.config["BACKUP_DIR"]
    source = app.config["DATABASE_PATH"]
    if not source.exists():
        return None  # A new installation: nothing to copy yet.
    with state["lock"]:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            temporary = _online_copy(source, directory, ".inventory-")
            try:
                newest = entries(directory)
                # Routine copies of an unchanged database add nothing new.
                if reason in {"startup", "auto"} and newest and digest(newest[0].path) == digest(temporary):
                    target = newest[0].path
                else:
                    target = _new_name(directory, reason)
                    os.rename(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
            _copy_auth(app, directory)
            prune(directory)
        except BackupError as exc:
            state["last_error"] = str(exc)
            raise
        except (OSError, sqlite3.Error) as exc:
            state["last_error"] = f"{type(exc).__name__}: {exc}"
            raise BackupError("Nie udało się zapisać kopii zapasowej bazy.") from exc
        state.update(last_success=time.time(), last_error=None)
        return target


def backup_due(app) -> bool:
    last = app.extensions["inventory_backup"]["last_success"]
    return last is None or time.time() - last >= app.config["BACKUP_INTERVAL_SECONDS"]


def background_backup(app, reason: str):
    if reason == "auto" and not backup_due(app):
        return  # another request already made this interval's copy
    try:
        create_backup(app, reason)
    except BackupError:
        app.logger.exception("Automatic backup failed")


def backup_status(app) -> dict:
    state = app.extensions["inventory_backup"]
    found = entries(app.config["BACKUP_DIR"])
    size = 0
    for entry in found:
        try:
            size += entry.path.stat().st_size
        except OSError:
            pass
    return {
        "enabled": app.config["BACKUP_ENABLED"],
        "directory": str(app.config["BACKUP_DIR"]),
        "interval_hours": app.config["BACKUP_INTERVAL_SECONDS"] / 3600,
        "count": len(found),
        "newest": found[0] if found else None,
        "bytes": size,
        "last_error": state["last_error"],
    }


def local_setting(app, section: str, option: str) -> str:
    """One value from the local magazynier.ini next to inventory.db; empty when unset."""
    settings = app.config["DATA_ROOT"] / SETTINGS_FILE
    if not settings.is_file():
        return ""
    parser = configparser.ConfigParser(interpolation=None)  # keep Windows paths literal
    try:
        parser.read(settings, encoding="utf-8-sig")  # Notepad may add a BOM
    except (configparser.Error, UnicodeDecodeError) as exc:
        # Fail loudly: silently using another folder would hide the mistake.
        raise ValueError(f"Niepoprawny plik {SETTINGS_FILE}: {exc}") from exc
    return parser.get(section, option, fallback="").strip()


def configured_folder(app) -> str:
    """Application config, then environment, then the local settings file, then backups/."""
    if app.config.get("BACKUP_DIR"):
        return str(app.config["BACKUP_DIR"])
    if os.environ.get("MAGAZYNIER_BACKUP_DIR"):
        return os.environ["MAGAZYNIER_BACKUP_DIR"]
    return local_setting(app, "backup", "folder") or "backups"


def init_backups(app):
    """Back up at start, then after writes once the interval has passed."""
    app.config.setdefault("BACKUP_ENABLED", not app.testing)
    app.config.setdefault("BACKUP_INTERVAL_SECONDS", 60 * 60)
    directory = Path(configured_folder(app)).expanduser()
    if not directory.is_absolute():
        directory = app.config["DATA_ROOT"] / directory
    app.config["BACKUP_DIR"] = directory
    newest = entries(directory)
    app.extensions["inventory_backup"] = {
        "lock": threading.Lock(),
        "last_success": newest[0].created.timestamp() if newest else None,
        "last_error": None,
    }
    if app.config["BACKUP_ENABLED"]:
        background_backup(app, "startup")

    @app.after_request
    def schedule_backup(response):
        # Data only changes through successful POSTs; copy after the response is sent.
        if (app.config["BACKUP_ENABLED"] and request.method == "POST"
                and response.status_code < 400 and backup_due(app)):
            response.call_on_close(lambda: background_backup(app, "auto"))
        return response
