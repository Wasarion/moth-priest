"""Find record conflicts between plugins, field by field, like xEdit's "conflict losers".

For every record that two or more plugins override, the version that wins in game (the last
plugin) is compared with each earlier override, subrecord by subrecord. A change an earlier
plugin made (its value differs from the master's) is "lost" when the winner has another value:
- reverted: the winner carries the master's original value, so the change is simply undone
  (usually a missing patch, e.g. an old mod that brings back vanilla data over USSEP);
- overwritten: the winner has its own, different value (often intended, sometimes not).

Plugins are read directly; no MO2 dependency, so it can be tested outside Mod Organizer.
Comparisons are byte-level with these allowances, so only real differences are reported:
- FormIDs that point to the same plugin through a different master index count as equal;
- lists whose items only changed order count as equal (also FormID lists in one field: KWDA, XCLR);
- unused bytes that plugins fill with leftovers are ignored (see UNUSED);
- positions and rotations of placed references that differ only by rounding count as equal;
- a localized string ID against text counts as equal, and EDID and OFST are not compared.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

from . import fileerrors

FLAG_LOCALIZED = 0x80
FLAG_COMPRESSED = 0x40000
FLAG_DELETED = 0x20
SKIP_FIELDS = {"EDID", "OFST"}  # editor IDs don't matter in game; OFST is an offset table the CK rebuilds
LOCAL_STRINGS = {"FULL", "DESC", "SHRT", "NNAM", "ITXT", "CNAM"}  # may be a 4-byte string ID in localized plugins
PACKED = {"KWDA", "XCLR"}  # one subrecord holding a list of FormIDs (keywords, cell regions)
# Unused bytes the game ignores and plugins fill with leftovers: (record type or "*", field) -> (size, unused offsets).
UNUSED: dict[tuple[str, str], tuple[int, tuple[int, ...]]] = {
    ("*", "CTDA"): (32, (1, 2, 3, 10, 11)),                      # condition: after the operator, after the function
    ("CELL", "XCLC"): (12, (9, 10, 11)),                         # grid: after the land flags
    ("CELL", "XCLL"): (92, (3, 7, 11, 43, 47, 51, 55, 59, 63, 67, 75)),  # lighting: the 4th byte of every colour
    ("NPC_", "DNAM"): (52, (42, 43, 49, 50, 51)),                # player skills: padding
    ("WEAP", "CRDT"): (24, (2, 3, 9, 10, 11, 12, 13, 14, 15, 20, 21, 22, 23)),  # critical data: padding
}


@dataclass
class Source:
    name: str
    path: str
    official: bool = False
    masters: list[str] = field(default_factory=list)  # lower case, then the plugin itself
    localized: bool = False


@dataclass
class Version:
    plugin: int                           # index into the sources
    sig: str
    fields: dict[str, list[bytes]]        # subrecord type -> its values in order
    edid: str = ""
    deleted: bool = False                 # the record has the deleted flag (it has no fields)
    flags: int = 0                        # the record header's flags (persistent, initially disabled, compressed...)


def _header(data: bytes, src: Source) -> int:
    if data[0:4] != b"TES4":
        raise ValueError(f"{src.name} is not a Skyrim plugin (no TES4 header).")
    size, flags = struct.unpack_from("<II", data, 4)
    src.localized = bool(flags & FLAG_LOCALIZED)
    masters, pos, end = [], 24, 24 + size
    while pos + 6 <= end:
        kind = bytes(data[pos:pos + 4])
        (sub,) = struct.unpack_from("<H", data, pos + 4)
        if kind == b"MAST":
            masters.append(bytes(data[pos + 6:pos + 6 + sub]).split(b"\0", 1)[0].decode("cp1252", "replace").lower())
        pos += 6 + sub
    src.masters = masters + [src.name.lower()]
    return end


def probe(src: Source) -> str | None:
    """None if the file can be read as a plugin, else why not."""
    try:
        with fileerrors.open_shared(src.path) as f:
            data = f.read(64 * 1024)  # the header record with the masters; read on if a long list runs past this
            if len(data) < 24:
                return f"{src.name} is too small to be a plugin."
            if 24 + struct.unpack_from("<I", data, 4)[0] > len(data):
                data += f.read()
        _header(data, src)
    except (OSError, ValueError, struct.error) as e:
        return str(e)
    return None


def walk(data: bytes, pos: int, end: int):
    """Yield (offset, signature, FormID) of every record, groups included."""
    while pos + 24 <= end:
        kind = bytes(data[pos:pos + 4])
        (size,) = struct.unpack_from("<I", data, pos + 4)
        if kind == b"GRUP":
            pos += 24  # step into the group
            continue
        (form_id,) = struct.unpack_from("<I", data, pos + 12)
        yield pos, kind, form_id
        pos += 24 + size


class Scanner:
    """Reads plugins once each; keys are integers: owner-plugin number << 24 | object ID."""

    def __init__(self, sources: list[Source]):
        self.sources = sources
        self.owners: dict[str, int] = {}
        self.owner_names: list[str] = []
        self.errors: dict[str, int] = {}  # plugin name -> records that could not be read (damaged data)

    def _owner(self, name: str) -> int:
        n = self.owners.get(name)
        if n is None:
            n = self.owners[name] = len(self.owner_names)
            self.owner_names.append(name)
        return n

    def key(self, master: str, object_id: int) -> int:
        """The key of a record named by its master plugin and object ID."""
        return self._owner(master.lower()) << 24 | (object_id & 0xFFFFFF)

    def owners_of(self, i: int) -> list[int]:
        """The owner number of each of source i's masters, the plugin itself last (its masters must be known)."""
        return [self._owner(m) for m in self.sources[i].masters]

    def load(self, i: int) -> tuple[bytes, int, list[int]]:
        """Source i's bytes, where its records start, and the owner number of each master (the plugin itself last)."""
        src = self.sources[i]
        data = fileerrors.read_shared(src.path)  # in memory: a mapped plugin can't be replaced by xEdit's save
        start = _header(data, src)
        return data, start, [self._owner(m) for m in src.masters]

    def in_worlds(self, i: int, sig: bytes) -> set[int]:
        """Keys of source i's records of this type that sit in a worldspace (in a world's children group), not in
        an interior cell. Only WRLD's top group is entered."""
        data, start, owners = self.load(i)
        last = len(owners) - 1
        out: set[int] = set()
        ends: list[tuple[int, int]] = []  # (end, group type) of the groups we are in
        pos, end = start, len(data)
        while pos + 24 <= end:
            while ends and pos >= ends[-1][0]:
                ends.pop()
            (size,) = struct.unpack_from("<I", data, pos + 4)
            if data[pos:pos + 4] == b"GRUP":
                (gtype,) = struct.unpack_from("<i", data, pos + 12)
                if gtype == 0 and data[pos + 8:pos + 12] != b"WRLD":
                    pos += max(size, 24)  # another top group: nothing in a worldspace there (a damaged size of 0 still moves on)
                    continue
                ends.append((pos + size, gtype))
                pos += 24
                continue
            if data[pos:pos + 4] == sig and any(t == 1 for _, t in ends):
                (form_id,) = struct.unpack_from("<I", data, pos + 12)
                out.add(owners[min(form_id >> 24, last)] << 24 | (form_id & 0xFFFFFF))
            pos += 24 + size
        return out

    def keys(self, i: int, wanted: set[int] | None = None, skip: set[bytes] | None = None,
             only: set[bytes] | None = None) -> dict[int, int]:
        """key -> record offset for the records in source i (only those in wanted, if given; record types
        in skip left out; with only, just those record types)."""
        out: dict[int, int] = {}
        data, start, owners = self.load(i)
        last = len(owners) - 1
        for pos, sig, form_id in walk(data, start, len(data)):
            if (skip and sig in skip) or (only and sig not in only):
                continue
            key = owners[min(form_id >> 24, last)] << 24 | (form_id & 0xFFFFFF)
            if wanted is None or key in wanted:
                out[key] = pos
        return out

    def versions(self, i: int, offsets: dict[int, int]) -> dict[int, Version]:
        src, out = self.sources[i], {}
        with fileerrors.open_shared(src.path) as f:  # shared: xEdit may save over the plugin meanwhile
            for key, pos in offsets.items():
                f.seek(pos)
                head = f.read(24)
                sig = head[:4].decode("ascii", "replace")
                size, flags = struct.unpack_from("<II", head, 4)
                body = b"" if flags & FLAG_DELETED else f.read(size)
                fields: dict[str, list[bytes]] = {}
                try:
                    if body and flags & FLAG_COMPRESSED:
                        body = inflate(body)
                    p, big = 0, None
                    while p + 6 <= len(body):
                        t = body[p:p + 4].decode("ascii", "replace")
                        (n,) = struct.unpack_from("<H", body, p + 4)
                        if t == "XXXX":
                            (big,) = struct.unpack_from("<I", body, p + 6)
                            p += 6 + n
                            continue
                        if big is not None:
                            n, big = big, None
                        fields.setdefault(t, []).append(body[p + 6:p + 6 + n])
                        p += 6 + n
                except (zlib.error, struct.error, ValueError):
                    self.errors[src.name] = self.errors.get(src.name, 0) + 1
                    fields = {}  # damaged record: counted, read as empty
                edid = fields.get("EDID", [b""])[0].split(b"\0", 1)[0].decode("cp1252", "replace")
                out[key] = Version(i, sig, fields, edid, bool(flags & FLAG_DELETED), flags)
        return out


