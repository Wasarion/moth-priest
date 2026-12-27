"""What every group of tools shares: the plugin's state, and small helpers used by more than one group.

The tools themselves are in the tools_*.py files, one file per group (the same groups as in the README). Each group
is a class that builds on ToolsBase; tools.py joins them into Mo2Tools and lists the tools for the AI.

The wait-for-refresh helper (_refresh_and_wait) follows the approach of Antiarc123's "MCP - MO2" plugin (Nexus Mods
site mod 2549, GPL-3.0-or-later).
"""
from __future__ import annotations

import codecs
import locale
import logging
import os
import subprocess
import threading
from typing import Any, Callable

import mobase
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QMainWindow

from . import installs, records, saves, vfs
from .gamefolder import OFFICIAL
from .mcp import Ask, ToolError
from .openprograms import OpenPrograms
from .procs import RunTracker

log = logging.getLogger("mo2_mcp")

PLUGIN_NAME = "Moth Priest"  # plugin.py returns this as name(); settings are stored under it
BACKUP_FOLDER = "mo2mcp_backups"
MAX_WAIT = 600  # seconds one wait_for_run or wait_for_download call may block
REFRESH_WAIT = 120  # seconds to wait for MO2 to finish a refresh


def _decode_output(raw: bytes) -> str:
    """What a console program printed, as text. Rust programs (Papyrus Analyzer) print UTF-8, older ones (the
    Papyrus compiler) the PC's own code page: text that is valid UTF-8 is read as that, anything else in the PC's
    encoding. With a path such as "Översättning" a wrong guess would garble the path and lose its findings."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        own = locale.getpreferredencoding(False) or "cp1252"
        if codecs.lookup(own).name == "utf-8":      # not valid UTF-8, so it is some 8-bit code page
            own = "cp1252"
        text = raw.decode(own, errors="replace")
    return text.replace("\r\n", "\n")


def _flag(state: Any, flag: Any) -> bool:
    return (int(state) & int(flag)) != 0


def _child_dir(path: str, *names: str) -> str | None:
    """path/names... matched case-insensitively (mods ship 'SKSE/Plugins', 'skse/plugins', ...)."""
    for name in names:
        try:
            match = next((e for e in os.listdir(path) if e.lower() == name.lower()), None)
        except OSError:
            return None
        if match is None:
            return None
        path = os.path.join(path, match)
    return path if os.path.isdir(path) else None


def _pick(name: str, candidates: list[str], what: str, suffix_ok: str = "") -> str | None:
    """The one candidate `name` means: its exact full name, else the only case-insensitive fit
    (also `name` + `suffix_ok`). None when nothing fits; ToolError when more than one does."""
    if name in candidates:
        return name
    want = {name.lower()} | ({name.lower() + suffix_ok.lower()} if suffix_ok else set())
    fits = [c for c in candidates if c.lower() in want]
    if len(fits) == 1:
        return fits[0]
    if not fits:
        return None
    if suffix_ok and len(fits) == 2 and sum(f.lower().endswith(suffix_ok.lower()) for f in fits) == 1:
        sep = next(f for f in fits if f.lower().endswith(suffix_ok.lower()))
        other = next(f for f in fits if f is not sep)
        raise ToolError(f"'{name}' is both a {what} and a separator: use '{other}' for the {what} or '{sep}' for "
                        "the separator. Nothing was changed.")
    shown = ", ".join(f"'{f}'" for f in fits)
    raise ToolError(f"'{name}' fits more than one {what}: {shown}. Use the exact name. Nothing was changed.")


def _unreadable_archives(index: vfs.Vfs) -> list[dict[str, str]]:
    """The archives the virtual-folder index could not read, for a tool's answer (file name, owner, error)."""
    return [{"archive": os.path.basename(u["archive"]), "owner": u["owner"], "error": u["error"]} for u in index.unreadable]


def _walk_visible(root: str) -> tuple[list[str], list[str]]:
    """Files under root as MO2's Data tab sees them, and what MO2 hides (*.mohidden files and folders)."""
    visible: list[str] = []
    hidden: list[str] = []
    for dirpath, dirs, fnames in os.walk(root):
        for d in [d for d in dirs if d.lower().endswith(".mohidden")]:
            dirs.remove(d)
            hidden.append(os.path.relpath(os.path.join(dirpath, d), root).replace("\\", "/") + "/")
        for f in fnames:
            rel = os.path.relpath(os.path.join(dirpath, f), root).replace("\\", "/")
            if f.lower().endswith(".mohidden"):
                hidden.append(rel)
            elif rel.lower() != "meta.ini":
                visible.append(rel)
    return visible, hidden


def _saves_newest_first(folder: str) -> list[str]:
    """The .ess files in a save folder, newest first."""
    def mtime(path: str) -> float:
        try:
            return os.path.getmtime(path)
        except OSError:  # the game's autosave rotation may delete it meanwhile
            return 0.0

    try:
        found = [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".ess")]
    except OSError:
        return []
    return sorted(found, key=mtime, reverse=True)


