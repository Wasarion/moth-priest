"""The status light in MO2's status bar and the "Moth Priest" tab next to MO2's Log tab.

Built on MO2's GUI thread when its window is ready, and redrawn from the Activity record by a
500 ms timer. Nothing here calls mobase, and tool calls never wait for anything here.
"""

from __future__ import annotations

import logging
import re
from typing import Callable

from PyQt6.QtCore import QPointF, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QIcon, QPainter, QPixmap, QRadialGradient
from PyQt6.QtWidgets import (QCheckBox, QDockWidget, QHBoxLayout, QHeaderView, QLineEdit, QMainWindow, QMenu,
                             QStatusBar, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .activity import Activity, Call, cut
from .questionui import moth

log = logging.getLogger("mo2_mcp")

REFRESH_MS = 500
COLOURS = {"grey": "#8a8f98", "green": "#3fb950", "blue": "#4493f8", "amber": "#e3a008", "red": "#f85149"}
FAILED = "#f85149"
DECLINED = "#808080"  # a call the user said no to: grey, not the red of a failure
COLUMNS = ["Time", "Tool", "Asked", "Result", "Took", "Backup"]
DOT = 16
LIGHT_TEXT = 60  # characters in the status bar; the tooltip has the whole text


def _state(colour: str, text: str) -> tuple[str, str]:
    """What the light shows, without the seconds counter: the light keeps its width while only that changes."""
    return colour, re.sub(r"\(\d+ s\)", "", text)


def _dot(colour: str) -> QIcon:
    """A round light with a soft glow and a highlight, like a small LED."""
    pix = QPixmap(DOT, DOT)
    pix.fill(Qt.GlobalColor.transparent)
    base = QColor(COLOURS.get(colour, COLOURS["grey"]))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    glow = QRadialGradient(QPointF(DOT / 2, DOT / 2), DOT / 2)
    halo = QColor(base)
    halo.setAlpha(90)
    edge = QColor(base)
    edge.setAlpha(0)
    glow.setColorAt(0.55, halo)
    glow.setColorAt(1.0, edge)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(glow))
    painter.drawEllipse(0, 0, DOT, DOT)
    core = QRadialGradient(QPointF(DOT * 0.42, DOT * 0.38), DOT * 0.36)
    core.setColorAt(0.0, base.lighter(170))
    core.setColorAt(1.0, base)
    painter.setBrush(QBrush(core))
    inset = DOT * 0.2
    painter.drawEllipse(QPointF(DOT / 2, DOT / 2), DOT / 2 - inset, DOT / 2 - inset)
    painter.end()
    return QIcon(pix)


