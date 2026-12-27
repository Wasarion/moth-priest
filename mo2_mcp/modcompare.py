"""compare_mods: what changes when one installed mod takes another one's place.

Pure comparison code, no MO2: tools.py collects the folders, load order and other mods, and this module compares.
File side: the files of each mod (loose and inside its BSAs), the kinds of content, animations, and which Step
tools a file change asks to rerun. Record and script sides follow below.
"""

from __future__ import annotations

import hashlib
import os
import re
import struct
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import bsa, fileerrors, outputs, pex, records

ARCHIVES = (".bsa", ".ba2")
PLUGINS = (".esp", ".esm", ".esl")
SKIPPED = {"meta.ini"}
CHUNK = 1 << 20


@dataclass
class Entry:
    rel: str          # lower case, "/" separated, relative to Data
    size: int
    bsa: str = ""     # the archive's file name when the file is inside a BSA
    path: str = ""    # the loose file, for hashing


def mod_files(folder: str, unreadable: list[dict[str, str]]) -> dict[str, Entry]:
    """Every file of a mod as the game sees it: loose files (meta.ini and .mohidden left out) and the files inside
    the mod's BSAs. A loose file wins over the same path in the mod's own BSA, as in the game."""
    loose: dict[str, Entry] = {}
    archives: list[str] = []
    for dirpath, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.lower().endswith(".mohidden")]
        for f in files:
            low = f.lower()
            if low.endswith(".mohidden"):
                continue
            full = os.path.join(dirpath, f)
            rel = os.path.relpath(full, folder).replace("\\", "/").lower()
            if rel in SKIPPED:
                continue
            try:
                size = os.path.getsize(full)
            except OSError as e:
                unreadable.append({"file": rel, "error": fileerrors.describe(e)})
                continue
            loose[rel] = Entry(rel, size, "", full)
            if "/" not in rel and low.endswith(".bsa"):
                archives.append(full)
    out: dict[str, Entry] = {}
    for archive in sorted(archives, key=str.lower):
        name = os.path.basename(archive)
        try:
            for e in bsa.read_index(archive):
                out.setdefault(e.path.replace("\\", "/").lower(), Entry(e.path.replace("\\", "/").lower(), e.size, name))
        except (OSError, ValueError) as e:
            unreadable.append({"file": name, "error": fileerrors.describe(e)})
    out.update(loose)
    return out


