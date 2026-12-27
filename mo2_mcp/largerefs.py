"""Large references: which plugins break Skyrim's large reference system, and how.

A worldspace record (WRLD) lists "large references" per cell (RNAM). The game keeps their full models loaded out to
uLargeRefLODGridSize and hides their LOD while they show. When the rules below are broken, the LOD is not hidden:
texture flicker between the full model and its LOD, objects vanishing between the two distances, or full models
that never load ("large reference bugs").

The rules follow DynDOLOD's documentation by sheson ("Large References", "Large Reference Bug Fix Explained"):
- a reference is large when the master (ESM-flagged) plugin that adds it lists it in its WRLD's RNAM;
- any override by a plugin that is not a master triggers the bugs (an ESL-flagged .esp is not a master);
- so does the Initially Disabled flag, on the reference or through its enable parent;
- so does a base record that is no longer a static (STAT) or moveable static (MSTT, which needs flag 0x4);
- a reference moved to another cell than the one it was added in triggers bugs of its own.
The RNAM layout is xEdit's (wbWorldLargeRefs): per cell, int16 Y, int16 X, a uint32 count, then per reference a
FormID, int16 Y and int16 X.

The idea of a check outside the LOD generator came from lodlite (EasyLod) by Mentally0Unstable; no code was taken.
Plugins are read directly; no MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field

from . import fileerrors, records

FLAG_ESM = 0x1
FLAG_INITIALLY_DISABLED = 0x800
XESP_OPPOSITE = 0x1             # enable parent flag: the reference has the opposite state of its parent
WORLD_CHILDREN, CELL_CHILDREN, PERSISTENT, TEMPORARY = 1, 6, 8, 9
STATIC_BASES = {"STAT", "MSTT"}
MSTT_LARGE_FLAG = 0x4           # MSTT DATA flags: needed for a large reference (DynDOLOD: "DATA - Flags 0x4")
RULES = {
    "overrides": "overrides large references but isn't a master (ESM-flagged) plugin",
    "initially_disabled": "sets large references Initially Disabled",
    "enable_parent": "gives large references an enable parent that leaves them initially disabled",
    "base_not_static": "makes large references use a base record that isn't a static (STAT or MSTT)",
    "mstt_flag": "takes flag 0x4 off the moveable statics large references use",
    "moved": "moves large references to another cell",
}


def is_master(src: records.Source, flags: int) -> bool:
    """A master to the game: the ESM flag, or a .esm or .esl file (the game treats those as masters)."""
    return bool(flags & FLAG_ESM) or src.name.lower().endswith((".esm", ".esl"))


def header_flags(path: str) -> int:
    with fileerrors.open_shared(path) as f:
        head = f.read(24)
    return struct.unpack_from("<I", head, 8)[0] if len(head) >= 12 and head[:4] == b"TES4" else 0


def parse_rnam(values: list[bytes]) -> list[tuple[int, int, int]]:
    """RNAM subrecords -> (FormID as written, cell x, cell y) per listed reference."""
    out: list[tuple[int, int, int]] = []
    for v in values:
        if len(v) < 8:
            continue
        (count,) = struct.unpack_from("<I", v, 4)
        count = min(count, (len(v) - 8) // 8)
        for k in range(count):
            fid, y, x = struct.unpack_from("<Ihh", v, 8 + 8 * k)
            out.append((fid, x, y))
    return out


@dataclass
class Seen:
    """One plugin's copy of a large reference."""
    plugin: int
    pos: int
    cell: int | None           # key of the cell it sits in (from the cell children group's label)


@dataclass
class Plugin:
    worlds: dict[int, int] = field(default_factory=dict)                 # WRLD key -> record offset
    refs: dict[int, Seen] = field(default_factory=dict)                  # large ref key -> its copy here
    cells: dict[int, int] = field(default_factory=dict)                  # CELL key -> record offset (world cells)
    cell_world: dict[int, int] = field(default_factory=dict)             # CELL key -> WRLD key


def _keyer(owners: list[int]):
    """FormIDs as written in a plugin -> record keys, given the plugin's owner numbers."""
    last = len(owners) - 1

    def key(form_id: int) -> int:
        return owners[min(form_id >> 24, last)] << 24 | (form_id & 0xFFFFFF)
    return key


