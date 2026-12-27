"""The virtual Data folder: every file the game can see and which source wins it.

Order, lowest to highest (the last one wins):
1. the game's own archives from sResourceArchiveList / sResourceArchiveList2 (Skyrim.ini);
2. the archives of each active plugin, in load order (<Plugin>.bsa, then <Plugin> - Textures.bsa);
3. loose files in the game's Data folder;
4. loose files in enabled mods, in mod priority (higher priority wins);
5. Overwrite.
Loose files always beat archives. Files and folders ending in .mohidden, and meta.ini at a mod's root,
are not part of the virtual folder. No MO2 import: MO2 state comes in as a VfsInput.
"""

from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field

from . import bsa, fileerrors

DEFAULT_ARCHIVES = [
    "Skyrim - Misc.bsa", "Skyrim - Shaders.bsa", "Skyrim - Interface.bsa", "Skyrim - Animations.bsa",
    "Skyrim - Meshes0.bsa", "Skyrim - Meshes1.bsa", "Skyrim - Sounds.bsa",
]
DEFAULT_ARCHIVES2 = ["Skyrim - Voices_en0.bsa"] + [f"Skyrim - Textures{i}.bsa" for i in range(9)] + ["Skyrim - Patch.bsa"]
PLUGIN_EXT = (".esp", ".esm", ".esl")


@dataclass
class VfsInput:
    mods: list[tuple[str, str]]      # (name, folder) of enabled mods, LOWEST priority first
    overwrite: str
    data_dir: str
    plugins: list[str]               # active plugins in load order
    game_ini: str | None             # the Skyrim.ini in use, if any


@dataclass(slots=True)
class Source:
    kind: str                        # "overwrite" | "mod" | "data" | "bsa"
    owner: str                       # mod name, "Overwrite", "data", plugin name, or the game archive's name
    archive: str | None = None       # archive path for kind "bsa"
    size: int = 0
    mtime: float = 0.0               # the file's time; for an archive entry, the archive's


@dataclass
class Vfs:
    files: dict[str, list[Source]] = field(default_factory=dict)   # path -> sources, winner first
    archives: list[tuple[str, str]] = field(default_factory=list)  # readable (archive path, owner), lowest first
    unreadable: list[dict[str, str]] = field(default_factory=list)


def norm(path: str) -> str:
    p = path.replace("/", "\\").lower().lstrip("\\")
    if p.startswith("data\\"):
        p = p[5:]
    return p


def game_archives(game_ini: str | None) -> list[str]:
    values: dict[str, str] = {}
    if game_ini and os.path.isfile(game_ini):
        cp = configparser.ConfigParser(strict=False, interpolation=None, allow_no_value=True)
        try:
            with open(game_ini, encoding="utf-8", errors="replace") as f:
                text = f.read()
            cp.read_string("[__top__]\n" + text)
            if cp.has_section("Archive"):
                values = {k.lower(): v for k, v in cp.items("Archive")}
        except configparser.Error:
            values = {}
    out = []
    for key, default in (("sresourcearchivelist", DEFAULT_ARCHIVES), ("sresourcearchivelist2", DEFAULT_ARCHIVES2)):
        raw = values.get(key)
        out += [a.strip() for a in raw.split(",") if a.strip()] if raw else list(default)
    return out


def _wanted(rel: str, only: tuple[str, ...] | None, folder: bool = False) -> bool:
    """Is this path (or, for a folder, something in it) under one of the folders in only? None: everything."""
    if only is None:
        return True
    return any(rel.startswith(p) or (folder and p.startswith(rel)) for p in only)


