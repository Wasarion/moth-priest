"""What an SKSE plugin DLL says about the game versions it runs on.

SKSE 2.x plugins (CommonLibSSE and SKSE's own headers) export `SKSEPlugin_Version`, a data block with the plugin's
name and version, whether it is independent of the game version (through Address Library or signature scanning),
the game versions it was built for, and the lowest SKSE version it needs. Older plugins only export
`SKSEPlugin_Query`; SKSE for game 1.6.629 and later no longer loads those ("no version data").
Only the DLL's export table is read: nothing is loaded or run.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

VERSION_EXPORT = "SKSEPlugin_Version"
QUERY_EXPORT = "SKSEPlugin_Query"
DATA_SIZE = 848          # PluginVersionData
ADDRESS_LIBRARY = 1      # versionIndependence bits
SIGNATURES = 2
STRUCTS_POST_629 = 4
KNOWN_INDEPENDENCE = ADDRESS_LIBRARY | SIGNATURES | STRUCTS_POST_629
NO_STRUCT_USE = 1        # versionIndependenceEx bits
ADDRESS_LIBRARY_V5 = 2
ADDRESS_LIBRARY_V5_FROM = (1, 7, 99, 0)  # Address Library changed its encoding here
OLD_BUILD = (520128000, 1748217600)      # build times SKSE treats as "made before Address Library v5" (to 2025-05-26)
AE_FROM = (1, 6, 629, 0)  # first game version whose SKSE needs version data
NEW_ADDRESS_LIBRARY_FROM = (1, 6, 0, 0)  # versionlib-*.bin from here on, version-*.bin before


@dataclass
class SkseInfo:
    kind: str                              # "version_data" | "query_only" | "none"
    plugin_version: str = ""
    name: str = ""
    author: str = ""
    address_library: bool = False
    signatures: bool = False
    struct_independent: bool = False
    compatible: list[str] = field(default_factory=list)
    min_skse: str = ""
    independence: int = 0                  # the raw flags, for SKSE's own checks
    independence_ex: int = 0
    build_time: int = 0                    # the DLL's COFF time stamp


def _parts(text: str) -> tuple[int, int, int, int]:
    nums = [int(p) for p in text.strip().split(".") if p.strip().isdigit()][:4]
    return tuple(nums + [0] * (4 - len(nums)))  # type: ignore[return-value]


def pack_version(text: str) -> int:
    a, b, c, d = _parts(text)
    return a << 24 | (b & 0xFF) << 16 | (c & 0xFFF) << 4 | (d & 0xF)


def unpack_version(v: int) -> str:
    a, b, c, d = v >> 24, (v >> 16) & 0xFF, (v >> 4) & 0xFFF, v & 0xF
    return f"{a}.{b}.{c}" + (f".{d}" if d else "")


# A real DLL has a handful of sections and, at the very most, a few thousand exported names. Every name is looked up
# in every section, so a file that claims millions would keep a tool busy for a long time.
MAX_SECTIONS = 96
MAX_EXPORTS = 65536


def _build_time(data: bytes) -> int:
    (pe,) = struct.unpack_from("<I", data, 0x3C)
    return struct.unpack_from("<I", data, pe + 8)[0]


def _exports(data: bytes) -> tuple[dict[str, int], list[tuple[int, int, int]]]:
    """Exported names -> RVA, and the sections (virtual address, size, file offset)."""
    if data[:2] != b"MZ" or len(data) < 0x40:
        raise ValueError("not a Windows DLL")
    (pe,) = struct.unpack_from("<I", data, 0x3C)
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("not a Windows DLL (no PE header)")
    _, n_sections, _, _, _, opt_size, _ = struct.unpack_from("<HHIIIHH", data, pe + 4)
    if n_sections > MAX_SECTIONS:
        raise ValueError(f"the DLL claims {n_sections} sections")
    opt = pe + 24
    (magic,) = struct.unpack_from("<H", data, opt)
    dirs = opt + (112 if magic == 0x20B else 96)
    (n_dirs,) = struct.unpack_from("<I", data, dirs - 4)
    export_rva, _export_size = struct.unpack_from("<II", data, dirs) if n_dirs else (0, 0)
    sections = []
    for i in range(n_sections):
        h = opt + opt_size + 40 * i
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", data, h + 8)
        sections.append((vaddr, max(vsize, rsize), rptr))
    names: dict[str, int] = {}
    if not export_rva:
        return names, sections
    e = _offset(export_rva, sections)
    n_funcs, n_names, funcs, name_ptrs, ordinals = struct.unpack_from("<IIIII", data, e + 20)
    if n_names > MAX_EXPORTS:
        raise ValueError(f"the DLL claims {n_names} exported names")
    f_off, n_off, o_off = (_offset(funcs, sections), _offset(name_ptrs, sections), _offset(ordinals, sections))
    for i in range(n_names):
        (name_rva,) = struct.unpack_from("<I", data, n_off + 4 * i)
        (ordinal,) = struct.unpack_from("<H", data, o_off + 2 * i)
        if ordinal >= n_funcs:
            continue
        start = _offset(name_rva, sections)
        name = data[start:data.index(b"\0", start)].decode("ascii", "replace")
        (names[name],) = struct.unpack_from("<I", data, f_off + 4 * ordinal)
    return names, sections


def _offset(rva: int, sections: list[tuple[int, int, int]]) -> int:
    for vaddr, size, rptr in sections:
        if vaddr <= rva < vaddr + size:
            return rva - vaddr + rptr
    raise ValueError(f"address {rva:#x} is outside the DLL's sections")


def read(path: str) -> SkseInfo:
    """What the DLL says about itself. ValueError for a file that isn't a readable DLL."""
    with open(path, "rb") as f:
        data = f.read()
    try:
        names, sections = _exports(data)
        if VERSION_EXPORT not in names:
            return SkseInfo("query_only" if QUERY_EXPORT in names else "none")
        o = _offset(names[VERSION_EXPORT], sections)
        block = data[o:o + DATA_SIZE]
        if len(block) < DATA_SIZE:
            raise ValueError("the version data is cut off")
    except (struct.error, IndexError) as e:
        raise ValueError(f"damaged DLL: {e}") from e

    def text(start: int, size: int) -> str:
        return block[start:start + size].split(b"\0", 1)[0].decode("utf-8", "replace")

    (plugin_version,) = struct.unpack_from("<I", block, 4)
    independence_ex, independence = struct.unpack_from("<II", block, 772)
    compatible = []
    for i in range(16):
        (v,) = struct.unpack_from("<I", block, 780 + 4 * i)
        if not v:
            break
        compatible.append(unpack_version(v))
    (min_skse,) = struct.unpack_from("<I", block, 844)
    return SkseInfo("version_data", unpack_version(plugin_version) if plugin_version else "", text(8, 256),
                    text(264, 256), bool(independence & ADDRESS_LIBRARY), bool(independence & SIGNATURES),
                    bool(independence & STRUCTS_POST_629), compatible, unpack_version(min_skse) if min_skse else "",
                    independence, independence_ex, _build_time(data))