MAX_RECORD = 256 << 20   # no record unpacks to more than this (the largest, navmeshes and worldspace data, are a few MB)


def inflate(body: bytes) -> bytes:
    """A compressed record's data: four bytes with the unpacked size, then zlib data. Never unpacks past that size,
    so a small hostile plugin can't fill the memory; ValueError when the data is longer or shorter than it says."""
    (size,) = struct.unpack_from("<I", body, 0)
    if size > MAX_RECORD:
        raise ValueError(f"record says it unpacks to {size} bytes")
    data = zlib.decompressobj().decompress(body[4:], size + 1)
    if len(data) != size:
        raise ValueError(f"record unpacked to {'more than ' if len(data) > size else ''}{len(data)} bytes, expected {size}")
    return data


PLACED = {"REFR", "ACHR", "PGRE", "PHZD", "PARW", "PBAR", "PBEA", "PCON", "PFLA", "PMIS"}  # placed references


def _close_floats(a: bytes, b: bytes, tolerance: float = 0.01) -> bool:
    """Same position and rotation, give or take rounding (xEdit-saved files often differ in the last digits)."""
    if len(a) != 24 or len(b) != 24:
        return False
    return all(abs(x - y) <= tolerance for x, y in zip(struct.unpack("<6f", a), struct.unpack("<6f", b)))


