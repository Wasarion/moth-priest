"""Is generated output out of date? Recognize output mods (Pandora, PGPatcher, xLODGen, TexGen, DynDOLOD, and the newer
LOD tools lodlite, PenguLOD and AnvilLOD), find the files in other mods that changed after the output was made, and
check that the LOD outputs fit together (one LOD system, the right order).

lodlite (EasyLod, by Mentally0Unstable, github.com/YoucefNabil/lodlite) gave the idea of checking that no other LOD
output overrides the one in use; no code was taken.

No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import json
import os
import re
import struct

from .espm import read_plugin

# Order in which the Step guide runs the generators. A later stage's output never makes an earlier one stale
# (TexGen output is new after PGPatcher ran, and that is fine); Pandora stands apart.
STAGE = {"pgpatcher": 0, "xlodgen": 1, "texgen": 2, "dyndolod": 3, "pengulod": 3, "anvillod": 3, "lodlite": 4,
         "pandora": 10}
LABEL = {"pandora": "Pandora", "pgpatcher": "PGPatcher", "xlodgen": "xLODGen (terrain LOD)",
         "texgen": "TexGen", "dyndolod": "DynDOLOD", "pengulod": "PenguLOD", "anvillod": "AnvilLOD",
         "lodlite": "lodlite (EasyLod)"}
WATCHES = {
    "pandora": "behavior and character files under meshes/actors (not plain animations), FNIS lists, "
               "Nemesis and Pandora patches",
    "pgpatcher": "meshes, and parallax, complex material and PBR textures",
    "xlodgen": "plugins with worldspace or object records, landscape and terrain textures, terrain meshes and LOD files",
    "texgen": "meshes and textures of architecture, landscape, plants, trees and LOD",
    "dyndolod": "plugins with worldspace or object records, LOD meshes and textures, terrain files and DynDOLOD rules",
    "pengulod": "plugins with worldspace or object records, LOD meshes and textures, landscape and terrain files",
    "anvillod": "plugins with worldspace or object records, LOD meshes and textures, landscape and terrain files",
    "lodlite": "nothing: lodlite rebuilds what changed by itself before each game start",
}
# LOD systems: TexGen, DynDOLOD and xLODGen work together; lodlite replaces all three; PenguLOD and AnvilLOD are
# LOD generators of their own. Two systems enabled at once fight over the same LOD files.
SYSTEM = {"xlodgen": "TexGen/DynDOLOD/xLODGen", "texgen": "TexGen/DynDOLOD/xLODGen",
          "dyndolod": "TexGen/DynDOLOD/xLODGen", "lodlite": "lodlite", "pengulod": "PenguLOD", "anvillod": "AnvilLOD"}
SELF_UPDATING = {"lodlite"}  # rebuilds itself at each game start: never "out of date"
_NAMED = (("lodlite", "lodlite"), ("pengulod", "pengulod"), ("anvillod", "anvillod"))
PLUGIN_EXT = (".esp", ".esm", ".esl")
LOD_KINDS = ("xlodgen", "dyndolod", "pengulod", "anvillod")
# Top-level record groups that LOD tools read: worldspaces (exterior cells, references, landscape) and base objects
# that can have LOD. A plugin with only quests, interiors, spells... does not change LOD.
LOD_GROUPS = {"WRLD", "STAT", "TREE", "SCOL", "MSTT", "FLOR", "LTEX", "TXST"}
GRACE = 300  # seconds after an output was made in which newer files are taken as part of the same run
_LOD = re.compile(r"[/_]lod[/_.]")
_FNIS_LIST = re.compile(r"fnis_.*_list\.txt$")
_PG_TEXTURE = re.compile(r"(_p|_m|_em|_rmaos|_cnr)\.dds$")
_TEXGEN_DIRS = {"architecture", "landscape", "lod", "plants", "trees", "terrain", "mountains", "rocks"}
GENERATED = {"occlusion.esp"}  # made by xLODGen/DynDOLOD from the load order itself


def _has_dir(root: str, *names: str) -> bool:
    """The folder exists and holds at least one file (the Creation Kit leaves empty textures/terrain folders)."""
    path = _find(root, *names)
    if path is None or not os.path.isdir(path):
        return False
    return any(files for _, _, files in os.walk(path))


def named_kind(name: str) -> str | None:
    """The newer LOD tools, recognized by their output mod's name (their output has no other sure sign)."""
    low = name.lower()
    return next((kind for token, kind in _NAMED if token in low), None)