def walk(scan: records.Scanner, i: int, large: set[int] | None) -> Plugin:
    """Pass over one plugin: its WRLD records (large=None: only those, world children skipped), or the copies of the
    given large references with the cells they sit in."""
    data, start, owners = scan.load(i)
    key = _keyer(owners)
    out = Plugin()
    stack: list[tuple[int, int, int]] = []
    pos, end = start, len(data)
    while pos + 24 <= end:
        while stack and pos >= stack[-1][0]:
            stack.pop()
        kind = bytes(data[pos:pos + 4])
        (size,) = struct.unpack_from("<I", data, pos + 4)
        if kind == b"GRUP":
            label, gtype = struct.unpack_from("<Ii", data, pos + 8)
            top_other = gtype == 0 and bytes(data[pos + 8:pos + 12]) != b"WRLD"
            if top_other or (large is None and gtype == WORLD_CHILDREN):
                pos += max(size, 24)  # nothing for us in there (a damaged size of 0 still moves on)
                continue
            stack.append((pos + size, gtype, label))
            pos += 24
            continue
        (form_id,) = struct.unpack_from("<I", data, pos + 12)
        if kind == b"WRLD":
            out.worlds[key(form_id)] = pos
        elif large is not None:
            world = next((key(lb) for _, gt, lb in reversed(stack) if gt == WORLD_CHILDREN), None)
            if kind == b"CELL" and world is not None:
                k = key(form_id)
                out.cells[k] = pos
                out.cell_world[k] = world
            elif kind == b"REFR":
                k = key(form_id)
                if k in large:
                    parent = next((lb for _, gt, lb in reversed(stack) if gt in (CELL_CHILDREN, PERSISTENT, TEMPORARY)),
                                  None)
                    out.refs[k] = Seen(i, pos, key(parent) if parent is not None else None)
        pos += 24 + size
    return out


@dataclass
class Finding:
    plugin: int
    rule: str
    ref: int
    cell: int | None


@dataclass
class Result:
    large: dict[int, tuple[int, int, int]]          # ref key -> (WRLD key, x, y) as listed by its master
    findings: list[Finding]
    masters: dict[int, bool]                        # plugin -> is a master
    lists_not_own: dict[int, int]                   # master plugin -> references it lists that it doesn't add
    non_master_lists: dict[int, int]                # non-master plugin -> references it lists (the game ignores them)
    world_names: dict[int, str]
    cell_grid: dict[int, tuple[int, int]]
    cell_world: dict[int, int]
    scan: records.Scanner = field(repr=False)


