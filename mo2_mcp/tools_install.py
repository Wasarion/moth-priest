"""Downloading and installing mods: a Nexus mod's files, downloads through MO2's own Nexus login, and installs
(with FOMOD installers), which always need the user's Yes in MO2.
"""
from __future__ import annotations

import configparser
import os
import time
from typing import Any

import mobase
from PyQt6.QtCore import QTimer

from . import dialogs, fomod, installs, nexus
from .mcp import Ask, Declined, ToolError, shown
from .tools_base import MAX_WAIT, PLUGIN_NAME, ToolsBase, _flag, log

INSTALL_QUESTION_WAIT = 1800  # seconds the user has to answer MO2's Yes/No install question
INSTALL_WAIT_MAX = 300  # seconds install_mod / wait_for_install wait at most per call
LOCK_PUMP_EVERY_MS = 50  # during installMod: every 50 ms MO2's thread...
LOCK_PUMP_PAUSE = 0.005  # ...sleeps 5 ms, giving Python's lock to the plugin's server threads
OTHER_WINDOW_GRACE = 3.0  # a non-FOMOD window open this long during an install is reported to the AI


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


META_READ = 64 * 1024  # bytes of a download's .meta that are read for the install question
NAMES_TIMEOUT = 6.0     # seconds Nexus gets to name a mod and a file for the download question
UPDATES_BUDGET = 60.0   # seconds one check_updates may spend asking Nexus; then it stops and says what it checked
UPDATES_KEEP = 24 * 3600  # seconds Nexus's answers are reused (kept in memory until MO2 closes)
UPDATES_NOTE = ("Public Nexus data, no API key. An update is a newer file in the same file group on Nexus. "
                "Information only: many lists, Step's too, keep older versions on purpose.")


def install_ask(title: str, archive: str, name: str, downloads: str) -> Ask:
    """The install question: the file, whether it lies in MO2's downloads folder (a file from anywhere else is
    shown with its whole folder), what its .meta says of Nexus, and the name the mod gets. The file name alone
    would let a file from anywhere pass for a download the user knows. The .meta is believed only for a file in
    the downloads folder, where MO2 wrote it; anywhere else it could come with the file."""
    real = os.path.realpath(archive)
    here = os.path.dirname(os.path.normcase(real)) == os.path.normcase(os.path.realpath(downloads))
    rows = [("Archive", shown(os.path.basename(real))),
            ("Where it lies", "in MO2's downloads folder" if here
             else f"NOT in MO2's downloads folder, but in: {shown(os.path.dirname(real), 300)}")]
    keys: dict[str, str] = {}
    if here:
        try:
            with open(real + ".meta", encoding="utf-8", errors="replace") as f:
                keys = dict(line.strip().split("=", 1) for line in f.read(META_READ).splitlines() if "=" in line)
        except OSError:
            pass
    if keys.get("modID", "0") not in ("", "0"):
        about = f"mod {shown(keys['modID'], 20)}"
        if keys.get("modName"):
            about += f" ({shown(keys['modName'], 80)})"
        if keys.get("fileID", "0") not in ("", "0"):
            about += f", file {shown(keys['fileID'], 20)}"
        if keys.get("version"):
            about += f", version {shown(keys['version'], 30)}"
        rows.append(("From Nexus", about))
    else:
        rows.append(("From Nexus", "No Nexus information with this file."))
    if name:
        rows.append(("Installed", f"as \"{shown(name, 120)}\""))
    return Ask(title, "Install this mod?", "The AI asks to install an archive.", rows)