def detect_kind(root: str, name: str = "") -> str | None:
    """Which generator made this output mod, judged by its content (and, for the newer LOD tools, its name)."""
    try:
        top = [e.lower() for e in os.listdir(root)]
    except OSError:
        return None
    if "lodlite" in top:  # lodlite keeps its large-reference lists in Data\lodlite
        return "lodlite"
    by_name = named_kind(name)
    if by_name is not None:
        return by_name
    if any(n.startswith("dyndolod") and n.endswith(PLUGIN_EXT) for n in top):
        return "dyndolod"
    if "pandora_engine" in top or ("engine.log" in top and "meshes" in top):
        return "pandora"
    if any(n.startswith("pgpatcher") for n in top):
        return "pgpatcher"
    if _has_dir(root, "meshes", "terrain"):
        return "xlodgen"
    if _has_dir(root, "textures", "terrain") or _has_dir(root, "textures", "lod"):
        return "texgen"
    return None


def relevant(kind: str, rel: str) -> bool:
    """Would a change to this file (relative path, '/') matter to this generator? Plugins found here still need
    plugin_matters() for the LOD tools."""
    rel = rel.lower()
    top, _, rest = rel.partition("/")
    ext = os.path.splitext(rel)[1]
    if rest.startswith("terrain/heightmaps/"):  # Community Shaders' terrain shadow maps, not LOD
        return False
    parts = rel.split("/")
    lod_or_terrain = top in ("meshes", "textures") and (_LOD.search(rel) is not None or rest.startswith("terrain/"))
    root_plugin = len(parts) == 1 and ext in PLUGIN_EXT and rel not in GENERATED
    if kind == "pandora":
        if top in ("nemesis_engine", "pandora_engine"):
            return True
        if not rel.startswith("meshes/actors/"):
            return False
        if _FNIS_LIST.search(parts[-1]):
            return True
        return ext == ".hkx" and "/animations/" not in rel
    if kind == "pgpatcher":
        if lod_or_terrain:
            return False
        return (top == "meshes" and ext == ".nif") or (top == "textures" and ext == ".dds" and (
            rest.startswith("pbr/") or _PG_TEXTURE.search(rel) is not None))
    if kind == "texgen":
        return ((top == "meshes" and ext == ".nif") or (top == "textures" and ext == ".dds")) and (
            lod_or_terrain or any(p in _TEXGEN_DIRS for p in parts[1:-1]))
    if kind == "xlodgen":
        return root_plugin or lod_or_terrain or rel.startswith("textures/landscape/")
    if kind in ("dyndolod", "pengulod", "anvillod"):
        return root_plugin or lod_or_terrain or top == "dyndolod"
    return False


def plugin_matters(path: str) -> bool:
    """Does this plugin hold records LOD tools read? Unreadable plugins count as mattering."""
    try:
        return bool(read_plugin(path).top_groups & LOD_GROUPS)
    except (OSError, ValueError, struct.error):
        return True


def _file_time(st: os.stat_result) -> float:
    # A file extracted from an archive keeps its old modified time, but gets a new creation time on Windows.
    return max(st.st_mtime, getattr(st, "st_birthtime", 0.0))


def changed_files(root: str, since: float) -> list[tuple[str, float]]:
    """Files under root (relative, '/') added or changed after `since`.
    MO2's hidden files (*.mohidden) and meta.ini are skipped."""
    out: list[tuple[str, float]] = []
    stack = [("", root)]
    while stack:
        rel, path = stack.pop()
        try:
            it = os.scandir(path)
        except OSError:
            continue
        with it:
            for entry in it:
                name = entry.name
                if name.lower().endswith(".mohidden"):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append((rel + name + "/", entry.path))
                        continue
                    if not rel and name.lower() == "meta.ini":
                        continue
                    t = _file_time(entry.stat(follow_symlinks=False))
                except OSError:
                    continue
                if t > since:
                    out.append((rel + name, t))
    return out


def made_time(root: str) -> float | None:
    """When an output was made: the modified time of its newest file (meta.ini and hidden files left out)."""
    newest = None
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.lower().endswith(".mohidden")]
        for f in files:
            if f.lower().endswith(".mohidden") or (dirpath == root and f.lower() == "meta.ini"):
                continue
            try:
                t = os.path.getmtime(os.path.join(dirpath, f))
            except OSError:
                continue
            newest = t if newest is None or t > newest else newest
    return newest


def _read_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def behavior_patches(root: str) -> dict[str, str]:
    """Nemesis-style (Nemesis_Engine/mod/<code>/info.ini) and Pandora-style (Pandora_Engine/mod/<code>/info.xml)
    patches a mod provides: code -> display name. Folders without one of those files are engine data, not patches."""
    out: dict[str, str] = {}
    for engine, info, pattern in (("nemesis_engine", "info.ini", r"^\s*name\s*=\s*(.+?)\s*$"),
                                  ("pandora_engine", "info.xml", r"<name>\s*(.*?)\s*</name>")):
        mod_dir = _find(root, engine, "mod")
        if mod_dir is None:
            continue
        for code in sorted(os.listdir(mod_dir)):
            info_path = _find(os.path.join(mod_dir, code), info)
            if info_path is None or code.lower() == "pandora":  # Pandora Base is always active
                continue
            m = re.search(pattern, _read_text(info_path), re.MULTILINE)
            out[code.lower()] = m.group(1) if m else code
    return out


