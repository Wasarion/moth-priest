"""Dated copies of a profile's list files and game INIs, made before a tool changes them.

Each backup is a folder <root>/<YYYY-MM-DD HHMMSS> <tool>/ holding the files as they were, plus backup.json
(time, tool, profile, and each file's name, size and SHA-256). The folder holds the files Load Order Library
takes, so it can be uploaded as it is. A backup is written into "<name>.partial" and renamed when complete;
nothing here ever deletes or overwrites a finished backup. No MO2 import.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
import time
from typing import Any

PROFILE_FILES = ("modlist.txt", "plugins.txt", "loadorder.txt", "archives.txt")
INI_FILES = ("Skyrim.ini", "SkyrimPrefs.ini", "SkyrimCustom.ini")
META = "backup.json"
PARTIAL = ".partial"
MAX_LIST = 50


def _existing(folder: str, names: tuple[str, ...]) -> list[str]:
    try:
        present = {n.lower(): n for n in os.listdir(folder)}
    except OSError:
        return []
    out = []
    for n in names:
        real = present.get(n.lower())
        if real and os.path.isfile(os.path.join(folder, real)):
            out.append(os.path.join(folder, real))
    return out


def sources(profile_dir: str, ini_dir: str) -> list[str]:
    """The files a backup holds that exist now: the profile's lists first, then the game INIs."""
    return _existing(profile_dir, PROFILE_FILES) + _existing(ini_dir, INI_FILES)


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_meta(folder: str) -> dict[str, Any] | None:
    try:
        with open(os.path.join(folder, META), encoding="utf-8") as f:
            meta = json.load(f)
        return meta if isinstance(meta, dict) and isinstance(meta.get("files"), list) else None
    except (OSError, ValueError):
        return None


def listing(root: str) -> list[dict[str, Any]]:
    """Every finished backup, newest first."""
    out = []
    try:
        names = os.listdir(root)
    except OSError:
        return []
    for n in names:
        folder = os.path.join(root, n)
        if n.endswith(PARTIAL) or not os.path.isdir(folder):
            continue
        meta = _read_meta(folder)
        if meta is None:
            continue
        try:  # a hand-edited or damaged backup.json is skipped, never allowed to block new backups
            stamp = float(meta.get("time", 0))
            files = [f for f in meta["files"] if isinstance(f, dict) and isinstance(f.get("name"), str)]
            out.append({"name": n, "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stamp)),
                        "tool": str(meta.get("tool", "")), "profile": str(meta.get("profile", "")),
                        "files": [f["name"] for f in files], "bytes": sum(int(f.get("bytes", 0)) for f in files),
                        "_t": stamp})
        except (TypeError, ValueError, OverflowError, OSError):
            continue
    out.sort(key=lambda x: (x["_t"], x["name"]), reverse=True)
    for x in out:
        del x["_t"]
    return out


# backups.py's own file calls, so tests can stand in for them here without touching the rest of the process
_exists = os.path.exists
_copy = shutil.copy2
_rename = os.rename


def make(root: str, files: list[str], tool: str, profile: str, now: float) -> tuple[str, bool]:
    """Back up `files` into a new folder under `root`. Returns (folder name, created): when every file is
    byte-identical to the newest backup, no folder is made and that backup's name is returned."""
    key = sorted((os.path.basename(p).lower(), _sha(p)) for p in files)
    newest = listing(root)
    if newest:
        meta = _read_meta(os.path.join(root, newest[0]["name"])) or {"files": []}
        kept = sorted((str(f.get("name", "")).lower(), f.get("sha256")) for f in meta["files"] if isinstance(f, dict))
        if kept == key:
            return newest[0]["name"], False
    os.makedirs(root, exist_ok=True)
    base = f"{time.strftime('%Y-%m-%d %H%M%S', time.localtime(now))} {tool}"
    name, k = base, 1
    while True:
        if not _exists(os.path.join(root, name)) and not _exists(os.path.join(root, name + PARTIAL)):
            try:
                os.makedirs(os.path.join(root, name + PARTIAL))
                break
            except FileExistsError:  # another call took this name after we looked
                pass
        k += 1
        name = f"{base} ({k})"
    tmp = os.path.join(root, name + PARTIAL)
    try:
        for p in files:
            _copy(p, os.path.join(tmp, os.path.basename(p)))
        # Sizes and hashes of the copies themselves: MO2 may save a list file while it is being copied.
        copies = [os.path.join(tmp, os.path.basename(p)) for p in files]
        entries = [{"name": os.path.basename(c), "bytes": os.path.getsize(c), "sha256": _sha(c)} for c in copies]
        with open(os.path.join(tmp, META), "w", encoding="utf-8") as f:
            json.dump({"time": now, "tool": tool, "profile": profile, "files": entries}, f, indent=1)
        while True:
            try:
                _rename(tmp, os.path.join(root, name))
                break
            except OSError:
                if not os.path.exists(os.path.join(root, name)):
                    raise
                # another call finished this name in the same second after we looked: take the next (n)
                k += 1
                name = f"{base} ({k})"
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)  # only the unfinished .partial folder this call made
        raise
    return name, True


