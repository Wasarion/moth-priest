"""Read a Skyrim Special Edition save (.ess): the header (player, level, location, save number), the plugin
and light-plugin lists the save needs, and how the save's size is made up (global data blocks such as
Papyrus, change forms by form type, the form ID array).

Format from UESP's "Skyrim Mod:Save File Format" (SE: header version 12, body none / zlib / LZ4 block),
checked on live SE saves. The location table's offsets count from where the uncompressed body would start in
the file (after header and screenshot, before the two length fields), and global data table 3 holds one more
entry than its count says. No MO2 import.

papyrus() reads the start of the Papyrus block (global data 1001): its version, string table, script
definitions and script instances (SE layout, checked on 14 live saves: u32 string count and indexes, 20-byte
instances with the script name's index at offset 8). script_data() reads on to the end of the instances'
variables (used for the values MCM menus keep in the save); the rest of the block is not read.
"""

from __future__ import annotations

import datetime
import struct
import zlib
from dataclasses import dataclass, field
from typing import BinaryIO

from . import lz4

MAGIC = b"TESV_SAVEGAME"
MAX_BODY = 512 * 1024 * 1024  # refuse a claimed uncompressed size over this
HEAD_READ = 64 * 1024        # read_plugins: bytes read for the header (it is far smaller)
PLUGINS_FIRST = 64 * 1024    # read_plugins: body bytes unpacked at first; more (x4 each time) if the list is longer
PLUGINS_MAX = 8 * 1024 * 1024  # ...but never more than this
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
    papyrus: bytes = b""                                                      # the raw Papyrus block, b"" if none


@dataclass
class Papyrus:
    version: int
    strings: int
    scripts: list[str]            # script names the save defines
    instances: dict[str, int]     # script name -> instance count
    undefined: list[str] = field(default_factory=list)  # instance scripts the save doesn't define (sorted)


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


@dataclass
class SavePlugins:
    header: Header
    form_version: int
    plugins: list[str]
    light_plugins: list[str]


def read_plugins(f: BinaryIO) -> SavePlugins:
    """The header and the plugin lists only, reading just the start of the file: a 50 MB save is not read whole.
    The plugin lists come first in the body, so only its first part is unpacked."""
    try:
        return _read_plugins(f)
    except SaveError:
        raise
    except (struct.error, IndexError, zlib.error, ValueError, OverflowError, UnicodeDecodeError) as e:
        raise SaveError(f"damaged save: {e}") from e


def _read_plugins(f: BinaryIO) -> SavePlugins:
    h, body_start = _header(f.read(HEAD_READ), whole=False)
    f.seek(body_start)
    if h.compression == 0:
        ulen, clen, packed = MAX_BODY, 0, b""
    else:
        sizes = f.read(8)
        if len(sizes) < 8:
            raise SaveError("the save is cut short before its body")
        ulen, clen = struct.unpack("<II", sizes)
        packed = b""
    want = PLUGINS_FIRST
    while True:
        want = min(want, ulen, PLUGINS_MAX)
        if h.compression == 0:
            packed += f.read(want - len(packed))
            body = packed
        else:
            # enough packed bytes for `want` unpacked ones, with room for a long run's length bytes; more if not
            target = min(clen, 2 * want + 64 * 1024)
            if len(packed) < target:
                packed += f.read(target - len(packed))
            try:
                if h.compression == 1:
                    body = zlib.decompressobj().decompress(packed, want)
                else:
                    body = lz4.block_decompress(packed, limit=want)
            except (ValueError, zlib.error):
                if len(packed) >= clen or want >= min(ulen, PLUGINS_MAX):
                    raise
                want *= 4  # the packed bytes read so far stop inside a long run: read more
                continue
        try:
            r = _R(body)
            form_version = r.u("B")
            r.u("I")  # plugin info size
            plugins = [r.ws() for _ in range(r.u("B"))]
            light = [r.ws() for _ in range(r.u("H"))] if form_version >= 78 else []
            return SavePlugins(h, form_version, plugins, light)
        except (struct.error, IndexError, SaveError):
            if want >= min(ulen, PLUGINS_MAX) or len(body) < want:
                raise SaveError("the plugin list runs past the end of the save") from None
            want *= 4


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
    blocks: dict[int, bytes] = {}

    def table(pos: int, count: int) -> int:
        for _ in range(count):
            t, n = struct.unpack_from("<II", body, pos)
            if pos + 8 + n > len(body):
                raise SaveError(f"global data block {t} runs past the end")
            if t == 1001:
                blocks[t] = body[pos + 8:pos + 8 + n]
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
                sorted(((n, c, b) for n, (c, b) in by_type.items()), key=lambda x: -x[2]), blocks.get(1001, b""))


