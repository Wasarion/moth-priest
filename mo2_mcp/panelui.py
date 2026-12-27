"""Moth Priest's own panel in MO2 (Tools > Moth Priest): how to connect an AI app, and the settings in plain words.

MO2's Settings window lists a plugin's settings as raw names and shows every value as plain text. This panel says
what each one does, and keeps the Load Order Library token out of sight: the field never shows a saved token, it
only takes a new one. Nothing here calls mobase; plugin.py hands in the values and a function that saves them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFontDatabase, QGuiApplication, QIcon
from PyQt6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from . import clientconfig
from .mcp import Ask
from .questionui import QuestionDialog, moth

SERVER_NAME = "moth-priest"  # the name of the entry in the AI app's list of MCP servers
WIDTH = 660
HEIGHT = 640  # a page that needs more scrolls instead of squeezing its parts together


@dataclass
class Values:
    """The settings as they are now. The token itself is never handed to the panel, only whether one is saved."""
    read_only: bool
    ask_before_downloads: bool
    ask_before_programs: bool
    port: int
    extra_instructions: str
    papyrus_analyzer: str
    has_token: bool
    launch_check: bool = True


def connect_text(bridge: str) -> str:
    """The lines to put into an AI app's list of MCP servers, with this PC's real path to the bridge."""
    entry = {"command": "powershell.exe", "args": ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", bridge]}
    return f'"{SERVER_NAME}": ' + json.dumps(entry, indent=2)


def _text(text: str, parent: QWidget, name: str = "") -> QLabel:
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    if name:
        label.setObjectName(name)
    return label


class Panel(QDialog):
    """Not modal: it can stay open while the AI works. `save` gets only what was changed (the token under
    "lol_token": a new one, or "" to remove the saved one) and returns "" or the reason it could not save."""

    def __init__(self, parent: QWidget | None, version: str, bridge: str, values: Callable[[], Values],
                 status: Callable[[], str], save: Callable[[dict[str, Any]], str]) -> None:
        super().__init__(parent)
        self.setObjectName("mothPanel")
        self.setWindowTitle("Moth Priest")
        self.setMinimumWidth(WIDTH)
        self.resize(WIDTH, HEIGHT)
        self._values, self._status, self._save = values, status, save
        self._bridge = bridge
        self._ask: Callable[[Ask], str] = self._question
        pix = moth()
        if pix is not None:
            self.setWindowIcon(QIcon(pix))

        head = QHBoxLayout()
        head.setSpacing(14)
        if pix is not None:
            picture = QLabel(self)
            picture.setPixmap(pix.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            head.addWidget(picture)
        title = QVBoxLayout()
        name = _text(f"Moth Priest {version}", self, "mothPanelTitle")
        font = name.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.3)
        name.setFont(font)
        self.state = _text("", self, "mothPanelState")
        title.addWidget(name)
        title.addWidget(self.state)
        head.addLayout(title, 1)

        self.pages = QTabWidget(self)
        self.pages.addTab(self._scrolled(self._connect_page()), "Connect")
        self.pages.addTab(self._scrolled(self._settings_page()), "Settings")

        close = QPushButton("Close", self)
        close.clicked.connect(self.close)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(close)

        whole = QVBoxLayout(self)
        whole.setSpacing(14)
        whole.addLayout(head)
        whole.addWidget(self.pages)
        whole.addLayout(foot)
        self.refresh()

    def _scrolled(self, page: QWidget) -> QScrollArea:
        area = QScrollArea(self)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(page)
        return area

    # -- Connect -------------------------------------------------------------------
    def _connect_page(self) -> QWidget:
        page = QWidget(self)
        box = QVBoxLayout(page)
        box.setSpacing(10)
        heading = _text("The Claude desktop app", page)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        box.addWidget(heading)
        box.addWidget(_text("One click adds Moth Priest to the app's list of tools. MO2 asks you first, and keeps a copy "
                            "of the app's settings as they were.", page))
        row = QHBoxLayout()
        self.connect_button = QPushButton("Connect the Claude app for me", page)
        self.connect_button.setObjectName("mothConnectClaude")
        self.connect_button.clicked.connect(self._connect_claude)
        row.addWidget(self.connect_button)
        row.addStretch(1)
        box.addLayout(row)
        self.connect_state = _text("", page, "mothConnectState")
        box.addWidget(self.connect_state)
        other = _text("Another AI app, or doing it by hand", page)
        other.setFont(font)
        other.setContentsMargins(0, 10, 0, 0)
        box.addWidget(other)
        box.addWidget(_text("Add these lines to the app's list of MCP servers, the way its own help describes. In the "
                            "Claude desktop app the file is opened from Settings > Desktop app > Extensions (older "
                            "versions: Settings > Developer > Edit Config); the lines go inside \"mcpServers\", with a comma "
                            "between them and the entry before.", page))
        self.connect = QPlainTextEdit(page)
        self.connect.setObjectName("mothConnectText")
        self.connect.setReadOnly(True)
        self.connect.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.connect.setPlainText(connect_text(self._bridge))
        self.connect.setMinimumHeight(150)
        self.connect.setMaximumHeight(170)
        box.addWidget(self.connect)
        row = QHBoxLayout()
        self.copy = QPushButton("Copy", page)
        self.copy.setObjectName("mothCopy")
        self.copy.clicked.connect(self._copy)
        self.copied = _text("", page, "mothCopied")
        row.addWidget(self.copy)
        row.addWidget(self.copied, 1)
        box.addLayout(row)
        box.addWidget(_text("Then quit the AI app completely (also from the system tray) and start it again. Do the same "
                            "after every update of Moth Priest.", page))
        box.addStretch(1)
        return page

    def _question(self, question: Ask) -> str:
        box = QuestionDialog(self, question)
        box.exec()
        return box.answer()

    def _connect_claude(self) -> None:
        """Add the bridge to the Claude app's settings file, after asking (see clientconfig.py)."""
        path = clientconfig.find()
        if path is None:
            self.connect_state.setText("No Claude desktop app was found on this PC. If you use another AI app, use the "
                                       "lines below.")
            return
        plan = clientconfig.plan(path, self._bridge)
        if plan.state == "already":
            self.connect_state.setText(f"The Claude app is already connected (its entry \"{plan.name}\"). If its tools don't "
                                       "show, quit the Claude app completely and start it again.")
            return
        if plan.state == "broken":
            self.connect_state.setText(f"Nothing was changed: {plan.problem}. The file: {path}")
            return
        old = [(f"Old entry \"{n}\"", f"starts {g}, which no longer exists") for n, g in plan.stale]
        if plan.state == "tidy":
            rows = [("Settings file", path), *old, ("Kept", f"\"{plan.name}\", which starts this MO2's Moth Priest"),
                    ("Backup", "a copy of the file as it is now, next to it")]
            question = Ask("Moth Priest – change the Claude app's settings?", "Remove old Moth Priest entries from the Claude app?",
                           "The Claude app is already connected to this MO2, but it also tries to start a Moth Priest that "
                           "is no longer there (a deleted or moved MO2) and shows an error for it. Only those old "
                           "entries are removed; everything else in the file stays as it is.", rows,
                           "Afterwards, quit the Claude app completely and start it again.")
        else:
            rows = [("Settings file", path), ("Entry", f"\"{plan.name}\", which starts {self._bridge}"), *old,
                    ("Backup", "a copy of the file as it is now, next to it" if plan.existed else "none needed: the file is new")]
            question = Ask("Moth Priest – change the Claude app's settings?", "Add Moth Priest to the Claude app?",
                           "Only the list of MCP servers in the Claude app's settings file is changed"
                           + (", and old Moth Priest entries whose MO2 is gone are removed" if old else "")
                           + "; everything else in it stays as it is.", rows,
                           "Afterwards, quit the Claude app completely and start it again.")
        if self._ask(question) not in ("yes", "again"):
            self.connect_state.setText("Nothing was changed.")
            return
        try:
            backup = clientconfig.write(plan)
        except (OSError, ValueError) as e:
            self.connect_state.setText(f"Nothing was changed: the file could not be written ({type(e).__name__}).")
            return
        kept = f" The old settings are kept in {backup}." if backup else ""
        what = "Moth Priest's tools then appear in it." if plan.state == "add" else "the error about the old entry is then gone."
        self.connect_state.setText(f"Done.{kept} Now quit the Claude app completely (also from the system tray) and start "
                                   f"it again: {what}")

    def _copy(self) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.connect.toPlainText())
            self.copied.setText("Copied.")

    # -- Settings ------------------------------------------------------------------
    def _settings_page(self) -> QWidget:
        page = QWidget(self)
        box = QVBoxLayout(page)
        box.setSpacing(8)
        self.read_only = QCheckBox("The AI may only look: nothing is changed, started, downloaded or uploaded", page)
        self.ask_downloads = QCheckBox("Ask me before the AI downloads a file from Nexus", page)
        self.let_loose = QCheckBox("Let the Moth loose: the AI may start programs from MO2's list without asking me",
                                   page)
        self.launch_check = QCheckBox("Check the build before I start the game, TexGen or DynDOLOD from MO2, and ask only "
                                      "when something would spoil the run", page)
        for box_, name in ((self.read_only, "mothReadOnly"), (self.ask_downloads, "mothAskDownloads"),
                           (self.let_loose, "mothLetLoose"), (self.launch_check, "mothLaunchCheck")):
            box_.setObjectName(name)
            box.addWidget(box_)
        box.addWidget(_text("Let the Moth loose starts a program unasked only with the arguments set in MO2. A start with "
                            "arguments or a working folder the AI chose is still asked about. Installing a mod, uploading "
                            "your load order and replacing files in a mod are always asked about.", page))

        form = QFormLayout()
        form.setContentsMargins(0, 10, 0, 0)
        self.port = QSpinBox(page)
        self.port.setObjectName("mothPort")
        self.port.setRange(1024, 65535)
        form.addRow("Port on this PC", self.port)
        self.extra = QPlainTextEdit(page)
        self.extra.setObjectName("mothExtra")
        self.extra.setFixedHeight(64)
        self.extra.setPlaceholderText("Rules of your own for the AI, such as your build's do's and don'ts")
        form.addRow("Extra instructions", self.extra)
        analyzer = QHBoxLayout()
        self.analyzer = QLineEdit(page)
        self.analyzer.setObjectName("mothAnalyzer")
        self.analyzer.setPlaceholderText("papyrus_analyzer.exe (empty: a 'Papyrus Analyzer' folder beside MO2)")
        browse = QPushButton("Browse…", page)
        browse.clicked.connect(self._browse)
        analyzer.addWidget(self.analyzer, 1)
        analyzer.addWidget(browse)
        form.addRow("Papyrus Analyzer", analyzer)
        token = QHBoxLayout()
        self.token = QLineEdit(page)
        self.token.setObjectName("mothToken")
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.remove_token = QPushButton("Remove the saved token", page)
        self.remove_token.setObjectName("mothRemoveToken")
        self.remove_token.clicked.connect(self._remove_token)
        token.addWidget(self.token, 1)
        token.addWidget(self.remove_token)
        form.addRow("Load Order Library token", token)
        box.addLayout(form)
        box.addWidget(_text("The port and the extra instructions are used from the next start of MO2 (restart your AI app "
                            "too). The token is kept in your Windows profile, not in MO2's settings, and is never shown "
                            "again once saved.", page))
        row = QHBoxLayout()
        self.saved = _text("", page, "mothSaved")
        self.save_button = QPushButton("Save", page)
        self.save_button.setObjectName("mothSave")
        self.save_button.clicked.connect(self.save)
        row.addWidget(self.saved, 1)
        row.addWidget(self.save_button)
        box.addStretch(1)
        box.addLayout(row)
        return page

    def _browse(self) -> None:
        found, _ = QFileDialog.getOpenFileName(self, "Where is papyrus_analyzer.exe?", self.analyzer.text(),
                                               "papyrus_analyzer.exe (papyrus_analyzer.exe);;Programs (*.exe)")
        if found:
            self.analyzer.setText(found)

    def refresh(self) -> None:
        """Show the settings as they are now."""
        now = self._now = self._values()
        self.state.setText(self._status())
        self.read_only.setChecked(now.read_only)
        self.ask_downloads.setChecked(now.ask_before_downloads)
        self.let_loose.setChecked(not now.ask_before_programs)
        self.launch_check.setChecked(now.launch_check)
        self.port.setValue(now.port)
        self.extra.setPlainText(now.extra_instructions)
        self.analyzer.setText(now.papyrus_analyzer)
        self.token.clear()
        self.token.setPlaceholderText("A token is saved. Type a new one to replace it." if now.has_token
                                      else "None saved: uploads are anonymous. Paste your token here.")
        self.remove_token.setEnabled(now.has_token)

    def changes(self) -> dict[str, Any]:
        """What differs from the saved settings."""
        now = self._now
        shown: dict[str, Any] = {
            "read_only": self.read_only.isChecked(), "ask_before_downloads": self.ask_downloads.isChecked(),
            "ask_before_programs": not self.let_loose.isChecked(), "launch_check": self.launch_check.isChecked(),
            "port": self.port.value(),
            "extra_instructions": self.extra.toPlainText().strip(), "papyrus_analyzer": self.analyzer.text().strip()}
        before = {"read_only": now.read_only, "ask_before_downloads": now.ask_before_downloads,
                  "ask_before_programs": now.ask_before_programs, "launch_check": now.launch_check, "port": now.port,
                  "extra_instructions": now.extra_instructions.strip(), "papyrus_analyzer": now.papyrus_analyzer.strip()}
        changed = {key: value for key, value in shown.items() if value != before[key]}
        if self.token.text().strip():
            changed["lol_token"] = self.token.text().strip()
        return changed

    def _apply(self, changed: dict[str, Any]) -> None:
        problem = self._save(changed) if changed else ""
        port_changed = "port" in changed
        self.refresh()
        if problem:
            self.saved.setText(f"Not saved: {problem}")
        elif not changed:
            self.saved.setText("Nothing was changed.")
        else:
            self.saved.setText("Saved." + (" The new port is used after MO2 and your AI app are restarted." if port_changed else ""))

    def save(self) -> None:
        self._apply(self.changes())

    def _remove_token(self) -> None:
        self._apply({"lol_token": ""})
