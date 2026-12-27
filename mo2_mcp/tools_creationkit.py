"""The Creation Kit and Papyrus tools: SEQ files, Creation Kit settings, what a Creation Kit session wrote, FaceGen,
and compiling, decompiling and checking Papyrus scripts.
"""
from __future__ import annotations

import collections
import os
import shutil
import struct
import subprocess
import tempfile
import time
from typing import Any

import mobase
from PyQt6.QtCore import QCoreApplication, QSettings

from . import bsa, cksession, cksettings, facegen, fileerrors, outputs, papyrus, pex, seq, toollogs, vfs
from .mcp import Ask, ToolError, shown
from .tools_base import BACKUP_FOLDER, MAX_WAIT, PLUGIN_NAME, ToolsBase, _child_dir, _flag, log

DECOMPILED_LEFT_OUT = ("Files made by decompile_papyrus are there to compile against: compiled, their .pex could "
                       "override the original scripts. Name them in 'scripts' to compile them anyway.")
DECOMPILE_MAX = 300      # scripts one decompile_papyrus call may decompile, needed ones included
DECOMPILE_TIMEOUT = 120  # seconds for Papyrus Analyzer to decompile them
LINT_TIMEOUT = 120       # seconds for Papyrus Analyzer to check a mod's scripts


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
                        "Moth Priest > papyrus_analyzer. Nothing was done.")
    return path


def _anonymize_pex(path: str) -> bool:
    """Replace the user and machine names in a just-compiled .pex and cut its source path to the file name; True
    once the file holds no real names (it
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


class CreationKitTools(ToolsBase):
    """Tools for making your own mods and patches."""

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
            verdict, lacking, _extra = seq.compare(need, have)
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

    def ask_compile_papyrus(self, args: dict[str, Any]) -> Ask | None:
        """allow_downloaded lets the compiler replace another author's scripts, and the AI sets it by itself: the
        user is asked."""
        if not args.get("allow_downloaded"):
            return None
        name = self._mod_name(str(args["mod"]))
        mod = self.org.modList().getMod(name)
        if not (mod.nexusId() > 0 or bool(mod.installationFile())):
            return None
        return Ask(f"{PLUGIN_NAME} – compile into a downloaded mod?", "Compile into a downloaded mod?",
                   "The AI asks to compile scripts into a mod that was installed from a download.",
                   [("Mod", shown(name))], note="The compiled scripts of that mod are replaced by the new ones.")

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
                _code, text = self.run_process(cmd, os.path.dirname(compiler), timeout)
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
                            f"The user and machine names and the source path could not be removed from {script}.pex: "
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
                notes.append(f"The compiler writes the Windows user name and the computer's name into every .pex; they "
                             f"were replaced with '{pex.ANONYMOUS}' (and any folder path in the source line cut to "
                             "the file name) in the scripts marked anonymized (anonymize=false keeps them).")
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
        index = vfs.build(inp, only=("scripts\\",))  # only the compiled scripts are looked up: much quicker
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
            cmds = papyrus.lint_commands(analyzer, sources if wanted else own, bool(args.get("pedantic")))
        except ValueError as e:
            raise ToolError(str(e)) from None
        with tempfile.TemporaryDirectory(prefix="mo2mcp_lint_", ignore_cleanup_errors=True) as tmp:
            try:
                with open(os.path.join(tmp, "papyrus.toml"), "w", encoding="utf-8") as f:
                    f.write(papyrus.lint_manifest(own, imports, flags))
            except OSError as e:
                raise ToolError(f"The linter's temporary papyrus.toml could not be written: "
                                f"{e.strerror or type(e).__name__}.") from None
            found, notes, checked = [], [], 0  # several runs when the named scripts don't fit on one command line
            for cmd in cmds:
                try:
                    _, text = self.run_process(cmd, tmp, LINT_TIMEOUT)
                except subprocess.TimeoutExpired:
                    raise ToolError(f"Papyrus Analyzer did not finish in {LINT_TIMEOUT} s.") from None
                except OSError as e:
                    raise ToolError(f"Papyrus Analyzer could not be run: {e.strerror or type(e).__name__}.") from None
                part_found, part_notes, part_checked = papyrus.read_lint_output(text)
                found += part_found
                notes += part_notes
                checked = None if checked is None or part_checked is None else checked + part_checked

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
                    result["plugins"].append({"plugin": rel, "place": name, "error": fileerrors.describe(e)})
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