def _clean(sig: str, t: str, values: list[bytes]) -> list[bytes]:
    rule = UNUSED.get((sig, t)) or UNUSED.get(("*", t))
    if not rule:
        return values
    size, unused = rule
    out = []
    for v in values:
        if len(v) == size:
            b = bytearray(v)
            for k in unused:
                b[k] = 0
            v = bytes(b)
        out.append(v)
    return out


def _same(a: bytes, am: list[str], b: bytes, bm: list[str]) -> bool:
    """Equal, allowing FormID master bytes that differ but name the same plugin."""
    if a == b:
        return True
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x != y and not (x < len(am) and y < len(bm) and am[x] == bm[y]):
            return False
    return True


def _same_list(a: list[bytes], am: list[str], b: list[bytes], bm: list[str]) -> bool:
    if len(a) != len(b):
        return False
    if all(_same(x, am, y, bm) for x, y in zip(a, b)):
        return True
    left = list(b)  # same items in another order?
    for x in a:
        hit = next((k for k, y in enumerate(left) if _same(x, am, y, bm)), None)
        if hit is None:
            return False
        left.pop(hit)
    return True


def same_field(t: str, a: Version | None, b: Version | None, sources: list[Source]) -> bool:
    va = a.fields.get(t, []) if a else []
    vb = b.fields.get(t, []) if b else []
    if va == vb:
        return True
    either = a or b
    sig = either.sig if either else ""
    va, vb = _clean(sig, t, va), _clean(sig, t, vb)
    if va == vb:
        return True
    if t == "DATA" and sig in PLACED and len(va) == len(vb) == 1 and _close_floats(va[0], vb[0]):
        return True
    am = sources[a.plugin].masters if a else []
    bm = sources[b.plugin].masters if b else []
    if t in LOCAL_STRINGS and len(va) == len(vb) == 1:
        loc_a = a is not None and sources[a.plugin].localized and len(va[0]) == 4
        loc_b = b is not None and sources[b.plugin].localized and len(vb[0]) == 4
        if loc_a != loc_b:  # a string ID against text: can't compare, count as equal
            return True
    if t in PACKED and len(va) == len(vb) == 1 and len(va[0]) % 4 == 0 and len(vb[0]) % 4 == 0:
        va = [va[0][k:k + 4] for k in range(0, len(va[0]), 4)]
        vb = [vb[0][k:k + 4] for k in range(0, len(vb[0]), 4)]
    if _same_list(va, am, vb, bm):
        return True
    if t == "VMAD" and len(va) == len(vb) == 1 and sorted(va[0]) == sorted(vb[0]):
        return True  # same scripts and properties, other order
    return False


