"""The Moth Report: a short, plain-text report on the build. Is the game safe to play, what needs you, and what has
changed since the last report.

This module only turns facts into the report. The facts are gathered in MO2 (tools_report.py), and the state of
the last report is kept in the profile folder, so each profile compares with its own last report. No mobase, no Qt.
"""

from __future__ import annotations

import difflib
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

STATE_FILE = "mo2mcp_moth_report.json"  # in the profile folder
TEXT_FILE = "Moth Report.txt"  # the last report's text, next to it
VERSION = 1
NAMES_SHOWN = 5

VERDICTS = {"green": "🟢 Your game is safe to play.",
            "amber": "🟡 Play, but read this first.",
            "red": "🔴 Don't play yet."}
ICONS = {"red": "🔴", "amber": "🟡"}
FIRST = "This is the first report. Next time I'll tell you what changed."
NOTHING_FOUND = "Nothing. The moths found no trouble."
OFFER = "Shall the moths look deeper? Ask for The Full Moth Report (it takes a few minutes)."
CRASH_FOLDER = "Documents\\My Games\\Skyrim Special Edition\\SKSE"


@dataclass
class Item:
    level: str  # "red" | "amber"
    text: str


@dataclass
class Facts:
    profile: str
    when: float
    mods: list[dict[str, Any]]  # name, enabled, version; in priority order
    plugins: list[dict[str, Any]]  # name, enabled; in load order
    items: list[Item] = field(default_factory=list)  # what the quick checks found
    game_version: str = ""
    skse_version: str = ""
    game_folder_changes: dict[str, Any] | None = None  # check_game_folder's changes_since
    crash_logs: list[tuple[str, float]] = field(default_factory=list)  # (file name, time written)
    last_backup: float | None = None


@dataclass
class Report:
    facts: Facts
    verdict: str
    items: list[Item]
    changes: list[str] | None  # None: the first report of this profile
    since: str = ""


