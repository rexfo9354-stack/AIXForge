"""资产文件校验：格式、大小与尺寸（不依赖 Pillow）。"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from assets.hashing import sha256_bytes
from observability.errors import AppError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
EXR_MAGIC = b"\x76\x2f\x31\x01"
_JPEG_SOF_MARKERS = {
    0xC0,
    0xC1,
    0xC2,
    0xC3,
    0xC5,
    0xC6,
    0xC7,
    0xC9,
    0xCA,
    0xCB,
    0xCD,
    0xCE,
    0xCF,
}
SUPPORTED_FORMATS = (
    "PNG",
    "JPEG",
    "EXR",
    "GLB",
    "MP4",
    "WEBM",
    "MOV",
    "MKV",
    "MP3",
    "WAV",
    "FLAC",
    "OGG",
    "M4A",
    "AAC",
)
_DIMENSIONLESS_FORMATS = {
    "GLB",
    "MP4",
    "WEBM",
    "MOV",
    "MKV",
    "MP3",
    "WAV",
    "FLAC",
    "OGG",
    "M4A",
    "AAC",
}


class AssetValidationError(AppError):
    """资产校验失败。"""


def detect_format(data: bytes) -> str:
    if data.startswith(PNG_SIGNATURE):
        return "PNG"
    if data.startswith(b"\xff\xd8"):
        return "JPEG"
    if data.startswith(EXR_MAGIC):
        return "EXR"
    if _is_glb(data):
        return "GLB"
    audio_format = _audio_format(data)
    if audio_format:
        return audio_format
    video_format = _video_format(data)
    if video_format:
        return video_format
    raise AssetValidationError(
        415,
        "UNSUPPORTED_FORMAT",
        "仅支持 PNG / JPEG / EXR / GLB / MP4 / WEBM / MOV / MKV / MP3 / WAV / FLAC / OGG / M4A / AAC 文件",
    )


def _audio_format(data: bytes) -> str | None:
    """识别 MP3 / WAV / FLAC / OGG / M4A / AAC。音频没有尺寸，登记时记为 0。"""
    if data.startswith(b"ID3"):
        return "MP3"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return "WAV"
    if data.startswith(b"fLaC"):
        return "FLAC"
    if data.startswith(b"OggS"):
        return "OGG"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in {b"M4A ", b"M4B ", b"M4P "}:
            return "M4A"
    if len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0:
        if data[1] in {0xF1, 0xF9}:
            return "AAC"
        return "MP3"
    return None


def _video_format(data: bytes) -> str | None:
    """识别 MP4 / MOV / WEBM / MKV。尺寸留给播放器，登记时记为 0。"""
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "WEBM" if b"webm" in data[:64] else "MKV"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in {b"qt  ", b"mov "}:
            return "MOV"
        return "MP4"
    return None


def _is_glb(data: bytes) -> bool:
    if len(data) < 12 or data[:4] != b"glTF":
        return False
    version, length = struct.unpack("<II", data[4:12])
    return version == 2 and length == len(data)


def _png_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise AssetValidationError(415, "UNSUPPORTED_FORMAT", "PNG 头损坏")
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def _jpeg_dimensions(data: bytes) -> tuple[int, int]:
    index = 2
    total = len(data)
    while index + 4 <= total:
        if data[index] != 0xFF:
            index += 1
            continue
        while index < total and data[index] == 0xFF:
            index += 1
        if index >= total:
            break
        marker = data[index]
        index += 1
        if marker in {0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
            continue
        if index + 2 > total:
            break
        length = int.from_bytes(data[index : index + 2], "big")
        if length < 2:
            break
        if marker in _JPEG_SOF_MARKERS and index + 7 <= total:
            height = int.from_bytes(data[index + 3 : index + 5], "big")
            width = int.from_bytes(data[index + 5 : index + 7], "big")
            return int(width), int(height)
        index += length
    raise AssetValidationError(415, "UNSUPPORTED_FORMAT", "无法解析 JPEG 尺寸")


def _exr_dimensions(data: bytes) -> tuple[int, int]:
    total = len(data)
    position = 8  # magic(4) + version(4)
    while position + 2 <= total:
        name_end = data.find(b"\x00", position)
        if name_end < 0:
            break
        name = data[position:name_end]
        position = name_end + 1
        if name == b"":
            break
        type_end = data.find(b"\x00", position)
        if type_end < 0:
            break
        type_name = data[position:type_end]
        position = type_end + 1
        if position + 4 > total:
            break
        size = int.from_bytes(data[position : position + 4], "little")
        position += 4
        payload = data[position : position + size]
        position += size
        if name == b"dataWindow" and type_name == b"box2i" and len(payload) >= 16:
            x_min, y_min, x_max, y_max = struct.unpack("<4i", payload[:16])
            return int(x_max - x_min + 1), int(y_max - y_min + 1)
    raise AssetValidationError(415, "UNSUPPORTED_FORMAT", "无法解析 EXR 尺寸")


def validate_asset_bytes(
    filename: str,
    data: bytes,
    *,
    max_bytes: int,
) -> dict[str, Any]:
    """校验资产字节流并返回元数据。"""
    if not data:
        raise AssetValidationError(400, "INVALID_FILE", "文件为空")
    if len(data) > max_bytes:
        raise AssetValidationError(
            413,
            "FILE_TOO_LARGE",
            f"文件超过上限 {max_bytes} 字节",
            details={"size_bytes": len(data), "max_bytes": max_bytes},
        )
    image_format = detect_format(data)
    if image_format in _DIMENSIONLESS_FORMATS:
        width, height = 0, 0
    elif image_format == "PNG":
        width, height = _png_dimensions(data)
    elif image_format == "JPEG":
        width, height = _jpeg_dimensions(data)
    else:
        width, height = _exr_dimensions(data)
    if image_format not in _DIMENSIONLESS_FORMATS and (width <= 0 or height <= 0):
        raise AssetValidationError(415, "UNSUPPORTED_FORMAT", "图片尺寸非法")
    return {
        "filename": Path(filename).name,
        "format": image_format,
        "width": width,
        "height": height,
        "size_bytes": len(data),
        "sha256": sha256_bytes(data),
    }
