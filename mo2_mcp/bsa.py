"""Read Bethesda archives: SSE (version 105) and Oldrim/LE (version 104) BSA files.

Lists the files in an archive and extracts single files (LZ4 frames in v105, zlib in v104).
Format: https://en.uesp.net/wiki/Skyrim_Mod:Archive_File_Format
"""

from __future__ import annotations

import os
import struct
import zlib
from dataclasses import dataclass

from . import fileerrors, lz4

FLAG_DIR_NAMES = 0x1
FLAG_FILE_NAMES = 0x2
FLAG_COMPRESSED = 0x4
FLAG_EMBEDDED_NAMES = 0x100
SIZE_TOGGLE = 0x40000000  # this file's compression is the opposite of the archive default
READ_FIRST = 4096  # packed bytes read beyond the limit when only the start of a compressed file is wanted
MAX_UNPACKED = 1 << 30   # no file in a game archive unpacks to more than this (the largest are a few hundred MB)


@dataclass
class BsaEntry:
    path: str        # lower case, backslashes
    size: int        # bytes stored in the archive (compressed size if compressed)
    offset: int
    compressed: bool


@dataclass
class _Header:
    version: int
    flags: int


def _header(data: bytes) -> tuple[_Header, int, int, int, int, int]:
    if len(data) < 36 or data[:4] != b"BSA\0":
        raise ValueError("not a BSA archive")
    version, offset, flags, nfold, nfile, ldir, lfile, _ff = struct.unpack_from("<8I", data, 4)
    if version not in (104, 105):
        raise ValueError(f"unsupported BSA version {version}")
    return _Header(version, flags), offset, nfold, nfile, ldir, lfile


def read_index(path: str, left_out: list[str] | None = None) -> list[BsaEntry]:
    """The archive's files. Names that point outside the archive's folder tree (unsafe_name) are not among them;
    they are appended to left_out when the caller gives a list."""
    with open(path, "rb") as f:
        before = fileerrors.snapshot(f)
        first = f.read(36)
        head, offset, nfold, nfile, ldir, lfile = _header(first)
        rec = 24 if head.version == 105 else 16
        # only the index: folder records, folder names (+1 length byte each), file records, file names
        index_end = offset + nfold * rec + (ldir + nfold if head.flags & FLAG_DIR_NAMES else 0) + nfile * 16 + lfile
        file_size = os.fstat(f.fileno()).st_size
        if index_end > file_size:
            raise ValueError("BSA index runs past the end of the file (truncated or corrupt header)")
        data = first + f.read(max(0, index_end - 36))
        fileerrors.check_unchanged(f, before)
    try:
        counts = [struct.unpack_from("<I", data, offset + i * rec + 8)[0] for i in range(nfold)]
        pos = offset + nfold * rec
        records: list[tuple[str, int, int]] = []
        for count in counts:
            folder = ""
            if head.flags & FLAG_DIR_NAMES:
                n = data[pos]
                folder = data[pos + 1:pos + n].split(b"\0", 1)[0].decode("cp1252")
                pos += 1 + n
            for _ in range(count):
                _hash, size, off = struct.unpack_from("<QII", data, pos)
                records.append((folder, size, off))
                pos += 16
        names: list[str] = []
        if head.flags & FLAG_FILE_NAMES:
            block = data[pos:pos + lfile]
            if len(block) < lfile:
                raise ValueError("BSA truncated in the file name block")
            names = [n.decode("cp1252") for n in block.split(b"\0")[:nfile]]
    except (struct.error, IndexError) as e:
        raise ValueError(f"BSA truncated: {e}") from None
    if len(records) != nfile or (names and len(names) != nfile):
        raise ValueError("BSA file count does not match its records")
    out = []
    default = bool(head.flags & FLAG_COMPRESSED)
    for k, (folder, size, off) in enumerate(records):
        if off + (size & 0x3FFFFFFF) > file_size:
            raise ValueError("BSA truncated: file data runs past the end of the archive")
        name = names[k] if names else f"{k:08x}"
        full = f"{folder}\\{name}" if folder else name
        if unsafe_name(full):
            if left_out is not None:
                left_out.append(full.lower().replace("/", "\\"))
            continue
        out.append(BsaEntry(full.lower().replace("/", "\\"), size & 0x3FFFFFFF, off,
                            default != bool(size & SIZE_TOGGLE)))
    return out


def unsafe_name(name: str) -> bool:
    """A file name in an archive that points outside the archive's own folder tree: a ".." part, a drive or a
    leading backslash. The game never loads such a file, and joined into a path on disk it would leave the folder
    it is meant for."""
    parts = name.replace("/", "\\").split("\\")
    return ".." in parts or ":" in name or parts[0] == ""


def names(path: str) -> list[str]:
    return [e.path for e in read_index(path)]


def read_file(path: str, entry: BsaEntry, limit: int | None = None) -> bytes:
    """The file's bytes; with limit, only the first limit bytes.

    With limit, only the start of the file is read from disk, also when it is compressed: READ_FIRST packed bytes
    more than the limit are nearly always enough to unpack its start. If they aren't, the whole file is read."""
    with open(path, "rb") as f:
        before = fileerrors.snapshot(f)
        head = _header(f.read(36))[0]
        named = 256 if head.flags & FLAG_EMBEDDED_NAMES else 0   # room for a name stored before the data
        want = entry.size
        if limit is not None:
            want = min(entry.size, limit + named + (READ_FIRST if entry.compressed else 0))
        f.seek(entry.offset)
        raw = f.read(want)
        fileerrors.check_unchanged(f, before)
        if len(raw) < want:
            raise ValueError("BSA truncated in file data")
        if limit is not None and entry.compressed and want < entry.size:
            try:
                start = _unpack(head, entry, raw, limit)
                if len(start) == limit:
                    return start
            except ValueError:
                pass   # the start read was not enough to unpack limit bytes: read it all
            raw += f.read(entry.size - want)
            fileerrors.check_unchanged(f, before)
            if len(raw) < entry.size:
                raise ValueError("BSA truncated in file data")
    return _unpack(head, entry, raw, limit)


def _unpack(head: _Header, entry: BsaEntry, raw: bytes, limit: int | None) -> bytes:
    """The file's bytes from what was read of it (raw may be only its start when limit is given)."""
    if head.flags & FLAG_EMBEDDED_NAMES:
        raw = raw[1 + raw[0]:]
    if not entry.compressed:
        return raw[:limit] if limit is not None else raw
    try:
        (original,) = struct.unpack_from("<I", raw, 0)
        if original > MAX_UNPACKED:
            raise ValueError(f"says it unpacks to {original} bytes, more than any game file")
        body = raw[4:]
        # never unpack past the size the archive states: a small hostile file could otherwise fill the memory
        if head.version == 105:
            data = lz4.frame_decompress(body, limit, original)
        else:
            data = zlib.decompressobj().decompress(body, limit if limit is not None else original + 1)
    except (struct.error, zlib.error, IndexError, ValueError) as e:
        raise ValueError(f"BSA: {entry.path} is damaged ({e})") from e
    if limit is not None:
        return data[:limit]
    if len(data) != original:
        raise ValueError(f"BSA: {entry.path} unpacked to {len(data)} bytes, expected {original}")
    return data