def _digest(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while block := f.read(CHUNK):
            h.update(block)
    return h.hexdigest()


def _differs(a: Entry, b: Entry) -> bool:
    if a.size != b.size:
        return True
    if a.bsa or a.rel.endswith(ARCHIVES):  # inside an archive: the stored size is all we compare; archives: by contents
        return False
    try:
        return _digest(a.path) != _digest(b.path)
    except OSError:
        return True


def compare_files(old: dict[str, Entry], new: dict[str, Entry]) -> dict[str, list[str]]:
    """Paths added, removed and changed (loose files: size, then content; inside BSAs: stored size), and repacked:
    a loose file on one side, inside the mod's BSA on the other. Their contents aren't compared (a BSA keeps them
    packed), so they are listed apart instead of all showing as changed when an author packs a mod into a BSA."""
    both = set(old) & set(new)
    repacked = sorted(p for p in both if bool(old[p].bsa) != bool(new[p].bsa))
    return {
        "added": sorted(set(new) - set(old)),
        "removed": sorted(set(old) - set(new)),
        "changed": sorted(p for p in both - set(repacked) if _differs(old[p], new[p])),
        "repacked": repacked,
    }


KINDS = ("plugin", "bsa", "mesh", "texture", "script", "skse", "interface", "sound", "music", "menu", "inifile",
         "facegen", "animation", "string")


def _kind(rel: str) -> str | None:
    top, _, rest = rel.partition("/")
    ext = os.path.splitext(rel)[1]
    if "facegendata" in rel:
        return "facegen"
    if "/" not in rel:
        if ext in PLUGINS:
            return "plugin"
        if ext in ARCHIVES:
            return "bsa"
        if ext == ".ini":
            return "inifile"
        return None
    if top == "mcm" and rel.startswith("mcm/config/") and rel.endswith("/config.json"):
        return "menu"
    if ext == ".hkx":
        return "animation"
    if top == "skse" and rest.startswith("plugins/"):
        if ext == ".dll":  # SKSE loads only the DLLs right in Plugins, not ones in subfolders
            return "skse" if rest.count("/") == 1 else None
        return "inifile" if ext == ".ini" else None
    if top == "strings" or rel.startswith("interface/translations/"):
        return "string"
    if ext == ".pex" or top == "scripts":
        return "script"
    if top == "meshes" and ext == ".nif":
        return "mesh"
    if top == "textures" and ext == ".dds":
        return "texture"
    if top == "interface":
        return "interface"
    if top == "music":
        return "music"
    if top == "sound":
        return "sound"
    return None


def content_kinds(files: Iterable[str], menu_scripts: bool = False) -> set[str]:
    """The kinds of content in these paths, in MO2's Content-column categories (files inside BSAs count too).
    menu_scripts: a script of the mod extends SkyUI's SKI_ConfigBase (an MCM)."""
    kinds = {k for k in (_kind(r) for r in files) if k}
    if menu_scripts:
        kinds.add("menu")
    return kinds


def _first(rel: str, marker: str, depth: int) -> str | None:
    """The path up to `depth` folders after `marker`, e.g. the OAR mod folder."""
    i = rel.find(marker)
    if i < 0:
        return None
    parts = rel[i + len(marker):].split("/")
    if len(parts) <= depth:
        return None
    return rel[:i + len(marker)] + "/".join(parts[:depth])


def animation_changes(diff: dict[str, list[str]]) -> dict[str, list[str]]:
    """Animation-related paths among the changes: behaviour files, animations, OAR/DAR folders, Nemesis/Pandora
    patch folders."""
    paths = sorted(set(diff.get("added", [])) | set(diff.get("removed", [])) | set(diff.get("changed", []))
                   | set(diff.get("repacked", [])))
    behaviors, anims, oar, engine = [], [], set(), set()
    for rel in paths:
        for marker, depth in (("/openanimationreplacer/", 1), ("/dynamicanimationreplacer/_customconditions/", 1)):
            folder = _first(rel, marker, depth)
            if folder:
                oar.add(folder)
        if rel.startswith(("nemesis_engine/", "pandora_engine/")):
            folder = _first(rel, "_engine/mod/", 1)
            if folder:
                engine.add(folder)
        if rel.endswith(".hkx"):
            name = rel.rsplit("/", 1)[-1]
            (behaviors if "/behaviors/" in rel or "behavior" in name else anims).append(rel)
    return {"behaviors": behaviors, "animations": anims, "oar_dar": sorted(oar), "engine_patches": sorted(engine)}


RERUN_TOOLS = ("pgpatcher", "xlodgen", "texgen", "dyndolod", "pandora")
GRASS = ("meshes/landscape/grass/", "textures/landscape/grass/")


def file_reruns(paths: Iterable[str]) -> dict[str, list[str]]:
    """For each Step tool, the changed paths that ask for a rerun (same rules as check_outputs; plus the grass
    cache for grass models and textures)."""
    # Plugin files themselves are left out: the record types that changed in them decide (record_reruns).
    paths = sorted(p for p in set(paths) if not ("/" not in p and p.endswith(PLUGINS)))
    out = {kind: [p for p in paths if outputs.relevant(kind, p)] for kind in RERUN_TOOLS}
    out["grass"] = [p for p in paths if p.startswith(GRASS)]
    return out


# -- records -------------------------------------------------------------------------------------------------------

FLAG_ESM, FLAG_ESL = 0x1, 0x200
GRASS_TYPES = {"GRAS", "LTEX", "LAND"}
PLACED_LOD = {"REFR"}  # placed objects: they count only when one in a worldspace changed (RecordDiff.exterior_refs)
SELF = "<this mod>"  # stands for either side's own plugins when fields are compared (a renamed plugin)


@dataclass
class RecordDiff:
    plugins: dict[str, list[str]]
    headers: list[dict[str, Any]]
    by_type: dict[str, dict[str, int]]
    examples: dict[str, list[dict[str, str]]]
    own_removed: list[dict[str, str]]
    renumbered: list[dict[str, str]]
    quests: dict[str, list[str]]
    changed_types: set[str]
    matched_by_editor_id: int
    # for dependents(): not reported
    scanner: records.Scanner | None = None
    old_names: set[str] = field(default_factory=set)
    new_names: set[str] = field(default_factory=set)
    bad_keys: dict[int, str] = field(default_factory=dict)  # old own records removed or renumbered -> EditorID
    new_changed: dict[int, tuple[str, str]] = field(default_factory=dict)  # new side's added/changed: key -> (type, EditorID)
    exterior_refs: bool = False  # a placed object in a worldspace was added, removed or changed (object LOD)


def _header_info(path: str) -> tuple[int, float]:
    """The plugin's header flags and form version (HEDR)."""
    with open(path, "rb") as f:
        head = f.read(24 + 64)
    (flags,) = struct.unpack_from("<I", head, 8)
    version = struct.unpack_from("<f", head, 30)[0] if head[24:28] == b"HEDR" else 0.0
    return flags, round(version, 2)


def _label(scan: records.Scanner, key: int) -> str:
    return f"{scan.owner_names[key >> 24]}:{key & 0xFFFFFF:06X}"


def compare_records(old: list[records.Source], new: list[records.Source]) -> RecordDiff:
    """Records of one mod's plugins against another's. Overrides of master records match by FormID (resolved to
    the master's name); records a side adds itself match by EditorID across the side."""
    old_names = {s.name.lower() for s in old}
    new_names = {s.name.lower() for s in new}
    kept = sorted(n.name for n in new if n.name.lower() in old_names)
    added = [n.name for n in new if n.name.lower() not in old_names]
    removed = [o.name for o in old if o.name.lower() not in new_names]
    renamed = [f"{removed[0]} → {added[0]}"] if len(removed) == 1 and len(added) == 1 else []
    plugins = {"kept": kept, "added": [] if renamed else added, "removed": [] if renamed else removed, "renamed": renamed}

    # Records without an EditorID are matched by object ID within the same plugin (or its renamed successor).
    role = {n.lower(): n.lower() for n in kept}
    if renamed:
        role[removed[0].lower()] = role[added[0].lower()] = "<renamed>"
    scan = records.Scanner(list(old) + list(new))
    sides = []
    for first, srcs, own in ((0, old, old_names), (len(old), new, new_names)):
        overrides: dict[int, records.Version] = {}
        owned: dict[str, tuple[int, records.Version]] = {}
        for i in range(first, first + len(srcs)):
            for key, ver in scan.versions(i, scan.keys(i)).items():
                owner = scan.owner_names[key >> 24]
                if owner in own:
                    match = ver.edid.lower() or f"#{role.get(owner, owner)}:{key & 0xFFFFFF:06X}"
                    owned[match] = (key, ver)
                else:
                    overrides[key] = ver
        sides.append((overrides, owned))
    (o_over, o_own), (n_over, n_own) = sides

    cmp_sources = [records.Source(s.name, s.path, s.official, [SELF if m in old_names | new_names else m for m in s.masters],
                                 s.localized) for s in scan.sources]

    def differs(a: records.Version, b: records.Version) -> bool:
        if a.deleted != b.deleted:
            return True
        return any(not records.same_field(t, a, b, cmp_sources) for t in (set(a.fields) | set(b.fields)) - records.SKIP_FIELDS)

    by_type: dict[str, dict[str, int]] = {}
    examples: dict[str, list[dict[str, str]]] = {"added": [], "removed": [], "changed": []}
    quests: dict[str, list[str]] = {"added": [], "removed": [], "changed": []}

    new_changed: dict[int, tuple[str, str]] = {}
    outside: set[int] = set()  # placed objects that sit in a worldspace, on either side
    for i in range(len(scan.sources)):
        outside |= scan.in_worlds(i, b"REFR")
    exterior = False

    def note(kind: str, ver: records.Version, key: int) -> None:
        nonlocal exterior
        if ver.sig in PLACED_LOD and key in outside:
            exterior = True
        by_type.setdefault(ver.sig, {"added": 0, "removed": 0, "changed": 0})[kind] += 1
        if kind != "removed":
            new_changed[key] = (ver.sig, ver.edid)
        examples[kind].append({"type": ver.sig, "editor_id": ver.edid, "form_id": _label(scan, key)})
        if ver.sig == "QUST":
            quests[kind].append(ver.edid or _label(scan, key))

    for ver in list(o_over.values()) + [v for _, v in o_own.values()] + list(n_over.values()) + [v for _, v in n_own.values()]:
        by_type.setdefault(ver.sig, {"added": 0, "removed": 0, "changed": 0})
    for key in sorted(set(o_over) | set(n_over)):
        a, b = o_over.get(key), n_over.get(key)
        if a and b:
            if differs(a, b):
                note("changed", b, key)
        elif b:
            note("added", b, key)
        elif a:
            note("removed", a, key)
    own_removed, renumbered, bad_keys, by_edid = [], [], {}, 0
    for match in sorted(set(o_own) | set(n_own)):
        a, b = o_own.get(match), n_own.get(match)
        if a and b:
            (ka, va), (kb, vb) = a, b
            if va.edid:
                by_edid += 1
            if (ka & 0xFFFFFF) != (kb & 0xFFFFFF):
                renumbered.append({"editor_id": va.edid, "old": _label(scan, ka), "new": _label(scan, kb)})
                bad_keys[ka] = va.edid
            if differs(va, vb):
                note("changed", vb, kb)
        elif b:
            note("added", b[1], b[0])
        elif a:
            note("removed", a[1], a[0])
            own_removed.append({"editor_id": a[1].edid, "form_id": _label(scan, a[0]), "type": a[1].sig})
            bad_keys[a[0]] = a[1].edid

    headers = []
    pairs = [(o, n) for o in old for n in new if o.name.lower() == n.name.lower()]
    if renamed:
        pairs.append((next(o for o in old if o.name == removed[0]), next(n for n in new if n.name == added[0])))
    for o, n in pairs:
        try:
            (of, ov), (nf, nv) = _header_info(o.path), _header_info(n.path)
        except (OSError, struct.error):
            continue
        om, nm = set(o.masters[:-1]), set(n.masters[:-1])
        headers.append({"old": o.name, "new": n.name, "masters_added": sorted(nm - om), "masters_removed": sorted(om - nm),
                        "esm_added": bool(nf & FLAG_ESM and not of & FLAG_ESM), "esm_removed": bool(of & FLAG_ESM and not nf & FLAG_ESM),
                        "esl_added": bool(nf & FLAG_ESL and not of & FLAG_ESL), "esl_removed": bool(of & FLAG_ESL and not nf & FLAG_ESL),
                        "form_version": [ov, nv] if ov != nv else ov})
    changed_types = {t for t, c in by_type.items() if any(c.values())}
    return RecordDiff(plugins, headers, by_type, examples, own_removed, renumbered, quests, changed_types, by_edid,
                      scan, old_names, new_names, bad_keys, new_changed, exterior)


def dependents(diff: RecordDiff, others: list[records.Source]) -> list[dict[str, Any]]:
    """Other enabled plugins that have one of the old side's plugins as a master: masters the new side no longer
    has, and overrides of the old side's own records that the new side removed or renumbered."""
    scan = diff.scanner
    out: list[dict[str, Any]] = []
    if scan is None:
        return out
    for src in others:
        if src.name.lower() in diff.old_names | diff.new_names:
            continue
        needs = [m for m in src.masters[:-1] if m in diff.old_names]
        if not needs:
            continue
        scan.sources.append(src)
        keys = scan.keys(len(scan.sources) - 1)
        broken = sorted({diff.bad_keys[k] or _label(scan, k) for k in keys if k in diff.bad_keys})
        out.append({"plugin": src.name, "missing_masters": [m for m in needs if m not in diff.new_names],
                    "broken_overrides": sum(1 for k in keys if k in diff.bad_keys), "examples": broken})
    return out


def record_reruns(diff: RecordDiff) -> dict[str, list[str]]:
    """Step tools whose output depends on the record types that changed."""
    out: dict[str, list[str]] = {}
    xlodgen = sorted(diff.changed_types & (outputs.LOD_GROUPS | {"LAND"}))  # terrain LOD
    dyndolod = sorted(diff.changed_types & (outputs.LOD_GROUPS | (PLACED_LOD if diff.exterior_refs else set())))
    if xlodgen:
        out["xlodgen"] = xlodgen
    if dyndolod:
        out["dyndolod"] = dyndolod
    grass = sorted(diff.changed_types & GRASS_TYPES)
    if grass:
        out["grass"] = grass
    return out


# -- scripts and new-game signs ------------------------------------------------------------------------------------

def compare_scripts(old: dict[str, bytes], new: dict[str, bytes]) -> dict[str, Any]:
    """Compiled scripts by name (lower case): added, removed, and changed with what changed in them."""
    out: dict[str, Any] = {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)), "changed": [],
                           "unreadable": []}
    for name in sorted(set(old) & set(new)):
        if old[name] == new[name]:
            continue
        try:
            a, b = pex.read(old[name]), pex.read(new[name])
        except pex.PexError as e:
            out["unreadable"].append({"script": name, "error": fileerrors.describe(e)})
            continue
        change: dict[str, Any] = {"script": name,
                                  "properties_added": sorted(set(b.properties) - set(a.properties)),
                                  "properties_removed": sorted(set(a.properties) - set(b.properties)),
                                  "states_added": sorted(set(b.states) - set(a.states)),
                                  "states_removed": sorted(set(a.states) - set(b.states))}
        if a.parent != b.parent:
            change["parent_changed"] = [a.parent, b.parent]
        out["changed"].append(change)
    for name in out["added"]:  # a new script that can't be read is worth knowing too
        try:
            pex.read(new[name])
        except pex.PexError as e:
            out["unreadable"].append({"script": name, "error": fileerrors.describe(e)})
    out["added"] = [n for n in out["added"] if not any(u["script"] == n for u in out["unreadable"])]
    return out


