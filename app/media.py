"""Confine media access to images, including explicitly registered legacy files."""

import hashlib
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import tempfile
import warnings

from flask import current_app, url_for
from PIL import Image, ImageOps

from app.database import get_session
from app.models import Pallet, Shoe, ShoePhoto


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
# Small previews for lists and galleries; the lightbox always shows the original.
# "short" fits the shorter edge (cropped square thumbnails), "long" the longer one.
THUMB_SIZES = {"s": ("short", 240), "m": ("long", 960)}
THUMB_VERSION = 1
THUMB_MAX_PIXELS = 40_000_000


def safe_media_path(rel_path):
    try:
        normalized = rel_path.replace("\\", "/")
        path = PurePosixPath(normalized)
        if (not normalized or "\x00" in normalized or path.is_absolute()
                or PureWindowsPath(normalized).drive
                or any(part in {"..", ".", ""} for part in normalized.split("/"))
                or any(":" in part for part in path.parts)
                or path.suffix.lower() not in IMAGE_EXTENSIONS):
            return None
        root = current_app.config["DATA_ROOT"].resolve()
        target = (root / normalized).resolve()
        photos = current_app.config["PHOTOS_ROOT"].resolve()
        if not target.is_relative_to(root) or not target.is_file():
            return None
        if photos != root and photos.is_relative_to(root) and target.is_relative_to(photos):
            return target
        # Legacy support only for a registered image in its actual pallet/shoe folder.
        if len(path.parts) == 3:
            with get_session() as session:
                row = (session.query(ShoePhoto.id).join(Shoe).join(Pallet)
                       .filter(ShoePhoto.file_path == normalized,
                               Pallet.code == path.parts[0], Shoe.internal_id == path.parts[1]).first())
                legacy = (root / path.parts[0] / path.parts[1]).resolve()
                if (row and legacy == root / path.parts[0] / path.parts[1]
                        and target.is_relative_to(legacy)):
                    return target
    except (OSError, ValueError, RuntimeError):
        return None
    return None


def media_version(rel_path):
    """Changes whenever the file is replaced, so a versioned URL can be cached for long."""
    try:
        stat = (current_app.config["DATA_ROOT"] / rel_path.replace("\\", "/")).stat()
    except (OSError, ValueError):
        return None
    return f"{stat.st_mtime_ns:x}-{stat.st_size:x}"


def media_url(rel_path, size=None):
    """Template helper: originals stay unversioned, thumbnails carry their file version."""
    if size is None:
        return url_for("inventory.media_file", rel_path=rel_path)
    version = media_version(rel_path)
    return url_for("inventory.media_file", rel_path=rel_path, size=size, **({"v": version} if version else {}))


def _target_size(width, height, fit, edge):
    reference = min(width, height) if fit == "short" else max(width, height)
    if reference <= edge:
        return width, height  # never enlarge small files
    scale = edge / reference
    return max(1, round(width * scale)), max(1, round(height * scale))


def thumbnail_for(source: Path, size: str):
    """Return a cached WebP preview, creating it once; None means serve the original."""
    fit, edge = THUMB_SIZES[size]
    stat = source.stat()
    key = hashlib.sha256(
        f"{THUMB_VERSION}|{size}|{source}|{stat.st_mtime_ns}|{stat.st_size}".encode("utf-8")
    ).hexdigest()
    cached = current_app.config["THUMB_CACHE_ROOT"] / f"v{THUMB_VERSION}" / size / key[:2] / f"{key}.webp"
    if cached.is_file():
        return cached
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source) as image:
                if image.width * image.height > THUMB_MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
                    return None
                target = _target_size(image.width, image.height, fit, edge)
                if target == image.size and source.suffix.lower() == ".webp":
                    return None  # already small enough; a copy would not help
                image.draft("RGB", target)  # fast JPEG decoding at a reduced scale
                oriented = ImageOps.exif_transpose(image)
                transparent = oriented.mode in {"RGBA", "LA", "PA"} or "transparency" in oriented.info
                converted = oriented.convert("RGBA" if transparent else "RGB")
                preview = converted.resize(_target_size(converted.width, converted.height, fit, edge),
                                           Image.Resampling.LANCZOS)
        cached.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".thumb-", suffix=".tmp", dir=cached.parent)
        os.close(descriptor)
        try:
            preview.save(temporary, format="WEBP", quality=80, method=4)
            try:
                os.replace(temporary, cached)
            except OSError:
                if not cached.is_file():  # a parallel request may have published it first
                    raise
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return cached
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        current_app.logger.warning("Thumbnail unavailable, serving original image")
        return None
