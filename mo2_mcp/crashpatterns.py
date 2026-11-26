"""Known crash patterns: match a Crash Logger log against crash_patterns.json and say what kind of crash it
looks like and what to try.

The list is data, so it can be added to without code: each pattern names signs (text, lower case) and where in
the log they count. Signs are only looked for in the parts of a log that describe the crash itself - never in
the module, SKSE plugin or plugin lists, which every log has:
- "exception": the "Unhandled exception" line and the access violation analysis under it;
- "probable": the call stack lines marked [P];
- "objects": POSSIBLE RELEVANT OBJECTS;
- "state": GAME STATE (open menus, the player's cell).
A pattern may also name Address Library IDs ("ids"), which Crash Logger prints after each game frame
("SkyrimSE.exe+155757A -> 107527+0x4EA") and which, unlike raw offsets, are the same on every 1.6/1.7 game
version. Memory use is a rule of its own ("memory": RAM and video memory from SYSTEM SPECS, in per cent).

Many signs and the advice come from Phostwood's Skyrim Crash Log Analyzer (github.com/Phostwood/crash-analyzer,
GPL-3.0); its game-version-specific offsets are left out. The wording here is ours.
No MO2 import.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

_SECTION = re.compile(r"^([A-Z][A-Z ]*[A-Z])(?: \(.*\))?:\s*$")
_ID = re.compile(r"->\s*(\d+)\+0x[0-9A-Fa-f]+")
_MEMORY = re.compile(r"^\s*(PHYSICAL MEMORY|GPU MEMORY):\s*([\d.]+)\s*(?:GB)?\s*/\s*([\d.]+)\s*GB", re.MULTILINE)
WHERE = ("exception", "probable", "objects", "state")
FILE = "crash_patterns.json"  # next to the plugin's code
TOP = 3                       # a sign in the first three probable frames makes a match strong


@dataclass
class Parts:
    exception: str = ""
    probable: str = ""
    top: str = ""                                          # the first TOP probable frames: where the crash happened
    objects: str = ""
    state: str = ""
    ids: list[str] = field(default_factory=list)          # Address Library IDs of [P] game frames, in order
    memory: dict[str, float] = field(default_factory=dict)  # "ram" / "vram" -> per cent used

    def text(self, where: str) -> str:
        return getattr(self, where)


def parts(text: str) -> Parts:
    """The parts of a crash log the patterns look at, lower case."""
    p = Parts()
    section, exc, prob, objs, state = "", [], [], [], []
    for line in text.splitlines():
        stripped = line.strip()
        if line.startswith("Unhandled exception"):
            section = "EXCEPTION"
            exc.append(stripped)
            continue
        if m := _SECTION.match(line):
            section = m.group(1)
            if section == "ACCESS VIOLATION ANALYSIS":
                section = "EXCEPTION"
            continue
        if not stripped:
            if section == "EXCEPTION":
                section = ""
            continue
        if section == "EXCEPTION":
            exc.append(stripped)
        elif section in ("CALL STACK", "PROBABLE CALL STACK") and re.match(r"\[\s*\d+\]\[P\]", stripped):
            prob.append(stripped)
            if m := _ID.search(stripped):
                p.ids.append(m.group(1))
        elif section == "POSSIBLE RELEVANT OBJECTS":
            objs.append(stripped)
        elif section == "GAME STATE":
            state.append(stripped)
    p.exception, p.probable, p.objects, p.state = ("\n".join(x).lower() for x in (exc, prob, objs, state))
    p.top = "\n".join(prob[:TOP]).lower()
    for name, used, total in _MEMORY.findall(text):
        try:
            if float(total) > 0:
                p.memory["ram" if name.startswith("PHYSICAL") else "vram"] = round(100 * float(used) / float(total), 1)
        except ValueError:
            pass
    return p


def load(data: bytes) -> list[dict]:
    """The patterns of a crash_patterns.json; ValueError when the file isn't a list of patterns."""
    doc = json.loads(data.decode("utf-8-sig"))
    items = doc.get("patterns") if isinstance(doc, dict) else doc
    if not isinstance(items, list) or not all(isinstance(x, dict) and x.get("id") and x.get("title") for x in items):
        raise ValueError("crash_patterns.json must hold a list of patterns, each with an id and a title")
    return items


def match(p: Parts, patterns: list[dict]) -> list[dict]:
    """The patterns a log shows, strongest first: each with the signs found and where (where: what), and
    "strong" when it has at least the pattern's strong count of signs (default 2), a sign in the exception
    line or a sign in the first TOP probable frames."""
    out = []
    for pat in patterns:
        found: list[str] = []
        for sign in pat.get("signs", []):
            s = str(sign).lower()
            for where in pat.get("where", WHERE):
                if where in WHERE and s in p.text(where):
                    top = where == "probable" and s in p.top
                    found.append(f"{'probable (top frames)' if top else where}: {sign}")
                    break
        for ident in pat.get("ids", []):
            if str(ident) in p.ids:
                found.append(f"probable: Address Library ID {ident}")
        for kind, limit in (pat.get("memory") or {}).items():
            used = p.memory.get(kind)
            if used is not None and used >= float(limit):
                found.append(f"memory: {kind.upper()} {used} % used")
        need = int(pat.get("min", 1))
        if len(found) < need:
            continue
        strong = len(found) >= int(pat.get("strong", 2)) or any(f.startswith(("exception:", "probable (top")) for f in found)
        out.append({"id": pat["id"], "title": pat["title"], "strength": "strong" if strong else "hint",
                    "found": found[:8], "found_more": max(0, len(found) - 8), "explain": pat.get("explain", ""),
                    "try": pat.get("try", []), "tools": pat.get("tools", [])})
    out.sort(key=lambda m: (m["strength"] != "strong", -(len(m["found"]) + m["found_more"])))
    return out