class InstallTools(ToolsBase):
    """Tools that download or install. Only what the user approved in chat; MO2 asks before every install."""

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

    def _pump_lock(self) -> None:
        """Sleep briefly on MO2's thread: time.sleep gives up Python's lock, so the server threads can run."""
        self.pump_ticks += 1
        time.sleep(LOCK_PUMP_PAUSE)

    def install_mod(self, args: dict[str, Any]) -> Any:
        """Ask the user (Yes/No in MO2), then post MO2's installMod and come back when it is done, when its FOMOD
        window opens, when another window waits for the user, or after wait_seconds (installs.py)."""
        path = str(args["archive"])
        if not os.path.isabs(path):
            path = os.path.join(self.invoke(self.org.downloadsPath, 30), path)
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
            raise Declined("The user declined the installation in MO2.")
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
                log.exception(f"Moth Priest: install {rec.id} failed")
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
            raise ToolError("Not an install started by the AI (unknown install_id). A FOMOD window the user opened "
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

    @staticmethod
    def _nexus_ids(args: dict[str, Any]) -> tuple[int, int]:
        mod_id, file_id = int(args["mod_id"]), int(args["file_id"])
        if mod_id <= 0 or file_id <= 0:
            raise ToolError("mod_id and file_id must be positive Nexus ids (from the mod page's Files tab).")
        return mod_id, file_id

    def _nexus_names(self, domain: str, mod_id: int, file_id: int) -> tuple[str, str]:
        """What Nexus itself calls this mod and this file (public data, no key), for the download question. Any
        trouble gives empty texts: the question is then asked with the numbers alone."""
        from .plugin import VERSION
        try:
            game = self._nexus_games.get(domain)
            if game is None:
                game = self._nexus_games[domain] = nexus.game_id(domain, VERSION, NAMES_TIMEOUT)
            node, files = nexus.lookup(game, mod_id, VERSION, NAMES_TIMEOUT)
        except (nexus.NexusError, OSError, ValueError):
            return "", ""
        mod = str((node or {}).get("name") or "")
        for f in files:
            if str(f.get("fileId")) == str(file_id):
                size = nexus.size_mb(f.get("sizeInBytes"))
                parts = [str(f.get("name") or ""), f"version {f.get('version')}" if f.get("version") else "",
                         f"{size} MB" if size is not None else ""]
                return mod, ", ".join(p for p in parts if p)
        return mod, ""

    def _ask_download(self, mod_id: int, file_id: int) -> None:
        """The question before a download (from the tool's own thread: it asks Nexus for the names first). The
        numbers and the page's address are what is certain; the names beside them are Nexus's own, never the AI's
        word for the file."""
        def facts() -> tuple[bool, str]:
            asks = self._on("ask_before_downloads", True) and not self._downloads_trusted
            return asks, self.org.managedGame().gameNexusName()
        asks, game = self.invoke(facts, 60)
        if not asks:
            return
        mod, file = self._nexus_names(game, mod_id, file_id)

        def remember() -> None:
            self._downloads_trusted = True
        rows = [("Mod", f"{shown(mod, 100)} (mod {mod_id})" if mod else f"mod {mod_id}"),
                ("File", f"{shown(file, 160)} (file {file_id})" if file else f"file {file_id}"),
                ("Page", f"https://www.nexusmods.com/{game}/mods/{mod_id}?tab=files")]
        note = "Nothing is installed by this."
        if not mod or not file:
            note = ("Nexus could not be asked for the names, or has no such mod or file: only the numbers are shown. "
                    + note)
        self.ask_user(Ask(f"{PLUGIN_NAME} – download from Nexus?", "Download from Nexus?",
                          "The AI asks to download a file into MO2's downloads folder.", rows, note,
                          again="Don't ask again for downloads until MO2 restarts", remember=remember))

    def download_mod(self, args: dict[str, Any]) -> Any:
        """Start a Nexus download through MO2. MO2 uses its own Nexus login; this plugin never sees the API key."""
        mod_id, file_id = self._nexus_ids(args)
        timeout = min(float(args.get("wait_seconds", 300)), MAX_WAIT)
        self._ask_download(mod_id, file_id)

        since = time.time() - 2  # small margin for file-system timestamp rounding

        def start() -> tuple[int, str]:
            return int(self.org.downloadManager().startDownloadNexusFile(mod_id, file_id)), self.org.downloadsPath()

        mo2_id, folder = self.invoke(start, 60)
        if mo2_id < 0:
            raise ToolError("MO2 could not start the download. Is MO2 logged in to Nexus (Settings > Nexus)? See read_log.")
        with self._dl_lock:
            dl_id = len(self._downloads) + 1
            self._downloads[dl_id] = (mod_id, file_id, since, folder)
        log.info(f"Moth Priest: download {dl_id} started for Nexus mod {mod_id}, file {file_id}")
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

    def check_updates(self, args: dict[str, Any]) -> Any:
        """Installed Nexus files that have newer files on Nexus (public API, no key). Answers are kept for a day."""
        from .plugin import VERSION
        refresh, include_disabled = bool(args.get("refresh")), bool(args.get("include_disabled"))

        def collect() -> tuple[str, str, list[tuple[str, str, bool, int, str, str]]]:
            ml, game = self.org.modList(), self.org.managedGame()
            rows = []
            for name in ml.allMods():
                mod = ml.getMod(name)
                if mod is None or mod.isSeparator() or mod.isOverwrite() or mod.isBackup() or mod.isForeign():
                    continue
                mod_game = getattr(mod, "gameName", None)
                rows.append((name, mod.version().displayString(), _flag(ml.state(name), mobase.ModState.ACTIVE),
                             int(mod.nexusId() or 0), str(mod_game() or "") if callable(mod_game) else "",
                             mod.absolutePath()))
            short = getattr(game, "gameShortName", None)
            return game.gameNexusName(), str(short() or "") if callable(short) else "", rows

        domain, short, rows = self.invoke(collect, 60)
        skipped = {"disabled": 0, "no_nexus_id": 0, "other_game": 0, "no_file_id": 0}
        mods: list[dict[str, Any]] = []
        for name, version, enabled, mod_id, mod_game, path in rows:
            if not enabled and not include_disabled:
                skipped["disabled"] += 1
            elif mod_id <= 0:
                skipped["no_nexus_id"] += 1
            elif short and mod_game and mod_game.lower() != short.lower():
                skipped["other_game"] += 1
            else:
                file_ids = _installed_file_ids(path)
                if file_ids:
                    mods.append({"name": name, "version": version, "mod_id": mod_id, "file_ids": file_ids})
                else:
                    skipped["no_file_id"] += 1

        files_by_mod: dict[int, list[dict[str, Any]]] = {}
        to_ask: list[int] = []
        now = time.time()
        for mod_id in sorted({m["mod_id"] for m in mods}):
            kept = self._update_files.get(mod_id)
            if kept is not None and not refresh and now - kept[0] < UPDATES_KEEP:
                files_by_mod[mod_id] = kept[1]
            else:
                to_ask.append(mod_id)
        from_cache = len(files_by_mod)
        stopped, errors = "", []
        if to_ask:
            deadline = time.monotonic() + UPDATES_BUDGET
            try:
                game = self._nexus_games.get(domain)
                if game is None:
                    game = self._nexus_games[domain] = nexus.game_id(domain, VERSION)
                for batch in nexus.batches(to_ask):
                    left = deadline - time.monotonic()
                    if left < 2:
                        stopped = f"the {UPDATES_BUDGET:.0f} s time limit"
                        break
                    found, errs = nexus.files_for(game, batch, VERSION, min(20.0, left))
                    errors += errs
                    for mod_id, files in found.items():
                        self._update_files[mod_id] = (time.time(), files)
                        files_by_mod[mod_id] = files
            except nexus.NexusError as e:
                stopped = str(e)  # e.g. too many requests, or no network: say so, keep what was checked
        if stopped and mods and not files_by_mod:
            raise ToolError(f"Could not check Nexus for updates: {stopped}")
        result = nexus.compare(mods, files_by_mod)
        for key in ("updates", "retired", "not_on_nexus"):
            for row in result[key]:
                row["url"] = f"https://www.nexusmods.com/{domain}/mods/{row['mod_id']}?tab=files"
        result["skipped"] = skipped
        result["from_cache"] = from_cache
        if stopped:
            result["stopped"] = stopped
            result["unchecked"] = sum(1 for m in mods if m["mod_id"] not in files_by_mod)
        if errors:
            result["nexus_errors"] = errors[:5]
        result["note"] = UPDATES_NOTE
        log.info(f"check_updates: {result['checked']} mods checked ({from_cache} from earlier answers), "
                 f"{len(result['updates'])} updates" + (f", stopped: {stopped}" if stopped else ""))
        return result

    def wait_for_download(self, args: dict[str, Any]) -> Any:
        dl_id = int(args["download_id"])
        with self._dl_lock:
            known = dl_id in self._downloads
        if not known:
            raise ToolError("Unknown download_id. Only downloads started with download_mod can be waited for.")
        return self._download_result(dl_id, min(float(args.get("timeout_seconds", 120)), MAX_WAIT))
