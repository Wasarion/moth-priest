"""The window in which MO2 puts a question to the user: the moth, a headline that says what is asked, the details
as a list, a tick box for "don't ask again" where that is allowed, and Yes / No with No as the default.

Everything is shown as plain text. Text that came from the AI or from a file can't be rendered as rich text, and
the callers have passed it through mcp.shown() before it gets here. Nothing here calls mobase.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QPalette, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                             QWidget)

from .mcp import Ask

ICON_FILE = Path(__file__).resolve().parent / "moth.png"
ICON_SIZE = 48
WIDTH = 520          # the window's least width; long values wrap inside it
BREAK_AFTER = "\\/"  # a long path may wrap after these
RUN = 48             # ... and any other unbroken run of characters after this many
NAME_WIDTH = 170     # a detail's name wraps at this width, so a long name can't push the values far to the right


def soft_breaks(text: str) -> str:
    """The same text with invisible break points, so a long path or a long word wraps instead of making the window
    as wide as the screen. Only for showing: nothing is added that can be seen."""
    out: list[str] = []
    run = 0
    for ch in text:
        out.append(ch)
        run = 0 if ch.isspace() else run + 1
        if ch in BREAK_AFTER or run >= RUN:
            out.append("\u200b")  # zero-width space: a place where Qt may wrap the line
            run = 0
    return "".join(out)


def moth() -> QPixmap | None:
    """The plugin's icon, or None when the file is missing (the window then has no picture)."""
    pix = QPixmap(str(ICON_FILE))
    return None if pix.isNull() else pix


def _label(text: str, name: str, parent: QWidget) -> QLabel:
    label = QLabel(parent)
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)  # never rich text: see the module's first lines
    label.setText(soft_breaks(text))
    label.setWordWrap(True)
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    return label


def _muted(label: QLabel) -> QLabel:
    """A quieter colour taken from MO2's own theme, so it fits a light and a dark one."""
    palette = label.palette()
    palette.setColor(QPalette.ColorRole.WindowText, palette.color(QPalette.ColorRole.PlaceholderText))
    label.setPalette(palette)
    return label


class QuestionDialog(QDialog):
    """One question. After exec(), answer() is "yes", "again" (yes, and the tick box was ticked) or "no".
    No is the default button, and Esc or closing the window is a no."""

    def __init__(self, parent: QWidget | None, question: Ask) -> None:
        super().__init__(parent)
        self.setObjectName("mothQuestion")
        self.setWindowTitle(question.title)
        self.setMinimumWidth(WIDTH)
        self._answer = "no"
        pix = moth()
        if pix is not None:
            self.setWindowIcon(QIcon(pix))

        body = QHBoxLayout()
        body.setSpacing(16)
        if pix is not None:
            picture = QLabel(self)
            picture.setObjectName("mothPicture")
            picture.setPixmap(pix.scaled(ICON_SIZE, ICON_SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
            body.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(6)
        headline = _label(question.headline, "mothHeadline", self)
        font = headline.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.3)
        headline.setFont(font)
        text.addWidget(headline)
        if question.intro:
            text.addWidget(_muted(_label(question.intro, "mothIntro", self)))
        if question.rows:
            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(6)
            grid.setContentsMargins(0, 8, 0, 0)
            for at, (name, value) in enumerate(question.rows):
                row_name = _muted(_label(name, f"mothRowName{at}", self))
                row_name.setMaximumWidth(NAME_WIDTH)
                grid.addWidget(row_name, at, 0)
                grid.addWidget(_label(value, f"mothRowValue{at}", self), at, 1)
            grid.setColumnStretch(1, 1)
            text.addLayout(grid)
        if question.note:
            note = _muted(_label(question.note, "mothNote", self))
            note.setContentsMargins(0, 8, 0, 0)
            text.addWidget(note)
        body.addLayout(text, 1)

        self.again: QCheckBox | None = None
        if question.again:  # on a line of its own: beside the buttons a long text would be cut off
            self.again = QCheckBox(question.again, self)
            self.again.setObjectName("mothAgain")
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.yes = QPushButton("Yes", self)
        self.yes.setObjectName("mothYes")
        self.yes.setAutoDefault(False)  # Enter never says yes
        self.no = QPushButton("No", self)
        self.no.setObjectName("mothNo")
        self.no.setDefault(True)
        self.yes.clicked.connect(self._said_yes)
        self.no.clicked.connect(self.reject)
        buttons.addWidget(self.yes)
        buttons.addWidget(self.no)

        whole = QVBoxLayout(self)
        whole.setSpacing(18)
        whole.addLayout(body)
        if self.again is not None:
            whole.addWidget(self.again)
        whole.addLayout(buttons)
        self.no.setFocus()

    def _said_yes(self) -> None:
        self._answer = "again" if self.again is not None and self.again.isChecked() else "yes"
        self.accept()

    def answer(self) -> str:
        return self._answer
