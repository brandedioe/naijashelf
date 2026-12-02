"""Image tools — resolve, download, resize and convert product images.

The original bot only accepted local files under 2 MB and failed otherwise.
NaijaShelf accepts local paths AND remote URLs, and fixes oversized images
automatically (resize + compress, convert to WebP when it helps).
"""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

import requests
from PIL import Image

MAX_IMAGE_MB = 2.0
MAX_DIMENSION = 1600          # longest side, px
MAX_DOWNLOAD_MB = 10
DOWNLOAD_TIMEOUT = 30


def cache_dir(base: Path | str = ".") -> Path:
    """Where processed/downloaded images live (git-ignored)."""
    d = Path(base) / ".naijashelf-cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_url(value: str) -> bool:
    return value.startswith(("http://", "https://"))


def download_image(url: str, dest_dir: Path | str) -> Path:
    """Download an image URL to the cache dir. Returns the local path."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = hashlib.md5(url.encode()).hexdigest()[:12]
    suffix = Path(url.split("?")[0]).suffix.lower() or ".jpg"
    if suffix not in (".jpg", ".jpeg", ".png", ".webp"):
        suffix = ".jpg"
    dest = dest_dir / f"{name}{suffix}"
    if dest.exists():
        return dest
    resp = requests.get(url, timeout=DOWNLOAD_TIMEOUT, stream=True,
                        headers={"User-Agent": "NaijaShelf/0.1"})
    resp.raise_for_status()
    size = 0
    with open(dest, "wb") as f:
        for chunk in resp.iter_content(65536):
            size += len(chunk)
            if size > MAX_DOWNLOAD_MB * 1024 * 1024:
                dest.unlink(missing_ok=True)
                raise ValueError(f"image too large to download (over {MAX_DOWNLOAD_MB} MB): {url}")
            f.write(chunk)
    return dest


def process_image(path: str | Path, dest_dir: Path | str,
                  max_mb: float = MAX_IMAGE_MB,
                  max_dimension: int = MAX_DIMENSION) -> tuple[Path, str]:
    """Make an image store-ready. Returns (path_to_use, note).

    - Small enough already: returned unchanged.
    - Too big or too large in pixels: resized and re-saved (WebP when the
      result is smaller, otherwise JPEG/PNG in the original format).
    """
    src = Path(path)
    size_mb = src.stat().st_size / (1024 * 1024)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    with Image.open(src) as img:
        needs_resize = max(img.size) > max_dimension
        if size_mb <= max_mb and not needs_resize:
            return src, "ok"
        img = img.convert("RGB") if img.mode in ("RGBA", "P") else img
        if needs_resize:
            img.thumbnail((max_dimension, max_dimension), Image.LANCZOS)
        # Try WebP first (usually smallest), fall back to JPEG.
        webp_path = dest_dir / (src.stem + ".webp")
        img.save(webp_path, "WEBP", quality=85)
        if webp_path.stat().st_size / (1024 * 1024) <= max_mb:
            return webp_path, f"converted to WebP ({size_mb:.1f} MB -> " \
                              f"{webp_path.stat().st_size / (1024 * 1024):.1f} MB)"
        jpeg_path = dest_dir / (src.stem + ".jpg")
        img.save(jpeg_path, "JPEG", quality=80, optimize=True)
        return jpeg_path, f"resized/compressed ({size_mb:.1f} MB -> " \
                          f"{jpeg_path.stat().st_size / (1024 * 1024):.1f} MB)"


def resolve_image(ref: str, csv_dir: Path | str, dest_dir: Path | str) -> tuple[Path, str]:
    """Resolve one image reference (local path or URL) to a store-ready file.

    Returns (local_path, note). Local paths are resolved relative to the
    CSV's folder, as in the original bot.
    """
    dest_dir = Path(dest_dir)
    if is_url(ref):
        local = download_image(ref, dest_dir)
        return process_image(local, dest_dir)
    path = Path(ref)
    if not path.is_absolute():
        path = Path(csv_dir) / path
    if not path.exists():
        raise FileNotFoundError(f"image not found: {ref}")
    return process_image(path, dest_dir)


def image_bytes(path: str | Path) -> bytes:
    return Path(path).read_bytes()
