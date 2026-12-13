"""The Moth Report window, and the moth button in MO2's toolbar that opens it.

The window opens at once and shows a waiting line; the report itself is made on a worker thread and shown when it is
ready, so MO2 never waits for it. Everything is plain text. Nothing here calls mobase: the window gets the functions
that make the report.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QAction, QDesktopServices, QFont, QFontDatabase, QIcon
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMainWindow, QPlainTextEdit, QPushButton,
                             QToolBar, QVBoxLayout, QWidget)

from .cells import MODMAPPER
from .questionui import ICON_SIZE, moth

log = logging.getLogger("mo2_mcp")

TITLE = "The Moth Report"
ACTION = "mothReportAction"
READING = "The moths are reading your build…"
DEEPER = "The moths are looking deeper… This takes a few minutes. You can keep using MO2 meanwhile."
MODMAPPER_TIP = ("Opens modmapper.com, MO2's mods folder and this profile's folder. To see your load order on the map: "
                 "1. drag the mods folder into the page (it reads the plugins in your browser; nothing is uploaded), "
                 "2. then drag plugins.txt from the profile folder, so the page uses your load order.")


def open_url(url: QUrl) -> bool:
    """Open a web page or folder with Windows' default program (replaced in tests)."""
    return QDesktopServices.openUrl(url)


class ReportWindow(QDialog):
    """quick() makes the quick report and returns (run, text); full(run) adds The Full Moth Report and returns
    (run, text). Both run on a worker thread; post(fn) runs fn on the GUI thread."""

    def __init__(self, parent: QWidget | None, quick: Callable[[], tuple[Any, str]],
                 full: Callable[[Any], tuple[Any, str]], post: Callable[[Callable[[], None]], None],
                 folders: Callable[[], list[str]] | None = None) -> None:
        super().__init__(parent)
        self._quick, self._full, self._post = quick, full, post
        self._folders = folders  # what Open Modmapper opens beside the page: the mods folder, the profile folder
        self._run: Any = None
        self._busy = False
        self._made = 0  # counts reports, so a late answer for an older one is dropped
        self.setWindowTitle(TITLE)
        self.setObjectName("mothReportWindow")
        self.setModal(False)
        self.resize(720, 620)
        pix = moth()
        if pix is not None:
            self.setWindowIcon(QIcon(pix))

        head = QHBoxLayout()
        if pix is not None:
            picture = QLabel(self)
            picture.setPixmap(pix.scaled(ICON_SIZE, ICON_SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
            head.addWidget(picture)
        title = QLabel(TITLE, self)
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.4)
        font.setBold(True)
        title.setFont(font)
        head.addWidget(title, 1)

        self.text = QPlainTextEdit(self)
        self.text.setObjectName("reportText")
        self.text.setReadOnly(True)
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        mono.setPointSizeF(max(mono.pointSizeF(), QFont().pointSizeF()))
        self.text.setFont(mono)

        self.full_button = self._button("fullButton", "The Full Moth Report", self._start_full)
        modmapper = self._button("modmapperButton", "Open Modmapper", self._open_modmapper)
        modmapper.setToolTip(MODMAPPER_TIP)
        copy = self._button("copyButton", "Copy", self._copy)
        close = self._button("closeButton", "Close", self.close)
        buttons = QHBoxLayout()
        buttons.addWidget(self.full_button)
        buttons.addWidget(modmapper)
        buttons.addStretch(1)
        buttons.addWidget(copy)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.addLayout(head)
        layout.addWidget(self.text, 1)
        layout.addLayout(buttons)

    def _button(self, name: str, text: str, on_click: Callable[[], Any]) -> QPushButton:
        b = QPushButton(text, self)
        b.setObjectName(name)
        b.setAutoDefault(False)
        b.clicked.connect(lambda: on_click())
        return b

    def start(self) -> None:
        """Make a new quick report (GUI thread)."""
        self._made += 1
        number = self._made
        self._run = None
        self._busy = True
        self.text.setPlainText(READING)
        self.full_button.setEnabled(False)
        self._work(lambda: self._quick(), number, full=False)

    def _start_full(self) -> None:
        if self._busy or self._run is None:
            return
        self._busy = True
        self.full_button.setEnabled(False)
        run = self._run
        self.text.setPlainText(self.text.toPlainText().rstrip("\n") + "\n\n" + DEEPER)
        self._work(lambda: self._full(run), self._made, full=True)

    def _work(self, job: Callable[[], tuple[Any, str]], number: int, full: bool) -> None:
        def body() -> None:
            try:
                run, text = job()
                error = ""
            except Exception as e:  # noqa: BLE001 — shown in the window instead
                log.error(f"Moth Report failed: {e}")
                run, text, error = None, "", f"The Moth Report could not be made: {type(e).__name__}: {e}"
            self._post(lambda: self._done(number, run, text, error, full))
        threading.Thread(target=body, name="moth-report", daemon=True).start()

    def _done(self, number: int, run: Any, text: str, error: str, full: bool) -> None:
        if number != self._made:
            return  # an answer for a report that was replaced meanwhile
        self._busy = False
        if error:
            self.text.setPlainText(error)
            self.full_button.setEnabled(self._run is not None and not full)
            return
        self._run = run
        self.text.setPlainText(text)
        self.full_button.setEnabled(not full)

    def _open_modmapper(self) -> None:
        open_url(QUrl(MODMAPPER))
        for folder in (self._folders() if self._folders else []):
            if folder:
                open_url(QUrl.fromLocalFile(folder))

    def _copy(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.text.toPlainText())


def install_toolbar_button(window: QMainWindow, on_click: Callable[[], None]) -> QAction | None:
    """A moth button "Moth Report" at the end of MO2's main toolbar; added once. None when there is no toolbar."""
    bars = window.findChildren(QToolBar)
    bar = next((b for b in bars if b.objectName() == "toolBar"), bars[0] if bars else None)
    if bar is None:
        return None
    found = next((a for a in bar.actions() if a.objectName() == ACTION), None)
    if found is not None:
        return found
    pix = moth()
    action = QAction(QIcon(pix) if pix is not None else QIcon(), "Moth Report", bar)
    action.setObjectName(ACTION)
    action.setToolTip("The Moth Report: is your game safe to play, and what has changed")
    action.triggered.connect(lambda: on_click())
    bar.addAction(action)
    return action
