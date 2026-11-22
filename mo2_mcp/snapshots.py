"""Build snapshots: a known-good state of the build (mods, plugins and the winner of every file in the virtual
Data folder), stored as gzip JSON, and the difference between two of them.

"Moved" means the relative order changed: adding one mod shifts every later priority number, so the items that
moved are those outside the longest common order of the items both lists share (difflib). File changes are
grouped by owner (or by old -> new owner), never listed one by one. No MO2 import: mods and plugins come in as
plain dicts, files from a vfs.Vfs.
"""

from __future__ import annotations

import collections
import difflib
import gzip
import json
import os
import re
import zlib
from typing import Any

from . import vfs

VERSION = 1
_FILE = re.compile(r"^(\d{4}-\d\d-\d\d) (\d\d)(\d\d) (.+)\.json\.gz$")


def make(name: str, profile: str, mods: list[dict[str, Any]], plugins: list[dict[str, Any]], index: vfs.Vfs,
         created: str) -> dict[str, Any]:
    files = {path: [srcs[0].owner, srcs[0].size, int(srcs[0].mtime)] for path, srcs in index.files.items()}
    return {"version": VERSION, "name": name, "created": created, "profile": profile,
            "mods": mods, "plugins": plugins, "files": files}


def file_name(created: str, name: str) -> str:
    """'2026-11-22 16:01:33', 'Before grass' -> '2026-11-22 1601 Before grass.json.gz'."""
    return f"{created[:10]} {created[11:13]}{created[14:16]} {name}.json.gz"


def write(path: str, snap: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = json.dumps(snap, separators=(",", ":")).encode("utf-8")
    with open(path, "wb") as f:
        f.write(gzip.compress(data, 6))


def load(path: str) -> dict[str, Any]:
    try:
        with open(path, "rb") as f:
            snap = json.loads(gzip.decompress(f.read()).decode("utf-8"))
    except (OSError, EOFError, ValueError, zlib.error) as e:  # BadGzipFile, JSONDecodeError, UnicodeDecodeError: ValueErrors
        raise ValueError(f"{os.path.basename(path)} is not a readable snapshot ({e}).") from e
    if not isinstance(snap, dict) or snap.get("version") != VERSION:
        raise ValueError(f"{os.path.basename(path)} is not a version {VERSION} snapshot.")
    files = snap.get("files")
    if (not isinstance(snap.get("mods"), list) or not isinstance(snap.get("plugins"), list) or not isinstance(files, dict)
            or any(not isinstance(v, list) or len(v) != 3 for v in files.values())
            or any(not isinstance(m, dict) or "name" not in m for m in snap["mods"] + snap["plugins"])):
        raise ValueError(f"{os.path.basename(path)} is a damaged snapshot (mods, plugins or files are missing or malformed).")
    return snap


def listing(folder: str) -> list[dict[str, Any]]:
    """Snapshots in a folder, newest first. Read from the file names; a file that isn't gzip gets an error."""
    out: list[dict[str, Any]] = []
    try:
        entries = os.listdir(folder)
    except OSError:
        return out
    for entry in entries:
        m = _FILE.match(entry)
        if not m:
            continue
        path = os.path.join(folder, entry)
        row: dict[str, Any] = {"name": m.group(4), "created": f"{m.group(1)} {m.group(2)}:{m.group(3)}", "file": entry,
                               "size_kb": round(os.path.getsize(path) / 1024)}
        try:
            with open(path, "rb") as f:
                if f.read(2) != b"\x1f\x8b":
                    row["error"] = "not a gzip file"
        except OSError as e:
            row["error"] = str(e)
        out.append(row)
    out.sort(key=lambda r: r["created"], reverse=True)
    return out


def find(folder: str, name: str) -> str | None:
    for row in listing(folder):
        if row["name"].lower() == name.strip().lower():
            return os.path.join(folder, row["file"])
    return None


def _moved(old: list[str], new: list[str]) -> list[str]:
    """Items of both lists that are outside their longest common order (in the new order)."""
    both = set(old) & set(new)
    a = [x for x in old if x in both]
    b = [x for x in new if x in both]
    kept: set[str] = set()
    for block in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        kept.update(b[block.b:block.b + block.size])
    return [x for x in b if x not in kept]


def _groups(counter: dict[Any, list[str]], key_names: tuple[str, ...], max_groups: int, examples: int) -> list[dict[str, Any]]:
    rows = []
    for key, paths in sorted(counter.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))):
        keys = key if isinstance(key, tuple) else (key,)
        row: dict[str, Any] = dict(zip(key_names, keys))
        row["files"] = len(paths)
        row["examples"] = sorted(paths)[:examples]
        rows.append(row)
    return rows[:max_groups]