def find(root: str, name: str) -> str:
    """The backup named `name`, or the only one whose name starts with it. ValueError otherwise."""
    names = [x["name"] for x in listing(root)]
    if name in names:
        return name
    hits = [n for n in names if n.lower().startswith(name.lower())]
    if len(hits) == 1:
        return hits[0]
    shown = ", ".join(hits[:10] if hits else names[:10]) or "(none)"
    what = f"{len(hits)} backups start with" if hits else "No backup matches"
    raise ValueError(f"{what} \"{name}\". {'Candidates' if hits else 'Newest backups'}: {shown}")


def _lines(path: str | None) -> list[str]:
    if not path:
        return []
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return [ln.rstrip("\r\n") for ln in f]
    except OSError:
        return []


def _modlist(lines: list[str]) -> tuple[list[str], dict[str, bool]]:
    order, state = [], {}
    for ln in lines:
        if ln[:1] in "+-*" and len(ln) > 1:
            order.append(ln[1:])
            state[ln[1:]] = ln[0] != "-"
    return order, state


def _plugins(lines: list[str]) -> tuple[list[str], dict[str, bool]]:
    order, state = [], {}
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        name = s.lstrip("*")
        order.append(name)
        state[name] = s.startswith("*")
    return order, state


def _moved(old: list[str], new: list[str]) -> list[str]:
    both = set(old) & set(new)
    a = [x for x in old if x in both]
    b = [x for x in new if x in both]
    kept = set()
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        kept.update(b[blk.b:blk.b + blk.size])
    return [x for x in b if x not in kept]


def _cap(d: dict[str, list[str]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        if v:
            out[k] = v[:MAX_LIST]
            if len(v) > MAX_LIST:
                out[f"{k}_more"] = len(v) - MAX_LIST
    return out


def _list_diff(old: tuple[list[str], dict[str, bool]], new: tuple[list[str], dict[str, bool]],
               on: str, off: str) -> dict[str, Any]:
    (oo, os_), (no, ns) = old, new
    both = [n for n in no if n in os_]
    return _cap({on: [n for n in both if ns[n] and not os_[n]], off: [n for n in both if os_[n] and not ns[n]],
                 "added": [n for n in no if n not in os_], "removed": [n for n in oo if n not in ns],
                 "moved": _moved(oo, no)})


def _ini(lines: list[str]) -> dict[tuple[str, str], tuple[str, str, str]]:
    out: dict[tuple[str, str], tuple[str, str, str]] = {}
    section = ""
    for ln in lines:
        s = ln.strip()
        if not s or s[0] in ";#":
            continue
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip()
            continue
        if "=" in s:
            k, v = s.split("=", 1)
            out[(section.lower(), k.strip().lower())] = (section, k.strip(), v.strip())
    return out


def _ini_diff(old: list[str], new: list[str]) -> dict[str, Any]:
    a, b = _ini(old), _ini(new)
    return _cap({"changed": [f"[{b[k][0]}] {b[k][1]}: {a[k][2]} -> {b[k][2]}" for k in b if k in a and a[k][2] != b[k][2]],
                 "added": [f"[{b[k][0]}] {b[k][1]} = {b[k][2]}" for k in b if k not in a],
                 "removed": [f"[{a[k][0]}] {a[k][1]} = {a[k][2]}" for k in a if k not in b]})


def compare(folder: str, files: list[str]) -> dict[str, Any]:
    """What differs between a backup folder and the current `files` (from sources())."""
    now = {os.path.basename(p).lower(): p for p in files}
    then: dict[str, str] = {}
    for n in os.listdir(folder):
        if n != META:
            then[n.lower()] = os.path.join(folder, n)
    out: dict[str, Any] = {}
    mods = _list_diff(_modlist(_lines(then.get("modlist.txt"))), _modlist(_lines(now.get("modlist.txt"))),
                      "enabled", "disabled")
    if mods:
        out["mods"] = mods
    plugins = _list_diff(_plugins(_lines(then.get("plugins.txt"))), _plugins(_lines(now.get("plugins.txt"))),
                         "activated", "deactivated")
    if plugins:
        out["plugins"] = plugins
    inis: dict[str, Any] = {}
    for ini in INI_FILES:
        k = ini.lower()
        if k in then or k in now:
            d = _ini_diff(_lines(then.get(k)), _lines(now.get(k)))
            if d:
                inis[os.path.basename(now.get(k) or then[k])] = d
    if inis:
        out["ini"] = inis
    gone = sorted(os.path.basename(then[k]) for k in then if k not in now)
    new = sorted(os.path.basename(now[k]) for k in now if k not in then)
    if gone:
        out["files_gone_now"] = gone
    if new:
        out["files_new_now"] = new
    return out or {"same": True}