def _walk(root: str, only: tuple[str, ...] | None = None):
    """Yield (relative lower path, size, mtime) of files under root, skipping .mohidden and root meta.ini; with only,
    just the files in those folders (lower case, ending in a backslash) and nothing else is read.

    os.scandir gives size and time without an extra stat call per file on Windows, which matters for
    a few hundred thousand files."""
    stack = [("", root)]
    while stack:
        rel_dir, path = stack.pop()
        try:
            it = os.scandir(path)
        except OSError:
            continue
        with it:
            for entry in it:
                low = entry.name.lower()
                if low.endswith(".mohidden"):
                    continue
                rel = rel_dir + low
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if _wanted(rel + "\\", only, folder=True):
                            stack.append((rel + "\\", entry.path))
                        continue
                    if (not rel_dir and low == "meta.ini") or not _wanted(rel, only):
                        continue
                    st = entry.stat()
                    yield rel, st.st_size, st.st_mtime
                except OSError:
                    continue


def _archive_files(inp: VfsInput) -> dict[str, str]:
    """Archive file name (lower) -> the physical file the virtual folder shows (highest mod wins)."""
    found: dict[str, str] = {}
    for folder in [inp.data_dir] + [f for _, f in inp.mods]:
        try:
            entries = os.listdir(folder)
        except OSError:
            continue
        for name in entries:
            if name.lower().endswith(".bsa"):
                found[name.lower()] = os.path.join(folder, name)
    return found


def build(inp: VfsInput, only: tuple[str, ...] | None = None) -> Vfs:
    """The virtual Data folder's index. only: just the files in these folders (lower case, ending in a backslash,
    e.g. ("scripts\\",)), much quicker when a tool needs one folder; archives are still all listed."""
    out = Vfs()
    files = out.files
    phys = _archive_files(inp)

    def add_archive(path: str, owner: str) -> None:
        try:
            entries = bsa.read_index(path)
        except (OSError, ValueError) as e:
            out.unreadable.append({"archive": path, "owner": owner, "error": fileerrors.describe(e)})
            return
        out.archives.append((path, owner))
        try:
            when = os.path.getmtime(path)
        except OSError:
            when = 0.0
        for e in entries:
            if _wanted(e.path, only):
                files.setdefault(e.path, []).append(Source("bsa", owner, path, e.size, when))

    game = game_archives(inp.game_ini)
    for name in game:
        path = phys.get(name.lower())
        if path:
            add_archive(path, name)
    used = {n.lower() for n in game}
    for plugin in inp.plugins:
        stem = os.path.splitext(plugin)[0].lower()
        mine = [n for n in (stem + ".bsa", stem + " - textures.bsa") if n in phys and n not in used]
        for n in mine:
            used.add(n)
            add_archive(phys[n], plugin)
    for rel, size, when in _walk(inp.data_dir, only):
        if not rel.endswith(".bsa"):
            files.setdefault(rel, []).append(Source("data", "data", None, size, when))
    for name, folder in inp.mods:
        for rel, size, when in _walk(folder, only):
            if "\\" not in rel and rel.endswith(".bsa"):
                continue
            files.setdefault(rel, []).append(Source("mod", name, None, size, when))
    if os.path.isdir(inp.overwrite):
        for rel, size, when in _walk(inp.overwrite, only):
            files.setdefault(rel, []).append(Source("overwrite", "Overwrite", None, size, when))
    for sources in files.values():
        sources.reverse()
    return out


def read(inp: VfsInput, rel: str, src: Source, cache: dict[str, dict[str, bsa.BsaEntry]] | None = None,
         limit: int | None = None) -> bytes:
    """The bytes of one source of a file: a loose file, or the file inside its archive (only the first
    limit bytes, if given). cache (archive path -> its index by path) saves re-reading an archive's index."""
    if src.kind == "bsa":
        assert src.archive is not None
        entries = cache.get(src.archive) if cache is not None else None
        if entries is None:
            entries = {e.path: e for e in bsa.read_index(src.archive)}
            if cache is not None:
                cache[src.archive] = entries
        return bsa.read_file(src.archive, entries[rel], limit)
    folder = {"overwrite": inp.overwrite, "data": inp.data_dir}.get(src.kind) or dict(inp.mods)[src.owner]
    with open(os.path.join(folder, *rel.split("\\")), "rb") as f:
        before = fileerrors.snapshot(f)
        data = f.read() if limit is None else f.read(limit)
        fileerrors.check_unchanged(f, before)
        return data
