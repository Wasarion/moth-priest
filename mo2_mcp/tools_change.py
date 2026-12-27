"""Changing the mod list and running programs: switch mods and plugins on and off, move them, separators, renaming,
profiles, a mod from Overwrite, sorting with LOOT, and starting MO2's executables.

create_separator and rename_mod follow the approach of Antiarc123's "MCP - MO2" plugin (Nexus Mods site mod 2549,
GPL-3.0-or-later).

Refusing to take away a master an active plugin needs is an idea from Vhodnoylogin's MO2 ApI Bridge (MIT);
no code was copied.
"""
from __future__ import annotations

import os
import re
import shutil
import time
from typing import Any

import mobase
from PyQt6.QtWidgets import QComboBox

from . import dialogs, loot
from .mcp import Ask, ToolError, shown
from .tools_base import MAX_WAIT, PLUGIN_NAME, REFRESH_WAIT, ToolsBase, _flag, _pick

BAD_NAME = re.compile(r'[\\/:*?"<>|]')


# Names Windows keeps for devices: a folder can't be called this, with or without an extension.
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def _check_name(name: str) -> str:
    name = (name or "").strip()
    if not name or BAD_NAME.search(name) or name.endswith((".", " ")) or len(name) > 200:
        raise ToolError('Invalid name. Avoid \\ / : * ? " < > | and a trailing dot or space.')
    if name.split(".")[0].strip().lower() in RESERVED:
        raise ToolError(f"Invalid name: Windows keeps '{name.split('.')[0].strip()}' for a device (like CON, NUL, COM1 "
                        "or LPT1), so no folder can have it. Choose another name.")
    return name


SAVE_WAIT = 10.0  # seconds MO2 has to write plugins.txt after a plugin was switched on or off


