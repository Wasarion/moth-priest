"""Which of the base game's textures and meshes are still the game's own, and which a mod replaces.

Pure logic for the vanilla_assets tool: it takes the virtual-folder index (vfs.Vfs.files) and groups the base
game's files by folder. No file is opened here.

The idea is from "Skyrim Vanilla Asset Auditor" by BaHTsIzBEdEvi (Nexus Mods, Skyrim Special Edition mod 200758);
no code is taken from it.
"""
from __future__ import annotations

import collections
import fnmatch
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from .vfs import Source

# kind -> (folder the files are under, file type)
KINDS = {"textures": ("textures\\", ".dds"), "meshes": ("meshes\\", ".nif")}
SIZE_STEPS = ((256, "256 or less"), (512, "512"), (1024, "1K"), (2048, "2K"))
LARGEST = "4K+"
SIZE_ORDER = [label for _limit, label in SIZE_STEPS] + [LARGEST]
# Files no texture or mesh list aims at: each NPC's generated face, distant-terrain and LOD files (made anew by
# xLODGen, TexGen and DynDOLOD), and the developers' own test files. Left out unless asked for.
LEFT_OUT_ORDER = ["lod", "facegen", "test"]


@dataclass
class Group:
    """One folder of the base game."""
    folder: str
    files: int = 0
    vanilla: int = 0
    replaced: int = 0
    by: collections.Counter[str] = field(default_factory=collections.Counter)  # replacing mod -> files


def folder(path: str, depth: int) -> str:
    """The first `depth` folders of a path (lower case, backslashes): the group a file is counted in."""
    parts = path.split("\\")[:-1]
    return "\\".join(parts[:max(1, depth)])


def size_label(width: int, height: int) -> str:
    """A texture's size as one of five steps, by its longer side."""
    side = max(width, height)
    for limit, label in SIZE_STEPS:
        if side <= limit:
            return label
    return LARGEST


def left_out(path: str) -> str | None:
    """The class of a file that is left out by default ("facegen", "lod", "test"), or None for an ordinary file."""
    if "\\actors\\character\\facegendata\\" in path:
        return "facegen"
    parts = path.split("\\")
    if len(parts) > 2 and (parts[1] == "terrain" or "lod" in parts[1:-1]):
        return "lod"
    if len(parts) > 2 and parts[1] in ("test", "shadertests"):
        return "test"
    return None


def percent(replaced: int, files: int) -> int:
    """Percent replaced as a whole number that never says "all" or "none" wrongly: 99 while a file is still
    vanilla, 1 once a file is replaced."""
    if not files:
        return 0
    whole = int(100 * replaced / files + 0.5)   # halves up (round() would make 2.5 into 2)
    return min(max(whole, 1 if replaced else 0), 99 if replaced < files else 100)


def is_base(src: Source, base: set[str]) -> bool:
    """Is this copy of a file one from the base game's archives? base: their owners, lower case."""
    return src.kind == "bsa" and src.owner.lower() in base


def survey(files: Mapping[str, Sequence[Source]], base: set[str], kinds: Sequence[str], pattern: str, depth: int,
           include_generated: bool = False, official: set[str] | None = None,
           ) -> tuple[dict[str, Group], list[tuple[str, Source]], collections.Counter[str]]:
    """Group the base game's files of the given kinds by folder.

    A file counts when one of its copies is in a base archive. It is vanilla when the copy the game uses (the first
    source) comes from an official archive, else replaced by that source's owner. official: the owners whose copy
    is Bethesda's own (default: base); the tool passes the base game's and the Creation Club's, so a Creation Club
    archive that wins a base-game file is not taken for a mod. pattern: "" for everything, a glob with * or ?, a
    folder, or one file. Facegen, LOD/terrain and test files are not grouped unless include_generated. Returns the
    groups by folder name, (path, winning source) of every file still vanilla, and how many files were left out
    per class.
    """
    official = base if official is None else official
    wanted = [KINDS[k] for k in kinds]
    is_glob = any(c in pattern for c in "*?[")
    prefix = pattern.rstrip("\\") + "\\" if pattern and not is_glob else ""
    groups: dict[str, Group] = {}
    still: list[tuple[str, Source]] = []
    skipped: collections.Counter[str] = collections.Counter()
    for path, sources in files.items():
        if not any(path.startswith(root) and path.endswith(ext) for root, ext in wanted):
            continue
        if is_glob and not fnmatch.fnmatchcase(path, pattern):
            continue
        if prefix and not path.startswith(prefix) and path != pattern:
            continue
        if not any(is_base(s, base) for s in sources):
            continue
        cls = None if include_generated else left_out(path)
        if cls:
            skipped[cls] += 1
            continue
        name = folder(path, depth)
        g = groups.get(name)
        if g is None:
            g = groups[name] = Group(name)
        g.files += 1
        winner = sources[0]
        if is_base(winner, official):
            g.vanilla += 1
            still.append((path, winner))
        else:
            g.replaced += 1
            g.by[winner.owner] += 1
    return groups, still, skipped
