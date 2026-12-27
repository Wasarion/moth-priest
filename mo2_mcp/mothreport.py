"""The Moth Report: a short, plain-text report on the build. Is the game safe to play, what needs you, and what has
changed since the last report.

This module only turns facts into the report. The facts are gathered in MO2 (tools_report.py), and the state of
the last report is kept in the profile folder, so each profile compares with its own last report. No mobase, no Qt.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

from . import espm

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
    light_candidates: list[str] = field(default_factory=list)  # full plugins that could be flagged light as they are
    # the newest save: file, when, player, level, location, missing [{plugin, status}]; or {none: True}, or
    # {file, error}; None when it wasn't looked at
    newest_save: dict[str, Any] | None = None
    # Community Shaders: version, features (installed), off_at_boot (count), baseline [names], active (name),
    # problems [texts]; None when CS isn't installed
    shaders: dict[str, Any] | None = None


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
    items = list(facts.items) + slot_items(facts) + save_items(facts) + shader_items(facts) + list(extra)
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


def slots_of(plugins: list[dict[str, Any]]) -> espm.Slots:
    """The load-order slots the enabled plugins use (a plugin without a kind counts as full)."""
    return espm.count_slots(str(p.get("kind") or "full") for p in plugins if p["enabled"])


def slot_items(facts: Facts) -> list[Item]:
    """Red when more plugins are on than the game can load, yellow when close. Light candidates are named, never
    flagged: flagging is the user's choice, in xEdit, before a new game."""
    s = slots_of(facts.plugins)
    items: list[Item] = []
    if s.full > s.full_limit:
        items.append(Item("red", f"{s.full} full plugins are on, more than the game can load ({s.full_limit}). "
                                 "Switch some off, or ask for plugin_header to see which could be light."))
    elif s.full > espm.FULL_WARN:
        text = f"{s.full} of {s.full_limit} full plugin slots are used."
        if facts.light_candidates:
            text += f" These could be light as they are: {_names(facts.light_candidates)}."
        items.append(Item("amber", text + " Ask for plugin_header before flagging any (in xEdit, before a new game)."))
    if s.light > espm.LIGHT_SLOTS:
        items.append(Item("red", f"{s.light} light plugins are on, more than the game can load ({espm.LIGHT_SLOTS})."))
    elif s.light > espm.LIGHT_WARN:
        items.append(Item("amber", f"{s.light} of {espm.LIGHT_SLOTS} light plugin slots are used."))
    return items


def _why(status: str) -> str:
    if status == "disabled":
        return "switched off"
    if status.startswith("mod disabled: "):
        return f"its mod {status[len('mod disabled: '):]} is switched off"
    return status


def _not_on(n: int) -> str:
    return f"{_count(n, 'plugin')} that {'isn' if n == 1 else 'aren'}'t on"


def save_items(facts: Facts) -> list[Item]:
    """Red when the newest save needs plugins that aren't on: Continue would load it without them."""
    save = facts.newest_save or {}
    missing = save.get("missing") or []
    if not missing:
        return []
    named = _names([f"{m['plugin']} ({_why(str(m['status']))})" for m in missing])
    return [Item("red", f"Your newest save ({short_save_name(str(save['file']))}) needs {_not_on(len(missing))}: {named}. Switch "
                        f"{'it' if len(missing) == 1 else 'them'} on before loading it, or load an older save, or "
                        "start a new game.")]


_GAME_SAVE = re.compile(r"(Save|Autosave|Quicksave)(\d*)(?=[_.])", re.IGNORECASE)
SAVE_NAME_MAX = 32


def short_save_name(file: str) -> str:
    """The game's long save file names ("Save19_00000000_0_5072…_1_1.ess") as "Save 19";
    "Autosave 2" and "Quicksave" the same way. Other names lose ".ess" and are cut to SAVE_NAME_MAX characters."""
    m = _GAME_SAVE.match(file)
    if m:
        kind, number = m.group(1).capitalize(), m.group(2)
        return kind if kind == "Quicksave" or not number else f"{kind} {int(number)}"
    name = file[:-4] if file.lower().endswith(".ess") else file
    return name if len(name) <= SAVE_NAME_MAX else name[:SAVE_NAME_MAX - 1] + "…"


def shader_items(facts: Facts) -> list[Item]:
    """Yellow when check_community_shaders found problems: a feature that didn't load, a chosen preset that's
    missing or needs a missing feature, and the like. Details are in the Shaders tab."""
    problems = [str(p) for p in (facts.shaders or {}).get("problems") or []]
    if not problems:
        return []
    shown = "; ".join(problems[:2]) + (f"; and {len(problems) - 2} more" if len(problems) > 2 else "")
    return [Item("amber", f"Community Shaders: {_count(len(problems), 'problem')}: {shown}. See the Shaders tab.")]


