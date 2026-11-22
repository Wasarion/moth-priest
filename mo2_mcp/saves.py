"""Read a Skyrim Special Edition save (.ess): the header (player, level, location, save number), the plugin
and light-plugin lists the save needs, and how the save's size is made up (global data blocks such as
Papyrus, change forms by form type, the form ID array).

Format from UESP's "Skyrim Mod:Save File Format" (SE: header version 12, body none / zlib / LZ4 block),
checked on live SE saves. The location table's offsets count from where the uncompressed body would start in
the file (after header and screenshot, before the two length fields), and global data table 3 holds one more
entry than its count says. No MO2 import. Reading inside the Papyrus block is not done here.
"""

from __future__ import annotations

import datetime
import struct
import zlib
from dataclasses import dataclass, field

from . import lz4

MAGIC = b"TESV_SAVEGAME"
MAX_BODY = 512 * 1024 * 1024  # refuse a claimed uncompressed size over this
GLOBAL_NAMES = {
    0: "Misc Stats", 1: "Player Location", 2: "TES", 3: "Global Variables", 4: "Created Objects", 5: "Effects",
    6: "Weather", 7: "Audio", 8: "SkyCells",
    100: "Process Lists", 101: "Combat", 102: "Interface", 103: "Actor Causes", 104: "Unknown 104",
    105: "Detection Manager", 106: "Location MetaData", 107: "Quest Static Data", 108: "StoryTeller",
    109: "Magic Favorites", 110: "PlayerControls", 111: "Story Event Manager", 112: "Ingredient Shared",
    113: "MenuControls", 114: "MenuTopicManager",
    1000: "Temp Effects", 1001: "Papyrus", 1002: "Anim Objects", 1003: "Timer", 1004: "Synchronised Animations",
    1005: "Main",
}
FORM_TYPES = [
    "REFR", "ACHR", "PMIS", "PGRE", "PBEA", "PFLA", "CELL", "INFO", "QUST", "NPC_", "ACTI", "TACT", "ARMO", "BOOK",
    "CONT", "DOOR", "INGR", "LIGH", "MISC", "APPA", "STAT", "MSTT", "FURN", "WEAP", "AMMO", "KEYM", "ALCH", "IDLM",
    "NOTE", "ECZN", "CLAS", "FACT", "PACK", "NAVM", "WOOP", "MGEF", "SMQN", "SCEN", "LCTN", "RELA", "PHZD", "PBAR",
    "PCON", "FLST", "LVLN", "LVLI", "LVSP", "PARW", "ENCH",
]
COMPRESSION = {0: "none", 1: "zlib", 2: "lz4"}


class SaveError(ValueError):
    pass


@dataclass
class Header:
    version: int
    save_number: int
    player: str
    level: int
    location: str
    game_date: str
    race: str
    sex: int
    filetime: int
    shot_w: int
    shot_h: int
    compression: int


@dataclass
class Save:
    header: Header
    form_version: int
    plugins: list[str]
    light_plugins: list[str]
    body_size: int
    sections: list[tuple[str, int]] = field(default_factory=list)             # (name, bytes), biggest first
    change_forms: list[tuple[str, int, int]] = field(default_factory=list)    # (type, count, bytes), biggest first


class _R:
    def __init__(self, data: bytes, pos: int = 0):
        self.d, self.p = data, pos

    def u(self, fmt: str) -> int:
        (v,) = struct.unpack_from("<" + fmt, self.d, self.p)
        self.p += struct.calcsize("<" + fmt)
        return v

    def f(self) -> float:
        (v,) = struct.unpack_from("<f", self.d, self.p)
        self.p += 4
        return v

    def ws(self) -> str:
        n = self.u("H")
        if self.p + n > len(self.d):
            raise SaveError("a text field runs past the end")
        v = self.d[self.p:self.p + n].decode("cp1252", "replace")
        self.p += n
        return v


def filetime_text(ft: int) -> str:
    """Windows FILETIME (100 ns ticks since 1601, UTC) as 'YYYY-MM-DD HH:MM'."""
    try:
        when = datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=ft // 10)
    except (OverflowError, ValueError):
        return "invalid date"
    return when.strftime("%Y-%m-%d %H:%M")


