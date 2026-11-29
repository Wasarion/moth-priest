"""Version information inside Windows program files (.exe, .dll, .asi): what Explorer shows under Properties → Details.

Read in plain Python, so it works the same on every system and can be tested anywhere. Only the file's resource
section is read, and at most MAX_READ bytes of it: game and Creation Kit executables are tens of MB. Damaged or
hostile files give what could be read, or {}, never an error.

No MO2 dependency.
"""

from __future__ import annotations

import re
import struct

MAX_READ = 16 * 1024 * 1024  # the resource section; version information is a few KB
MAX_SECTIONS = 96
_KEY = "VS_VERSION_INFO".encode("utf-16-le")
_SIGNATURE = 0xFEEF04BD
_FIXED_SIZE = 52


def _resource_section(path: str) -> bytes:
    """The bytes of the file's resource section (capped), or b"" when it has none or isn't a program file."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
            if len(head) < 0x40 or head[:2] != b"MZ":
                return b""
            (pe,) = struct.unpack_from("<I", head, 0x3C)
            if pe + 24 > len(head) or head[pe:pe + 4] != b"PE\0\0":
                return b""
            _, n_sections, _, _, _, opt_size, _ = struct.unpack_from("<HHIIIHH", head, pe + 4)
            opt = pe + 24
            (magic,) = struct.unpack_from("<H", head, opt)
            dirs = opt + (112 if magic == 0x20B else 96)
            (n_dirs,) = struct.unpack_from("<I", head, dirs - 4)
            rsrc_rva, rsrc_size = struct.unpack_from("<II", head, dirs + 16) if n_dirs > 2 else (0, 0)
            start = size = 0
            for i in range(min(n_sections, MAX_SECTIONS)):
                h = opt + opt_size + 40 * i
                if h + 40 > len(head):
                    break
                name = head[h:h + 8].rstrip(b"\0")
                vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", head, h + 8)
                if rsrc_rva and vaddr <= rsrc_rva < vaddr + max(vsize, rsize):
                    start, size = rptr + rsrc_rva - vaddr, min(rsrc_size or rsize, rsize - (rsrc_rva - vaddr))
                    break
                if not rsrc_rva and name == b".rsrc":
                    start, size = rptr, rsize
                    break
            if size <= 0:
                return b""
            f.seek(start)
            return f.read(min(size, MAX_READ))
    except (OSError, struct.error):
        return b""


def _align(pos: int, base: int) -> int:
    return pos + (-(pos - base) % 4)


def _node(data: bytes, pos: int, end: int, base: int) -> tuple[int, int, int, str, int] | None:
    """(node end, value length, type, key, value start) of the node at pos, or None when it doesn't fit its parent."""
    if pos + 6 > end:
        return None
    length, value_length, kind = struct.unpack_from("<HHH", data, pos)
    node_end = pos + length
    if length < 6 or node_end > end:
        return None
    key_end = pos + 6
    while key_end + 1 < node_end and data[key_end:key_end + 2] != b"\0\0":
        key_end += 2
    key = data[pos + 6:key_end].decode("utf-16-le", "replace")
    return node_end, value_length, kind, key, _align(key_end + 2, base)


def _children(data: bytes, start: int, end: int, base: int):
    pos = _align(start, base)
    while pos < end:
        node = _node(data, pos, end, base)
        if node is None:
            return
        yield pos, node
        pos = _align(node[0], base)


def _text(data: bytes, start: int, end: int) -> str:
    """A UTF-16 value up to its end mark, never past the end of its node (files often state its length wrongly)."""
    stop = start
    while stop + 1 < end and data[stop:stop + 2] != b"\0\0":
        stop += 2
    return data[start:stop].decode("utf-16-le", "replace").strip()


def _version(ms: int, ls: int) -> str:
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"


def _parse(data: bytes, base: int) -> dict[str, str] | None:
    """The version block starting at base, or None when it has no valid fixed part."""
    root = _node(data, base, len(data), base)
    if root is None or root[3] != "VS_VERSION_INFO" or root[1] != _FIXED_SIZE:
        return None
    end, _, _, _, value = root
    if value + _FIXED_SIZE > end:
        return None
    fixed = struct.unpack_from("<13I", data, value)
    if fixed[0] != _SIGNATURE:
        return None
    info = {"fixed_file_version": _version(fixed[2], fixed[3]), "fixed_product_version": _version(fixed[4], fixed[5])}
    tables: list[tuple[str, dict[str, str]]] = []
    for _, (child_end, _, _, child_key, child_value) in _children(data, value + _FIXED_SIZE, end, base):
        if child_key != "StringFileInfo":
            continue
        for _, (table_end, _, _, lang, table_value) in _children(data, child_value, child_end, base):
            strings: dict[str, str] = {}
            for _, (s_end, _, _, name, s_value) in _children(data, table_value, table_end, base):
                if name:
                    strings[name] = _text(data, s_value, s_end)
            tables.append((lang.lower(), strings))
    english = [kv for lang, kv in tables if lang.startswith("0409")]
    if english or tables:
        info |= (english or [tables[0][1]])[0]
    return info


def version_info(path: str) -> dict[str, str]:
    """The strings of the file's version information (ProductName, FileDescription, CompanyName, ProductVersion,
    FileVersion …) plus fixed_file_version and fixed_product_version, the numbers Windows itself uses.
    {} when the file has none, can't be read or isn't a program file."""
    data = _resource_section(path)
    hit = data.find(_KEY)
    while hit != -1:
        if hit >= 6:
            found = _parse(data, hit - 6)
            if found is not None:
                return found
        hit = data.find(_KEY, hit + 2)
    return {}


def short_version(text: str) -> str:
    """1.7.104.0 and SKSE's 1_7_104 both become 1.7.104: trailing .0 parts dropped, keeping at least two parts."""
    parts = [p for p in re.split(r"[._]", text.strip()) if p != ""]
    while len(parts) > 2 and parts[-1] == "0":
        parts.pop()
    return ".".join(parts)
