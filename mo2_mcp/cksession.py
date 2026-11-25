"""What a Creation Kit session left behind: the files it wrote, and what is inside a plugin it saved.

The Creation Kit writes more than the plugin you meant to save: FaceGen meshes and tints, lip files,
compiled scripts, dialogue views. And a plugin it saves often holds records you never meant to change:
- a record that is identical to the one it overrides ("identical to master", ITM): the Creation Kit
  copied it because a window was opened or a cell was loaded. It does nothing useful and can undo
  another mod's change, so it is cleaned away (xEdit's Quick Auto Clean);
- a deleted record: deleting a placed reference in the Render Window is a known cause of crashes
  when another plugin still uses it (Quick Auto Clean turns it into "initially disabled").

This module lists the files written since a point in time, and reads a plugin against its masters to
sort its records into: new, changed (with the fields that differ, or "record flags"), identical to
master, deleted. A cell, worldspace or dialogue topic that is unchanged but holds changed or new records
of this plugin (its references, its lines) has to be in the plugin and is not counted as identical.
Names and texts of localized plugins (Bethesda's) live in their strings files, which are not read: a
record that is otherwise equal but has such a text is counted as "text not compared", not as identical.

Checked on 25 Nov 2026 against Bethesda's DLC files before and after xEdit's Quick Auto Clean
(identical / deleted): Dawnguard.esm 299 / 154 as shipped, 25 / 72 cleaned; Update.esm 275 / 100, then
7 / 7. So nearly everything it calls identical is what xEdit removes; the few left over are records
xEdit keeps for reasons not modelled here (some idle animations and cells, text game settings).

No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import calendar
import mmap
import os
import re
import struct
import time
from dataclasses import dataclass, field

from . import records

# The kinds of file the Creation Kit writes, by where they lie in the Data folder (lower case, \\ separators).
KINDS: list[tuple[str, re.Pattern[str]]] = [
    ("plugin", re.compile(r"^[^\\]+\.(esp|esm|esl)$")),
    ("plugin backup", re.compile(r"^(backup\\|[^\\]+\.(esp|esm|esl)\.)")),
    ("facegen mesh", re.compile(r"^meshes\\actors\\character\\facegendata\\facegeom\\.+\.nif$")),
    ("facegen tint", re.compile(r"^textures\\actors\\character\\facegendata\\facetint\\.+\.(dds|tga)$")),
    ("voice and lip", re.compile(r"^sound\\voice\\")),
    ("compiled script", re.compile(r"^scripts\\[^\\]+\.pex$")),
    ("script source", re.compile(r"\.psc$")),
    ("seq", re.compile(r"^seq\\[^\\]+\.seq$")),
    ("dialogue view", re.compile(r"^dialogueviews\\")),
]
_CREATED = re.compile(r"(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4}) (\d{1,2}):(\d\d):(\d\d) ?(AM|PM)?")
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}


def kind(rel: str) -> str:
    low = rel.lower().replace("/", "\\")
    return next((name for name, pattern in KINDS if pattern.search(low)), "other")


def started(startup_log_lines: list[str]) -> float | None:
    """When the Creation Kit last started, from the first lines of CKPE's start-up log
    ("### Create time: Wednesday 25 Nov 2026 06:05:54 AM ..."), as a local timestamp."""
    for line in startup_log_lines[:5]:
        m = _CREATED.search(line)
        if m and m.group(2).lower() in _MONTHS:
            hour = int(m.group(4))
            if m.group(7):
                hour = hour % 12 + (12 if m.group(7) == "PM" else 0)
            try:
                return time.mktime((int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)), hour, int(m.group(5)),
                                    int(m.group(6)), 0, 0, -1))
            except (OverflowError, ValueError):
                return None
    return None


def written_since(folder: str, since: float) -> list[tuple[str, int, float]]:
    """(path relative to folder, size, time) of the files under folder written at or after `since`,
    leaving out MO2's own meta.ini and files MO2 hides."""
    out = []
    for dirpath, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.lower().endswith(".mohidden")]
        for name in names:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, folder)
            if name.lower().endswith(".mohidden") or rel.lower() == "meta.ini":
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            if st.st_mtime >= since:
                out.append((rel, st.st_size, st.st_mtime))
    return sorted(out)


