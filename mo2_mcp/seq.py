"""SEQ files: the list of start-game-enabled quests whose dialogue must work at once.

A quest flagged "Start Game Enabled" starts by itself, but its dialogue (topics, greetings, scene lines)
does not work until the game has been saved and reloaded, unless the plugin has a file
seq/<plugin name>.seq naming the quest. The Creation Kit writes the file (File > Create SEQ File); it is
easy to forget, and it goes out of date when quests are added. Quests without dialogue (MCM menus,
setup and update quests) run fine without it.

The file is nothing but FormIDs, 4 bytes each (little-endian), written as they are in the plugin: the
top byte is the plugin's place in its own master list. The Creation Kit lists every quest that is start
game enabled and either new in this plugin, or an override of a quest that was not start game enabled
before. Only the ones with dialogue matter, so only those make a file "missing" or "outdated".

Checked against the build on 25 Nov 2026 (372 plugins): the shipped .seq files hold the plugin's new
start-game-enabled quests (some were written when the plugin had another number of masters, so
compare() matches quests by object ID only). 44 plugins of well-working mods (SkyUI,
USSEP, Alternate Start) add such quests and ship no .seq at all: their quests have no dialogue.

No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from . import fileerrors, records

START_GAME_ENABLED = 0x0001  # first flag of a quest's DNAM field


@dataclass
class Quest:
    form_id: int   # as written in the plugin (top byte: index into its masters; the plugin itself comes last)
    edid: str
    new: bool      # the plugin adds this quest (it is not an override)
    dialogue: bool = False  # some plugin has dialogue topics for it: without a .seq those stay silent


@dataclass
class Needs:
    plugin: str
    quests: list[Quest] = field(default_factory=list)  # the quests its .seq file must name

    @property
    def form_ids(self) -> list[int]:
        return [q.form_id for q in self.quests]


def _enabled(version: records.Version) -> bool:
    dnam = version.fields.get("DNAM", [b""])[0]
    return len(dnam) >= 2 and bool(struct.unpack_from("<H", dnam, 0)[0] & START_GAME_ENABLED)


def _quests_with_dialogue(scan: records.Scanner) -> set[int]:
    """Keys of the quests that dialogue topics (DIAL records, in any plugin) belong to."""
    out: set[int] = set()
    for i, src in enumerate(scan.sources):
        last = len(src.masters) - 1
        for topic in scan.versions(i, scan.keys(i, only={b"DIAL"})).values():
            qnam = topic.fields.get("QNAM", [b""])[0]
            if len(qnam) == 4:
                (form_id,) = struct.unpack("<I", qnam)
                out.add(scan.key(src.masters[min(form_id >> 24, last)], form_id))
    return out


def needed(sources: list[records.Source]) -> list[Needs]:
    """For every plugin (in load order), the quests the Creation Kit would put in its .seq file."""
    scan = records.Scanner(sources)
    talking = _quests_with_dialogue(scan)
    enabled_before: dict[int, bool] = {}  # quest key -> start game enabled in the last plugin read so far
    out: list[Needs] = []
    for i, src in enumerate(sources):
        offsets = scan.keys(i, only={b"QUST"})
        versions = scan.versions(i, offsets)
        own = scan.owners[src.name.lower()]
        need = Needs(src.name)
        with fileerrors.open_shared(src.path) as f:  # shared, not mapped: xEdit may save over the plugin meanwhile
            for key, pos in offsets.items():
                on = _enabled(versions[key])
                new = key >> 24 == own
                if on and (new or not enabled_before.get(key, False)):
                    f.seek(pos + 12)
                    (form_id,) = struct.unpack("<I", f.read(4))
                    need.quests.append(Quest(form_id, versions[key].edid, new, key in talking))
                enabled_before[key] = on
        need.quests.sort(key=lambda q: q.form_id)
        out.append(need)
    return out


def read(data: bytes) -> list[int]:
    """The FormIDs in a .seq file."""
    if len(data) % 4:
        raise ValueError("not a .seq file: its size is not a multiple of 4 bytes")
    return list(struct.unpack(f"<{len(data) // 4}I", data))


def write(form_ids: list[int]) -> bytes:
    return struct.pack(f"<{len(form_ids)}I", *form_ids)


def _object_id(form_id: int) -> int:
    """A quest in a .seq file is matched by its object ID alone. The top byte is not compared: files written when
    the plugin had fewer or more masters carry another one (HearthFires.esm's own .seq does) and still work."""
    return form_id & 0xFFFFFF


def compare(need: Needs, have: list[int] | None) -> tuple[str, list[int], list[int]]:
    """(verdict, FormIDs missing from the file, FormIDs in the file that need not be there).

    Verdicts: ok, missing (a quest with dialogue needs the file and it isn't there), outdated (the file
    lacks a quest with dialogue), optional (no file, and only quests without dialogue would be in it),
    not_needed (a file, but no quest for it: harmless), none (no file and no such quests).
    A file that only lacks quests without dialogue is ok; those are still listed as missing from it.
    """
    want = {_object_id(q.form_id): q for q in need.quests}
    got = {_object_id(f) for f in have} if have is not None else set()
    lacking = sorted(q.form_id for n, q in want.items() if n not in got)
    silent = any(q.dialogue for n, q in want.items() if n not in got)
    extra = sorted(got - set(want))
    if have is None:
        return ("missing" if silent else "optional" if want else "none"), lacking, []
    if silent:
        return "outdated", lacking, extra
    return ("ok" if want else "not_needed"), lacking, extra