def address_library_file(game: str) -> str:
    """The Address Library file SKSE plugins need for this game version (lower case)."""
    parts = _parts(game)
    stem = "versionlib" if parts >= NEW_ADDRESS_LIBRARY_FROM else "version"
    return f"{stem}-{'-'.join(str(p) for p in parts)}.bin"


def game_fit(info: SkseInfo, game: str, skse: str = "", address_library_files: set[str] | frozenset[str] = frozenset()
             ) -> list[str]:
    """Verdicts for this game version: ["fits"], or why SKSE would not load it. Follows SKSE's own check
    (CheckPluginCompatibility in skse64's PluginManager.cpp), in its order."""
    if info.kind == "none":
        return ["not an SKSE plugin"]
    game_parts = _parts(game)
    if info.kind == "query_only":
        if game_parts >= AE_FROM:
            return ["won't load on this game version (an old-style plugin without version data; SKSE for game "
                    "1.6.629 and later skips those)"]
        return ["unknown (old-style plugin)"]
    if not info.name:
        return ["won't load: the plugin gives no name"]
    if info.independence & ~KNOWN_INDEPENDENCE:
        return ["won't load: unsupported version independence method (made for a newer SKSE?)"]
    independent = bool(info.independence & (ADDRESS_LIBRARY | SIGNATURES))
    not_listed = f"other game versions: {', '.join(info.compatible) or 'none listed'}"
    if info.independence & ADDRESS_LIBRARY:
        needed = address_library_file(game)
        if needed not in {f.lower() for f in address_library_files}:
            return [f"needs Address Library ({needed} is missing)"]
        if (game_parts >= ADDRESS_LIBRARY_V5_FROM and not info.independence_ex & ADDRESS_LIBRARY_V5
                and OLD_BUILD[0] <= info.build_time < OLD_BUILD[1]):
            not_listed = ("must be recompiled for the new Address Library (built before 2025-05-26 without its "
                          "v5 flag; needs an update from the author)")
            independent = False
    if (independent and game_parts >= AE_FROM and not info.independence & STRUCTS_POST_629
            and not info.independence_ex & NO_STRUCT_USE):
        return ["only for game versions before 1.6.629"]
    problems = []
    if not independent and not any(_parts(v) == game_parts for v in info.compatible):
        problems.append(not_listed)
    if info.min_skse and skse and _parts(info.min_skse) > _parts(skse):
        problems.append(f"needs newer SKSE ({info.min_skse} or later; installed {skse})")
    return problems or ["fits"]
