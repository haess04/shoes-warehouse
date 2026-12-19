"""Compress new shoe photos to WebP while synchronizing, keeping each full original.

Enabled only when an originals folder outside the data root is configured:
PHOTO_ORIGINALS_DIR, MAGAZYNIER_ORIGINALS_DIR or [photos] originals in
magazynier.ini. For every JPEG/PNG in a shoe folder, in this order:

1. encode a WebP with the policy of the offline batches (tools/photo_migrate.py);
2. copy the original to the originals folder and verify the copy by SHA-256;
3. publish the WebP beside it under the batch naming scheme, never overwriting;
4. switch the database rows in the synchronization's own commit;
5. only then remove the full file from the shoe folder.

A failure at any step leaves the full file in place. A JPEG whose WebP twin
exists is never linked again, and the next synchronization finishes the job.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time

from flask import current_app
from PIL import Image

from app.backup import local_setting
from app.formatting import decimal_comma
from tools.photo_migrate import encode


SOURCE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
TWIN_MARK = ".m82-"  # as in the offline batches: <stem>.m82-<sha256 of the relative path>.webp
LOG_NAME = "kompresja.jsonl"
TEMP_PREFIX = ".kompresja-"
RESERVE = 1024**3  # free space kept on both disks
DEFAULT_SECONDS = 45  # per request; the rest waits for the next synchronization


class Unavailable(OSError):
    """The originals folder cannot take copies now; nothing is compressed."""


@dataclass(frozen=True)
class Converted:
    source: Path
    fingerprint: tuple
    old_path: str
    new_path: str
    old_bytes: int
    new_bytes: int


def twin_path(source: Path, rel_path: str) -> Path:
    key = hashlib.sha256(rel_path.encode("utf-8")).hexdigest()
    return source.with_name(source.stem + TWIN_MARK + key + ".webp")


def has_webp_twin(source: Path, rel_path: str) -> bool:
    """A full photo already replaced by its WebP; only its removal is unfinished."""
    return source.suffix.lower() in SOURCE_EXTENSIONS and twin_path(source, rel_path).is_file()


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(1024 * 1024):
            sha.update(chunk)
    return sha.hexdigest()


def _temporary(directory: Path) -> Path:
    descriptor, name = tempfile.mkstemp(prefix=TEMP_PREFIX, suffix=".tmp", dir=directory)
    os.close(descriptor)
    return Path(name)


def _publish(temporary: Path, target: Path):
    """Give a finished file its name; never replaces an existing file."""
    try:
        os.link(temporary, target)
    except FileExistsError:
        raise
    except OSError:  # a drive without hard links
        if target.exists():
            raise FileExistsError(target)
        os.rename(temporary, target)


def _reserve(directory: Path, size: int):
    if shutil.disk_usage(directory).free < RESERVE + size:
        raise Unavailable(f"za mało wolnego miejsca na dysku z folderem {directory}")


def _check_webp(path: Path):
    with Image.open(path) as image:
        image.load()
        if image.format != "WEBP" or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Unexpected file in place of a compressed photo")


def _megabytes(size: int) -> str:
    return decimal_comma(size / 1024**2)


class Compression:
    """The compression work of one request; the caller holds the application lock."""

    def __init__(self, app):
        self.root = app.config["DATA_ROOT"]
        self.directory = app.config["PHOTO_ORIGINALS_DIR"]
        self.deadline = time.monotonic() + app.config["PHOTO_COMPRESS_SECONDS"]
        self.decided = app.extensions["photo_compression"]["kept"]
        self.logger = app.logger
        self.converted: list[Converted] = []
        self.kept = self.pending = self.failed = self.not_removed = 0
        self.unavailable = None
        self.ready = False

    def compress_folder(self, folder: Path) -> dict[str, str]:
        """Compress the folder's full-size photos; returns {old path: WebP path} for the database."""
        for leftover in folder.glob(TEMP_PREFIX + "*.tmp"):
            leftover.unlink(missing_ok=True)  # from an interrupted run; nothing refers to it
        sources = sorted((p for p in folder.iterdir() if p.suffix.lower() in SOURCE_EXTENSIONS and p.is_file()),
                         key=lambda p: p.name.lower())
        renamed = {}
        for index, source in enumerate(sources):
            if self.unavailable or not self._prepare():
                break
            if time.monotonic() >= self.deadline:
                self.pending += sum(1 for p in sources[index:] if not self._known(p))
                break
            try:
                item = self._compress(source)
            except Unavailable as exc:
                self.unavailable = str(exc)
            except (OSError, ValueError, SyntaxError):
                self.logger.exception("Photo compression failed; the full file stays in place")
                if not self.directory.is_dir():
                    self.unavailable = f"folder oryginałów {self.directory} jest niedostępny"
                else:
                    self.failed += 1
            else:
                if item:
                    self.converted.append(item)
                    renamed[item.old_path] = item.new_path
        return renamed

    def remove_sources(self):
        """After the database commit: full files leave the shoe folders, their copies verified."""
        for item in self.converted:
            try:
                stat = item.source.stat()
                if (stat.st_size, stat.st_mtime_ns) != item.fingerprint:
                    raise ValueError("The photo changed after it was archived")
                item.source.unlink()
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                self.logger.exception("A compressed photo's full file stays until the next synchronization")
                self.not_removed += 1

    def summary(self) -> tuple[str, str]:
        """Message and flash category describing this request's compression."""
        parts, category = [], "success"
        if self.converted:
            before = sum(item.old_bytes for item in self.converted)
            after = sum(item.new_bytes for item in self.converted)
            parts.append(f"Skompresowano do WebP: {len(self.converted)} ({_megabytes(before)} MB → "
                         f"{_megabytes(after)} MB). Pełne wersje przeniesiono do {self.directory}.")
        if self.kept:
            parts.append(f"Bez kompresji, bo plik jest uszkodzony albo już mały: {self.kept}.")
        if self.pending:
            category = "info"
            parts.append(f"Do kompresji zostało: {self.pending} — uruchom synchronizację jeszcze raz.")
        if self.unavailable:
            category = "info"
            parts.append(f"Nie skompresowano nowych zdjęć: {self.unavailable}. Zostały w pełnej wersji; "
                         "gdy dysk będzie dostępny, uruchom synchronizację jeszcze raz.")
        if self.not_removed:
            category = "info"
            parts.append(f"Pełnych plików nie usunięto jeszcze z folderu: {self.not_removed}. "
                         "Zrobi to następna synchronizacja.")
        if self.failed:
            category = "error"
            parts.append(f"Nie udało się skompresować: {self.failed}. Te zdjęcia zostały w pełnej wersji.")
        return " ".join(parts), category

    def _prepare(self) -> bool:
        if not self.ready:
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                self.ready = self.directory.is_dir()
            except OSError:
                pass
            if not self.ready:
                self.unavailable = f"folder oryginałów {self.directory} jest niedostępny"
        return self.ready

    def _known(self, source: Path) -> bool:
        try:
            stat = source.stat()
        except OSError:
            return True  # gone meanwhile: nothing waits for compression
        return (source.relative_to(self.root).as_posix(), stat.st_size, stat.st_mtime_ns) in self.decided

    def _compress(self, source: Path) -> Converted | None:
        stat = source.stat()
        fingerprint = (stat.st_size, stat.st_mtime_ns)
        old_path = source.relative_to(self.root).as_posix()
        if (old_path, *fingerprint) in self.decided:
            return None  # kept as it is earlier, while this application was running
        target = twin_path(source, old_path)
        if target.exists():
            # An earlier synchronization stopped before removing the full file.
            _check_webp(target)
            archived, sha = self._archive(source, old_path, fingerprint)
        else:
            _reserve(source.parent, 0)
            temporary = _temporary(source.parent)
            try:
                decision, _ = encode(source, temporary)
                if decision != "convert":
                    self.decided[(old_path, *fingerprint)] = decision
                    self.kept += 1
                    return None
                archived, sha = self._archive(source, old_path, fingerprint)
                _publish(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        item = Converted(source, fingerprint, old_path, target.relative_to(self.root).as_posix(),
                         fingerprint[0], target.stat().st_size)
        self._log(item, archived, sha)
        return item

    def _archive(self, source: Path, old_path: str, fingerprint: tuple) -> tuple[Path, str]:
        """A verified copy of the full photo under the same relative path; never overwrites."""
        destination = self.directory.joinpath(*old_path.split("/"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        sha = _digest(source)
        candidate, counter = destination, 2
        while candidate.exists() and _digest(candidate) != sha:
            candidate = destination.with_name(f"{destination.stem}-{counter}{destination.suffix}")
            counter += 1
        if not candidate.exists():
            _reserve(destination.parent, fingerprint[0])
            temporary = _temporary(destination.parent)
            try:
                copied = hashlib.sha256()
                with open(source, "rb") as src, open(temporary, "wb") as dst:
                    while chunk := src.read(1024 * 1024):
                        dst.write(chunk)
                        copied.update(chunk)
                    dst.flush()
                    os.fsync(dst.fileno())
                if copied.hexdigest() != sha or _digest(temporary) != sha:
                    raise ValueError("The copied original failed verification")
                _publish(temporary, candidate)
            finally:
                temporary.unlink(missing_ok=True)
        if _digest(candidate) != sha:
            raise ValueError("The archived original failed verification")
        stat = source.stat()
        if (stat.st_size, stat.st_mtime_ns) != fingerprint:
            raise ValueError("The photo changed while it was being compressed")
        return candidate, sha

    def _log(self, item: Converted, archived: Path, sha: str):
        record = {"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "photo": item.old_path, "sha256": sha, "bytes": item.old_bytes,
                  "original": archived.relative_to(self.directory).as_posix(),
                  "webp": item.new_path, "webp_bytes": item.new_bytes}
        try:
            with open(self.directory / LOG_NAME, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            self.logger.warning("Could not append to the compression log; the original is archived")


@contextmanager
def photo_compression():
    """One request's compression, or None when no originals folder is configured."""
    app = current_app._get_current_object()
    if app.config["PHOTO_ORIGINALS_DIR"] is None:
        yield None
        return
    # One writer of shoe folders and the originals folder at a time.
    with app.extensions["photo_compression"]["lock"]:
        yield Compression(app)


def init_photo_compression(app):
    folder = (app.config.get("PHOTO_ORIGINALS_DIR") or os.environ.get("MAGAZYNIER_ORIGINALS_DIR")
              or local_setting(app, "photos", "originals"))
    directory = None
    if folder:
        directory = Path(folder).expanduser()
        if not directory.is_absolute():
            raise ValueError("Folder oryginałów zdjęć musi być pełną ścieżką, np. I:\\MAGAZYNIER_ORYGINALY.")
        directory = Path(os.path.abspath(directory))
        root = app.config["DATA_ROOT"]
        if directory.is_relative_to(root) or root.is_relative_to(directory):
            raise ValueError("Folder oryginałów zdjęć musi leżeć poza katalogiem danych Magazyniera.")
    app.config["PHOTO_ORIGINALS_DIR"] = directory
    app.config.setdefault("PHOTO_COMPRESS_SECONDS", DEFAULT_SECONDS)
    app.extensions["photo_compression"] = {"lock": threading.Lock(), "kept": {}}