def _shaders_line(cs: dict[str, Any]) -> str:
    off = int(cs.get("off_at_boot") or 0)
    line = f"Community Shaders {cs.get('version') or '(version unknown)'}: {_count(int(cs.get('features') or 0), 'feature')}"
    if off:
        line += f" ({off} off at boot)"
    if cs.get("baseline"):
        line += f" · baseline {', '.join(str(b) for b in cs['baseline'])}"
    if cs.get("active"):
        line += f" · active {cs['active']}"
    return line


def _save_line(save: dict[str, Any]) -> str:
    if save.get("none"):
        return "none in this profile"
    if save.get("error"):
        return f"couldn't read {short_save_name(str(save.get('file')))} ({save['error']})"
    missing = save.get("missing") or []
    state = f"needs {_not_on(len(missing))}" if missing else "fits the load order"
    return (f"{short_save_name(str(save['file']))} ({save.get('player')}, level {save.get('level')}, "
            f"{save.get('location')}), {_when(float(save.get('when') or 0))} — {state}")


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
    s = slots_of(f.plugins)
    medium = f", {s.medium} medium" if s.medium else ""
    build_line = [f"{enabled} of {len(f.mods)} mods on",
                  f"{s.full + s.light + s.medium} plugins on ({s.full} of {s.full_limit} full slots, "
                  f"{s.light} of {espm.LIGHT_SLOTS} light{medium})"]
    if f.game_version:
        build_line.append(f"game {f.game_version}")
    if f.skse_version:
        build_line.append(f"SKSE {f.skse_version}")
    build_line.append(f"last backup {_when(f.last_backup)}" if f.last_backup else "no backup yet")
    out.append("  " + " · ".join(build_line))
    if f.newest_save is not None:
        out.append(f"  Newest save: {_save_line(f.newest_save)}")
    if f.shaders is not None:
        out.append(f"  {_shaders_line(f.shaders)}")
    out.append("")
    if full is None:
        out.append(OFFER)
    else:
        out.append("The Full Moth Report")
        out += [f"  • {line}" for line in full]
    return "\n".join(out) + "\n"


# The slow checks of The Full Moth Report, in the order the report lists them.
FULL_CHECKS = ["check_outputs", "missing_assets", "check_scripts", "check_archives", "check_animations",
               "check_interface", "check_facegen", "check_textures", "cell_overlaps", "check_large_refs", "check_updates"]
LABELS = {"check_outputs": "Outputs", "missing_assets": "Missing meshes and textures", "check_scripts": "Scripts",
          "check_archives": "Archives", "check_animations": "Animations", "check_interface": "Interface",
          "check_facegen": "FaceGen", "check_textures": "Textures", "cell_overlaps": "Shared cells",
          "check_large_refs": "Large references",
          "check_updates": "Nexus updates"}


def _n(d: Any, *keys: str) -> int:
    for k in keys:
        d = d.get(k, {}) if isinstance(d, dict) else {}
    return d if isinstance(d, int) else 0


