"""Is MO2 waiting on a modal window? Used to refuse changes while one is open.

MO2 blocks the user's own input to its main window while a modal window is open (Settings, an install question,
a FOMOD installer, its install progress window), but such a window's own event loop still runs the plugin's queued
calls. Without this check a change could slip in underneath. GUI thread only.
"""
from __future__ import annotations

from PyQt6.QtWidgets import QApplication


def open_dialog() -> str:
    """The title of the modal window MO2 is waiting on, or "". GUI thread only."""
    w = QApplication.activeModalWidget()
    if w is None or not w.isVisible():
        return ""
    meta = w.metaObject()
    return w.windowTitle() or w.objectName() or (str(meta.className()) if meta is not None else type(w).__name__)