def pandora_last_run(root: str) -> list[str] | None:
    """Codes of the patches that were ticked when Pandora last ran (Pandora_Engine/ActiveMods.json)."""
    path = _find(root, "pandora_engine", "activemods.json")
    if path is None:
        return None
    try:
        data = json.loads(_read_text(path))
    except ValueError:
        return None
    return sorted(str(x.get("code", "")).lower() for x in data if isinstance(x, dict) and x.get("active"))


def lod_files(root: str) -> set[str]:
    """The LOD files an output provides (relative, lower case, '/'): terrain and LOD meshes and textures."""
    out: set[str] = set()
    for top in ("meshes", "textures"):
        base = _find(root, top)
        if base is None:
            continue
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if not d.lower().endswith(".mohidden")]
            rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/").lower()
            if not (rel_dir.startswith((top + "/terrain", top + "/lod")) or "/lod" in rel_dir):
                continue
            out.update(f"{rel_dir}/{f.lower()}" for f in files if not f.lower().endswith(".mohidden"))
    return out


def lod_setup(outs: list[tuple[str, str, int, str]]) -> list[dict[str, object]]:
    """How the enabled LOD outputs fit together. outs: (mod, kind, priority, folder), enabled LOD outputs only.
    Each finding names the mods, the files they share and which one wins them, and what to do."""
    lod = [o for o in outs if o[1] in SYSTEM]
    files = {name: lod_files(folder) for name, _, _, folder in lod}
    findings: list[dict[str, object]] = []

    def shared(a: tuple[str, str, int, str], b: tuple[str, str, int, str]) -> dict[str, object]:
        both = files[a[0]] & files[b[0]]
        winner = a if a[2] > b[2] else b
        return {"shared_lod_files": len(both), "wins_them": winner[0], "examples": sorted(both)[:3]}

    systems: dict[str, list[tuple[str, str, int, str]]] = {}
    for o in lod:
        systems.setdefault(SYSTEM[o[1]], []).append(o)
    if len(systems) > 1:
        names = sorted(systems)
        pairs = [(a, b) for i, a in enumerate(lod) for b in lod[i + 1:] if SYSTEM[a[1]] != SYSTEM[b[1]]]
        overlaps = [dict(mods=[a[0], b[0]], **shared(a, b)) for a, b in pairs]
        if "lodlite" in systems:
            others = [o[0] for o in lod if o[1] != "lodlite"]
            fix = ("lodlite replaces TexGen, DynDOLOD and xLODGen output, as its own instructions say: switch "
                   f"{', '.join(others)} off (and DynDOLOD.esm, DynDOLOD.esp and Occlusion.esp), or switch "
                   f"{systems['lodlite'][0][0]} off to keep the other LOD.")
        else:
            fix = ("Keep one tool per kind of LOD (terrain, objects, trees): switch off the output you don't use, or "
                   "make sure the one you want wins the shared files.")
        findings.append({"problem": f"two LOD systems are enabled: {' and '.join(names)}",
                         "overlaps": [o for o in overlaps if o["shared_lod_files"]] or overlaps, "fix": fix})
    for sys_outs in systems.values():
        for i, a in enumerate(sys_outs):
            for b in sys_outs[i + 1:]:
                low, high = (a, b) if STAGE[a[1]] < STAGE[b[1]] else (b, a)
                if STAGE[low[1]] == STAGE[high[1]] or low[2] < high[2]:
                    continue
                overlap = shared(low, high)
                if not overlap["shared_lod_files"]:
                    continue  # the order only matters for files both have
                findings.append(dict(
                    problem=f"{low[0]} ({LABEL[low[1]]}) wins over {high[0]} ({LABEL[high[1]]})",
                    mods=[low[0], high[0]], fix=f"Move {low[0]} above {high[0]} in the mod list: {LABEL[high[1]]} is "
                                                 f"made from {LABEL[low[1]]}'s files and should win them.", **overlap))
    return findings


def _find(root: str, *names: str) -> str | None:
    """root/names... matched case-insensitively; a file or a folder."""
    path = root
    for name in names:
        try:
            match = next((e for e in os.listdir(path) if e.lower() == name.lower()), None)
        except OSError:
            return None
        if match is None:
            return None
        path = os.path.join(path, match)
    return path