@dataclass
class PluginReport:
    plugin: str
    masters: list[str]
    missing_masters: list[str] = field(default_factory=list)   # masters not among the plugins given
    new: dict[str, int] = field(default_factory=dict)          # record type -> count
    changed: dict[str, int] = field(default_factory=dict)
    changed_examples: list[tuple[str, list[str]]] = field(default_factory=list)  # (record, fields that differ)
    identical: list[str] = field(default_factory=list)         # records identical to the one they override
    parents: int = 0                                           # unchanged cells/worlds/topics kept for their children
    deleted: list[str] = field(default_factory=list)
    unchecked: int = 0                                         # overrides whose master could not be read
    text_unchecked: int = 0                                    # otherwise equal, but a name or text can't be compared
    damaged: int = 0


PARENTS = {"CELL", "WRLD", "DIAL"}      # record types that hold other records in a group of their own
CHILD_GROUPS = (1, 6, 7)                # group types: a worldspace's, a cell's, a topic's children
STORAGE_FLAGS = 0x40000                 # "compressed" says how the record is stored, not what it is


def _parents_with_children(path: str) -> set[int]:
    """FormIDs (as written in the file) of the cells, worldspaces and topics that have a group of children here."""
    out: set[int] = set()
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        pos = 24 + struct.unpack_from("<I", data, 4)[0]  # past the TES4 header record
        while pos + 24 <= len(data):
            (size,) = struct.unpack_from("<I", data, pos + 4)
            if data[pos:pos + 4] == b"GRUP":
                label, group_type = struct.unpack_from("<Ii", data, pos + 8)
                if group_type in CHILD_GROUPS:
                    out.add(label)
                pos += 24  # step into the group
            else:
                pos += 24 + size
    return out


def _text_unknown(a: records.Version, b: records.Version, sources: list[records.Source]) -> bool:
    """A name or text of a localized plugin is a number pointing into its strings files, which are not read
    here. So when a record is otherwise equal, but one of the two plugins is localized and the record has
    such a field, nobody can say from the plugins alone whether the text was changed."""
    for v in (a, b):
        if sources[v.plugin].localized and any(len(x) == 4 for t in records.LOCAL_STRINGS for x in v.fields.get(t, [])):
            return True
    return False


def read_plugin(path: str, masters: list[records.Source], examples: int = 10) -> PluginReport:
    """Sort the records of the plugin at `path` against the plugins it overrides.
    masters: readable plugins in load order (the report's own masters among them are used)."""
    me = records.Source(os.path.basename(path), path)
    why = records.probe(me)
    if why:
        raise ValueError(why)
    wanted = me.masters[:-1]
    have = {s.name.lower(): s for s in masters}
    chain = [s for s in masters if s.name.lower() in wanted]  # in load order
    report = PluginReport(me.name, wanted, [m for m in wanted if m not in have])
    sources = chain + [me]
    scan = records.Scanner(sources)
    mine = len(sources) - 1
    offsets = scan.keys(mine)
    own = scan.owners[me.name.lower()]
    overrides = {k for k in offsets if k >> 24 != own}
    previous: dict[int, tuple[int, int]] = {}  # key -> (source index, offset) of the version this plugin overrides
    for i in range(len(chain)):  # later plugins replace earlier ones: the last one is what the plugin overrides
        for key, pos in scan.keys(i, overrides).items():
            previous[key] = (i, pos)
    last = len(me.masters) - 1
    with_children = {scan.key(me.masters[min(f >> 24, last)], f) for f in _parents_with_children(path)}
    theirs: dict[int, records.Version] = {}
    for i in range(len(chain)):
        theirs |= scan.versions(i, {k: pos for k, (j, pos) in previous.items() if j == i})
    for key, v in scan.versions(mine, offsets).items():
        label = f"{v.sig} {v.edid} [{scan.owner_names[key >> 24]}:{key & 0xFFFFFF:06X}]".replace("  ", " ")
        if key not in overrides:
            report.new[v.sig] = report.new.get(v.sig, 0) + 1
        elif v.deleted:
            report.deleted.append(label)
        elif key not in theirs:
            report.unchecked += 1
        else:
            old = theirs[key]
            differ = [t for t in dict.fromkeys(list(v.fields) + list(old.fields))
                      if t != "OFST" and not records.same_field(t, v, old, sources)]  # OFST: a table the CK rebuilds
            if (v.flags ^ old.flags) & ~STORAGE_FLAGS:
                differ.append("record flags")
            if not differ and _text_unknown(v, old, sources):
                report.text_unchecked += 1
            elif not differ and v.sig in PARENTS and key in with_children:
                report.parents += 1
            elif not differ:
                report.identical.append(label)
            else:
                report.changed[v.sig] = report.changed.get(v.sig, 0) + 1
                if len(report.changed_examples) < examples:
                    report.changed_examples.append((label, differ))
    report.damaged = scan.errors.get(me.name, 0)
    return report