def _full_one(name: str, r: dict[str, Any], items: list[Item]) -> str:
    if name == "check_outputs":
        rows = r.get("outputs", [])
        old = [x for x in rows if str(x.get("verdict", "")).startswith("out of date")]
        for x in old:
            items.append(Item("amber", f"{x['mod']} is {x['verdict']}."))
        setup = [f for f in (r.get("lod_setup") or []) if isinstance(f, dict)]
        for f in setup:
            items.append(Item("amber", f"LOD: {f.get('problem')}. {f.get('fix')}"))
        if not rows:
            return "no generated output found"
        line = f"{len(old)} of {len(rows)} out of date: {_names([x['mod'] for x in old])}" if old else \
            f"all {len(rows)} up to date"
        return line + (f"; {_count(len(setup), 'LOD setup problem')}" if setup else "")
    if name == "missing_assets":
        n = _n(r, "missing") + _n(r, "nif_textures", "missing")
        if n:
            items.append(Item("amber", f"{_count(n, 'mesh or texture path')} that records or meshes ask for, and "
                                       "nothing provides (ask for missing_assets to see them)."))
        unread = _n(r, "nif_textures", "vanilla_unread")
        note = f" ({unread} in a mesh slot the vanilla game doesn't read)" if unread else ""
        return f"{n} that nothing provides{note}" if n else "none"
    if name == "check_scripts":
        missing = _n(r, "properties", "missing_scripts")
        if missing:
            items.append(Item("amber", f"Records name {_count(missing, 'script')} that no mod provides "
                                       "(ask for check_scripts)."))
        parts = [f"{_n(r, 'properties', 'undeclared')} properties set but not declared",
                 f"{missing} missing", f"{_n(r, 'overrides', 'overridden')} overrides that lose parts"]
        if isinstance(r.get("log"), dict) and r["log"].get("found"):
            parts.append(f"Papyrus log: {_n(r, 'log', 'errors')} errors")
        return ", ".join(parts)
    if name == "check_archives":
        bad = _n(r, "summary", "problems")
        if bad:
            items.append(Item("amber", f"{_count(bad, 'archive')} with problems (ask for check_archives)."))
        return f"{_n(r, 'summary', 'archives')} checked, " + (f"{bad} with problems" if bad else "none with problems")
    if name == "check_animations":
        le, xml = _n(r, "problems", "le"), _n(r, "problems", "xml")
        if le:
            items.append(Item("amber", f"Oldrim (LE) animation files crash Skyrim SE: {le} found "
                                       "(ask for check_animations)."))
        if xml:
            items.append(Item("amber", f"Animation files in XML can't be loaded by the game: {xml} found."))
        return f"{_count(_n(r, 'files'), 'file')}, {le} Oldrim, {xml} XML"
    if name == "check_interface":
        as3, lost = _n(r, "problems", "as3"), _n(r, "problems", "lost_skyui")
        if as3 or lost:
            items.append(Item("amber", f"Interface: {as3} menus Skyrim can't run, {lost} SkyUI menus beaten by an "
                                       "older copy (ask for check_interface)."))
        return f"{as3} menus Skyrim can't run, {lost} SkyUI menus lost"
    if name == "check_facegen":
        dark = _n(r, "head_mismatch")
        if dark:
            items.append(Item("amber", f"{_count(dark, 'NPC')} may get a dark face: the head doesn't match the "
                                       "winning record (ask for check_facegen)."))
        return f"{_n(r, 'npcs')} NPCs, {dark} dark-face risks, {_n(r, 'old_look')} old looks"
    if name == "check_textures":
        gb = (r.get("vram_bytes") or 0) / 2 ** 30
        return f"{_n(r, 'textures')} textures, about {gb:.1f} GB of video memory"
    if name == "cell_overlaps":  # information only: sharing a cell is normal; the line shows where to look
        shared = _n(r, "cells_shared")
        if not shared:
            return "no cell is edited by two or more mods"
        busiest = [f"{x.get('cell')} ({x.get('count')})" for x in (r.get("cells") or [])[:3] if isinstance(x, dict)]
        line = f"{_count(shared, 'cell')} edited by two or more mods, busiest {_names(busiest)}"
        return line
    if name == "check_large_refs":
        if not (r.get("system") or {}).get("on", True):
            return "the large reference system is off in this profile"
        n = _n(r, "plugins_breaking")
        if not n:
            return "no plugin breaks them"
        worst = [f"{x.get('plugin')} ({sum((x.get('problems') or {}).values())})"
                 for x in (r.get("plugins") or [])[:3] if isinstance(x, dict)]
        likely = bool((r.get("dyndolod_workarounds") or {}).get("likely_active"))
        verb = "breaks" if n == 1 else "break"
        if not likely:  # flicker near LOD that nothing in the build hides
            items.append(Item("amber", f"{_count(n, 'plugin')} {verb} large references, which can make objects flicker "
                                       "or vanish near LOD (ask for check_large_refs)."))
        return (f"{_count(n, 'plugin')} {verb} them, worst {_names(worst)}"
                + ("; DynDOLOD's workarounds look active" if likely else ""))
    if name == "check_updates":
        return _updates_line(r)  # information only: an update never needs you (lists often keep versions on purpose)
    return "done"


def _updates_line(r: dict[str, Any]) -> str:
    checked = _n(r, "checked")
    updates = [u for u in r.get("updates") or [] if isinstance(u, dict)]
    if updates:
        shown = [f"{u.get('mod')} {(u.get('installed') or {}).get('version') or '?'} → "
                 f"{(u.get('newer') or {}).get('version') or '?'}" for u in updates]
        line = f"{len(updates)} of {checked} checked mods have newer files: {_names(shown)}"
    elif checked:
        line = f"all {checked} checked mods are up to date"
    else:
        line = "no mods with Nexus file ids to check"
    retired = len(r.get("retired") or [])
    if retired:
        line += f"; {retired} installed {'file' if retired == 1 else 'files'} retired by {'its author' if retired == 1 else 'their authors'}"
    if r.get("stopped"):
        line += f"; stopped early ({r['stopped']}), {_n(r, 'unchecked')} not checked"
    return line


def full_lines(results: dict[str, Any]) -> tuple[list[Item], list[str]]:
    """What needs you and one line per check, from the results of FULL_CHECKS (a result may be the exception the
    check raised)."""
    items: list[Item] = []
    lines: list[str] = []
    for name in FULL_CHECKS:
        r = results.get(name)
        label = LABELS[name]
        if isinstance(r, BaseException):
            lines.append(f"{label}: could not run: {r}")
        elif isinstance(r, dict):
            lines.append(f"{label}: {_full_one(name, r, items)}")
    return items, lines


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