def _unsaved(path: str, states: dict[str, bool]) -> list[str]:
    """The plugins whose line in plugins.txt doesn't match 'states' (on: the line starts with *). A plugin with no line
    is left alone: MO2 lists no line for the game's own files. All of them when the file can't be read."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return sorted(states)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # the codepage MO2 writes this file in
    lines = [line.strip() for line in text.splitlines()]
    saved = {line.lstrip("*").lower(): line.startswith("*") for line in lines if line and not line.startswith("#")}
    return [n for n, on in states.items() if saved.get(n.lower(), on) != on]


LOST_SHOWN = 10  # plugins named when a change would take their master away
ARGS_SHOWN = 12  # arguments listed in the question before a program starts (the rest are counted)


def _loot_args(exe: dict[str, Any]) -> list[str]:
    """The command line loot_sort gives LOOT: the arguments set in MO2, then --auto-sort."""
    return [a for a in [str(exe["arguments"] or "").strip(), "--auto-sort"] if a]


class ChangeTools(ToolsBase):
    """Tools that change MO2's lists or start a program. Each change is one the user could make by hand in MO2."""

    def _name_free(self, name: str) -> None:
        taken = any(n.lower() == name.lower() for n in self.org.modList().allMods())
        if taken or os.path.exists(os.path.join(self.org.modsPath(), name)):
            raise ToolError(f"A mod or folder named '{name}' already exists.")

    def list_runs(self, args: dict[str, Any]) -> Any:
        return [r.describe() for r in self.runs.all()] or "Nothing has been started through this plugin yet."

    def _refuse_lost_masters(self, going: set[str]) -> None:
        """Refuse when switching the plugins in 'going' (lower case) off would leave another active plugin without one
        of its masters: the game would crash at start. A master that is off already is not counted (GUI thread)."""
        pl = self.org.pluginList()
        active = [p for p in pl.pluginNames() if pl.state(p) == mobase.PluginState.ACTIVE]
        names = {p.lower(): p for p in active}
        going = going & set(names)
        broken = []
        for p in sorted(active, key=pl.priority):
            if p.lower() in going:
                continue
            lost = [names[m.lower()] for m in pl.masters(p) if m.lower() in going]
            if lost:
                broken.append(f"{p} needs {' and '.join(lost)}")
        if broken:
            more = f"; and {len(broken) - LOST_SHOWN} more" if len(broken) > LOST_SHOWN else ""
            raise ToolError(f"Nothing was changed: {len(broken)} active plugin(s) would lose a master, and the game "
                            f"crashes on a missing master. {'; '.join(broken[:LOST_SHOWN])}{more}. Switch those off too "
                            "(set_plugins_enabled), or repeat this call with break_masters true if that is wanted.")

    def set_mods_enabled(self, args: dict[str, Any]) -> Any:
        names = [self._mod_name(n) for n in args["names"]]
        ml = self.org.modList()
        for n in names:
            if ml.getMod(n).isSeparator():
                raise ToolError(f"'{n}' is a separator.")
        if not args["enabled"] and not args.get("break_masters"):
            pl, leaving = self.org.pluginList(), set(names)
            # A plugin goes when every mod (or the game's Data folder, or Overwrite) that has its file is switched off.
            self._refuse_lost_masters({p.lower() for p in pl.pluginNames()
                                       if (have := set(self.org.getFileOrigins(p))) and have <= leaving})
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
        """Switch plugins on or off and make sure plugins.txt says so too (worker thread).

        MO2 2.5's setState only changes its memory: the game would start from the old file, and the next refresh reads
        it back and undoes the change. Moving a plugin does save, so the last plugin is "moved" to where it already is.
        """
        def change() -> tuple[dict[str, bool], str]:
            if title := dialogs.open_dialog():
                raise ToolError(f"A window is open in MO2 (\"{title}\"). Nothing was changed.")
            pl = self.org.pluginList()
            names = [self._plugin_name(n) for n in args["names"]]
            state = mobase.PluginState.ACTIVE if args["enabled"] else mobase.PluginState.INACTIVE
            if not args["enabled"] and not args.get("break_masters"):
                self._refuse_lost_masters({n.lower() for n in names})
            for n in names:
                pl.setState(n, state)
            last = max(pl.pluginNames(), key=pl.priority)
            pl.setPriority(last, pl.priority(last))  # nothing moves; MO2 saves its plugin lists
            states = {n: pl.state(n) == mobase.PluginState.ACTIVE for n in names}
            return states, os.path.join(self.org.profilePath(), "plugins.txt")

        states, path = self.invoke(change, 60)
        deadline = time.time() + SAVE_WAIT
        while (late := _unsaved(path, states)) and time.time() < deadline:
            time.sleep(0.1)  # MO2 writes a moment later, on its own thread, so this one only waits
        if not late:
            return states
        return {**states, "not_saved": late,
                "note": "Changed in MO2, but plugins.txt does not say so yet, so the game would not see it and a "
                        "refresh would undo it. Look in MO2; moving any plugin there saves the list."}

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
        if clashes:
            # replace_files destroys files in a mod, and the AI sets it by itself: the user decides
            some = [shown(f, 120) for f in clashes[:8]]
            if len(clashes) > 8:
                some.append(f"… and {len(clashes) - 8} more")
            many = "" if len(clashes) == 1 else "s"
            self.ask_user(Ask(f"{PLUGIN_NAME} – replace files in a mod?", "Replace files in this mod?",
                              "The AI asks to move files from Overwrite into a mod that already has some of them.",
                              [("Mod", shown(target)),
                               ("Would be replaced", f"{len(clashes)} file{many} already in that mod"),
                               ("File" + many, "\n".join(some))],
                              note=f"The replaced file{many} in the mod {'is' if len(clashes) == 1 else 'are'} lost."))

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
            # name only the steps still owed: placing if asked, enabling if a new mod should be enabled
            owed = []
            if move:
                owed.append(f"move it after '{move['after']}'" if "after" in move else f"move it to priority {move['priority']}")
            if "enable" in args or not into:  # what the call would have set, if MO2 doesn't have it that way yet
                want = bool(args.get("enable", True))
                on = self.invoke(lambda: _flag(self.org.modList().state(target), mobase.ModState.ACTIVE), 60)
                if want and not on:
                    owed.append("enable it")
                elif on and not want:
                    owed.append("switch it off")
            later = f" Once it has, {' and '.join(owed)} (set_mod_priority, set_mods_enabled)." if owed else ""
            return result | {"note": f"Files moved into '{target}', but MO2 is still refreshing, so it shows them a moment "
                                     f"later.{later}"}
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

    def _program(self, exe: str) -> dict[str, Any]:
        """The MO2 executable this name stands for (GUI thread). Only programs in MO2's own list can be started: a
        path to any other program is refused, so that text the AI has read somewhere can never make it start one.
        The user adds a program to MO2's list first; that is their decision to trust it."""
        entries = self.list_executables({})
        titles = [str(e["title"]) for e in entries]
        picked = _pick(exe, titles, "program")
        if picked is None:
            raise ToolError(f"'{exe}' is not in MO2's list of executables, and only programs from that list can be "
                            f"started. The user can add it in MO2 (the Executables window). Known: {', '.join(titles)}")
        return next(e for e in entries if e["title"] == picked)

    def _ask_program(self, entry: dict[str, Any], exe_args: list[str], cwd: str, from_ai: bool) -> Ask | None:
        """The question before a program starts. from_ai: the arguments or the working folder come from the AI, not
        from MO2's settings; such a command is asked about even when ask_before_programs is off, because arguments
        decide what a program does. "Don't ask again" covers exactly this command (this program, these arguments,
        this working folder) until MO2 closes."""
        title, binary = str(entry["title"]), str(entry["binary"])
        command = (title, binary.lower(), tuple(exe_args), cwd)
        if command in self._trusted_programs:
            return None
        if not from_ai and not self._on("ask_before_programs", True):
            return None
        rows = [("Program", shown(title)), ("File", shown(binary))]
        if exe_args:
            listed = [f'"{shown(a, 120)}"' for a in exe_args[:ARGS_SHOWN]]  # one argument per line
            if len(exe_args) > ARGS_SHOWN:
                listed.append(f"… and {len(exe_args) - ARGS_SHOWN} more arguments")
            rows.append(("Arguments chosen by the AI (not the ones set in MO2)" if from_ai else "Arguments",
                         "\n".join(listed)))
        else:
            rows.append(("Arguments", f"the ones set in MO2 ({shown(entry['arguments']) or 'none'})"))
        if cwd:
            rows.append(("Working folder chosen by the AI", f'"{shown(cwd)}"'))
        return Ask(f"{PLUGIN_NAME} – start a program?", f"Start {shown(title, 60)}?",
                   "The AI asks to start a program from MO2's list.", rows,
                   again="Don't ask again for this exact command until MO2 restarts",
                   remember=lambda: self._trusted_programs.add(command))

    def ask_run_executable(self, args: dict[str, Any]) -> Ask | None:
        exe_args, cwd = [str(a) for a in args.get("args", [])], str(args.get("cwd", ""))
        return self._ask_program(self._program(str(args["executable"])), exe_args, cwd, bool(exe_args or cwd))

    def run_executable(self, args: dict[str, Any]) -> Any:
        exe_args = [str(a) for a in args.get("args", [])]
        title = str(self._program(str(args["executable"]))["title"])
        self.starting_from_ai = True  # the user was asked about this start already: no launch check (plugin.py)
        try:
            handle = self.org.startApplication(title, exe_args, str(args.get("cwd", "")))
        finally:
            self.starting_from_ai = False
        if not handle or handle in (-1, 0xFFFFFFFFFFFFFFFF):
            raise ToolError(f"MO2 could not start '{title}'. Check MO2's log.")
        run = self.runs.add(title, exe_args, int(handle))
        return run.describe() | {"note": "Use wait_for_run to wait for it, then refresh if it wrote files."}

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

    def _loot(self, args: dict[str, Any]) -> dict[str, Any]:
        """The standalone LOOT in MO2's executables that loot_sort runs (GUI thread)."""
        exes = self.list_executables({})
        wanted = str(args.get("executable", "")).strip()
        if wanted:
            title = _pick(wanted, [str(e["title"]) for e in exes], "program")
            candidates = [e for e in exes if e["title"] == title]
        else:
            candidates = [e for e in exes if os.path.basename(str(e["binary"])).lower() == "loot.exe"]
        if not candidates:
            raise ToolError("No standalone LOOT is set up in MO2's executables (a program LOOT.exe). The user can add it: "
                            "install LOOT, then in MO2 click Executables (the gear icon), add LOOT.exe, and try again. "
                            "Nothing was changed."
                            if not wanted else f"No MO2 executable titled '{wanted}'.")
        if len(candidates) > 1:
            shown = ", ".join(f"'{e['title']}'" for e in candidates)
            raise ToolError(f"More than one LOOT is set up in MO2 ({shown}): choose one with 'executable'. "
                            "Nothing was changed.")
        return candidates[0]

    def ask_loot_sort(self, args: dict[str, Any]) -> Ask | None:
        exe = self._loot(args)
        return self._ask_program(exe, _loot_args(exe), "", False)

    def loot_sort(self, args: dict[str, Any]) -> Any:
        """Sort with the standalone LOOT (an executable configured in MO2), never MO2's built-in sort."""
        exe = self.invoke(lambda: self._loot(args), 30)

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
        args_list = _loot_args(exe)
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