PAPYRUS_VERSION = 6
INSTANCE_SIZE = 20
UNDEFINED_MAX = 0.1  # more instances than this naming undefined scripts means the layout was misread


def papyrus(block: bytes) -> Papyrus:
    """Scripts and script instances from a save's Papyrus block. SaveError for anything malformed: every count
    must fit in the block and every index must point into the string table. Instances of a script the save
    doesn't define (left by a removed mod) are counted and listed in `undefined`; more than 10 % of them means
    the block was misread, which is a SaveError too."""
    try:
        return _papyrus(block)
    except SaveError:
        raise
    except (struct.error, IndexError) as e:
        raise SaveError(f"damaged Papyrus block: {e}") from e


def _papyrus(block: bytes) -> Papyrus:
    r = _R(block)
    version = r.u("H")
    if version != PAPYRUS_VERSION:
        raise SaveError(f"Papyrus block version {version}: only version {PAPYRUS_VERSION} (SE) is read")
    n_strings = r.u("I")
    if n_strings * 2 > len(block) - r.p:  # each string takes at least its 2-byte length
        raise SaveError(f"the Papyrus string table claims {n_strings} strings, more than the block holds")
    strings = [r.ws() for _ in range(n_strings)]

    def name(i: int) -> str:
        if i >= n_strings:
            raise SaveError(f"a Papyrus name index ({i}) points past the string table ({n_strings} strings)")
        return strings[i]

    n_scripts = r.u("I")
    if n_scripts * 12 > len(block) - r.p:
        raise SaveError(f"the Papyrus block claims {n_scripts} scripts, more than it holds")
    scripts: list[str] = []
    for _ in range(n_scripts):
        script = name(r.u("I"))
        name(r.u("I"))  # the script's parent type
        members = r.u("I")
        if members * 8 > len(block) - r.p:
            raise SaveError(f"script {script} claims {members} members, more than the block holds")
        for _ in range(members):
            name(r.u("I"))
            name(r.u("I"))
        scripts.append(script)
    n_inst = r.u("I")
    if n_inst * INSTANCE_SIZE > len(block) - r.p:
        raise SaveError(f"the Papyrus block claims {n_inst} script instances, more than it holds")
    defined = set(scripts)
    instances: dict[str, int] = {}
    for k in range(n_inst):
        (i,) = struct.unpack_from("<I", block, r.p + k * INSTANCE_SIZE + 8)
        script = name(i)
        instances[script] = instances.get(script, 0) + 1
    undefined = sorted(n for n in instances if n not in defined)
    stray = sum(instances[n] for n in undefined)
    if stray > UNDEFINED_MAX * n_inst:
        raise SaveError(f"{stray} of {n_inst} script instances name scripts the save doesn't define "
                        f"(e.g. {undefined[0]}): the Papyrus block was not read correctly")
    return Papyrus(version, n_strings, scripts, instances, undefined)




@dataclass
class ScriptData:
    """Every script instance's variables from a save's Papyrus block."""
    definitions: dict[str, tuple[str, list[tuple[str, str]]]]   # lower-case script -> (lower-case parent, [(member, type)])
    instances: dict[int, str]                                    # instance id -> script name
    values: dict[int, tuple[str, list]]                          # instance id -> (state, values in member order)

    def members(self, script: str) -> list[tuple[str, str]]:
        """A script's members with its parents' first, in the order a saved instance stores its values."""
        chain: list[str] = []
        cur = script.lower()
        while cur and cur in self.definitions and cur not in chain:
            chain.append(cur)
            cur = self.definitions[cur][0]
        out: list[tuple[str, str]] = []
        for name in reversed(chain):
            out += self.definitions[name][1]
        return out


