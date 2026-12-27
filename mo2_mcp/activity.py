"""A record of the tool calls the AI makes, for the status light and the Moth Priest tab in MO2.

Server threads write to it and MO2's GUI thread reads it, so everything goes through one lock.
No Qt and no mobase here.
"""

from __future__ import annotations

import collections
import dataclasses
import threading
import time
from dataclasses import dataclass
from typing import Any

KEEP = 200          # calls kept in memory
ARG_TEXT = 60       # characters of one string argument
LINE = 80           # characters of a whole summary
HIDDEN = ("token", "key")


@dataclass
class Call:
    id: int
    tool: str
    asked: str
    clock: str
    started: float
    finished: float | None = None
    ok: bool | None = None
    result: str = ""
    backup: str = ""
    declined: bool = False  # not done because the user said no in MO2: their choice, not a failure


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def cut(text: str, limit: int) -> str:
    """One line of at most `limit` characters, with "…" when shortened."""
    return _cut(text, limit)


def _value(value: Any) -> str:
    if isinstance(value, str):
        return _cut(value, ARG_TEXT)
    if isinstance(value, list):
        items = [_value(v) for v in value[:2]]
        more = f" +{len(value) - 2}" if len(value) > 2 else ""
        return "[" + ", ".join(items) + more + "]"
    if isinstance(value, dict):
        return "{…}"
    return str(value)


def summarize_args(args: dict[str, Any]) -> str:
    """One short line of what a tool was asked. Values of keys that look like secrets are hidden."""
    parts = []
    for key, value in args.items():
        shown = "***" if any(h in key.lower() for h in HIDDEN) else _value(value)
        parts.append(f"{key}={shown}")
    return _cut(", ".join(parts), LINE)


def summarize_result(value: Any) -> str:
    """One short line of what a tool answered."""
    if isinstance(value, str):
        lines = value.strip().splitlines()
        return _cut(lines[0] if lines else "", LINE)
    if isinstance(value, list):
        return f"{len(value)} items"
    if isinstance(value, dict):
        shown = {k: v for k, v in value.items() if k != "_backup"}
        pairs = [f"{k}: {_cut(str(v), 30)}" for k, v in shown.items() if isinstance(v, (str, int, float, bool))][:3]
        if not pairs:  # only lists, dicts and empty values: say what they are
            pairs = [f"{k}: {len(v)} items" if isinstance(v, list) else f"{k}: none" if v is None else f"{k}: {{…}}"
                     for k, v in shown.items()][:3]
        return _cut(", ".join(pairs), LINE)
    return _cut(str(value), LINE)


class Activity:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: collections.deque[Call] = collections.deque(maxlen=KEEP)
        self._next = 1
        self.server_error = ""

    def start(self, tool: str, args: dict[str, Any]) -> int:
        call = Call(0, tool, summarize_args(args), time.strftime("%H:%M:%S"), time.monotonic())
        with self._lock:
            call.id = self._next
            self._next += 1
            self._calls.append(call)
        return call.id

    def finish(self, call_id: int, ok: bool, result: Any, declined: bool = False) -> None:
        backup = result.get("_backup", "") if isinstance(result, dict) else ""
        summary = summarize_result(result)
        with self._lock:
            for call in self._calls:
                if call.id == call_id:
                    call.finished = time.monotonic()
                    call.ok = ok
                    call.declined = declined
                    call.result = summary
                    call.backup = backup if isinstance(backup, str) else ""
                    return

    def recent(self) -> list[Call]:
        with self._lock:
            return [dataclasses.replace(c) for c in self._calls]

    def light(self, installing: str = "", running: str = "", now: float | None = None) -> tuple[str, str]:
        """The light's colour and text. First match wins: server off, waiting for you, working, running, the user
        said no (green: their choice), failed, idle, grey."""
        if self.server_error:
            return "red", f"Moth Priest: server off – {self.server_error}"
        if installing:  # before "working": the install question opens inside the install_mod call
            return "amber", f"Moth Priest: waiting for you – {installing}"
        calls = self.recent()
        busy = [c for c in calls if c.finished is None]
        if busy:
            seconds = int((time.monotonic() if now is None else now) - busy[-1].started)
            return "blue", f"Moth Priest: working – {busy[-1].tool} ({seconds} s)"
        if running:
            return "blue", f"Moth Priest: running {running}"
        if calls:
            last = max(calls, key=lambda c: c.finished or 0.0)  # the one that finished last
            if last.declined:
                return "green", f"Moth Priest: idle – you said no to {last.tool}"
            if last.ok is False:
                return "red", f"Moth Priest: last call failed – {last.tool}"
            return "green", "Moth Priest: idle"
        return "grey", "Moth Priest: no AI connected yet"
