"""The game's own folder and its real Data folder: everything there that isn't the plain game.

MO2 never installs into these folders, but SKSE, the Creation Kit, CKPE, ENB, ReShade and Engine Fixes part 2 do,
and so does anyone who unpacks a mod by hand. What lies there is used in every profile, whatever MO2 shows:
- a DLL with a name Windows looks for first in the program's own folder (dxgi.dll, d3d11.dll, winhttp.dll …) is
  loaded into the game at start;
- a plugin in the real Data folder is always in the load order, a DLL in Data\\SKSE\\Plugins always loaded by SKSE,
  and loose scripts there are used unless a mod has the same file.

This module only reads. Who a file belongs to is judged from its name and the version information inside it, which
any file can claim: it is a good guide, not proof. It also remembers the last check (sizes, times, versions) in the
user's own Moth Priest folder, so the next check can say what was added, removed or changed since.

No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from . import keep
from .peinfo import short_version, version_info

HERE = Path(__file__).resolve().parent
FILE: Path | str | None = None  # set by the tests; None: place()

# Bethesda's own plugins: the base game, its DLCs, Creation Club and AE's resource pack.
OFFICIAL = re.compile(r"^(skyrim|update|dawnguard|hearthfires|dragonborn)\.esm$|^cc.*\.es[ml]$|^_resourcepack\.esl$", re.IGNORECASE)

PROGRAM = (".dll", ".exe", ".asi")
PLUGIN = (".esp", ".esm", ".esl")

# The plain game as Steam or GOG installs it (lower case).
GAME = ["skyrimse.exe", "skyrimselauncher.exe", "bink2w64.dll", "steam_api64.dll", "steam_appid.txt",
        "installscript.vdf", "low.ini", "medium.ini", "high.ini", "ultra.ini", "skyrim_default.ini", "skyrim.ccc",
        "galaxy64.dll", "goggame-*", "unins000.*", "screenshot*.png", "data", "skyrim", "_commonredist", "__redist"]

# Owner -> name patterns (lower case). Checked in this order; the game's own names come first.
GROUPS: list[tuple[str, list[str]]] = [
    ("SKSE", ["skse64_loader.exe", "skse64_steam_loader.dll", "skse64_*.dll", "skse64_*.txt", "skse64*.pdb"]),
    ("Creation Kit", ["creationkit.exe", "creationkit.ini", "creationkitcustom.ini", "creationkitprefs.ini",
                      "creationkit.pdb", "flowchartx64.dll", "flowchartx32.dll", "p4com64.dll", "ssce55*.dll",
                      "d3dcompiler_46.dll", "skyrimreservedaddonindexes.txt", "icons.bmp", "toolbar.bmp",
                      "navmesh.bmp", "papyrus compiler", "tools"]),
    ("CKPE", ["ckpe*", "creationkitplatformextended*", "vortex_override_instructions.json"]),
    ("ENB", ["enb*.ini", "enb*.fx", "enb*.fx.ini", "enbseries", "enbcache", "enbhost.exe", "d3dcompiler_46e.dll"]),
    ("ReShade", ["reshade*.ini", "reshade*.log", "reshade-shaders", "reshade-presets"]),
    ("Engine Fixes part 2", ["tbb.dll", "tbbmalloc.dll", "d3dx9_42.dll", "enginefixes_preload.txt"]),
    ("Wrye Bash", ["mopy", "wrye bash*"]),
]

# Words in a file's ProductName (lower case) -> owner, for files whose name says nothing (proxy DLLs).
PRODUCTS = [("creation kit platform extended", "CKPE"), ("enbseries", "ENB"), ("reshade", "ReShade"),
            ("skse", "SKSE"), ("engine fixes", "Engine Fixes part 2")]

# DLL names Windows takes from the program's own folder before its system folder: a file with one of these names
# in the game folder is loaded into the game (or the Creation Kit) at start.
LOADED = {"dxgi.dll", "d3d11.dll", "d3d12.dll", "d3d9.dll", "dinput8.dll", "version.dll", "winhttp.dll", "winmm.dll",
          "wininet.dll", "dsound.dll", "xinput1_3.dll", "xinput1_4.dll", "xinput9_1_0.dll", "d3dx9_42.dll",
          "dbghelp.dll", "opengl32.dll"}

# Things the Creation Kit leaves in the real Data folder (lower case).
CREATION_KIT_DATA = {"source", "scripts.zip", "dialogueviews", "shadercache"}

MAX_FILES = 200_000  # per top-level folder of the real Data folder
_SKSE_DLL = re.compile(r"^skse64_(\d+)_(\d+)_(\d+)\.dll$", re.IGNORECASE)


def _matches(name: str, patterns: list[str]) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, p) for p in patterns)


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} bytes"
    value = n / 1024
    for unit in ("KB", "MB"):
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _when(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def _walk(path: str) -> tuple[int, int, bool]:
    """Files and bytes below a folder, and whether the count stopped at MAX_FILES."""
    files = size = 0
    for root, _, names in os.walk(path):
        for n in names:
            files += 1
            try:
                size += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
            if files >= MAX_FILES:
                return files, size, True
    return files, size, False


def _base_data(name: str, is_dir: bool) -> bool:
    """Part of the base game in Data: official plugins, their archives, the game's own archives, the intro video."""
    low = name.lower()
    if is_dir:
        return low == "video"
    if OFFICIAL.match(low):
        return True
    if low.endswith(".bsa"):
        stem = low[:-4]
        return (stem.startswith("skyrim - ") or stem == "marketplacetextures"
                or bool(OFFICIAL.match(stem + ".esm")) or bool(OFFICIAL.match(stem + ".esl")))
    return False


