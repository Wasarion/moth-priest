"""Saves, crashes and logs: what a save holds, what a crash log or a Windows crash dump points at, and the logs of
the modding tools.

read_log follows the approach of Antiarc123's "MCP - MO2" plugin (Nexus Mods site mod 2549,
GPL-3.0-or-later).
"""
from __future__ import annotations

import collections
import datetime
import os
import re
import sys
import time
from typing import Any

import mobase
from PyQt6.QtCore import QSettings

from . import crashlog, crashpatterns, dumps, outputs, saves, toollogs, vfs
from .mcp import ToolError
from .tools_base import ToolsBase, _flag, _saves_newest_first, _unreadable_archives

DUMP_LOG_WINDOW = 300  # seconds: a Crash Logger log this close to a dump's time counts as written for the same crash


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _local_time(mtime: float) -> str:
    return datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")


class LogsTools(ToolsBase):
    """Tools that read saves, crash logs, crash dumps and tool logs. They change nothing."""

    MAX_ORPHANS = 50
    # base-game script types: their .pex comes with Skyrim - Misc.bsa, so they can only look orphaned when the
    # Data folder couldn't be read
    BASE_SCRIPTS = frozenset(["Form", "ObjectReference", "Actor", "Quest", "ReferenceAlias", "LocationAlias", "Alias",
                              "ActiveMagicEffect", "GlobalVariable", "Debug", "Game", "Utility"])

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
            out["archives_unreadable"] = _unreadable_archives(index)
        base = sorted({o["script"] for o in orphaned} & self.BASE_SCRIPTS)
        if base:
            out["warning"] = (f"Built-in scripts look orphaned ({', '.join(base)}): the Data folder could not be read in "
                              "full (see archives_unreadable, or Skyrim - Misc.bsa is missing). Do not clean this save.")
        return out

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