def _when(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def _names(names: list[str]) -> str:
    shown = ", ".join(names[:NAMES_SHOWN])
    return shown + (f" and {len(names) - NAMES_SHOWN} more" if len(names) > NAMES_SHOWN else "")


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _moved(before: list[str], after: list[str]) -> int:
    """How many of the names both lists share changed their relative order."""
    shared = set(before) & set(after)
    a = [n for n in before if n in shared]
    b = [n for n in after if n in shared]
    kept = sum(block.size for block in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return len(a) - kept


def _list_changes(kind: str, before: dict[str, tuple[bool, str]], after: dict[str, tuple[bool, str]],
                  names_after: list[str], names_before: list[str]) -> list[str]:
    lines = []
    added = [n for n in names_after if n not in before]
    removed = [n for n in names_before if n not in after]
    on = [n for n in names_after if n in before and after[n][0] and not before[n][0]]
    off = [n for n in names_after if n in before and not after[n][0] and before[n][0]]
    updated = [f"{n} {before[n][1]} → {after[n][1]}" for n in names_after
               if n in before and before[n][1] and after[n][1] and before[n][1] != after[n][1]]
    for names, what in ((added, "added"), (removed, "removed"), (on, "switched on"), (off, "switched off"),
                        (updated, "updated")):
        if names:
            lines.append(f"{_count(len(names), kind)} {what}: {_names(names)}")
    return lines


def _changes(facts: Facts, previous: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    old_mods = {str(m[0]): (bool(m[1]), str(m[2])) for m in previous.get("mods", []) if len(m) >= 3}
    new_mods = {m["name"]: (bool(m["enabled"]), str(m.get("version") or "")) for m in facts.mods}
    old_mod_order = [str(m[0]) for m in previous.get("mods", []) if m]
    new_mod_order = [m["name"] for m in facts.mods]
    lines += _list_changes("mod", old_mods, new_mods, new_mod_order, old_mod_order)
    moved = _moved(old_mod_order, new_mod_order)
    if moved:
        lines.append(f"Mod order: {_count(moved, 'mod')} moved")
    old_plugins = {str(p[0]): (bool(p[1]), "") for p in previous.get("plugins", []) if len(p) >= 2}
    new_plugins = {p["name"]: (bool(p["enabled"]), "") for p in facts.plugins}
    old_order = [str(p[0]) for p in previous.get("plugins", []) if p]
    new_order = [p["name"] for p in facts.plugins]
    lines += _list_changes("plugin", old_plugins, new_plugins, new_order, old_order)
    moved = _moved(old_order, new_order)
    if moved:
        lines.append(f"Load order: {_count(moved, 'plugin')} moved")
    was, now = str(previous.get("game_version") or ""), facts.game_version
    if was and now and was != now:
        lines.append(f"Game updated: {was} → {now}")
    gf = facts.game_folder_changes or {}
    parts = []
    if gf.get("added"):
        parts.append("added " + _names(list(gf["added"])))
    if gf.get("removed"):
        parts.append("removed " + _names(list(gf["removed"])))
    if gf.get("changed"):
        parts.append("changed " + _names([f"{c['name']} {c['was']} → {c['now']}" for c in gf["changed"]]))
    if parts:
        lines.append("Game folder: " + "; ".join(parts))
    return lines or ["Nothing has changed."]


def build(facts: Facts, previous: dict[str, Any] | None, extra: list[Item] | tuple[Item, ...] = ()) -> Report:
    """The report for these facts, compared with the previous report's state (None: none yet)."""
    items = list(facts.items) + list(extra)
    if previous is not None:
        last = float(previous.get("when") or 0)
        for name, written in sorted(facts.crash_logs, key=lambda c: -c[1]):
            if written > last:
                items.append(Item("amber", f"A new crash log since the last report: {name}. "
                                           f"Ask for read_crash_log, or open it in {CRASH_FOLDER}."))
    items.sort(key=lambda i: i.level != "red")
    verdict = "red" if any(i.level == "red" for i in items) else "amber" if items else "green"
    if previous is None:
        return Report(facts, verdict, items, None)
    return Report(facts, verdict, items, _changes(facts, previous), _when(float(previous.get("when") or 0)))


def render(report: Report, full: list[str] | None = None) -> str:
    """The report as plain text. full: the lines of The Full Moth Report, when it has been run."""
    f = report.facts
    out = [f"THE MOTH REPORT — {f.profile} — {_when(f.when)}", "", VERDICTS[report.verdict], "", "What needs you"]
    out += [f"  {ICONS[i.level]} {i.text}" for i in report.items] or [f"  {NOTHING_FOUND}"]
    out.append("")
    if report.changes is None:
        out.append(FIRST)
    else:
        out.append(f"What has changed since your last report ({report.since})")
        out += [f"  • {c}" for c in report.changes]
    out += ["", "The build"]
    enabled = sum(1 for m in f.mods if m["enabled"])
    build_line = [f"{enabled} of {len(f.mods)} mods on", f"{sum(1 for p in f.plugins if p['enabled'])} plugins on"]
    if f.game_version:
        build_line.append(f"game {f.game_version}")
    if f.skse_version:
        build_line.append(f"SKSE {f.skse_version}")
    build_line.append(f"last backup {_when(f.last_backup)}" if f.last_backup else "no backup yet")
    out.append("  " + " · ".join(build_line))
    out.append("")
    if full is None:
        out.append(OFFER)
    else:
        out.append("The Full Moth Report")
        out += [f"  • {line}" for line in full]
    return "\n".join(out) + "\n"


def state(facts: Facts) -> dict[str, Any]:
    """What the next report compares with."""
    return {"version": VERSION, "when": facts.when, "profile": facts.profile, "game_version": facts.game_version,
            "mods": [[m["name"], bool(m["enabled"]), str(m.get("version") or "")] for m in facts.mods],
            "plugins": [[p["name"], bool(p["enabled"])] for p in facts.plugins]}


def load(profile_dir: str) -> dict[str, Any] | None:
    """The last report's state in this profile folder, or None (none yet, or the file can't be read)."""
    try:
        with open(os.path.join(profile_dir, STATE_FILE), encoding="utf-8") as fh:
            found = json.load(fh)
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get("when"), (int, float)) else None


def save(profile_dir: str, report_state: dict[str, Any], text: str) -> str:
    """Keep the state and the text in the profile folder; returns the text file's path. Raises OSError."""
    target = os.path.join(profile_dir, STATE_FILE)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(report_state, fh, ensure_ascii=False)
    os.replace(tmp, target)
    text_path = os.path.join(profile_dir, TEXT_FILE)
    with open(text_path + ".tmp", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(text_path + ".tmp", text_path)
    return text_path