@dataclass
class Loss:
    key: int
    sig: str
    edid: str
    loser: int
    winner: int
    reverted: list[str]
    overwritten: list[str]


def find_losses(sources: list[Source], focus: set[str] | None = None, signatures: set[str] | None = None,
                include_official: bool = False, progress=None) -> tuple[list[Loss], dict[str, int], Scanner]:
    """Every change an earlier override made that the winning override doesn't keep."""
    scan = Scanner(sources)
    stats = {"plugins_read": 0, "records_compared": 0}
    counts: dict[int, int] = {}
    loser_ok = [include_official or not s.official for s in sources]
    # Pass 1: records overridden by plugins that may be losers (cheap: offsets of headers only).
    for i, src in enumerate(sources):
        if not loser_ok[i]:
            continue
        if progress:
            progress(src.name)
        keys = scan.keys(i)
        own = scan.owners[src.name.lower()]
        for key in keys:
            if key >> 24 != own:
                counts[key] = counts.get(key, 0) + 1
        stats["plugins_read"] += 1
    wanted = set(counts)
    # Pass 2: offsets of those records in every plugin, Bethesda's files included.
    chains: dict[int, list[int]] = {}
    offsets: list[dict[int, int]] = []
    for i, src in enumerate(sources):
        if progress and not loser_ok[i]:
            progress(src.name)
        offs = scan.keys(i, wanted)
        offsets.append(offs)
        for key in offs:
            chains.setdefault(key, []).append(i)
    focus_idx = {i for i, s in enumerate(sources) if focus and s.name.lower() in focus}
    keep: dict[int, list[int]] = {}
    for key, chain in chains.items():
        owner = scan.owner_names[key >> 24]
        overrides = [i for i in chain if sources[i].name.lower() != owner]
        # a loser is an override before the winner: at least two overrides needed
        if len(overrides) < 2 or not any(loser_ok[i] for i in overrides[:-1]):
            continue
        if focus_idx and not focus_idx.intersection(chain):
            continue
        keep[key] = chain
    # Read the versions, one plugin at a time.
    per_plugin: dict[int, dict[int, int]] = {}
    for key, chain in keep.items():
        for i in chain:
            per_plugin.setdefault(i, {})[key] = offsets[i][key]
    versions: dict[int, dict[int, Version]] = {}
    for i, offs in per_plugin.items():
        for key, v in scan.versions(i, offs).items():
            versions.setdefault(key, {})[i] = v
    losses: list[Loss] = []
    for key, chain in keep.items():
        vs = versions[key]
        owner_name = scan.owner_names[key >> 24]
        base = vs[chain[0]] if sources[chain[0]].name.lower() == owner_name else None
        win = vs[chain[-1]]
        if signatures and win.sig not in signatures:
            continue
        stats["records_compared"] += 1
        edid = (base.edid if base else "") or win.edid
        for i in chain:
            v = vs[i]
            if i == chain[-1] or v is base or not loser_ok[i]:
                continue
            reverted, overwritten = [], []
            for t in dict.fromkeys(list(v.fields) + list(win.fields) + (list(base.fields) if base else [])):
                if t in SKIP_FIELDS or same_field(t, v, base, sources):
                    continue  # this plugin didn't change it
                if same_field(t, v, win, sources):
                    continue  # the winner kept the change
                (reverted if same_field(t, win, base, sources) else overwritten).append(t)
            if reverted or overwritten:
                losses.append(Loss(key, win.sig, edid, i, chain[-1], reverted, overwritten))
    return losses, stats, scan


def record_label(loss: Loss, scan: Scanner) -> str:
    owner = scan.owner_names[loss.key >> 24]
    ref = f"{owner}:{loss.key & 0xFFFFFF:06X}"
    return f"{loss.sig} {loss.edid} [{ref}]" if loss.edid else f"{loss.sig} [{ref}]"
