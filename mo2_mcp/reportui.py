"""The Moth Report window, and the moth button in MO2's toolbar that opens it.

The window opens at once and shows a waiting line; the report itself is made on a worker thread and shown when it is
ready, so MO2 never waits for it. The report is made as plain text (that is what Copy gives and what is saved as
Moth Report.txt); the window draws that text with headings, a coloured verdict and lists, in colours that suit a dark
or a light MO2 theme. Nothing here calls mobase: the window gets the functions that make the report.
"""

from __future__ import annotations

import html
import logging
import threading
from typing import Any, Callable

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QAction, QDesktopServices, QIcon, QPalette
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMainWindow, QPushButton, QTextBrowser,
                             QToolBar, QVBoxLayout, QWidget)

from .cells import MODMAPPER
from .mothreport import FIRST, OFFER, VERDICTS
from .questionui import ICON_SIZE, moth

log = logging.getLogger("mo2_mcp")

TITLE = "The Moth Report"
ACTION = "mothReportAction"
READING = "The moths are reading your build…"
DEEPER = "The moths are looking deeper… This takes a few minutes. You can keep using MO2 meanwhile."
MODMAPPER_TIP = ("Opens modmapper.com, MO2's mods folder and this profile's folder. To see your load order on the map: "
                 "1. drag the mods folder into the page (it reads the plugins in your browser; nothing is uploaded), "
                 "2. then drag plugins.txt from the profile folder, so the page uses your load order.")


# Colours for the drawn report: (dark theme, light theme).
COLOURS = {
    "heading": ("#d4b97a", "#7a5c14"),   # the Moth Priest theme's gold
    "muted": ("#9aa59f", "#5f6b66"),
    "green": ("#1f3d2c", "#e3f4e8"), "green_text": ("#cdebd6", "#14532d"),
    "amber": ("#3d3418", "#fbf0cf"), "amber_text": ("#f5dfa0", "#6b4e0a"),
    "red": ("#432222", "#f9dede"), "red_text": ("#f3c2c2", "#7f1d1d"),
}
VERDICT_KIND = {text: kind for kind, text in VERDICTS.items()}
QUIET = (OFFER, FIRST, READING, DEEPER)  # lines drawn small and muted, not as headings


def report_html(text: str, dark: bool = True) -> str:
    """The plain-text report drawn as rich text: the profile and time as a subtitle, the verdict as a coloured band,
    the section lines as gold headings, indented lines as lists. Any other text (the waiting line, an error) is
    shown as it is. Only the report's known shapes are styled; every line's words are kept."""
    c = {k: v[0 if dark else 1] for k, v in COLOURS.items()}
    esc = html.escape
    lines = text.rstrip("\n").split("\n")
    if not lines or not lines[0].startswith("THE MOTH REPORT — "):
        return "".join(f'<p style="margin:0 0 6px 0">{esc(ln) or "&nbsp;"}</p>' for ln in lines)
    out: list[str] = []
    head = lines[0].split(" — ")
    out.append(f'<p style="color:{c["muted"]}; margin:0 0 10px 0">{esc(" · ".join(head[1:]))}</p>')
    items: list[str] = []

    def dots(body: str) -> str:
        return f' <span style="color:{c["muted"]}">·</span> '.join(esc(p) for p in body.split(" · "))

    def flush() -> None:
        if items:
            out.append('<ul style="margin:0 0 2px 0; -qt-list-indent:1">' + "".join(items) + "</ul>")
            items.clear()

    for line in lines[1:]:
        if not line.strip():
            flush()
            continue
        if line in VERDICT_KIND:
            flush()
            kind = VERDICT_KIND[line]
            out.append(f'<table width="100%" cellpadding="10" cellspacing="0" style="margin:0 0 12px 0">'
                       f'<tr><td style="background-color:{c[kind]}; color:{c[kind + "_text"]}; font-size:large; '
                       f'font-weight:600">{esc(line)}</td></tr></table>')
        elif line.startswith("  • "):
            items.append(f'<li style="margin:0 0 3px 0">{dots(line[4:])}</li>')
        elif line.startswith("  "):  # a finding with its own light, or a line of The build
            flush()
            out.append(f'<p style="margin:0 0 4px 16px">{dots(line[2:])}</p>')
        else:
            flush()
            if line.startswith(QUIET) or line.startswith("The moths are"):
                out.append(f'<p style="color:{c["muted"]}; font-style:italic; margin:12px 0 0 0">{esc(line)}</p>')
            else:
                title, since = line, ""
                if line.endswith(")") and " (" in line:
                    title, since = line[:line.rindex(" (")], line[line.rindex(" (") + 1:]
                out.append(f'<p style="color:{c["heading"]}; font-weight:600; margin:12px 0 3px 0">{esc(title)}'
                           + (f' <span style="color:{c["muted"]}; font-weight:normal">{esc(since)}</span>' if since else "")
                           + "</p>")
    flush()
    return "".join(out)


class ReportView(QTextBrowser):
    """The report's text area: shows the report drawn by report_html, while toPlainText() still gives the plain text
    (for Copy and the tests). Links open in the browser."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._plain = ""
        self.setOpenExternalLinks(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # opening the window doesn't light up the text area
        doc = self.document()
        if doc is not None:
            doc.setDocumentMargin(10)
            doc.setIndentWidth(18)  # list bullets line up with the other indented lines

    def setPlainText(self, text: str | None) -> None:  # noqa: N802 — Qt's name
        self._plain = text or ""
        self.ensurePolished()  # the MO2 theme's colours are in the palette only after polishing
        light_text = self.palette().color(QPalette.ColorRole.Text).lightness() > 128
        self.setHtml(report_html(self._plain, dark=light_text))

    def toPlainText(self) -> str:  # noqa: N802 — Qt's name
        return self._plain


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

        self.text = ReportView(self)
        self.text.setObjectName("reportText")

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
