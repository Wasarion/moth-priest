"""The Moth Report: one short report on the build — is the game safe to play, what needs you, and what has changed
since the last report. The quick checks take seconds; The Full Moth Report adds the slow ones.

The report reads only. It keeps its own state and text in the profile folder (mothreport.STATE_FILE and TEXT_FILE),
unless remember=false or the read_only setting is on.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any

import mobase

from . import espm, fileerrors, launchcheck, mothreport, outputs, saves
from .mothreport import Facts, Item, Report
from .tools_backups import BackupTools
from .tools_base import BACKUP_FOLDER, _flag, _missing_save_plugins, _saves_newest_first, log
from .tools_logs import LogsTools
from .tools_look import LookTools


def _mod_version(mod: Any) -> str:
    try:
        text = mod.version().displayString()
    except Exception:  # noqa: BLE001 — a mod without a readable version simply has none
        return ""
    return "" if text in ("", "0", "0.0", "0.0.0") else str(text)


@dataclass
class ReportRun:
    """One report: the facts, the last report it is compared with, and its text (with the Full part once run)."""
    facts: Facts
    previous: dict[str, Any] | None
    profile_dir: str
    remember: bool
    report: Report | None = None
    text: str = ""
    full: list[str] | None = None
    saved: str = ""


class ReportTools(LookTools, BackupTools, LogsTools):
    """The moth_report tool and what the Moth Report window uses."""

    def _report_facts(self, remember: bool, launch: bool = False) -> tuple[Facts, str]:
        """Gather the quick checks' findings; returns the facts and the profile folder. launch: only what can stop
        a game start (red), for the launch check: no MO2 notifications (reading them opens MO2's window), no
        Overwrite, crash logs, backups, Community Shaders or light-plugin candidates."""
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
            medium = getattr(pl, "isMediumFlagged", None)
            plugins = [{"name": p, "enabled": pl.state(p) == mobase.PluginState.ACTIVE,
                        "kind": espm.plugin_kind(pl.isLightFlagged(p), pl.hasLightExtension(p),
                                                 bool(medium(p)) if callable(medium) else False)} for p in names]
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

        if launch:
            facts = Facts(profile=profile, when=time.time(), mods=mods, plugins=plugins, items=items,
                          newest_save=self._newest_save_facts(), game_version=game_version, skse_version=skse_version)
            return facts, profile_dir

        waiting = sum(len(files) for _, _, files in os.walk(overwrite))
        try:
            notes = self.invoke(lambda: self.list_notifications({}), 30)
            for row in notes.get("notifications", []):
                problem = str(row["problem"])
                # Said below in the report's own words already.
                if (waiting and "overwrite" in problem.lower()) or (masters and "master" in problem.lower()):
                    continue
                items.append(Item("amber", f"MO2 says: {problem}"))
        except Exception as e:  # noqa: BLE001
            items.append(Item("amber", f"Could not read MO2's notifications: {e}"))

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

        newest_save = self._newest_save_facts()
        shaders = self._shaders_facts()
        candidates: list[str] = []
        if mothreport.slots_of(plugins).full > espm.FULL_WARN:
            try:  # close to the limit: name the full plugins that could be light as they are
                rows = self.plugin_header({"candidates_only": True}).get("plugins", [])
                candidates = [r["plugin"] for r in rows if r.get("light") == "flag_as_is"]
            except Exception as e:  # noqa: BLE001 — the report goes on without the names
                log.warning(f"moth_report: could not look for light candidates: {e}")

        facts = Facts(profile=profile, when=time.time(), mods=mods, plugins=plugins, items=items,
                      light_candidates=candidates, newest_save=newest_save, shaders=shaders,
                      game_version=game_version, skse_version=skse_version, game_folder_changes=folder_changes,
                      crash_logs=crashes, last_backup=max(stamps) if stamps else None)
        return facts, profile_dir

    def _shaders_facts(self) -> dict[str, Any] | None:
        """Community Shaders in one line for the report (check_community_shaders, on MO2's GUI thread); None without CS."""
        try:
            cs = self.invoke(lambda: self._cs_check({"_skip_cache": True}), 60)
        except Exception as e:  # noqa: BLE001 — the report goes on without the line
            log.warning(f"moth_report: Community Shaders not checked: {e}")
            return None
        if not cs.get("core", {}).get("mod"):
            return None
        settings = cs.get("settings", {})
        names = {str(p["id"]).lower(): p.get("name") or p["id"] for p in cs.get("presets", [])}
        return {"version": cs["core"].get("log_version") or settings.get("version") or "",
                "features": sum(1 for f in cs.get("features", []) if f.get("mod")),
                "off_at_boot": len(settings.get("off_at_boot", [])),
                "baseline": [names.get(str(b).lower(), b) for b in settings.get("baseline", [])],
                "active": names.get(str(settings.get("active") or "").lower(), settings.get("active") or ""),
                "problems": list(cs.get("problems", []))}

    def _newest_save_facts(self) -> dict[str, Any]:
        """The newest save of the active profile against the plugins that are on (only its plugin list is read)."""
        def collect() -> tuple[str, dict[str, bool], list[tuple[str, str]]]:
            pl, ml = self.org.pluginList(), self.org.modList()
            off = []
            for n in ml.allModsByProfilePriority():
                mod = ml.getMod(n)
                if mod is not None and not mod.isSeparator() and not _flag(ml.state(n), mobase.ModState.ACTIVE):
                    off.append((n, mod.absolutePath()))
            return self._save_folder(), {p: pl.state(p) == mobase.PluginState.ACTIVE for p in pl.pluginNames()}, off

        folder, known, off_mods = self.invoke(collect, 60)
        found = _saves_newest_first(folder)
        if not found:
            return {"none": True}
        path = found[0]
        name = os.path.basename(path)
        try:
            when = os.path.getmtime(path)
            with open(path, "rb") as fh:
                got = saves.read_plugins(fh)
        except (OSError, saves.SaveError) as e:
            return {"file": name, "error": fileerrors.describe(e)}
        h = got.header
        return {"file": name, "when": when, "player": h.player, "level": h.level, "location": h.location,
                "missing": _missing_save_plugins(got.plugins + got.light_plugins, known, off_mods)}

    def quick_report(self, remember: bool = True) -> ReportRun:
        """The quick report, saved in the profile folder unless remember is false or read_only is on."""
        remember = remember and not self.invoke(lambda: self._on("read_only", False), 30)  # a worker thread: MO2 is asked on its own
        facts, profile_dir = self._report_facts(remember)
        run = ReportRun(facts, mothreport.load(profile_dir), profile_dir, remember)
        run.report = mothreport.build(facts, run.previous)
        run.text = mothreport.render(run.report)
        self._keep(run)
        return run

    def launch_findings(self, kind: str) -> list[Item]:
        """What would spoil a start of the game, TexGen or DynDOLOD (launchcheck.py). A worker thread: MO2 is
        asked through invoke. Nothing is written (no report is kept, the game folder's record is left as it is)."""
        if kind == "game":
            facts, _ = self._report_facts(remember=False, launch=True)
            return launchcheck.game_findings(mothreport.build(facts, None).items)
        if kind == "texgen":
            def collect() -> list[tuple[str, str, bool]]:
                ml = self.org.modList()
                found = []
                for name in self._mods_in_order():
                    mod = ml.getMod(name)
                    if mod is not None and not mod.isSeparator() and ("output" in name.lower()
                                                                      or outputs.named_kind(name) is not None):
                        found.append((name, mod.absolutePath(), _flag(ml.state(name), mobase.ModState.ACTIVE)))
                return found
            return launchcheck.texgen_findings([(n, outputs.detect_kind(path, n), on) for n, path, on in self.invoke(collect, 60)])
        return launchcheck.dyndolod_findings(self.check_outputs({}))

    def add_full(self, run: ReportRun) -> ReportRun:
        """Run the slow checks and add The Full Moth Report to this report (compared with the same last report)."""
        results: dict[str, Any] = {}
        for name in mothreport.FULL_CHECKS:
            try:
                results[name] = getattr(self, name)({})
            except Exception as e:  # noqa: BLE001 — one check failing must not stop the report
                log.warning(f"moth_report: {name} failed: {e}")
                results[name] = e
        items, lines = mothreport.full_lines(results)
        run.report = mothreport.build(run.facts, run.previous, extra=items)
        run.full = lines
        run.text = mothreport.render(run.report, full=lines)
        self._keep(run)
        return run

    def _keep(self, run: ReportRun) -> None:
        if not run.remember:
            return
        try:
            run.saved = mothreport.save(run.profile_dir, mothreport.state(run.facts), run.text)
        except OSError as e:
            log.warning(f"moth_report: could not save the report: {e}")

    def moth_report(self, args: dict[str, Any]) -> Any:
        run = self.quick_report(args.get("remember", True) is not False)
        if args.get("full"):
            run = self.add_full(run)
        assert run.report is not None
        result: dict[str, Any] = {"verdict": run.report.verdict, "first_report": run.report.changes is None,
                                  "full": run.full is not None, "text": run.text}
        if run.saved:
            result["saved"] = run.saved
        return result