def new_game_signs(diff: RecordDiff, scripts: dict[str, Any], dependents: list[dict[str, Any]],
                   still_provided: set[str] | frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """Warning signs that swapping the mod on an existing save could break it. Signs, not verdicts: the author's
    notes decide. still_provided: lower-case script names the game or another mod still provides (a script the mod
    stops shipping but the game still has is not removed for a save)."""
    signs: list[dict[str, Any]] = []

    def add(sign: str, why: str, examples: list[str]) -> None:
        if examples:
            signs.append({"sign": sign, "why": why, "examples": examples})

    add("records removed", "Saves keep references to the mod's own records; removed ones leave broken references.",
        [x["editor_id"] or x["form_id"] for x in diff.own_removed])
    add("records renumbered", "Same record, new FormID (often after compacting for ESL): saves still point at the old "
        "FormID.", [f"{x['editor_id']} ({x['old']} → {x['new']})" for x in diff.renumbered])
    add("scripts removed", "Saves keep running script instances; a script nothing provides any more leaves orphaned "
        "data.", [x for x in scripts.get("removed", []) if x not in still_provided])
    add("script properties or states removed", "Saved script data no longer fits the script.",
        [f"{c['script']}: {', '.join(c['properties_removed'] + [f'state {s}' for s in c['states_removed']])}"
         for c in scripts.get("changed", []) if c["properties_removed"] or c["states_removed"]])
    add("quests changed", "Running quests keep their old state in a save; quest changes often need a new game or a "
        "quest reset.", [f"{kind}: {q}" for kind in ("added", "removed", "changed") for q in diff.quests.get(kind, [])])
    add("patches broken", "Other plugins in the list point at records the new version removed or renumbered.",
        [f"{d['plugin']}: {', '.join(d['examples'][:5])}" + (f" (+{len(d['examples']) - 5} more)" if len(d["examples"]) > 5 else "")
         for d in dependents if d["broken_overrides"]])
    return signs


def save_use(save_scripts: Iterable[str], old_scripts: Iterable[str], limit: int | None = None) -> dict[str, Any]:
    """How many of the old mod's scripts the save knows (its Papyrus script table); examples cut to limit."""
    known = {s.lower() for s in save_scripts}
    used = sorted(s for s in {x.lower() for x in old_scripts} if s in known)
    return {"uses": len(used), "examples": used if limit is None else used[:limit]}


def _source_index(scan: records.Scanner, src: records.Source) -> int:
    for i, known in enumerate(scan.sources):
        if known.name.lower() == src.name.lower():
            return i
    scan.sources.append(src)
    return len(scan.sources) - 1


def record_conflicts(diff: RecordDiff, others: list[records.Source], order: dict[str, int], new_order: dict[str, int]
                     ) -> list[dict[str, Any]]:
    """For each record the new side adds or changes, the other plugins that override it too and who wins, with the
    new side's plugins at their simulated load-order places (order / new_order: lower-case plugin name -> place)."""
    scan = diff.scanner
    if scan is None or not diff.new_changed:
        return []
    by_key: dict[int, list[str]] = {}
    wanted = set(diff.new_changed)
    for src in others:
        if src.name.lower() in diff.old_names | diff.new_names:
            continue
        for key in scan.keys(_source_index(scan, src), wanted):
            if scan.owner_names[key >> 24] != src.name.lower():  # the plugin that defines the record isn't a conflict
                by_key.setdefault(key, []).append(src.name)
    owner_of_new: dict[int, str] = {}
    for i, src in enumerate(scan.sources):
        if src.name.lower() in diff.new_names:
            for key in scan.keys(i, wanted):
                owner_of_new[key] = src.name
    out = []
    for key, names in sorted(by_key.items()):
        mine = owner_of_new.get(key, "")
        place = new_order.get(mine.lower(), 1 << 30)
        last = max(names, key=lambda n: order.get(n.lower(), -1))
        winner = last if order.get(last.lower(), -1) > place else mine
        sig, edid = diff.new_changed[key]
        out.append({"record": f"{sig} {edid or _label(scan, key)}", "also_in": names,
                    "result": "wins" if winner == mine else "loses", "winner": winner})
    return out


def script_bytes(folder: str, files: dict[str, Entry], unreadable: list[dict[str, str]]) -> dict[str, bytes]:
    """The mod's compiled scripts (loose or in its BSAs) by lower-case script name."""
    out: dict[str, bytes] = {}
    indexes: dict[str, dict[str, bsa.BsaEntry]] = {}
    for rel, entry in files.items():
        if not rel.endswith(".pex"):
            continue
        name = rel.rsplit("/", 1)[-1][:-4]
        try:
            if entry.bsa:
                archive = os.path.join(folder, entry.bsa)
                if archive not in indexes:
                    indexes[archive] = {e.path.replace("\\", "/").lower(): e for e in bsa.read_index(archive)}
                out[name] = bsa.read_file(archive, indexes[archive][rel])
            else:
                with open(entry.path, "rb") as f:
                    out[name] = f.read()
        except (OSError, ValueError, KeyError) as e:
            unreadable.append({"file": rel, "error": fileerrors.describe(e)})
    return out


def simulate_order(active: list[str], old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
    """The load order with the new mod's plugins in place of the old mod's: a plugin with the same name takes the
    old one's place, a single renamed plugin takes its predecessor's place, others load last. Returns the order and
    what was assumed."""
    old_l = {n.lower() for n in old}
    new_by = {n.lower(): n for n in new}
    renamed = (new[0] if len(old) == 1 and len(new) == 1 and old[0].lower() != new[0].lower() else "")
    out, used = [], set()
    for name in active:
        low = name.lower()
        if low in new_by and low not in old_l:
            continue  # the new mod is enabled already: its plugins are placed below
        if low in old_l:
            if low in new_by:
                out.append(new_by[low]); used.add(low)
            elif renamed:
                out.append(renamed); used.add(renamed.lower())
            continue
        out.append(name)
    rest = [n for n in new if n.lower() not in used]
    out += rest
    assumptions = []
    if used & {n.lower() for n in new if n.lower() in old_l}:
        assumptions.append("Plugins with the same name take the old plugins' load-order places.")
    if renamed and renamed.lower() in used:
        assumptions.append(f"{renamed} takes the load-order place of {old[0]}.")
    if rest:
        why = (" (the old mod's plugins have no load-order place: it is disabled)"
               if not any(n.lower() in old_l for n in active) else "")
        assumptions.append(f"{', '.join(rest)} load last{why}; LOOT may sort them elsewhere.")
    return out, assumptions


_HOME = re.compile(r"([A-Za-z]:[\\/]Users[\\/]|/home/|/Users/)[^\\/]+", re.IGNORECASE)


def scrub(text: str, roots: list[str]) -> str:
    """An error text without personal paths: paths under the given folders become relative, and any user folder
    is hidden."""
    for root in sorted((r for r in roots if r), key=len, reverse=True):
        for variant in {root, root.replace("\\", "/"), root.replace("/", "\\")}:
            text = re.sub(re.escape(variant.rstrip("\\/")) + r"[\\/]?", "", text, flags=re.IGNORECASE)
    return _HOME.sub(lambda m: m.group(1) + "<user>", text)
