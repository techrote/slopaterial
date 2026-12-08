"""Lossless GIMP v1 pattern encoding and strict inspection.

The original Pack 02 patterns all store RGBA pixels.  Encoding preserves that
format, including the UTF-8 display name, so their historical SHA-256 values
remain reproducible.  Pillow is imported only when encoding a source image.
"""
from __future__ import annotations

from pathlib import Path
import struct


class PatternError(ValueError):
    """A source image or pattern cannot be encoded or inspected safely."""


def build_pat(tile: Path, display_name: str) -> bytes:
    """Encode *tile* as the exact RGBA GIMP v1 pattern used by Pack 02.

    This does not certify a source image or write any output.  Callers exporting
    catalogued assets must check both the PNG and expected PAT hashes.
    """
    if not isinstance(display_name, str) or not display_name.strip():
        raise PatternError("PAT display name must be non-empty text")
    if "\0" in display_name:
        raise PatternError("PAT display name must not contain a NUL character")
    try:
        title = display_name.encode("utf-8") + b"\0"
    except UnicodeEncodeError as exc:
        raise PatternError("PAT display name must be valid UTF-8 text") from exc
    if len(title) > 65536:
        raise PatternError("PAT display name exceeds 65535 UTF-8 bytes")

    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(tile) as image:
            if image.width < 1 or image.height < 1:
                raise PatternError("PAT dimensions must be positive")
            rgba = image.convert("RGBA")
            try:
                header = struct.pack(">5I", 24 + len(title), 1, rgba.width, rgba.height, 4)
                return header + b"GPAT" + title + rgba.tobytes()
            finally:
                rgba.close()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise PatternError(f"Cannot read pattern source {tile}: {exc}") from exc


def parse_pat(data: bytes) -> dict:
    """Validate a GIMP v1 pattern and return its header and raw pixel payload.

    Exact length checks reject truncated files and trailing bytes.  No image
    decoding library is needed to inspect an exported pattern.
    """
    if not isinstance(data, bytes):
        raise PatternError("PAT data must be bytes")
    if len(data) < 25:
        raise PatternError("PAT file is shorter than its minimum header")
    header_size, version, width, height, channels = struct.unpack(">5I", data[:20])
    if data[20:24] != b"GPAT":
        raise PatternError("PAT magic must be GPAT")
    if version != 1:
        raise PatternError(f"Unsupported PAT version: {version}")
    if not 25 <= header_size <= min(len(data), 65560):
        raise PatternError("PAT header size is invalid")
    if width < 1 or height < 1:
        raise PatternError("PAT dimensions must be positive")
    if channels not in (1, 2, 3, 4):
        raise PatternError("PAT channel count must be between 1 and 4")
    title = data[24:header_size]
    if not title.endswith(b"\0") or b"\0" in title[:-1]:
        raise PatternError("PAT display name must have one terminal NUL")
    try:
        name = title[:-1].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PatternError("PAT display name is not UTF-8") from exc
    if not name.strip():
        raise PatternError("PAT display name must not be empty")
    expected_size = header_size + width * height * channels
    if len(data) != expected_size:
        raise PatternError(f"PAT payload length is {len(data) - header_size}, expected {expected_size - header_size}")
    return {
        "header_size": header_size,
        "version": version,
        "width": width,
        "height": height,
        "channels": channels,
        "display_name": name,
        "pixels": data[header_size:],
    }
