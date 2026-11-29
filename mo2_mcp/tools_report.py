"""The Moth Report: one short report on the build — is the game safe to play, what needs you, and what has changed
since the last report. The quick checks take seconds; The Full Moth Report adds the slow ones.

The report reads only. It keeps its own state and text in the profile folder (mothreport.STATE_FILE and TEXT_FILE),
unless remember=false or the read_only setting is on.
"""
from __future__ import annotations

import os
import time
from typing import Any

import mobase

from . import mothreport
from .mothreport import Facts, Item, Report
from .tools_backups import BackupTools
from .tools_base import BACKUP_FOLDER, _flag, log
from .tools_logs import LogsTools
from .tools_look import LookTools


def _mod_version(mod: Any) -> str:
    try:
        text = mod.version().displayString()
    except Exception:  # noqa: BLE001 — a mod without a readable version simply has none
        return ""
    return "" if text in ("", "0", "0.0", "0.0.0") else str(text)


class ReportTools(LookTools, BackupTools, LogsTools):
    """The moth_report tool and what the Moth Report window uses."""

    def _report_facts(self, remember: bool) -> tuple[Facts, str]:
        """Gather the quick checks' findings; returns the facts and the profile folder."""
        def collect() -> tuple[str, str, list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str, str]], str,
                               str, str]:
            ml, pl = self.org.modList(), self.org.pluginList()
            mods = []
            for name in self._mods_in_order():
                mod = ml.getMod(name)
                if mod is None or mod.isSeparator():
                    continue
                mods.append({"name": name, "enabled": _flag(ml.state(name), mobase.ModState.ACTIVE),
                             "version": _mod_version(mod)})
            names = sorted(pl.pluginNames(), key=pl.priority)
            plugins = [{"name": p, "enabled": pl.state(p) == mobase.PluginState.ACTIVE} for p in names]
            present = {n.lower(): n for n in names}
            masters: list[tuple[str, str, str]] = []
            for p in names:
                if pl.state(p) != mobase.PluginState.ACTIVE:
                    continue
                for m in pl.masters(p):
                    found = present.get(m.lower())
                    if found is None or pl.state(found) == mobase.PluginState.MISSING:
                        masters.append((p, m, "missing"))
                    elif pl.state(found) != mobase.PluginState.ACTIVE:
                        masters.append((p, m, "not switched on"))
            game = self.org.managedGame()
            return (self.org.profileName(), self.org.profilePath(), mods, plugins, masters, game.gameVersion(),
                    game.documentsDirectory().absolutePath(), self.org.overwritePath())

        profile, profile_dir, mods, plugins, masters, mo2_game, docs, overwrite = self.invoke(collect, 60)
        items: list[Item] = []
        for plugin, master, why in masters:
            items.append(Item("red", f"{plugin} needs {master}, which is {why}. Switch {master} on (or install it), "
                                     f"or switch {plugin} off."))

        skse_version = ""
        try:
            skse = self.list_skse_plugins({"enabled_only": True, "problems_only": True})
            skse_version = str(skse.get("skse_version") or "")
            for row in skse.get("plugins", []):
                fit = row.get("game_fit") or []
                if fit not in (["fits"], ["not an SKSE plugin"]) and not str(fit[0] if fit else "").startswith("unreadable"):
                    items.append(Item("red", f"SKSE plugin {row['dll']} ({row['mod']}) doesn't fit the game: "
                                             f"{'; '.join(str(x) for x in fit)}"))
                elif str(row.get("status", "")).startswith("not loaded"):
                    items.append(Item("amber", f"SKSE didn't load {row['dll']} ({row['mod']}) at the last game start: "
                                               f"{row['status'][len('not loaded: '):]}"))
        except Exception as e:  # noqa: BLE001 — one check failing must not stop the report
            items.append(Item("amber", f"Could not check the SKSE plugins: {e}"))

        folder_changes = None
        game_version = mo2_game
        try:
            folder = self.check_game_folder({"remember": remember})
            game_version = str(folder.get("game_version") or mo2_game)
            for line in folder.get("attention", []):
                red = line.startswith(("SKSE", "skse64_loader"))
                items.append(Item("red" if red else "amber", f"Game folder: {line}"))
            since = folder.get("changes_since") or {}
            if not since.get("first_check"):
                folder_changes = since
        except Exception as e:  # noqa: BLE001
            items.append(Item("amber", f"Could not check the game folder: {e}"))

        for run in self.runs.active():
            info = run.describe()
            items.append(Item("red", f"{info['executable']} is still running (started from MO2). Let it finish, "
                                     "or close it, before you play."))

        try:
            notes = self.invoke(lambda: self.list_notifications({}), 30)
            for row in notes.get("notifications", []):
                items.append(Item("amber", f"MO2 says: {row['problem']}"))
        except Exception as e:  # noqa: BLE001
            items.append(Item("amber", f"Could not read MO2's notifications: {e}"))

        waiting = sum(len(files) for _, _, files in os.walk(overwrite))
        if waiting:
            items.append(Item("amber", (f"{waiting} files wait" if waiting != 1 else "1 file waits") + " in Overwrite. "
                                       f"Move {'them' if waiting != 1 else 'it'} into a mod (right-click Overwrite → "
                                       "Create Mod), or ask for create_mod_from_overwrite."))

        crash_dir = os.path.join(docs, "SKSE")
        crashes: list[tuple[str, float]] = []
        try:
            for f in os.listdir(crash_dir):
                if f.lower().startswith("crash-") and f.lower().endswith(".log"):
                    crashes.append((f, os.path.getmtime(os.path.join(crash_dir, f))))
        except OSError:
            pass

        backups_dir = os.path.join(profile_dir, BACKUP_FOLDER)
        try:
            stamps = [os.path.getmtime(os.path.join(backups_dir, d)) for d in os.listdir(backups_dir)]
        except OSError:
            stamps = []

        facts = Facts(profile=profile, when=time.time(), mods=mods, plugins=plugins, items=items,
                      game_version=game_version, skse_version=skse_version, game_folder_changes=folder_changes,
                      crash_logs=crashes, last_backup=max(stamps) if stamps else None)
        return facts, profile_dir

    def quick_report(self, remember: bool = True) -> tuple[Report, str, str]:
        """The quick report: (report, its text, where it was saved or "")."""
        remember = remember and not self._on("read_only", False)
        facts, profile_dir = self._report_facts(remember)
        report = mothreport.build(facts, mothreport.load(profile_dir))
        text = mothreport.render(report)
        saved = ""
        if remember:
            try:
                saved = mothreport.save(profile_dir, mothreport.state(facts), text)
            except OSError as e:
                log.warning(f"moth_report: could not save the report: {e}")
        return report, text, saved

    def moth_report(self, args: dict[str, Any]) -> Any:
        report, text, saved = self.quick_report(args.get("remember", True) is not False)
        result: dict[str, Any] = {"verdict": report.verdict, "first_report": report.changes is None, "text": text}
        if saved:
            result["saved"] = saved
        return result
