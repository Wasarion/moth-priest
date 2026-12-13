"""Which world cells two or more plugins edit (cell overlaps).

The idea and the map links come from Modmapper by Tyler Hallada (modmapper.com,
github.com/thallada/modmapper-web), which shows every cell edit of every Skyrim SE mod on Nexus
as a heatmap. No code was taken: this module reads the plugins itself, with records.py.

Plugins keep cells in nested groups. Exterior cells sit inside their worldspace's group
(world children, labelled with the worldspace's FormID); each cell's placed references, landscape
and navmeshes sit in a cell children group labelled with the cell's FormID. Walking the groups
tells us, for every plugin, which cells it carries and what it puts in them.

A plugin that edits anything in a cell (a reference, the landscape, a navmesh) has to carry the
cell record too, so "carries the cell" is what counts as editing it, as on Modmapper. Whether the
plugin also changes the cell record itself (lighting, water, owner...) is checked against the
master's version of the record.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from urllib.parse import quote

from . import outputs, records

WORLD_CHILDREN = 1                 # group types (UESP: Skyrim mod file format, Groups)
CELL_CHILDREN, PERSISTENT, TEMPORARY = 6, 8, 9
EXTERIOR_BLOCKS = {4, 5}
PLACED = {s.encode() for s in records.PLACED}
MODMAPPER = "https://modmapper.com/"
MODMAPPER_WORLD = "tamriel"       # Modmapper's map shows Skyrim's main worldspace only


def generated(name: str) -> bool:
    """Plugins LOD tools make from the load order itself (Occlusion.esp, DynDOLOD.esp/.esm): they carry almost every
    exterior cell, so counting them would make every cell look shared."""
    n = name.lower()
    return n in outputs.GENERATED or (n.startswith("dyndolod") and n.endswith(outputs.PLUGIN_EXT))


@dataclass
class Touch:
    """What one plugin puts in one cell."""
    plugin: int                     # index into the sources
    cell_pos: int = -1              # offset of the plugin's CELL record (-1: only its children were found)
    refs_new: int = 0               # placed references the plugin adds
    refs_changed: int = 0           # placed references of other plugins it changes
    land: bool = False              # carries the cell's landscape (LAND)
    navmesh: int = 0                # navmeshes (NAVM)


@dataclass
class Cell:
    key: int                        # the cell's record key (records.Scanner)
    world: int | None = None        # key of its worldspace; None for an interior cell
    touches: list[Touch] = field(default_factory=list)


@dataclass
class PluginCells:
    cells: dict[int, Touch] = field(default_factory=dict)       # cell key -> what the plugin puts there
    worlds: dict[int, int | None] = field(default_factory=dict)  # cell key -> worldspace key
    world_pos: dict[int, int] = field(default_factory=dict)    # worldspace key -> offset of the plugin's WRLD record
    persistent: set[int] = field(default_factory=set)          # the worldspaces' persistent cells


def scan_plugin(scan: records.Scanner, i: int) -> PluginCells:
    """Walk one plugin's groups and note every cell it carries or puts something in."""
    data, start, owners = scan.load(i)
    last, own = len(owners) - 1, owners[-1]

    def key(form_id: int) -> int:
        return owners[min(form_id >> 24, last)] << 24 | (form_id & 0xFFFFFF)

    out = PluginCells()
    stack: list[tuple[int, int, int]] = []  # (end offset, group type, label) of the groups we are in
    pos, end = start, len(data)
    while pos + 24 <= end:
        while stack and pos >= stack[-1][0]:
            stack.pop()
        kind = bytes(data[pos:pos + 4])
        (size,) = struct.unpack_from("<I", data, pos + 4)
        if kind == b"GRUP":
            label, gtype = struct.unpack_from("<Ii", data, pos + 8)
            stack.append((pos + size, gtype, label))
            pos += 24
            continue
        (form_id,) = struct.unpack_from("<I", data, pos + 12)
        world = next((key(lb) for _, gt, lb in reversed(stack) if gt == WORLD_CHILDREN), None)
        if kind == b"WRLD":
            out.world_pos[key(form_id)] = pos
        elif kind == b"CELL":
            k = key(form_id)
            out.cells.setdefault(k, Touch(i)).cell_pos = pos
            out.worlds[k] = world
            if world is not None and stack and stack[-1][1] == WORLD_CHILDREN:
                out.persistent.add(k)  # straight in the world's group, not in a block: the persistent cell
        elif kind in PLACED or kind in (b"LAND", b"NAVM"):
            parent = next((lb for _, gt, lb in reversed(stack) if gt in (CELL_CHILDREN, PERSISTENT, TEMPORARY)), None)
            if parent is not None:
                k = key(parent)
                t = out.cells.setdefault(k, Touch(i))
                out.worlds.setdefault(k, world)
                if kind == b"LAND":
                    t.land = True
                elif kind == b"NAVM":
                    t.navmesh += 1
                elif key(form_id) >> 24 == own:
                    t.refs_new += 1
                else:
                    t.refs_changed += 1
        pos += 24 + size
    return out


