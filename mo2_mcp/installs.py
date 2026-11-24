"""Installs started by install_mod: one record each, so the AI can follow a FOMOD install across several calls.

MO2's installMod runs on MO2's thread and only returns when the whole install is over, FOMOD window included.
install_mod therefore posts it and returns early; the record carries the outcome. No MO2 import.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Install:
    id: int
    archive: str
    status: str = "running"            # running, done, failed, cancelled
    result: dict[str, Any] | None = None
    error: str = ""
    done: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def running(self) -> bool:
        return self.status == "running"


class Installs:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._all: dict[int, Install] = {}
        self._next = 1

    def start(self, archive: str) -> Install:
        with self._lock:
            rec = Install(self._next, archive)
            self._all[rec.id] = rec
            self._next += 1
            return rec

    def get(self, install_id: int) -> Install | None:
        with self._lock:
            return self._all.get(install_id)

    def running(self) -> Install | None:
        with self._lock:
            return next((r for r in self._all.values() if r.running), None)

    def finish(self, install_id: int, result: dict[str, Any] | None = None, error: str = "",
               cancelled: bool = False) -> None:
        with self._lock:
            rec = self._all[install_id]
            rec.result, rec.error = result, error
            rec.status = "done" if result is not None else ("cancelled" if cancelled else "failed")
            rec.done.set()