def script_data(block: bytes) -> ScriptData:
    """Read the Papyrus block up to the end of the script instances' data (SE layout, checked on a live
    save with 56,980 instances: after the instances come the references (12 bytes each), the array table
    (id, element type, a type name for object arrays, length), a u32, the active scripts (5 bytes each),
    then one data record per instance: id, a flag byte (bit 2: one more u32), the state's name, a u32, and
    the variables as type byte + value). A value is None, a bool, int, float or text, ("object", type,
    handle) or ("array", type, id). SaveError for anything malformed."""
    try:
        return _script_data(block)
    except SaveError:
        raise
    except (struct.error, IndexError) as e:
        raise SaveError(f"damaged Papyrus block: {e}") from e


def _script_data(block: bytes) -> ScriptData:
    r = _R(block)
    version = r.u("H")
    if version != PAPYRUS_VERSION:
        raise SaveError(f"Papyrus block version {version}: only version {PAPYRUS_VERSION} (SE) is read")
    n_strings = r.u("I")
    if n_strings * 2 > len(block) - r.p:
        raise SaveError(f"the Papyrus string table claims {n_strings} strings, more than the block holds")
    strings = [r.ws() for _ in range(n_strings)]

    def name(i: int) -> str:
        if i >= n_strings:
            raise SaveError(f"a Papyrus name index ({i}) points past the string table ({n_strings} strings)")
        return strings[i]

    definitions: dict[str, tuple[str, list[tuple[str, str]]]] = {}
    for _ in range(r.u("I")):
        script, parent = name(r.u("I")), name(r.u("I"))
        count = r.u("I")
        if count * 8 > len(block) - r.p:
            raise SaveError(f"script {script} claims {count} members, more than the block holds")
        definitions[script.lower()] = (parent.lower(), [(name(r.u("I")), name(r.u("I"))) for _ in range(count)])
    n_inst = r.u("I")
    if n_inst * INSTANCE_SIZE > len(block) - r.p:
        raise SaveError(f"the Papyrus block claims {n_inst} script instances, more than it holds")
    instances: dict[int, str] = {}
    for _ in range(n_inst):
        ident = r.u("Q")
        instances[ident] = name(r.u("I"))
        r.p += 8
    n_refs = r.u("I")
    r.p += 12 * n_refs
    for _ in range(r.u("I")):                       # array table
        r.u("Q")
        if r.u("B") in (1, 11):
            r.u("I")
        r.u("I")
    r.u("I")
    n_active = r.u("I")                             # active scripts, 5 bytes each (read the count first:
    r.p += 5 * n_active                             # `r.p += 5 * r.u(...)` would add to the old position)
    if r.p > len(block):
        raise SaveError("the Papyrus tables run past the end of the block")
    values: dict[int, tuple[str, list]] = {}
    for _ in range(n_inst):
        ident = r.u("Q")
        if ident not in instances:
            raise SaveError("script data for an instance the save doesn't list: the Papyrus block was not read correctly")
        flag = r.u("B")
        state = name(r.u("I"))
        r.u("I")
        if flag & 0x04:
            r.u("I")
        count = r.u("I")
        if count * 5 > len(block) - r.p:
            raise SaveError(f"an instance of {instances[ident]} claims {count} variables, more than the block holds")
        vals: list = []
        for _ in range(count):
            t = r.u("B")
            if t == 0:
                r.u("I")
                vals.append(None)
            elif t == 1:
                kind = name(r.u("I"))
                vals.append(("object", kind, r.u("Q")))
            elif t == 2:
                vals.append(name(r.u("I")))
            elif t == 3:
                vals.append(r.u("i"))
            elif t == 4:
                vals.append(r.f())
            elif t == 5:
                vals.append(bool(r.u("I")))
            elif t == 11:
                kind = name(r.u("I"))
                vals.append(("array", kind, r.u("Q")))
            elif 12 <= t <= 15:
                vals.append(("array", t, r.u("Q")))
            else:
                raise SaveError(f"unknown Papyrus value type {t} in {instances[ident]}")
        values[ident] = (state, vals)
    return ScriptData(definitions, instances, values)