def grid(version: records.Version | None) -> tuple[int, int] | None:
    """An exterior cell's x, y from its XCLC field."""
    v = version.fields.get("XCLC", [b""])[0] if version else b""
    return struct.unpack_from("<ii", v) if len(v) >= 8 else None


def changed_fields(version: records.Version, master: records.Version | None, sources: list[records.Source]) -> list[str]:
    """Fields of a cell record that differ from the master's (empty: an identical copy)."""
    if master is None:
        return []
    names = (set(version.fields) | set(master.fields)) - records.SKIP_FIELDS
    return sorted(t for t in names if not records.same_field(t, master, version, sources))


def record_notes(c: Cell, res: Result, sources: list[records.Source]) -> tuple[dict[int, str], set[int]]:
    """For each plugin that carries the cell: what it does to the cell record, compared with the version just before
    it in the load order (Bethesda's included) and with the master ('' means the same as both). Also the plugins
    whose copy is the same as the version of their own masters that loads last: what xEdit's Quick Auto Clean
    removes as an ITM, if nothing else of the plugin is in the cell."""
    master = res.masters.get(c.key)
    chain = sorted(res.earlier.get(c.key, []) + [(t.plugin, res.versions[(t.plugin, c.key)]) for t in c.touches
                                                 if (t.plugin, c.key) in res.versions], key=lambda x: x[0])
    touching = {t.plugin for t in c.touches}
    out: dict[int, str] = {}
    same_as_masters: set[int] = set()
    prev: records.Version | None = None
    for n, (i, v) in enumerate(chain):
        if i in touching:
            if master is None:
                out[i] = "master not loaded"
            elif v is master:
                out[i] = "new"
            else:
                own = changed_fields(v, prev or master, sources)
                reverts = [f for f in own if records.same_field(f, master, v, sources)]
                changed = [f for f in own if f not in reverts]
                kept = [f for f in changed_fields(v, master, sources) if f not in own]
                parts = []
                if changed:
                    parts.append(f"changed: {', '.join(changed)}")
                if reverts:
                    parts.append(f"reverts earlier changes: {', '.join(reverts)}")
                if kept:
                    parts.append(f"keeps earlier changes: {', '.join(kept)}")
                out[i] = "; ".join(parts)
                own_masters = set(sources[i].masters[:-1])
                base = next((w for j, w in reversed(chain[:n]) if sources[j].name.lower() in own_masters), master)
                if not changed_fields(v, base, sources):
                    same_as_masters.add(i)
        prev = v
    return out, same_as_masters


def modmapper_cell(x: int, y: int) -> str:
    return f"{MODMAPPER}?cell={quote(f'{x},{y}', safe='')}"


