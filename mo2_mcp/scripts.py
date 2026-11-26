"""Papyrus checks without MO2: script names and properties a plugin record sets (VMAD), the properties a
script declares through its parents, what one copy of a script lacks against another, and Papyrus.0.log.

VMAD layout from UESP's Skyrim mod file format pages, checked on a live Step build. Only the record's own
scripts are read; fragment and quest alias data after them are not. No MO2 import.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from typing import Callable, Iterable

from . import pex

# record types that never carry scripts (no VMAD in xEdit's TES5 definitions); skipped when scanning
NO_VMAD = {b"LAND", b"NAVM", b"NAVI", b"CELL", b"WRLD", b"DIAL", b"GRAS", b"TXST", b"STAT"}

# bytes of one value of property types 1, 3, 4, 5 and their arrays (11, 13, 14, 15); 2 and 12 are strings
_FIXED = {1: 8, 3: 4, 4: 4, 5: 1}


def _ws(data: bytes, pos: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<H", data, pos)
    end = pos + 2 + n
    if end > len(data):
        raise ValueError("VMAD cut short")
    return data[pos + 2:end].decode("cp1252", "replace"), end


def vmad_scripts(raw: bytes) -> list[tuple[str, list[str]]]:
    """The scripts of a record's VMAD and the names of the properties it sets on each (as written)."""
    return [(name, [p for p, _ in props]) for name, props in _vmad(raw)]


def vmad_strings(raw: bytes) -> list[tuple[str, dict[str, str]]]:
    """The scripts of a record's VMAD and the text properties (type 2) it sets on each: lower-case property
    name -> value. Other properties are left out."""
    return [(name, {p.lower(): v for p, v in props if isinstance(v, str)}) for name, props in _vmad(raw)]


def vmad_values(raw: bytes) -> list[tuple[str, dict[str, str | int | float | bool]]]:
    """The scripts of a record's VMAD and the plain values (text, int, float, bool) it sets on each:
    lower-case property name -> value. Objects and arrays are left out."""
    return [(name, {p.lower(): v for p, v in props if v is not None}) for name, props in _vmad(raw)]


def _vmad(raw: bytes) -> list[tuple[str, list[tuple[str, str | int | float | bool | None]]]]:
    """Each script of a record's VMAD with its properties in order, as written: (name, value) for a string,
    int, float or bool property, (name, None) for an object or an array."""
    try:
        version, _fmt, count = struct.unpack_from("<hhH", raw, 0)
        pos, out = 6, []
        for _ in range(count):
            name, pos = _ws(raw, pos)
            if version >= 4:
                pos += 1                                            # status
            (n_props,) = struct.unpack_from("<H", raw, pos)
            pos += 2
            props: list[tuple[str, str | int | float | bool | None]] = []
            for _ in range(n_props):
                pname, pos = _ws(raw, pos)
                ptype = raw[pos]
                pos += 2 if version >= 4 else 1                     # type (+ status)
                value: str | int | float | bool | None = None
                if ptype == 3:
                    (value,) = struct.unpack_from("<i", raw, pos)
                    pos += 4
                elif ptype == 4:
                    (value,) = struct.unpack_from("<f", raw, pos)
                    pos += 4
                elif ptype == 5:
                    value = bool(raw[pos])
                    pos += 1
                elif ptype in _FIXED:
                    pos += _FIXED[ptype]
                elif ptype == 2:
                    value, pos = _ws(raw, pos)
                elif 11 <= ptype <= 15:
                    (items,) = struct.unpack_from("<I", raw, pos)
                    pos += 4
                    if ptype == 12:
                        for _ in range(items):
                            _, pos = _ws(raw, pos)
                    else:
                        pos += items * _FIXED[ptype - 10]
                else:
                    raise ValueError(f"unknown VMAD property type {ptype}")
                if pos > len(raw):
                    raise ValueError("VMAD cut short")
                props.append((pname, value))
            out.append((name, props))
    except (struct.error, IndexError) as e:
        raise ValueError(f"VMAD cut short or damaged ({e})") from None
    return out


def declared(name: str, load: Callable[[str], pex.Script | None]) -> set[str] | None:
    """Every property the script and its parents declare (lower case); None if the script, or a parent of
    it, can't be found or read. load(lower-case name) gives the script or None."""
    props: set[str] = set()
    seen: set[str] = set()
    cur = name.lower()
    while cur and cur not in seen:
        seen.add(cur)
        script = load(cur)
        if script is None:
            return None
        props.update(script.properties)
        cur = script.parent
    return props


@dataclass
class Lacks:
    properties: list[str]
    states: list[str]
    functions: list[str]            # "state.function"; ".function" for the empty state


def compare(winner: pex.Script, loser: pex.Script) -> Lacks | None:
    """What the losing copy of a script has and the winning copy doesn't; None if nothing."""
    have = set(winner.properties)
    props = [p for p in loser.properties if p not in have]
    states = [s for s in loser.states if s not in winner.states]
    funcs = [f"{s}.{f}" for s, fs in loser.states.items() for f in fs if f not in winner.states.get(s, [])]
    return Lacks(props, states, funcs) if props or states or funcs else None


@dataclass
class LogEntry:
    kind: str                       # "error" | "warning"
    category: str                   # "property_not_found" | "missing_script" | "unbound_script" | "other"
    script: str                     # lower case; "" if unknown
    message: str


_RULES = [
    (re.compile(r"Property (\S+) on script (\S+) attached to .* cannot be initialized"), "property_not_found", 2),
    (re.compile(r'Cannot open store for class "(\w+)"'), "missing_script", 1),
    (re.compile(r"Unable to bind script (\w+) to"), "unbound_script", 1),
]
_FRAME = re.compile(r'- "(\w+)\.psc"')


def read_log(lines: Iterable[str]) -> tuple[list[LogEntry], dict[str, int]]:
    """Errors and warnings of a Papyrus log, each with the script it is about (from the message, or else
    the first stack frame after it), and counts of lines, stack dumps and suspended-stack warnings (too
    many scripts waiting: the game is overloaded)."""
    entries: list[LogEntry] = []
    stats = {"lines": 0, "stack_dumps": 0, "suspended_stack_warnings": 0}
    pending: LogEntry | None = None              # an entry whose script comes from the next stack frame
    for line in lines:
        stats["lines"] += 1
        line = line.rstrip("\r\n")
        if line.startswith("\t"):
            m = _FRAME.search(line)
            if pending is not None and m:
                pending.script = m.group(1).lower()
                pending = None
            continue
        if not line.startswith("[") or "] " not in line:
            continue
        pending = None
        message = line.split("] ", 1)[1]
        if "Dumping stack" in message:
            stats["stack_dumps"] += 1
        if message.startswith("Suspended stack count is over"):     # "... over our warning threshold, dumping stacks:"
            stats["suspended_stack_warnings"] += 1
        kind = "error" if message.startswith("error: ") else "warning" if message.startswith("warning: ") else ""
        if not kind:
            continue
        entry = LogEntry(kind, "other", "", message[:200])
        for pattern, category, group in _RULES:
            m = pattern.search(message)
            if m:
                entry.category, entry.script = category, m.group(group).lower()
                break
        else:
            pending = entry
        entries.append(entry)
    return entries, stats
