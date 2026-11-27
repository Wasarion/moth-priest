"""The MO2 tools exposed over MCP. Handlers run on MO2's GUI thread unless marked otherwise.

create_separator, rename_mod, get_mod_conflicts, read_log and the wait-for-refresh helper follow the
approach of Antiarc123's "MCP - MO2" plugin (Nexus Mods site mod 2549, GPL-3.0-or-later).
"""

from __future__ import annotations

import codecs
import collections
import configparser
import datetime
import json
import locale
import fnmatch
import logging
import os
import re
import sys
import shutil
import tempfile
import struct
import subprocess
import threading
import time
from typing import Any, Callable, Mapping

import mobase
from PyQt6.QtCore import QCoreApplication, QSettings, Qt, QTimer
from PyQt6.QtGui import QAction, QTextDocument
from PyQt6.QtWidgets import QApplication, QComboBox, QDialog, QMainWindow, QTreeWidget

from .mcp import Tool, ToolError
from .espm import light_verdict, read_plugin
from . import animations, archives, assets, backups, bsa, hotkeys, cksession, cksettings, crashlog, crashpatterns, dialogs, dumps, facegen, fomod, installs, dds, interface, lol, loot, menus, modcompare, nexus, nif, outputs, papyrus, patches, pex, records, saves, scripts, seq, skseinfo, snapshots, swf, toollogs, vfs
from .cshaders import ini_version, parse_cs_log
from .procs import RunTracker
from .skse import dll_file_version, parse_skse_log

log = logging.getLogger("mo2_mcp")

PLUGIN_NAME = "Claude MCP Server"  # plugin.py returns this as name(); settings are stored under it
INSTALL_QUESTION_WAIT = 1800  # seconds the user has to answer MO2's Yes/No install question
INSTALL_WAIT_MAX = 300  # seconds install_mod / wait_for_install wait at most per call
LOCK_PUMP_EVERY_MS = 50  # during installMod: every 50 ms MO2's thread...
LOCK_PUMP_PAUSE = 0.005  # ...sleeps 5 ms, giving Python's lock to the plugin's server threads
OTHER_WINDOW_GRACE = 3.0  # a non-FOMOD window open this long during an install is reported to the AI
BACKUP_FOLDER = "mo2mcp_backups"
MENU_STATE = "mo2mcp_menus.json"  # in the profile folder: the menus check_menus saw last time
MAX_BACKUPS_LISTED = 50
MAX_WAIT = 600  # seconds one wait_for_run or wait_for_download call may block
DECOMPILED_LEFT_OUT = ("Files made by decompile_papyrus are there to compile against: compiled, their .pex could "
                       "override the original scripts. Name them in 'scripts' to compile them anyway.")
DECOMPILE_MAX = 300      # scripts one decompile_papyrus call may decompile, needed ones included
DECOMPILE_TIMEOUT = 120  # seconds for Papyrus Analyzer to decompile them
LINT_TIMEOUT = 120       # seconds for Papyrus Analyzer to check a mod's scripts
DUMP_LOG_WINDOW = 300  # seconds: a Crash Logger log this close to a dump's time counts as written for the same crash
REFRESH_WAIT = 120  # seconds to wait for MO2 to finish a refresh
BAD_NAME = re.compile(r'[\\/:*?"<>|]')
OFFICIAL = re.compile(r"^(skyrim|update|dawnguard|hearthfires|dragonborn)\.esm$|^cc.*\.es[ml]$|^_resourcepack\.esl$",
                      re.IGNORECASE)


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _local_time(mtime: float) -> str:
    return datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")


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


def _papyrus_analyzer(setting: str, app_dir: str) -> str:
    """The path of papyrus_analyzer.exe: the plugin setting (a file or its folder), else a 'Papyrus Analyzer' folder
    beside MO2's program folder. It is a program the user installs; a ToolError says how when it isn't there."""
    path = setting or os.path.join(os.path.dirname(os.path.normpath(app_dir)), papyrus.ANALYZER_FOLDER, papyrus.ANALYZER)
    if os.path.isdir(path):
        path = os.path.join(path, papyrus.ANALYZER)
    if not os.path.isfile(path):
        raise ToolError(f"Papyrus Analyzer was not found at {path}. The user downloads it from "
                        f"{papyrus.ANALYZER_PAGE} and puts {papyrus.ANALYZER} in a folder '{papyrus.ANALYZER_FOLDER}' "
                        "beside MO2's program folder, or sets its full path in MO2: Settings > Plugins > "
                        "Claude MCP Server > papyrus_analyzer. Nothing was done.")
    return path


def _anonymize_pex(path: str) -> bool:
    """Replace the user and machine names in a just-compiled .pex; True once the file holds no real names (it
    is only rewritten if it did). The new file is written beside it and moved in place, so a failure never
    leaves half a script."""
    with open(path, "rb") as f:
        data = f.read()
    new, changed = pex.anonymize(data)
    if changed:
        tmp = path + ".anon.tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(new)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    return True


def _installed_file_ids(mod_path: str) -> list[int]:
    """The Nexus file ids MO2 noted in a mod's meta.ini, one per archive installed into the mod
    ([installedFiles] 1\\fileid, 2\\fileid, ... size=N). Zero or unreadable entries are left out."""
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(os.path.join(mod_path, "meta.ini"), encoding="utf-8")
        if not cp.has_section("installedFiles"):
            return []
        sec = cp["installedFiles"]
        count = int(sec.get("size", "0") or 0)
    except (configparser.Error, OSError, ValueError, UnicodeDecodeError):
        return []
    out: list[int] = []
    for i in range(1, count + 1):
        try:
            fid = int(sec.get(f"{i}\\fileid", "0") or 0)
        except ValueError:
            continue
        if fid > 0 and fid not in out:
            out.append(fid)
    return out


def _flag(state: Any, flag: Any) -> bool:
    return (int(state) & int(flag)) != 0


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


def _check_name(name: str) -> str:
    name = (name or "").strip()
    if not name or BAD_NAME.search(name) or name.endswith((".", " ")) or len(name) > 200:
        raise ToolError('Invalid name. Avoid \\ / : * ? " < > | and a trailing dot or space.')
    return name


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


