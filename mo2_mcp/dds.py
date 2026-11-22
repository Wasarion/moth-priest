"""Read the header of a DDS texture: size, mipmaps, format, and an estimate of its video memory.

Only the first 148 bytes are needed (the 128-byte header and the 20-byte DX10 extension), so
callers can read just that much, even from a compressed BSA. Layout from Microsoft's documented
DDS_HEADER / DDS_HEADER_DXT10. No MO2 import.
"""

from __future__ import annotations

import fnmatch
import struct
from dataclasses import dataclass

HEADER_BYTES = 148
MAX_SIZE, MAX_ARRAY = 16384, 2048   # Direct3D 11 limits; larger means a damaged header
CAPS2_CUBEMAP = 0x200
DX10_MISC_CUBEMAP = 0x4

# name, block-compressed, bytes per 4x4 block (compressed) or per pixel (uncompressed)
FOURCC = {
    b"DXT1": ("BC1", True, 8), b"DXT2": ("BC2", True, 16), b"DXT3": ("BC2", True, 16),
    b"DXT4": ("BC3", True, 16), b"DXT5": ("BC3", True, 16),
    b"ATI1": ("BC4", True, 8), b"BC4U": ("BC4", True, 8), b"BC4S": ("BC4", True, 8),
    b"ATI2": ("BC5", True, 16), b"BC5U": ("BC5", True, 16), b"BC5S": ("BC5", True, 16),
}
DXGI: dict[int, tuple[str, bool, int]] = {
    **{n: ("BC1", True, 8) for n in (70, 71, 72)}, **{n: ("BC2", True, 16) for n in (73, 74, 75)},
    **{n: ("BC3", True, 16) for n in (76, 77, 78)}, **{n: ("BC4", True, 8) for n in (79, 80, 81)},
    **{n: ("BC5", True, 16) for n in (82, 83, 84)}, **{n: ("BC6H", True, 16) for n in (94, 95, 96)},
    **{n: ("BC7", True, 16) for n in (97, 98, 99)},
    28: ("RGBA8", False, 4), 29: ("RGBA8", False, 4), 87: ("BGRA8", False, 4), 91: ("BGRA8", False, 4),
    88: ("BGRX8", False, 4), 93: ("BGRX8", False, 4), 61: ("R8", False, 1), 49: ("RG8", False, 2),
    10: ("RGBA16F", False, 8), 2: ("RGBA32F", False, 16),
}
LEGACY_BITS = {32: "RGBA8", 24: "RGB8", 16: "RGB16", 8: "L8"}


class DdsError(ValueError):
    """The bytes are not a DDS header this module can read."""


@dataclass
class DdsInfo:
    width: int
    height: int
    mips: int                 # at least 1
    format: str               # "BC1", "BC7", "RGBA8", "DXGI 123", ...
    compressed: bool          # block-compressed
    cubemap: bool
    array_size: int
    vram: int | None          # estimated bytes; None when the format is unknown


def read_header(data: bytes) -> DdsInfo:
    if len(data) < 128 or data[:4] != b"DDS " or struct.unpack_from("<I", data, 4)[0] != 124:
        raise DdsError("not a DDS texture")
    height, width, _pitch, _depth, mips = struct.unpack_from("<5I", data, 12)
    _pf_size, _pf_flags, fourcc, bits = struct.unpack_from("<II4sI", data, 76)
    (caps2,) = struct.unpack_from("<I", data, 112)
    cubemap = bool(caps2 & CAPS2_CUBEMAP)
    array_size = 1
    if fourcc == b"DX10":
        if len(data) < HEADER_BYTES:
            raise DdsError("DDS DX10 header cut short")
        dxgi, _dim, misc, array_size = struct.unpack_from("<4I", data, 128)
        cubemap = cubemap or bool(misc & DX10_MISC_CUBEMAP)
        array_size = max(1, array_size)
        name, compressed, unit = DXGI.get(dxgi, (f"DXGI {dxgi}", False, 0))
    elif fourcc.strip(b"\0"):
        name, compressed, unit = FOURCC.get(fourcc, (fourcc.decode("ascii", "replace"), False, 0))
    else:
        name = LEGACY_BITS.get(bits, f"RGB {bits}-bit")
        compressed, unit = False, bits // 8
    if width == 0 or height == 0:
        raise DdsError("DDS with zero width or height")
    if width > MAX_SIZE or height > MAX_SIZE or array_size > MAX_ARRAY:
        raise DdsError(f"DDS header damaged: {width}x{height}, array size {array_size}")
    mips = min(max(1, mips), max(width, height).bit_length())   # more mips than the size allows: header damaged
    vram = None
    if unit:
        total, w, h = 0, width, height
        for _ in range(mips):
            total += (max(1, (w + 3) // 4) * max(1, (h + 3) // 4) if compressed else w * h) * unit
            w, h = max(1, w // 2), max(1, h // 2)
        vram = total * (6 if cubemap else 1) * array_size
    return DdsInfo(width, height, mips, name, compressed, cubemap, array_size, vram)


# Made by LOD tools (xLODGen, TexGen, DynDOLOD), the game (facegen tints) or water flowmap tools; their sizes and
# mipmaps are what those tools intend, so they are counted but never flagged.
GENERATED = ("textures\\terrain\\*", "*\\lod\\*", "*\\facegendata\\*", "textures\\water\\flowmaps\\*")


def flags(path: str, info: DdsInfo) -> list[str]:
    """Likely problems with one texture (path in VFS form, lower case). Only model and world textures under
    textures\\ are judged; generated ones (GENERATED) are not."""
    if not path.startswith("textures\\") or any(fnmatch.fnmatchcase(path, pat) for pat in GENERATED):
        return []
    out = []
    interface = path.startswith("textures\\interface\\") or "\\interface\\" in path  # menus, also e.g. textures\\dlc01\\interface\\
    largest = max(info.width, info.height)
    if not info.compressed and largest > 2048:
        out.append("uncompressed_large")
    if info.mips <= 1 and largest > 256 and not interface:
        out.append("no_mipmaps")
    if not interface and (info.width & (info.width - 1) or info.height & (info.height - 1)):
        out.append("not_power_of_two")
    stem = path.rsplit(".", 1)[0]
    # BC1 is how vanilla stores normal maps without specular, so only one- and two-channel formats are flagged
    if (stem.endswith("_n") or stem.endswith("_msn")) and info.format in ("BC4", "BC5"):
        out.append("normal_map_format")
    return out
