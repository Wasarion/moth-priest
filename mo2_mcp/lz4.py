"""LZ4 decompression in pure Python (block and frame format), for compressed SSE BSA files and saves.

Format: https://github.com/lz4/lz4/blob/dev/doc/lz4_Block_format.md and lz4_Frame_format.md.
Only decompression; checksums are skipped, not verified.
"""

from __future__ import annotations

import struct

FRAME_MAGIC = 0x184D2204


def _length(data: bytes, pos: int, value: int) -> tuple[int, int]:
    """Extend a 4-bit length of 15 with following bytes of 255."""
    if value == 15:
        while True:
            if pos >= len(data):
                raise ValueError("LZ4: truncated length")
            b = data[pos]
            pos += 1
            value += b
            if b != 255:
                break
    return value, pos


def _decode(data: bytes, out: bytearray, limit: int | None = None, cap: int | None = None) -> None:
    """Decode one LZ4 block and append to out (matches may reach back into earlier output).
    Stops as soon as out holds at least limit bytes; raises once out would grow past cap."""
    pos, end = 0, len(data)
    while pos < end:
        if limit is not None and len(out) >= limit:
            return
        token = data[pos]
        pos += 1
        n, pos = _length(data, pos, token >> 4)
        if pos + n > end:
            if limit is not None and len(out) + (end - pos) >= limit:
                out += data[pos:end]  # a block cut short on purpose (see frame_decompress): enough for the limit
                return
            raise ValueError("LZ4: truncated literals")
        if cap is not None and len(out) + n > cap:
            raise ValueError(f"LZ4: more than the expected {cap} bytes")
        out += data[pos:pos + n]
        pos += n
        if pos >= end or (limit is not None and len(out) >= limit):
            break  # the last sequence has literals only
        if pos + 2 > end:
            raise ValueError("LZ4: truncated offset")
        offset = data[pos] | data[pos + 1] << 8
        pos += 2
        if offset == 0 or offset > len(out):
            raise ValueError("LZ4: bad match offset")
        length, pos = _length(data, pos, token & 15)
        length += 4
        if cap is not None and len(out) + length > cap:
            raise ValueError(f"LZ4: more than the expected {cap} bytes")
        if limit is not None:
            length = min(length, limit - len(out))  # no more than the caller asked for
        start = len(out) - offset
        if length <= offset:
            out += out[start:start + length]
        else:  # the match overlaps itself: it repeats the last `offset` bytes
            piece = bytes(out[start:])
            out += (piece * (length // offset + 1))[:length]


def block_decompress(data: bytes, size: int | None = None, limit: int | None = None) -> bytes:
    """Decompress one block; with limit, only (at least) the first limit bytes, returned cut to limit.
    With size, the output may never grow past it (a damaged block can't unpack to gigabytes)."""
    out = bytearray()
    _decode(data, out, limit, size if limit is None else None)
    if limit is not None:
        return bytes(out[:limit])
    if size is not None and len(out) != size:
        raise ValueError(f"LZ4: expected {size} bytes, got {len(out)}")
    return bytes(out)


def frame_decompress(data: bytes, limit: int | None = None, expect: int | None = None) -> bytes:
    """Decompress a frame; with limit, stop once the first limit bytes are out and return just those.
    With expect (the length the caller was told to expect), the output never grows past it: ValueError instead,
    so a small hostile file can't unpack to gigabytes.

    With limit, data may be only the start of the frame (a reader that wants a file's first bytes need not read the
    whole file): a block cut short is unpacked as far as it goes. ValueError when that gives fewer than limit bytes."""
    if len(data) < 7 or struct.unpack_from("<I", data, 0)[0] != FRAME_MAGIC:
        raise ValueError("LZ4: not an LZ4 frame")
    flg = data[4]
    pos = 6 + (8 if flg & 0x08 else 0) + (4 if flg & 0x01 else 0) + 1  # FLG, BD, size, dict id, header checksum
    out = bytearray()
    while limit is None or len(out) < limit:
        if pos + 4 > len(data):
            raise ValueError("LZ4: truncated frame")
        (size,) = struct.unpack_from("<I", data, pos)
        pos += 4
        if size == 0:
            break
        stored, size = size & 0x80000000, size & 0x7FFFFFFF
        cut = pos + size > len(data)
        if cut and limit is None:
            raise ValueError("LZ4: truncated block")
        block = data[pos:pos + size]
        pos += size
        if stored:
            if limit is None and expect is not None and len(out) + len(block) > expect:
                raise ValueError(f"LZ4: more than the expected {expect} bytes")
            out += block
        else:
            _decode(block, out, limit, expect if limit is None else None)
        if cut and len(out) < (limit or 0):
            raise ValueError("LZ4: truncated block")
        if flg & 0x10:
            pos += 4  # block checksum
    return bytes(out[:limit] if limit is not None else out)