def _owner(name: str, info: dict[str, str]) -> str:
    if _matches(name, GAME):
        return "Game"
    for group, patterns in GROUPS:
        if _matches(name, patterns):
            return group
    product = info.get("ProductName", "").lower()
    for words, group in PRODUCTS:
        if words in product:
            return group
    return "Unknown"


def _root(game_dir: str) -> list[dict[str, Any]]:
    entries = []
    try:
        names = sorted(os.listdir(game_dir), key=str.lower)
    except OSError:
        return []
    for name in names:
        full = os.path.join(game_dir, name)
        if os.path.isdir(full):
            entries.append({"name": name, "kind": "folder"})
            continue
        try:
            st = os.stat(full)
        except OSError:
            continue
        e: dict[str, Any] = {"name": name, "kind": "file", "size": st.st_size, "mtime": st.st_mtime}
        if name.lower().endswith(PROGRAM):
            info = version_info(full)
            if info.get("fixed_file_version"):
                e["version"] = info["fixed_file_version"]
            if info.get("ProductName"):
                e["product"] = info["ProductName"]
            e["_info"] = info
        entries.append(e)
    return entries


def scan(game_dir: str, data_dir: str, mo2_version: str = "", binary: str = "SkyrimSE.exe") -> dict[str, Any]:
    """What lies in the game folder and the real Data folder. Keys: game_version, attention (list of sentences),
    groups (owner -> entries), data_outside_mo2 (top-level entries of Data that aren't the base game) and state
    (what changes() compares and save() keeps)."""
    attention: list[str] = []
    groups: dict[str, list[dict[str, Any]]] = {}
    root = _root(game_dir)
    by_low = {e["name"].lower(): e for e in root}

    exe = by_low.get(binary.lower(), {})
    exe_version = short_version(exe.get("version", ""))
    game_version = exe_version or short_version(mo2_version)
    if mo2_version and exe_version and short_version(mo2_version) != exe_version:
        attention.append(f"MO2 reports the game as {short_version(mo2_version)}, but {binary} is {exe_version}. "
                         "MO2 reads the version when it starts: restart MO2 after a game update.")

    # SKSE: its DLL must be built for this game version, and its loader must be there.
    skse = {e["name"]: ".".join(m.groups()) for e in root if (m := _SKSE_DLL.match(e["name"]))}
    if skse and game_version:
        if game_version in skse.values():
            for name, built in skse.items():
                if built != game_version:
                    by_low[name.lower()]["note"] = f"SKSE for game {built}, not used by game {game_version}"
        else:
            attention.append(f"SKSE here is built for game {', '.join(sorted(set(skse.values())))} "
                             f"({', '.join(sorted(skse))}), but the game is {game_version}: SKSE won't start. "
                             f"It needs the SKSE build for {game_version} (skse64_{game_version.replace('.', '_')}.dll).")
    if skse and "skse64_loader.exe" not in by_low:
        attention.append("skse64_loader.exe is missing: SKSE's DLL is in the game folder, but not the program that starts it.")
    if not skse and "skse64_loader.exe" in by_low:
        attention.append("skse64_loader.exe is in the game folder without an skse64_<version>.dll: SKSE won't start.")

    for e in root:
        info = e.pop("_info", {})
        name, low = e["name"], e["name"].lower()
        owner = _owner(name, info)
        if e["kind"] == "file" and low in LOADED:
            e["note"] = ("Windows loads a DLL with this name from the program's own folder: it is loaded at start "
                         "by the programs here that ask for it")
            if owner == "Unknown":
                attention.append(f"{name}: Windows loads a DLL with this name into the game at start, and nothing in "
                                 "it says what it is (no known product in its version information).")
        elif owner == "Unknown" and e["kind"] == "file" and low.endswith(".asi"):
            attention.append(f"{name}: an ASI plugin, loaded into the game by an ASI loader (often dinput8.dll) when one is here.")
        elif owner == "Unknown" and e["kind"] == "file" and low.endswith(PROGRAM):
            what = f" ({info['ProductName']})" if info.get("ProductName") else ""
            attention.append(f"{name}{what}: a program file in the game folder that isn't the game or a known tool.")
        groups.setdefault(owner, []).append({k: v for k, v in e.items() if k != "mtime"})

    # The real Data folder.
    outside: list[dict[str, Any]] = []
    try:
        data_names = sorted(os.listdir(data_dir), key=str.lower)
    except OSError:
        data_names = []
    for name in data_names:
        full = os.path.join(data_dir, name)
        is_dir = os.path.isdir(full)
        if _base_data(name, is_dir):
            continue
        low = name.lower()
        if is_dir:
            files, size, capped = _walk(full)
            e = {"name": name, "kind": "folder", "files": files, "size": size}
            if capped:
                e["counted_up_to"] = MAX_FILES
        else:
            try:
                size = os.path.getsize(full)
            except OSError:
                size = 0
            e = {"name": name, "kind": "file", "files": 1, "size": size}
        if low in CREATION_KIT_DATA:
            e["likely"] = "Creation Kit"
        outside.append(e)
        if not is_dir and low.endswith(PLUGIN):
            attention.append(f"Data\\{name}: a plugin in the real Data folder is in the load order of every profile, "
                             "outside MO2's control.")
        if is_dir and low == "skse":
            plugins = os.path.join(full, "Plugins")
            for p in sorted(os.listdir(plugins) if os.path.isdir(plugins) else [], key=str.lower):
                if p.lower().endswith(".dll"):
                    attention.append(f"Data\\SKSE\\Plugins\\{p}: an SKSE plugin in the real Data folder is loaded in "
                                     "every profile, outside MO2's control.")
        if is_dir and low == "scripts":
            pex = sorted((p for p in os.listdir(full) if p.lower().endswith(".pex")), key=str.lower)
            if pex:
                attention.append(f"Data\\Scripts: {len(pex)} loose script(s) in the real Data folder "
                                 f"({', '.join(pex[:5])}{' …' if len(pex) > 5 else ''}), used in every profile "
                                 "unless a mod has the same file; they win over every BSA.")

    state = {"when": time.time(), "game_version": game_version,
             "root": {e["name"].lower(): {k: e[k] for k in ("name", "kind", "size", "mtime", "version") if k in e}
                      for e in root},
             "data": {e["name"].lower(): {k: e[k] for k in ("name", "kind", "files", "size")} for e in outside}}
    return {"game_version": game_version, "attention": attention,
            "groups": {g: groups[g] for g in sorted(groups, key=lambda g: (g != "Game", g == "Unknown", g))},
            "data_outside_mo2": outside, "state": state}