class StatusUi:
    def __init__(self, win: QMainWindow, activity: Activity, waits: Callable[[], tuple[str, str]],
                 version: str, port: int, open_panel: Callable[[], None] | None = None) -> None:
        self.win = win
        self.open_panel = open_panel
        self._problems: set[int] = set()  # calls that really failed (a No from the user is not one)
        self.activity = activity
        self.waits = waits
        self.version = version
        self.port = port
        self._rows: dict[int, QTreeWidgetItem] = {}
        self._pending: set[int] = set()
        self._shown: tuple[str, str] | None = None
        self._state_shown: tuple[str, str] | None = None
        self._icons: dict[str, QIcon] = {}
        self._failed_once = False

        self.dock = QDockWidget("Moth Priest", win)
        self.dock.setObjectName("mo2mcpActivityDock")
        pix = moth()
        if pix is not None:
            self.dock.setWindowIcon(QIcon(pix))
        inside = QWidget(self.dock)
        self.filter = QLineEdit(inside)
        self.filter.setObjectName("mothFilter")
        self.filter.setPlaceholderText("Filter: a tool or any text")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter_rows)
        self.only_problems = QCheckBox("Only problems", inside)
        self.only_problems.setObjectName("mothOnlyProblems")
        self.only_problems.toggled.connect(self._filter_rows)
        above = QHBoxLayout()
        above.setContentsMargins(4, 2, 4, 0)
        above.addWidget(self.filter, 1)
        above.addWidget(self.only_problems)
        if open_panel is not None:
            self.panel_button = QToolButton(inside)
            self.panel_button.setObjectName("mothPanelButton")
            self.panel_button.setText("Settings and connect…")
            self.panel_button.setAutoRaise(True)
            self.panel_button.clicked.connect(open_panel)
            above.addWidget(self.panel_button)
        self.tree = QTreeWidget(inside)
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        header = self.tree.header()
        if header is not None:
            header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            header.setStretchLastSection(True)
        whole = QVBoxLayout(inside)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(2)
        whole.addLayout(above)
        whole.addWidget(self.tree)
        self.dock.setWidget(inside)
        self._place_dock()

        self.light: QToolButton | None = None
        bar = win.findChild(QStatusBar)  # MO2's own; never create one
        if bar is not None:
            self.light = QToolButton(bar)
            self.light.setObjectName("mo2mcpStatusLight")
            self.light.setAutoRaise(True)
            self.light.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.light.clicked.connect(self.toggle)
            self.light.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.light.customContextMenuRequested.connect(lambda at: self.menu().exec(self.light.mapToGlobal(at)) if self.light else None)
            bar.addPermanentWidget(self.light)

        self.timer = QTimer(self.dock)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.update)
        self.timer.start()
        self.update()

    def _place_dock(self) -> None:
        if self.win.restoreDockWidget(self.dock):  # MO2 restored the place the user gave it last time
            return
        logdock = self.win.findChild(QDockWidget, "logDock")
        area = self.win.dockWidgetArea(logdock) if logdock is not None else Qt.DockWidgetArea.BottomDockWidgetArea
        if area == Qt.DockWidgetArea.NoDockWidgetArea:
            area = Qt.DockWidgetArea.BottomDockWidgetArea
        self.win.addDockWidget(area, self.dock)
        if logdock is not None:
            self.win.tabifyDockWidget(logdock, self.dock)
            logdock.raise_()  # MO2's own log stays in front; the light shows our tab
            if logdock.isHidden():  # the user hid MO2's log panel: don't pop up a panel of our own
                self.dock.hide()

    def menu(self) -> QMenu:
        """The light's right-click menu."""
        menu = QMenu(self.light)
        show = menu.addAction("Show or hide the Moth Priest tab")
        if show is not None:
            show.triggered.connect(self.toggle)
        if self.open_panel is not None:
            panel = menu.addAction("Settings and connect…")
            if panel is not None:
                panel.triggered.connect(self.open_panel)
        return menu

    def _filter_rows(self, *_: object) -> None:
        """Hide the rows that the filter text or "Only problems" leaves out."""
        wanted = self.filter.text().strip().lower()
        only = self.only_problems.isChecked()
        for call_id, item in self._rows.items():
            text = " ".join(item.text(col) for col in range(len(COLUMNS))).lower()
            item.setHidden((bool(wanted) and wanted not in text) or (only and call_id not in self._problems))

    def toggle(self) -> None:
        if self.dock.isHidden() or self.dock.visibleRegion().isEmpty():
            self.dock.show()
            self.dock.raise_()
        else:
            self.dock.hide()

    def update(self) -> None:
        try:
            self._update()
        except Exception as e:  # noqa: BLE001 — never let a drawing problem reach MO2
            if not self._failed_once:
                self._failed_once = True
                log.error(f"Moth Priest: status light not updated: {e}")

    def _update(self) -> None:
        try:
            installing, running = self.waits()
        except Exception:  # noqa: BLE001
            installing, running = "", ""
        calls = self.activity.recent()
        if self.light is not None:
            colour, text = self.activity.light(installing, running)
            if (colour, text) != self._shown:
                self._shown = (colour, text)
                if colour not in self._icons:
                    self._icons[colour] = _dot(colour)
                self.light.setIcon(self._icons[colour])
                self.light.setText(cut(text, LIGHT_TEXT))
                # Grow while only the seconds change (no jumping); start over when the state itself changes.
                state = _state(colour, text)
                floor = self.light.minimumWidth() if state == self._state_shown else 0
                self._state_shown = state
                self.light.setMinimumWidth(max(floor, self.light.sizeHint().width()))
            total = calls[-1].id if calls else 0
            self.light.setToolTip(f"{text}\nMoth Priest {self.version} on 127.0.0.1:{self.port}\n"
                                  f"{total} tool calls since MO2 started\nClick to show or hide the Moth Priest tab; "
                                  "right-click for the settings")
        self._sync_rows(calls)

    def _sync_rows(self, calls: list[Call]) -> None:
        kept = {c.id for c in calls}
        for gone in [i for i in self._rows if i not in kept]:
            item = self._rows.pop(gone)
            self._pending.discard(gone)
            self._problems.discard(gone)
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))
        added = False
        for call in calls:
            item = self._rows.get(call.id)
            if item is None:
                item = QTreeWidgetItem([call.clock, call.tool, call.asked, "…", "", ""])
                item.setToolTip(2, call.asked)
                self.tree.addTopLevelItem(item)
                self._rows[call.id] = item
                self._pending.add(call.id)
                added = True
            if call.id in self._pending and call.finished is not None:
                self._pending.discard(call.id)
                item.setText(3, ("✓ " if call.ok else "– " if call.declined else "✗ ") + call.result)
                item.setToolTip(3, call.result)
                item.setText(4, f"{call.finished - call.started:.1f} s")
                item.setText(5, call.backup)
                if not call.ok and not call.declined:
                    self._problems.add(call.id)
                if not call.ok:
                    colour = QColor(DECLINED if call.declined else FAILED)
                    for col in range(len(COLUMNS)):
                        item.setForeground(col, QBrush(colour))
        if self.filter.text().strip() or self.only_problems.isChecked():
            self._filter_rows()
        if added:
            self.tree.scrollToBottom()
