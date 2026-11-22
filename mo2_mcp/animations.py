"""Animation checks without MO2: the format of a Havok file (.hkx) from its first bytes, where a file comes
from (base game, replacing it, new, OAR, DAR), OAR and DAR folders that the replacers will skip, and the
list of files Pandora made in its last run.

Havok packfile header as described by the modding community's HKX tools (magic, then the layout rules:
pointer size and byte order), checked on every .hkx of a live Step build. No MO2 import; paths are in
virtual Data folder form (lower case, backslashes).
"""

from __future__ import annotations

import re
import struct
from typing import Iterable

from . import vfs

PACKFILE = struct.pack("<II", 0x57E0E057, 0x10C0C010)
TAGFILE = struct.pack("<II", 0xCAB00D1E, 0xD011FACE)
OAR = "\\openanimationreplacer\\"
DAR = "\\dynamicanimationreplacer\\"
_DAR_FOLDER = re.compile(r"^(.*\\dynamicanimationreplacer\\_customconditions\\\d+)\\[^\\]+$")


def header(data: bytes) -> str:
    """"se" (64-bit packfile), "le" (32-bit packfile: Oldrim, crashes SE), "tagfile", "xml" or "unknown"."""
    if data[:8] == PACKFILE and len(data) >= 18:
        return "se" if data[16] == 8 else "le" if data[16] == 4 else "unknown"
    if data[:8] == TAGFILE or data[4:8] == b"TAG0":
        return "tagfile"
    if data.lstrip()[:1] == b"<":
        return "xml"
    return "unknown"


def classify(path: str, sources: list[vfs.Source], game: set[str]) -> str:
    """"oar" or "dar" by folder; otherwise "game" (the base game wins), "replaces_game" (a mod wins over the
    base game's copy) or "new". game: the base game's archive names, lower case."""
    if OAR in path:
        return "oar"
    if DAR in path:
        return "dar"

    def is_game(src: vfs.Source) -> bool:
        return src.kind == "bsa" and src.owner.lower() in game

    if sources and is_game(sources[0]):
        return "game"
    return "replaces_game" if any(is_game(s) for s in sources) else "new"


def _folder(path: str) -> str:
    return path.rsplit("\\", 1)[0]


def oar_folders_without_config(paths: Iterable[str]) -> list[str]:
    """OAR mod and submod folders that hold animations but no config.json. OAR reads
    openanimationreplacer\\<mod>\\<submod>\\ (animations there and in its subfolders, such as _variants_*) and
    needs a config.json both in <mod> and in <submod>; without one it skips that mod or submod."""
    paths = list(paths)
    configs = {_folder(p) for p in paths if OAR in p and p.endswith("\\config.json")}
    needed: set[str] = set()
    for p in paths:
        i = p.find(OAR)
        if i < 0 or not p.endswith(".hkx"):
            continue
        parts = p[i + len(OAR):].split("\\")
        if len(parts) < 3:          # an animation right in the mod folder belongs to no submod
            continue
        base = p[:i + len(OAR)] + parts[0]
        needed.update((base, base + "\\" + parts[1]))
    return sorted(needed - configs)


def oar_config_paths(paths: Iterable[str]) -> list[str]:
    """Every config.json and user.json under OAR."""
    return sorted(p for p in paths if OAR in p and (p.endswith("\\config.json") or p.endswith("\\user.json")))


def dar_folders_without_conditions(paths: Iterable[str]) -> list[str]:
    """Numbered DAR _CustomConditions folders that hold animations but no _conditions.txt (DAR skips them)."""
    paths = list(paths)
    have = {_folder(p) for p in paths if p.endswith("\\_conditions.txt")}
    folders = set()
    for p in paths:
        m = _DAR_FOLDER.match(p)
        if m and p.endswith(".hkx"):
            folders.add(m.group(1))
    return sorted(folders - have)


def previous_output(lines: Iterable[str]) -> tuple[list[str], list[str]]:
    """Pandora_Engine/PreviousOutput.txt: the virtual Data folder path of each file Pandora made (absolute
    paths into the game's Data folder), and the lines that are not such paths."""
    paths: list[str] = []
    odd: list[str] = []
    for line in lines:
        line = line.lstrip("\ufeff").strip()
        if not line:
            continue
        low = line.replace("/", "\\").lower()
        i = low.rfind("\\data\\")   # the last one: the game folder itself may sit under a folder named Data
        if i < 0:
            odd.append(line)
            continue
        paths.append(vfs.norm(low[i + 6:]))
    return paths, odd