def _missing_save_plugins(in_save: list[str], known: dict[str, bool],
                          off_mods: list[tuple[str, str]]) -> list[dict[str, str]]:
    """The plugins a save needs that aren't on now, each with why: "disabled" (in the load order, switched off),
    "mod disabled: <mod>" (in a switched-off mod, which MO2 doesn't list) or "not installed". Case doesn't count.
    known: every plugin MO2 lists, with whether it is on; off_mods: (name, folder) of the switched-off mods."""
    active = {p.lower() for p, on in known.items() if on}
    lower_known = {p.lower() for p in known}
    in_off_mod: dict[str, str] = {}
    for mod_name, mod_dir in off_mods:
        try:
            for entry in os.listdir(mod_dir):
                if entry.lower().endswith((".esp", ".esm", ".esl")):
                    in_off_mod.setdefault(entry.lower(), mod_name)
        except OSError:
            continue

    def status(p: str) -> str:
        if p.lower() in lower_known:
            return "disabled"
        if p.lower() in in_off_mod:
            return f"mod disabled: {in_off_mod[p.lower()]}"
        return "not installed"

    missing = [{"plugin": p, "status": status(p)} for p in in_save if p.lower() not in active]
    missing.sort(key=lambda m: m["status"] != "not installed")
    return missing


def _plugin_flags(pl: Any, name: str) -> list[str]:
    """M (master), L (light), Md (medium), as MO2 shows them."""
    flags = []
    if pl.isMasterFlagged(name) or pl.hasMasterExtension(name):
        flags.append("M")
    if pl.isLightFlagged(name) or pl.hasLightExtension(name):
        flags.append("L")
    if getattr(pl, "isMediumFlagged", None) and pl.isMediumFlagged(name):
        flags.append("Md")
    return flags