def find(sources: list[records.Source], progress=None) -> Result:
    scan = records.Scanner(sources)
    flags = [header_flags(s.path) for s in sources]
    master = {i: is_master(s, flags[i]) for i, s in enumerate(sources)}
    by_name = {s.name.lower(): i for i, s in enumerate(sources)}

    # 1. The large reference lists, from every plugin's WRLD records.
    large: dict[int, tuple[int, int, int]] = {}
    lists_not_own: dict[int, int] = {}
    non_master_lists: dict[int, int] = {}
    world_names: dict[int, str] = {}
    for i, src in enumerate(sources):
        if progress:
            progress(src.name)
        p = walk(scan, i, None)
        if not p.worlds:
            continue
        owners = scan.owners_of(i)
        key = _keyer(owners)
        own = owners[-1]
        for wk, v in scan.versions(i, p.worlds).items():
            if v.edid:
                world_names.setdefault(wk, v.edid)
            for fid, x, y in parse_rnam(v.fields.get("RNAM", [])):
                k = key(fid)
                if not master[i]:
                    non_master_lists[i] = non_master_lists.get(i, 0) + 1
                elif k >> 24 != own:
                    lists_not_own[i] = lists_not_own.get(i, 0) + 1
                else:
                    large.setdefault(k, (wk, x, y))

    # 2. Every plugin's copy of those references, and the world cells they sit in.
    copies: dict[int, list[Seen]] = {}
    cell_pos: dict[int, tuple[int, int]] = {}      # cell key -> (plugin, offset) of the first copy
    cell_world: dict[int, int] = {}
    wanted = set(large)
    for i, src in enumerate(sources):
        if progress:
            progress(src.name)
        p = walk(scan, i, wanted)
        for k, seen in p.refs.items():
            copies.setdefault(k, []).append(seen)
        for ck, cpos in p.cells.items():
            cell_pos.setdefault(ck, (i, cpos))
            cell_world.setdefault(ck, p.cell_world[ck])

    # 3. Every copy's record, and the records the copies point to (base, enable parent).
    got: dict[tuple[int, int], records.Version] = {}     # (ref key, plugin) -> that plugin's copy
    for i in range(len(sources)):
        offsets = {k: s.pos for k, ss in copies.items() for s in ss if s.plugin == i}
        if offsets:
            for k, v in scan.versions(i, offsets).items():
                got[(k, i)] = v
    points: set[int] = set()
    for (k, i), v in got.items():
        key = _keyer(scan.owners_of(i))
        for t in ("NAME", "XESP"):
            raw = v.fields.get(t, [b""])[0]
            if len(raw) >= 4:
                points.add(key(struct.unpack_from("<I", raw)[0]))
    pointed: dict[int, records.Version] = {}
    for i in range(len(sources)):
        if points:
            pointed.update(scan.versions(i, scan.keys(i, points)))

    def disabled_through_parent(v: records.Version) -> bool:
        xesp = v.fields.get("XESP", [b""])[0]
        if len(xesp) < 5:
            return False
        parent = pointed.get(_keyer(scan.owners_of(v.plugin))(struct.unpack_from("<I", xesp)[0]))
        if parent is None:
            return False
        return bool(parent.flags & FLAG_INITIALLY_DISABLED) != bool(xesp[4] & XESP_OPPOSITE)

    def introduced_by(chain: list[records.Version], holds) -> int | None:
        """The plugin that brought a condition the winning copy has: the first copy of the run that ends the chain."""
        if not chain or not holds(chain[-1]):
            return None
        j = len(chain) - 1
        while j > 0 and holds(chain[j - 1]):
            j -= 1
        return chain[j].plugin

    # 4. The rules.
    findings: list[Finding] = []
    for k, ss in copies.items():
        first = ss[0]
        owner_index = by_name.get(scan.owner_names[k >> 24])
        if owner_index is None or first.plugin != owner_index:
            continue  # the plugin that adds it isn't loaded or comes later: nothing to judge
        for s in ss[1:]:
            if not master[s.plugin]:
                findings.append(Finding(s.plugin, "overrides", k, first.cell))
            if s.cell is not None and first.cell is not None and s.cell != first.cell:
                findings.append(Finding(s.plugin, "moved", k, first.cell))
        chain = [got[(k, s.plugin)] for s in ss if (k, s.plugin) in got]
        if not chain:
            continue
        by = introduced_by(chain, lambda v: bool(v.flags & FLAG_INITIALLY_DISABLED))
        if by is not None:
            findings.append(Finding(by, "initially_disabled", k, first.cell))
        else:
            by = introduced_by(chain, disabled_through_parent)
            if by is not None:
                findings.append(Finding(by, "enable_parent", k, first.cell))
        v = chain[-1]
        name = v.fields.get("NAME", [b""])[0]
        base = pointed.get(_keyer(scan.owners_of(v.plugin))(struct.unpack_from("<I", name)[0])) if len(name) >= 4 else None
        if base is not None:
            if base.sig not in STATIC_BASES:
                findings.append(Finding(base.plugin, "base_not_static", k, first.cell))
            elif base.sig == "MSTT":
                data = base.fields.get("DATA", [b""])[0]
                if data and not data[0] & MSTT_LARGE_FLAG:
                    findings.append(Finding(base.plugin, "mstt_flag", k, first.cell))

    # Grid of the cells named in findings.
    cell_grid: dict[int, tuple[int, int]] = {}
    need: dict[int, dict[int, int]] = {}
    for f in findings:
        if f.cell is not None and f.cell in cell_pos:
            i, cpos = cell_pos[f.cell]
            need.setdefault(i, {})[f.cell] = cpos
    for i, offsets in need.items():
        for ck, v in scan.versions(i, offsets).items():
            xy = _grid(v)
            if xy is not None:
                cell_grid[ck] = xy
    return Result(large, findings, master, lists_not_own, non_master_lists, world_names, cell_grid, cell_world, scan)


def _grid(v: records.Version) -> tuple[int, int] | None:
    raw = v.fields.get("XCLC", [b""])[0]
    return struct.unpack_from("<ii", raw) if len(raw) >= 8 else None


def new_references(scan: records.Scanner, i: int) -> int:
    """Placed references a plugin adds (its own FormIDs): what may need care when it is ESM-flagged."""
    data, start, owners = scan.load(i)
    own, n = owners[-1], 0
    placed = {p.encode() for p in records.PLACED}
    last = len(owners) - 1
    for _, kind, form_id in records.walk(data, start, len(data)):
        if kind in placed and owners[min(form_id >> 24, last)] == own:
            n += 1
    return n


# -- the game's settings ----------------------------------------------------------------------------------------
_SETTING = re.compile(r"^\s*(\w+)\s*=\s*([^;#\r\n]*)")


def ini_values(paths: list[str], names: set[str]) -> dict[str, tuple[str, str]]:
    """The values of the named settings (lower case) in these INI files, later files winning: name -> (value, file)."""
    out: dict[str, tuple[str, str]] = {}
    for path in paths:
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                lines = f.readlines()
        except OSError:
            continue
        for line in lines:
            m = _SETTING.match(line)
            if m and m.group(1).lower() in names:
                out[m.group(1).lower()] = (m.group(2).strip(), os.path.basename(path))
    return out


def workarounds_line(log_path: str) -> str | None:
    """The last 'Large reference bugs workarounds: ...' line of DynDOLOD's log."""
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            hits = [line.strip() for line in f if "Large reference bugs workarounds:" in line]
    except OSError:
        return None
    return hits[-1] if hits else None