def _header(data: bytes, whole: bool = True) -> tuple[Header, int]:
    if data[:len(MAGIC)] != MAGIC:
        raise SaveError("not a Skyrim save (no TESV_SAVEGAME)")
    r = _R(data, len(MAGIC))
    size = r.u("I")
    start = r.p
    version = r.u("I")
    if version != 12:
        raise SaveError(f"header version {version}: SE saves only (version 12)")
    h = Header(version, r.u("I"), r.ws(), r.u("I"), r.ws(), r.ws(), r.ws(), r.u("H"), 0, 0, 0, 0)
    r.f()
    r.f()
    h.filetime, h.shot_w, h.shot_h, h.compression = r.u("Q"), r.u("I"), r.u("I"), r.u("H")
    if h.compression not in COMPRESSION:
        raise SaveError(f"unknown compression {h.compression}")
    body_start = start + size + h.shot_w * h.shot_h * 4
    if whole and body_start > len(data):
        raise SaveError("the header or screenshot runs past the end of the file")
    return h, body_start


def read_header(data: bytes) -> Header:
    """The header only; data may be just the start of the file."""
    try:
        return _header(data, whole=False)[0]
    except (struct.error, IndexError, OverflowError) as e:
        raise SaveError(f"damaged save header: {e}") from e


def read(data: bytes) -> Save:
    try:
        return _read(data)
    except SaveError:
        raise
    except (struct.error, IndexError, KeyError, zlib.error, ValueError, OverflowError) as e:
        raise SaveError(f"damaged save: {e}") from e


def _read(data: bytes) -> Save:
    h, body_start = _header(data)
    if h.compression == 0:
        body = data[body_start:]
    else:
        ulen, clen = struct.unpack_from("<II", data, body_start)
        if ulen > MAX_BODY:
            raise SaveError(f"the save claims {ulen} bytes uncompressed (more than {MAX_BODY})")
        packed = data[body_start + 8:body_start + 8 + clen]
        if len(packed) < clen:
            raise SaveError("the compressed body is cut short")
        if h.compression == 1:  # never unpack more than the save claims (plus one byte to notice more)
            body = zlib.decompressobj().decompress(packed, ulen + 1)
        else:
            body = lz4.block_decompress(packed, ulen)
        if len(body) != ulen:
            raise SaveError(f"the body unpacked to {len(body)} bytes, the save says {ulen}")
    r = _R(body)
    form_version = r.u("B")
    r.u("I")  # plugin info size
    plugins = [r.ws() for _ in range(r.u("B"))]
    light = [r.ws() for _ in range(r.u("H"))] if form_version >= 78 else []
    loc = struct.unpack_from("<10I", body, r.p)
    fa, u3, g1, g2, cf, g3 = (x - body_start for x in loc[:6])
    n1, n2, n3, ncf = loc[6:]
    if not all(0 <= x <= len(body) for x in (fa, u3, g1, g2, cf, g3)):
        raise SaveError("an offset in the location table points outside the save")
    sizes: dict[str, int] = {"Plugin list and location table": g1}

    def table(pos: int, count: int) -> int:
        for _ in range(count):
            t, n = struct.unpack_from("<II", body, pos)
            if pos + 8 + n > len(body):
                raise SaveError(f"global data block {t} runs past the end")
            name = GLOBAL_NAMES.get(t, f"Global data {t}")
            sizes[name] = sizes.get(name, 0) + 8 + n
            pos += 8 + n
        return pos

    table(g1, n1)
    table(g2, n2)
    table(g3, n3 + 1)  # the stored count is one short
    by_type: dict[str, list[int]] = {}
    pos = cf
    for _ in range(ncf):
        start = pos
        kind = body[pos + 7]
        fmt = ("B", "H", "I")[kind >> 6] if kind >> 6 < 3 else None
        if fmt is None:
            raise SaveError("a change form has an unknown length size")
        length1, _length2 = struct.unpack_from("<" + fmt * 2, body, pos + 9)
        pos += 9 + 2 * struct.calcsize(fmt) + length1
        if pos > len(body):
            raise SaveError("a change form runs past the end")
        t = kind & 0x3F
        name = FORM_TYPES[t] if t < len(FORM_TYPES) else f"type {t}"
        entry = by_type.setdefault(name, [0, 0])
        entry[0] += 1
        entry[1] += pos - start
    sizes["Change forms"] = sum(b for _, b in by_type.values())
    (ids,) = struct.unpack_from("<I", body, fa)
    visited_at = fa + 4 + 4 * ids
    (visited,) = struct.unpack_from("<I", body, visited_at)
    sizes["Form ID array"] = 4 + 4 * ids
    sizes["Visited worldspaces"] = 4 + 4 * visited
    sizes["Unknown table 3"] = len(body) - u3
    other = len(body) - sum(sizes.values())
    if other < 0:
        raise SaveError("sections of the save overlap")
    if other:
        sizes["Other"] = other
    return Save(h, form_version, plugins, light, len(body),
                sorted(sizes.items(), key=lambda kv: -kv[1]),
                sorted(((n, c, b) for n, (c, b) in by_type.items()), key=lambda x: -x[2]))