def modmapper_mod(nexus_id: int) -> str:
    return f"{MODMAPPER}?game=skyrimspecialedition&mod={nexus_id}"


@dataclass
class Result:
    cells: list[Cell]                       # cells touched by min_plugins or more plugins
    versions: dict[tuple[int, int], records.Version]  # (plugin, cell key) -> that plugin's cell record
    masters: dict[int, records.Version]     # cell key -> the master's cell record
    world_names: dict[int, str]             # worldspace key -> editor ID
    cells_edited: int                       # cells at least one of the scanned plugins touches
    scan: records.Scanner
    left_out: list[str] = field(default_factory=list)  # generated plugins not counted
    earlier: dict[int, list[tuple[int, records.Version]]] = field(default_factory=dict)  # Bethesda's versions, in order


def find_overlaps(sources: list[records.Source], include_official: bool = False, min_plugins: int = 2,
                  include_generated: bool = False, progress=None) -> Result:
    scan = records.Scanner(sources)
    left_out: list[str] = []
    by_key: dict[int, Cell] = {}
    world_pos: dict[int, tuple[int, int]] = {}   # worldspace key -> (plugin, offset), the first plugin found
    persistent: set[int] = set()
    for i, src in enumerate(sources):
        if src.official and not include_official:
            continue
        if generated(src.name) and not include_generated:
            left_out.append(src.name)
            continue
        if progress:
            progress(src.name)
        pc = scan_plugin(scan, i)
        persistent |= pc.persistent
        for wk, wpos in pc.world_pos.items():
            world_pos.setdefault(wk, (i, wpos))
        for k, touch in pc.cells.items():
            c = by_key.setdefault(k, Cell(k, pc.worlds.get(k)))
            if c.world is None:
                c.world = pc.worlds.get(k)
            c.touches.append(touch)
    edited = [c for k, c in by_key.items() if k not in persistent]
    shared = [c for c in edited if len(c.touches) >= min_plugins]

    # The touching plugins' own cell records, then the master's, for grid, editor ID and what changed.
    versions: dict[tuple[int, int], records.Version] = {}
    wanted: dict[int, dict[int, int]] = {}
    for c in shared:
        for t in c.touches:
            if t.cell_pos >= 0:
                wanted.setdefault(t.plugin, {})[c.key] = t.cell_pos
    for i, offsets in wanted.items():
        for k, v in scan.versions(i, offsets).items():
            versions[(i, k)] = v
    # Bethesda's own versions of the shared cells (the master, Update.esm, the DLCs), so each plugin's change can be
    # told from what it only keeps of an earlier plugin's.
    shared_keys = {c.key for c in shared}
    earlier: dict[int, list[tuple[int, records.Version]]] = {}
    if shared_keys and not include_official:
        for i, src in enumerate(sources):
            if not src.official:
                continue
            if progress:
                progress(src.name)
            offsets = scan.keys(i, shared_keys, only={b"CELL"})
            for k, v in scan.versions(i, offsets).items():
                earlier.setdefault(k, []).append((i, v))
    by_name = {s.name.lower(): n for n, s in enumerate(sources)}
    masters: dict[int, records.Version] = {}
    for c in shared:
        owner = by_name.get(scan.owner_names[c.key >> 24])
        if owner is None:
            continue
        v = versions.get((owner, c.key)) or next((v for i, v in earlier.get(c.key, []) if i == owner), None)
        if v is not None:
            masters[c.key] = v

    world_names: dict[int, str] = {}
    for wk, (i, wpos) in world_pos.items():
        v = scan.versions(i, {wk: wpos}).get(wk)
        world_names[wk] = v.edid if v and v.edid else label(scan, wk)
    return Result(shared, versions, masters, world_names, len(edited), scan, left_out, earlier)


def label(scan: records.Scanner, key: int) -> str:
    return f"{scan.owner_names[key >> 24]}:{key & 0xFFFFFF:06X}"
