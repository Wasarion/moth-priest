"""check_archives: is a BSA intact, and does anything load it?

The quick check reads the header and the index (and bsa.read_index already checks that every file's data lies inside
the archive). The deep check also unpacks every file. Skyrim SE loads an archive when an active plugin has the same
name (`<name>.bsa` and `<name> - Textures.bsa`) or when the game INI lists it.
"""

from __future__ import annotations

import os
from typing import Any

from . import bsa

LE_VERSION = 104
PLUGIN_EXT = (".esp", ".esm", ".esl")
ENGINE_LOADED = {"marketplacetextures.bsa"}  # loaded by Skyrim SE itself, with no plugin and no INI entry
TEXTURES_SUFFIX = " - textures"


def check(path: str, deep: bool = False, max_damaged: int = 10) -> dict[str, Any]:
    """Files, size, version and problems of one archive; with deep, the files that don't unpack."""
    out: dict[str, Any] = {"files": 0, "bytes": 0, "version": 0, "problems": [], "damaged": [], "damaged_count": 0}
    try:
        out["bytes"] = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(12)
        if len(head) >= 8 and head[:4] == b"BSA\0":
            out["version"] = int.from_bytes(head[4:8], "little")
        left_out: list[str] = []
        entries = bsa.read_index(path, left_out)
    except OSError as e:
        out["problems"].append(f"unreadable: {e.strerror or type(e).__name__}")  # no path: it may hold the user name
        return out
    except ValueError as e:
        out["problems"].append(f"unreadable: {e}")
        return out
    out["files"] = len(entries)
    if left_out:
        out["problems"].append(f"{len(left_out)} file name(s) point outside the archive's folders (with '..', a drive "
                               "or a leading backslash) and were left out: no honest archive has such names")
    if out["version"] == LE_VERSION:
        out["problems"].append("LE archive (version 104): Skyrim SE can't use it (re-pack it as an SE archive)")
    if deep:
        damaged = 0
        for e in entries:
            try:
                bsa.read_file(path, e)
            except Exception:  # noqa: BLE001 — damaged data can make the reader fail in any way: it's a damaged file
                damaged += 1
                if len(out["damaged"]) < max_damaged:
                    out["damaged"].append(e.path)
        out["damaged_count"] = damaged
        if damaged:
            out["problems"].append(f"{damaged} damaged files (they don't unpack)")
    return out


def _loads(plugin: str) -> set[str]:
    """The archive names (lower case) a plugin makes the game load, as vfs.build does."""
    stem = os.path.splitext(plugin)[0].lower()
    return {stem + ".bsa", stem + TEXTURES_SUFFIX + ".bsa"}


def loaded_by(archive: str, active_plugins: list[str], ini_archives: list[str]) -> str:
    """The active plugin, or "game INI", that makes the game load this archive; "" when nothing does."""
    low = archive.lower()
    if low in {a.lower() for a in ini_archives}:
        return "game INI"
    if low in ENGINE_LOADED:
        return "game engine"
    for plugin in active_plugins:
        if plugin.lower().endswith(PLUGIN_EXT) and low in _loads(plugin):
            return plugin
    return ""


def unloaded_reason(archive: str, all_plugins: dict[str, bool]) -> str:
    """Why nothing loads the archive: its plugin is there but disabled, or there is no such plugin."""
    low = archive.lower()
    for plugin, active in all_plugins.items():
        if not active and plugin.lower().endswith(PLUGIN_EXT) and low in _loads(plugin):
            return f"its plugin {plugin} is disabled"
    shown = os.path.splitext(archive)[0]
    if shown.lower().endswith(TEXTURES_SUFFIX):
        shown = shown[:-len(TEXTURES_SUFFIX)]
    return f"no plugin named {shown}.esp/.esm/.esl"