class ToolsBase:
    """State and helpers shared by all groups of tools."""

    def __init__(
        self,
        organizer: mobase.IOrganizer,
        runs: RunTracker,
        confirm_install: Callable[[str, str], bool],
        invoke: Callable[[Callable[[], Any], float], Any],
        main_window: Callable[[], QMainWindow | None] = lambda: None,
        post: Callable[[Callable[[], Any]], None] | None = None,
        ask_user: Callable[[Ask], None] | None = None,
    ):
        self.org = organizer
        self.main_window = main_window  # MO2's window, once its UI is up (for the profile box)
        self.runs = runs
        self.open_programs = OpenPrograms()  # programs open on the PC (the plugin gives the real one)
        self.confirm_install = confirm_install
        self.invoke = invoke  # run something on the GUI thread (for worker-thread tools)
        self.post = post or self._no_post  # run something on the GUI thread later, without waiting
        # put a question to the user in MO2 from a worker-thread tool; raises ToolError unless they say yes
        self.ask_user = ask_user or (lambda question: None)
        self.installs = installs.Installs()
        # "Yes, and don't ask again": kept until MO2 closes, never written anywhere
        self._trusted_programs: set[tuple[str, str, tuple[str, ...], str]] = set()   # (title, binary, arguments, working folder)
        self._downloads_trusted = False
        self.starting_from_ai = False  # True while run_executable starts a program: the launch check leaves it alone
        self.pump_ticks = 0  # times the install's lock pump has run (see install_mod)
        # Downloads started by download_mod, keyed by our own id: (mod_id, file_id, start time, downloads folder).
        # MO2's own download ids are not stable (its list is re-sorted), so finished archives are found by their .meta.
        self._dl_lock = threading.Lock()
        self._nexus_games: dict[str, int] = {}  # Nexus game id by domain, looked up once per MO2 session
        # check_updates: each Nexus mod's files with the time they were fetched, reused for a day (memory only)
        self._update_files: dict[int, tuple[float, list[dict[str, Any]]]] = {}
        self._downloads: dict[int, tuple[int, int, float, str]] = {}
        self.run_process = self._run_process  # runs a console program and returns its output (tests swap it)

    def _mod_name(self, name: str) -> str:
        mods = list(self.org.modList().allMods())
        picked = _pick(name, mods, "mod", "_separator")
        if picked is None:
            raise ToolError(f"No mod named '{name}'. Use list_mods to see exact names.")
        return picked

    def _plugin_name(self, name: str) -> str:
        names = list(self.org.pluginList().pluginNames())
        lower = {p.lower(): p for p in names}
        if name.lower() in lower:
            return lower[name.lower()]
        raise ToolError(f"No plugin named '{name}'. Use list_plugins to see exact names.")

    def _ini_path(self) -> str:
        return os.path.join(self.org.basePath(), "ModOrganizer.ini")

    def _refresh_and_wait(self, timeout: float = REFRESH_WAIT) -> bool:
        """Start a refresh and wait until MO2 has finished it. Worker threads only."""
        done = threading.Event()

        def start() -> None:
            self.org.onNextRefresh(done.set, False)
            self.org.refresh(True)

        self.invoke(start, 60)
        return done.wait(timeout)

    def _on(self, setting: str, default: bool) -> bool:
        """An on/off setting of the plugin (GUI thread). MO2 hands back a bool, or text when the settings file
        was edited by hand."""
        value = self.org.pluginSetting(PLUGIN_NAME, setting)
        if isinstance(value, str):
            return value.strip().lower() in ("true", "1", "yes", "on")
        return default if value is None else bool(value)

    def _vfs_input(self) -> vfs.VfsInput:
        """MO2 state the virtual Data folder index needs (GUI thread: call through self.invoke)."""
        ml, pl = self.org.modList(), self.org.pluginList()
        mods = []
        for name in ml.allModsByProfilePriority():
            mod = ml.getMod(name)
            if mod is None or not _flag(ml.state(name), mobase.ModState.ACTIVE):
                continue
            if mod.isSeparator() or mod.isOverwrite() or mod.isBackup() or mod.isForeign():
                continue
            mods.append((name, mod.absolutePath()))
        plugins = sorted((p for p in pl.pluginNames() if pl.state(p) == mobase.PluginState.ACTIVE), key=pl.priority)
        game = self.org.managedGame()
        if self.org.profile().localSettingsEnabled():
            ini = os.path.join(self.org.profilePath(), "skyrim.ini")
        else:
            ini = os.path.join(game.documentsDirectory().absolutePath(), "Skyrim.ini")
        return vfs.VfsInput(mods, self.org.overwritePath(), game.dataDirectory().absolutePath(), plugins,
                            ini if os.path.isfile(ini) else None)

    @staticmethod
    def _run_process(cmd: list[str], cwd: str, timeout: float) -> tuple[int, str]:
        """Run a console program without a window; (exit code, everything it printed)."""
        done = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return done.returncode, _decode_output(done.stdout or b"") + "\n" + _decode_output(done.stderr or b"")

    def _plugin_sources(self, ignore: set[str] | None = None) -> tuple[list[records.Source], dict[str, str], list[dict[str, str]]]:
        """Active plugins in load order as record sources, the mod each comes from, and those that can't be read."""
        def collect() -> list[tuple[str, str, str]]:
            pl = self.org.pluginList()
            active = [p for p in pl.pluginNames() if pl.state(p) == mobase.PluginState.ACTIVE]
            return [(p, pl.origin(p), self.org.resolvePath(p)) for p in sorted(active, key=pl.priority)]

        sources: list[records.Source] = []
        origin: dict[str, str] = {}
        unreadable: list[dict[str, str]] = []
        for name, mod, path in self.invoke(collect, 60):
            if ignore and name.lower() in ignore:
                continue
            src = records.Source(name, path, bool(OFFICIAL.match(name)))
            why = "File not found through MO2's virtual Data folder." if not path or not os.path.isfile(path) else records.probe(src)
            if why:
                unreadable.append({"plugin": name, "error": why})
                continue
            sources.append(src)
            origin[name] = mod
        return sources, origin, unreadable

    def _plugin_names_lower(self, names: Any) -> set[str]:
        """Exact plugin names, lower case (GUI thread: for worker-thread tools)."""
        wanted = list(names or [])
        return self.invoke(lambda: {self._plugin_name(n).lower() for n in wanted}, 60) if wanted else set()

    def list_executables(self, args: dict[str, Any]) -> Any:
        s = QSettings(self._ini_path(), QSettings.Format.IniFormat)
        out = []
        size = s.beginReadArray("customExecutables")
        for i in range(size):
            s.setArrayIndex(i)
            out.append({
                "title": s.value("title", ""),
                "binary": s.value("binary", ""),
                "arguments": s.value("arguments", ""),
                "working_dir": s.value("workingDirectory", ""),
            })
        s.endArray()
        return out

    @staticmethod
    def _no_post(fn: Callable[[], Any]) -> None:
        raise ToolError("Installing needs MO2's thread (no post function was given).")

    def _mods_in_order(self) -> list[str]:
        ml = self.org.modList()
        out = []
        for name in ml.allModsByProfilePriority():
            mod = ml.getMod(name)
            if mod is None or mod.isOverwrite() or mod.isBackup():
                continue
            out.append(name)
        return out

    def _save_folder(self) -> str:
        """The active profile's save folder (GUI thread)."""
        if self.org.profile().localSavesEnabled():
            return os.path.join(self.org.profilePath(), "saves")
        return self.org.managedGame().savesDirectory().absolutePath()

    def _newest_save(self) -> tuple[str, saves.Save] | str:
        """The newest save of the active profile, read; or why there is none to read."""
        folder = self.invoke(self._save_folder, 60)
        found = _saves_newest_first(folder)
        if not found:
            return "no saves in the profile's save folder"
        try:
            with open(found[0], "rb") as f:
                return os.path.basename(found[0]), saves.read(f.read())
        except (OSError, saves.SaveError) as e:
            return f"{os.path.basename(found[0])}: {e}"
