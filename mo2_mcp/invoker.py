"""Run callables on MO2's GUI thread and wait for the result from a worker thread.

MO2's plugin API is not thread-safe, so every mobase call goes through here.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from PyQt6.QtCore import QObject, Qt, pyqtSignal, pyqtSlot

from .mcp import ToolError


class StillRunning(ToolError, TimeoutError):
    """A job that had started on MO2's thread and was still running when the caller's time ran out. It goes on and
    may still make its change, so this must never be read as "nothing was done". `done` is set when it has ended.
    A TimeoutError, so code that waits on MO2 treats it as a time-out; a ToolError, so the AI reads the message."""

    def __init__(self, message: str, done: threading.Event):
        super().__init__(message)
        self.done = done


class _Job:
    def __init__(self, fn: Callable[[], Any]):
        self.fn = fn
        self.done = threading.Event()
        self.lock = threading.Lock()  # started and cancelled change together, so a job is either one or the other
        self.started = False
        self.cancelled = False
        self.result: Any = None
        self.error: BaseException | None = None

    def run(self) -> None:
        with self.lock:
            if self.cancelled:
                return
            self.started = True
        try:
            self.result = self.fn()
        except BaseException as e:  # noqa: BLE001 - re-raised in the caller's thread
            self.error = e
        finally:
            self.done.set()


class MainThreadInvoker(QObject):
    """Create this on the GUI thread (MO2 calls IPlugin.init there)."""

    _submit = pyqtSignal(object)  # pyright: ignore[reportCallIssue]

    def __init__(self) -> None:
        super().__init__()
        self._gui_thread = threading.current_thread()
        self._submit.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot(object)
    def _run(self, job: _Job) -> None:
        job.run()

    def post(self, fn: Callable[[], Any]) -> None:
        """Run fn on the GUI thread later, without waiting for it (it must handle its own errors)."""
        self._submit.emit(_Job(fn))

    def invoke(self, fn: Callable[[], Any], timeout: float = 60.0) -> Any:
        if threading.current_thread() is self._gui_thread:
            return fn()
        job = _Job(fn)
        self._submit.emit(job)
        if not job.done.wait(timeout):
            with job.lock:
                job.cancelled = not job.started
            if job.cancelled:
                raise TimeoutError(f"MO2 did not respond within {timeout:.0f} s (busy). Nothing was done.")
            raise StillRunning(f"MO2 started this, but it was still running after {timeout:.0f} s. It goes on in MO2 and "
                               "may still finish, so check the result (for example with list_mods or get_status) "
                               "before trying again.", job.done)
        if job.error is not None:
            raise job.error
        return job.result
