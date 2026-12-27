"""Programs open on the PC that a change must wait for, whoever started them.

procs.py follows only what the AI started, through one handle. That misses a game, xEdit or DynDOLOD you start
yourself, and the game even when the AI starts it: skse64_loader.exe quits at once and SkyrimSE.exe goes on. So this
file looks at the list of running processes instead. Besides the fixed list below, a program MO2 starts (from its own
window too) counts for as long as a process of that name runs.

The idea of asking several sources whether MO2 is busy, and of looking at processes because the game outlives its
loader, comes from MO2 ApI Bridge by Vhodnoylogin (MIT), busy.py; the code here is our own.

This file has no MO2 or Qt dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Any, Callable

GRACE = 30.0  # seconds a program MO2 is starting has to show up before its name is forgotten

# What always counts, whoever started it: each holds the build's files or lists while it runs.
WATCHED = {
    "skyrimse.exe", "skyrimvr.exe", "skyrim.exe",
    "creationkit.exe",
    "sseedit.exe", "sseedit64.exe", "sseeditquickautoclean.exe", "xedit.exe", "xedit64.exe",
    "texgen.exe", "texgenx64.exe", "dyndolod.exe", "dyndolodx64.exe", "xlodgen.exe", "xlodgenx64.exe",
    "loot.exe", "synthesis.exe", "pgpatcher.exe", "nemesis unlimited behavior engine.exe",
    "pandora behaviour engine+.exe", "bodyslide.exe", "bodyslide x64.exe",
}
# Names something else on the PC is likely to be running anyway: they never count.
NEVER = {
    "explorer.exe", "cmd.exe", "conhost.exe", "powershell.exe", "pwsh.exe", "java.exe", "javaw.exe", "python.exe",
    "pythonw.exe", "py.exe", "notepad.exe", "notepad++.exe", "code.exe", "chrome.exe", "firefox.exe", "msedge.exe",
    "modorganizer.exe",
}


def windows_processes() -> list[str] | None:
    """The file name of every running process (Windows), or None when the list can't be read."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    k32: Any = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snapshot is None or snapshot == ctypes.c_void_p(-1).value:
        return None
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        names: list[str] = []
        more = k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            names.append(str(entry.szExeFile))
            more = k32.Process32NextW(snapshot, ctypes.byref(entry))
        return names or None
    finally:
        k32.CloseHandle(snapshot)


class OpenPrograms:
    def __init__(self, processes: Callable[[], list[str] | None] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.processes = processes
        self._clock = clock
        self._started: dict[str, float] = {}  # name (lower case) MO2 started -> when
        self._lock = threading.Lock()

    @classmethod
    def for_this_pc(cls) -> OpenPrograms:
        return cls(windows_processes if sys.platform == "win32" else None)

    def started(self, binary: str) -> None:
        """MO2 is about to start this program."""
        name = binary.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if name and name not in NEVER:
            with self._lock:
                self._started[name] = self._clock()

    def found(self) -> list[str]:
        """The open programs a change must wait for, as their file names. Empty when the list can't be read."""
        if self.processes is None:
            return []
        try:
            names = self.processes()
        except Exception:  # noqa: BLE001 — a failed look must not block every change for good
            return []
        if names is None:
            return []
        alive = {n.lower(): n for n in names}
        with self._lock:
            now = self._clock()
            for name, when in list(self._started.items()):
                if name not in alive and now - when > GRACE:
                    del self._started[name]
            counted = WATCHED | set(self._started)
        return sorted((alive[n] for n in alive if n in counted), key=str.lower)
