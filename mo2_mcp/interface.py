"""Interface checks without MO2: whether a menu is built on SkyUI, what interface\\fontconfig.txt asks for
(font libraries and font mappings), mapped fonts no library defines, and the encoding of translation files.

fontconfig.txt lines as the game reads them: `fontlib "Interface\\x.swf"` loads a font library, and
`map "$Name" = "Font" Style` points a name the menus use at a font defined in one of those libraries (the
DefineFont name, not an exported $ name). SkyUI and SKSE read translation files as UTF-16 LE with a BOM.
No MO2 import; paths are in virtual Data folder form (lower case, backslashes).
"""

from __future__ import annotations

import re
from typing import Iterable

from . import swf, vfs

TRANSLATIONS = "interface\\translations\\"
_FONTLIB = re.compile(r'^\s*fontlib\s+"([^"]+)"', re.I)
_MAP = re.compile(r'^\s*map\s+"([^"]+)"\s*=\s*"([^"]+)"', re.I)


def skyui_based(s: swf.Swf) -> bool:
    """Exports SkyUI's ActionScript packages, or imports a file from a folder named skyui."""
    return (any(e.lower().startswith("__packages.skyui.") for e in s.exports)
            or any("skyui" in re.split(r"[\\/]", u.lower())[:-1] for u in s.imports))


def fontconfig(text: str) -> tuple[list[str], list[tuple[str, str]]]:
    """(font library paths in VFS form, (name, font) pairs of the map lines). Other lines are ignored."""
    libs: list[str] = []
    maps: list[tuple[str, str]] = []
    for line in text.lstrip("﻿").splitlines():
        m = _FONTLIB.match(line)
        if m:
            libs.append(vfs.norm(m.group(1)))
            continue
        m = _MAP.match(line)
        if m:
            maps.append((m.group(1), m.group(2)))
    return libs, maps


def missing_fonts(maps: Iterable[tuple[str, str]], defined: Iterable[str]) -> list[dict[str, str]]:
    """Map lines whose font no library defines. Case doesn't count; spaces do."""
    have = {f.lower() for f in defined}
    return [{"name": n, "font": f} for n, f in maps if f.lower() not in have]


def utf16(data: bytes) -> bool:
    """Starts with the UTF-16 LE byte order mark SkyUI and SKSE need."""
    return data[:2] == b"\xff\xfe"
