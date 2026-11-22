"""Read the parts of a Flash file (.swf) that the interface checks need: compression, SWF version, whether it
is ActionScript 3, the names it exports, the files it imports from and the fonts it defines.

Layout from Adobe's SWF File Format Specification (version 19): header, RECT, frame rate and count, then tags
(ExportAssets 56, ImportAssets 57/71, DefineFont2/3 48/75, FileAttributes 69, DoABC 72/82). Checked on every
interface file of a live Step build. No MO2 import.
"""

from __future__ import annotations

import lzma
import struct
import zlib
from dataclasses import dataclass, field

MAX_SIZE = 128 * 1024 * 1024  # refuse a header claiming more, so a damaged file can't make us unpack gigabytes
MIN_SIZE = 13  # header 8 + the smallest RECT 1 + frame rate and count 4


class SwfError(ValueError):
    pass


@dataclass
class Swf:
    compression: str  # "none" | "zlib" | "lzma"
    version: int
    as3: bool
    exports: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    fonts: list[str] = field(default_factory=list)


def read(data: bytes) -> Swf:
    """Raises SwfError for anything that is not a readable SWF file."""
    try:
        return _read(data)
    except SwfError:
        raise
    except (struct.error, zlib.error, lzma.LZMAError, IndexError, ValueError) as e:
        raise SwfError(f"damaged SWF: {e}") from e


def _body(data: bytes) -> tuple[str, int, bytes]:
    if len(data) < 8 or data[:3] not in (b"FWS", b"CWS", b"ZWS"):
        raise SwfError("not a SWF file")
    version = data[3]
    length = struct.unpack_from("<I", data, 4)[0]
    if length > MAX_SIZE:
        raise SwfError(f"header claims {length} bytes (more than {MAX_SIZE})")
    if length < MIN_SIZE:  # also keeps zlib's limit above 0, which would mean "no limit"
        raise SwfError(f"header claims {length} bytes (too small for a SWF)")
    want = max(0, length - 8)
    if data[:3] == b"FWS":
        return "none", version, data[8:]
    if data[:3] == b"CWS":
        body = zlib.decompressobj().decompress(data[8:], want)
        if len(body) < want:
            raise SwfError("zlib data ends early")
        return "zlib", version, body
    if len(data) < 17:
        raise SwfError("LZMA header too short")
    props = data[12]
    lc, rest = props % 9, props // 9
    lp, pb = rest % 5, rest // 5
    # the dictionary never needs to be larger than the data; a forged size could otherwise allocate gigabytes
    dict_size = min(struct.unpack_from("<I", data, 13)[0], max(want, 4096))
    dec = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[
        {"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": dict_size}])
    body = dec.decompress(data[17:], want)
    if len(body) < want:
        raise SwfError("LZMA data ends early")
    return "lzma", version, body


def _cstr(d: bytes, pos: int) -> tuple[str, int]:
    end = d.index(b"\0", pos)  # ValueError when missing → SwfError
    return d[pos:end].decode("utf-8", "replace"), end + 1


def _read(data: bytes) -> Swf:
    compression, version, b = _body(data)
    s = Swf(compression, version, False)
    pos = (5 + 4 * (b[0] >> 3) + 7) // 8 + 4  # RECT, frame rate, frame count
    while pos < len(b):
        head = struct.unpack_from("<H", b, pos)[0]
        pos += 2
        code, size = head >> 6, head & 0x3F
        if size == 0x3F:
            size = struct.unpack_from("<I", b, pos)[0]
            pos += 4
        if pos + size > len(b):
            raise SwfError(f"tag {code} runs past the end of the file")
        d = b[pos:pos + size]
        pos += size
        if code == 0:
            break
        if code == 56:
            p = 2
            for _ in range(struct.unpack_from("<H", d, 0)[0]):
                name, p = _cstr(d, p + 2)
                s.exports.append(name)
        elif code in (57, 71):
            url, _ = _cstr(d, 0)
            if url not in s.imports:
                s.imports.append(url)
        elif code in (48, 75):
            s.fonts.append(d[5:5 + d[4]].decode("latin-1").rstrip("\0"))
        elif code == 69:
            s.as3 = s.as3 or bool(d[0] & 0x08)
        elif code in (72, 82):
            s.as3 = True
    return s
