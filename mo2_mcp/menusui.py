"""The "Menus", "Hotkeys" and "Shaders" tabs: every settings menu in the build, grouped by how it keeps its settings
(check_menus), every hotkey with the keys that collide (check_hotkeys), and Community Shaders' features, presets and
your settings (check_community_shaders). It goes in MO2's right-hand tab row, after Downloads, where it gets the window's full height; if that
row can't be found it is a panel next to the Moth Priest tab instead.

The list goes out of date when mods or plugins are added, removed or switched on or off; it is checked
again a few seconds later if the tab is in view, otherwise as soon as it comes into view. The check runs
on a worker thread (it reads scripts, plugins and archives); its result is drawn on MO2's GUI thread.
Nothing here calls mobase.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QFont
from PyQt6.QtWidgets import (QAbstractItemView, QDockWidget, QHBoxLayout, QHeaderView, QLabel, QMainWindow, QPushButton,
                             QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .mothreport import short_save_name

log = logging.getLogger("mo2_mcp")

COLUMNS = ["Menu", "Mod", "Plugin", "Settings"]
SETTLE_MS = 3000  # wait this long after the last change before checking again
DOWNLOADS_TAB = "downloadTab"  # objectName of the Downloads page in MO2's right-hand tab row (mainwindow.ui)
NEW = "#3fb950"
PROBLEM = "#f85149"
QUIET = "#8a8f98"
SAVES_TEXT = {
    "automatic": "saved for every new character",
    "presets": "own save/load ({framework})",
    "presets_need": "save/load needs {framework} (not installed)",
    "save_only": "kept in the save only",
    "file": "settings files",
}
GROUPS = [  # (title, test, tooltip)
    ("Won't show", lambda m: m.get("status", "ok") != "ok",
     "The mod is enabled, but the plugin with the menu's quest is switched off."),
    ("Saved automatically (MCM Helper)", lambda m: m.get("status", "ok") == "ok" and m["type"] == "mcm_helper",
     "MCM Helper writes every change to MCM\\Settings\\<menu>.ini, and every new character starts with it."),
    ("Own save/load", lambda m: m.get("status", "ok") == "ok" and m["saves"] in ("presets", "presets_need"),
     "The menu can save its settings to a file and load them on a new character (look for a preset or "
     "export/import page in the menu)."),
    ("Set by hand for each new character", lambda m: m.get("status", "ok") == "ok" and m["saves"] == "save_only",
     "These menus keep their values in the save only."),
    ("Other menus (SKSE plugins)", lambda m: m["type"] == "overlay",
     "Menus drawn by SKSE plugins. Their settings are files, shared by every save."),
]


class CheckTab:
    """A tab that shows the result of a check and checks again when the build changed: the Menus and Hotkeys
    tabs. Subclasses set TITLE, NAME (object names), COLUMNS and WHAT, and draw the result in _draw."""

    TITLE = "Check"
    NAME = "Check"
    COLUMNS: list[str] = []
    WHAT = "the build"

    def __init__(self, win: QMainWindow, scan: Callable[[], dict[str, Any]], post: Callable[[Callable[[], None]], None],
                 beside: QDockWidget | None = None) -> None:
        self.win = win
        self.scan = scan
        self.post = post
        self.stale = True
        self.running = False
        self.again = False
        self.result: dict[str, Any] | None = None
        self.error = ""
        self.checked_at = ""

        body = QWidget()
        body.setObjectName(f"mo2mcp{self.NAME}Page")
        self.body = body
        layout = QVBoxLayout(body)
        layout.setContentsMargins(2, 2, 2, 2)
        top = QHBoxLayout()
        self.button = QPushButton("Check now", body)
        self.button.setObjectName(f"mo2mcp{self.NAME}Check")
        self.button.clicked.connect(self.check)
        self.label = QLabel("Not checked yet.", body)
        self.label.setObjectName(f"mo2mcp{self.NAME}Status")
        self.label.setWordWrap(True)
        top.addWidget(self.button)
        top.addWidget(self.label, 1)
        layout.addLayout(top)
        self.tree = QTreeWidget(body)
        self.tree.setObjectName(f"mo2mcp{self.NAME}Tree")
        self.tree.setColumnCount(len(self.COLUMNS))
        self.tree.setHeaderLabels(self.COLUMNS)
        self.tree.setAlternatingRowColors(True)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)  # smooth, not a row at a time
        self.tree.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.tree.header()
        if header is not None:
            header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            header.setStretchLastSection(True)
        layout.addWidget(self.tree, 1)

        self.timer = QTimer(body)
        self.timer.setSingleShot(True)
        self.timer.setInterval(SETTLE_MS)
        self.timer.timeout.connect(self._settled)

        self.dock: QDockWidget | None = None
        self.tabs = self._find_tabs(win)
        if self.tabs is not None:
            self.tabs.addTab(body, self.TITLE)
            self.tabs.currentChanged.connect(lambda _: self._shown(self.visible()))
        else:
            self.dock = QDockWidget(self.TITLE, win)
            self.dock.setObjectName(f"mo2mcp{self.NAME}Dock")
            self.dock.setWidget(body)
            self._place(self.dock, beside)
            self.dock.visibilityChanged.connect(self._shown)

    @staticmethod
    def _find_tabs(win: QMainWindow) -> QTabWidget | None:
        """MO2's right-hand tab row (Plugins, Archives, Data, Saves, Downloads): the tab widget that holds the
        Downloads page."""
        for tabs in win.findChildren(QTabWidget):
            for i in range(tabs.count()):
                page = tabs.widget(i)
                if page is not None and page.objectName() == DOWNLOADS_TAB:
                    return tabs
        return None

    def _place(self, dock: QDockWidget, beside: QDockWidget | None) -> None:
        if self.win.restoreDockWidget(dock):
            return
        area = self.win.dockWidgetArea(beside) if beside is not None else Qt.DockWidgetArea.BottomDockWidgetArea
        if area == Qt.DockWidgetArea.NoDockWidgetArea:
            area = Qt.DockWidgetArea.BottomDockWidgetArea
        self.win.addDockWidget(area, dock)
        if beside is not None:
            self.win.tabifyDockWidget(beside, dock)
            beside.raise_()  # don't take the front tab from MO2's log or the Moth Priest tab

    def visible(self) -> bool:
        if self.tabs is not None and self.tabs.currentWidget() is not self.body:
            return False
        if self.dock is not None and self.dock.isHidden():
            return False
        return self.body.isVisible() and not self.body.visibleRegion().isEmpty()

    # -- going out of date ---------------------------------------------------
    def mark_stale(self, *_: Any) -> None:
        """Mods or plugins changed (MO2 calls this on its GUI thread)."""
        try:
            self.stale = True
            self._status()
            if self.visible():
                self.timer.start()
        except Exception as e:  # noqa: BLE001 — never let the tab disturb MO2
            log.error(f"Moth Priest: {self.TITLE} tab: {e}")

    def _shown(self, visible: bool) -> None:
        if visible and self.stale and not self.running:
            self.timer.start(300)

    def _settled(self) -> None:
        if self.stale and self.visible():
            self.check()

    # -- checking --------------------------------------------------------------
    def check(self) -> None:
        if self.running:
            self.again = True
            return
        self.timer.stop()
        self.running = True
        self.stale = False
        self._status()
        threading.Thread(target=self._work, name="mo2mcp-menus", daemon=True).start()

    def _work(self) -> None:
        try:
            result: dict[str, Any] | None = self.scan()
            error = ""
        except Exception as e:  # noqa: BLE001 — shown in the tab
            result, error = None, str(e) or e.__class__.__name__
        self.post(lambda: self._done(result, error))

    def _done(self, result: dict[str, Any] | None, error: str) -> None:
        try:
            self.running = False
            self.error = error
            if result is not None:
                self.result = result
                self.checked_at = time.strftime("%H:%M")
                self._draw()
            self._status()
            if self.again:
                self.again = False
                self.check()
        except Exception as e:  # noqa: BLE001
            log.error(f"Moth Priest: {self.TITLE} tab not drawn: {e}")

    def _status(self) -> None:
        if self.running:
            text = f"Checking {self.WHAT}…"
        elif self.error:
            text = f"Check failed: {self.error}"
        elif self.result is None:
            text = "Not checked yet." if not self.stale else "Not checked yet: opens with the tab, or press Check now."
        else:
            text = f"Checked {self.checked_at}: {self._summary(self.result)}"
            if self.stale:
                text += " · mods changed since: out of date"
        self.label.setText(text)
        self.button.setEnabled(not self.running)

    def _summary(self, result: dict[str, Any]) -> str:
        return ""

    def _draw(self) -> None:
        raise NotImplementedError

    def _group(self, title: str, tip: str = "", colour: str = "", expanded: bool = True) -> QTreeWidgetItem:
        bold = QFont()
        bold.setBold(True)
        group = QTreeWidgetItem([title] + [""] * (len(self.COLUMNS) - 1))
        group.setFont(0, bold)
        if tip:
            group.setToolTip(0, tip)
        if colour:
            group.setForeground(0, QBrush(QColor(colour)))
        self.tree.addTopLevelItem(group)
        group.setExpanded(expanded)
        return group

    def _fit(self) -> None:
        for col in range(len(self.COLUMNS) - 1):
            self.tree.resizeColumnToContents(col)


class MenusUi(CheckTab):
    """Every settings menu in the build (check_menus)."""

    TITLE = "Menus"
    NAME = "Menus"
    COLUMNS = COLUMNS
    WHAT = "the menus"

    def _summary(self, result: dict[str, Any]) -> str:
        s = result.get("summary", {})
        since = result.get("since_last_check", {})
        text = f"{s.get('menus', 0)} MCMs, {s.get('other_menus', 0)} other menus"
        if since.get("new"):
            text += f", {len(since['new'])} new"
        if since.get("gone"):
            text += f", {len(since['gone'])} gone"
        if s.get("wont_show"):
            text += f", {s['wont_show']} won't show"
        save = result.get("save", {})
        if save.get("save"):
            text += f" · values from the newest save ({save.get('player', '?')}, level {save.get('level', '?')})"
        return text

    # -- drawing ---------------------------------------------------------------
    def _draw(self) -> None:
        assert self.result is not None
        self.tree.clear()
        items = list(self.result.get("menus", [])) + list(self.result.get("other_menus", []))
        for title, test, tip in GROUPS:
            mine = [m for m in items if test(m)]
            if not mine:
                continue
            group = self._group(f"{title} ({len(mine)})", tip, PROBLEM if title == "Won't show" else "", expanded=False)
            for m in mine:
                group.addChild(self._row(m))
            group.setExpanded(True)
        gone = self.result.get("since_last_check", {}).get("gone") or []
        if gone:
            group = self._group(f"Gone since the last check ({len(gone)})", colour=QUIET, expanded=False)
            for name in gone:
                group.addChild(QTreeWidgetItem([name, "", "", ""]))
            group.setExpanded(True)
        self._fit()

    def _row(self, m: dict[str, Any]) -> QTreeWidgetItem:
        name = m.get("name") or m.get("script") or "?"
        if m.get("new"):
            name += "  ★ new"
        settings = SAVES_TEXT.get(m.get("saves", ""), "").format(framework=m.get("framework", ""))
        if m["type"] == "mcm_helper":
            changed = m.get("changed")
            if changed:
                settings += f" · {len(changed) + int(m.get('changed_more', 0))} changed"
            if m.get("in"):
                settings += f" · in {m['in']}"
        elif m["type"] == "overlay":
            settings += f" ({len(m.get('settings_files', []))})"
        elif "save_changed" in m:
            n = len(m["save_changed"]) + int(m.get("save_changed_more", 0))
            settings += f" · {n} differ in your save" if n else " · as the mod starts it"
        elif m.get("save_note"):
            settings += f" · {m['save_note']}"
        if m.get("status") == "plugin_off":
            settings = "plugin switched off"
        row = QTreeWidgetItem([name, m.get("mod") or "", m.get("plugin") or m.get("dll") or "", settings])
        tip = [f"{k}: {m[k]}" for k in ("quest", "script", "id", "settings_file", "note") if m.get(k)]
        if tip:
            row.setToolTip(0, "\n".join(tip))
        if m.get("new"):
            row.setForeground(0, QBrush(QColor(NEW)))
        if m.get("status", "ok") != "ok":
            row.setForeground(3, QBrush(QColor(PROBLEM)))
        for c in m.get("changed", []) or []:
            label = c.get("label") or c["setting"]
            default = c.get("default")
            text = f"{c['value']}" + (f"  (default {default})" if default is not None else "  (no default)")
            child = QTreeWidgetItem([label, "", c["setting"], text])
            child.setForeground(2, QBrush(QColor(QUIET)))
            row.addChild(child)
        if m.get("changed_more"):
            row.addChild(QTreeWidgetItem([f"… {m['changed_more']} more", "", "", ""]))
        for c in m.get("save_changed", []) or []:
            child = QTreeWidgetItem([c["setting"], "", c.get("type", ""), f"{c['value']}  (starts as {c['default']})"])
            child.setForeground(2, QBrush(QColor(QUIET)))
            child.setToolTip(3, "The value in your newest save; the script starts with the value in brackets. "
                                "The mod itself may have set it when it started, so not every line is your choice.")
            row.addChild(child)
        if m.get("save_changed_more"):
            row.addChild(QTreeWidgetItem([f"… {m['save_changed_more']} more", "", "", ""]))
        for f in m.get("settings_files", []) or []:
            child = QTreeWidgetItem([f["file"], f.get("in") or "", "", ""])
            child.setForeground(0, QBrush(QColor(QUIET)))
            row.addChild(child)
        return row


HOTKEY_COLUMNS = ["Key", "Does", "Mod", "Where"]
CONTEXT_TEXT = {"global": "everywhere", "game": "in game", "menu": "in menus", "photo mode": "in photo mode",
                "guess": "a guess"}


class HotkeysUi(CheckTab):
    """Every hotkey in the build and the keys that collide (check_hotkeys)."""

    TITLE = "Hotkeys"
    NAME = "Hotkeys"
    COLUMNS = HOTKEY_COLUMNS
    WHAT = "the hotkeys"

    def _summary(self, result: dict[str, Any]) -> str:
        s = result.get("summary", {})
        n = s.get("conflicts", 0)
        guessed = f", {s['guessed']} guessed" if s.get("guessed") else ""
        return (f"{n} conflict{'' if n == 1 else 's'}, {s.get('mod_hotkeys', 0)} mod hotkeys{guessed}, "
                f"{s.get('game_controls', 0)} game keys")

    def _draw(self) -> None:
        assert self.result is not None
        self.tree.clear()
        clashes = self.result.get("conflicts", [])
        if clashes:
            group = self._group(f"Conflicts ({len(clashes)})", "The same key (and modifiers) bound in two places that "
                                "work at the same time.", PROBLEM, expanded=False)
            for c in clashes:
                row = QTreeWidgetItem([c["key"], f"{len(c['bindings'])} uses", "", ""])
                row.setForeground(0, QBrush(QColor(PROBLEM)))
                for b in c["bindings"]:
                    row.addChild(self._row(b))
                group.addChild(row)
                row.setExpanded(True)
            group.setExpanded(True)
        mods = self.result.get("mod_hotkeys", [])
        group = self._group(f"Mod hotkeys ({len(mods)})", "Keys mods bind: MCM Helper menus, MCM Helper's keybinds and "
                            "known SKSE plugin settings. Hotkeys set in plain SkyUI menus live in the save.",
                            expanded=False)
        for b in mods:
            group.addChild(self._row(b))
        group.setExpanded(True)
        guessed = self.result.get("guessed_hotkeys", [])
        if guessed:
            group = self._group(f"Guessed hotkeys ({len(guessed)})", "Settings that look like a hotkey: in SKSE plugins "
                                "this check doesn't know, and in the newest save for plain SkyUI menus. A guess is "
                                "never counted as a conflict; the known uses of the same key are under it.",
                                expanded=False)
            for g in guessed:
                row = self._row({"key": g["key"], "action": g["setting"], "mod": g.get("mod", ""), "context": "guess",
                                 "from": g.get("from", "")})
                for b in g.get("same_key_as", []):
                    row.addChild(self._row(b))
                group.addChild(row)
                row.setExpanded(True)
            group.setExpanded(True)
        game = self.result.get("game_controls", [])
        if game:
            group = self._group(f"Game controls ({len(game)})", "The game's own keys (Gameplay).", expanded=False)
            for b in game:
                group.addChild(self._row(b))
        if self.result.get("not_read"):
            note = self._group("Not read", self.result["not_read"], QUIET, expanded=False)
            note.addChild(QTreeWidgetItem([self.result["not_read"], "", "", ""]))
        save = self.result.get("save")
        if isinstance(save, dict):          # which save the guesses for plain SkyUI menus came from, or why none
            tip = "Plain SkyUI menus keep their hotkeys in the save: the newest one is read for the guesses."
            if save.get("not_read"):
                self._group(f"Save not read: {save['not_read']}", tip, QUIET, expanded=False)
            else:
                self._group(f"Save read: {short_save_name(str(save.get('save', '?')))} ({save.get('player', '?')}, level {save.get('level', '?')})",
                            tip, QUIET, expanded=False)
        self._fit()

    def _row(self, b: dict[str, Any]) -> QTreeWidgetItem:
        where = CONTEXT_TEXT.get(b.get("context", ""), b.get("context", ""))
        row = QTreeWidgetItem([b["key"], b["action"], b.get("mod", ""), where])
        tip = f"From: {b.get('from', '')}" + (f"\n{b['note']}" if b.get("note") else "")
        for col in range(len(HOTKEY_COLUMNS)):
            row.setToolTip(col, tip)
        if b.get("note"):
            row.setForeground(0, QBrush(QColor(QUIET)))
        return row


SHADER_COLUMNS = ["Item", "Version", "Mod", "Status"]


class ShadersUi(CheckTab):
    """Community Shaders before the game starts (check_community_shaders): problems, the core, every feature,
    the presets with the chosen ones marked, your settings, per-weather settings and the shader cache."""

    TITLE = "Shaders"
    NAME = "Shaders"
    COLUMNS = SHADER_COLUMNS
    WHAT = "Community Shaders"

    def _summary(self, result: dict[str, Any]) -> str:
        core = result.get("core", {})
        if not core.get("mod"):
            return core.get("note") or "Community Shaders isn't installed (no CommunityShaders.dll in an enabled mod)."
        n = len(result.get("problems", []))
        presets = len(result.get("presets", []))
        return (f"{result.get('summary', {}).get('features', 0)} features, {presets} preset{'' if presets == 1 else 's'}, "
                f"{n} problem{'' if n == 1 else 's'}")

    def _draw(self) -> None:
        assert self.result is not None
        r = self.result
        self.tree.clear()
        problems = r.get("problems", [])
        if problems:
            group = self._group(f"Problems ({len(problems)})", "Things to fix before playing.", PROBLEM)
            for p in problems:
                row = QTreeWidgetItem([p, "", "", ""])
                row.setToolTip(0, p)
                row.setForeground(0, QBrush(QColor(PROBLEM)))
                group.addChild(row)
        core = r.get("core", {})
        group = self._group("Community Shaders", "CommunityShaders.dll and how the last game start went "
                            "(CommunityShaders.log).")
        when = core.get("note") or (f"last start {core['log_written']}" if core.get("log_written") else core.get("log", ""))
        group.addChild(QTreeWidgetItem(["CommunityShaders.dll", core.get("log_version") or "", core.get("mod") or "not installed",
                                        when]))
        for c in core.get("dll_copies", []):
            if not c.get("wins"):
                row = QTreeWidgetItem(["another copy", c.get("file_version", ""), c["mod"],
                                       "enabled, not used" if c.get("mod_enabled") else "mod switched off"])
                row.setForeground(0, QBrush(QColor(QUIET)))
                group.addChild(row)
        if not core.get("mod") and core.get("note"):  # CS switched off in this profile, or not installed: nothing more to show
            self._fit()
            return
        off = {f.lower() for f in r.get("settings", {}).get("off_at_boot", [])}
        features = r.get("features", [])
        group = self._group(f"Features ({len(features)})", "Each feature's .ini, the mod it comes from, and its status "
                            "at the last game start.")
        for f in features:
            status = f.get("last_start", "")
            if f["feature"].lower() in off:
                status += " · off at boot in your settings"
            row = QTreeWidgetItem([f["feature"], f.get("version") or "", f.get("mod") or "", status])
            if f.get("problem"):
                row.setForeground(0, QBrush(QColor(PROBLEM)))
                row.setToolTip(0, f["problem"])
            group.addChild(row)
        presets = r.get("presets", [])
        group = self._group(f"Presets ({len(presets)})", "Presets in Presets\\<id>, with the ones chosen in your settings "
                            "marked.", expanded=bool(presets))
        bold = QFont()
        bold.setBold(True)
        for p in presets:
            status = f"{p.get('type') or '?'} by {p.get('author') or '?'}"
            if p.get("chosen"):
                status += f" · chosen as {p['chosen']}"
            if p.get("note") or p.get("error"):
                status += f" · {p.get('note') or p.get('error')}"
            row = QTreeWidgetItem([str(p.get("name") or p["id"]), p.get("version") or "", p.get("mod") or "", status])
            row.setToolTip(0, f"Folder: Presets\\{p['id']}" + (f"\nMade for Community Shaders {p['cs_version']}"
                                                              if p.get("cs_version") else ""))
            if p.get("chosen"):
                row.setFont(0, bold)
            if p.get("note") or p.get("error"):
                row.setForeground(3, QBrush(QColor(QUIET)))
            group.addChild(row)
        settings = r.get("settings", {})
        group = self._group("Your settings", "SettingsUser.json: what you changed in Community Shaders' menu in game.")
        if settings.get("note") or settings.get("error"):
            group.addChild(QTreeWidgetItem(["Settings file", "", settings.get("mod", ""),
                                            settings.get("note") or settings.get("error", "")]))
        else:
            group.addChild(QTreeWidgetItem(["Settings file", settings.get("version", ""), settings.get("mod", ""),
                                            f"written {settings.get('written', '?')}"]))
            group.addChild(QTreeWidgetItem(["Off at boot", ", ".join(settings.get("off_at_boot", [])) or "none", "", ""]))
            for key, value in settings.get("general", {}).items():
                text = ("on" if value else "off") if isinstance(value, bool) else str(value)
                group.addChild(QTreeWidgetItem([key, text, "", ""]))
        weathers = r.get("weathers", [])
        if weathers:
            group = self._group(f"Per-weather settings ({len(weathers)})", "Weathers\\<FormID>~<plugin>.json: settings "
                                "saved for single weathers, by plugin.", expanded=False)
            for w in weathers:
                n = w["files"]
                row = QTreeWidgetItem([w["plugin"], f"{n} file{'' if n == 1 else 's'}", "",
                                       "in the load order" if w["in_load_order"] else "plugin not in the load order"])
                if not w["in_load_order"]:
                    row.setForeground(3, QBrush(QColor(QUIET)))
                group.addChild(row)
        caches = r.get("shader_cache", [])
        if caches:
            group = self._group("Shader cache", "Compiled shaders kept between game starts.", expanded=False)
            for c in caches:
                status = c.get("newest", "") + (f" · {c['note']}" if c.get("note") else "")
                group.addChild(QTreeWidgetItem([c["mod"], f"{c['files']} files", "", status]))
        self._fit()
