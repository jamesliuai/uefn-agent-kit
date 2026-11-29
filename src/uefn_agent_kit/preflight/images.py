"""Reads the size and transparency of PNG and JPEG files from their headers (no image library needed)."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# JPEG start-of-frame markers: they carry the image size.
_SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


@dataclass
class ImageInfo:
    path: Path
    format: str  # "PNG" or "JPEG"
    width: int
    height: int
    has_alpha: bool  # an alpha channel or a transparency chunk (PNG only)
    bytes: int


class ImageError(ValueError):
    pass


def read_image_info(path: Path) -> ImageInfo:
    data = Path(path).read_bytes()
    if data.startswith(PNG_SIGNATURE):
        return _png(path, data)
    if data[:2] == b"\xff\xd8":
        return _jpeg(path, data)
    raise ImageError("not a PNG or JPEG file")


def _png(path: Path, data: bytes) -> ImageInfo:
    if len(data) < 33 or data[12:16] != b"IHDR":
        raise ImageError("PNG without an IHDR header")
    width, height = struct.unpack(">II", data[16:24])
    color_type = data[25]
    has_alpha = color_type in (4, 6)
    pos = 8
    while not has_alpha and pos + 8 <= len(data):  # a tRNS chunk gives palette or grey/RGB images transparency
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        if kind == b"tRNS":
            has_alpha = True
        if kind == b"IDAT" or kind == b"IEND":
            break
        pos += 12 + length
    return ImageInfo(Path(path), "PNG", width, height, has_alpha, len(data))


def _jpeg(path: Path, data: bytes) -> ImageInfo:
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        if marker == 0xFF:
            pos += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if marker in _SOF_MARKERS and pos + 9 <= len(data):
            height, width = struct.unpack(">HH", data[pos + 5:pos + 9])
            return ImageInfo(Path(path), "JPEG", width, height, False, len(data))
        if marker == 0xDA:  # start of scan: no frame header before it
            break
        pos += 2 + length
    raise ImageError("JPEG without a frame header")