def diff(old: dict[str, Any], new: dict[str, Any], max_groups: int = 30, examples: int = 3) -> dict[str, Any]:
    om = {m["name"]: m for m in old["mods"]}
    nm = {m["name"]: m for m in new["mods"]}
    mods = {
        "added": [{"name": m["name"], "separator": bool(m.get("separator"))} for m in new["mods"] if m["name"] not in om],
        "removed": [{"name": m["name"], "separator": bool(m.get("separator"))} for m in old["mods"] if m["name"] not in nm],
        "enabled": [n for n in nm if n in om and nm[n]["enabled"] and not om[n]["enabled"]],
        "disabled": [n for n in nm if n in om and not nm[n]["enabled"] and om[n]["enabled"]],
        "updated": [{"name": n, "old": om[n].get("version", ""), "new": nm[n].get("version", "")}
                    for n in nm if n in om and om[n].get("version", "") != nm[n].get("version", "")],
        "moved": _moved([m["name"] for m in old["mods"]], [m["name"] for m in new["mods"]]),
    }
    op = {p["name"]: p for p in old["plugins"]}
    np_ = {p["name"]: p for p in new["plugins"]}
    plugins = {
        "added": [n for n in np_ if n not in op],
        "removed": [n for n in op if n not in np_],
        "enabled": [n for n in np_ if n in op and np_[n]["enabled"] and not op[n]["enabled"]],
        "disabled": [n for n in np_ if n in op and not np_[n]["enabled"] and op[n]["enabled"]],
        "moved": _moved(list(op), list(np_)),
        "flags": [{"name": n, "old": op[n].get("flags", ""), "new": np_[n].get("flags", "")}
                  for n in np_ if n in op and op[n].get("flags", "") != np_[n].get("flags", "")],
        "changed_on_disk": [n for n in np_ if n in op and (op[n].get("size"), op[n].get("mtime"))
                            != (np_[n].get("size"), np_[n].get("mtime"))],
    }
    of, nf = old["files"], new["files"]
    winner: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    added: dict[str, list[str]] = collections.defaultdict(list)
    removed: dict[str, list[str]] = collections.defaultdict(list)
    content: dict[str, list[str]] = collections.defaultdict(list)
    for path, (owner, size, mtime) in nf.items():
        before = of.get(path)
        if before is None:
            added[owner].append(path)
        elif before[0] != owner:
            winner[(before[0], owner)].append(path)
        elif (before[1], before[2]) != (size, mtime):
            content[owner].append(path)
    for path, (owner, _, _) in of.items():
        if path not in nf:
            removed[owner].append(path)
    files = {
        "winner_changed": _groups(winner, ("from", "to"), max_groups, examples),
        "added": _groups(added, ("owner",), max_groups, examples),
        "removed": _groups(removed, ("owner",), max_groups, examples),
        "content_changed": _groups(content, ("owner",), max_groups, examples),
    }
    totals = {f"mods_{k}": len(v) for k, v in mods.items()} | {f"plugins_{k}": len(v) for k, v in plugins.items()}
    totals |= {"files_winner_changed": sum(map(len, winner.values())), "files_added": sum(map(len, added.values())),
               "files_removed": sum(map(len, removed.values())), "files_content_changed": sum(map(len, content.values()))}
    return {"mods": mods, "plugins": plugins, "files": files, "totals": totals}
