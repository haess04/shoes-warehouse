"""Photos sent from a phone (or any browser) straight into a shoe's photo folder.

Each upload is written to a temporary file in the shoe folder, checked with
Pillow, and published under a new date-based name that never replaces an
existing file. Linking and WebP compression are then done by the ordinary
synchronization, exactly as for photos copied into the folder by hand.
"""

from datetime import datetime
import os
from pathlib import Path
import tempfile
import time

from PIL import Image, UnidentifiedImageError

MAX_FILES = 30
MAX_FILE_BYTES = 40 * 1024 * 1024
# The whole request: more than MAX_FILES full-size phone photos never fit anyway.
MAX_REQUEST_BYTES = 300 * 1024 * 1024
TEMP_PREFIX = ".upload-"
STALE_SECONDS = 3600
FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
CHUNK = 1024 * 1024


class UploadError(ValueError):
    """A message for the owner: nothing from this upload was kept."""


def _clean_stale(folder: Path):
    """Temporary files of an upload that was cut off long ago."""
    for leftover in folder.glob(f"{TEMP_PREFIX}*.tmp"):
        try:
            if time.time() - leftover.stat().st_mtime > STALE_SECONDS:
                leftover.unlink()
        except OSError:
            pass


def _receive(storage, folder: Path) -> Path:
    descriptor, name = tempfile.mkstemp(dir=folder, prefix=TEMP_PREFIX, suffix=".tmp")
    path = Path(name)
    try:
        written = 0
        with os.fdopen(descriptor, "wb") as target:
            while chunk := storage.stream.read(CHUNK):
                written += len(chunk)
                if written > MAX_FILE_BYTES:
                    raise UploadError(f"Plik {storage.filename or 'bez nazwy'} jest większy niż "
                                      f"{MAX_FILE_BYTES // (1024 * 1024)} MB.")
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        if not written:
            raise UploadError("Wybrany plik jest pusty.")
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _image_suffix(path: Path, original_name: str) -> str:
    try:
        with Image.open(path) as image:
            found = image.format
            image.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise UploadError(f"Plik {original_name or 'bez nazwy'} nie jest zdjęciem JPG, PNG ani WebP "
                          "albo jest uszkodzony.") from None
    if found not in FORMATS:
        raise UploadError(f"Plik {original_name or 'bez nazwy'} ma format {found}. Aplikacja przyjmuje "
                          "JPG, PNG i WebP — ustaw w aparacie telefonu zapis w formacie JPG.")
    return FORMATS[found]


def _publish(temporary: Path, folder: Path, stem: str, suffix: str) -> Path:
    """Give the checked file its final name; an existing file is never replaced."""
    counter = 1
    while True:
        target = folder / (f"{stem}{suffix}" if counter == 1 else f"{stem}_{counter}{suffix}")
        try:
            os.link(temporary, target)
        except FileExistsError:
            counter += 1
            continue
        except OSError:
            # A file system without hard links: rename, but only to a free name.
            if target.exists():
                counter += 1
                continue
            os.rename(temporary, target)
            return target
        temporary.unlink()
        return target


def save_uploads(files, folder: Path) -> list[Path]:
    """Save every uploaded photo into folder, or none of them."""
    files = [f for f in files if f and (f.filename or f.content_length)]
    if not files:
        raise UploadError("Wybierz co najmniej jedno zdjęcie.")
    if len(files) > MAX_FILES:
        raise UploadError(f"Naraz możesz wysłać najwyżej {MAX_FILES} zdjęć.")
    folder.mkdir(parents=True, exist_ok=True)
    _clean_stale(folder)
    received = []  # (temporary file, suffix), all checked before any is published
    try:
        for storage in files:
            path = _receive(storage, folder)
            try:
                received.append((path, _image_suffix(path, storage.filename or "")))
            except BaseException:
                path.unlink(missing_ok=True)
                raise
        # Phone camera style names keep the gallery in the order photos were taken.
        stem = datetime.now().strftime("%Y%m%d_%H%M%S")
        return [_publish(path, folder, stem, suffix) for path, suffix in received]
    finally:
        for path, _ in received:
            path.unlink(missing_ok=True)  # already gone once published
