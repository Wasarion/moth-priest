"""The launch check's window and its waiting (see launchcheck.py for what it checks).

The checks run on a worker thread while MO2 stays responsive (they ask MO2 for its lists through the GUI thread).
After a short moment a small window says what the moths are doing and offers to skip; when the time is up, the
program starts unchecked. Only when a check finds something is a question shown: "Start … anyway?", No by default.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from PyQt6.QtCore import QEventLoop, Qt, QTimer
from PyQt6.QtWidgets import QProgressDialog, QWidget

from . import launchcheck
from .mcp import Ask
from .mothreport import Item

log = logging.getLogger("mo2_mcp")
SHOW_AFTER = 0.4   # seconds before the waiting window appears (most checks are done by then)
TITLE = "Moth Priest – before it starts"  # the question (a question title, like the plugin's others)
WAIT_TITLE = "Moth Priest: checking the build"  # the waiting window (not a question: the status light leaves it out)


def run_checks(parent: QWidget | None, kind: str, work: Callable[[], list[Item]],
               budget: float | None = None) -> list[Item] | None:
    """Run work() on a worker thread; its items, or None when it failed, was skipped or ran out of time."""
    budget = launchcheck.BUDGET[kind] if budget is None else budget
    box: dict[str, Any] = {}

    def worker() -> None:
        try:
            box["items"] = work()
        except Exception as e:  # noqa: BLE001 — never let the check stop a start
            box["error"] = e

    thread = threading.Thread(target=worker, name="moth-launch-check", daemon=True)
    thread.start()
    loop = QEventLoop()
    started = time.monotonic()
    waiting: QProgressDialog | None = None
    skipped = False

    def tick() -> None:
        nonlocal waiting, skipped
        if not thread.is_alive():
            loop.quit()
            return
        spent = time.monotonic() - started
        if waiting is None and spent >= SHOW_AFTER:
            waiting = QProgressDialog(f"The moths look over the build before {launchcheck.TITLES[kind]} starts…",
                                      "Skip the check", 0, 0, parent)
            waiting.setObjectName("mothLaunchWait")
            waiting.setWindowTitle(WAIT_TITLE)
            waiting.setWindowModality(Qt.WindowModality.ApplicationModal)  # nothing else is started or changed meanwhile
            waiting.setMinimumDuration(0)
            waiting.show()
        if waiting is not None and waiting.wasCanceled():
            skipped = True
            loop.quit()
        elif spent >= budget:
            loop.quit()

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(50)
    loop.exec()
    timer.stop()
    if waiting is not None:
        waiting.close()
        waiting.deleteLater()
    if skipped:
        log.info(f"Moth Priest: launch check skipped before {launchcheck.TITLES[kind]}")
        return None
    if thread.is_alive():
        log.warning(f"Moth Priest: launch check took longer than {budget:g} s; {launchcheck.TITLES[kind]} starts "
                    "unchecked")
        return None
    if "error" in box:
        log.warning(f"Moth Priest: launch check failed ({box['error']}); {launchcheck.TITLES[kind]} starts unchecked")
        return None
    return list(box.get("items") or [])


def question(kind: str, items: list[Item], remember: Callable[[], None]) -> Ask:
    """Start anyway? The plugin's question window shows it; No is the default."""
    what = launchcheck.TITLES[kind]
    red = any(i.level == "red" for i in items)
    return Ask(TITLE, f"Start {what} anyway?",
               ("The moths found something that stops a good start." if red else
                "The moths found something worth a look first."),
               launchcheck.question_rows(items),
               note="The Moth Report (the moth button) says more. This check can be switched off in Moth Priest's "
                    "settings (launch_check).",
               again=f"Don't check before {what} again until MO2 restarts", remember=remember)