class Mo2Tools:
    def __init__(
        self,
        organizer: mobase.IOrganizer,
        runs: RunTracker,
        confirm_install: Callable[[str, str], bool],
        invoke: Callable[[Callable[[], Any], float], Any],
        main_window: Callable[[], QMainWindow | None] = lambda: None,
        post: Callable[[Callable[[], Any]], None] | None = None,
    ):
        self.org = organizer
        self.main_window = main_window  # MO2's window, once its UI is up (for the profile box)
        self.runs = runs
        self.confirm_install = confirm_install
        self.invoke = invoke  # run something on the GUI thread (for worker-thread tools)
        self.post = post or self._no_post  # run something on the GUI thread later, without waiting
        self.installs = installs.Installs()
        self.pump_ticks = 0  # times the install's lock pump has run (see install_mod)
        # Downloads started by download_mod, keyed by our own id: (mod_id, file_id, start time, downloads folder).
        # MO2's own download ids are not stable (its list is re-sorted), so finished archives are found by their .meta.
        self._dl_lock = threading.Lock()
        self._nexus_games: dict[str, int] = {}  # Nexus game id by domain, looked up once per MO2 session
        self._downloads: dict[int, tuple[int, int, float, str]] = {}
        self.run_process = self._run_process  # runs a console program and returns its output (tests swap it)

    # -- helpers ---------------------------------------------------------------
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

    def _mods_in_order(self) -> list[str]:
        ml = self.org.modList()
        out = []
        for name in ml.allModsByProfilePriority():
            mod = ml.getMod(name)
            if mod is None or mod.isOverwrite() or mod.isBackup():
                continue
            out.append(name)
        return out

    def _ini_path(self) -> str:
        return os.path.join(self.org.basePath(), "ModOrganizer.ini")

    def _name_free(self, name: str) -> None:
        taken = any(n.lower() == name.lower() for n in self.org.modList().allMods())
        if taken or os.path.exists(os.path.join(self.org.modsPath(), name)):
            raise ToolError(f"A mod or folder named '{name}' already exists.")

    def _refresh_and_wait(self, timeout: float = REFRESH_WAIT) -> bool:
        """Start a refresh and wait until MO2 has finished it. Worker threads only."""
        done = threading.Event()

        def start() -> None:
            self.org.onNextRefresh(done.set, False)
            self.org.refresh(True)

        self.invoke(start, 60)
        return done.wait(timeout)

    @staticmethod
    def _find_download(folder: str, mod_id: int, file_id: int, since: float) -> str | None:
        """Newest finished archive in folder whose .meta names this Nexus mod and file, written after since."""
        best: tuple[float, str] | None = None
        try:
            names = os.listdir(folder)
        except OSError:
            return None
        for meta in names:
            if not meta.lower().endswith(".meta"):
                continue
            archive = meta[:-5]
            path = os.path.join(folder, archive)
            if archive.lower().endswith(".unfinished") or not os.path.isfile(path):
                continue
            mtime = os.path.getmtime(path)
            if mtime < since:
                continue
            try:
                with open(os.path.join(folder, meta), encoding="utf-8", errors="replace") as f:
                    keys = dict(line.strip().split("=", 1) for line in f if "=" in line)
            except OSError:
                continue
            if keys.get("modID") == str(mod_id) and keys.get("fileID") == str(file_id):
                if best is None or mtime > best[0]:
                    best = (mtime, archive)
        return best[1] if best else None

    def _download_result(self, dl_id: int, timeout: float) -> dict[str, Any]:
        """Wait up to timeout for the archive to appear in the downloads folder. Worker threads only."""
        with self._dl_lock:
            mod_id, file_id, since, folder = self._downloads[dl_id]
        deadline = time.monotonic() + timeout
        while True:
            archive = self._find_download(folder, mod_id, file_id, since)
            if archive or time.monotonic() >= deadline:
                break
            time.sleep(1.0)
        result: dict[str, Any] = {"download_id": dl_id}
        if archive:
            return result | {"status": "complete", "archive": archive,
                             "note": "Install it with install_mod (archive name above) once the user agrees."}
        return result | {"status": "not finished",
                         "note": "Not in the downloads folder yet; call wait_for_download again. "
                                 "If MO2's Downloads tab shows it as failed or paused, tell the user."}

    # -- read tools --------------------------------------------------------------
    def get_status(self, args: dict[str, Any]) -> Any:
        game = self.org.managedGame()
        ml, pl = self.org.modList(), self.org.pluginList()
        all_mods = self._mods_in_order()
        seps = [m for m in all_mods if ml.getMod(m).isSeparator()]
        mods = [m for m in all_mods if m not in set(seps)]
        enabled = [m for m in mods if _flag(ml.state(m), mobase.ModState.ACTIVE)]
        plugins = list(pl.pluginNames())
        active_plugins = [p for p in plugins if pl.state(p) == mobase.PluginState.ACTIVE]
        profile = self.org.profile()
        return {
            "mo2_version": self.org.appVersion().displayString(),
            "game": game.gameName(),
            "game_version": game.gameVersion(),
            "game_dir": game.gameDirectory().absolutePath(),
            "instance_dir": self.org.basePath(),
            "mods_dir": self.org.modsPath(),
            "downloads_dir": self.org.downloadsPath(),
            "overwrite_dir": self.org.overwritePath(),
            "profile": self.org.profileName(),
            "profile_dir": self.org.profilePath(),
            "profile_local_saves": profile.localSavesEnabled(),
            "profile_local_ini": profile.localSettingsEnabled(),
            "mods": {"total": len(mods), "enabled": len(enabled), "separators": len(seps)},
            "plugins": {"total": len(plugins), "enabled": len(active_plugins)},
            "overwrite_files": sum(len(f) for _, _, f in os.walk(self.org.overwritePath())),
            "runs_in_progress": [r.describe() for r in self.runs.active()],
        }

    def list_mods(self, args: dict[str, Any]) -> Any:
        ml = self.org.modList()
        text = str(args.get("filter", "")).lower()
        only_enabled = bool(args.get("enabled_only", False))
        want_sep = str(args.get("separator", "")).lower().removesuffix("_separator")
        lines = ["# priority | +enabled/-disabled | name   (separators shown as == name ==; higher priority wins conflicts)"]
        current_sep = ""
        order = self._mods_in_order()
        mod_names = {n.lower() for n in order if not ml.getMod(n).isSeparator()}  # to flag separators named like a mod
        for name in order:
            mod = ml.getMod(name)
            if mod.isSeparator():
                current_sep = name.removesuffix("_separator")
                if (not want_sep or current_sep.lower() == want_sep) and not text:
                    hint = f" (use '{name}')" if current_sep.lower() in mod_names else ""
                    lines.append(f"{ml.priority(name):>4}   == {current_sep} =={hint}")
                continue
            if want_sep and current_sep.lower() != want_sep:
                continue
            on = _flag(ml.state(name), mobase.ModState.ACTIVE)
            if only_enabled and not on:
                continue
            if text and text not in name.lower():
                continue
            lines.append(f"{ml.priority(name):>4} {'+' if on else '-'} {name}")
        if len(lines) == 1:
            return "No mods match."
        return "\n".join(lines)

    def list_plugins(self, args: dict[str, Any]) -> Any:
        pl = self.org.pluginList()
        text = str(args.get("filter", "")).lower()
        only_enabled = bool(args.get("enabled_only", False))
        names = sorted(pl.pluginNames(), key=pl.priority)
        lines = ["# priority | load order | +enabled/-disabled | name [flags] <- mod   (flags: M=master, L=light, Md=medium, E=no records)"]
        for name in names:
            state = pl.state(name)
            on = state == mobase.PluginState.ACTIVE
            if only_enabled and not on:
                continue
            if text and text not in name.lower():
                continue
            flags = list(_plugin_flags(pl, name))
            if pl.hasNoRecords(name):
                flags.append("E")
            lo = pl.loadOrder(name)
            lo_txt = f"{lo:>4}" if lo >= 0 else "   -"
            missing = " MISSING" if state == mobase.PluginState.MISSING else ""
            lines.append(
                f"{pl.priority(name):>4} {lo_txt} {'+' if on else '-'} {name}"
                f"{' [' + ''.join(flags) + ']' if flags else ''}{missing} <- {pl.origin(name)}"
            )
        if len(lines) == 1:
            return "No plugins match."
        return "\n".join(lines)

    def get_mod(self, args: dict[str, Any]) -> Any:
        ml = self.org.modList()
        name = self._mod_name(args["name"])
        mod = ml.getMod(name)
        path = mod.absolutePath()
        files, hidden = _walk_visible(path)
        info: dict[str, Any] = {
            "name": name,
            "enabled": _flag(ml.state(name), mobase.ModState.ACTIVE),
            "priority": ml.priority(name),
            "separator": mod.isSeparator(),
            "version": mod.version().displayString(),
            "nexus_id": mod.nexusId(),
            "url": mod.url(),
            "categories": list(mod.categories()),
            "installation_file": mod.installationFile(),
            "comments": mod.comments(),
            "notes": mod.notes()[:2000],
            "path": path,
            "plugins": sorted(f for f in files if "/" not in f and f.lower().endswith((".esp", ".esm", ".esl"))),
            "file_count": len(files),
            "hidden_by_mo2": len(hidden),
        }
        if args.get("list_files"):
            limit = int(args.get("max_files", 300))
            info["files"] = sorted(files)[:limit]
            if hidden:
                info["hidden_files"] = sorted(hidden)[:limit]
            if len(files) > limit:
                info["files_truncated"] = len(files) - limit
        return info

    def file_origins(self, args: dict[str, Any]) -> Any:
        rel = str(args["path"]).replace("/", "\\").lstrip("\\")
        if rel.lower().startswith("data\\"):
            rel = rel[5:]
        origins = list(self.org.getFileOrigins(rel))
        if not origins:
            raise ToolError(f"'{rel}' is not in the virtual Data folder.")
        return {"path": rel, "winner": origins[0], "also_provided_by": origins[1:], "resolved": self.org.resolvePath(rel)}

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

    def _snapshot_now(self, name: str) -> tuple[dict[str, Any], str]:
        """A snapshot of the build as it is now, and the profile's snapshot folder."""
        def collect() -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, str]:
            ml, pl = self.org.modList(), self.org.pluginList()
            mods = []
            for n in ml.allModsByProfilePriority():
                mod = ml.getMod(n)
                if mod is None or mod.isOverwrite() or mod.isBackup():
                    continue
                mods.append({"name": n, "enabled": _flag(ml.state(n), mobase.ModState.ACTIVE),
                             "version": mod.version().displayString(), "nexus_id": mod.nexusId(),
                             "separator": mod.isSeparator()})
            plugins = []
            for p in sorted(pl.pluginNames(), key=pl.priority):
                path = self.org.resolvePath(p)
                try:
                    st = os.stat(path) if path else None
                except OSError:
                    st = None
                plugins.append({"name": p, "enabled": pl.state(p) == mobase.PluginState.ACTIVE,
                                "flags": "".join(_plugin_flags(pl, p)), "size": st.st_size if st else -1,
                                "mtime": int(st.st_mtime) if st else 0})
            return mods, plugins, self.org.profileName(), self.org.profilePath()

        mods, plugins, profile, profile_dir = self.invoke(collect, 60)
        index = vfs.build(self.invoke(self._vfs_input, 60))
        created = time.strftime("%Y-%m-%d %H:%M:%S")
        return snapshots.make(name, profile, mods, plugins, index, created), os.path.join(profile_dir, "mo2mcp_snapshots")

    def _backup_places(self) -> tuple[str, str, str]:
        """(profile folder, folder of the game INIs, profile name), read on MO2's thread."""
        def where() -> tuple[str, str, str]:
            pdir = self.org.profilePath()
            local = self.org.profile().localSettingsEnabled()
            idir = pdir if local else self.org.managedGame().documentsDirectory().absolutePath()
            return pdir, idir, self.org.profileName()
        return self.invoke(where, 30)

    def backup_now(self, tool: str) -> str:
        """Back up the profile's lists and INIs before `tool` changes anything. Returns the backup's name."""
        pdir, idir, pname = self._backup_places()
        root = os.path.join(pdir, BACKUP_FOLDER)
        try:
            name, created = backups.make(root, backups.sources(pdir, idir), tool, pname, time.time())
        except OSError as e:
            raise ToolError(f"Could not back up the profile before {tool}, so nothing was changed: {e}") from e
        if created:
            log.info(f"Claude MCP: backed up profile {pname} before {tool} -> {name}")
        return name

    def backups(self, args: dict[str, Any]) -> Any:
        pdir, idir, pname = self._backup_places()
        root = os.path.join(pdir, BACKUP_FOLDER)
        note = ("Made automatically before a tool changes the mod list, plugins or INIs (unless nothing changed since the "
                "newest one). Each folder holds modlist.txt, plugins.txt, loadorder.txt, archives.txt and the game INIs as "
                "they were saved on disk, plus backup.json; it can be uploaded to Load Order Library as it is. To restore: "
                "close MO2, then copy the files back into the profile folder (INIs: into the profile when it uses local "
                "settings, otherwise into the game's Documents folder). Backups are never deleted by the plugin.")
        compare = args.get("compare")
        if compare:
            try:
                name = backups.find(root, str(compare))
            except ValueError as e:
                raise ToolError(str(e)) from e
            return {"profile": pname, "backup": name,
                    "changes": backups.compare(os.path.join(root, name), backups.sources(pdir, idir)), "note": note}
        items = backups.listing(root)
        out: dict[str, Any] = {"profile": pname, "folder": root, "count": len(items),
                               "bytes": sum(x["bytes"] for x in items), "backups": items[:MAX_BACKUPS_LISTED]}
        if len(items) > MAX_BACKUPS_LISTED:
            out["backups_more"] = len(items) - MAX_BACKUPS_LISTED
        out["note"] = note
        return out

    def share_load_order(self, args: dict[str, Any]) -> Any:
        """Upload a profile backup to Load Order Library (lol.py). The token is read from the plugin setting and never
        leaves this function except as the request's Authorization header."""
        def facts() -> tuple[str, str, str]:
            token = str(self.org.pluginSetting(PLUGIN_NAME, "lol_token") or "").strip()
            return token, self.org.managedGame().gameName(), self.org.profileName()
        token, game, pname = self.invoke(facts, 30)
        if game != "Skyrim Special Edition":
            raise ToolError(f"share_load_order only knows Load Order Library's game number for Skyrim Special Edition, "
                            f"not {game}.")
        slug = str(args.get("update") or "").strip()
        if slug and not token:
            raise ToolError("Updating a list needs your Load Order Library token: put it in MO2 under Settings > Plugins > "
                            "Claude MCP > lol_token. Without a token only new anonymous lists can be made.")
        expires = str(args.get("expires") or ("perm" if token else "24h"))
        if expires not in lol.EXPIRES:
            raise ToolError(f"expires must be one of {', '.join(lol.EXPIRES)}")
        if expires == "perm" and not token:
            raise ToolError("An anonymous list can't be deleted or changed later, so it can't be permanent. Use 3h, 24h, 3d "
                            "or 1w, or put your Load Order Library token in MO2 (Settings > Plugins > Claude MCP Server > "
                            "lol_token) to own the list.")
        # The list's name and description are checked as they will be sent, before any backup is made.
        user, computer = os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", "")
        list_name = str(args.get("name") or f"{pname} (mo2-mcp)")
        hits = [f"{field}: {k}" for field, value in (("name", list_name), ("description", str(args.get("description") or "")))
                for k in lol.personal_kinds(value, user, computer)]
        if hits:
            raise ToolError("Not shared: the list's name or description would publish something personal. Nothing was "
                            "sent. " + "; ".join(hits))
        pdir, _, _ = self._backup_places()
        root = os.path.join(pdir, BACKUP_FOLDER)
        if args.get("backup"):
            try:
                name = backups.find(root, str(args["backup"]))
            except ValueError as e:
                raise ToolError(str(e)) from e
        else:
            name = self.backup_now("share_load_order")
        files = lol.pick(os.path.join(root, name), args.get("include_ini", True) is not False)
        if not files:
            raise ToolError(f"Backup {name} holds none of {', '.join(lol.SHARED)}")
        hits = lol.personal_hits(files, user, computer)
        if hits:
            raise ToolError("Not shared: these lines would publish something personal. Nothing was sent. "
                            + "; ".join(hits[:20]) + (f" (and {len(hits) - 20} more)" if len(hits) > 20 else ""))
        private = args.get("private", True) is not False
        fields = [("name", list_name), ("game", str(lol.SKYRIM_SE)),
                  ("description", str(args.get("description") or f"Shared from MO2 with mo2-mcp, backup {name}.")),
                  ("private", "1" if private else "0"), ("expires", expires)]
        try:
            data = lol.send(fields, files, token=token, slug=slug)
        except lol.LolError as e:
            raise ToolError(str(e)) from None
        log.info(f"Claude MCP: shared backup {name} on Load Order Library as {data['slug']}"
                 f" ({'updated' if slug else 'created'}, {'anonymous' if not token else 'with token'})")
        out: dict[str, Any] = {"page": lol.SITE + data["slug"], "slug": data["slug"], "api": f"{lol.API}/lists/{data['slug']}",
                               "private": data.get("private", private), "expires": data.get("expires"),
                               "files_sent": [os.path.basename(f) for f in files], "backup": name,
                               "anonymous": not token, "created": not slug, "updated": bool(slug)}
        if not token:
            out["note"] = ("Anonymous list: it can't be changed or deleted, only expires. Put your Load Order Library token in "
                           "MO2 (Settings > Plugins > Claude MCP Server > lol_token) to own your lists.")
        return out

    def snapshot(self, args: dict[str, Any]) -> Any:
        name = str(args.get("name") or "").strip()
        if (not re.fullmatch(r"[A-Za-z0-9 _.&()'-]{1,60}", name) or ".." in name or not name.strip(". ")
                or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", name)):
            raise ToolError("Give 'name': letters, digits, spaces and _ . & ( ) ' - (e.g. 'Before grass').")
        t0 = time.time()
        if snapshots.find(os.path.join(self.invoke(self.org.profilePath, 30), "mo2mcp_snapshots"), name):
            raise ToolError(f"A snapshot named '{name}' already exists. Use another name (old ones are kept until you delete them).")
        snap, folder = self._snapshot_now(name)
        if args.get("note"):
            snap["note"] = str(args["note"])
        path = os.path.join(folder, snapshots.file_name(snap["created"], name))
        snapshots.write(path, snap)
        log.info(f"snapshot '{name}' written to {path}")
        return {"name": name, "file": path, "created": snap["created"], "mods": len(snap["mods"]),
                "plugins": len(snap["plugins"]), "files": len(snap["files"]),
                "size_kb": round(os.path.getsize(path) / 1024), "seconds": round(time.time() - t0, 1)}

    def diff_since(self, args: dict[str, Any]) -> Any:
        name = str(args.get("name") or "").strip()
        folder = os.path.join(self.invoke(self.org.profilePath, 30), "mo2mcp_snapshots")
        if not name:
            return {"snapshots": snapshots.listing(folder), "folder": folder}
        path = snapshots.find(folder, name)
        if path is None:
            names = ", ".join(r["name"] for r in snapshots.listing(folder)) or "none yet"
            raise ToolError(f"No snapshot named '{name}'. Snapshots: {names}.")
        try:
            old = snapshots.load(path)
        except ValueError as e:
            raise ToolError(str(e)) from e
        new, _ = self._snapshot_now("")
        out: dict[str, Any] = {"since": old["created"], "snapshot": old["name"]}
        if old.get("note"):
            out["snapshot_note"] = old["note"]
        out |= snapshots.diff(old, new, max(1, int(args.get("max_groups") or 30)),
                              max(0, int(args["examples"])) if args.get("examples") is not None else 3)
        out["outputs"] = [{k: row[k] for k in ("mod", "verdict", "reasons", "hints") if k in row}
                          for row in self.check_outputs({}).get("outputs", []) if row.get("verdict") != "up to date"]
        out["note"] = ("Mods and plugins 'moved' means their order changed relative to the others, not just the number. "
                       "A mod renamed in MO2 shows as removed + added, and its files as winner_changed. Files are grouped "
                       "by owner; content_changed means the same mod wins with another size or time. outputs: generated "
                       "outputs check_outputs finds out of date now. Reads only.")
        return out

    def inspect_save(self, args: dict[str, Any]) -> Any:
        wanted = str(args.get("save") or "").strip().lower()
        max_types = max(1, int(args.get("max_types") or 15))
        max_scripts = max(1, int(args.get("max_scripts") or 15))

        def collect() -> tuple[str, dict[str, bool], list[tuple[str, str]]]:
            folder = self._save_folder()
            pl, ml = self.org.pluginList(), self.org.modList()
            off = []  # (mod, folder) of switched-off mods: MO2 doesn't list their plugins
            for n in ml.allModsByProfilePriority():
                mod = ml.getMod(n)
                if mod is not None and not mod.isSeparator() and not _flag(ml.state(n), mobase.ModState.ACTIVE):
                    off.append((n, mod.absolutePath()))
            return folder, {p: pl.state(p) == mobase.PluginState.ACTIVE for p in pl.pluginNames()}, off

        folder, known, off_mods = self.invoke(collect, 60)
        found = _saves_newest_first(folder)
        if not found:
            raise ToolError(f"No saves (.ess) in {folder}.")
        chosen = [f for f in found if wanted in os.path.basename(f).lower()] if wanted else found
        if not chosen:
            raise ToolError(f"No save whose name contains '{wanted}'. Newest: "
                            + ", ".join(os.path.basename(f) for f in found[:5]))
        path = chosen[0]
        others = ", ".join(os.path.basename(f) for f in found if f != path)[:400]
        try:
            with open(path, "rb") as f:
                data = f.read()
            save = saves.read(data)
        except (OSError, saves.SaveError) as e:
            raise ToolError(f"{os.path.basename(path)}: {e}. Other saves: {others or 'none'}") from e
        h = save.header
        active = {p.lower(): p for p, on in known.items() if on}
        lower_known = {p.lower() for p in known}
        in_save = save.plugins + save.light_plugins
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
        save_set = {p.lower() for p in in_save}
        out: dict[str, Any] = {
            "file": path, "file_size": len(data),
            "save": {"number": h.save_number, "player": h.player, "level": h.level, "location": h.location,
                     "game_date": h.game_date, "race": h.race, "saved": saves.filetime_text(h.filetime) + " UTC",
                     "compression": saves.COMPRESSION[h.compression]},
            "plugins": {"in_save": len(save.plugins), "light_in_save": len(save.light_plugins), "missing": missing,
                        "new": [name for low, name in active.items() if low not in save_set]},
            "sections": [{"name": n, "bytes": b, "percent": round(100 * b / save.body_size, 1)} for n, b in save.sections],
            "change_forms": {"count": sum(c for _, c, _ in save.change_forms),
                             "by_type": [{"type": t, "count": c, "bytes": b} for t, c, b in save.change_forms[:max_types]]},
        }
        cosave = os.path.splitext(path)[0] + ".skse"
        if os.path.isfile(cosave):
            out["skse_cosave_bytes"] = os.path.getsize(cosave)
        recent = []
        for f in found[:10]:
            row: dict[str, Any] = {"file": os.path.basename(f)}
            try:
                with open(f, "rb") as fh:
                    rh = saves.read_header(fh.read(4096))
                row |= {"number": rh.save_number, "player": rh.player, "level": rh.level, "location": rh.location,
                        "saved": saves.filetime_text(rh.filetime) + " UTC"}
            except (OSError, saves.SaveError) as e:
                row["error"] = str(e)
            recent.append(row)
        out["recent"] = recent
        out["papyrus"] = self._save_papyrus(save.papyrus, max_scripts)
        out["note"] = ("missing: plugins the save uses that are not active now (the game drops their data from the save, "
                       "which can break quests and items); new: active plugins the save didn't have (usually fine). Load "
                       "order changes are not compared: the game matches records by plugin name. sections: what the "
                       "uncompressed save is made of; Papyrus is usually the biggest. papyrus: the scripts the save "
                       "defines, its script instances, the scripts with the most instances and the mod giving each "
                       "one's .pex; orphaned: scripts in the save with no .pex in the Data folder any more (usually "
                       "from a removed mod; undefined: true when only instances are left, not the definition). ReSaver (FallrimTools) can clean those, on a copy of the save first. "
                       "Reads only.")
        return out

    MAX_ORPHANS = 50
    # base-game script types: their .pex comes with Skyrim - Misc.bsa, so they can only look orphaned when the
    # Data folder couldn't be read
    BASE_SCRIPTS = frozenset(["Form", "ObjectReference", "Actor", "Quest", "ReferenceAlias", "LocationAlias", "Alias",
                              "ActiveMagicEffect", "GlobalVariable", "Debug", "Game", "Utility"])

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

    def _save_papyrus(self, block: bytes, max_scripts: int) -> dict[str, Any]:
        """inspect_save's papyrus section: counts, top scripts with the mod giving each .pex, orphaned scripts."""
        if not block:
            return {"found": False}
        try:
            pap = saves.papyrus(block)
        except saves.SaveError as e:
            return {"found": True, "error": str(e)}
        index = vfs.build(self.invoke(self._vfs_input, 60))

        def pex(script: str) -> list[vfs.Source] | None:
            return index.files.get(vfs.norm(f"scripts\\{script}.pex"))

        def mod(script: str) -> str:
            src = pex(script)
            return src[0].owner if src else ""

        top = sorted(pap.instances.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:max_scripts]
        undefined = set(pap.undefined)
        orphaned: list[dict[str, Any]] = []
        for n in dict.fromkeys(pap.scripts + pap.undefined):
            if not pex(n):
                row: dict[str, Any] = {"script": n, "instances": pap.instances.get(n, 0)}
                if n in undefined:
                    row["undefined"] = True
                orphaned.append(row)
        orphaned.sort(key=lambda o: (-o["instances"], o["script"].lower()))
        out: dict[str, Any] = {"found": True, "version": pap.version, "strings": pap.strings,
                               "scripts_defined": len(set(pap.scripts)), "instances": sum(pap.instances.values()),
                               "top_scripts": [{"script": n, "instances": c, "mod": mod(n)} for n, c in top],
                               "orphaned": orphaned[:self.MAX_ORPHANS]}
        if len(orphaned) > self.MAX_ORPHANS:
            out["orphaned_more"] = len(orphaned) - self.MAX_ORPHANS
        if index.unreadable:
            out["archives_unreadable"] = [{"archive": os.path.basename(u["archive"]), "owner": u["owner"], "error": u["error"]}
                                          for u in index.unreadable]
        base = sorted({o["script"] for o in orphaned} & self.BASE_SCRIPTS)
        if base:
            out["warning"] = (f"Built-in scripts look orphaned ({', '.join(base)}): the Data folder could not be read in "
                              "full (see archives_unreadable, or Skyrim - Misc.bsa is missing). Do not clean this save.")
        return out

    def file_winner(self, args: dict[str, Any]) -> Any:
        pattern = vfs.norm(str(args["path"]))
        limit = max(1, int(args.get("max") or 50))
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        folders = {os.path.normcase(os.path.normpath(f)): n for n, f in inp.mods}
        folders[os.path.normcase(os.path.normpath(inp.data_dir))] = "data"

        def show(src: vfs.Source) -> dict[str, Any]:
            out: dict[str, Any] = {"kind": src.kind, "owner": src.owner}
            if src.archive:
                out["archive"] = os.path.basename(src.archive)
                out["archive_in"] = folders.get(os.path.normcase(os.path.dirname(os.path.normpath(src.archive))), "?")
            out["size"] = src.size
            return out

        if any(c in pattern for c in "*?["):
            paths = sorted(p for p in index.files if fnmatch.fnmatchcase(p, pattern))
        else:
            paths = [pattern] if pattern in index.files else []
        result: dict[str, Any] = {"matches": [{"path": p, "winner": show(index.files[p][0]),
                                               "overridden": [show(x) for x in index.files[p][1:]]} for p in paths[:limit]]}
        if len(paths) > limit:
            result["more"] = len(paths) - limit
        if index.unreadable:
            result["archives_unreadable"] = [{"archive": os.path.basename(u["archive"]), "owner": u["owner"], "error": u["error"]}
                                             for u in index.unreadable]
        return result

    def check_animations(self, args: dict[str, Any]) -> Any:
        pattern = vfs.norm(str(args.get("path") or ""))
        wanted = str(args.get("mod") or "").lower()
        max_groups = max(1, int(args.get("max_groups") or 30))
        n_examples = max(0, int(args["examples"])) if args.get("examples") is not None else 5
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        # the base game's archives and those of Bethesda's plugins (Creation Club)
        game = {n.lower() for n in vfs.game_archives(inp.game_ini)} | {p.lower() for p in inp.plugins if OFFICIAL.match(p)}
        cache: dict[str, dict[str, Any]] = {}
        unreadable: list[dict[str, str]] = []

        def chosen(path: str, src: vfs.Source) -> bool:
            if pattern and not (fnmatch.fnmatchcase(path, pattern) if any(c in pattern for c in "*?[") else path == pattern):
                return False
            return not wanted or src.owner.lower() == wanted or bool(src.archive and os.path.basename(src.archive).lower() == wanted)

        paths = [p for p, srcs in index.files.items() if chosen(p, srcs[0])]
        classes: dict[str, int] = dict.fromkeys(("game", "replaces_game", "new", "oar", "dar"), 0)
        formats: dict[str, int] = dict.fromkeys(("se", "le", "tagfile", "xml", "unknown"), 0)
        groups: dict[str, dict[str, Any]] = {}
        for path in paths:
            if not path.endswith(".hkx"):
                continue
            srcs = index.files[path]
            src = srcs[0]
            try:
                kind = animations.header(vfs.read(inp, path, src, cache, limit=64))
            except (OSError, KeyError, ValueError) as e:
                unreadable.append({"path": path, "owner": src.owner, "error": str(e)})
                continue
            cls = animations.classify(path, srcs, game)
            classes[cls] += 1
            formats[kind] += 1
            if kind == "unknown":
                unreadable.append({"path": path, "owner": src.owner, "error": "not a Havok file (no packfile, tagfile or XML header)"})
                continue
            if src.kind == "bsa" and src.owner.lower() in game:
                continue  # Bethesda's own: counted, not listed
            g = groups.setdefault(src.owner, {"mod": src.owner, "files": 0, "replaces_game": 0, "new": 0, "oar": 0,
                                              "dar": 0, "formats": collections.Counter(), "examples": []})
            g["files"] += 1
            if cls != "game":
                g[cls] += 1
            g["formats"][kind] += 1
            g["examples"].append({"path": path, "format": kind, "class": cls})
        rows = sorted(groups.values(), key=lambda g: (-(g["formats"]["le"] + g["formats"]["xml"]), -g["files"], g["mod"]))
        for g in rows:
            g["examples"] = sorted(g["examples"], key=lambda x: x["format"] not in ("le", "xml"))[:n_examples]
            g["formats"] = dict(g["formats"].most_common())

        def owner(path: str) -> str:
            return index.files[path][0].owner

        configs = animations.oar_config_paths(paths)
        bad_configs = []
        for path in configs:
            try:
                # plain utf-8: OAR's JSON reader does not skip a byte order mark, so a config with one is unreadable
                json.loads(vfs.read(inp, path, index.files[path][0], cache).decode("utf-8"))
            except (OSError, KeyError, ValueError) as e:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
                bad_configs.append({"path": path, "owner": owner(path), "error": str(e)[:200]})
        hkx_paths = [p for p in paths if p.endswith(".hkx")]
        all_paths = list(index.files)  # a config or conditions file counts even when the filters leave it out

        def folder_owner(folder: str) -> str:
            return owner(next(p for p in hkx_paths if p.startswith(folder + "\\")))

        oar_missing = sorted(set(animations.oar_folders_without_config(all_paths)) &
                             {p.rsplit("\\", 1)[0] for p in hkx_paths})
        dar_missing = sorted(set(animations.dar_folders_without_conditions(all_paths)) &
                             {p.rsplit("\\", 1)[0] for p in hkx_paths})
        result: dict[str, Any] = {
            "files": sum(classes.values()), "classes": classes, "formats": formats,
            "problems": {"le": formats["le"], "xml": formats["xml"]}, "groups": rows[:max_groups]}
        if len(rows) > max_groups:
            result["more_groups"] = len(rows) - max_groups
        result["oar"] = {"configs": len(configs), "bad_configs": bad_configs,
                         "folders_without_config": [{"path": f, "owner": folder_owner(f)} for f in oar_missing]}
        result["dar"] = {"folders": len({p.rsplit("\\", 1)[0] for p in hkx_paths if animations.DAR in p}),
                         "folders_without_conditions": [{"path": f, "owner": folder_owner(f)} for f in dar_missing]}
        result["pandora"] = self._pandora_health(inp, index, game)
        if unreadable:
            result["unreadable"] = unreadable[:50]
            if len(unreadable) > 50:
                result["unreadable_more"] = len(unreadable) - 50
        if index.unreadable:
            result["archives_unreadable"] = [{"archive": os.path.basename(u["archive"]), "owner": u["owner"], "error": u["error"]}
                                             for u in index.unreadable]
        result["note"] = ("Every animation file (.hkx) the game sees, by the mod or archive that wins it. formats: se (works), "
                          "le (Oldrim 32-bit: crashes SE), xml (the game can't load it), tagfile (works). classes: game "
                          "(Bethesda's own, counted only), replaces_game, new, oar, dar. oar/dar: folders the replacers "
                          "skip (no config.json / _conditions.txt) and configs that are not valid JSON. pandora: files of "
                          "Pandora's last run that another mod now wins or that are gone, mod behavior files its output "
                          "replaces, and whether USSEP's behavior fixes are lost (USSEP patch not ticked). Reads only.")
        return result

    def check_hotkeys(self, args: dict[str, Any]) -> Any:
        show_game = bool(args.get("game_controls"))
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)

        def collect() -> tuple[dict[str, str], str]:
            pl = self.org.pluginList()
            return ({p.lower(): pl.origin(p) for p in pl.pluginNames()},
                    self.org.managedGame().documentsDirectory().absolutePath())

        origin, docs = self.invoke(collect, 60)
        files = menus.Files(inp, index, origin)
        bindings: list[hotkeys.Binding] = []
        result: dict[str, Any] = {}

        # the game's own keys: the in-game remap if there is one, else the control map the game loads
        custom = os.path.join(docs, hotkeys.CUSTOM_CONTROL_MAP)
        if os.path.isfile(custom):
            with open(custom, "rb") as f:
                text = menus.decode(f.read())
            bindings += hotkeys.control_map(text, f"My Games\\{hotkeys.CUSTOM_CONTROL_MAP}")
            result["game_controls_from"] = f"{hotkeys.CUSTOM_CONTROL_MAP} (remapped in game)"
        else:
            got = files.raw(hotkeys.CONTROL_MAP)
            if got:
                bindings += hotkeys.control_map(menus.decode(got[0]), "Interface\\Controls\\PC\\controlmap.txt")
                result["game_controls_from"] = f"controlmap.txt from {files.holder(hotkeys.CONTROL_MAP)}"
        game = len(bindings)

        # MCM Helper menus: options of type keymap
        for path in sorted(index.files):
            parts = path.split("\\")
            if len(parts) != 4 or parts[:2] != ["mcm", "config"] or parts[3] != "config.json":
                continue
            ident = parts[2]
            got = files.raw(path)
            cfg = menus.read_config(got[0]) if got else {}
            if not hotkeys.helper_keymaps(cfg):
                continue
            tr = files.table(ident)
            name = cfg.get("displayName") or cfg.get("modName") or ident
            name = menus.translate(name, tr) if isinstance(name, str) else ident
            defaults = files.raw(f"mcm\\config\\{ident}\\settings.ini")
            user = files.raw(f"mcm\\settings\\{ident}.ini")
            bindings += hotkeys.helper_bindings(ident, name, files.holder(path) or "?", cfg,
                                                menus.read_ini(defaults[0]) if defaults else {},
                                                menus.read_ini(user[0]) if user else {}, tr)
        got = files.raw("mcm\\settings\\keybinds.json")
        if got:
            bindings += hotkeys.helper_keybinds(got[0], files.holder("mcm\\settings\\keybinds.json") or "?")

        # SKSE plugins whose settings files are known
        for spec in hotkeys.KNOWN:
            path = next((p for p in spec.files if p in index.files), None)
            got = files.raw(path) if path else None
            if path and got:
                bindings += hotkeys.known_bindings(spec, path, got[0], files.holder(path) or "?")

        def shown(b: hotkeys.Binding) -> dict[str, Any]:
            d: dict[str, Any] = {"key": b.combo(), "action": b.action, "mod": b.mod, "context": b.context, "from": b.source}
            if b.key in hotkeys.NO_KEY:
                d["note"] = "no such key on a normal keyboard (Risa's All In One Menu moves the keys of menus it opens there)"
            return d

        clashes = hotkeys.conflicts(bindings)
        mods_ = [b for b in bindings if b.mod != "Skyrim"]
        result["summary"] = {"conflicts": len(clashes), "mod_hotkeys": len(mods_), "game_controls": game}
        result["conflicts"] = [{"key": c["key"], "bindings": [shown(b) for b in c["bindings"]]} for c in clashes]
        result["mod_hotkeys"] = [shown(b) for b in sorted(mods_, key=lambda b: (b.combo().lower(), b.mod.lower()))]
        if show_game:
            result["game_controls"] = [shown(b) for b in bindings[:game]]
        result["not_read"] = ("Hotkeys set in plain SkyUI menus (no MCM Helper) live in the save, and SKSE plugins not "
                              "in the known list (" + ", ".join(k.name for k in hotkeys.KNOWN) + ") are not read.")
        result["note"] = ("Every hotkey from the game's control map (Gameplay keys), MCM Helper menus (keymap options, "
                          "keybinds.json) and known SKSE plugin settings, by key name (DirectInput and Windows key codes "
                          "are both turned into names). conflicts: the same key and modifiers from different places in "
                          "overlapping contexts - global (overlay and tool keys, work everywhere), game, menu (SkyUI's "
                          "inventory keys), photo mode. F13-F24 have no key on a keyboard and never conflict. "
                          "game_controls=true lists the game's keys too. Reads only.")
        return result

    def check_menus(self, args: dict[str, Any]) -> Any:
        want_settings = args.get("settings") is not False
        remember = args.get("remember") is not False
        max_settings = max(0, int(args["max_settings"])) if args.get("max_settings") is not None else 25
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)

        def collect() -> tuple[list[tuple[str, str, str, bool]], str]:
            pl = self.org.pluginList()
            rows = []
            for p in sorted(pl.pluginNames(), key=pl.priority):
                state = pl.state(p)
                if state == mobase.PluginState.MISSING:
                    continue
                rows.append((p, pl.origin(p), self.org.resolvePath(p), state == mobase.PluginState.ACTIVE))
            return rows, self.org.profilePath()

        rows, profile_dir = self.invoke(collect, 60)
        sources: list[records.Source] = []
        active: list[bool] = []
        origin: dict[str, str] = {}
        unreadable: list[dict[str, str]] = []
        for name, mod, path, on in rows:
            src = records.Source(name, path, bool(OFFICIAL.match(name)))
            why = "File not found through MO2's virtual Data folder." if not path or not os.path.isfile(path) else records.probe(src)
            if why:
                if on:
                    unreadable.append({"plugin": name, "error": why})
                continue
            sources.append(src)
            active.append(on)
            origin[name.lower()] = mod

        # archives of plugins that are installed but switched off: not in the virtual folder, but their
        # menu scripts are needed to tell that the plugin has a menu
        off_archives: dict[str, tuple[str, bsa.BsaEntry]] = {}
        for src, on in zip(sources, active):
            if on:
                continue
            stem = os.path.splitext(src.path)[0]
            for archive in (stem + ".bsa",):
                if os.path.isfile(archive):
                    try:
                        for e in bsa.read_index(archive):
                            if e.path.startswith("scripts\\"):
                                off_archives.setdefault(e.path, (archive, e))
                    except (OSError, ValueError):
                        pass

        files = menus.Files(inp, index, origin)
        raw, holder, table = files.raw, files.holder, files.table
        scripts_read: dict[str, pex.Script | None] = {}

        def load(name: str) -> pex.Script | None:
            if name not in scripts_read:
                path = f"scripts\\{name}.pex"
                got = raw(path)
                data = got[0] if got else None
                if data is None and path in off_archives:
                    archive, entry = off_archives[path]
                    try:
                        data = bsa.read_file(archive, entry)
                    except (OSError, ValueError):
                        data = None
                try:
                    scripts_read[name] = pex.read(data) if data is not None else None
                except ValueError:
                    scripts_read[name] = None
            return scripts_read[name]

        dlls = {p.rsplit("\\", 1)[-1] for p in index.files if p.startswith("skse\\plugins\\") and p.endswith(".dll")
                and p.count("\\") == 2}

        # every quest with a menu script: the winning version among active plugins, and the plugin's own
        # quests in plugins that are switched off
        scan = records.Scanner(sources)
        offsets = [scan.keys(i, only={b"QUST"}) for i in range(len(sources))]
        winner: dict[int, int] = {}
        for i, offs in enumerate(offsets):
            if active[i]:
                for key in offs:
                    winner[key] = i
        found: list[dict[str, Any]] = []
        quest_props: dict[str, dict[str, str | int | float | bool]] = {}  # menu key -> values the quest's VMAD sets
        seen_scripts: set[str] = set()
        helper_ids: set[str] = set()
        for i, src in enumerate(sources):
            own = scan.owners.get(src.name.lower())
            mine = {k: o for k, o in offsets[i].items()
                    if (active[i] and winner.get(k) == i) or (not active[i] and k >> 24 == own and k not in winner)}
            if not mine:
                continue
            for key, v in scan.versions(i, mine).items():
                vm = v.fields.get("VMAD")
                if not vm:
                    continue
                try:
                    attached = scripts.vmad_values(vm[0])
                except ValueError:
                    continue
                for sname, props in attached:
                    low = sname.lower()
                    kind = menus.base_of(low, load) if low else None
                    if kind is None:
                        continue
                    script = load(low)
                    stem = os.path.splitext(src.name)[0]
                    # the name in game: `ModName = "..."` in the script's code (it runs when the menu starts, after
                    # the quest's properties are set), else the quest's ModName property
                    vmad_name = props.get("modname")
                    mod_name = self._code_mod_name(low, load) or (vmad_name if isinstance(vmad_name, str) else "")
                    entry: dict[str, Any] = {"name": "", "type": kind, "saves": "", "mod": origin.get(src.name.lower()),
                                             "plugin": src.name, "quest": v.edid or f"{key & 0xFFFFFF:06X}",
                                             "script": sname, "status": "ok" if active[i] else "plugin_off"}
                    if kind == "mcm_helper":
                        # MCM Helper's folders are named after the plugin (MCM\Config\<plugin>\config.json)
                        ident = stem
                        if f"mcm\\config\\{stem.lower()}\\config.json" not in index.files and mod_name and \
                                f"mcm\\config\\{mod_name.lower()}\\config.json" in index.files:
                            ident = mod_name
                        helper_ids.add(ident.lower())
                        self._helper_menu(entry, ident, raw, holder, table, want_settings, max_settings)
                        entry["name"] = entry["name"] or menus.translate(mod_name, table(stem)) or sname
                    else:
                        entry["name"] = menus.translate(mod_name, table(stem)) if mod_name else sname
                        how, framework = menus.saving(script.strings if script else [], dlls)
                        entry["saves"] = how
                        if framework:
                            entry["framework"] = framework
                    entry["key"] = f"mcm_helper:{entry['id'].lower()}" if kind == "mcm_helper" else f"skyui:{low}"
                    if entry["key"] in seen_scripts:
                        continue
                    seen_scripts.add(entry["key"])
                    quest_props[entry["key"]] = props
                    found.append(entry)

        # MCM Helper menus whose config no quest above points to (e.g. a menu an SKSE plugin registers)
        for path in index.files:
            parts = path.split("\\")
            if len(parts) == 4 and parts[0] == "mcm" and parts[1] == "config" and parts[3] == "config.json" \
                    and parts[2] not in helper_ids:
                entry = {"name": "", "type": "mcm_helper", "saves": "", "mod": holder(path), "plugin": None,
                         "quest": None, "script": None, "status": "ok", "key": f"mcm_helper:{parts[2]}",
                         "note": "No quest of an active plugin names this menu; it shows if its mod registers it "
                                 "another way (for example from an SKSE plugin)."}
                self._helper_menu(entry, parts[2], raw, holder, table, want_settings, max_settings)
                found.append(entry)

        save_note = self._menu_save_values(found, quest_props, load, max_settings) if want_settings else None

        others: list[dict[str, Any]] = []
        for dll, (name, prefixes) in menus.OVERLAYS.items():
            path = f"skse\\plugins\\{dll}"
            if path not in index.files:
                continue
            files = [{"file": f, "in": holder(f)} for f in menus.settings_files(prefixes, index.files)]
            others.append({"name": name, "type": "overlay", "saves": "file", "mod": holder(path), "dll": dll,
                           "settings_files": files, "key": f"overlay:{dll}"})

        order = {"mcm_helper": 0, "presets": 1, "presets_need": 2, "save_only": 3}
        found.sort(key=lambda m: (m["status"] != "ok", order.get(m["saves"] if m["type"] != "mcm_helper" else "mcm_helper", 9),
                                  m["name"].lower()))
        others.sort(key=lambda m: m["name"].lower())
        result: dict[str, Any] = {}
        shown = [m for m in found if m["status"] == "ok"]
        result["summary"] = {
            "menus": len(shown),
            "saved_automatically": sum(1 for m in shown if m["type"] == "mcm_helper"),
            "own_presets": sum(1 for m in shown if m["saves"] == "presets"),
            "presets_framework_missing": sum(1 for m in shown if m["saves"] == "presets_need"),
            "save_only": sum(1 for m in shown if m["saves"] == "save_only"),
            "other_menus": len(others),
            "wont_show": len(found) - len(shown),
        }
        if f"skse\\plugins\\{menus.LAUNCHER_DLL}" in index.files:
            result["launcher"] = "Risa's All In One Menu: opens the other menus (and the MCM) from one hotkey."
        result["menus"] = found
        result["other_menus"] = others
        if isinstance(save_note, dict):
            result["save"] = save_note
        elif save_note:
            result["save"] = {"not_read": save_note}
        if remember:
            state_path = os.path.join(profile_dir, MENU_STATE)
            try:
                with open(state_path, encoding="utf-8") as f:
                    old = json.load(f)
            except (OSError, ValueError):
                old = None
            names = {m["key"]: m["name"] for m in found + others if m.get("status", "ok") == "ok"}
            state, new, gone = menus.remember(old, names, time.strftime("%Y-%m-%d %H:%M"))
            for m in found + others:
                if m["key"] in new:
                    m["new"] = True
            result["since_last_check"] = {"last_check": old.get("checked") if isinstance(old, dict) else None,
                                          "new": [names[k] for k in new], "gone": [state["gone"][k]["name"] for k in gone]}
            try:
                tmp = state_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(state, f, indent=1)
                os.replace(tmp, state_path)
            except OSError as e:
                result["since_last_check"]["not_saved"] = str(e)
        if unreadable:
            result["unreadable"] = unreadable[:20]
        result["note"] = (
            "Settings menus: MCMs (quests whose script extends SKI_ConfigBase) and the overlay menus of SKSE plugins. "
            "type mcm_helper: MCM Helper writes every change to MCM\\Settings\\<id>.ini and new characters start with "
            "it (settings_file, in = the mod holding it; changed = values that differ from the menu's defaults). "
            "type skyui, saves: presets = the menu can save and load a preset file itself (PapyrusUtil, JContainers "
            "or FISS, read from its script: a strong hint), presets_need = the framework it uses isn't installed, "
            "save_only = the values live in the save only, so set them by hand for each new character; "
            "save_changed = the values in the newest save (save) that differ from the script's starting values (the "
            "mod may have set some itself when it started; values kept in global variables are not read yet). status "
            "plugin_off: the mod is enabled but the plugin with the menu's quest is switched off, so the menu won't "
            "show. other_menus: overlay menus of SKSE plugins, with their settings files. since_last_check: menus "
            "new or gone since the last check (stored in the profile). Reads only, apart from that file.")
        return result

    def _menu_save_values(self, found: list[dict[str, Any]], quest_props: dict[str, dict[str, str | int | float | bool]],
                          load: Callable[[str], pex.Script | None], max_settings: int) -> dict[str, Any] | str:
        """For plain SkyUI menus: the values in the newest save that differ from the script's defaults, added to
        each menu as save_changed. Returns which save was read, or why none was."""
        got = self._newest_save()
        if isinstance(got, str):
            return got
        save_name, sv = got
        if not sv.papyrus:
            return f"{save_name}: no Papyrus block"
        try:
            data = saves.script_data(sv.papyrus)
        except saves.SaveError as e:
            return f"{save_name}: {e}"
        by_script: dict[str, int] = {}
        for ident, script in data.instances.items():
            by_script.setdefault(script.lower(), ident)
        skip = len(data.members(menus.SKYUI_BASE))
        for m in found:
            if m["type"] != "skyui" or m.get("status") != "ok" or not m.get("script"):
                continue
            ident = by_script.get(m["script"].lower())
            if ident is None:
                m["save_note"] = "not in the save (the menu hasn't started there yet)"
                continue
            # starting values: each script's own initial values, then what the quest's properties set
            defaults: dict[str, object] = {}
            cur, seen = m["script"].lower(), set()
            while cur and cur not in seen and cur not in (menus.SKYUI_BASE, menus.HELPER_BASE):
                seen.add(cur)
                script = load(cur)
                if script is None:
                    break
                for k, v in script.variables.items():
                    defaults.setdefault(k, v)
                cur = script.parent
            for prop, value in quest_props.get(m["key"], {}).items():
                defaults[f"::{prop}_var"] = value
            _state, values = data.values[ident]
            changed = menus.saved_changes(data.members(m["script"]), values, skip, defaults)
            m["save_changed"] = changed[:max_settings]
            if len(changed) > max_settings:
                m["save_changed_more"] = len(changed) - max_settings
        return {"save": save_name, "player": sv.header.player, "level": sv.header.level}

    @staticmethod
    def _code_mod_name(name: str, load: Callable[[str], pex.Script | None]) -> str:
        """`ModName = "..."` in the code of a menu script or one of its own parents (not SkyUI's base)."""
        seen: set[str] = set()
        cur = name
        while cur and cur not in seen and cur not in (menus.SKYUI_BASE, menus.HELPER_BASE):
            seen.add(cur)
            script = load(cur)
            if script is None:
                break
            for prop, text in script.text_sets:
                if prop.lower() == "modname" and text:
                    return text
            cur = script.parent
        return ""

    def _helper_menu(self, entry: dict[str, Any], ident: str, raw: Callable[[str], tuple[bytes, vfs.Source] | None],
                     holder: Callable[[str], str | None], table: Callable[[str], Mapping[str, str]],
                     want_settings: bool, max_settings: int) -> None:
        """Name, settings file and changed values of an MCM Helper menu (folder MCM\\Config\\<ident>)."""
        low = ident.lower()
        entry["saves"] = "automatic"
        entry["id"] = ident
        got = raw(f"mcm\\config\\{low}\\config.json")
        cfg = menus.read_config(got[0]) if got else {}
        tr = table(low)
        name = cfg.get("displayName") or cfg.get("modName")
        if isinstance(name, str) and name:
            entry["name"] = menus.translate(name, tr)
        if not got:
            entry["note"] = f"No MCM\\Config\\{ident}\\config.json: MCM Helper can't build this menu."
        user_path = f"mcm\\settings\\{low}.ini"
        entry["settings_file"] = f"MCM\\Settings\\{ident}.ini"
        entry["in"] = holder(user_path)
        if not want_settings:
            return
        user = raw(user_path)
        if not user:
            entry["changed"] = []
            return
        defaults = raw(f"mcm\\config\\{low}\\settings.ini")
        changed = menus.changed_settings(menus.read_ini(defaults[0]) if defaults else {}, menus.read_ini(user[0]),
                                         menus.labels(cfg), tr)
        entry["changed"] = changed[:max_settings]
        if len(changed) > max_settings:
            entry["changed_more"] = len(changed) - max_settings

    def check_interface(self, args: dict[str, Any]) -> Any:
        pattern = vfs.norm(str(args.get("path") or ""))
        wanted = str(args.get("mod") or "").lower()
        max_groups = max(1, int(args.get("max_groups") or 30))
        n_examples = max(0, int(args["examples"])) if args.get("examples") is not None else 5
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        # the base game's archives and those of Bethesda's plugins (Creation Club)
        game = {n.lower() for n in vfs.game_archives(inp.game_ini)} | {p.lower() for p in inp.plugins if OFFICIAL.match(p)}
        cache: dict[str, dict[str, Any]] = {}
        unreadable: list[dict[str, str]] = []

        def is_game(src: vfs.Source) -> bool:
            return src.kind == "bsa" and src.owner.lower() in game

        def chosen(path: str, src: vfs.Source) -> bool:
            if pattern and not (fnmatch.fnmatchcase(path, pattern) if any(c in pattern for c in "*?[") else path == pattern):
                return False
            return not wanted or src.owner.lower() == wanted or bool(src.archive and os.path.basename(src.archive).lower() == wanted)

        def load(path: str, src: vfs.Source) -> swf.Swf | None:
            try:
                return swf.read(vfs.read(inp, path, src, cache))
            except (OSError, KeyError, ValueError) as e:  # SwfError is a ValueError
                unreadable.append({"path": path, "owner": src.owner, "error": str(e)[:200]})
                return None

        classes: dict[str, int] = dict.fromkeys(("game", "replaces_game", "new"), 0)
        compression: dict[str, int] = dict.fromkeys(("none", "zlib", "lzma"), 0)
        versions: collections.Counter[str] = collections.Counter()
        groups: dict[str, dict[str, Any]] = {}
        as3: list[dict[str, str]] = []
        lost: list[dict[str, Any]] = []
        for path, srcs in sorted(index.files.items()):
            if not path.endswith(".swf") or not chosen(path, srcs[0]):
                continue
            src = srcs[0]
            s = load(path, src)
            if s is None:
                continue
            cls = animations.classify(path, srcs, game)
            if cls in ("oar", "dar"):  # an animation-folder class; for a menu only game / replaces_game / new count
                cls = "replaces_game" if any(is_game(o) for o in srcs) else "new"
            classes[cls] += 1
            compression[s.compression] += 1
            versions[str(s.version)] += 1
            skyui = interface.skyui_based(s)
            problem = False
            if s.as3:
                as3.append({"path": path, "owner": src.owner})
                problem = True
            if not skyui:
                copies = []
                for other in srcs[1:]:
                    if not is_game(other):
                        o = load(path, other)
                        if o is not None and interface.skyui_based(o):
                            copies.append(other.owner)
                if copies:
                    lost.append({"path": path, "winner": src.owner, "skyui_copies": copies})
                    problem = True
            if is_game(src):
                continue  # Bethesda's own: counted, not listed
            g = groups.setdefault(src.owner, {"mod": src.owner, "files": 0, "replaces_game": 0, "new": 0,
                                              "problems": 0, "examples": []})
            g["files"] += 1
            g[cls] += 1
            g["problems"] += problem
            g["examples"].append((not problem, {"path": path, "class": cls, "version": s.version, "compression": s.compression,
                                                "skyui": skyui, "also": [o.owner for o in srcs[1:]]}))
        rows = sorted(groups.values(), key=lambda g: (-g["problems"], -g["files"], g["mod"]))
        for g in rows:
            g["examples"] = [x for _, x in sorted(g["examples"], key=lambda t: t[0])][:n_examples]
            del g["problems"]
        result: dict[str, Any] = {
            "files": sum(classes.values()), "classes": classes, "compression": compression,
            "versions": dict(sorted(versions.items(), key=lambda kv: int(kv[0]))),
            "problems": {"as3": len(as3), "lost_skyui": len(lost)}, "groups": rows[:max_groups]}
        if len(rows) > max_groups:
            result["more_groups"] = len(rows) - max_groups
        result["as3"] = as3
        result["lost_skyui"] = lost
        result["fonts"] = self._fontconfig_health(inp, index, cache, load)
        result["translations"] = self._translations_health(inp, index, cache, unreadable)
        if unreadable:
            result["unreadable"] = unreadable[:50]
            if len(unreadable) > 50:
                result["unreadable_more"] = len(unreadable) - 50
        if index.unreadable:
            result["archives_unreadable"] = [{"archive": os.path.basename(u["archive"]), "owner": u["owner"], "error": u["error"]}
                                             for u in index.unreadable]
        result["note"] = ("Every interface file (.swf) the game sees, by the mod or archive that wins it: class (game = "
                          "Bethesda's own, counted only; replaces_game; new), compression and SWF version. as3: menus made "
                          "for ActionScript 3, which Skyrim can't run. lost_skyui: a menu built on SkyUI that another mod's "
                          "copy, not built on SkyUI, now beats. fonts: interface/fontconfig.txt - font libraries that are "
                          "missing and mapped fonts no library defines. translations: files not in UTF-16 LE with a BOM "
                          "(SkyUI and SKSE need it) and files more than one mod provides. Filters apply to the .swf part "
                          "only. Reads only.")
        return result

    def _fontconfig_health(self, inp: vfs.VfsInput, index: vfs.Vfs, cache: dict[str, dict[str, Any]],
                           load: Callable[[str, vfs.Source], swf.Swf | None]) -> dict[str, Any]:
        path = "interface\\fontconfig.txt"
        if path not in index.files:
            return {"found": False}
        src = index.files[path][0]
        try:
            text = vfs.read(inp, path, src, cache).decode("utf-8-sig", errors="replace")
        except (OSError, KeyError, ValueError) as e:
            return {"found": False, "owner": src.owner, "note": f"interface/fontconfig.txt can't be read ({e})."}
        libs, maps = interface.fontconfig(text)
        out: dict[str, Any] = {"found": True, "owner": src.owner, "fontlibs": [], "missing_fontlibs": []}
        defined: list[str] = []
        failed = False
        for lib in libs:
            if lib not in index.files:
                out["missing_fontlibs"].append(lib)
                continue
            s = load(lib, index.files[lib][0])
            if s is None:
                failed = True
                continue
            defined += s.fonts
            out["fontlibs"].append({"path": lib, "owner": index.files[lib][0].owner, "fonts": len(s.fonts)})
        if failed:
            out["note"] = "A font library can't be read (see unreadable), so mapped fonts were not checked."
        else:
            out["missing_fonts"] = interface.missing_fonts(maps, defined)
        return out

    def _translations_health(self, inp: vfs.VfsInput, index: vfs.Vfs, cache: dict[str, dict[str, Any]],
                             unreadable: list[dict[str, str]]) -> dict[str, Any]:
        paths = sorted(p for p in index.files if p.startswith(interface.TRANSLATIONS) and p.endswith(".txt"))
        not_utf16, same = [], []
        for path in paths:
            srcs = index.files[path]
            try:
                head = vfs.read(inp, path, srcs[0], cache, limit=4)
            except (OSError, KeyError, ValueError) as e:
                unreadable.append({"path": path, "owner": srcs[0].owner, "error": str(e)[:200]})
                continue
            if not interface.utf16(head):
                not_utf16.append({"path": path, "owner": srcs[0].owner, "start": head.hex()})
            if len(srcs) > 1:
                same.append({"path": path, "winner": srcs[0].owner, "also": [s.owner for s in srcs[1:]]})
        return {"files": len(paths), "not_utf16": not_utf16, "same_name": same}

    def _pandora_health(self, inp: vfs.VfsInput, index: vfs.Vfs, game: set[str]) -> dict[str, Any]:
        found = [(name, folder) for name, folder in inp.mods if outputs.detect_kind(folder) == "pandora"]
        listed = [(name, folder, outputs._find(folder, "pandora_engine", "previousoutput.txt")) for name, folder in found]
        listed = [x for x in listed if x[2]]
        if not listed:
            why = "No enabled Pandora output mod." if not found else f"{found[-1][0]} has no Pandora_Engine/PreviousOutput.txt."
            return {"found": False, "note": why}
        name, folder, list_path = listed[-1]  # the highest priority one
        try:
            with open(str(list_path), encoding="utf-8-sig", errors="replace") as f:
                paths, odd = animations.previous_output(f)
        except OSError as e:
            return {"found": False, "note": f"{name}: Pandora_Engine/PreviousOutput.txt can't be read ({e})."}
        not_won = [{"path": p, "winner": index.files[p][0].owner} for p in paths
                   if p in index.files and index.files[p][0].owner != name]
        missing = [p for p in paths if p not in index.files]
        overrides = []
        for p, srcs in index.files.items():
            if srcs[0].kind == "mod" and srcs[0].owner == name and p.endswith(".hkx") and "\\behaviors\\" in p:
                mods = [s.owner for s in srcs[1:] if not (s.kind == "bsa" and s.owner.lower() in game)]
                if mods:
                    overrides.append({"path": p, "mods": mods})
        overrides.sort(key=lambda x: x["path"])
        last = outputs.pandora_last_run(folder)
        ussep = any(m.lower().startswith("unofficial skyrim special edition patch") for x in overrides for m in x["mods"])
        out: dict[str, Any] = {"found": True, "output_mod": name, "files_last_run": len(paths), "not_won": not_won,
                               "missing": missing, "overrides_mod_files": overrides,
                               "patches_in_last_run": last if last is not None else "unknown (no ActiveMods.json)",
                               "ussep_patch_not_in_last_run": bool(ussep and (last is None or "ussep" not in last))}
        if odd:
            out["lines_not_understood"] = odd[:10]
        return out

    def check_scripts(self, args: dict[str, Any]) -> Any:
        parts = [str(x).lower() for x in (args.get("parts") or ["overrides", "properties", "log"])]
        unknown = set(parts) - {"overrides", "properties", "log"}
        if unknown:
            raise ToolError(f"Unknown part(s): {', '.join(sorted(unknown))}. Use overrides, properties and/or log.")
        include_official = bool(args.get("include_official"))
        max_groups = max(1, int(args.get("max_groups") or 30))
        n_examples = max(0, int(args["examples"])) if args.get("examples") is not None else 5
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        # the base game's archives and those of Bethesda's plugins (Creation Club)
        game = {n.lower() for n in vfs.game_archives(inp.game_ini)} | {p.lower() for p in inp.plugins if OFFICIAL.match(p)}
        cache: dict[str, dict[str, Any]] = {}
        unreadable: list[dict[str, str]] = []
        winners: dict[str, pex.Script | None] = {}

        def read_pex(path: str, src: vfs.Source) -> pex.Script | None:
            try:
                return pex.read(vfs.read(inp, path, src, cache))
            except (OSError, KeyError, ValueError) as e:
                unreadable.append({"path": path, "owner": src.owner, "error": str(e)})
                return None

        def load(name: str) -> pex.Script | None:
            if name not in winners:
                path = f"scripts\\{name}.pex"
                srcs = index.files.get(path)
                winners[name] = read_pex(path, srcs[0]) if srcs else None
            return winners[name]

        result: dict[str, Any] = {}
        set_props: dict[str, set[str]] = collections.defaultdict(set)  # undeclared properties records set, by script
        if "properties" in parts:
            result["properties"] = self._script_properties(index, load, set_props, include_official, max_groups,
                                                           n_examples, unreadable)
        if "overrides" in parts:
            result["overrides"] = self._script_overrides(index, game, read_pex, load, set_props if "properties" in parts else None,
                                                         include_official, max_groups, n_examples)
        if "log" in parts:
            result["log"] = self._papyrus_log(index, max_groups, n_examples)
        order = ["overrides", "properties", "log"]
        result = {k: result[k] for k in order if k in result}
        if unreadable:
            result["unreadable"] = unreadable[:50]
            if len(unreadable) > 50:
                result["unreadable_more"] = len(unreadable) - 50
        if index.unreadable:
            result["archives_unreadable"] = [{"archive": os.path.basename(u["archive"]), "owner": u["owner"], "error": u["error"]}
                                             for u in index.unreadable]
        result["note"] = ("overrides: scripts more than one mod provides where the winning copy lacks properties, states or "
                          "functions another copy has (set_by_records: lacking properties that plugin records still set). "
                          "properties: script properties the winning records set that the winning script (with its parents) "
                          "doesn't declare - the game logs 'property not found' - and scripts records name that nothing "
                          "provides. Base-game copies and Bethesda's own records are only counted unless include_official. "
                          "Scripts on quest aliases are not checked. log: errors and warnings in Papyrus.0.log by script "
                          "and the mod that wins it. Reads only.")
        return result

    def _script_properties(self, index: vfs.Vfs, load: Callable[[str], pex.Script | None], set_props: dict[str, set[str]],
                           include_official: bool, max_groups: int, n_examples: int, unreadable: list[dict[str, str]]) -> dict[str, Any]:
        sources, origin, bad_plugins = self._plugin_sources()
        unreadable.extend(bad_plugins)
        scan = records.Scanner(sources)
        offsets = [scan.keys(i, skip=scripts.NO_VMAD) for i in range(len(sources))]
        winner: dict[int, int] = {}
        for i, offs in enumerate(offsets):
            for key in offs:
                winner[key] = i
        names = {s.name.lower(): s.name for s in sources}
        decl: dict[str, set[str] | None] = {}
        counts = collections.Counter()
        bad_vmad: collections.Counter[str] = collections.Counter()
        groups: dict[str, dict[str, Any]] = {}
        for i, src in enumerate(sources):
            mine = {k: o for k, o in offsets[i].items() if winner[k] == i}
            for key, v in scan.versions(i, mine).items():
                raw = v.fields.get("VMAD")
                if not raw:
                    continue
                try:
                    found = scripts.vmad_scripts(raw[0])
                except ValueError:
                    bad_vmad[src.name] += 1
                    continue
                counts["records"] += 1
                owner = scan.owner_names[key >> 24]
                ref = f"{names.get(owner, owner)}:{key & 0xFFFFFF:06X}"
                label = f"{v.sig} {v.edid} [{ref}]" if v.edid else f"{v.sig} [{ref}]"
                for sname, props in found:
                    if not sname:
                        continue
                    counts["scripts"] += 1
                    counts["properties"] += len(props)
                    low = sname.lower()
                    problems: list[str | None] = []
                    if f"scripts\\{low}.pex" not in index.files:
                        problems = [None]
                    else:
                        if low not in decl:
                            decl[low] = scripts.declared(low, load)
                        have = decl[low]
                        if have is None:
                            counts["parents_missing"] += 1
                            continue
                        problems = [p for p in props if p.lower() not in have]
                        set_props[low].update(p.lower() for p in problems if p)
                    for prop in problems:
                        kind = "missing_scripts" if prop is None else "undeclared"
                        if src.official and not include_official:
                            counts[f"official_{kind}"] += 1
                            continue
                        counts[kind] += 1
                        g = groups.setdefault(src.name, {"plugin": src.name, "mod": origin.get(src.name), "records": set(),
                                                         "undeclared": 0, "missing_scripts": 0, "examples": []})
                        g["records"].add(key)
                        g[kind] += 1
                        if len(g["examples"]) < n_examples:
                            g["examples"].append({"record": label, "script": sname, "property": prop})
        unreadable.extend({"plugin": name, "error": f"{n} record(s) could not be read (damaged data); the rest was checked."}
                          for name, n in scan.errors.items())
        unreadable.extend({"plugin": name, "error": f"{n} record(s) with a damaged script list (VMAD); the rest was checked."}
                          for name, n in bad_vmad.items())
        rows = sorted(groups.values(), key=lambda g: (-(g["undeclared"] + g["missing_scripts"]), g["plugin"]))
        for g in rows:
            g["records"] = len(g["records"])
        out: dict[str, Any] = {k: counts[k] for k in ("records", "scripts", "properties", "undeclared", "missing_scripts",
                                                       "official_undeclared", "official_missing_scripts", "parents_missing")}
        out["groups"] = rows[:max_groups]
        if len(rows) > max_groups:
            out["more_groups"] = len(rows) - max_groups
        return out

    def _script_overrides(self, index: vfs.Vfs, game: set[str], read_pex: Callable[[str, vfs.Source], pex.Script | None],
                          load: Callable[[str], pex.Script | None], set_props: dict[str, set[str]] | None,
                          include_official: bool, max_groups: int, n_examples: int) -> dict[str, Any]:
        compared = official = 0
        overridden: set[str] = set()
        groups: dict[tuple[str, str], dict[str, Any]] = {}
        for path, srcs in index.files.items():
            if len(srcs) < 2 or not path.startswith("scripts\\") or not path.endswith(".pex"):
                continue
            compared += 1
            name = path[8:-4]
            win = load(name) if "\\" not in name else read_pex(path, srcs[0])
            if win is None:
                continue
            for src in srcs[1:]:
                lose = read_pex(path, src)
                lacks = scripts.compare(win, lose) if lose else None
                if lacks is None:
                    continue
                if src.kind == "bsa" and src.owner.lower() in game and not include_official:
                    official += 1
                    continue
                overridden.add(path)
                g = groups.setdefault((srcs[0].owner, src.owner), {
                    "winner": srcs[0].owner, "loser": src.owner, "scripts": 0, "lacks_properties": 0,
                    "lacks_functions": 0, "lacks_states": 0, "examples": []})
                g["scripts"] += 1
                g["lacks_properties"] += len(lacks.properties)
                g["lacks_functions"] += len(lacks.functions)
                g["lacks_states"] += len(lacks.states)
                if len(g["examples"]) < n_examples:
                    used = sorted(set(lacks.properties) & set_props.get(name, set())) if set_props is not None else []
                    g["examples"].append({"script": win.name, "properties": lacks.properties, "states": lacks.states,
                                          "functions": lacks.functions[:8], "set_by_records": used})
        rows = sorted(groups.values(), key=lambda g: (-g["lacks_properties"], -g["scripts"], g["winner"], g["loser"]))
        out: dict[str, Any] = {"scripts_compared": compared, "overridden": len(overridden), "official_losers": official,
                               "groups": rows[:max_groups]}
        if len(rows) > max_groups:
            out["more_groups"] = len(rows) - max_groups
        return out

    def _papyrus_log(self, index: vfs.Vfs, max_groups: int, n_examples: int) -> dict[str, Any]:
        path = self.invoke(lambda: os.path.join(self.org.managedGame().documentsDirectory().absolutePath(),
                                                "Logs", "Script", "Papyrus.0.log"), 60)
        if not os.path.isfile(path):
            return {"found": False, "note": "No Papyrus.0.log: set bEnableLogging=1 under [Papyrus] in Skyrim.ini (the "
                                            "profile's own INI if the profile uses local settings) and play once."}
        with open(path, encoding="cp1252", errors="replace", newline="") as f:
            entries, stats = scripts.read_log(f)
        groups: dict[str, dict[str, Any]] = {}
        for e in entries:
            key = e.script or "?"
            g = groups.get(key)
            if g is None:
                srcs = index.files.get(f"scripts\\{e.script}.pex") if e.script else None
                mod = "?" if not e.script else srcs[0].owner if srcs else "missing"
                g = groups[key] = {"script": key, "mod": mod, "errors": 0, "warnings": 0,
                                   "categories": collections.Counter(), "examples": []}
            g["errors" if e.kind == "error" else "warnings"] += 1
            g["categories"][e.category] += 1
            if len(g["examples"]) < n_examples and e.message not in g["examples"]:
                g["examples"].append(e.message)
        rows = sorted(groups.values(), key=lambda g: (-g["errors"], -g["warnings"], g["script"]))
        for g in rows:
            g["categories"] = dict(g["categories"].most_common())
        modified = datetime.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")
        out: dict[str, Any] = {"found": True, "path": path, "modified": modified, "lines": stats["lines"],
                               "errors": sum(e.kind == "error" for e in entries),
                               "warnings": sum(e.kind == "warning" for e in entries),
                               "stack_dumps": stats["stack_dumps"], "suspended_stack_warnings": stats["suspended_stack_warnings"],
                               "groups": rows[:max_groups]}
        if len(rows) > max_groups:
            out["more_groups"] = len(rows) - max_groups
        return out

    def check_textures(self, args: dict[str, Any]) -> Any:
        pattern = vfs.norm(str(args.get("path") or ""))
        wanted = str(args.get("mod") or "").lower()
        max_groups = max(1, int(args.get("max_groups") or 30))
        n_examples = max(1, int(args.get("examples") or 5))
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        # the base game's archives and those of Bethesda's plugins: counted, not flagged (nothing to fix there)
        game = {n.lower() for n in vfs.game_archives(inp.game_ini)} | {p.lower() for p in inp.plugins if OFFICIAL.match(p)}
        cache: dict[str, dict[str, Any]] = {}
        groups: dict[str, dict[str, Any]] = {}
        formats: collections.Counter[str] = collections.Counter()
        unreadable: list[dict[str, str]] = []
        total = size = vram = 0
        for path, sources in index.files.items():
            if not path.endswith(".dds"):
                continue
            if pattern and not (fnmatch.fnmatchcase(path, pattern) if any(c in pattern for c in "*?[") else path == pattern):
                continue
            src = sources[0]
            if wanted and src.owner.lower() != wanted and not (src.archive and os.path.basename(src.archive).lower() == wanted):
                continue
            try:
                info = dds.read_header(vfs.read(inp, path, src, cache, limit=dds.HEADER_BYTES))
            except (OSError, KeyError, ValueError) as e:
                unreadable.append({"path": path, "owner": src.owner, "error": str(e)})
                continue
            total += 1
            size += src.size
            vram += info.vram or 0
            formats[info.format] += 1
            g = groups.setdefault(src.owner, {"mod": src.owner, "textures": 0, "size_bytes": 0, "vram_bytes": 0,
                                              "flags": collections.Counter(), "examples": []})
            g["textures"] += 1
            g["size_bytes"] += src.size
            g["vram_bytes"] += info.vram or 0
            for flag in ([] if src.kind == "bsa" and src.owner.lower() in game else dds.flags(path, info)):
                g["flags"][flag] += 1
                if len(g["examples"]) < n_examples:
                    g["examples"].append({"path": path, "flag": flag, "format": info.format,
                                          "size": f"{info.width}x{info.height}", "mips": info.mips})
        rows = sorted(groups.values(), key=lambda g: (-g["vram_bytes"], g["mod"]))
        for g in rows:
            g["flags"] = dict(g["flags"].most_common())
        result: dict[str, Any] = {"textures": total, "size_bytes": size, "vram_bytes": vram,
                                  "formats": dict(formats.most_common()), "groups": rows[:max_groups]}
        if len(rows) > max_groups:
            result["more_groups"] = len(rows) - max_groups
        if unreadable:
            result["unreadable"] = unreadable
        if index.unreadable:
            result["archives_unreadable"] = [{"archive": os.path.basename(u["archive"]), "owner": u["owner"], "error": u["error"]}
                                             for u in index.unreadable]
        result["note"] = ("Every texture the game sees (loose and in BSAs), by the mod or archive that wins it, largest "
                          "estimated video memory first. vram_bytes is an estimate from the header (all mip levels, six "
                          "faces for cubemaps). Flags (textures\\ only; not for generated LOD, terrain, facegen or flowmap "
                          "textures, nor for the base game's and Creation Club archives): uncompressed_large (uncompressed, "
                          "over 2048), no_mipmaps (over 256, not interface), not_power_of_two, normal_map_format (a _n map "
                          "in BC4/BC5 has only one or two channels). Only the 148-byte header is read. Reads only.")
        return result

    def inspect_nif(self, args: dict[str, Any]) -> Any:
        rel = vfs.norm(str(args["path"]))
        if not rel.startswith("meshes\\"):
            rel = "meshes\\" + rel
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        sources = index.files.get(rel)
        if not sources:
            raise ToolError(f"'{rel}' is not in the virtual Data folder (loose files and BSAs).")
        src = sources[0]
        wanted = str(args.get("source") or "").lower()
        if wanted:
            picks = [x for x in sources if x.archive and os.path.basename(x.archive).lower() == wanted]  # an archive's name
            if not picks:
                picks = [x for x in sources if x.owner.lower() == wanted]
                loose = [x for x in picks if not x.archive]
                picks = loose[:1] if len(loose) == 1 else picks  # a mod's own loose file is what wins in MO2
            if not picks:
                raise ToolError(f"No source '{args['source']}' for '{rel}'. Sources: {', '.join(x.owner for x in sources)}.")
            if len(picks) > 1:
                shown = ", ".join(f"'{os.path.basename(x.archive)}'" if x.archive else f"'{x.owner}' (loose)" for x in picks)
                raise ToolError(f"'{args['source']}' has '{rel}' in more than one place: {shown}. Give the archive's "
                                "file name as source.")
            src = picks[0]
        try:
            mesh = nif.read(vfs.read(inp, rel, src))
        except (OSError, KeyError, ValueError) as e:
            raise ToolError(f"Could not read '{rel}' from {src.owner}: {e}")

        def texture(t: nif.TexSlot) -> dict[str, Any]:
            path = assets.asset_path(t.path.encode("cp1252", "replace"), "textures")
            win = index.files.get(path)
            return {"slot": t.slot, "path": path, "status": win[0].owner if win else "missing"}

        by_block: dict[int, list[nif.TexSlot]] = {}
        for t in mesh.textures:
            by_block.setdefault(t.block, []).append(t)
        used: set[int] = set()
        shaders = []
        for sh in mesh.shaders:
            holder = sh.block if sh.kind == "effect" else sh.texture_set  # the block that holds this shader's textures
            own = by_block.get(holder, []) if holder is not None else []
            if holder is not None:
                used.add(holder)
            shaders.append({"block": sh.block, "kind": sh.kind, "name": sh.name, "type": sh.shader_type,
                            "flags": sh.flags, "textures": [texture(t) for t in own]})
        other = [texture(t) for b, ts in by_block.items() if b not in used for t in ts]
        paths = [t["path"] for s in shaders for t in s["textures"]] + [t["path"] for t in other]
        markers = []
        if any(p.startswith("textures\\pbr\\") for p in paths):
            markers.append("PBR textures (textures\\pbr\\)")
        for s, sh in zip(shaders, mesh.shaders):
            if "environment_map" in sh.flags and any(t["slot"] == "envmask" for t in s["textures"]):
                markers.append(f"block {sh.block}: environment map + mask (a complex material if the mask has alpha)")
            if {"parallax", "parallax_occlusion"} & set(sh.flags) or any(t["slot"] == "parallax" for t in s["textures"]):
                markers.append(f"block {sh.block}: parallax")
        fmt = ("Skyrim SE (BS 100)" if mesh.bs_version == 100 else
               f"Skyrim LE (BS {mesh.bs_version}) - convert it for SE, e.g. with Cathedral Assets Optimizer")
        result: dict[str, Any] = {
            "path": rel,
            "from": {"kind": src.kind, "owner": src.owner, "archive": os.path.basename(src.archive) if src.archive else None},
            "format": fmt,
            "blocks": len(mesh.blocks),
            "block_types": dict(collections.Counter(mesh.blocks).most_common()),
            "shapes": [mesh.names[i] for i, t in enumerate(mesh.blocks) if t in nif.SHAPES and i in mesh.names],
            "shaders": shaders,
        }
        if other:
            result["other_textures"] = other
        result["markers"] = markers
        if len(sources) > 1:
            result["other_sources"] = [x.owner for x in sources if x is not src]
        return result

    def get_mod_conflicts(self, args: dict[str, Any]) -> Any:
        ml = self.org.modList()
        name = self._mod_name(args["name"])
        mod = ml.getMod(name)
        if mod.isSeparator():
            raise ToolError(f"'{name}' is a separator.")
        if not _flag(ml.state(name), mobase.ModState.ACTIVE):
            raise ToolError(f"'{name}' is disabled. MO2 only tracks conflicts of enabled mods.")
        examples = min(max(0, int(args.get("examples", 5))), 100)
        root = mod.absolutePath()
        beats: dict[str, list[str]] = collections.defaultdict(list)
        loses: dict[str, list[str]] = collections.defaultdict(list)
        checked = unique = 0
        truncated = False
        visible, _hidden = _walk_visible(root)
        for shown in visible:
            if checked >= 50000:
                truncated = True
                break
            checked += 1
            origins = list(self.org.getFileOrigins(shown.replace("/", os.sep)))
            if name not in origins:
                continue
            if origins[0] == name:
                if len(origins) == 1:
                    unique += 1
                for other in origins[1:]:
                    beats[other].append(shown)
            else:
                loses[origins[0]].append(shown)
        known = set(ml.allMods())

        def summary(d: dict[str, list[str]]) -> list[dict[str, Any]]:
            rows = sorted(d.items(), key=lambda kv: (-len(kv[1]), kv[0].lower()))
            return [{"mod": k, "priority": ml.priority(k) if k in known else None,
                     "files": len(v), "examples": v[:examples]} for k, v in rows]

        return {
            "mod": name,
            "priority": ml.priority(name),
            "files_checked": checked,
            "truncated": truncated,
            "files_without_conflict": unique,
            "overrides": summary(beats),
            "overridden_by": summary(loses),
            "note": "Loose files only, without files MO2 hides (.mohidden); BSA contents are not compared. 'data' means the game's own Data folder.",
        }

    def check_archives(self, args: dict[str, Any]) -> Any:
        """Every BSA of the build: intact, LE or SE, and what loads it (see archives.py)."""
        deep = bool(args.get("deep"))
        include_disabled = bool(args.get("include_disabled"))
        if deep and not args.get("mod"):
            raise ToolError("deep unpacks every file (about a minute per GB here): give one mod with 'mod'. The quick "
                            "check without deep covers the whole build in seconds.")

        def collect() -> dict[str, Any]:
            ml, pl = self.org.modList(), self.org.pluginList()
            only = self._mod_name(str(args["mod"])) if args.get("mod") else ""
            mods = []  # (name, folder, enabled), lowest priority first
            for n in ml.allModsByProfilePriority():
                mod = ml.getMod(n)
                if mod is None or mod.isSeparator() or mod.isOverwrite() or mod.isBackup() or mod.isForeign():
                    continue
                mods.append((n, mod.absolutePath(), _flag(ml.state(n), mobase.ModState.ACTIVE)))
            vin = self._vfs_input()
            plugins = {p: pl.state(p) == mobase.PluginState.ACTIVE for p in pl.pluginNames()}
            return {"only": only, "mods": mods, "data_dir": vin.data_dir, "ini": vin.game_ini, "plugins": plugins,
                    "active": list(vin.plugins)}

        st = self.invoke(collect, 60)
        ini_archives = vfs.game_archives(st["ini"])
        found: list[tuple[str, str, str, bool]] = []  # (archive, mod, path, enabled), lowest priority first
        sources = [("(game Data folder)", st["data_dir"], True)] + st["mods"]
        for mod, folder, enabled in sources:
            try:
                names = sorted(f for f in os.listdir(folder) if f.lower().endswith(".bsa"))
            except OSError:
                continue
            found += [(n, mod, os.path.join(folder, n), enabled) for n in names]
        winner: dict[str, str] = {}
        for archive, mod, _, enabled in found:
            if enabled:
                winner[archive.lower()] = mod  # the higher mod's copy wins, as in MO2's virtual Data folder

        rows, problems, damaged_total = [], [], 0
        for archive, mod, path, enabled in found:
            if st["only"] and mod != st["only"]:
                continue
            if not enabled and not include_disabled and not st["only"]:
                continue  # a mod named with 'mod' is checked even when it is disabled
            row: dict[str, Any] = {"archive": archive, "mod": mod}
            wins = enabled and winner.get(archive.lower()) == mod
            if enabled and not wins:
                row["status"] = f"overridden by {winner[archive.lower()]}"
                problems.append({**row, "problem": f"{row['status']} (same archive name; only one copy is used)"})
                rows.append(row)
                continue
            try:
                result = archives.check(path, deep)
            except Exception as e:  # noqa: BLE001 — one archive must never stop the report
                result = {"files": 0, "bytes": 0, "version": 0, "damaged": [], "damaged_count": 0,
                          "problems": [f"unreadable: {type(e).__name__}"]}
            row.update(files=result["files"], bytes=result["bytes"], version=result["version"])
            issues = list(result["problems"])
            if result["damaged"]:
                row["damaged"] = result["damaged"]
                damaged_total += result["damaged_count"]
            if not enabled:
                row["status"] = "mod disabled"
            else:
                row["loaded_by"] = archives.loaded_by(archive, st["active"], ini_archives)
                if not row["loaded_by"]:
                    issues.append(f"not loaded: {archives.unloaded_reason(archive, st['plugins'])}")
            if issues:
                problems.append({"archive": archive, "mod": mod, "problem": "; ".join(issues),
                                 **({"damaged": result["damaged"]} if result["damaged"] else {})})
            rows.append(row)
        out: dict[str, Any] = {
            "summary": {"archives": len(rows), "problems": len(problems),
                        "loaded": sum(1 for r in rows if r.get("loaded_by")),
                        "gigabytes": round(sum(r.get("bytes", 0) for r in rows) / 2 ** 30, 2),
                        "deep": deep, **({"damaged_files": damaged_total} if deep else {})},
            "problems": problems,
            "note": ("Quick check: header, index and that every file lies inside the archive. deep: true also unpacks "
                     "every file (slow: use mod to check one mod)." if not deep else
                     "Deep check: every compressed file was unpacked and its size checked (uncompressed files "
                     "can only be checked to lie inside the archive)."),
        }
        if args.get("full"):
            out["archives"] = rows
        return out

    def compare_mods(self, args: dict[str, Any]) -> Any:
        """Two installed mods side by side, as if the new one took the old one's place (see modcompare.py)."""
        limit = None if args.get("full") else max(1, int(args.get("limit") or 20))

        def cut(items: list[Any]) -> list[Any]:
            return items if limit is None else items[:limit]

        def collect() -> dict[str, Any]:
            ml, pl = self.org.modList(), self.org.pluginList()
            old, new = self._mod_name(str(args["old"])), self._mod_name(str(args["new"]))
            for n in (old, new):
                if ml.getMod(n).isSeparator():
                    raise ToolError(f"'{n}' is a separator, not a mod.")
            if old == new:
                raise ToolError(f"'{old}' is the same mod twice: give the old and the new version.")
            vfs_in = self._vfs_input()
            active = sorted((p for p in pl.pluginNames() if pl.state(p) == mobase.PluginState.ACTIVE), key=pl.priority)
            game = self.org.managedGame()
            return {"old": old, "new": new,
                    "old_dir": ml.getMod(old).absolutePath(), "new_dir": ml.getMod(new).absolutePath(),
                    "old_enabled": _flag(ml.state(old), mobase.ModState.ACTIVE),
                    "order": [n for n in ml.allModsByProfilePriority()], "vfs": vfs_in,
                    "active": [(p, self.org.resolvePath(p)) for p in active],
                    "game_version": game.gameVersion(),
                    "skse_log": os.path.join(game.documentsDirectory().absolutePath(), "SKSE", "skse64.log")}

        st = self.invoke(collect, 60)
        unreadable: list[dict[str, str]] = []
        old_files = modcompare.mod_files(st["old_dir"], unreadable)
        new_files = modcompare.mod_files(st["new_dir"], unreadable)
        diff_files = modcompare.compare_files(old_files, new_files)

        # scripts (also tell whether a side has a SkyUI menu)
        old_pex = modcompare.script_bytes(st["old_dir"], old_files, unreadable)
        new_pex = modcompare.script_bytes(st["new_dir"], new_files, unreadable)

        def has_mcm(scripts: dict[str, bytes]) -> bool:
            for data in scripts.values():
                try:
                    if pex.read(data).parent == "ski_configbase":
                        return True
                except pex.PexError:
                    pass
            return False
        scripts_diff = modcompare.compare_scripts(old_pex, new_pex)
        old_kinds = modcompare.content_kinds(old_files, has_mcm(old_pex))
        new_kinds = modcompare.content_kinds(new_files, has_mcm(new_pex))

        # plugins of each side, and the other active plugins in load order
        def side_plugins(folder: str) -> list[records.Source]:
            out = []
            for f in sorted(os.listdir(folder), key=str.lower):
                if f.lower().endswith(modcompare.PLUGINS) and os.path.isfile(os.path.join(folder, f)):
                    src = records.Source(f, os.path.join(folder, f), bool(OFFICIAL.match(f)))
                    why = records.probe(src)
                    if why:
                        unreadable.append({"file": f, "error": why})
                    else:
                        out.append(src)
            return out
        old_srcs, new_srcs = side_plugins(st["old_dir"]), side_plugins(st["new_dir"])
        side_names = {s.name.lower() for s in old_srcs + new_srcs}
        others: list[records.Source] = []
        for name, path in st["active"]:
            if name.lower() in side_names or not path or not os.path.isfile(path):
                continue
            src = records.Source(name, path, bool(OFFICIAL.match(name)))
            if records.probe(src) is None:
                others.append(src)
        rdiff = modcompare.compare_records(old_srcs, new_srcs)
        deps = modcompare.dependents(rdiff, others)

        # the swap: the new mod at the old mod's place, its plugins where the old ones load
        active_names = [n for n, _ in st["active"]]
        placed = [s_.name for s_ in new_srcs]
        new_plugins_order, assumptions = modcompare.simulate_order(active_names, [s_.name for s_ in old_srcs], placed)
        if not st["old_enabled"]:
            assumptions.append("The old mod is disabled: its files are compared as if it were enabled at its place in "
                               "the left pane.")
        order = {n.lower(): i for i, n in enumerate(new_plugins_order)}
        new_order = {n.lower(): order[n.lower()] for n in placed}
        rec_conflicts = modcompare.record_conflicts(rdiff, others, order, new_order)

        vin: vfs.VfsInput = st["vfs"]
        mods = [(n, f) for n, f in vin.mods if n != st["old"] and n != st["new"]]
        priority = {n: i for i, n in enumerate(st["order"])}
        mods.append((st["new"], st["new_dir"]))
        mods.sort(key=lambda m: priority.get(st["old"] if m[0] == st["new"] else m[0], -1))
        index = vfs.build(vfs.VfsInput(mods, vin.overwrite, vin.data_dir, new_plugins_order, vin.game_ini))
        new_plugin_names = {n.lower() for n in placed}

        def new_wins(rel: str) -> tuple[bool, list[str], bool]:
            """Does the new mod's copy win; the other mods that have the path; does the game itself have it."""
            sources = index.files.get(vfs.norm(rel), [])
            mine = [x for x in sources if (x.kind == "mod" and x.owner == st["new"])
                    or (x.kind == "bsa" and x.owner.lower() in new_plugin_names)]
            game = [x for x in sources if x.kind == "data" or (x.kind == "bsa" and x.owner.lower().endswith(modcompare.ARCHIVES))]
            others_ = [x.owner for x in sources if x not in mine and x not in game]
            return bool(sources) and sources[0] in mine, others_, bool(game)

        conflicts, seen_in_game, game_files = [], list(diff_files["removed"]), 0
        for rel in diff_files["added"] + diff_files["changed"]:
            wins, also, in_game = new_wins(rel)
            game_files += in_game
            if wins:
                seen_in_game.append(rel)
            if also:
                conflicts.append({"path": rel, "also_in": sorted(set(also)), "result": "wins" if wins else "loses"})
        conflicts.sort(key=lambda c: (c["result"] != "loses", c["path"]))  # losses first: they are the surprises

        # SKSE DLLs
        log_skse = ""
        if os.path.isfile(st["skse_log"]):
            with open(st["skse_log"], encoding="utf-8", errors="replace") as f:
                log_skse = parse_skse_log(f.read()).skse_version
        address_files = {k.rsplit("\\", 1)[-1] for k in index.files if k.startswith("skse\\plugins\\") and k.endswith(".bin")}
        dlls = {k: v for k, v in (("old", old_files), ("new", new_files))}
        dll_names = {side: {r.rsplit("/", 1)[-1]: e for r, e in files.items() if r.startswith("skse/plugins/")
                            and r.endswith(".dll") and e.path} for side, files in dlls.items()}
        real = {side: {os.path.basename(e.path).lower(): os.path.basename(e.path) for e in d.values()}
                for side, d in dll_names.items()}
        skse_new = []
        for low, entry in sorted(dll_names["new"].items()):
            row: dict[str, Any] = {"dll": real["new"][low]}
            try:
                info = skseinfo.read(entry.path)
                row["game_fit"] = skseinfo.game_fit(info, st["game_version"], log_skse, address_files)
                if info.plugin_version:
                    row["plugin_version"] = info.plugin_version
            except (OSError, ValueError) as e:
                row["game_fit"] = [f"unreadable: {e}"]
            version = dll_file_version(entry.path)
            if version:
                row["file_version"] = version
            skse_new.append(row)
        changed_paths = set(diff_files["changed"])
        skse = {"added": sorted(real["new"][k] for k in dll_names["new"] if k not in dll_names["old"]),
                "removed": sorted(real["old"][k] for k in dll_names["old"] if k not in dll_names["new"]),
                "changed": sorted(real["new"][k] for k in dll_names["new"] if f"skse/plugins/{k}" in changed_paths),
                "new": skse_new}

        # newest save
        found = self._newest_save()
        if isinstance(found, str):
            newest: dict[str, Any] = {"save": None, "note": found}
        else:
            try:
                names = saves.papyrus(found[1].papyrus).scripts if found[1].papyrus else []
                newest = {"save": found[0], **modcompare.save_use(names, old_pex, limit)}
            except saves.SaveError as e:
                newest = {"save": found[0], "note": f"its script data could not be read: {e}"}

        # reruns
        file_runs = modcompare.file_reruns(seen_in_game)
        rec_runs = modcompare.record_reruns(rdiff)
        reruns = {}
        for tool in ("pgpatcher", "xlodgen", "texgen", "dyndolod", "grass", "pandora"):
            why = [f"file: {p}" for p in file_runs.get(tool, [])] + [f"records: {t}" for t in rec_runs.get(tool, [])]
            reruns[tool] = {"rerun": bool(why), "why": cut(why)}

        # scripts the old mod ships that the game or another mod still provides after the swap
        still = {k.rsplit("\\", 1)[-1][:-4] for k in index.files if k.startswith("scripts\\") and k.endswith(".pex")}
        signs = modcompare.new_game_signs(rdiff, scripts_diff, deps, still)
        roots = [st["old_dir"], st["new_dir"], vin.data_dir, os.path.dirname(st["old_dir"])]
        for u in unreadable:
            u["error"] = modcompare.scrub(u["error"], roots)
        for row in skse_new:
            row["game_fit"] = [modcompare.scrub(v, roots) for v in row["game_fit"]]
        if "note" in newest:
            newest["note"] = modcompare.scrub(newest["note"], roots)
        scripts_lists = {k: v for k, v in scripts_diff.items() if isinstance(v, list)}
        anims = modcompare.animation_changes(diff_files)
        return {
            "old": st["old"], "new": st["new"],
            "content": {"old_kinds": sorted(old_kinds), "new_kinds": sorted(new_kinds),
                        "new_kinds_only": sorted(new_kinds - old_kinds), "gone_kinds": sorted(old_kinds - new_kinds)},
            "files": {"counts": {k: len(v) for k, v in diff_files.items()}
                      | {"conflicts": len(conflicts), "loses": sum(1 for c in conflicts if c["result"] == "loses"),
                         "overrides_game_files": game_files},
                      **{k: cut(v) for k, v in diff_files.items()}, "conflicts": cut(conflicts)},
            "plugins": {"plugins": rdiff.plugins, "headers": rdiff.headers, "by_type": rdiff.by_type,
                        "counts": {"own_removed": len(rdiff.own_removed), "renumbered": len(rdiff.renumbered),
                                   **{f"examples_{k}": len(v) for k, v in rdiff.examples.items()}},
                        "examples": {k: cut(v) for k, v in rdiff.examples.items()},
                        "own_removed": cut(rdiff.own_removed), "renumbered": cut(rdiff.renumbered),
                        "quests": rdiff.quests, "matched_by_editor_id": rdiff.matched_by_editor_id,
                        "conflicts": {"count": len(rec_conflicts), "loses": sum(1 for c in rec_conflicts if c["result"] == "loses"),
                                      "examples": cut(rec_conflicts)}},
            "dependents": cut([{**d, "examples": cut(d["examples"])} for d in deps]),
            "skse": skse,
            "scripts": {"counts": {k: len(v) for k, v in scripts_lists.items()}, **{k: cut(v) for k, v in scripts_lists.items()}},
            "animations": {"counts": {k: len(v) for k, v in anims.items()}, **{k: cut(v) for k, v in anims.items()}},
            "new_game_signs": [{**x, "count": len(x["examples"]), "examples": cut(x["examples"])} for x in signs],
            "newest_save": newest,
            "reruns": reruns,
            "assumptions": assumptions,
            "unreadable": unreadable,
            "note": "The tool lists facts and warning signs, not verdicts: read the mod's changelog and the Step forum "
                    "before deciding. Lists show the first items; counts are complete (full: true shows everything).",
        }

    def list_skse_plugins(self, args: dict[str, Any]) -> Any:
        def collect() -> tuple[str, str, list[tuple[str, str, bool, int | None]], dict[str, str]]:
            ml = self.org.modList()
            game = self.org.managedGame()
            found: list[tuple[str, str, bool, int | None]] = []  # (mod, folder, enabled, priority)
            for name in self._mods_in_order():
                mod = ml.getMod(name)
                if mod.isSeparator():
                    continue
                found.append((name, mod.absolutePath(), _flag(ml.state(name), mobase.ModState.ACTIVE), ml.priority(name)))
            found.append(("(game Data folder)", game.dataDirectory().absolutePath(), True, None))
            winners: dict[str, str] = {}  # "skse/plugins/<dll>" -> the mod whose copy wins (enabled mods only)
            for _, folder, enabled, _ in found:
                plugins_dir = _child_dir(folder, "SKSE", "Plugins")
                if not enabled or plugins_dir is None:
                    continue
                for f in os.listdir(plugins_dir):
                    key = f.lower()
                    if key not in winners:
                        origins = list(self.org.getFileOrigins(os.path.join("SKSE", "Plugins", f)))
                        winners[key] = origins[0] if origins else ""
            log_path = os.path.join(game.documentsDirectory().absolutePath(), "SKSE", "skse64.log")
            return log_path, game.gameVersion(), found, winners

        log_path, game_version, sources, winners = self.invoke(collect, 60)
        log = None
        log_time = None
        if os.path.isfile(log_path):
            with open(log_path, encoding="utf-8", errors="replace") as f:
                log = parse_skse_log(f.read())
            log_time = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(log_path)))
        address_files = set(winners)  # Address Library's versionlib-*.bin sit next to the DLLs
        address_files = {k for k in address_files if k.endswith(".bin")}

        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for mod_name, folder, enabled, priority in sources:
            plugins_dir = _child_dir(folder, "SKSE", "Plugins")
            if plugins_dir is None:
                continue
            for dll in sorted((f for f in os.listdir(plugins_dir) if f.lower().endswith(".dll")), key=str.lower):
                row: dict[str, Any] = {"dll": dll, "mod": mod_name, "mod_enabled": enabled}
                if priority is not None:
                    row["priority"] = priority
                if enabled:
                    winner = winners.get(dll.lower()) or mod_name
                    if winner != mod_name and not (mod_name.startswith("(") and winner == "data"):
                        row["status"] = f"overridden by {winner}"
                if "status" not in row:
                    if not enabled:
                        row["status"] = "mod disabled"
                    elif log is None:
                        row["status"] = "no SKSE log yet"
                    else:
                        entry = log.entries.get(dll.lower())
                        if entry is None:
                            row["status"] = "not in the SKSE log (added after the last game start?)"
                            row["problem"] = True
                        else:
                            if entry.loaded:
                                row["status"] = "loaded"
                            elif entry.helper:
                                row["status"] = "helper DLL, not an SKSE plugin (SKSE skips it)"
                            else:
                                row["status"] = f"not loaded: {entry.result}"
                                row["problem"] = True
                            if entry.name:
                                row["name"] = entry.name
                            if entry.version:
                                row["version"] = entry.version
                        seen.add(dll.lower())
                try:
                    info = skseinfo.read(os.path.join(plugins_dir, dll))
                    row["game_fit"] = skseinfo.game_fit(info, game_version, log.skse_version if log else "", address_files)
                    if info.plugin_version:
                        row["plugin_version"] = info.plugin_version
                    if row["game_fit"] not in (["fits"], ["not an SKSE plugin"]) and not row["status"].startswith(
                            ("overridden", "mod disabled")):
                        row["problem"] = True
                except (OSError, ValueError) as e:
                    row["game_fit"] = [f"unreadable: {e}"]
                file_version = dll_file_version(os.path.join(plugins_dir, dll))
                if file_version:
                    row["file_version"] = file_version
                rows.append(row)

        only_in_log = sorted(e.dll for k, e in (log.entries.items() if log else []) if k not in seen)
        summary = {
            "dlls": len(rows),
            "in_enabled_mods": sum(1 for r in rows if r["mod_enabled"] and not r["status"].startswith("overridden")),
            "loaded": sum(1 for r in rows if r["status"] == "loaded"),
            "problems": sum(1 for r in rows if r.get("problem")),
            "in_disabled_mods": sum(1 for r in rows if not r["mod_enabled"]),
        }
        text = str(args.get("filter", "")).lower()
        if text:
            rows = [r for r in rows if text in r["dll"].lower() or text in r["mod"].lower() or text in r.get("name", "").lower()]
        if args.get("enabled_only"):
            rows = [r for r in rows if r["mod_enabled"]]
        if args.get("problems_only"):
            rows = [r for r in rows if r.get("problem")]
        result: dict[str, Any] = {
            "skse_log": log_path if log else f"not found: {log_path}",
            "summary": summary,
            "plugins": rows,
        }
        if log:
            result["skse_version"] = log.skse_version
            result["log_written"] = log_time
            result["note"] = "Loaded/not loaded is from the last game start; mods changed since then are not reflected."
        if only_in_log:
            result["in_log_but_not_found"] = only_in_log
        return result

    def check_community_shaders(self, args: dict[str, Any]) -> Any:
        ml = self.org.modList()
        game = self.org.managedGame()
        log_path = os.path.join(game.documentsDirectory().absolutePath(), "SKSE", "CommunityShaders.log")
        log = None
        log_time = 0.0
        if os.path.isfile(log_path):
            with open(log_path, encoding="utf-8", errors="replace") as f:
                log = parse_cs_log(f.read())
            log_time = os.path.getmtime(log_path)

        def fmt(t: float) -> str:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))

        sources: list[tuple[str, str, bool]] = []  # (mod, folder, enabled)
        for name in self._mods_in_order():
            mod = ml.getMod(name)
            if not mod.isSeparator():
                sources.append((name, mod.absolutePath(), _flag(ml.state(name), mobase.ModState.ACTIVE)))
        data_name = "(game Data folder)"
        sources.append((data_name, game.dataDirectory().absolutePath(), True))

        def origin(rel: str) -> str | None:
            found = list(self.org.getFileOrigins(rel))
            if not found:
                return None
            return data_name if found[0] == "data" else found[0]

        # -- core DLL
        dll_rel = os.path.join("SKSE", "Plugins", "CommunityShaders.dll")
        core = origin(dll_rel)
        dll_copies = []
        core_dll_time = 0.0
        for name, folder, enabled in sources:
            plugins_dir = _child_dir(folder, "SKSE", "Plugins")
            dll = next((f for f in os.listdir(plugins_dir) if f.lower() == "communityshaders.dll"), None) if plugins_dir else None
            if plugins_dir is None or dll is None:
                continue
            path = os.path.join(plugins_dir, dll)
            copy: dict[str, Any] = {"mod": name, "mod_enabled": enabled}
            file_version = dll_file_version(path)
            if file_version:
                copy["file_version"] = file_version
            if name == core:
                copy["wins"] = True
                st = os.stat(path)
                core_dll_time = max(st.st_mtime, getattr(st, "st_birthtime", 0.0))
            dll_copies.append(copy)
        problems: list[str] = []
        if core is None:
            problems.append("CommunityShaders.dll is not in any enabled mod.")
        enabled_dlls = [c["mod"] for c in dll_copies if c["mod_enabled"]]
        if len(enabled_dlls) > 1:
            problems.append(f"{len(enabled_dlls)} enabled mods contain CommunityShaders.dll ({', '.join(enabled_dlls)}); "
                            f"only {core}'s is used, but their feature files and shaders mix too.")

        # -- feature .ini files: every copy in enabled mods, and which one wins
        copies: dict[str, list[tuple[str, str | None]]] = collections.defaultdict(list)  # lower name -> (mod, version)
        names: dict[str, str] = {}
        for name, folder, enabled in sources:
            features_dir = _child_dir(folder, "Shaders", "Features")
            if not enabled or features_dir is None:
                continue
            for f in sorted(os.listdir(features_dir)):
                if not f.lower().endswith(".ini"):
                    continue
                feature = f[:-4]
                try:
                    with open(os.path.join(features_dir, f), encoding="utf-8-sig", errors="replace") as fh:
                        version = ini_version(fh.read())
                except OSError:
                    version = None
                names.setdefault(feature.lower(), feature)
                copies[feature.lower()].append((name, version))
        if log:
            for key, name in log.names.items():
                names.setdefault(key, name)

        rows: list[dict[str, Any]] = []
        for key in sorted(names):
            feature = names[key]
            row: dict[str, Any] = {"feature": feature}
            winner = origin(os.path.join("Shaders", "Features", feature + ".ini")) if key in copies else None
            versions = dict(copies.get(key, []))
            if winner is not None:
                row["mod"] = winner
                row["version"] = versions.get(winner)
            others = [{"mod": m, "version": v} for m, v in copies.get(key, []) if m != winner]
            if others:
                row["other_copies"] = others
            if core is not None and winner is not None and winner != core and core in versions \
                    and versions[core] != versions.get(winner):
                row["problem"] = (f"{winner} ({versions.get(winner)}) overrides the version that comes with "
                                  f"Community Shaders ({versions[core]}); usually that mod should be removed or "
                                  "placed above the core.")
            if log is None:
                row["last_start"] = "no log yet"
            elif key in log.features:
                status, detail = log.features[key]
                row["last_start"] = status
                if status == "loaded" and winner is not None and detail != row.get("version"):
                    row["last_start"] = f"loaded version {detail}; the .ini has changed since"
                elif status in ("not loaded", "obsolete", "unknown"):
                    row.setdefault("problem", detail)
                elif status == "not installed" and winner is not None:
                    row["last_start"] = "not installed then; added since"
            elif winner is not None:
                row["last_start"] = "not in the log (added after the last game start?)"
            rows.append(row)
        problems += [f"{r['feature']}: {r['problem']}" for r in rows if r.get("problem")]

        # -- shader cache: compiled shaders kept between starts
        caches = []
        for name, folder in [(n, f) for n, f, on in sources if on] + [("(Overwrite)", self.org.overwritePath())]:
            cache_dir = _child_dir(folder, "ShaderCache")
            if cache_dir is None:
                continue
            count, newest = 0, 0.0
            for dirpath, _, files in os.walk(cache_dir):
                for f in files:
                    count += 1
                    newest = max(newest, os.path.getmtime(os.path.join(dirpath, f)))
            cache: dict[str, Any] = {"mod": name, "files": count}
            if count:
                cache["newest"] = fmt(newest)
                if core_dll_time and newest < core_dll_time:
                    cache["note"] = "older than the installed CommunityShaders.dll"
            caches.append(cache)

        result: dict[str, Any] = {
            "core": {"mod": core, "dll_copies": dll_copies},
            "summary": {
                "features": len(rows),
                "loaded_last_start": sum(1 for r in rows if r.get("last_start") == "loaded"),
                "problems": len(problems),
            },
        }
        if log:
            result["core"]["log_version"] = log.version
            result["core"]["log_written"] = fmt(log_time)
            if core_dll_time > log_time:
                result["core"]["note"] = "The DLL is newer than the log: start the game once to see its status."
        else:
            result["core"]["log"] = f"not found: {log_path}"
        if problems:
            result["problems"] = problems
        if args.get("problems_only"):
            rows = [r for r in rows if r.get("problem") or "other_copies" in r]
        result["features"] = rows
        if log and log.warnings:
            result["log_warnings"] = log.warnings[:40]
        if caches:
            result["shader_cache"] = caches
        return result

    def _dll_mod(self, module: str, cache: dict[str, str | None]) -> str | None:
        """The mod that provides an SKSE DLL (SKSE\\Plugins in the virtual Data folder), "(game Data folder)",
        "(game folder)" for one beside the game's exe, or None."""
        key = module.lower()
        if key not in cache:
            origins = list(self.org.getFileOrigins(os.path.join("SKSE", "Plugins", module)))
            if origins:
                cache[key] = "(game Data folder)" if origins[0] == "data" else origins[0]
            elif os.path.isfile(os.path.join(self.org.managedGame().gameDirectory().absolutePath(), module)):
                cache[key] = "(game folder)"
            else:
                cache[key] = None
        return cache[key]

    def _dll_kind(self, module: str | None, cache: dict[str, str | None]) -> tuple[str, str | None]:
        """How read_crash_log and read_crash_dump label a module: its kind and, for a mod's DLL, the mod."""
        if module is None:
            return "not in any loaded module", None
        if module.lower() == "creationkit.exe":
            return "Creation Kit", None
        if module.lower() in ("usvfs_x64.dll", "usvfs_x86.dll"):  # MO2's virtual file system, in every game it starts
            return "Mod Organizer 2", None
        if crashlog.is_game(module):
            return "game", None
        if crashlog.is_system(module):
            return "Windows, runtime or driver", None
        mod = self._dll_mod(module, cache)
        return ("mod" if mod else "not found in the mods"), mod

    def _dump_folders(self) -> list[tuple[str, str]]:
        """Where Windows and the Creation Kit write crash dumps: (kind, folder), each folder once."""
        found: list[tuple[str, str]] = []
        local = os.environ.get("LOCALAPPDATA", "")
        if local:
            found.append(("Windows CrashDumps", os.path.join(local, "CrashDumps")))
        if sys.platform == "win32":  # Windows Error Reporting's own dump folders, if set: per program first
            import winreg
            base = r"SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps"
            for sub in (self.org.managedGame().binaryName(), "CreationKit.exe", ""):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + ("\\" + sub if sub else "")) as key:
                        value, _ = winreg.QueryValueEx(key, "DumpFolder")
                    if isinstance(value, str) and value.strip():
                        found.append(("WER LocalDumps folder", os.path.expandvars(value.strip())))
                except OSError:
                    pass
        found.append(("game folder", self.org.managedGame().gameDirectory().absolutePath()))
        seen: set[str] = set()
        out = []
        for kind, folder in found:
            norm = os.path.normcase(os.path.normpath(folder))
            if norm not in seen and os.path.isdir(folder):
                seen.add(norm)
                out.append((kind, folder))
        return out

    def _dumps(self) -> list[tuple[str, str, float]]:
        """Crash dumps of the game and the Creation Kit, newest first: (folder kind, path, mtime)."""
        prefixes = (self.org.managedGame().binaryName().lower(), "creationkit")
        found = []
        for kind, folder in self._dump_folders():
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for n in names:
                low = n.lower()
                if low.endswith(".dmp") and low.startswith(prefixes):
                    path = os.path.join(folder, n)
                    try:
                        found.append((kind, path, os.path.getmtime(path)))
                    except OSError:
                        continue
        return sorted(found, key=lambda d: d[2], reverse=True)

    def _newer_dump(self, than: float) -> str | None:
        """For read_crash_log: the newest game dump written well after `than` (the newest crash log's mtime), so a
        crash Crash Logger didn't log. A dump written with that log (within DUMP_LOG_WINDOW) is the same crash, and
        Creation Kit dumps have nothing to do with Crash Logger."""
        game = [d for d in self._dumps() if not os.path.basename(d[1]).lower().startswith("creationkit")]
        return os.path.basename(game[0][1]) if game and game[0][2] > than + DUMP_LOG_WINDOW else None

    def read_crash_dump(self, args: dict[str, Any]) -> Any:
        """A Windows crash dump of the game or the Creation Kit: exception, module and a stack scan mapped to mods."""
        found = self._dumps()
        if not found:
            return {"dumps": [], "note": "No crash dumps of the game or the Creation Kit in Windows' CrashDumps folder "
                                         "(%LOCALAPPDATA%\\CrashDumps), Windows Error Reporting's dump folder or the game "
                                         "folder. Windows writes SkyrimSE.exe.<number>.dmp there when the game crashes."}
        wanted = str(args.get("file", "")).strip()
        if wanted:
            pick = next((d for d in found if os.path.basename(d[1]).lower() == wanted.lower()), None)
            if pick is None:
                raise ToolError(f"No crash dump named '{wanted}' of the game or the Creation Kit. Newest: "
                                + ", ".join(os.path.basename(d[1]) for d in found[:5]))
        else:
            pick = found[0]
        kind, path, mtime = pick
        fname = os.path.basename(path)
        try:
            dump = dumps.read(path)
        except dumps.DumpError as e:
            raise ToolError(f"{fname}: {e}") from None
        except OSError as e:
            raise ToolError(f"{fname} can't be read: {e.strerror or type(e).__name__}") from None

        cache: dict[str, str | None] = {}

        def row(module: str | None, offset: int | None) -> dict[str, Any]:
            k, mod = self._dll_kind(module, cache)
            out: dict[str, Any] = {"module": module, "offset": None if offset is None else f"0x{offset:x}", "kind": k}
            if mod:
                out["mod"] = mod
            return out

        exc = {"code": f"0x{dump.code:08x}", "name": dump.name, "address": f"0x{dump.address:x}"} | row(dump.module, dump.offset)
        if dump.access:
            exc["access"] = dump.access
        if dump.fail_fast:
            exc["reason"] = dump.fail_fast
        leads: list[dict[str, Any]] = []
        for module, offset in dump.stack:
            if leads and leads[-1]["module"] == module:
                continue
            leads.append(row(module, offset))
            if len(leads) >= 25:
                break
        counts = collections.Counter(m for m, _ in dump.stack)
        on_stack = []
        for module, n in counts.most_common(15):
            r = row(module, None)
            r.pop("offset")
            on_stack.append({"module": module, "count": n} | {k: v for k, v in r.items() if k != "module"})
        mod_dlls: list[dict[str, Any]] = []
        for module, _ in dump.stack:
            if any(m["module"] == module for m in mod_dlls):
                continue
            k, mod = self._dll_kind(module, cache)
            if k == "mod" and mod:
                mod_dlls.append({"module": module, "mod": mod, "count": counts[module]})

        folder = os.path.join(self.org.managedGame().documentsDirectory().absolutePath(), "SKSE")
        near = None
        try:
            logs = [n for n in os.listdir(folder) if n.lower().startswith("crash-") and n.lower().endswith(".log")]
            close = sorted((abs(os.path.getmtime(os.path.join(folder, n)) - mtime), n) for n in logs)
            if close and close[0][0] <= DUMP_LOG_WINDOW:
                near = close[0][1]
        except OSError:
            pass
        program = "Creation Kit" if fname.lower().startswith("creationkit") else self.org.managedGame().gameName()
        others = [{"file": os.path.basename(p), "written": _local_time(t), "size_mb": round(_size(p) / 1048576, 1)}
                  for _, p, t in found if p != path][:5]
        return {
            "file": fname, "program": program, "folder": kind, "size_mb": round(_size(path) / 1048576, 1),
            "written": _local_time(mtime), "exception": exc, "stack_leads": leads, "modules_on_stack": on_stack,
            "mod_dlls": mod_dlls, "crash_logger_log": near, "other_dumps": others,
            "note": " ".join(n for n in (
                "The stack leads are values on the crashing thread's stack that point into a module (a stack scan, like "
                "Crash Logger's): leads, not a call chain.",
                "In a fail-fast the module it crashed in (often ucrtbase.dll) is only where the program stopped itself; "
                "the leads show who was running." if dump.code == 0xC0000409 else "",
                "This dump has no copy of the crashing thread's stack, so there are no leads." if not dump.stack_found else "",
                "" if program == "Creation Kit" else ("Crash Logger wrote no log for this crash." if near is None else
                                                      f"Crash Logger also wrote {near}; read it with read_crash_log."),
            ) if n),
        }

    @staticmethod
    def _crash_patterns(text: str) -> list[dict[str, Any]] | str:
        """The known crash patterns (crash_patterns.json next to the plugin) a crash log shows, or why the
        pattern file couldn't be read."""
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), crashpatterns.FILE)
        try:
            with open(path, "rb") as f:
                patterns = crashpatterns.load(f.read())
        except (OSError, ValueError) as e:
            return f"{crashpatterns.FILE}: {e}"
        return crashpatterns.match(crashpatterns.parts(text), patterns)

    def read_crash_log(self, args: dict[str, Any]) -> Any:
        game = self.org.managedGame()
        folder = os.path.join(game.documentsDirectory().absolutePath(), "SKSE")
        try:
            names = [f for f in os.listdir(folder) if f.lower().startswith("crash-") and f.lower().endswith(".log")]
        except OSError:
            names = []
        names.sort(key=lambda f: os.path.getmtime(os.path.join(folder, f)), reverse=True)
        if not names:
            empty: dict[str, Any] = {"crash_logs": [], "note": f"No crash logs in {folder}. Crash Logger (SSE AE VR) "
                                                                "writes crash-<date>.log there when the game crashes."}
            newer = self._newer_dump(0.0)
            if newer:
                empty["newer_dump"] = newer
                empty["note"] += f" There is a Windows crash dump, {newer}: read it with read_crash_dump."
            return empty
        wanted = str(args.get("file", "")).strip()
        if wanted:
            name = next((f for f in names if f.lower() == wanted.lower()), None)
            if name is None:
                raise ToolError(f"No crash log named '{wanted}'. Newest: {', '.join(names[:5])}")
        else:
            name = names[0]

        def load(fname: str) -> crashlog.CrashLog:
            with open(os.path.join(folder, fname), encoding="utf-8", errors="replace") as f:
                return crashlog.parse(f.read())

        crash = load(name)
        with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
            patterns_found = self._crash_patterns(f.read())
        dll_mod: dict[str, str | None] = {}

        def mod_of_dll(module: str) -> str | None:
            return self._dll_mod(module, dll_mod)

        suspects: dict[str, dict[str, Any]] = {}

        def suspect(mod: str, points: int, why: str) -> None:
            entry = suspects.setdefault(mod, {"mod": mod, "score": 0, "why": []})
            entry["score"] += points
            if " times in the probable call stack" in why:  # keep only the latest count
                entry["why"] = [w for w in entry["why"] if " times in the probable call stack" not in w]
            if why not in entry["why"]:
                entry["why"].append(why)

        stack: list[dict[str, Any]] = []
        seen_modules: set[str] = set()
        repeats: dict[str, int] = {}
        first_mod_frame = True
        for frame in crash.frames:
            module = frame.module
            if crashlog.is_game(module):
                kind, mod = "game", None
            elif crashlog.is_system(module):
                kind, mod = "Windows, runtime or driver", None
            else:
                mod = mod_of_dll(module)
                kind = "mod" if mod else "not found in the mods"
            if frame.probable and (not stack or stack[-1]["module"] != module) and len(stack) < 25:
                row: dict[str, Any] = {"frame": frame.index, "module": module, "kind": kind}
                if mod:
                    row["mod"] = mod
                if frame.source:
                    row["source"] = frame.source
                stack.append(row)
            if not mod:
                continue
            where = f"{module} (frame {frame.index}" + (f", {frame.source})" if frame.source else ")")
            if module.lower() not in seen_modules:
                seen_modules.add(module.lower())
                if frame.probable and first_mod_frame:
                    suspect(mod, 3, "first mod DLL in the probable call stack: " + where)
                    first_mod_frame = False
                else:
                    suspect(mod, 2 if frame.probable else 1,
                            ("in the probable call stack: " if frame.probable else "found by the stack scan: ") + where)
            elif frame.probable:
                repeats[module.lower()] = repeats.get(module.lower(), 1) + 1
                suspect(mod, 1, f"{module} appears {repeats[module.lower()]} times in the probable call stack")

        pl = self.org.pluginList()
        official = re.compile(r"^(skyrim|update|dawnguard|hearthfires|dragonborn)\.esm$|^cc.*\.es[lm]$", re.IGNORECASE)
        plugins = []
        for plugin in crash.plugins:
            origin = pl.origin(plugin) if plugin in pl.pluginNames() else ""
            plugins.append({"plugin": plugin, "mod": origin or "not in the load order"})
            if origin and origin != "data" and not official.match(plugin):
                suspect(origin, 1, f"its plugin {plugin} is named in the relevant objects")
        files = []
        for rel in crash.files:
            origins = list(self.org.getFileOrigins(rel))
            winner = origins[0] if origins else None
            files.append({"file": rel, "mod": winner or "not loose (in a BSA, or missing)"})
            if winner and winner != "data":
                suspect(winner, 2, f"provides {rel}, named in the relevant objects")

        result: dict[str, Any] = {
            "file": os.path.join(folder, name),
            "crash_time": crash.time,
            "game": crash.game,
            "crash_logger": crash.logger,
            "exception": crash.exception,
            "in_module": crash.exception_module,
        }
        if crash.role:
            result["thread_role"] = crash.role
        if isinstance(patterns_found, str):
            result["known_patterns_error"] = patterns_found
        elif patterns_found:
            result["known_patterns"] = patterns_found
        result["suspects"] = sorted(suspects.values(), key=lambda e: -e["score"])[:10]
        result["probable_call_stack"] = stack
        if crash.objects:
            result["relevant_objects"] = crash.objects[:25]
        if plugins:
            result["plugins_in_objects"] = plugins
        if files:
            result["files_in_objects"] = files
        others = []
        for other in names[:11]:
            if other == name:
                continue
            o = load(other)
            first = next((f.module for f in o.frames if f.probable and not crashlog.is_game(f.module)
                          and not crashlog.is_system(f.module)), None)
            others.append({"file": other, "exception": o.exception, "in_module": o.exception_module,
                           "first_mod_dll": first})
        if others:
            result["other_crash_logs"] = others
        newer = self._newer_dump(os.path.getmtime(os.path.join(folder, names[0])))
        if newer:
            result["newer_dump"] = newer
        result["note"] = ("Suspects are ranked by how early and how often a mod shows up in the log: a place to start "
                          "looking, not proof. The game's own frames (SkyrimSE.exe) and Windows/driver modules are "
                          "never scored.")
        return result

    def plugin_header(self, args: dict[str, Any]) -> Any:
        names = args.get("names")
        official = OFFICIAL

        def collect() -> tuple[list[tuple[str, str, str]], dict[str, list[str]], int, int]:
            pl = self.org.pluginList()
            enabled = [p for p in pl.pluginNames() if pl.state(p) == mobase.PluginState.ACTIVE]
            if names:
                chosen = [self._plugin_name(n) for n in names]
            else:
                chosen = [p for p in enabled if not official.match(p)
                          and not (pl.isLightFlagged(p) or pl.hasLightExtension(p))]
            dependents: dict[str, list[str]] = collections.defaultdict(list)
            for p in enabled:
                for m in pl.masters(p):
                    dependents[m.lower()].append(p)
            full = sum(1 for p in enabled if not (pl.isLightFlagged(p) or pl.hasLightExtension(p)))
            light = len(enabled) - full
            return [(p, pl.origin(p), self.org.resolvePath(p)) for p in sorted(chosen, key=pl.priority)], dependents, full, light

        chosen, dependents, full, light = self.invoke(collect, 60)
        rows: list[dict[str, Any]] = []
        for name, origin, path in chosen:
            row: dict[str, Any] = {"plugin": name, "mod": origin}
            if not path or not os.path.isfile(path):
                rows.append(row | {"error": "File not found through MO2's virtual Data folder."})
                continue
            try:
                info = read_plugin(path)
            except (OSError, ValueError, struct.error) as e:
                rows.append(row | {"error": str(e)})
                continue
            code, why = light_verdict(info)
            flags = "".join(f for f, on in (("M", info.master_flag), ("L", info.light)) if on)
            row |= {
                "flags": flags,
                "header_version": info.form_version,
                "masters": info.masters,
                "records": info.records,
                "new_records": info.new_records,
            }
            if info.new_records:
                row["new_id_range"] = f"0x{info.min_new_id:06X}-0x{info.max_new_id:06X}"
            row["light"] = code
            row["why"] = why
            users = dependents.get(name.lower(), [])
            if users and code in ("needs_compacting", "needs_header_171"):
                row["used_as_master_by"] = users
            if info.notes:
                row["notes"] = info.notes
            rows.append(row)

        if args.get("candidates_only"):
            rows = [r for r in rows if r.get("light") in ("flag_as_is", "needs_header_171")]
        result: dict[str, Any] = {"plugins": rows}
        if not names:
            as_is = sum(1 for r in rows if r.get("light") == "flag_as_is")
            result["summary"] = {
                "enabled_full_plugins": full,
                "enabled_light_plugins": light,
                "full_plugin_limit": 254,
                "could_be_flagged_light_as_is": as_is,
                "full_plugins_if_flagged": full - as_is,
            }
        result["note"] = ("This tool only reads files; flag plugins in xEdit. Do it before starting a playthrough, not on an "
                          "existing save. xEdit (-PseudoESL) and ESLifier also check facegen and INI references.")
        return result

    def _seq_state(self, names: Any, include_official: bool) -> tuple[list[dict[str, Any]], list[dict[str, str]], vfs.VfsInput]:
        """Every wanted plugin with the quests its .seq must name and the .seq the game sees now."""
        focus = self._plugin_names_lower(names)
        sources, origin, unreadable = self._plugin_sources()
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        cache: dict[str, dict[str, Any]] = {}
        rows: list[dict[str, Any]] = []
        for src, need in zip(sources, seq.needed(sources)):
            if (focus and src.name.lower() not in focus) or (src.official and not include_official and not focus):
                continue
            rel = f"seq\\{os.path.splitext(src.name)[0].lower()}.seq"
            found = index.files.get(rel, [])
            have: list[int] | None = None
            error = ""
            if found:
                try:
                    have = seq.read(vfs.read(inp, rel, found[0], cache))
                except (OSError, ValueError, KeyError) as e:
                    error = str(e)
            verdict, lacking, extra = seq.compare(need, have)
            if error:
                verdict = "unreadable"
            lack = set(lacking)
            rows.append({"plugin": src.name, "mod": origin.get(src.name), "verdict": verdict, "path": rel,
                         "seq_from": (os.path.basename(found[0].archive) if found[0].archive else found[0].owner) if found else None,
                         "quests": [{"form_id": f"{q.form_id:08X}", "editor_id": q.edid, "new": q.new, "dialogue": q.dialogue,
                                     "in_file": q.form_id not in lack and have is not None} for q in need.quests],
                         "error": error})
        return rows, unreadable, inp

    def check_seq(self, args: dict[str, Any]) -> Any:
        rows, unreadable, _ = self._seq_state(args.get("plugins"), bool(args.get("include_official")))
        counts = collections.Counter(r["verdict"] for r in rows)
        limit = max(1, int(args.get("max_quests") or 10))
        full = bool(args.get("full"))

        def label(q: dict[str, Any]) -> str:
            return (f"{q['form_id']} {q['editor_id']}".strip() + ("" if q["new"] else " (override)")
                    + ("" if q["dialogue"] else " (no dialogue)"))

        def show(r: dict[str, Any]) -> dict[str, Any]:
            out = {k: r[k] for k in ("plugin", "mod", "verdict", "seq_from") if r[k] is not None}
            lacking = [q for q in r["quests"] if not q["in_file"]]
            out["quests_for_seq"] = len(r["quests"])
            out["with_dialogue"] = sum(q["dialogue"] for q in r["quests"])
            if lacking:
                first = sorted(lacking, key=lambda q: not q["dialogue"])  # the ones that matter first
                out["not_in_file"] = [label(q) for q in first[:limit]]
                if len(lacking) > limit:
                    out["more_not_in_file"] = len(lacking) - limit
            if r["error"]:
                out["error"] = r["error"]
            return out

        problems = ("missing", "outdated", "unreadable")
        result: dict[str, Any] = {
            "plugins_checked": len(rows), "verdicts": dict(counts),
            "plugins": [show(r) for r in rows if r["verdict"] in problems or (full and r["verdict"] != "none")],
            "note": ("A start-game-enabled quest's dialogue stays silent until a save and reload unless seq\\<plugin "
                     "name>.seq names the quest. missing: a quest with dialogue needs the file and there is none. "
                     "outdated: the file lacks a quest with dialogue. optional: no file, and only quests without "
                     "dialogue (MCM, setup quests) would be in it - they run fine. not_needed: a file with nothing to "
                     "name. Dialogue = topics (DIAL records) for the quest in any enabled plugin. full: every plugin "
                     "with such quests. make_seq writes the file. Reads only."),
        }
        if unreadable:
            result["unreadable"] = unreadable
        return result

    def make_seq(self, args: dict[str, Any]) -> Any:
        rows, _, inp = self._seq_state([args["plugin"]], True)
        if not rows:
            raise ToolError(f"'{args['plugin']}' could not be read as a plugin.")
        row = rows[0]
        if not row["quests"]:
            raise ToolError(f"{row['plugin']} adds no start-game-enabled quest, so it needs no .seq file. Nothing was written.")
        if not any(q["dialogue"] for q in row["quests"]) and not args.get("force"):
            raise ToolError(f"None of {row['plugin']}'s start-game-enabled quests has dialogue, so it runs fine without a "
                            ".seq file. Give force=true to write one anyway. Nothing was written.")
        target = str(args.get("mod") or "").strip() or row["mod"]
        folders = dict(inp.mods)
        mod = self.invoke(lambda: self._mod_name(target), 30) if target and target != "data" else ""
        if not mod or mod.endswith("_separator"):
            raise ToolError(f"{row['plugin']} is in the game's Data folder, not in a mod: give 'mod', the mod to write the "
                            "file into. Nothing was written.")
        if mod not in folders:
            raise ToolError(f"The mod '{mod}' is disabled, so the game would not see the file. Nothing was written.")
        stem = os.path.splitext(row["plugin"])[0]
        folder = os.path.join(folders[mod], "seq")
        path = os.path.join(folder, stem + ".seq")
        existing = next((os.path.join(folder, n) for n in (os.listdir(folder) if os.path.isdir(folder) else [])
                         if n.lower() == (stem + ".seq").lower()), None)
        result: dict[str, Any] = {"plugin": row["plugin"], "mod": mod, "file": existing or path,
                                  "quests": [f"{q['form_id']} {q['editor_id']}".strip() for q in row["quests"]]}
        if existing and not args.get("replace"):
            raise ToolError(f"{existing} already exists (check_seq says: {row['verdict']}). Give replace=true to write it "
                            "anew; the old file is kept beside it as .seq.bak. Nothing was written.")
        if args.get("dry_run"):
            return result | {"dry_run": True, "note": "Nothing was written."}
        os.makedirs(folder, exist_ok=True)
        if existing:
            shutil.copy2(existing, existing + ".bak")
            result["old_file_kept_as"] = existing + ".bak"
            path = existing
        with open(path, "wb") as f:
            f.write(seq.write([int(q["form_id"], 16) for q in row["quests"]]))
        log.info(f"make_seq wrote {path} ({len(row['quests'])} quests)")
        result["refreshed"] = self._refresh_and_wait()
        if row["seq_from"] and row["seq_from"] != mod and not existing:
            result["note"] = (f"Another copy of this .seq comes from '{row['seq_from']}'; check with file_winner that "
                              "the new file wins.")
        return result

    def _creation_kit_folder(self) -> str:
        """The folder of the MO2 executable whose file is CreationKit.exe."""
        exes = self.invoke(lambda: self.list_executables({}), 30)
        folders = toollogs.tool_folders([(str(e["title"]), str(e["binary"])) for e in exes], "creationkit")
        if not folders:
            raise ToolError("No Creation Kit executable (CreationKit.exe) is configured in MO2, so its folder is unknown.")
        return folders[0]

    @staticmethod
    def _ck_text(folder: str, name: str) -> str | None:
        """A settings file as text, bytes that aren't UTF-8 kept as they are; None if it isn't there."""
        try:
            with open(os.path.join(folder, name), encoding="utf-8", errors="surrogateescape", newline="") as f:
                return f.read()
        except OSError:
            return None

    def ck_settings(self, args: dict[str, Any]) -> Any:
        folder = self._creation_kit_folder()
        needle = str(args.get("find") or "").lower()
        section = str(args.get("section") or "").lower()
        which = str(args.get("file") or "all")

        def wanted(s_section: str, key: str) -> bool:
            return (not section or s_section.lower() == section) and (not needle or needle in key.lower())

        result: dict[str, Any] = {"folder": folder}
        main, custom, ckpe = (self._ck_text(folder, n) for n in (cksettings.INI_MAIN, cksettings.INI_CUSTOM, cksettings.CKPE))
        if which in ("all", "ini"):
            rows = cksettings.effective(cksettings.read_ini(main or ""), cksettings.read_ini(custom or ""))
            shown = [r for r in rows if wanted(r["section"], r["key"]) and (needle or section or r["from"] == cksettings.INI_CUSTOM)]
            result["ini"] = {"files": {cksettings.INI_MAIN: main is not None, cksettings.INI_CUSTOM: custom is not None},
                             "settings_in_use": len(rows), "settings": shown}
        if which in ("all", "ckpe"):
            rows2 = cksettings.read_ckpe(ckpe or "")
            keep = [s for s in rows2 if wanted(s.section, s.key) and (needle or section or s.section.lower() != "hotkeys")]
            result["ckpe"] = {"file": cksettings.CKPE, "found": ckpe is not None, "settings_in_file": len(rows2),
                              "settings": [{"section": s.section, "key": s.key, "value": s.value}
                                           | ({"about": s.comment} if s.comment else {}) for s in keep]}
        result["note"] = ("ini: the values the Creation Kit uses; a setting in CreationKitCustom.ini wins over "
                          "CreationKit.ini ('overrides' shows the value it replaces). Without find or section only "
                          "the settings in CreationKitCustom.ini are listed, and CKPE's [Hotkeys] are left out. "
                          "set_ck_setting changes one setting. Reads only.")
        return result

    def set_ck_setting(self, args: dict[str, Any]) -> Any:
        folder = self._creation_kit_folder()
        which, section, key, value = str(args["file"]), str(args["section"]), str(args["key"]), str(args["value"])
        name = {"ini": cksettings.INI_CUSTOM, "ckpe": cksettings.CKPE}.get(which)
        if name is None:
            raise ToolError("file is 'ini' (written to CreationKitCustom.ini) or 'ckpe' (CreationKitPlatformExtended.toml).")
        text = self._ck_text(folder, name)
        if text is None and which == "ckpe":
            raise ToolError(f"{name} was not found in {folder}: is Creation Kit Platform Extended installed?")
        try:
            new_text, old = (cksettings.set_ini if which == "ini" else cksettings.set_ckpe)(text or "", section, key, value)
        except ValueError as e:
            raise ToolError(f"{e} Nothing was changed.") from e
        now = cksettings.find((cksettings.read_ini if which == "ini" else cksettings.read_ckpe)(new_text), section, key)
        assert now is not None
        result: dict[str, Any] = {"file": os.path.join(folder, name), "section": now.section, "key": now.key,
                                  "old": old, "new": now.value}
        if which == "ini" and old is None:
            main = cksettings.find(cksettings.read_ini(self._ck_text(folder, cksettings.INI_MAIN) or ""), section, key)
            result["overrides"] = main.value if main else None
            if main is None:
                result["warning"] = (f"{cksettings.INI_MAIN} has no [{section}] {key}: check the spelling, the Creation "
                                     "Kit ignores settings it doesn't know.")
        if old == now.value:
            return result | {"note": "The setting already has this value. Nothing was changed."}
        if args.get("dry_run"):
            return result | {"dry_run": True, "note": "Nothing was changed."}
        if text is not None:
            keep = os.path.join(self.invoke(self.org.profilePath, 30), BACKUP_FOLDER, "creation kit")
            os.makedirs(keep, exist_ok=True)
            result["backup"] = os.path.join(keep, f"{time.strftime('%Y-%m-%d %H%M%S')} {name}")
            shutil.copy2(os.path.join(folder, name), result["backup"])
        with open(os.path.join(folder, name), "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(new_text)
        log.info(f"set_ck_setting: [{now.section}] {now.key} = {now.value} in {name} (was {old})")
        return result | {"note": "The Creation Kit reads its settings when it starts: restart it if it is running."}

    @staticmethod
    def _run_process(cmd: list[str], cwd: str, timeout: float) -> tuple[int, str]:
        """Run a console program without a window; (exit code, everything it printed)."""
        done = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return done.returncode, _decode_output(done.stdout or b"") + "\n" + _decode_output(done.stderr or b"")

    def compile_papyrus(self, args: dict[str, Any]) -> Any:
        def facts() -> tuple[str, str, bool, str, vfs.VfsInput]:
            name = self._mod_name(str(args["mod"]))
            mod = self.org.modList().getMod(name)
            downloaded = mod.nexusId() > 0 or bool(mod.installationFile())
            return (name, mod.absolutePath(), downloaded, self.org.managedGame().gameDirectory().absolutePath(),
                    self._vfs_input())

        mod, folder, downloaded, game_dir, inp = self.invoke(facts, 60)
        if mod.endswith("_separator"):
            raise ToolError(f"'{mod}' is a separator, not a mod.")
        if downloaded and not args.get("allow_downloaded"):
            raise ToolError(f"'{mod}' was installed from a download, so it is someone else's mod: compiling into it would "
                            "replace its scripts. Copy the sources into a mod of your own, or give allow_downloaded=true "
                            "if this really is what the user asked for. Nothing was compiled.")
        compiler = os.path.join(game_dir, papyrus.COMPILER)
        if not os.path.isfile(compiler):
            raise ToolError(f"The Papyrus compiler was not found at {compiler}. It is installed with the Creation Kit.")
        wanted = [str(n) for n in args.get("scripts") or []]
        left_out = 0   # decompiled sources 'all' skipped: they are there to compile against, not to be compiled
        if args.get("all"):
            sources = papyrus.all_sources(folder)
            kept = [p for p in sources if not papyrus.is_decompiled(p)]
            left_out, sources = len(sources) - len(kept), kept
            if left_out and not sources:
                return {"mod": mod, "compiled": 0, "failed": 0, "decompiled_left_out": left_out, "scripts": [],
                        "note": f"Every source in this mod is a decompiled file. {DECOMPILED_LEFT_OUT} Nothing was compiled."}
        else:
            if not wanted:
                raise ToolError("Give 'scripts' (names, with or without .psc) or all=true.")
            sources = []
            for name in wanted:
                path = papyrus.find_source(folder, name)
                if path is None:
                    have = ", ".join(os.path.basename(p)[:-4] for p in papyrus.all_sources(folder)[:20]) or "none"
                    raise ToolError(f"No source for '{name}' in '{mod}' (Source\\Scripts or Scripts\\Source). "
                                    f"Sources there: {have}. Nothing was compiled.")
                sources.append(path)
        if not sources:
            raise ToolError(f"'{mod}' has no script sources (.psc in Source\\Scripts or Scripts\\Source).")
        imports = papyrus.import_folders(papyrus.source_folders(folder), inp.mods, inp.overwrite, inp.data_dir)
        if not any(os.path.isfile(os.path.join(p, papyrus.FLAGS)) for p in imports):
            raise ToolError(f"{papyrus.FLAGS} was not found in any script source folder: the base game's script sources "
                            "are missing. Unpack the Creation Kit's Data\\Scripts.zip (the Creation Kit offers it at its "
                            "first start). Nothing was compiled.")
        out_dir = _child_dir(folder, "scripts") or os.path.join(folder, "Scripts")
        os.makedirs(out_dir, exist_ok=True)
        timeout = min(max(10.0, float(args.get("timeout_seconds") or 120)), MAX_WAIT)
        anonymize = args.get("anonymize", True) is not False
        results: list[dict[str, Any]] = []
        for source in sources:
            script = os.path.basename(source)[:-4]
            pex_path = os.path.join(out_dir, script + ".pex")
            before = os.path.getmtime(pex_path) if os.path.isfile(pex_path) else None
            row: dict[str, Any] = {"script": script}
            try:
                cmd = papyrus.command(compiler, source, imports, out_dir, bool(args.get("optimize")))
                code, text = self.run_process(cmd, os.path.dirname(compiler), timeout)
            except ValueError as e:
                raise ToolError(f"{e} Nothing was compiled.") from e
            except subprocess.TimeoutExpired:
                results.append(row | {"compiled": False, "error": f"The compiler did not finish in {int(timeout)} s."})
                continue
            except OSError as e:
                raise ToolError(f"The Papyrus compiler could not be started: {e}") from e
            issues, said_ok = papyrus.read_output(text)
            written = os.path.isfile(pex_path) and os.path.getmtime(pex_path) != before
            row["compiled"] = bool(said_ok and written)
            errors = [f"{i.file}({i.line},{i.column}): {i.message}" for i in issues if not i.warning]
            warnings = [f"{i.file}({i.line},{i.column}): {i.message}" for i in issues if i.warning]
            if errors:
                row["errors"] = errors
            if warnings:
                row["warnings"] = warnings
            if row["compiled"]:
                row["pex"] = pex_path
                if papyrus.is_decompiled(source):   # only reached when the script was named
                    row["warnings"] = row.get("warnings", []) + [
                        f"{script}.psc is a decompiled file: this {script}.pex can override the original script while "
                        "this mod is enabled."]
                if anonymize:
                    try:
                        row["anonymized"] = _anonymize_pex(pex_path)
                    except (pex.PexError, OSError) as e:
                        row["anonymized"] = False
                        row["warnings"] = row.get("warnings", []) + [
                            f"The user and machine names could not be replaced in {script}.pex: "
                            f"{e if isinstance(e, pex.PexError) else (e.strerror or type(e).__name__)}"]
            elif not errors:  # failed without a line the tool understands: show what the compiler said
                row["output"] = [ln for ln in text.splitlines() if ln.strip()][-15:]
            results.append(row)
        ok = sum(r["compiled"] for r in results)
        log.info(f"compile_papyrus: {ok} of {len(results)} script(s) compiled into {out_dir}")
        result: dict[str, Any] = {"mod": mod, "compiled": ok, "failed": len(results) - ok, "output_folder": out_dir,
                                  "source_folders_searched": len(imports), "scripts": results}
        notes: list[str] = []
        if ok:
            result["refreshed"] = self._refresh_and_wait()
            notes.append("The game loads a compiled script only when it starts, and a script already running in a "
                         "save keeps its old code: test on a new game or a save from before the script was used.")
            if anonymize:
                notes.append(f"The compiler writes the Windows user name and the computer's name into every .pex; "
                             f"they were replaced with '{pex.ANONYMOUS}' in the scripts marked anonymized "
                             "(anonymize=false keeps them).")
        if left_out:
            result["decompiled_left_out"] = left_out
            notes.append(f"{left_out} decompiled source(s) were left out. {DECOMPILED_LEFT_OUT}")
        if notes:
            result["note"] = " ".join(notes)
        return result

    def decompile_papyrus(self, args: dict[str, Any]) -> Any:
        """Script sources (.psc) for scripts that only exist compiled, made with Papyrus Analyzer's decompiler."""
        def stem(name: str) -> str:
            n = str(name).strip()
            return n[:-4] if n.lower().endswith((".pex", ".psc")) else n

        wanted: list[str] = []
        for n in args.get("scripts") or []:
            if stem(n) and stem(n).lower() not in (w.lower() for w in wanted):
                wanted.append(stem(n))
        if not wanted:
            raise ToolError("Give 'scripts': the names of the scripts to decompile (with or without .pex).")

        def facts() -> tuple[str, str, bool, bool, bool, str, str, vfs.VfsInput]:
            ml = self.org.modList()
            name = self._mod_name(str(args["into"]))
            mod = ml.getMod(name)
            special = mod.isSeparator() or mod.isOverwrite() or mod.isForeign() or mod.isBackup()
            downloaded = mod.nexusId() > 0 or bool(mod.installationFile())
            setting = str(self.org.pluginSetting(PLUGIN_NAME, "papyrus_analyzer") or "").strip()
            return (name, mod.absolutePath(), special, downloaded, _flag(ml.state(name), mobase.ModState.ACTIVE), setting,
                    QCoreApplication.applicationDirPath(), self._vfs_input())

        into, folder, special, downloaded, enabled, setting, app_dir, inp = self.invoke(facts, 60)
        if special or into.endswith("_separator"):
            raise ToolError(f"'{into}' is not a mod of your own that MO2 manages (it is a separator, Overwrite, a backup or "
                            "files MO2 doesn't manage, such as the game's own). Give a normal mod as 'into'. "
                            "Nothing was written.")
        if downloaded:
            raise ToolError(f"'{into}' was installed from a download, so it is someone else's mod: decompiled sources "
                            "don't belong in it. Give a mod of your own as 'into'. Nothing was written.")
        with_needed = args.get("with_needed", True) is not False
        own_sources = papyrus.source_folders(folder)
        imports = papyrus.import_folders(own_sources, inp.mods, inp.overwrite, inp.data_dir)
        if with_needed and not any(os.path.isfile(os.path.join(p, papyrus.FLAGS)) for p in imports):
            raise ToolError(f"{papyrus.FLAGS} was not found in any script source folder: the base game's script sources "
                            "are missing, so every vanilla script would look as if it needed decompiling. Unpack the "
                            "Creation Kit's Data\\Scripts.zip first, or give with_needed=false. Nothing was written.")
        index = vfs.build(inp)
        have = papyrus.script_sources(imports)
        replace = bool(args.get("replace"))
        mod_of = {os.path.normcase(os.path.normpath(f)): n for n, f in inp.mods}

        def inside(path: str, root: str) -> bool:
            a, b = os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(root))
            return a == b or a.startswith(b + os.sep)

        def owner_of(path: str) -> str:
            if inside(path, folder):
                return into
            if inside(path, inp.overwrite):
                return "Overwrite"
            for root, name in mod_of.items():
                if inside(path, root):
                    return name
            return "the game's Data folder"

        def came_from(src: vfs.Source) -> str:
            if src.kind == "bsa" and src.archive:
                return f"{os.path.basename(src.archive)} ({owner_of(src.archive)})"
            return {"overwrite": "Overwrite", "data": "the game's Data folder"}.get(src.kind, src.owner)

        def existing(key: str) -> str | None:
            """The path of the script's source file, if it has one in a script source folder."""
            where = have.get(key)
            if where is None:
                return None
            try:
                return next((os.path.join(where, n) for n in os.listdir(where) if n.lower() == key + ".psc"), None)
            except OSError:
                return None

        def blocked(key: str) -> dict[str, str] | None:
            """Why a script that has a source is left alone; None if it has none, or replace may rewrite it:
            only a decompiled file in the target mod is ever rewritten."""
            path = existing(key)
            if path is None:
                return None
            if not (replace and inside(path, folder)):
                return {"source_in": owner_of(path)}
            if not papyrus.is_decompiled(path):
                return {"source_in": into, "kept": "not a decompiled file, so replace leaves it"}
            return None

        already: list[dict[str, str]] = []
        not_found: list[str] = []
        unreadable: list[dict[str, Any]] = []
        rows: dict[str, dict[str, Any]] = {}      # lower-case script name -> what to decompile
        data_of: dict[str, bytes] = {}
        cache: dict[str, dict[str, bsa.BsaEntry]] = {}
        queue: collections.deque[tuple[str, str | None]] = collections.deque((w, None) for w in wanted)
        seen: set[str] = set()
        while queue and len(rows) < DECOMPILE_MAX:
            shown, needed_by = queue.popleft()
            key = shown.lower()
            if key in seen:
                continue
            seen.add(key)
            rel = f"scripts\\{key}.pex"
            sources = index.files.get(rel)
            why = blocked(key)
            if why is not None:
                if needed_by is None:
                    already.append({"script": shown} | why)
                continue
            if not sources:
                if needed_by is None:
                    not_found.append(shown)
                continue
            row: dict[str, Any] = {"script": shown, "from": came_from(sources[0])}
            if needed_by:
                row["needed_by"] = needed_by
            try:
                data = vfs.read(inp, rel, sources[0], cache)
            except (OSError, KeyError, ValueError, struct.error) as e:
                unreadable.append(row | {"error": f"could not be read: {e if str(e) else type(e).__name__}"})
                continue
            script = None
            try:
                script = pex.read(data)
                head = pex.header(data).source.replace("/", "\\").rsplit("\\", 1)[-1]
                if head.lower() == key + ".psc":
                    row["script"] = head[:-4]            # the name as its author spelled it
            except (pex.PexError, struct.error):
                pass                                    # the decompiler will say what is wrong with it
            rows[key], data_of[key] = row, data
            if with_needed and script is not None:
                spelled: dict[str, str] = {}            # the string table has the parent too, as it was written
                for text in script.strings:
                    k = text.lower()
                    if k not in spelled or (spelled[k] == k and text != k):
                        spelled[k] = text
                for k in sorted(spelled):
                    if k and k not in seen and f"scripts\\{k}.pex" in index.files and blocked(k) is None:
                        queue.append((spelled[k], row["script"]))
        left = len({q[0].lower() for q in queue} - seen)
        first = [w.lower() for w in wanted]
        keys = [k for k in first if k in rows] + sorted((k for k in rows if k not in first),
                                                         key=lambda k: rows[k]["script"].lower())
        ordered = [rows[k] for k in keys]

        result: dict[str, Any] = {"into": into}
        if already:
            result["already_have_source"] = already
        if not_found:
            result["not_found"] = not_found
        if left:
            result["truncated"] = (f"Stopped at the limit of {DECOMPILE_MAX} scripts in one call; {left} more needed "
                                   "script(s) were not looked at. Run it again for the rest.")
        if args.get("dry_run"):
            if ordered:
                result["would_decompile"] = ordered
            if unreadable:
                result["failed"] = unreadable
            return result | {"dry_run": True, "note": "Nothing was written."}
        if not ordered:
            if unreadable:
                result["failed"] = unreadable
            return result | {"note": "Nothing to decompile."}

        analyzer = _papyrus_analyzer(setting, app_dir)

        new_dir = own_sources[0] if own_sources else os.path.join(folder, "Source", "Scripts")
        done: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = list(unreadable)
        tail: list[str] = []
        with tempfile.TemporaryDirectory(prefix="mo2mcp_decompile_", ignore_cleanup_errors=True) as tmp:
            in_dir, tmp_out = os.path.join(tmp, "in"), os.path.join(tmp, "out")
            try:
                os.makedirs(in_dir)
                os.makedirs(tmp_out)
                for key, row in rows.items():
                    with open(os.path.join(in_dir, row["script"] + ".pex"), "wb") as f:
                        f.write(data_of[key])
                _, text = self.run_process(papyrus.decompile_command(analyzer, in_dir, tmp_out), tmp, DECOMPILE_TIMEOUT)
            except subprocess.TimeoutExpired:
                raise ToolError(f"Papyrus Analyzer did not finish in {DECOMPILE_TIMEOUT} s. Nothing was written.") from None
            except OSError as e:
                raise ToolError(f"Papyrus Analyzer could not be run: {e.strerror or type(e).__name__}. "
                                "Nothing was written.") from None
            errors = papyrus.read_decompile_output(text)
            for key in keys:
                row = rows[key]
                made = os.path.join(tmp_out, row["script"] + ".psc")
                if not os.path.isfile(made):
                    failed.append(row | {"error": errors.get(key, "the decompiler wrote no file for it")})
                    continue
                old = existing(key)                      # a decompiled file being replaced is rewritten where it lies
                target = old if old is not None and inside(old, folder) else os.path.join(new_dir, row["script"] + ".psc")
                try:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copyfile(made, target)
                    done.append(row)
                except OSError as e:
                    failed.append(row | {"error": f"could not be written: {e.strerror or type(e).__name__}"})
            if not done:
                tail = [ln for ln in text.splitlines() if ln.strip()][-15:]
        log.info(f"decompile_papyrus: {len(done)} of {len(ordered)} script(s) decompiled into '{into}'")
        if done:
            result["decompiled"] = done
        if failed:
            result["failed"] = failed
        if tail:
            result["output"] = tail      # nothing was made: what the program itself said
        result["output_folder"] = new_dir
        if done:
            result["refreshed"] = self._refresh_and_wait()
        result["note"] = ("Decompiled sources are not the original sources: comments and formatting are lost, and each file "
                          "says so in its first lines. They are for compiling against (compile_papyrus finds them when the "
                          "mod is enabled) and for reading. Don't share another author's decompiled scripts without "
                          "their permission.")
        if not enabled:
            result["note"] += (f" '{into}' is disabled: enable it, or compile_papyrus won't find these sources when it "
                               "compiles scripts of another mod.")
        return result

    def lint_papyrus(self, args: dict[str, Any]) -> Any:
        """Likely mistakes in a mod's script sources, found by Papyrus Analyzer's linter. Reads only."""
        def facts() -> tuple[str, str, str, str, vfs.VfsInput]:
            name = self._mod_name(str(args["mod"]))
            mod = self.org.modList().getMod(name)
            setting = str(self.org.pluginSetting(PLUGIN_NAME, "papyrus_analyzer") or "").strip()
            return name, mod.absolutePath(), setting, QCoreApplication.applicationDirPath(), self._vfs_input()

        mod, folder, setting, app_dir, inp = self.invoke(facts, 60)
        analyzer = _papyrus_analyzer(setting, app_dir)
        everything = papyrus.all_sources(folder)
        if not everything:
            raise ToolError(f"'{mod}' has no script sources (.psc in Source\\Scripts or Scripts\\Source).")
        wanted = [str(n) for n in args.get("scripts") or []]
        if wanted:
            sources = []
            for name in wanted:
                path = papyrus.find_source(folder, name)
                if path is None:
                    have = ", ".join(os.path.basename(p)[:-4] for p in everything[:20])
                    raise ToolError(f"No source for '{name}' in '{mod}'. Sources there: {have}.")
                if path not in sources:
                    sources.append(path)
        else:
            sources = everything
        left_out = 0
        if not args.get("include_decompiled") and not wanted:   # a named script is checked whatever it is
            kept = [p for p in sources if not papyrus.is_decompiled(p)]
            left_out, sources = len(sources) - len(kept), kept
        own = papyrus.source_folders(folder)
        imports = papyrus.import_folders([], inp.mods, inp.overwrite, inp.data_dir)
        imports = [p for p in imports if os.path.normcase(os.path.normpath(p)) not in
                   {os.path.normcase(os.path.normpath(o)) for o in own}]
        flags = next((os.path.join(p, papyrus.FLAGS) for p in own + imports
                      if os.path.isfile(os.path.join(p, papyrus.FLAGS))), None)
        result: dict[str, Any] = {"mod": mod, "scripts_checked": len(sources)}
        if left_out:
            result["decompiled_left_out"] = left_out
        if not sources:
            return result | {"errors": 0, "warnings": 0, "findings": [],
                             "note": "Every source in this mod is a decompiled file; give include_decompiled=true to check them."}
        try:
            cmd = papyrus.lint_command(analyzer, sources if wanted else own, bool(args.get("pedantic")))
        except ValueError as e:
            raise ToolError(str(e)) from None
        with tempfile.TemporaryDirectory(prefix="mo2mcp_lint_", ignore_cleanup_errors=True) as tmp:
            try:
                with open(os.path.join(tmp, "papyrus.toml"), "w", encoding="utf-8") as f:
                    f.write(papyrus.lint_manifest(own, imports, flags))
            except OSError as e:
                raise ToolError(f"The linter's temporary papyrus.toml could not be written: "
                                f"{e.strerror or type(e).__name__}.") from None
            try:
                _, text = self.run_process(cmd, tmp, LINT_TIMEOUT)
            except subprocess.TimeoutExpired:
                raise ToolError(f"Papyrus Analyzer did not finish in {LINT_TIMEOUT} s.") from None
            except OSError as e:
                raise ToolError(f"Papyrus Analyzer could not be run: {e.strerror or type(e).__name__}.") from None
        found, notes, checked = papyrus.read_lint_output(text)

        def stem_of(path: str) -> str:
            return path.replace("/", "\\").rsplit("\\", 1)[-1].lower()

        # Matched by file name, not by the whole path: the linter may spell a path its own way (\\?\ prefix, case).
        asked = {stem_of(p): os.path.basename(p)[:-4] for p in sources}   # file name -> the script's name
        expected_extra = {stem_of(p) for p in everything} - set(asked)   # the mod's other sources: left out on purpose
        mine = [f for f in found if stem_of(f.file) in asked]
        strays = [f for f in found if stem_of(f.file) not in asked and stem_of(f.file) not in expected_extra]
        given = args.get("max_findings")
        limit = 200 if given is None else max(1, int(given))
        result |= {"errors": sum(f.level == "error" for f in mine), "warnings": sum(f.level == "warning" for f in mine),
                   "by_lint": dict(collections.Counter(f.lint for f in mine).most_common()),
                   "findings": [{"script": asked[stem_of(f.file)], "line": f.line,
                                 "column": f.column, "level": f.level, "lint": f.lint, "message": f.message}
                                for f in mine[:limit]]}
        if len(mine) > limit:
            result["findings_not_shown"] = len(mine) - limit
        if strays:
            result["findings_in_other_files"] = len(strays)
        if notes:
            result["notes"] = notes[:10]
            if len(notes) > 10:
                result["notes_not_shown"] = len(notes) - 10
        remarks = []
        if checked is None:
            remarks.append("The linter didn't print its summary line: it may not have run properly; see notes.")
        elif checked < len(sources):
            remarks.append(f"The linter says it checked {checked} script(s), fewer than the {len(sources)} asked for: "
                           "some may not have been read; see notes.")
        if strays:
            remarks.append(f"{len(strays)} finding(s) were in files that are not this mod's scripts and are not listed.")
        if flags is None:
            remarks.append(f"{papyrus.FLAGS} was not found in any script source folder (the base game's sources are "
                           "missing), so the linter knew fewer scripts and may have missed or misjudged things.")
        if not mine and not strays and checked:
            remarks.append("No findings. The linter looks for likely mistakes; it doesn't replace compiling.")
        if remarks:
            result["note"] = " ".join(remarks)
        return result

    def _ck_output_places(self) -> list[tuple[str, str]]:
        """(name, folder) of where the Creation Kit's files land: the mod set as "create files in mod instead of
        overwrite" for the Creation Kit executable in this profile (if any), then Overwrite."""
        def collect() -> list[tuple[str, str]]:
            titles = [str(e["title"]) for e in self.list_executables({})
                      if os.path.basename(str(e["binary"])).lower() == "creationkit.exe"]
            settings = QSettings(os.path.join(self.org.profilePath(), "settings.ini"), QSettings.Format.IniFormat)
            out: list[tuple[str, str]] = []
            for title in titles:
                target = str(settings.value(f"custom_overwrites/{title}", "") or "")
                mod = self.org.modList().getMod(target) if target else None
                if mod is not None and (target, mod.absolutePath()) not in out:
                    out.append((target, mod.absolutePath()))
            return out + [("Overwrite", self.org.overwritePath())]

        return self.invoke(collect, 30)

    def ck_changes(self, args: dict[str, Any]) -> Any:
        limit = max(1, int(args.get("examples") or 10))
        if args.get("minutes") is not None:
            since = time.time() - max(1.0, float(args["minutes"])) * 60
            since_from = f"the last {args['minutes']} minutes"
        else:
            startup = os.path.join(self._creation_kit_folder(), toollogs.CK_STARTUP_LOG)
            try:
                with open(startup, encoding="utf-8", errors="replace") as f:
                    found = cksession.started(f.read().splitlines())
            except OSError:
                found = None
            if found is None:
                raise ToolError("When the Creation Kit last started is unknown (no start-up log of Creation Kit Platform "
                                "Extended). Give 'minutes': how far back to look.")
            since, since_from = found, "the Creation Kit's last start (CKPE's start-up log)"
        places = self._ck_output_places()
        sources, _, _ = self._plugin_sources()
        result: dict[str, Any] = {"since": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(since)), "since_from": since_from,
                                  "places": [], "plugins": []}
        for name, folder in places:
            files = cksession.written_since(folder, since)
            by_kind: dict[str, list[str]] = {}
            for rel, _, _ in files:
                by_kind.setdefault(cksession.kind(rel), []).append(rel)
            row: dict[str, Any] = {"place": name, "files_written": len(files),
                                   "by_kind": {k: len(v) for k, v in sorted(by_kind.items())}}
            if files:
                row["examples"] = {k: v[:limit] for k, v in sorted(by_kind.items())}
            result["places"].append(row)
            for rel in by_kind.get("plugin", []):
                path = os.path.join(folder, rel)
                others = [s for s in sources if s.name.lower() != rel.lower()]
                try:
                    rep = cksession.read_plugin(path, others, limit)
                except (OSError, ValueError) as e:
                    result["plugins"].append({"plugin": rel, "place": name, "error": str(e)})
                    continue
                entry: dict[str, Any] = {"plugin": rep.plugin, "place": name, "masters": rep.masters,
                                         "new_records": dict(sorted(rep.new.items())),
                                         "changed_records": dict(sorted(rep.changed.items()))}
                if rep.changed_examples:
                    entry["changed_examples"] = [{"record": r, "fields": f} for r, f in rep.changed_examples]
                for key, items in (("identical_to_master", rep.identical), ("deleted", rep.deleted)):
                    if items:
                        entry[key] = {"count": len(items), "records": items[:limit]}
                if rep.missing_masters:
                    entry["masters_not_active"] = rep.missing_masters
                if rep.unchecked:
                    entry["overrides_not_checked"] = rep.unchecked
                if rep.text_unchecked:
                    entry["text_not_compared"] = rep.text_unchecked
                if rep.parents:
                    entry["unchanged_parents_of_changed_records"] = rep.parents
                if rep.damaged:
                    entry["damaged_records"] = rep.damaged
                todo = []
                if rep.identical or rep.deleted:
                    todo.append(f"{len(rep.identical)} identical-to-master and {len(rep.deleted)} deleted record(s): "
                                "run xEdit's Quick Auto Clean on it")
                if rep.changed:
                    todo.append("check that the changed records are the ones that were meant to change")
                entry["verdict"] = "; ".join(todo) if todo else "only new records: nothing was overridden"
                result["plugins"].append(entry)
        if not any(p["files_written"] for p in result["places"]):
            result["summary"] = "Nothing was written since then."
        result["note"] = ("Files the Creation Kit wrote since it last started (or in the last 'minutes'), in its output mod "
                          "and Overwrite, by kind. For each plugin among them: records it adds, records it changes (with "
                          "the fields that differ from the plugin it overrides), records identical to the one they "
                          "override (the Creation Kit copies records it merely touched; they can undo other mods' "
                          "changes) and deleted records (a crash risk). Not counted as identical: an unchanged cell, worldspace "
                          "or topic that holds changed records of the plugin, and records whose only possible "
                          "difference is a name or text kept in a localized master's strings files "
                          "(text_not_compared: look at those in xEdit). On Bethesda's own files this finds a few "
                          "records more than xEdit removes; Quick Auto Clean decides. Other programs' files written "
                          "to the same places in that time are listed too. Reads only.")
        return result

    def check_facegen(self, args: dict[str, Any]) -> Any:
        focus = self._plugin_names_lower(args.get("plugins"))
        include_official = bool(args.get("include_official"))
        max_groups = max(1, int(args.get("max_groups") or 20))
        n_examples = max(1, int(args.get("examples") or 5))
        sources, origin, unreadable = self._plugin_sources()
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        generated = {name for name, folder in inp.mods if outputs.detect_kind(folder)}  # e.g. PGPatcher re-saves heads
        npcs, _ = facegen.read(sources)
        counts = collections.Counter()
        none: dict[str, list[str]] = {}
        groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
        no_plugin: collections.Counter[str] = collections.Counter()
        for npc in npcs:
            if focus and not any(sources[i].name.lower() in focus for i in npc.chain):
                continue
            counts["npcs"] += 1
            if not npc.needs:
                continue
            counts["need_facegen"] += 1
            nif, dds = facegen.paths(npc.master, npc.object_id)
            found = [s for s in index.files.get(nif, []) if s.owner not in generated]
            winner = sources[npc.chain[-1]]
            if not found:
                counts["no_facegen"] += 1
                if include_official or focus or not sources[npc.chain[0]].official:
                    none.setdefault(winner.name, []).append(npc.label)
                continue
            if dds not in index.files:
                counts["tint_missing"] += 1
            src = found[0]
            shown = os.path.basename(src.archive) if src.archive else src.owner
            built = facegen.provider_plugin(npc, src.kind, src.owner, sources, origin)
            if built is None:
                counts["facegen_without_plugin"] += 1
                no_plugin[shown] += 1
                continue
            verdict, fields = facegen.judge(npc, built, sources)
            counts[{"match": "match", "head": "head_mismatch", "look": "old_look"}[verdict]] += 1
            if verdict != "match":
                key = (verdict, shown, sources[built].name, sources[npc.looks_by].name)
                groups.setdefault(key, []).append({"npc": npc.label, "differs": fields})

        def rows(verdict: str) -> list[dict[str, Any]]:
            picked = sorted(((k, v) for k, v in groups.items() if k[0] == verdict), key=lambda x: (-len(x[1]), x[0]))
            return [{"facegen_from": k[1], "built_for": k[2], "look_changed_by": k[3], "npcs": len(v),
                     "examples": v[:n_examples]} for k, v in picked[:max_groups]]

        result: dict[str, Any] = {"plugins_read": len(sources), **{k: counts[k] for k in (
            "npcs", "need_facegen", "match", "head_mismatch", "old_look", "no_facegen", "tint_missing",
            "facegen_without_plugin")}}
        result["head_mismatches"] = rows("head")
        result["old_looks"] = rows("look")
        if none:
            result["no_facegen_by_winning_plugin"] = [
                {"plugin": p, "mod": origin.get(p), "npcs": len(v), "examples": v[:n_examples]}
                for p, v in sorted(none.items(), key=lambda x: (-len(x[1]), x[0]))[:max_groups]]
        if no_plugin:
            result["facegen_without_plugin_by_provider"] = dict(no_plugin.most_common(max_groups))
        if unreadable:
            result["unreadable"] = unreadable
        result["note"] = ("FaceGen = an NPC's pre-built head (mesh and tint), made by the Creation Kit from ONE plugin's "
                          "version of the NPC. head_mismatch: the head was built for other head parts, race or sex than "
                          "the winning record has - a dark face in game; fix by letting the head's plugin win those "
                          "fields (a patch), or by exporting new FaceGen for the winning record in the Creation Kit "
                          "(select the NPCs, Ctrl+F4). old_look: only tints, morphs, hair colour or face texture "
                          "differ - no dark face, the game shows the head's older look. no_facegen: the game builds "
                          "the head itself (slower, and Bethesda's dummy NPCs have none on purpose). "
                          "facegen_without_plugin: the head comes from a mod with no plugin for that NPC (a head "
                          "replacer): it can't be judged. built_for: the provider's last plugin holding the NPC. "
                          "Heads re-saved by generated output (PGPatcher) are skipped. Reads only.")
        return result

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

    def record_conflicts(self, args: dict[str, Any]) -> Any:
        focus = self._plugin_names_lower(args.get("plugins"))
        ignore = self._plugin_names_lower(args.get("ignore"))
        sigs = {str(x).strip() for x in args.get("signatures") or []} or None
        reverted_only = bool(args.get("reverted_only"))
        max_groups = int(args.get("max_groups") or 30)
        n_examples = int(args.get("examples") or 3)

        sources, origin, unreadable = self._plugin_sources(ignore)
        losses, stats, scan = records.find_losses(sources, focus or None, sigs, bool(args.get("include_official")))
        if reverted_only:
            losses = [x for x in losses if x.reverted]
        groups: dict[tuple[int, int], dict[str, Any]] = {}
        for loss in losses:
            g = groups.setdefault((loss.loser, loss.winner), {
                "loser": sources[loss.loser].name, "loser_mod": origin.get(sources[loss.loser].name),
                "winner": sources[loss.winner].name, "winner_mod": origin.get(sources[loss.winner].name),
                "records": 0, "reverted": 0, "overwritten_only": 0, "types": collections.Counter(), "examples": []})
            g["records"] += 1
            g["reverted" if loss.reverted else "overwritten_only"] += 1
            g["types"][loss.sig] += 1
            g["examples"].append(loss)
        rows = sorted(groups.values(), key=lambda g: (-g["reverted"], -g["records"], g["loser"], g["winner"]))
        for g in rows:
            ex = sorted(g["examples"], key=lambda x: (not x.reverted, x.sig, x.edid))[:n_examples]
            g["examples"] = [{"record": records.record_label(x, scan), "reverted": x.reverted,
                              "overwritten": x.overwritten} for x in ex]
            g["types"] = dict(g["types"].most_common())
        result: dict[str, Any] = {
            "plugins_compared": len(sources),
            "records_compared": stats["records_compared"],
            "records_with_lost_changes": len({x.key for x in losses}),
            "pairs": len(rows),
            "groups": rows[:max_groups],
        }
        if len(rows) > max_groups:
            result["more_groups"] = len(rows) - max_groups
        if unreadable:
            result["unreadable"] = unreadable
        result["note"] = ("Each group is a plugin whose changes (loser) are not kept by the plugin that wins those records in "
                          "game (winner). 'reverted': the winner carries the master's original value, so the loser's change "
                          "is undone - usually a missing patch. 'overwritten': the winner has its own value, which is often "
                          "intended. Fields are subrecord types (e.g. DESC, PKID, VMAD); open the records in xEdit to see "
                          "them. Reads files only; nothing is changed and no patch is made.")
        return result

    def _plugin_names_lower(self, names: Any) -> set[str]:
        """Exact plugin names, lower case (GUI thread: for worker-thread tools)."""
        wanted = list(names or [])
        return self.invoke(lambda: {self._plugin_name(n).lower() for n in wanted}, 60) if wanted else set()

    SCRIPT_NAME = "Step - Apply Patch Plan.pas"
    SCRIPT_MARK = "{ mo2-mcp: Step - Apply Patch Plan"

    def _xedit_scripts(self) -> str:
        """xEdit's Edit Scripts folder, from the xEdit executable configured in MO2."""
        s = QSettings(self._ini_path(), QSettings.Format.IniFormat)
        exes = []
        for i in range(s.beginReadArray("customExecutables")):
            s.setArrayIndex(i)
            exes.append((str(s.value("title", "")), str(s.value("binary", ""))))
        s.endArray()
        folders = toollogs.tool_folders(exes, "xedit")
        for folder in folders:
            scripts_dir = os.path.join(folder, "Edit Scripts")
            if os.path.isdir(scripts_dir):
                return scripts_dir
        if not folders:
            raise ToolError("No xEdit executable is configured in MO2, so its Edit Scripts folder is unknown.")
        raise ToolError(f"xEdit's Edit Scripts folder was not found in {', '.join(folders)}.")

    def build_patch(self, args: dict[str, Any]) -> Any:
        name = str(args.get("name") or "").strip()
        if name.lower().endswith(".esp"):
            name = name[:-4]
        reserved = re.fullmatch(r"(?i)last|con|prn|aux|nul|com\d|lpt\d", name) or re.search(r"(?i)\.es[ml]$", name)
        if reserved or not re.fullmatch(r"[A-Za-z0-9 _.&()'-]{1,80}", name) or ".." in name or not name.strip(". "):
            raise ToolError("Give 'name': the patch file name (letters, digits, spaces and _ . & ( ) ' -; an .esp, not "
                            "'last' or a Windows device name), e.g. 'Step - NPC Patch'.")
        scripts_dir = self.invoke(self._xedit_scripts, 30)
        plans_dir = os.path.join(scripts_dir, "mo2-mcp")
        plan_path = os.path.join(plans_dir, name + ".txt")
        if args.get("verify"):
            if not os.path.isfile(plan_path):
                raise ToolError(f"No plan named '{name}' in {plans_dir}.")
            with open(plan_path, encoding="utf-8-sig") as f:
                try:
                    patch, recs = patches.read_plan(f.read())
                except ValueError as e:
                    raise ToolError(str(e)) from e
            sources, _, unreadable = self._plugin_sources()
            checked, problems = patches.verify(patch, recs, sources)
            out: dict[str, Any] = {"patch": patch, "plan_file": plan_path, "records_in_plan": len(recs),
                                   "records_checked": checked, "ok": not problems,
                                   "problems": [{k: v for k, v in vars(c).items() if v} for c in problems[:100]]}
            if len(problems) > 100:
                out["problems_more"] = len(problems) - 100
            if unreadable:
                out["unreadable"] = unreadable
            return out
        winners = self._plugin_names_lower(args.get("winners"))
        if not winners:
            raise ToolError("Give 'winners': the winning plugins whose records should be patched (never generated ones).")
        focus = self._plugin_names_lower(args.get("plugins"))
        ignore = self._plugin_names_lower(args.get("ignore"))
        sigs = {str(x).strip() for x in args.get("signatures") or []} or None
        sources, origin, unreadable = self._plugin_sources(ignore)
        losses, stats, scan = records.find_losses(sources, focus or None, sigs, bool(args.get("include_official")))
        mod_of = {p.lower(): m.lower() for p, m in origin.items()}
        facegen = self._facegen_owners(losses, sources, scan, winners, mod_of)
        recs, skipped = patches.plan(losses, sources, scan, winners, facegen, mod_of)
        if not recs:
            raise ToolError(f"Nothing to patch: no reverted changes in records won by {', '.join(sorted(winners))}"
                            + (f" that can be patched ({len(skipped)} fields skipped)." if skipped else "."))
        if os.path.exists(plan_path) and not args.get("overwrite"):
            raise ToolError(f"A plan named '{name}' already exists. Use another name, or overwrite: true.")
        script_path = os.path.join(scripts_dir, self.SCRIPT_NAME)
        if os.path.exists(script_path):
            with open(script_path, encoding="utf-8", errors="replace") as f:
                if not f.readline().startswith(self.SCRIPT_MARK):
                    raise ToolError(f"{script_path} exists and wasn't written by mo2-mcp; rename or remove it first.")
        patch = name + ".esp"
        text = patches.plan_text(patch, recs)
        os.makedirs(plans_dir, exist_ok=True)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apply_patch_plan.pas"), encoding="utf-8") as f:
            script = f.read()
        with open(script_path, "w", encoding="utf-8", newline="\r\n") as f:
            f.write(script)
        # with a byte order mark: without one xEdit's script engine may read the file as ANSI or UTF-16
        with open(plan_path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(text)
        with open(os.path.join(plans_dir, "last.txt"), "w", encoding="utf-8-sig", newline="") as f:
            f.write(name + "\r\n")
        log.info(f"build_patch wrote {plan_path} ({len(recs)} records)")
        by_winner = collections.Counter(r.winner for r in recs)
        out = {"patch": patch, "plan_file": plan_path, "script_file": script_path, "records": len(recs),
               "fields": sum(len(r.parts) for r in recs), "by_winner": dict(by_winner.most_common()),
               "records_compared": stats["records_compared"],
               "skipped": [vars(x) for x in skipped[:50]], "examples": text.splitlines()[1:11],
               "next_steps": (f"Run xEdit through MO2 with all plugins, right-click a plugin > Apply Script > "
                              f"'Step - Apply Patch Plan', enter '{name}', check the records, close xEdit and save. "
                              f"Then run build_patch with name '{name}' and verify: true.")}
        if len(skipped) > 50:
            out["skipped_more"] = len(skipped) - 50
        kept = [k for r in recs for k in r.kept]
        if kept:
            out["kept"] = [vars(k) for k in kept[:50]]
            if len(kept) > 50:
                out["kept_more"] = len(kept) - 50
        if unreadable:
            out["unreadable"] = unreadable
        return out

    def _facegen_owners(self, losses: list[records.Loss], sources: list[records.Source], scan: records.Scanner,
                        winners: set[str], mod_of: dict[str, str]) -> dict[tuple[str, int], set[str]]:
        """For NPCs whose face data the winner reverted: the owner and mod (lower case) of the FaceGen mesh in use."""
        wanted = {(scan.owner_names[x.key >> 24], x.key & 0xFFFFFF) for x in losses
                  if x.sig == "NPC_" and sources[x.winner].name.lower() in winners and patches.FACE.intersection(x.reverted)}
        if not wanted:
            return {}
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        generated = {name.lower() for name, folder in inp.mods if outputs.detect_kind(folder)}
        out: dict[tuple[str, int], set[str]] = {}
        for master, object_id in wanted:
            path = f"meshes\\actors\\character\\facegendata\\facegeom\\{master}\\{object_id:08x}.nif"
            out[(master, object_id)] = patches.facegen_in_use([s.owner for s in index.files.get(path, [])], generated, mod_of)
        return out

    def missing_assets(self, args: dict[str, Any]) -> Any:
        focus = self._plugin_names_lower(args.get("plugins"))
        include_official = bool(args.get("include_official"))
        max_groups = max(1, int(args.get("max_groups") or 30))
        n_examples = max(1, int(args.get("examples") or 5))
        sources, origin, unreadable = self._plugin_sources()
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        asks, official, damaged = assets.wanted_assets(sources)
        meshes = {a.path for a in asks if a.path.endswith(".nif") and not assets.allowed(a.path)
                  and (not focus or sources[a.plugin].name.lower() in focus)}
        unreadable += [{"plugin": name, "error": f"{n} record(s) could not be read (damaged data); the rest was checked."}
                       for name, n in damaged.items()]
        asks = [a for a in asks if (include_official or not sources[a.plugin].official)
                and (not focus or sources[a.plugin].name.lower() in focus)]
        found, vanilla = assets.missing(asks, official, index.files.__contains__,
                                        {i for i, x in enumerate(sources) if x.official} if include_official else None)
        groups: dict[int, dict[str, Any]] = {}
        for a in found:
            g = groups.setdefault(a.plugin, {"plugin": sources[a.plugin].name, "mod": origin.get(sources[a.plugin].name),
                                             "missing": 0, "files": set(), "types": collections.Counter(), "examples": []})
            g["missing"] += 1
            g["files"].add(a.path)
            g["types"][a.sig] += 1
            if len(g["examples"]) < n_examples:
                label = f"{a.sig} {a.edid} [{a.ref}]" if a.edid else f"{a.sig} [{a.ref}]"
                g["examples"].append({"path": a.path, "field": a.field, "record": label})
        rows = sorted(groups.values(), key=lambda g: (-g["missing"], g["plugin"]))
        for g in rows:
            g["types"] = dict(g["types"].most_common())
            g["files"] = len(g["files"])
        result: dict[str, Any] = {
            "plugins_checked": len(sources),
            "records_checked": len({(a.plugin, a.ref) for a in asks}),
            "paths_checked": len(asks),
            "missing": len(found),
            "vanilla_missing": vanilla,
            "groups": rows[:max_groups],
        }
        if len(rows) > max_groups:
            result["more_groups"] = len(rows) - max_groups
        if unreadable:
            result["unreadable"] = unreadable
        if index.unreadable:
            result["archives_unreadable"] = [{"archive": os.path.basename(u["archive"]), "owner": u["owner"], "error": u["error"]}
                                             for u in index.unreadable]
        if args.get("nif_textures", True):
            cache: dict[str, dict[str, Any]] = {}
            # the base game's archives, and those of Bethesda's plugins (Creation Club)
            game = {n.lower() for n in vfs.game_archives(inp.game_ini)} | {p.lower() for p in inp.plugins if OFFICIAL.match(p)}

            def read_nif(p: str, src: vfs.Source) -> bytes:
                return vfs.read(inp, p, src, cache)

            textures, bad_nifs = assets.nif_textures(meshes, index, read_nif, game, include_official)
            ngroups: dict[str, dict[str, Any]] = {}
            n_missing = n_vanilla = 0
            for mesh_path, (owner, slots) in textures.items():
                base: set[str] | None = None
                for slot, tex in slots:
                    if tex in index.files or assets.allowed(tex):
                        continue
                    if base is None:
                        base = assets.base_copy_textures(mesh_path, index, read_nif, game)
                    if tex in base:
                        n_vanilla += 1  # inherited from the base game's own mesh
                        continue
                    n_missing += 1
                    g = ngroups.setdefault(owner, {"mod": owner, "nifs": set(), "missing": 0, "files": set(), "examples": []})
                    g["nifs"].add(mesh_path)
                    g["missing"] += 1
                    g["files"].add(tex)
                    if len(g["examples"]) < n_examples:
                        g["examples"].append({"nif": mesh_path, "slot": slot, "path": tex})
            nrows = sorted(ngroups.values(), key=lambda g: (-g["missing"], g["mod"]))
            for g in nrows:
                g["nifs"], g["files"] = len(g["nifs"]), len(g["files"])
            section: dict[str, Any] = {"nifs_read": len(textures), "missing": n_missing, "vanilla_missing": n_vanilla,
                                       "groups": nrows[:max_groups]}
            if len(nrows) > max_groups:
                section["more_groups"] = len(nrows) - max_groups
            if bad_nifs:
                section["unreadable_nifs"] = bad_nifs
            result["nif_textures"] = section
        result["note"] = ("Meshes and textures that the winning version of a record asks for and that no loose file or BSA "
                          "provides, grouped by the plugin that wins the record ('missing': record fields, 'files': different files). vanilla_missing: missing paths Bethesda's own "
                          "plugins ask for too (counted, not listed). nif_textures: textures named inside the winning copy of each mesh "
                          "those records use, grouped by the mod that ships the mesh (meshes from the game's own archives "
                          "are skipped unless include_official). Look a record "
                          "up in xEdit by its FormID, or in game with DevBench. Reads files only.")
        return result

    def check_outputs(self, args: dict[str, Any]) -> Any:
        names = args.get("names")
        max_mods = max(1, int(args.get("max_mods", 15)))

        def collect() -> tuple[list[tuple[str, str, bool]], list[str] | None, list[str], str]:
            ml = self.org.modList()
            pl = self.org.pluginList()
            mods = []
            for name in self._mods_in_order():
                mod = ml.getMod(name)
                if not mod.isSeparator():
                    mods.append((name, mod.absolutePath(), _flag(ml.state(name), mobase.ModState.ACTIVE)))
            chosen = [self._mod_name(n) for n in names] if names else None
            enabled = sorted((p for p in pl.pluginNames() if pl.state(p) == mobase.PluginState.ACTIVE), key=pl.priority)
            return mods, chosen, enabled, self.org.profilePath()

        mods, chosen, enabled_plugins, profile_dir = self.invoke(collect, 60)
        kinds = {n: outputs.detect_kind(path) for n, path, _ in mods if "output" in n.lower()}
        if chosen is not None:
            kinds |= {n: outputs.detect_kind(path) for n, path, _ in mods if n in chosen}
        targets = chosen if chosen is not None else [n for n in kinds]

        def fmt(t: float) -> str:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))

        made: dict[str, tuple[str, float]] = {}  # output mod -> (kind, when it was made)
        report: list[tuple[int, dict[str, Any]]] = []
        not_checked: list[dict[str, str]] = []
        paths = {n: (p, on) for n, p, on in mods}
        for name in targets:
            kind = kinds.get(name)
            t = outputs.made_time(paths[name][0])
            if kind is None or t is None:
                not_checked.append({"mod": name, "why": "empty" if t is None else
                                    "not recognized as Pandora, PGPatcher, xLODGen, TexGen or DynDOLOD output"})
                continue
            made[name] = (kind, t)

        # One pass over every enabled mod, keeping only files newer than the oldest output.
        oldest = min((t for _, t in made.values()), default=None)
        newer: dict[str, list[tuple[str, float]]] = {}
        if oldest is not None:
            for name, path, on in mods:
                if on:
                    files = outputs.changed_files(path, oldest + outputs.GRACE)
                    if files:
                        newer[name] = files

        plugin_cache: dict[str, bool] = {}

        def plugin_matters(path: str) -> bool:
            if path not in plugin_cache:
                plugin_cache[path] = outputs.plugin_matters(path)
            return plugin_cache[path]

        plugin_set = {p.lower() for p in enabled_plugins}
        position = {p.lower(): i for i, p in enumerate(enabled_plugins)}
        profile_times = {}
        for fname in ("modlist.txt", "plugins.txt", "loadorder.txt"):
            fpath = os.path.join(profile_dir, fname)
            if os.path.isfile(fpath):
                profile_times[fname] = os.path.getmtime(fpath)

        for name, (kind, since) in made.items():
            folder, enabled = paths[name]
            row: dict[str, Any] = {"mod": name, "made_by": outputs.LABEL[kind], "made": fmt(since),
                                   "watches": outputs.WATCHES[kind]}
            reasons: list[str] = []
            hints: list[str] = []
            if not enabled:
                row["mod_enabled"] = False
            changed = []
            for other, files in newer.items():
                other_kind = kinds.get(other)
                if other == name or (other_kind is not None and outputs.STAGE[other_kind] >= outputs.STAGE[kind]):
                    continue
                hits = sorted(((f, t) for f, t in files if t > since + outputs.GRACE and outputs.relevant(kind, f)
                               and not (kind in outputs.LOD_KINDS and "/" not in f
                                        and not plugin_matters(os.path.join(paths[other][0], f)))),
                              key=lambda x: -x[1])
                if hits:
                    changed.append({"mod": other, "files": len(hits), "newest": fmt(hits[0][1]),
                                    "examples": [f for f, _ in hits[:3]]})
            changed.sort(key=lambda c: c["newest"], reverse=True)
            if changed:
                reasons.append(f"{len(changed)} enabled mod(s) have relevant files newer than the output")
                row["changed_mods"] = changed[:max_mods]
                if len(changed) > max_mods:
                    row["more_changed_mods"] = len(changed) - max_mods

            watch_files = ["modlist.txt"] + (["plugins.txt", "loadorder.txt"] if kind != "pandora" else [])
            saved = [f for f in watch_files if profile_times.get(f, 0) > since + outputs.GRACE]
            if saved:
                row["profile_saved_after"] = saved
                hints.append("the profile's " + " and ".join(saved) + (" were" if len(saved) > 1 else " was")
                             + " saved after it (mods or plugins may have been enabled, disabled or moved; "
                             "MO2 does not record what)")

            # Plugins in the output: masters that are not enabled any more stop the game from loading.
            for entry in sorted(os.listdir(folder)):
                if not entry.lower().endswith(outputs.PLUGIN_EXT):
                    continue
                try:
                    info = read_plugin(os.path.join(folder, entry))
                except (OSError, ValueError, struct.error) as e:
                    row.setdefault("plugins", []).append({"plugin": entry, "error": str(e)})
                    continue
                prow: dict[str, Any] = {"plugin": entry}
                missing = [m for m in info.masters if m.lower() not in plugin_set]
                if missing:
                    prow["missing_masters"] = missing
                    reasons.append(f"{entry} needs master(s) that are not enabled: {', '.join(missing)}")
                if entry.lower() in position:
                    after = enabled_plugins[position[entry.lower()] + 1:]
                    if after and entry.lower() == "dyndolod.esp":  # it should load after what it covers
                        prow["plugins_loading_after"] = after
                else:
                    prow["enabled"] = False
                if len(prow) > 1:  # only plugins with something to say
                    row.setdefault("plugins", []).append(prow)

            if kind == "pandora":
                last = outputs.pandora_last_run(folder)
                installed: dict[str, tuple[str, str]] = {}
                for other, path, on in mods:
                    if on and other != name:
                        for code, title in outputs.behavior_patches(path).items():
                            installed[code] = (title, other)
                if last is not None:
                    gone = [c for c in last if c not in installed]
                    new = [{"patch": installed[c][0], "mod": installed[c][1]} for c in sorted(installed) if c not in last]
                    row["patches_in_last_run"] = [installed[c][0] if c in installed else c for c in last]
                    if gone:
                        row["patches_gone"] = gone
                        reasons.append("patches used in the last run are no longer in an enabled mod: " + ", ".join(gone))
                    if new:
                        row["patches_not_in_last_run"] = new
                        hints.append("some installed patches were not ticked in the last run (fine if you left them off "
                                     "on purpose)")

            if reasons:
                row["verdict"] = "out of date: rerun " + outputs.LABEL[kind].split(" ")[0]
            elif hints:
                row["verdict"] = "no newer files found (see hints)"
            else:
                row["verdict"] = "up to date"
            if reasons:
                row["reasons"] = reasons
            if hints:
                row["hints"] = hints
            report.append((outputs.STAGE[kind], row))

        report.sort(key=lambda x: x[0])
        result: dict[str, Any] = {"outputs": [row for _, row in report]}
        if not_checked:
            result["not_checked"] = not_checked
        result["note"] = ("Compares file times only: a newer file means 'look again', not that the output is wrong. "
                          "Disabled mods are ignored. It never reruns anything.")
        return result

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

    def list_runs(self, args: dict[str, Any]) -> Any:
        return [r.describe() for r in self.runs.all()] or "Nothing has been started through this plugin yet."

    @staticmethod
    def _creation_kit_log(folder: str, extra: list[str]) -> str:
        """The Creation Kit log to show, with what stands out added to extra (CKPE writes the logs)."""
        session_log, startup_log = toollogs.ck_log_paths(folder)

        def text(p: str | None) -> list[str] | None:  # None: no such file, or the Creation Kit has it locked
            try:
                with open(p or "", encoding="utf-8", errors="replace") as f:
                    return f.read().splitlines()
            except OSError:
                return None

        session, startup = text(session_log), text(startup_log)
        if session is None and startup is None:
            raise ToolError(f"No Creation Kit log found in {folder}. CKPE (Creation Kit Platform Extended) writes "
                            "them; without it the Creation Kit keeps no log.")
        extra += toollogs.ck_summary(session or [], startup or [])
        if session is None and session_log and os.path.isfile(session_log):
            extra.append(f"# {os.path.basename(session_log)} can't be read while the Creation Kit is running (it "
                         "keeps the file locked); showing CKPE's start-up log. Close the Creation Kit for the full log.")
        elif session is None:
            extra.append("# CKPE writes no log-window file (sOutputFile is 'none' or the file is missing); "
                         "showing its start-up log.")
        return session_log if session is not None and session_log else startup_log

    def read_log(self, args: dict[str, Any]) -> Any:
        which = args.get("log", "mo")
        base, docs, mod_paths = self.invoke(lambda: (
            self.org.basePath(), self.org.managedGame().documentsDirectory().absolutePath(),
            [(n, self.org.modList().getMod(n).absolutePath()) for n in self._mods_in_order()
             if _flag(self.org.modList().state(n), mobase.ModState.ACTIVE)]), 30)
        logs = os.path.join(base, "logs")
        extra: list[str] = []
        sessions = True  # tools built on xEdit append every run to one file; show the last run
        if which == "mo":
            path = os.path.join(logs, "mo_interface.log")
            sessions = False
        elif which == "usvfs":
            found = sorted((f for f in os.listdir(logs) if f.lower().startswith("usvfs")),
                           key=lambda f: os.path.getmtime(os.path.join(logs, f))) if os.path.isdir(logs) else []
            if not found:
                raise ToolError("No usvfs log found.")
            path = os.path.join(logs, found[-1])
            sessions = False
        elif which in toollogs.TOOL_EXE:
            s = QSettings(os.path.join(base, "ModOrganizer.ini"), QSettings.Format.IniFormat)
            executables = []
            for i in range(s.beginReadArray("customExecutables")):
                s.setArrayIndex(i)
                executables.append((str(s.value("title", "")), str(s.value("binary", ""))))
            s.endArray()
            folders = toollogs.tool_folders(executables, which)
            if not folders:
                raise ToolError(f"No {which} executable is configured in MO2, so its folder is unknown.")
            if which == "creationkit":
                path = self._creation_kit_log(folders[0], extra)
                sessions = False
            else:
                found_log = toollogs.find_tool_log(folders, which)
                if found_log is None:
                    raise ToolError(f"No {which} log found in {', '.join(folders)} (or their Logs folder).")
                path = found_log
                if which == "dyndolod":
                    summary = toollogs.dyndolod_summary(folders)
                    if summary:
                        extra.append(f"# DynDOLOD's summary of log messages: {summary[0]}")
                        extra.append("# Topics: " + (", ".join(summary[1]) if summary[1] else "none"))
                report = toollogs.bugreport(folders)
                if report:
                    extra.append(f"# bugreport.txt found (written after a crash or error): {report} "
                                 f"({time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(report)))})")
        elif which == "pandora":
            pandora = [p for n, p in mod_paths if "output" in n.lower() and outputs.detect_kind(p) == "pandora"]
            candidates = [os.path.join(p, "Engine.log") for p in pandora]
            candidates = [c for c in candidates if os.path.isfile(c)]
            if not candidates:
                raise ToolError("No Pandora Engine.log found in an enabled Pandora output mod.")
            path = max(candidates, key=os.path.getmtime)
            sessions = False
        elif which == "loot":
            path = os.path.join(os.environ.get("LOCALAPPDATA", ""), "LOOT", "LOOTDebugLog.txt")
            sessions = False
        elif which == "skse":
            skse_dir = os.path.join(docs, "SKSE")
            available = sorted(f[:-4] for f in os.listdir(skse_dir) if f.lower().endswith(".log")) \
                if os.path.isdir(skse_dir) else []
            name = str(args.get("name", "")).strip()
            if not name:
                return {"skse_logs": available, "folder": skse_dir,
                        "note": "Give one of these as 'name' (e.g. CommunityShaders, skse64)."}
            match = next((f for f in available if f.lower() == name.lower().removesuffix(".log")), None)
            if match is None:
                raise ToolError(f"No SKSE log named '{name}'. Available: {', '.join(available)}")
            path = os.path.join(skse_dir, match + ".log")
            sessions = False
        else:
            raise ToolError("Unknown log.")
        if not os.path.isfile(path):
            raise ToolError(f"Log not found: {path}")
        n = min(max(1, int(args.get("lines", 150))), 3000)
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        header = f"# {path} (written {time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(path)))})"
        if sessions and args.get("session", True):
            lines, count = toollogs.last_session(lines)
            if count > 1:
                header += f"\n# last of {count} sessions in this file (session=false reads all)"
        if which == "xedit":
            highlights = toollogs.xedit_highlights(lines)
            if highlights:
                extra.append("# What was cleaned and saved:\n" + "\n".join(highlights[-40:]))
        if args.get("problems_only"):
            lines = toollogs.problems(lines)
        needle = str(args.get("contains", "")).lower()
        if needle:
            lines = [ln for ln in lines if needle in ln.lower()]
        out = f"{header}\n# last {min(n, len(lines))} of {len(lines)} lines\n" + "\n".join(lines[-n:])
        return "\n".join(extra + [out]) if extra else out

    # -- write tools --------------------------------------------------------------
    def set_mods_enabled(self, args: dict[str, Any]) -> Any:
        names = [self._mod_name(n) for n in args["names"]]
        ml = self.org.modList()
        for n in names:
            if ml.getMod(n).isSeparator():
                raise ToolError(f"'{n}' is a separator.")
        ml.setActive(names, bool(args["enabled"]))
        return {n: _flag(ml.state(n), mobase.ModState.ACTIVE) for n in names}

    def set_mod_priority(self, args: dict[str, Any]) -> Any:
        """Move a mod, then refresh: MO2 does not update which mod wins each file after a move made through
        its plugin API until the next refresh (#34)."""
        result = self.invoke(lambda: self._move_mod(args), 60)
        result["refreshed"] = self._refresh_and_wait()
        if not result["refreshed"]:
            result["note"] = "Moved, but MO2 is still refreshing; file winners may be out of date until it finishes."
        return result

    def _placement(self, args: dict[str, Any]) -> dict[str, Any]:
        """'after' (as the exact mod name) or 'priority' from args, checked before a tool changes anything."""
        if args.get("after") is not None:
            return {"after": self.invoke(lambda: self._mod_name(str(args["after"])), 60)}
        return {"priority": args["priority"]} if args.get("priority") is not None else {}

    def _move_mod(self, args: dict[str, Any]) -> dict[str, Any]:
        """Move a mod (GUI thread). Callers refresh MO2 afterwards."""
        ml = self.org.modList()
        name = self._mod_name(args["name"])
        target = args.get("priority")
        anchor = args.get("after")
        if (target is None) == (anchor is None):
            raise ToolError("Give exactly one of 'priority' or 'after'.")
        if anchor is not None:
            a = self._mod_name(str(anchor))
            pa, pn = ml.priority(a), ml.priority(name)
            target = pa if pn < pa else pa + 1
        assert target is not None
        if not ml.setPriority(name, int(target)):
            raise ToolError(f"MO2 refused to move '{name}' to priority {target}.")
        return {"name": name, "priority": ml.priority(name)}

    def set_plugins_enabled(self, args: dict[str, Any]) -> Any:
        pl = self.org.pluginList()
        names = [self._plugin_name(n) for n in args["names"]]
        state = mobase.PluginState.ACTIVE if args["enabled"] else mobase.PluginState.INACTIVE
        for n in names:
            pl.setState(n, state)
        return {n: pl.state(n) == mobase.PluginState.ACTIVE for n in names}

    def set_plugin_priority(self, args: dict[str, Any]) -> Any:
        pl = self.org.pluginList()
        name = self._plugin_name(args["name"])
        if not pl.setPriority(name, int(args["priority"])):
            raise ToolError(f"MO2 refused to move '{name}' (masters must stay above their dependents).")
        return {"name": name, "priority": pl.priority(name), "load_order": pl.loadOrder(name)}

    def refresh(self, args: dict[str, Any]) -> Any:
        if self._refresh_and_wait():
            return "MO2 refreshed."
        return f"Refresh started but not finished after {REFRESH_WAIT} s; MO2 may still be busy."

    def create_separator(self, args: dict[str, Any]) -> Any:
        label = _check_name(args["name"]).removesuffix("_separator")
        internal = label + "_separator"
        if args.get("after") is not None and args.get("priority") is not None:
            raise ToolError("Give at most one of 'priority' or 'after'.")

        move = self._placement(args)  # before anything is made, so a refused 'after' changes nothing

        def create() -> None:
            self._name_free(internal)
            if self.org.createMod(mobase.GuessedString(internal)) is None:
                raise ToolError("MO2 did not create the separator.")

        self.invoke(create, 60)
        if not self._refresh_and_wait():
            return {"separator": label, "note": "Created, but MO2 is still refreshing; place it later with set_mod_priority."}
        if move:
            placed = self.invoke(lambda: self._move_mod({"name": internal, **move}), 60)
            return placed | {"separator": label, "refreshed": self._refresh_and_wait()}
        return {"separator": label, "name": internal, "priority": self.invoke(lambda: self.org.modList().priority(internal), 60)}

    def list_profiles(self, args: dict[str, Any]) -> Any:
        active = self.org.profileName()
        base = os.path.dirname(os.path.normpath(self.org.profilePath()))
        names = sorted((d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))), key=str.lower)
        return {"active": active, "profiles": [{"name": n, "active": n == active} for n in names]}

    def list_notifications(self, args: dict[str, Any]) -> Any:
        """MO2 gives plugins no access to its notifications, so read them from MO2's own window."""
        window = self.main_window()
        if window is None:
            raise ToolError("MO2's main window is not ready yet; try again in a moment.")
        action = window.findChild(QAction, "actionNotifications")
        if action is None:
            raise ToolError("MO2's notifications button was not found; this MO2 version is not supported.")
        if not action.isEnabled():  # MO2 disables the button when it counts no notifications
            return {"count": 0, "notifications": []}
        if QApplication.activeModalWidget() is not None:
            raise ToolError("A dialog is open in MO2 (or MO2 is locked by a running program). Close it and try again.")

        found: dict[str, Any] = {}

        def harvest(tries: int = 0) -> None:
            dialog = next((d for d in window.findChildren(QDialog) if d.objectName() == "ProblemsDialog" and d.isVisible()), None)
            if dialog is None:
                if tries < 40:
                    QTimer.singleShot(50, lambda: harvest(tries + 1))
                return
            tree = dialog.findChild(QTreeWidget, "problemsWidget")
            rows = []
            items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())] if tree is not None else []
            for item in items:
                if item is None or tree is None:
                    continue
                details = str(item.data(0, Qt.ItemDataRole.UserRole) or "")  # the full description, may be HTML
                if not details and item.text(0).startswith("("):
                    continue  # MO2's "(There are no notifications)" placeholder
                doc = QTextDocument()
                doc.setHtml(details)
                rows.append({"problem": item.text(0), "details": doc.toPlainText().strip(),
                             "guided_fix_in_mo2": tree.itemWidget(item, 1) is not None})
            found["rows"] = rows
            dialog.reject()  # close MO2's window again

        QTimer.singleShot(0, harvest)
        action.trigger()  # opens MO2's notifications window; harvest() runs inside it and closes it
        if "rows" not in found:
            raise ToolError("Could not read MO2's notifications window. If it is still open, close it in MO2.")
        return {"count": len(found["rows"]), "notifications": found["rows"]}

    def _profile_box(self) -> QComboBox:
        window = self.main_window()
        if window is None:
            raise ToolError("MO2's main window is not ready yet; try again in a moment.")
        box = window.findChild(QComboBox, "profileBox")
        if box is None:
            raise ToolError("MO2's profile box was not found; this MO2 version is not supported for switching profiles.")
        return box

    def switch_profile(self, args: dict[str, Any]) -> Any:
        want = str(args["name"])

        def switch() -> tuple[str, str, bool]:
            box = self._profile_box()
            # Item 0 is "<Manage...>", which opens a dialog; only items 1.. are profiles.
            profiles = [box.itemText(i) for i in range(1, box.count())]
            match = next((p for p in profiles if p.lower() == want.lower()), None)
            if match is None:
                raise ToolError(f"No profile named '{want}'. Profiles: {', '.join(profiles)}.")
            old = self.org.profileName()
            if match == old:
                return old, old, False
            if not box.isEnabled():
                raise ToolError("MO2's profile box is locked, usually because a program started through MO2 "
                                "(the game, xEdit…) is still running. Close it and try again.")
            box.setCurrentText(match)  # runs MO2's own switch: saves the lists, activates, refreshes
            return old, self.org.profileName(), True

        old, now, changed = self.invoke(switch, 120)
        if not changed:
            return {"profile": now, "note": "That profile is already active."}
        if now.lower() != want.lower():
            raise ToolError(f"MO2 did not switch profiles; '{now}' is still active. See read_log.")
        return {"previous": old, "profile": now, "refreshed": self._refresh_and_wait()}

    def create_mod_from_overwrite(self, args: dict[str, Any]) -> Any:
        name = _check_name(args["name"])
        into = bool(args.get("into_existing", False))
        replace = bool(args.get("replace_files", False))
        if args.get("after") is not None and args.get("priority") is not None:
            raise ToolError("Give at most one of 'priority' or 'after'.")

        overwrite = self.invoke(self.org.overwritePath, 30)
        entries = sorted(e for e in os.listdir(overwrite) if e.lower() != "meta.ini") if os.path.isdir(overwrite) else []
        if not entries:
            raise ToolError("Overwrite is empty; there is nothing to move.")
        only = args.get("only")
        if only:
            by_lower = {e.lower(): e for e in entries}
            missing = [o for o in only if str(o).lower() not in by_lower]
            if missing:
                raise ToolError(f"Not in Overwrite: {', '.join(missing)}. Overwrite holds: {', '.join(entries)}.")
            entries = sorted({by_lower[str(o).lower()] for o in only})
        files: list[str] = []
        for entry in entries:
            src = os.path.join(overwrite, entry)
            if os.path.isdir(src):
                for dirpath, _dirs, fnames in os.walk(src):
                    for f in fnames:
                        files.append(os.path.relpath(os.path.join(dirpath, f), overwrite).replace("\\", "/"))
            else:
                files.append(entry)
        files.sort()

        def resolve() -> tuple[str, str]:
            if into:
                target = self._mod_name(name)
                mod = self.org.modList().getMod(target)
                if mod.isSeparator() or mod.isOverwrite() or mod.isForeign() or mod.isBackup():
                    raise ToolError(f"'{target}' cannot receive files (separator, Overwrite, DLC/unmanaged, or a backup).")
                return target, mod.absolutePath()
            self._name_free(name)
            return name, os.path.join(self.org.modsPath(), name)

        move = self._placement(args)  # before any file moves, so a refused 'after' changes nothing
        target, target_path = self.invoke(resolve, 60)
        clashes = [f for f in files if os.path.exists(os.path.join(target_path, f))] if into else []
        plan: dict[str, Any] = {
            "mod": target,
            "new_mod": not into,
            "moves": entries,
            "file_count": len(files),
            "files": files[:50],
        }
        if len(files) > 50:
            plan["files_truncated"] = len(files) - 50
        if clashes:
            plan["replaces"] = clashes[:50]
            plan["replaces_count"] = len(clashes)
        if args.get("dry_run"):
            return plan | {"dry_run": True, "note": "Nothing was moved."}
        if clashes and not replace:
            raise ToolError(
                f"{len(clashes)} file(s) already exist in '{target}' (e.g. {clashes[0]}). "
                "Pass replace_files=true to replace them, or use a new mod name. Nothing was moved.")

        if not into:
            def create() -> str:
                mod = self.org.createMod(mobase.GuessedString(name))
                if mod is None:
                    raise ToolError("MO2 did not create the mod. Nothing was moved.")
                return mod.absolutePath()
            target_path = self.invoke(create, 60)

        moved = 0
        try:
            for rel in files:
                src = os.path.join(overwrite, rel)
                dst = os.path.join(target_path, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                try:
                    os.replace(src, dst)  # same drive: an instant rename
                except OSError:
                    shutil.move(src, dst)  # another drive: copy, then remove the source
                moved += 1
        except OSError as e:
            raise ToolError(
                f"Stopped after moving {moved} of {len(files)} file(s) into '{target}': {e}. "
                "The rest are still in Overwrite; nothing was deleted.") from e
        for entry in entries:  # remove the folders the move emptied, never a file
            top = os.path.join(overwrite, entry)
            if os.path.isdir(top):
                for dirpath, _dirs, _files in sorted(os.walk(top), key=lambda w: -len(w[0])):
                    try:
                        os.rmdir(dirpath)
                    except OSError:
                        pass

        result = {k: plan[k] for k in ("mod", "new_mod", "moves", "file_count")} | {"moved": moved}
        if clashes:
            result["replaced"] = len(clashes)
        if not self._refresh_and_wait():
            return result | {"note": "Files moved, but MO2 is still refreshing; place and enable the mod later."}
        if move:
            result["priority"] = self.invoke(lambda: self._move_mod({"name": target, **move}), 60)["priority"]
        if "enable" in args or not into:  # a new mod is enabled unless enable=false; an existing one keeps its state
            want = bool(args.get("enable", True))
            result["enabled"] = self.invoke(lambda: self.set_mods_enabled({"names": [target], "enabled": want}), 60)[target]
        if move:
            self._refresh_and_wait()  # file winners are stale after a move until MO2 refreshes (#34)
        if "priority" not in result:
            result["priority"] = self.invoke(lambda: self.org.modList().priority(target), 60)
        return result

    def rename_mod(self, args: dict[str, Any]) -> Any:
        ml = self.org.modList()
        old = self._mod_name(args["name"])
        mod = ml.getMod(old)
        if mod.isOverwrite() or mod.isForeign() or mod.isBackup():
            raise ToolError(f"'{old}' cannot be renamed (Overwrite, DLC/unmanaged, or a backup).")
        new = _check_name(args["new_name"])
        if mod.isSeparator() and not new.endswith("_separator"):
            new += "_separator"
        if new == old:
            raise ToolError("The new name is the same as the old one.")
        if new.lower() != old.lower():
            self._name_free(new)
        renamed = ml.renameMod(mod, new)
        if renamed is None:
            raise ToolError("MO2 did not rename the mod (see read_log).")
        return {"old": old, "new": renamed.name(), "priority": ml.priority(renamed.name())}

    def run_executable(self, args: dict[str, Any]) -> Any:
        exe = str(args["executable"])
        exe_args = [str(a) for a in args.get("args", [])]
        titles = [str(e["title"]) for e in self.list_executables({})]
        picked = _pick(exe, titles, "program")
        if picked is not None:
            title = picked
        elif os.path.isabs(exe):
            title = exe
        else:
            raise ToolError(f"'{exe}' is not an MO2 executable. Known: {', '.join(titles)}")
        handle = self.org.startApplication(title, exe_args, str(args.get("cwd", "")))
        if not handle or handle in (-1, 0xFFFFFFFFFFFFFFFF):
            raise ToolError(f"MO2 could not start '{title}'. Check MO2's log.")
        run = self.runs.add(title, exe_args, int(handle))
        return run.describe() | {"note": "Use wait_for_run to wait for it, then refresh if it wrote files."}

    def _pump_lock(self) -> None:
        """Sleep briefly on MO2's thread: time.sleep gives up Python's lock, so the server threads can run."""
        self.pump_ticks += 1
        time.sleep(LOCK_PUMP_PAUSE)

    @staticmethod
    def _no_post(fn: Callable[[], Any]) -> None:
        raise ToolError("Installing needs MO2's thread (no post function was given).")

    def install_mod(self, args: dict[str, Any]) -> Any:
        """Ask the user (Yes/No in MO2), then post MO2's installMod and come back when it is done, when its FOMOD
        window opens, when another window waits for the user, or after wait_seconds (installs.py)."""
        path = str(args["archive"])
        if not os.path.isabs(path):
            path = os.path.join(self.invoke(lambda: self.org.downloadsPath(), 30), path)
        if not os.path.isfile(path):
            raise ToolError(f"Archive not found: {path}")
        busy = self.installs.running()
        if busy:
            raise ToolError(f"An install is in progress (install {busy.id}): finish it with fomod or wait_for_install first.")
        suggestion = str(args.get("name", ""))
        def ask() -> bool:  # the window check again, in the same job as the question: nothing can open in between
            window = dialogs.open_dialog()
            if window:
                raise ToolError(f"A window is open in MO2 (\"{window}\"): answer or close it first, then try again. "
                                "Nothing was changed.")
            return self.confirm_install(path, suggestion)

        if not self.invoke(ask, INSTALL_QUESTION_WAIT):
            raise ToolError("The user declined the installation in MO2.")
        rec = self.installs.start(path)

        def job() -> None:  # on MO2's thread; installMod returns only when the install (FOMOD window included) is over
            # MO2's Python bridge keeps Python's lock (the GIL) for the whole installMod call, so the plugin's server
            # threads would freeze while the FOMOD window is open (found live, 24 Nov). A timer on MO2's thread runs
            # inside the installer's event loop and gives the lock away for a moment each time.
            pump = QTimer()
            pump.timeout.connect(self._pump_lock)
            pump.start(LOCK_PUMP_EVERY_MS)
            try:
                mod = self.org.installMod(path, suggestion)
                if mod is None:
                    self.installs.finish(rec.id, cancelled=True)
                    return
                name = mod.name()
                self.installs.finish(rec.id, {"installed": name, "priority": self.org.modList().priority(name),
                                              "enabled": False,
                                              "note": "New mods are installed disabled; enable with set_mods_enabled."})
            except Exception as e:  # noqa: BLE001 - recorded, never left "running"
                log.exception(f"Claude MCP: install {rec.id} failed")
                self.installs.finish(rec.id, error=f"{type(e).__name__}: {e}")
            finally:
                pump.stop()
                pump.deleteLater()
        self.post(job)
        return self._install_progress(rec, max(0.0, min(float(args.get("wait_seconds") or 60), INSTALL_WAIT_MAX)))

    def _install_outcome(self, rec: installs.Install) -> dict[str, Any]:
        if rec.status == "done" and rec.result is not None:
            return {**rec.result, "install_id": rec.id}
        if rec.status == "failed":
            raise ToolError(f"Installation failed: {rec.error}")
        raise ToolError(f"Installation cancelled or failed (install {rec.id}).")

    def _install_progress(self, rec: installs.Install, wait: float) -> dict[str, Any]:
        """Wait up to `wait` s for the install to end or a window to need the user. A window other than the FOMOD
        installer is reported once it has stayed open OTHER_WINDOW_GRACE s (progress windows close by themselves)."""
        deadline = time.monotonic() + wait
        other_since: tuple[str, float] | None = None
        while True:
            if not rec.running:
                return self._install_outcome(rec)

            def look() -> tuple[str, dict[str, Any] | None]:
                dlg = fomod.find()
                if dlg is not None:
                    return "", fomod.describe(dlg)
                if fomod.progress_open():  # MO2 extracting or copying files: still installing, nothing to answer
                    return "", None
                return dialogs.open_dialog(), None
            try:
                window, page = self.invoke(look, 30)
            except TimeoutError:  # MO2's thread busy with the install itself: keep waiting
                window, page = "", None
            if page is not None:
                return {"status": "fomod", "install_id": rec.id, "fomod": page,
                        "note": "Show the user this page and propose options. Only after their OK call fomod with "
                                "select/unselect and action next (or install on the last page)."}
            now = time.monotonic()
            if window:
                if other_since is None or other_since[0] != window:
                    other_since = (window, now)
                elif now - other_since[1] >= OTHER_WINDOW_GRACE:
                    return {"status": "dialog", "install_id": rec.id, "window": window,
                            "note": "A window is open in MO2. If it asks something, the user answers it in MO2; "
                                    "then call wait_for_install."}
            else:
                other_since = None
            if now >= deadline:
                if rec.done.wait(0):
                    continue
                return {"status": "installing", "install_id": rec.id, "note": "Still installing; call wait_for_install."}
            rec.done.wait(0.25)

    def fomod_step(self, args: dict[str, Any]) -> Any:
        rec = self.installs.get(int(args["install_id"]))
        if rec is None:
            raise ToolError("Not an install started by Claude (unknown install_id). A FOMOD window the user opened "
                            "is theirs to answer.")
        if not rec.running:
            return self._install_outcome(rec)
        select = [str(x) for x in args.get("select") or []]
        unselect = [str(x) for x in args.get("unselect") or []]
        action = str(args.get("action") or "")

        def act() -> tuple[str, str]:
            dlg = fomod.find()
            if dlg is None:
                working = fomod.progress_open()
                return ("working", working) if working else ("other", dialogs.open_dialog())
            fomod.apply(dlg, select, unselect, action)
            return "ok", ""
        try:
            state, window = self.invoke(act, 60)
        except ValueError as e:
            raise ToolError(str(e)) from None
        if state == "working":
            raise ToolError(f"MO2 is still working (\"{window}\"): call wait_for_install, then fomod again. "
                            "Nothing was changed.")
        if state == "other" and window:
            raise ToolError(f"The FOMOD window is not in front: \"{window}\" is open in MO2. The user answers it "
                            "there; then call fomod again.")
        return self._install_progress(rec, 30 if action in ("install", "cancel") or state == "other" else 0)

    def wait_for_install(self, args: dict[str, Any]) -> Any:
        rec = self.installs.get(int(args["install_id"]))
        if rec is None:
            raise ToolError("Unknown install_id.")
        return self._install_progress(rec, max(0.0, min(float(args.get("timeout_seconds") or 120), INSTALL_WAIT_MAX)))

    # -- worker-thread tools --------------------------------------------------------
    def wait_for_run(self, args: dict[str, Any]) -> Any:
        run = self.runs.get(int(args["run_id"]))
        if run is None:
            raise ToolError("Unknown run_id. Use list_runs.")
        timeout = min(float(args.get("timeout_seconds", 120)), MAX_WAIT)
        self.runs.wait(run, timeout)
        result = run.describe()
        if not run.running and args.get("refresh", True):
            window = self.invoke(dialogs.open_dialog, 30)
            if window:  # a refresh is a change: not while MO2 waits on a window (see dialogs.py)
                result["refreshed"] = False
                result["note"] = (f"Not refreshed: a window is open in MO2 (\"{window}\"). Close it, then call refresh.")
            else:
                result["refreshed"] = self._refresh_and_wait()
        elif run.running:
            result["note"] = "Still running; call wait_for_run again."
        return result

    def loot_sort(self, args: dict[str, Any]) -> Any:
        """Sort with the standalone LOOT (an executable configured in MO2), never MO2's built-in sort."""
        exes = self.invoke(lambda: self.list_executables({}), 30)
        wanted = str(args.get("executable", "")).strip()
        if wanted:
            title = _pick(wanted, [str(e["title"]) for e in exes], "program")
            candidates = [e for e in exes if e["title"] == title]
        else:
            candidates = [e for e in exes if os.path.basename(str(e["binary"])).lower() == "loot.exe"]
        if not candidates:
            raise ToolError("No standalone LOOT is configured in MO2's executables (binary LOOT.exe)."
                            if not wanted else f"No MO2 executable titled '{wanted}'.")
        if len(candidates) > 1:
            shown = ", ".join(f"'{e['title']}'" for e in candidates)
            raise ToolError(f"More than one LOOT is set up in MO2 ({shown}): choose one with 'executable'. "
                            "Nothing was changed.")
        exe = candidates[0]

        def state() -> tuple[list[str], str]:
            pl = self.org.pluginList()
            return sorted(pl.pluginNames(), key=pl.priority), self.org.managedGame().gameName()

        before, game_name = self.invoke(state, 30)
        local = os.environ.get("LOCALAPPDATA", "")
        game_dir = loot.data_dir(local, game_name)

        def fmt(t: float) -> str:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))

        def add_messages(result: dict[str, Any], since: float | None) -> None:
            found = loot.messages(game_dir) if game_dir else None
            if found is None:
                result["messages"] = "LOOT has not saved any messages yet."
                return
            general, per_plugin, saved = found
            enabled = {p.lower() for p in after}
            result["messages_saved"] = fmt(saved)
            if since is not None and saved < since:
                result["messages_note"] = "LOOT did not save new messages in this run; these are from its last normal run."
            result["general_messages"] = general
            result["plugin_messages"] = {p: m for p, m in per_plugin.items() if p.lower() in enabled}

        after = before
        if args.get("dry_run"):
            result: dict[str, Any] = {"executable": exe["title"], "binary": exe["binary"],
                                      "would_run": f"{exe['arguments']} --auto-sort".strip()}
            backup = loot.latest_backup(game_dir) if game_dir else None
            if backup:
                result["last_sort"] = {"applied": fmt(backup[0]),
                                       "moved_since_then": loot.moved(backup[1], before)}
            add_messages(result, None)
            result["note"] = ("Nothing was sorted. 'moved_since_then' compares the order before LOOT's last sort with "
                              "today's, so manual moves since then show up too.")
            return result

        started = time.time()
        args_list = [a for a in [str(exe["arguments"] or "").strip(), "--auto-sort"] if a]
        run = self.invoke(lambda: self.run_executable({"executable": exe["title"], "args": args_list}), 60)
        timeout = min(float(args.get("timeout_seconds", 300)), MAX_WAIT)
        tracked = self.runs.get(int(run["run_id"]))
        assert tracked is not None
        dialog = loot.shows_no_changes_dialog(local)
        deadline = time.time() + timeout
        done_at = None
        while tracked.running and time.time() < deadline:
            self.runs.wait(tracked, 2)
            if tracked.running and dialog and loot.sort_done(local, started - 2):
                done_at = done_at or time.time()
                if time.time() - done_at > 8:  # sorted, but LOOT did not quit: it is waiting at its dialog
                    break
        result = {"run": tracked.describe()}
        if tracked.running:
            if done_at:
                result["note"] = ("LOOT has sorted and found no changes, and is now showing its 'Sorting made no "
                                  "changes' dialog. Click OK in LOOT and it quits; nothing needs to be applied. To "
                                  "skip that dialog next time, turn it off in LOOT's settings.")
                result["moved"] = []
                result["summary"] = "LOOT changed nothing"
            else:
                result["note"] = ("LOOT is still running (it may be showing a dialog). Finish it, then call "
                                  "wait_for_run with this run_id and run loot_sort with dry_run=true to see the result.")
            return result
        result["refreshed"] = self._refresh_and_wait()
        after = self.invoke(lambda: sorted(self.org.pluginList().pluginNames(), key=self.org.pluginList().priority), 30)
        changes = loot.moved(before, after)
        result["moved"] = changes
        result["summary"] = f"{len(changes)} plugin(s) moved" if changes else "LOOT changed nothing"
        problems = loot.debug_problems(local)
        if problems:
            result["loot_log_problems"] = problems[-20:]
        add_messages(result, started)
        if changes and game_dir:
            result["previous_order"] = (f"LOOT saved the order before this sort in {os.path.join(game_dir, 'backups')}; "
                                        "set_plugin_priority can move single plugins back.")
        return result

    def download_mod(self, args: dict[str, Any]) -> Any:
        """Start a Nexus download through MO2. MO2 uses its own Nexus login; this plugin never sees the API key."""
        mod_id, file_id = int(args["mod_id"]), int(args["file_id"])
        if mod_id <= 0 or file_id <= 0:
            raise ToolError("mod_id and file_id must be positive Nexus ids (from the mod page's Files tab).")
        timeout = min(float(args.get("wait_seconds", 300)), MAX_WAIT)

        since = time.time() - 2  # small margin for file-system timestamp rounding

        def start() -> tuple[int, str]:
            return int(self.org.downloadManager().startDownloadNexusFile(mod_id, file_id)), self.org.downloadsPath()

        mo2_id, folder = self.invoke(start, 60)
        if mo2_id < 0:
            raise ToolError("MO2 could not start the download. Is MO2 logged in to Nexus (Settings > Nexus)? See read_log.")
        with self._dl_lock:
            dl_id = len(self._downloads) + 1
            self._downloads[dl_id] = (mod_id, file_id, since, folder)
        log.info(f"Claude MCP: download {dl_id} started for Nexus mod {mod_id}, file {file_id}")
        return {"mod_id": mod_id, "file_id": file_id} | self._download_result(dl_id, timeout)

    def nexus_files(self, args: dict[str, Any]) -> Any:
        """A Nexus mod's details and files from Nexus's public API (no key), and the installed mods from it."""
        from .plugin import VERSION
        mod_id = int(args["mod_id"])
        if mod_id <= 0:
            raise ToolError("mod_id must be a positive Nexus mod id (the number in the mod page's address).")

        def collect() -> tuple[str, list[tuple[str, str, bool, str]]]:
            ml = self.org.modList()
            found = []
            for name in ml.allMods():
                mod = ml.getMod(name)
                if mod is None or mod.isSeparator() or mod.nexusId() != mod_id:
                    continue
                found.append((name, mod.version().displayString(), _flag(ml.state(name), mobase.ModState.ACTIVE),
                              mod.absolutePath()))
            return self.org.managedGame().gameNexusName(), found

        domain, found = self.invoke(collect, 60)
        installed = [{"name": n, "version": v, "enabled": on, "file_ids": _installed_file_ids(path)}
                     for n, v, on, path in found]
        try:
            game = self._nexus_games.get(domain)
            if game is None:
                game = self._nexus_games[domain] = nexus.game_id(domain, VERSION)
            node, files = nexus.lookup(game, mod_id, VERSION)
            return nexus.shape(domain, mod_id, node, files, installed, bool(args.get("all")))
        except nexus.NexusError as e:
            raise ToolError(str(e)) from None

    def wait_for_download(self, args: dict[str, Any]) -> Any:
        dl_id = int(args["download_id"])
        with self._dl_lock:
            known = dl_id in self._downloads
        if not known:
            raise ToolError("Unknown download_id. Only downloads started with download_mod can be waited for.")
        return self._download_result(dl_id, min(float(args.get("timeout_seconds", 120)), MAX_WAIT))

    # -- registry ---------------------------------------------------------------------
    def tools(self) -> list[Tool]:
        s = {"type": "string"}
        b = {"type": "boolean"}
        names = {"type": "array", "items": {"type": "string"}}
        return [
            Tool("get_status", "Overview: MO2/game versions, paths, active profile, mod and plugin counts, files in Overwrite, running tools.",
                 {}, self.get_status),
            Tool("list_mods", "Left pane in priority order. Optional filters: substring, enabled only, or only mods under one separator.",
                 {"filter": s, "enabled_only": b, "separator": s}, self.list_mods),
            Tool("list_plugins", "Right pane (plugins) in load order with flags and providing mod.",
                 {"filter": s, "enabled_only": b}, self.list_plugins),
            Tool("get_mod", "Details of one mod: version, Nexus id, notes, plugins, optionally its file list.",
                 {"name": s, "list_files": b, "max_files": {"type": "integer"}}, self.get_mod, ["name"]),
            Tool("file_winner", "Every source of a file in the virtual Data folder - loose files in mods, Overwrite, the game's "
                 "Data folder, mod BSAs and the game's own archives - in the order the game uses, winner first. BSAs count by "
                 "the load order of the plugin that loads them; loose files always beat archives. Path relative to Data, any "
                 "case or slashes; * and ? work as a glob, e.g. 'meshes/clutter/*.nif'.",
                 {"path": {"type": "string"}, "max": {"type": "integer"}}, self.file_winner, required=["path"],
                 main_thread=False, timeout=300),
            Tool("check_animations", "Check every animation file (.hkx) the game sees, by the mod or archive that wins it: "
                 "format (SE, Oldrim/LE that crashes SE, XML the game can't load, tagfile), whether it replaces a "
                 "base-game file, is new, or belongs to OAR or DAR; OAR folders without config.json and configs that "
                 "are not valid JSON; DAR folders without _conditions.txt; and Pandora's output: files of its last run "
                 "another mod now wins or that are gone, mod behavior files it replaces, and lost USSEP behavior fixes. "
                 "Filters: mod, path (* glob). Reads only.",
                 {"mod": s, "path": s, "max_groups": {"type": "integer"}, "examples": {"type": "integer"}},
                 self.check_animations, main_thread=False, timeout=600),
            Tool("check_interface", "Check the interface files the game sees: every menu (.swf) by the mod or archive "
                 "that wins it, with compression and SWF version; menus made for ActionScript 3 (Skyrim can't run them); "
                 "SkyUI-based menus that another mod's non-SkyUI copy now beats; interface/fontconfig.txt (missing font "
                 "libraries, mapped fonts no library defines); and translation files that are not UTF-16 with a BOM or "
                 "that more than one mod provides. Filters (menus only): mod, path (* glob). Reads only.",
                 {"mod": s, "path": s, "max_groups": {"type": "integer"}, "examples": {"type": "integer"}},
                 self.check_interface, main_thread=False, timeout=600),
            Tool("check_hotkeys", "Every hotkey in the build and where two collide: the game's own keys (its control map, "
                 "or ControlMap_Custom.txt when keys were remapped in game), keys of MCM Helper menus, MCM Helper's "
                 "keybinds.json and known SKSE plugin settings (Community Shaders, Improved Camera, OAR, SSE Display "
                 "Tweaks, Risa's All In One Menu, Crash Logger), by key name with modifiers. conflicts: same key in "
                 "overlapping contexts (global, game, menu, photo mode). game_controls=true also lists the game's keys. "
                 "Hotkeys of plain SkyUI menus live in the save and are not read. Reads only.",
                 {"game_controls": {"type": "boolean"}},
                 self.check_hotkeys, main_thread=False, timeout=300),
            Tool("check_menus", "Every settings menu in the build and how it keeps its settings: MCMs by name as shown in "
                 "game, with the mod, plugin and quest - MCM Helper menus (saved to MCM\\Settings\\<id>.ini for every "
                 "new character; with the values changed from the menu's defaults), plain SkyUI menus that can save "
                 "and load a preset file themselves, and those that keep their values in the save only (with the "
                 "values in the newest save that differ from the script's starting values) - plus the "
                 "overlay menus of SKSE plugins (Community Shaders, IED, OAR, Improved Camera...) with their settings "
                 "files. Also menus that won't show (the mod is on but its plugin is off) and menus new or gone since "
                 "the last check. settings=false leaves out the values (and doesn't read the save); remember=false "
                 "doesn't update the last-check record. Reads only.",
                 {"settings": {"type": "boolean"}, "remember": {"type": "boolean"}, "max_settings": {"type": "integer"}},
                 self.check_menus, main_thread=False, timeout=600),
            Tool("check_scripts", "Check Papyrus scripts in three parts: overrides (a script more than one mod provides where "
                 "the winning copy lacks properties, states or functions another mod's copy has), properties (script "
                 "properties plugin records set that the winning script doesn't declare - DynDOLOD's 'property not "
                 "found' - and scripts records name that nothing provides), log (errors and warnings in Papyrus.0.log "
                 "by script and the mod that wins it). 'parts' picks some of them; base-game copies and Bethesda's own "
                 "records are only counted unless include_official. Reads only; about a minute on a big build.",
                 {"parts": {"type": "array", "items": s}, "include_official": {"type": "boolean"},
                  "max_groups": {"type": "integer"}, "examples": {"type": "integer"}},
                 self.check_scripts, main_thread=False, timeout=900),
            Tool("check_textures", "Read the header of every texture the game sees (loose and in BSAs) and report per mod: "
                 "count, file size, estimated video memory (largest first) and likely problems - large uncompressed "
                 "textures, missing mipmaps, sizes that are not a power of two, normal maps in a format that loses a "
                 "channel - with examples, plus files that are not valid textures. Filters: mod (one mod or archive "
                 "owner), path (a path or * glob, e.g. textures/armor/*). Reads only; up to a minute on a big build.",
                 {"mod": s, "path": s, "max_groups": {"type": "integer"}, "examples": {"type": "integer"}},
                 self.check_textures, main_thread=False, timeout=900),
            Tool("inspect_nif", "Look inside a mesh (.nif), loose or in a BSA: format (SE or LE), block types, shape names, "
                 "each shader with its type and main flags, and every texture it uses with the mod that provides it or "
                 "'missing'; markers for PBR, parallax and environment-map meshes. 'source' reads another mod's or "
                 "archive's copy instead of the winner. Reads only.",
                 {"path": s, "source": s}, self.inspect_nif, required=["path"], main_thread=False, timeout=120),
            Tool("file_origins", "Which mod wins a file in the virtual Data folder, and which mods it overrides. Path relative to Data, e.g. 'meshes/x.nif'.",
                 {"path": s}, self.file_origins, ["path"]),
            Tool("get_mod_conflicts", "Loose-file conflicts of one enabled mod: which mods it overrides and which override it, with example files.",
                 {"name": s, "examples": {"type": "integer"}}, self.get_mod_conflicts, ["name"], timeout=180),
            Tool("read_log", "Read a log: MO2's own ('mo', default) or newest usvfs log, or the log of a tool run through MO2: "
                 "'dyndolod', 'texgen', 'xlodgen', 'xedit' (last session; for xEdit also what Quick Auto Clean "
                 "removed and saved; DynDOLOD also points to its summary), 'creationkit' (needs CKPE: versions, archives "
                 "loaded, its messages counted by kind, CKPE fixes missing for this version; the file is locked "
                 "while the Creation Kit runs), 'pandora' (Engine.log), 'loot', or 'skse' "
                 "with name = an SKSE plugin's log (without name: lists them). Options: lines, contains, "
                 "problems_only (warnings and errors), session=false for every session in the file.",
                 {"log": {"type": "string", "enum": ["mo", "usvfs", "dyndolod", "texgen", "xlodgen", "xedit", "creationkit",
                                                     "pandora", "loot", "skse"]},
                  "name": s, "lines": {"type": "integer"}, "contains": s, "problems_only": b, "session": b},
                 self.read_log, main_thread=False),
            Tool("check_archives", "Every BSA archive in the enabled mods and the game's Data folder: can it be read, is it an "
                 "LE archive (version 104, which Skyrim SE can't use), does anything load it (an active plugin of the same "
                 "name, '<name> - Textures.bsa' included, or the game INI), is its plugin disabled, is the same archive "
                 "name in two mods (the higher one wins). deep: also unpack every file (needs mod: one mod at a time). "
                 "include_disabled: also disabled mods. full: every archive with its files, size and loader. Reads only.",
                 {"deep": b, "mod": s, "include_disabled": b, "full": b}, self.check_archives, main_thread=False,
                 timeout=900),
            Tool("compare_mods", "Compare two installed mods before swapping one for the other (an update installed under "
                 "another name, or a mod that replaces another): content kinds (new ones first), files (also inside BSAs) and "
                 "which other mods they win or lose against, plugins and records (overrides by FormID, own records by "
                 "EditorID; renamed plugins, renumbered records, masters, ESL flag), plugins that depend on the old mod, SKSE "
                 "DLLs and whether they fit this game version, scripts, animations, warning signs that the swap needs a new "
                 "game (and whether the newest save uses the old mod's scripts), and which Step tools to rerun (PGPatcher, "
                 "xLODGen, TexGen, DynDOLOD, grass cache, Pandora). Reads only; facts, not verdicts: check the mod's changelog "
                 "too. limit: items per list (default 20), full: every item.",
                 {"old": s, "new": s, "limit": {"type": "integer"}, "full": b}, self.compare_mods, required=["old", "new"],
                 main_thread=False, timeout=900),
            Tool("list_skse_plugins", "Every SKSE plugin DLL in the mods (enabled or not) and the game's Data folder: its mod, "
                 "whether another mod's copy wins, and whether it loaded in the last game start (from skse64.log, with the "
                 "plugin's name and version), and game_fit: whether the DLL is built for this game version (from its own "
                 "version data: fits, needs Address Library, other game versions, needs newer SKSE, won't load). Filters: text, enabled_only, problems_only.",
                 {"filter": s, "enabled_only": b, "problems_only": b}, self.list_skse_plugins, main_thread=False),
            Tool("check_community_shaders", "Community Shaders check: which mod provides CommunityShaders.dll (and "
                 "other copies), every feature .ini with its version and winning mod, feature files overriding the "
                 "core's own version, each feature's status at the last game start and the warnings from "
                 "CommunityShaders.log, and the shader cache. problems_only keeps features with problems or "
                 "overridden copies. Reads files only.",
                 {"problems_only": b}, self.check_community_shaders),
            Tool("read_crash_log", "Read the newest Crash Logger crash log (or 'file'): the exception, the probable call "
                 "stack with each DLL mapped to the mod that provides it, plugins and meshes/textures named in the "
                 "relevant objects mapped to their mods, a short ranked list of suspect mods, known crash patterns "
                 "the log shows (mesh, FaceGen, texture, animation, pathing, graphics driver, Community Shaders, "
                 "loading screen, memory nearly full, stack overflow, journal; strong or hint, with what to try and "
                 "which tools help; the list is crash_patterns.json next to the plugin), and the older crash "
                 "logs with their first mod DLL to see whether a crash repeats. Reads files only.",
                 {"file": s}, self.read_crash_log),
            Tool("read_crash_dump", "Read the newest Windows crash dump (.dmp) of the game or the Creation Kit (or 'file'): "
                 "Windows writes one also when Crash Logger writes nothing (on shutdown, on the way back to the main menu, "
                 "or when Crash Logger itself goes down). Gives the exception in plain words, the DLL and offset it "
                 "crashed in, a stack scan of the crashing thread with each DLL mapped to the mod that provides it, the "
                 "Crash Logger log written near the same time if any, and the other dumps. Reads only; other programs' "
                 "dumps are ignored.", {"file": s}, self.read_crash_dump),
            Tool("plugin_header", "Read plugin files directly: flags, header version, masters, record and new-record counts, and "
                 "whether each could be a light (ESL) plugin. Without names: every enabled plugin that isn't light yet "
                 "(Bethesda's own files skipped), with a count of full plugin slots. candidates_only keeps those that can "
                 "be flagged light without changing FormIDs. Reads files only.",
                 {"names": names, "candidates_only": b}, self.plugin_header, main_thread=False, timeout=900),
            Tool("ck_settings", "The Creation Kit's settings: the INI values it uses (CreationKitCustom.ini wins over "
                 "CreationKit.ini) and the settings of Creation Kit Platform Extended (CKPE, with the comment that "
                 "explains each). Without filters: what CreationKitCustom.ini sets, and CKPE's settings except hotkeys. "
                 "find: text in a setting's name; section: one section; file: ini or ckpe. Reads only.",
                 {"find": s, "section": s, "file": {"type": "string", "enum": ["all", "ini", "ckpe"]}},
                 self.ck_settings, main_thread=False),
            Tool("set_ck_setting", "Change one Creation Kit setting. file=ini writes it to CreationKitCustom.ini (never to "
                 "CreationKit.ini, which Bethesda and the Creation Kit rewrite); file=ckpe changes an existing setting "
                 "in CreationKitPlatformExtended.toml and keeps its comment. The file is copied to the profile's "
                 "mo2mcp_backups\\creation kit folder first. dry_run=true shows old and new value only. Takes effect "
                 "when the Creation Kit next starts.",
                 {"file": {"type": "string", "enum": ["ini", "ckpe"]}, "section": s, "key": s, "value": s, "dry_run": b},
                 self.set_ck_setting, ["file", "section", "key", "value"], writes=True, main_thread=False),
            Tool("compile_papyrus", "Compile Papyrus scripts of one mod with the game's own compiler (installed with the "
                 "Creation Kit) and return its errors by line. mod: the mod that holds the sources (Source\\Scripts or "
                 "Scripts\\Source); the .pex files are written to its Scripts folder. scripts: names (with or without "
                 ".psc), or all=true for every source in the mod except files made by decompile_papyrus (those are "
                 "only compiled when named). Other scripts' sources are found in the enabled mods "
                 "by priority, Overwrite and the game's Data folder, as in MO2's virtual folder. A mod installed from a "
                 "download is refused unless allow_downloaded=true. optimize: the compiler's -op. The compiler writes the "
                 "Windows user name and the computer's name into every .pex: they are replaced with 'anonymous' in the "
                 "scripts this call compiled, unless anonymize=false.",
                 {"mod": s, "scripts": names, "all": b, "optimize": b, "allow_downloaded": b, "anonymize": b,
                  "timeout_seconds": {"type": "integer"}},
                 self.compile_papyrus, ["mod"], writes=True, main_thread=False, timeout=MAX_WAIT + 200),
            Tool("decompile_papyrus", "Make script sources (.psc) for scripts that only exist compiled (.pex), with Papyrus "
                 "Analyzer's decompiler (a program the user installs; MO2 setting papyrus_analyzer, or a 'Papyrus Analyzer' "
                 "folder beside MO2's). For when compile_papyrus can't find another mod's script, e.g. MCM_ConfigBase or "
                 "SKI_ConfigBase. scripts: names; each is found loose or in a BSA as MO2's virtual folder has it. "
                 "into: a mod of the user's own (never one installed from a download); the sources go to its "
                 "Source\\Scripts. With with_needed (default true) the scripts those build on are decompiled too, when "
                 "they have no source either. A script that already has a source anywhere is skipped; replace=true only "
                 "rewrites decompiled sources in the target mod, never a hand-written one. dry_run=true lists what would be "
                 "decompiled (it works without Papyrus Analyzer).",
                 {"scripts": names, "into": s, "with_needed": b, "replace": b, "dry_run": b},
                 self.decompile_papyrus, ["scripts", "into"], writes=True, main_thread=False, timeout=DECOMPILE_TIMEOUT + 120),
            Tool("lint_papyrus", "Check one mod's script sources (.psc) for likely mistakes with Papyrus Analyzer's linter "
                 "(a program the user installs, as for decompile_papyrus): a variable never read, GoToState with a state "
                 "that doesn't exist, an event or callback name one typo away from a real one, RegisterForUpdate that can "
                 "pile up, unreachable code, a constant index outside an array. Gives the findings by script, line and "
                 "lint, with counts. scripts: names (default: every source in the mod). pedantic=true adds the optional "
                 "checks (unchecked casts and call results, Game.GetPlayer() in a loop). Files made by decompile_papyrus "
                 "are left out unless they are named in scripts or include_decompiled=true. Reads only: it never fixes or "
                 "changes a script.",
                 {"mod": s, "scripts": names, "pedantic": b, "include_decompiled": b, "max_findings": {"type": "integer"}},
                 self.lint_papyrus, ["mod"], main_thread=False, timeout=LINT_TIMEOUT + 120),
            Tool("ck_changes", "What the Creation Kit wrote: the files written since it last started (from CKPE's start-up "
                 "log; or in the last 'minutes') in its output mod and Overwrite, by kind (plugins, FaceGen meshes and "
                 "tints, voice and lip files, compiled scripts, SEQ files...). Each plugin among them is read against "
                 "its masters: new records, changed records with the fields that differ, records identical to the one "
                 "they override (accidental touches to clean away) and deleted records (a crash risk). Use it after "
                 "every Creation Kit session, before the plugin is used. Reads only.",
                 {"minutes": {"type": "number"}, "examples": {"type": "integer"}}, self.ck_changes,
                 main_thread=False, timeout=600),
            Tool("check_facegen", "FaceGen check (dark faces): for every NPC that needs a pre-built head, is the head file "
                 "there, and was it built from the look that wins in game? head_mismatch (other head parts, race or sex "
                 "than the winning record: a dark face) and old_look (only tints, morphs, hair colour or face texture "
                 "differ) are grouped by where the head comes from, the plugin it was built for and the plugin that "
                 "changed the look, with example NPCs and the differing fields; also NPCs without FaceGen, and heads "
                 "from mods with no plugin for the NPC. plugins: only NPCs these plugins hold (e.g. a plugin just saved "
                 "in the Creation Kit, to see which NPCs need Ctrl+F4). Reads only; about 15 s on a big build.",
                 {"plugins": names, "include_official": b, "max_groups": {"type": "integer"},
                  "examples": {"type": "integer"}}, self.check_facegen, main_thread=False, timeout=900),
            Tool("check_seq", "SEQ files: does every plugin whose start-game-enabled quests have dialogue have an "
                 "up-to-date seq\\<plugin>.seq (loose or in a BSA)? Without it that dialogue is silent until a save "
                 "and reload. Lists plugins whose file is missing, lacks a quest with dialogue or can't be read; "
                 "full: every plugin with start-game-enabled quests (most need no file: no dialogue). Filters: "
                 "plugins, include_official. Reads only.",
                 {"plugins": names, "include_official": b, "full": b, "max_quests": {"type": "integer"}},
                 self.check_seq, main_thread=False, timeout=600),
            Tool("make_seq", "Write seq\\<plugin>.seq for one plugin (what the Creation Kit's File > Create SEQ File "
                 "does): every start-game-enabled quest the plugin adds or switches on, with or without dialogue. Written into the plugin's own mod, "
                 "or 'mod' (needed when the plugin is in the game's Data folder). An existing file is only replaced "
                 "with replace=true and is kept as .seq.bak. Refused when no quest has dialogue (no file needed) unless "
                 "force=true. dry_run=true shows what would be written.",
                 {"plugin": s, "mod": s, "replace": b, "force": b, "dry_run": b}, self.make_seq, ["plugin"], writes=True,
                 main_thread=False, timeout=REFRESH_WAIT + 200),
            Tool("missing_assets", "Meshes and textures that plugin records ask for and that nothing in the virtual Data "
                 "folder provides (loose files and BSAs both count). Only the winning version of each record is checked; "
                 "grouped by the plugin that wins it, with example records (FormID, type, EditorID) and paths. Paths "
                 "Bethesda's own plugins also ask for are only counted. Filters: plugins (only records these win), "
                 "include_official. Reads files only; can take a minute.",
                 {"plugins": names, "include_official": b, "nif_textures": b, "max_groups": {"type": "integer"},
                  "examples": {"type": "integer"}},
                 self.missing_assets, main_thread=False, timeout=900),
            Tool("record_conflicts", "Record conflicts between enabled plugins, like xEdit's conflict losers: for every "
                 "record two or more plugins override, which changes of earlier plugins the winning plugin doesn't keep, "
                 "grouped by loser and winner plugin, with the lost fields (subrecord types) and example records. "
                 "'reverted' means the winner brings back the master's value (usually a missing patch). Filters: plugins "
                 "(only records these touch), signatures (record types, e.g. NPC_, SPEL), ignore (leave plugins out, e.g. "
                 "generated ones), include_official (Bethesda's files as losers too), reverted_only. Reads files only; can "
                 "take a minute on a big load order.",
                 {"plugins": names, "signatures": names, "ignore": names, "include_official": b, "reverted_only": b,
                  "max_groups": {"type": "integer"}, "examples": {"type": "integer"}},
                 self.record_conflicts, main_thread=False, timeout=900),
            Tool("build_patch", "Turn lost record changes into a patch you make in xEdit. For records won by the plugins in "
                 "'winners', every change an earlier plugin made that the winner reverted (put back the master's value) is "
                 "taken back from the last such plugin. Writes a plan to xEdit's Edit Scripts\\mo2-mcp\\<name>.txt and the "
                 "generic script 'Step - Apply Patch Plan.pas'; never writes a plugin. Lists, nested and complex fields "
                 "without a known xEdit path are skipped (the whole record). With verify: true, checks the saved patch "
                 "against the plan field by field. Filters as record_conflicts: plugins, signatures, ignore, include_official.",
                 {"name": s, "winners": names, "plugins": names, "signatures": names, "ignore": names,
                  "include_official": b, "overwrite": b, "verify": b},
                 self.build_patch, required=["name"], writes=True, main_thread=False, timeout=600),
            Tool("inspect_save", "Open a Skyrim SE save (.ess; the newest, or one whose file name contains 'save'): player, "
                 "level, location, save number, game date; the plugins the save needs that are missing or switched off now, "
                 "and active plugins it didn't have; how its size is made up (Papyrus, change forms by type, ...); the SKSE "
                 "co-save size; the 10 newest saves; and its Papyrus scripts: instance counts, the scripts with the most "
                 "instances and their mod, and orphaned scripts (no .pex in the Data folder any more). Reads only.",
                 {"save": s, "max_types": {"type": "integer"}, "max_scripts": {"type": "integer"}}, self.inspect_save,
                 main_thread=False, timeout=300),
            Tool("snapshot", "Save the build as it is now, as a known-good state to compare with later: every mod (on/off, "
                 "version, Nexus id, order), every plugin (on/off, flags, load order, file size and time) and the winner "
                 "of every file in the virtual Data folder. Writes only its own file, <profile>\\mo2mcp_snapshots\\<date> "
                 "<name>.json.gz (about 3 MB); old snapshots are kept until you delete them.",
                 {"name": s, "note": s}, self.snapshot, required=["name"], writes=True, main_thread=False, timeout=600),
            Tool("diff_since", "What changed since a snapshot: mods and plugins added, removed, switched on or off, updated, "
                 "moved (relative order) or re-flagged, plugins changed on disk, files whose winning mod changed or whose "
                 "content changed (grouped by mod), and generated outputs now out of date. Without a name: list the "
                 "snapshots. Reads only.",
                 {"name": s, "max_groups": {"type": "integer"}, "examples": {"type": "integer"}},
                 self.diff_since, main_thread=False, timeout=600),
            Tool("share_load_order", "Upload a profile backup to Load Order Library (loadorderlibrary.com): modlist.txt, "
                 "plugins.txt, loadorder.txt and the game INIs. This publishes the user's load order on a website, so ALWAYS ask "
                 "the user first, naming the list, private or public, and the files. backup=<name or start> (default: a fresh "
                 "backup now); update=<slug of one of the user's lists> replaces it (needs the lol_token setting); private "
                 "(default true); expires 3h/24h/3d/1w/perm (default perm with a token, 24h anonymous; an anonymous list can't be deleted, so it can't be perm); "
                 "include_ini (default true). Refused when a file holds a personal path, email or the Windows username.",
                 {"backup": s, "name": s, "description": s, "update": s, "private": b,
                  "expires": {"type": "string", "enum": list(lol.EXPIRES)}, "include_ini": b},
                 self.share_load_order, open_world=True, main_thread=False, timeout=180),
            Tool("backups", "The profile backups made before changes: each holds modlist.txt, plugins.txt, loadorder.txt, "
                 "archives.txt and the game INIs as they were (ready to upload to Load Order Library). compare=<name or "
                 "start of a name> shows what changed since: mods and plugins switched on or off, added, removed or moved, "
                 "and INI lines. Reads only.",
                 {"compare": s}, self.backups, main_thread=False),
            Tool("check_outputs", "Is generated output out of date? For each output mod (name contains 'Output', or the "
                 "names given) made by Pandora, PGPatcher, xLODGen, TexGen or DynDOLOD: when it was made, enabled mods "
                 "with relevant files newer than it, whether the profile's lists were saved since, missing masters of "
                 "its plugins, and for Pandora the patches ticked in the last run. Reads files only.",
                 {"names": names, "max_mods": {"type": "integer"}}, self.check_outputs, main_thread=False, timeout=900),
            Tool("list_executables", "Executables configured in MO2 (titles usable with run_executable).",
                 {}, self.list_executables),
            Tool("list_runs", "Programs started with run_executable and their status.",
                 {}, self.list_runs, main_thread=False),
            Tool("set_mods_enabled", "Enable or disable mods (left pane checkboxes).",
                 {"names": names, "enabled": b}, self.set_mods_enabled, ["names", "enabled"], writes=True, backs_up=True),
            Tool("set_mod_priority", "Move a mod: give 'priority' (number) or 'after' (place it directly below another mod or "
                 "separator). Refreshes MO2 afterwards so file conflicts are up to date.",
                 {"name": s, "priority": {"type": "integer"}, "after": s}, self.set_mod_priority, ["name"], writes=True, backs_up=True,
                 main_thread=False, timeout=REFRESH_WAIT + 70),
            Tool("set_plugins_enabled", "Enable or disable plugins (right pane checkboxes).",
                 {"names": names, "enabled": b}, self.set_plugins_enabled, ["names", "enabled"], writes=True, backs_up=True),
            Tool("set_plugin_priority", "Move a plugin to a priority (position in the right pane).",
                 {"name": s, "priority": {"type": "integer"}}, self.set_plugin_priority, ["name", "priority"], writes=True, backs_up=True),
            Tool("refresh", "Refresh MO2 (like F5) and wait until it has finished, e.g. after a tool wrote files.",
                 {}, self.refresh, writes=True, main_thread=False, timeout=REFRESH_WAIT + 70),
            Tool("create_separator", "Create a separator; optionally place it with 'after' (below a mod/separator) or 'priority'.",
                 {"name": s, "after": s, "priority": {"type": "integer"}}, self.create_separator, ["name"],
                 writes=True, backs_up=True, main_thread=False, timeout=REFRESH_WAIT + 140),
            Tool("list_notifications", "MO2's notifications (the warning-triangle list): each problem's text and details, "
                 "and whether MO2 offers a guided fix. Briefly opens MO2's notifications window and closes it.",
                 {}, self.list_notifications),
            Tool("list_profiles", "MO2 profiles and which one is active.",
                 {}, self.list_profiles),
            Tool("switch_profile", "Switch MO2's active profile, exactly as choosing it in MO2's profile box (MO2 saves the "
                 "current lists first). Refused while MO2 is locked by a running program.",
                 {"name": s}, self.switch_profile, ["name"], writes=True, main_thread=False, timeout=REFRESH_WAIT + 200),
            Tool("create_mod_from_overwrite",
                 "Move what is in Overwrite into a new mod (enabled by default), or with into_existing=true into an existing mod. "
                 "'only' limits it to some top-level entries (e.g. ['meshes', 'textures']); 'after'/'priority' place the mod; "
                 "dry_run=true shows the plan without moving anything. Files are moved, never deleted; replacing a file in an "
                 "existing mod needs replace_files=true.",
                 {"name": s, "into_existing": b, "only": names, "after": s, "priority": {"type": "integer"},
                  "enable": b, "replace_files": b, "dry_run": b},
                 self.create_mod_from_overwrite, ["name"], writes=True, backs_up=True, destructive=True, main_thread=False,
                 timeout=REFRESH_WAIT + 400),
            Tool("rename_mod", "Rename a mod or separator (a separator keeps its separator status).",
                 {"name": s, "new_name": s}, self.rename_mod, ["name", "new_name"], writes=True, backs_up=True),
            Tool("run_executable", "Start an MO2 executable by title (e.g. 'SSEEdit', 'LOOT') with the VFS. Returns at once with a run_id. Optional args replace the configured arguments.",
                 {"executable": s, "args": names, "cwd": s}, self.run_executable, ["executable"], writes=True, backs_up=True),
            Tool("wait_for_run", f"Wait (max {MAX_WAIT} s per call) for a started program to finish; refreshes MO2 afterwards unless refresh=false.",
                 {"run_id": {"type": "integer"}, "timeout_seconds": {"type": "integer"}, "refresh": b},
                 self.wait_for_run, ["run_id"], main_thread=False, timeout=MAX_WAIT + 70),
            Tool("loot_sort", "Sort the load order with the standalone LOOT configured in MO2's executables (not MO2's "
                 "built-in sort): runs it with --auto-sort through the VFS (sort, apply, quit), waits, refreshes and "
                 "lists the plugins that moved and LOOT's messages for enabled plugins. dry_run=true sorts nothing and "
                 "shows LOOT's last messages and what its last sort moved.",
                 {"executable": s, "dry_run": b, "timeout_seconds": {"type": "integer"}},
                 self.loot_sort, writes=True, backs_up=True, main_thread=False, timeout=MAX_WAIT + 200),
            Tool("install_mod", "Install an archive from the downloads folder (or an absolute path). ONLY after the user approved this exact install in chat; MO2 also asks them to confirm. Comes back when done (installed mod, install_id), when MO2's FOMOD installer opens (status fomod with its first page: then show the user the page, propose options and wait for their OK before calling fomod), when another MO2 window waits for the user (status dialog), or after wait_seconds (default 60; then wait_for_install).",
                 {"archive": s, "name": s, "wait_seconds": {"type": "integer"}}, self.install_mod, ["archive"],
                 writes=True, backs_up=True, main_thread=False, timeout=MAX_WAIT + 60),
            Tool("fomod", "Drive the FOMOD installer window of an install started with install_mod. Without select/unselect/action it reads the current page. select / unselect: option names on the current page (case-insensitive; \"Group/Option\" when a name is in two groups); action: next, back, install (last page only) or cancel. NEVER choose an option the user didn't approve in chat. Comes back with the next page, or with the install's result after install.",
                 {"install_id": {"type": "integer"}, "select": {"type": "array", "items": s},
                  "unselect": {"type": "array", "items": s}, "action": {"type": "string", "enum": ["next", "back", "install", "cancel"]}},
                 self.fomod_step, ["install_id"], writes=True, on_fomod=True, main_thread=False, timeout=120),
            Tool("wait_for_install", f"Wait (max {INSTALL_WAIT_MAX} s) for an install started with install_mod: its result, or its FOMOD page / open window.",
                 {"install_id": {"type": "integer"}, "timeout_seconds": {"type": "integer"}},
                 self.wait_for_install, ["install_id"], main_thread=False, timeout=MAX_WAIT + 60),
            Tool("download_mod", "Download a Nexus file into MO2's downloads folder through MO2's own Nexus login (needs Premium). ONLY after the user approved this exact file (mod name, file name, Nexus page) in chat. Get mod_id and file_id with nexus_files. Waits up to wait_seconds (default 300) and returns the archive name for install_mod.",
                 {"mod_id": {"type": "integer"}, "file_id": {"type": "integer"}, "wait_seconds": {"type": "integer"}},
                 self.download_mod, ["mod_id", "file_id"], writes=True, main_thread=False, timeout=MAX_WAIT + 70),
            Tool("wait_for_download", f"Wait (max {MAX_WAIT} s per call) for a download started with download_mod to finish.",
                 {"download_id": {"type": "integer"}, "timeout_seconds": {"type": "integer"}},
                 self.wait_for_download, ["download_id"], main_thread=False, timeout=MAX_WAIT + 70),
            Tool("nexus_files", "A Nexus mod's details (name, version, author, last update, page) and its files with the file_id that download_mod needs: main, update and optional files first, newest first; old and archived files only with all=true. Also which installed MO2 mods come from this Nexus page, with their version and installed file_ids, to spot an update. Reads only public Nexus data through Nexus's GraphQL API: no API key, no account. mod_id is the number in the mod page's address.",
                 {"mod_id": {"type": "integer"}, "all": b}, self.nexus_files, ["mod_id"], main_thread=False,
                 open_world=True, timeout=60),
        ]
