"""Looking at the build: what is installed, switched on and loaded (mods, plugins, SKSE plugins, MO2's own
notifications).
"""
from __future__ import annotations

import collections
import os
import struct
import time
from typing import Any

import mobase
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction, QTextDocument
from PyQt6.QtWidgets import QApplication, QDialog, QTreeWidget

from . import cells, fileerrors, skseinfo
from .espm import Slots, count_slots, light_verdict, plugin_kind, read_plugin
from .mcp import ToolError
from .skse import dll_file_version, parse_skse_log
from .tools_base import OFFICIAL, ToolsBase, _child_dir, _flag, _plugin_flags, _walk_visible


# What the plugin has actually run on. get_status says so when it is started on anything else.
TESTED_GAME = "Skyrim Special Edition"
TESTED_GAME_VERSION = "1.7.104"
TESTED_MO2_VERSION = "2.5.2"


def _untested(game: str, game_version: str, mo2_version: str) -> str:
    """A note for get_status when the game, its version or MO2's version is one the plugin never ran on;
    "" when all three are the tested ones. Versions match by their first numbers (1.7.104 fits 1.7.104.0)."""
    def same(version: str, tested: str) -> bool:
        return version == tested or version.startswith(tested + ".")

    here = []
    if game != TESTED_GAME:
        here.append(f"the game is {game} {game_version}")
    elif not same(game_version, TESTED_GAME_VERSION):
        here.append(f"game version {game_version}")
    if not same(mo2_version, TESTED_MO2_VERSION):
        here.append(f"Mod Organizer {mo2_version}")
    if not here:
        return ""
    return (f"This plugin has only been tested with {TESTED_GAME} {TESTED_GAME_VERSION} and Mod Organizer "
            f"{TESTED_MO2_VERSION}; here: {', '.join(here)}. Most tools only read files and should work the same, "
            "but nothing has been checked on this setup: tell the user once, and when a result looks wrong, say that "
            "this may be why.")


class LookTools(ToolsBase):
    """Tools that read MO2's lists. They change nothing."""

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
        mo2_version = self.org.appVersion().displayString()
        result: dict[str, Any] = {
            "mo2_version": mo2_version,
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
            "open_programs": self.open_programs.found(),
        }
        asks = ["installing a mod", "uploading the load order", "replacing files in a mod, or compiling into a downloaded mod"]
        if self._on("ask_before_downloads", True):
            asks.append("downloading from Nexus")
        if self._on("ask_before_programs", True):
            asks.append("starting a program")
        result["safety"] = {"read_only": self._on("read_only", False), "asks_in_mo2": asks}
        untested = _untested(game.gameName(), game.gameVersion(), mo2_version)
        if untested:
            result["untested"] = untested
        return result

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
        game = self.org.managedGame()
        mod_game, short = getattr(mod, "gameName", None), getattr(game, "gameShortName", None)
        mod_game = str(mod_game() or "") if callable(mod_game) else ""
        short = str(short() or "") if callable(short) else ""
        same_game = not (mod_game and short and mod_game.lower() != short.lower())  # as check_updates decides
        if mod.nexusId() > 0 and same_game and game.gameNexusName() == "skyrimspecialedition":
            info["modmapper"] = cells.modmapper_mod(mod.nexusId())  # every cell the mod edits, on modmapper.com
        if args.get("list_files"):
            limit = int(args.get("max_files", 300))
            info["files"] = sorted(files)[:limit]
            if hidden:
                info["hidden_files"] = sorted(hidden)[:limit]
            if len(files) > limit:
                info["files_truncated"] = len(files) - limit
        return info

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

    def plugin_header(self, args: dict[str, Any]) -> Any:
        names = args.get("names")
        official = OFFICIAL

        def collect() -> tuple[list[tuple[str, str, str]], dict[str, list[str]], Slots]:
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
            medium = getattr(pl, "isMediumFlagged", None)
            slots = count_slots(plugin_kind(pl.isLightFlagged(p), pl.hasLightExtension(p),
                                            bool(medium(p)) if callable(medium) else False) for p in enabled)
            return [(p, pl.origin(p), self.org.resolvePath(p)) for p in sorted(chosen, key=pl.priority)], dependents, slots

        chosen, dependents, slots = self.invoke(collect, 60)
        full = slots.full
        rows: list[dict[str, Any]] = []
        for name, origin, path in chosen:
            row: dict[str, Any] = {"plugin": name, "mod": origin}
            if not path or not os.path.isfile(path):
                rows.append(row | {"error": "File not found through MO2's virtual Data folder."})
                continue
            try:
                info = read_plugin(path)
            except (OSError, ValueError, struct.error) as e:
                rows.append(row | {"error": fileerrors.describe(e)})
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
                "enabled_light_plugins": slots.light,
                "full_plugin_limit": slots.full_limit,
                "could_be_flagged_light_as_is": as_is,
                "full_plugins_if_flagged": full - as_is,
            }
        result["note"] = ("This tool only reads files; flag plugins in xEdit. Do it before starting a playthrough, not on an "
                          "existing save. xEdit (-PseudoESL) and ESLifier also check facegen and INI references.")
        return result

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
