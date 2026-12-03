"""The Moth Priest theme for MO2 (stylesheet): shipped in this plugin's "theme" folder and copied into MO2's own
"stylesheets" folder when MO2 starts, so it shows up in Settings > General > Style as "Moth Priest".

Only our own files are written: "Moth Priest.qss" and the "Moth Priest" image folder. A file is copied when it is
missing or differs from the one shipped (an update); nothing else in "stylesheets" is touched. Which style MO2 uses
stays the user's choice.

The theme is VS15 Dark 2.5.0 (chintsu_kun, holt59 and the MO2 Team, GPL-3.0,
https://github.com/nikolay-borzov/modorganizer-themes) recoloured by tools/build_theme.py.
"""
from __future__ import annotations

import hashlib
import logging
import shutil
from pathlib import Path

log = logging.getLogger("mo2_mcp")

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "theme"
NAME = "Moth Priest"


def _same(a: Path, b: Path) -> bool:
    if not b.is_file() or a.stat().st_size != b.stat().st_size:
        return False
    return hashlib.sha256(a.read_bytes()).digest() == hashlib.sha256(b.read_bytes()).digest()


def shipped(source: Path = SOURCE) -> list[Path]:
    """The theme's files, relative to the theme folder: the .qss and its images."""
    files = [Path(NAME + ".qss")] if (source / (NAME + ".qss")).is_file() else []
    folder = source / NAME
    if folder.is_dir():
        files += sorted(p.relative_to(source) for p in folder.iterdir() if p.is_file())
    return files


def install(stylesheets: Path, source: Path = SOURCE) -> list[str]:
    """Copy the theme into MO2's stylesheets folder. Returns the files written (empty when all were up to date)."""
    written: list[str] = []
    if not stylesheets.is_dir():
        return written
    for rel in shipped(source):
        src, dst = source / rel, stylesheets / rel
        if _same(src, dst):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".tmp")
        shutil.copyfile(src, tmp)
        tmp.replace(dst)
        written.append(rel.as_posix())
    return written


def install_for_mo2() -> None:
    """At MO2's start: the stylesheets folder lies next to the plugins folder (<MO2>\\plugins\\mo2_mcp)."""
    try:
        written = install(HERE.parent.parent / "stylesheets")
        if written:
            log.info(f"Moth Priest: the Moth Priest theme was installed or updated ({len(written)} files); "
                     f"choose it in Settings > General > Style")
    except OSError as e:  # never keep the plugin from starting
        log.warning(f"Moth Priest: the Moth Priest theme could not be copied to MO2's stylesheets folder: {e}")