def changes(old: dict[str, Any], new: dict[str, Any]) -> dict[str, list[Any]]:
    """Added, removed and changed entries between two states (Data entries named Data\\<name>)."""
    added: list[str] = []
    removed: list[str] = []
    changed: list[dict[str, str]] = []
    for part, prefix in (("root", ""), ("data", "Data\\")):
        a, b = old.get(part, {}), new.get(part, {})
        added += [prefix + b[k]["name"] for k in b if k not in a]
        removed += [prefix + a[k]["name"] for k in a if k not in b]
        for k in a.keys() & b.keys():
            was, now = a[k], b[k]
            name = prefix + now["name"]
            if part == "data":
                if (was.get("files"), was.get("size")) != (now.get("files"), now.get("size")):
                    changed.append({"name": name, "was": f"{was.get('files')} files, {_size(was.get('size', 0))}",
                                    "now": f"{now.get('files')} files, {_size(now.get('size', 0))}"})
            elif was.get("version", "") != now.get("version", ""):
                changed.append({"name": name, "was": was.get("version", "") or "no version", "now": now.get("version", "") or "no version"})
            elif was.get("size") != now.get("size"):
                changed.append({"name": name, "was": _size(was.get("size", 0)), "now": _size(now.get("size", 0))})
            elif was.get("mtime") != now.get("mtime") and was.get("kind") == "file":
                changed.append({"name": name, "was": f"written {_when(was.get('mtime', 0))}",
                                "now": f"written {_when(now.get('mtime', 0))}"})
    return {"added": sorted(added, key=str.lower), "removed": sorted(removed, key=str.lower),
            "changed": sorted(changed, key=lambda c: c["name"].lower())}


def place(env: Any = None) -> Path:
    """Where the last checks lie: next to kept.json in the user's LOCALAPPDATA\\Moth Priest; without LOCALAPPDATA
    (the tests), next to the plugin."""
    if FILE is not None:
        return Path(FILE)
    local = (os.environ if env is None else env).get("LOCALAPPDATA", "")
    return Path(local) / keep.FOLDER / "game-folder.json" if local else HERE / "game-folder.local.json"


def _key(game_dir: str) -> str:
    return os.path.normcase(os.path.abspath(game_dir))


def _all() -> dict[str, Any]:
    try:
        found = json.loads(place().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    games = found.get("games") if isinstance(found, dict) else None
    return games if isinstance(games, dict) else {}


def load(game_dir: str) -> dict[str, Any] | None:
    """The last remembered check of this game folder, or None (none yet, or the file can't be read)."""
    found = _all().get(_key(game_dir))
    return found if isinstance(found, dict) else None


def save(game_dir: str, state: dict[str, Any]) -> None:
    """Remember this check for this game folder. Raises OSError when the file can't be written."""
    games = _all()
    games[_key(game_dir)] = state
    target = place()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps({"games": games}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, target)
