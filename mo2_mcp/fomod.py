"""Read and drive MO2's FOMOD installer window (modorganizer-installer_fomod's FomodInstallerDialog).

The window is found by its object names, from MO2's fomodinstallerdialog.ui and .cpp:
- the QDialog "FomodInstallerDialog", run with exec(), so it is modal;
- "nameCombo" for the mod name, and "stepsStack", a QStackedWidget with one QGroupBox per page;
- on a page, a QGroupBox per group, each holding buttons named "choice" (QRadioButton for pick-one groups,
  QCheckBox otherwise; all checked and disabled when the whole group is required), plus a "none" radio button
  for "at most one" groups;
- "nextBtn" (text "Next", "Install" on the last page, or "Disabled", with a tooltip naming what is missing),
  "prevBtn" and "cancelBtn".

Options react to clicked(), so changes are always made with click(). GUI thread only. No mobase.
"""
from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox, QGroupBox, QLabel, QProgressDialog,
                             QPushButton, QRadioButton, QStackedWidget, QWidget)

DIALOG = "FomodInstallerDialog"
ACTIONS = ("", "next", "back", "install", "cancel")
MAX_DESCRIPTION = 300


def find() -> QWidget | None:
    """The FOMOD window MO2 is waiting on, if that is the window in front."""
    w = QApplication.activeModalWidget()
    if w is not None and w.isVisible() and w.objectName() == DIALOG:
        return w
    return None


def progress_open() -> str:
    """The title of MO2's progress window (extracting or installing files) if it is the window in front, else ""."""
    w = QApplication.activeModalWidget()
    if isinstance(w, QProgressDialog) and w.isVisible():
        return w.windowTitle() or w.labelText() or "progress"
    return ""


def _label(button: QPushButton | None) -> str:
    """The Next button's state in English whatever MO2's language: MO2 sets it with tr() in the
    "FomodInstallerDialog" context, so it is compared with the same translations."""
    if button is None:
        return ""
    text = button.text()
    for word in ("Install", "Next", "Disabled"):
        if text in (word, QCoreApplication.translate("FomodInstallerDialog", word)):
            return word
    return text.replace("&", "")


def _small(dlg: QWidget) -> bool:
    """MO2's "small install": a FOMOD with no page to show (no options, or all hidden by conditions). MO2 hides the
    steps and the Next button (still reading "Next") installs (transformToSmallInstall)."""
    stack = dlg.findChild(QStackedWidget, "stepsStack")
    return stack is None or stack.count() == 0 or stack.isHidden()


def _groups(dlg: QWidget) -> list[tuple[str, list[QAbstractButton]]]:
    stack = dlg.findChild(QStackedWidget, "stepsStack")
    page = stack.currentWidget() if stack is not None else None
    out = []
    for box in page.findChildren(QGroupBox) if page is not None else []:
        lay = box.layout()
        if lay is None:
            continue
        buttons = []
        for i in range(lay.count()):
            item = lay.itemAt(i)
            w = item.widget() if item is not None else None
            if isinstance(w, QAbstractButton) and w.objectName() in ("choice", "none"):
                buttons.append(w)
        if buttons:
            out.append((box.title().strip(), buttons))
    return out


AT_LEAST_ONE_LABEL = "Select one or more of these options:"  # MO2 puts it right before a SelectAtLeastOne group


def _at_least_one(box: QWidget | None) -> bool:
    """A SelectAtLeastOne group: MO2's label right before its box, or Next disabled naming it (readGroup and
    updateNextbtnText in modorganizer-installer_fomod)."""
    if box is None:
        return False
    parent = box.parentWidget()
    lay = parent.layout() if parent is not None else None
    if lay is not None:
        i = lay.indexOf(box)
        item = lay.itemAt(i - 1) if i > 0 else None
        label = item.widget() if item is not None else None
        texts = {AT_LEAST_ONE_LABEL, QCoreApplication.translate("FomodInstallerDialog", AT_LEAST_ONE_LABEL)}
        if isinstance(label, QLabel) and label.text().strip() in texts:
            return True
    window = box.window()  # PyQt6 6.12 types this as optional
    nxt = window.findChild(QPushButton, "nextBtn") if window is not None else None
    title = box.title().strip() if isinstance(box, QGroupBox) else ""
    return bool(nxt is not None and not nxt.isEnabled() and title and title in _needs_selection(nxt.toolTip()))


def _needs_selection(tooltip: str) -> list[str]:
    """The groups a disabled Next button names: MO2 lists them after ": ", joined by ", "."""
    _, sep, names = tooltip.rpartition(": ")
    return [n.strip() for n in names.split(", ") if n.strip()] if sep else []


def _kind(buttons: list[QAbstractButton]) -> str:
    if any(isinstance(b, QRadioButton) for b in buttons):
        return "pick one"
    if all(b.isChecked() and not b.isEnabled() for b in buttons):
        return "all required"
    if _at_least_one(buttons[0].parentWidget() if buttons else None):
        return "pick at least one"
    return "pick any"


def _description(b: QAbstractButton) -> str:
    try:
        value = b.property("description")
    except TypeError:  # a property PyQt can't convert
        value = None
    text = str(value or "").strip()
    return text if len(text) <= MAX_DESCRIPTION else text[:MAX_DESCRIPTION - 1] + "…"


