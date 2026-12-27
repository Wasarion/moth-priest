"""The launch check: before the game or a LOD tool starts from MO2, look at what would spoil the run, and ask only
when something would.

- Before the game (skse64_loader.exe, SkyrimSE.exe): the quick Moth Report's red items (missing masters, SKSE or an
  SKSE plugin that doesn't fit the game, a program from MO2 still running, a game folder problem).
- Before TexGen: an earlier TexGen output that is still on (TexGen finds its own old textures and warns about them).
- Before DynDOLOD: a TexGen output that is out of date (newer textures since it was made), and LOD outputs that don't
  fit together (check_outputs' lod_setup).
Nothing is asked when all is well, and the check never stops a start by mistake: an error, or a check that takes too
long, lets the program start and writes a line to MO2's log. Programs the AI starts with run_executable are not
checked: they are asked about before they start.

The idea came from lodlite (EasyLod) by Mentally0Unstable, whose MO2 plugin checks its own setup before each game
start; no code was taken. This file has no MO2 or Qt dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import os
from typing import Any

from .mothreport import Item

GAME = {"skse64_loader.exe", "skyrimse.exe"}
LOD_TOOLS = {"texgenx64.exe": "texgen", "texgen.exe": "texgen", "dyndolodx64.exe": "dyndolod", "dyndolod.exe": "dyndolod"}
TITLES = {"game": "the game", "texgen": "TexGen", "dyndolod": "DynDOLOD"}
BUDGET = {"game": 8.0, "texgen": 15.0, "dyndolod": 120.0}  # seconds before the check gives up and lets it start


def program_kind(path: str) -> str | None:
    """'game', 'texgen', 'dyndolod', or None for a program the check leaves alone."""
    name = os.path.basename(path.replace("\\", "/")).lower()
    if name in GAME:
        return "game"
    return LOD_TOOLS.get(name)


def game_findings(items: list[Item]) -> list[Item]:
    """What stops a good game start: the quick report's red items. Amber items wait for the Moth Report."""
    return [i for i in items if i.level == "red"]


def texgen_findings(outputs: list[tuple[str, str | None, bool]]) -> list[Item]:
    """outputs: (mod, kind, enabled) of the output mods. An earlier TexGen output that is on."""
    return [Item("amber", f"{mod} (an earlier TexGen output) is on. TexGen would find its own old textures and warn: "
                          "switch it off before TexGen runs, and install the new output in its place afterwards.")
            for mod, kind, on in outputs if kind == "texgen" and on]


def dyndolod_findings(result: dict[str, Any]) -> list[Item]:
    """check_outputs' result for the TexGen outputs (and the LOD setup): what DynDOLOD would build on."""
    items: list[Item] = []
    for row in result.get("outputs") or []:
        if (row.get("made_by") == "TexGen" and row.get("mod_enabled") is not False
                and str(row.get("verdict", "")).startswith("out of date")):
            why = "; ".join(str(r) for r in row.get("reasons") or [])
            items.append(Item("amber", f"{row.get('mod')} is out of date ({why}). DynDOLOD would build LOD from old "
                                       "TexGen textures: run TexGen first."))
    for f in result.get("lod_setup") or []:
        items.append(Item("amber", f"LOD: {f.get('problem')}. {f.get('fix')}"))
    return items


def question_rows(items: list[Item]) -> list[tuple[str, str]]:
    return [("Stops the start" if i.level == "red" else "Worth a look", i.text) for i in items]