def describe(dlg: QWidget) -> dict[str, Any]:
    """The current page: its groups, options and the state of the buttons."""
    stack = dlg.findChild(QStackedWidget, "stepsStack")
    combo = dlg.findChild(QComboBox, "nameCombo")
    nxt = dlg.findChild(QPushButton, "nextBtn")
    prev = dlg.findChild(QPushButton, "prevBtn")
    mod_name = combo.currentText() if combo is not None else ""
    if _small(dlg):
        return {"mod_name": mod_name, "small_install": True, "page": {"number": 0, "title": ""}, "groups": [],
                "next": "Install", "can_back": False,
                "note": "This FOMOD has no options to choose: it installs its files as they are."}
    page = stack.currentWidget() if stack is not None else None
    out: dict[str, Any] = {
        "mod_name": mod_name,
        "page": {"number": (stack.currentIndex() + 1) if stack is not None else 0,
                 "title": page.title().strip() if isinstance(page, QGroupBox) else ""},
        "groups": [{"name": name, "kind": _kind(buttons),
                    "options": [{"name": b.text().strip(), "checked": b.isChecked(), "enabled": b.isEnabled(),
                                 "description": _description(b)} for b in buttons]}
                   for name, buttons in _groups(dlg)],
        "next": _label(nxt),
        "can_back": bool(prev is not None and prev.isEnabled() and prev.isVisible()),
    }
    if nxt is not None and not nxt.isEnabled():
        out["next_blocked_by"] = nxt.toolTip()
    return out


def _resolve(groups: list[tuple[str, list[QAbstractButton]]], name: str) -> tuple[str, QAbstractButton]:
    """(group, button) for an option name as the user wrote it: the whole text as an option name first (names
    like "1K/2K" are common), then "Group/Option" split at each "/" (group names can hold "/" too)."""
    want = name.strip().lower()
    hits = [(g, b) for g, buttons in groups for b in buttons if b.text().strip().lower() == want]
    if not hits:
        for i, ch in enumerate(want):
            if ch != "/":
                continue
            g_want, o_want = want[:i].strip(), want[i + 1:].strip()
            hits = [(g, b) for g, buttons in groups if g.lower() == g_want
                    for b in buttons if b.text().strip().lower() == o_want]
            if hits:
                break
    if not hits:
        listed = "; ".join(f"{g}: {', '.join(b.text().strip() for b in buttons)}" for g, buttons in groups)
        raise ValueError(f"No option \"{name}\" on this page. Options: {listed}")
    if len(hits) > 1:
        raise ValueError(f"\"{name}\" is in several groups ({', '.join(g for g, _ in hits)}): write it as "
                         f"\"Group/Option\".")
    return hits[0]


def apply(dlg: QWidget, select: list[str], unselect: list[str], action: str) -> None:
    """Tick `select`, untick `unselect`, then press `action` ("next", "back", "install", "cancel" or "").
    Every name is checked before anything is clicked; ValueError says why something was refused."""
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(a for a in ACTIONS if a)}")
    if _small(dlg):
        if select or unselect:
            raise ValueError("This FOMOD has no options to choose (a small install).")
        if action == "next":
            raise ValueError("This FOMOD has no options: its button installs, so use action \"install\".")
        if action == "back":
            raise ValueError("Can't go back: this FOMOD has no pages.")
    groups = _groups(dlg)
    picked = [_resolve(groups, n) for n in select]
    dropped = [_resolve(groups, n) for n in unselect]
    seen: dict[str, str] = {}
    for n, (g, b) in zip(select, picked):
        if isinstance(b, QRadioButton):
            if g in seen:
                raise ValueError(f"\"{seen[g]}\" and \"{n}\" are both in the pick-one group \"{g}\": choose one.")
            seen[g] = n
    picks = [b for _, b in picked]
    drops = [b for _, b in dropped]
    for n, b in zip(select + unselect, picks + drops):
        if not b.isEnabled():
            raise ValueError(f"\"{n}\" can't be changed on this page (it is disabled or required).")
    for n, b in zip(unselect, drops):
        if not isinstance(b, QCheckBox):
            raise ValueError(f"\"{n}\" is in a pick-one group: select another option instead of unselecting it.")
    for b in picks:
        if not b.isChecked():
            b.click()
    for b in drops:
        if b.isChecked():
            b.click()
    if not action:
        return
    nxt = dlg.findChild(QPushButton, "nextBtn")
    if action in ("next", "install"):
        if nxt is None or not nxt.isEnabled():
            reason = nxt.toolTip() if nxt is not None else "no Next button"
            raise ValueError(f"Next is disabled (the options above were set): {reason}")
        is_last = _small(dlg) or _label(nxt) == "Install"
        if action == "install" and not is_last:
            raise ValueError("This is not the last page yet: press next first (the options above were set).")
        if action == "next" and is_last:
            raise ValueError("This is the last page: the button installs, so use action \"install\" "
                             "(the options above were set).")
        nxt.click()
    else:
        btn = dlg.findChild(QPushButton, "prevBtn" if action == "back" else "cancelBtn")
        if btn is None or not btn.isEnabled():
            raise ValueError(f"Can't {action} on this page.")
        btn.click()
