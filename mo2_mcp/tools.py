"""The MO2 tools exposed over MCP: Mo2Tools, the one class the plugin uses, and the list of tools the AI gets.

The tools themselves are in one file per group (the same groups as in the README):

    tools_base.py         what every group shares (the plugin's state, small helpers)
    tools_look.py         looking at the build
    tools_files.py        files and conflicts
    tools_checks.py       health checks
    tools_logs.py         saves, crashes and logs
    tools_backups.py      snapshots and backups (builds on the health checks)
    tools_change.py       changing the mod list and running programs
    tools_install.py      downloading and installing mods
    tools_creationkit.py  Creation Kit and Papyrus

A new tool: write its function in the file of its group, then add it to the list in Mo2Tools.tools below.
Handlers run on MO2's GUI thread unless the list says main_thread=False.

create_separator and rename_mod (tools_change.py), get_mod_conflicts (tools_files.py) and read_log (tools_logs.py)
follow the approach of Antiarc123's "MCP - MO2" plugin (Nexus Mods site mod 2549, GPL-3.0-or-later).
"""

from __future__ import annotations

from . import lol
from .mcp import Tool
from .tools_backups import BackupTools
from .tools_base import MAX_WAIT, REFRESH_WAIT
from .tools_change import ChangeTools
from .tools_checks import ChecksTools
from .tools_creationkit import DECOMPILE_TIMEOUT, LINT_TIMEOUT, CreationKitTools
from .tools_files import FilesTools
from .tools_install import INSTALL_WAIT_MAX, InstallTools
from .tools_logs import LogsTools
from .tools_look import LookTools
from .tools_report import ReportTools


class Mo2Tools(ReportTools, LookTools, FilesTools, BackupTools, ChecksTools, LogsTools, ChangeTools, InstallTools, CreationKitTools):
    """Every tool in one object: each group above adds its tools, and tools() lists them for the AI."""

    def tools(self) -> list[Tool]:
        s = {"type": "string"}
        b = {"type": "boolean"}
        names = {"type": "array", "items": {"type": "string"}}
        return [
            Tool("get_status", "Overview: MO2/game versions, paths, active profile, mod and plugin counts, files in Overwrite, running tools, and open_programs: the game, xEdit, the CK and the like that are open now (changes wait for them). "
                 "untested: set when the game or MO2 version is one this plugin has never run on.",
                 {}, self.get_status),
            Tool("list_mods", "Left pane in priority order. Optional filters: substring, enabled only, or only mods under one separator.",
                 {"filter": s, "enabled_only": b, "separator": s}, self.list_mods),
            Tool("list_plugins", "Right pane (plugins) in load order with flags and providing mod.",
                 {"filter": s, "enabled_only": b}, self.list_plugins),
            Tool("get_mod", "Details of one mod: version, Nexus id, notes, plugins, optionally its file list, and a "
                 "Modmapper link (every cell the mod edits on modmapper.com) when it has a Nexus id.",
                 {"name": s, "list_files": b, "max_files": {"type": "integer"}}, self.get_mod, ["name"]),
            Tool("file_winner", "Every source of a file in the virtual Data folder - loose files in mods, Overwrite, the game's "
                 "Data folder, mod BSAs and the game's own archives - in the order the game uses, winner first. BSAs count by "
                 "the load order of the plugin that loads them; loose files always beat archives. Path relative to Data, any "
                 "case or slashes; * and ? work as a glob, e.g. 'meshes/clutter/*.nif'. Each losing copy says whether it holds "
                 "exactly the winner's bytes (same_as_winner).",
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
                 "Tweaks, Risa's All In One Menu, Crash Logger, Immersive Equipment Displays), by key name with modifiers. "
                 "conflicts: same key in overlapping contexts (global, game, menu, photo mode). guessed_hotkeys: "
                 "settings in other SKSE plugins' files that look like a hotkey (by name and value), listed apart as "
                 "guesses, never as conflicts. Guessed too: the hotkeys plain SkyUI menus keep in the newest save "
                 "(save=false skips reading the save). game_controls=true also lists the game's keys. Reads only.",
                 {"game_controls": {"type": "boolean"}, "save": {"type": "boolean"}},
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
            Tool("vanilla_assets", "Which of the base game's textures or meshes are still the game's own: for every file in "
                 "the base game's archives, whether the game still uses that copy (vanilla) or a mod's (replaced), "
                 "counted per folder with the percent replaced, the mods that replace most, and the sizes of the "
                 "textures still vanilla (256 or less, 512, 1K, 2K, 4K+) with example files. Folders with the most "
                 "vanilla files come first: the gaps in a texture or mesh list. kind: textures (default), meshes or "
                 "both. path: a folder ('textures/architecture') or a * glob. depth: folder levels per group "
                 "(default 3, e.g. textures\\architecture\\whiterun). Facegen, LOD and terrain, and test files are left out "
                 "unless include_generated=true. creation_club=true counts Creation Club archives as base game too. "
                 "Reads only.",
                 {"kind": s, "path": s, "depth": {"type": "integer"}, "creation_club": b, "include_generated": b,
                  "max_groups": {"type": "integer"}, "examples": {"type": "integer"}},
                 self.vanilla_assets, main_thread=False, timeout=900),
            Tool("inspect_nif", "Look inside a mesh (.nif), loose or in a BSA: format (SE or LE), block types, shape names, "
                 "each shader with its type and main flags, and every texture it uses with the mod that provides it or "
                 "'missing', what the slot is for under that shader type and whether the vanilla shader reads it; "
                 "markers for PBR, parallax and environment-map meshes. 'source' reads another mod's or "
                 "archive's copy instead of the winner. Reads only.",
                 {"path": s, "source": s}, self.inspect_nif, required=["path"], main_thread=False, timeout=120),
            Tool("file_origins", "Which mod wins a file in the virtual Data folder, and which mods it overrides. Path relative to Data, e.g. 'meshes/x.nif'.",
                 {"path": s}, self.file_origins, ["path"]),
            Tool("get_mod_conflicts", "Loose-file conflicts of one enabled mod: which mods it overrides and which override it, with example files, "
                 "and how many of those files are byte for byte the same in both mods (a conflict that changes nothing in game).",
                 {"name": s, "examples": {"type": "integer"}}, self.get_mod_conflicts, ["name"], main_thread=False, timeout=180),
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
                 "another name, or a mod that replaces another): content kinds (new ones first), files (also inside BSAs; "
                 "'repacked': moved between loose and the mod's BSA, contents not compared, so they still count as rerun "
                 "reasons) and which other mods they win or lose against, plugins and records (overrides by FormID, own records by "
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
                 "CommunityShaders.log, the shader cache, your settings (SettingsUser.json: features off at boot, chosen "
                 "presets, general switches), every installed preset (type, author, version, needed CS version and "
                 "features) with chosen presets that are missing or need a missing feature as problems, and per-weather "
                 "settings by plugin. problems_only keeps features with problems or "
                 "overridden copies. Reads files only.",
                 {"problems_only": b}, self.check_community_shaders, main_thread=False),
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
                 "Windows user name and the computer's name into every .pex: they are replaced with 'anonymous' (and a "
                 "folder path in the source line is cut to the file name) in the scripts this call compiled, unless "
                 "anonymize=false.",
                 {"mod": s, "scripts": names, "all": b, "optimize": b, "allow_downloaded": b, "anonymize": b,
                  "timeout_seconds": {"type": "integer"}},
                 self.compile_papyrus, ["mod"], writes=True, while_open=True, main_thread=False, timeout=MAX_WAIT + 200,
                 ask=self.ask_compile_papyrus),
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
                 self.decompile_papyrus, ["scripts", "into"], writes=True, while_open=True, main_thread=False, timeout=DECOMPILE_TIMEOUT + 120),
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
                 {"plugin": s, "mod": s, "replace": b, "force": b, "dry_run": b}, self.make_seq, ["plugin"], writes=True, while_open=True,
                 main_thread=False, timeout=REFRESH_WAIT + 200),
            Tool("missing_assets", "Meshes and textures that plugin records ask for and that nothing in the virtual Data "
                 "folder provides (loose files and BSAs both count). Only the winning version of each record is checked; "
                 "grouped by the plugin that wins it, with example records (FormID, type, EditorID) and paths. Paths "
                 "Bethesda's own plugins also ask for are only counted. Filters: plugins (only records these win), "
                 "include_official. nif_textures (on by default) adds the textures named inside those meshes, with "
                 "the shader type and slot use; a slot the vanilla shader doesn't read is marked, not dropped (Community "
                 "Shaders may read it). Reads files only; can take a minute.",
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
            Tool("check_large_refs", "Which plugins break Skyrim's large references (the cause of texture flicker "
                 "between full models and their LOD, and of objects vanishing at a distance), by DynDOLOD's rules: "
                 "plugins that aren't masters overriding large references, large references initially disabled "
                 "(directly or through an enable parent), bases that aren't statics, references moved to another cell. "
                 "Per plugin: how many, the worst cells (with Modmapper links) and a fix (whether ESM-flagging it is "
                 "safe). Also whether the system is on in this profile (uLargeRefLODGridSize vs uGridsToLoad) and "
                 "whether DynDOLOD's large reference bugs workarounds look active. Filters: plugins, max_plugins. "
                 "Reads files only.",
                 {"plugins": names, "max_plugins": {"type": "integer"}},
                 self.check_large_refs, main_thread=False, timeout=900),
            Tool("cell_overlaps", "Which world cells two or more enabled plugins edit (as on modmapper.com): per cell, "
                 "the plugins, their mods, the placed references each adds or changes there, whether it changes the "
                 "landscape or the cell record itself (and which fields) or only carries an identical copy, and a "
                 "Modmapper link for cells in Skyrim's main worldspace. Busiest cells first. Filters: plugins (cells these "
                 "touch), worldspace (editor ID, e.g. Tamriel, or 'interior'), interiors (false leaves interior cells "
                 "out), ignore, include_official, include_generated (Occlusion.esp and DynDOLOD's plugins, left out by "
                 "default), min_plugins (default 2), max_cells (default 30). Persistent references (doors, map markers) "
                 "in exterior cells aren't counted. Reads files only.",
                 {"plugins": names, "worldspace": s, "interiors": b, "ignore": names, "include_official": b,
                  "include_generated": b,
                  "min_plugins": {"type": "integer"}, "max_cells": {"type": "integer"}},
                 self.cell_overlaps, main_thread=False, timeout=900),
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
                 {"name": s, "note": s}, self.snapshot, required=["name"], writes=True, while_open=True, main_thread=False, timeout=600),
            Tool("diff_since", "What changed since a snapshot: mods and plugins added, removed, switched on or off, updated, "
                 "moved (relative order) or re-flagged, plugins changed on disk, files whose winning mod changed or whose "
                 "content changed (grouped by mod), and generated outputs now out of date. Without a name: list the "
                 "snapshots. Reads only.",
                 {"name": s, "max_groups": {"type": "integer"}, "examples": {"type": "integer"}},
                 self.diff_since, main_thread=False, timeout=600),
            Tool("share_load_order", "Upload a profile backup to Load Order Library (loadorderlibrary.com): modlist.txt, "
                 "plugins.txt, loadorder.txt and the game INIs. This publishes the user's load order on a website, so ALWAYS ask "
                 "the user first, naming the list, private or public, and the files. backup=<name or start> (default: a fresh "
                 "backup now); update=<slug of one of the user's lists> replaces it (needs the user's Load Order Library token, set in MO2's Moth Priest panel); private "
                 "(default true); expires 3h/24h/3d/1w/perm (default perm with a token, 24h anonymous; an anonymous list can't be deleted, so it can't be perm); "
                 "include_ini (default true). Refused when a file holds a personal path, email, the Windows username or the computer name (a generic one such as "
                 "User or PC isn't looked for).",
                 {"backup": s, "name": s, "description": s, "update": s, "private": b,
                  "expires": {"type": "string", "enum": list(lol.EXPIRES)}, "include_ini": b},
                 self.share_load_order, open_world=True, sends=True, main_thread=False, timeout=180 + 400),
            Tool("backups", "The profile backups made before changes: each holds modlist.txt, plugins.txt, loadorder.txt, "
                 "archives.txt and the game INIs as they were (ready to upload to Load Order Library). compare=<name or "
                 "start of a name> shows what changed since: mods and plugins switched on or off, added, removed or moved, "
                 "and INI lines. Reads only.",
                 {"compare": s}, self.backups, main_thread=False),
            Tool("moth_report", "The Moth Report: a short plain-text report on the build for the user. A verdict first "
                 "(safe to play / play, but read this first / don't play yet), what needs the user (missing masters, "
                 "SKSE plugins or SKSE that don't fit the game, a program from MO2 still running, game-folder "
                 "warnings, MO2's notifications, files in Overwrite, new crash logs), what changed since the last "
                 "report of this profile (mods, plugins, load order, game version, game folder), and the build in one "
                 "line. Quick (seconds). full=true adds The Full Moth Report: outputs, missing meshes and textures, "
                 "scripts, archives, animations, interface, FaceGen, textures and updates on Nexus (minutes; ask the user first). Show "
                 "the user the text as it is. Reads only; keeps the report in the profile folder (remember=false only "
                 "looks).",
                 {"remember": b, "full": b}, self.moth_report, main_thread=False, timeout=1800),
            Tool("check_game_folder", "What lies in the game's own folder and its real Data folder besides the plain game, "
                 "where MO2 doesn't look: files grouped by owner (SKSE, Creation Kit, CKPE, ENB, ReShade, Engine Fixes "
                 "part 2, unknown) with their versions; attention for unknown program files, DLLs Windows loads into "
                 "the game by name, .asi files, an SKSE that doesn't fit the game version, and plugins, SKSE DLLs or "
                 "loose scripts in the real Data folder; and what was added, removed or changed since the last check. "
                 "Reads only; remembers the check in a small file (remember=false only looks).",
                 {"remember": b}, self.check_game_folder, main_thread=False, timeout=300),
            Tool("check_outputs", "Is generated output out of date? For each output mod (name contains 'Output', a LOD "
                 "tool's name, or the names given) made by Pandora, PGPatcher, xLODGen, TexGen, DynDOLOD, lodlite, "
                 "PenguLOD or AnvilLOD: when it was made, enabled mods with relevant files newer than it, whether the "
                 "profile's lists were saved since, missing masters of its plugins, LOD plugins switched off or used "
                 "from an older output, and for Pandora the patches ticked in the last run. lod_setup: two LOD systems "
                 "enabled at once, or an output winning files over the output made from it (with the files they "
                 "share). Reads files only.",
                 {"names": names, "max_mods": {"type": "integer"}}, self.check_outputs, main_thread=False, timeout=900),
            Tool("list_executables", "Executables configured in MO2 (titles usable with run_executable).",
                 {}, self.list_executables),
            Tool("list_runs", "Programs started with run_executable and their status.",
                 {}, self.list_runs, main_thread=False),
            Tool("set_mods_enabled", "Enable or disable mods (left pane checkboxes). Refused when an active plugin would lose a master; break_masters "
                 "true does it anyway.",
                 {"names": names, "enabled": b, "break_masters": b}, self.set_mods_enabled, ["names", "enabled"], writes=True, backs_up=True),
            Tool("set_mod_priority", "Move a mod: give 'priority' (number) or 'after' (place it directly below another mod or "
                 "separator). Refreshes MO2 afterwards so file conflicts are up to date.",
                 {"name": s, "priority": {"type": "integer"}, "after": s}, self.set_mod_priority, ["name"], writes=True, backs_up=True,
                 main_thread=False, timeout=REFRESH_WAIT + 70),
            Tool("set_plugins_enabled", "Enable or disable plugins (right pane checkboxes), and check that plugins.txt says so too (not_saved if not). "
                 "Refused when an active plugin would lose a master; break_masters true does it anyway.",
                 {"names": names, "enabled": b, "break_masters": b}, self.set_plugins_enabled, ["names", "enabled"], writes=True, backs_up=True,
                 main_thread=False),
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
            Tool("run_executable", "Start a program from MO2's list of executables by its title (e.g. 'SSEEdit', 'LOOT') "
                 "with the VFS. Only programs in that list can be started, never a path to another program. MO2 asks "
                 "the user first, showing the command. Returns at once with a run_id. Optional args replace the "
                 "configured arguments.",
                 {"executable": s, "args": names, "cwd": s}, self.run_executable, ["executable"], writes=True, backs_up=True,
                 destructive=True, ask=self.ask_run_executable),
            Tool("wait_for_run", f"Wait (max {MAX_WAIT} s per call) for a started program to finish; refreshes MO2 afterwards unless refresh=false.",
                 {"run_id": {"type": "integer"}, "timeout_seconds": {"type": "integer"}, "refresh": b},
                 self.wait_for_run, ["run_id"], main_thread=False, timeout=MAX_WAIT + 70),
            Tool("loot_sort", "Sort the load order with the standalone LOOT configured in MO2's executables (not MO2's "
                 "built-in sort): runs it with --auto-sort through the VFS (sort, apply, quit), waits, refreshes and "
                 "lists the plugins that moved and LOOT's messages for enabled plugins. dry_run=true sorts nothing and "
                 "shows LOOT's last messages and what its last sort moved.",
                 {"executable": s, "dry_run": b, "timeout_seconds": {"type": "integer"}},
                 self.loot_sort, writes=True, backs_up=True, main_thread=False, timeout=MAX_WAIT + 200, ask=self.ask_loot_sort),
            Tool("install_mod", "Install an archive from the downloads folder (or an absolute path). ONLY after the "
                 "user approved this exact install in chat; MO2 also asks them to confirm. Comes back when done "
                 "(installed mod, install_id), when MO2's FOMOD installer opens (status fomod with its first page: then "
                 "show the user the page, propose options and wait for their OK before calling fomod), when another MO2 "
                 "window waits for the user (status dialog), or after wait_seconds (default 60; then wait_for_install).",
                 {"archive": s, "name": s, "wait_seconds": {"type": "integer"}}, self.install_mod, ["archive"],
                 writes=True, backs_up=True, main_thread=False, timeout=MAX_WAIT + 60),
            Tool("fomod", "Drive the FOMOD installer window of an install started with install_mod. Without "
                 "select/unselect/action it reads the current page. select / unselect: option names on the current page "
                 "(case-insensitive; \"Group/Option\" when a name is in two groups); action: next, back, install (last "
                 "page only) or cancel. NEVER choose an option the user didn't approve in chat. Comes back with the "
                 "next page, or with the install's result after install.",
                 {"install_id": {"type": "integer"}, "select": {"type": "array", "items": s},
                  "unselect": {"type": "array", "items": s}, "action": {"type": "string", "enum": ["next", "back", "install", "cancel"]}},
                 self.fomod_step, ["install_id"], writes=True, while_open=True, on_fomod=True, main_thread=False, timeout=120),
            Tool("wait_for_install", f"Wait (max {INSTALL_WAIT_MAX} s) for an install started with install_mod: its result, or its FOMOD page / open window.",
                 {"install_id": {"type": "integer"}, "timeout_seconds": {"type": "integer"}},
                 self.wait_for_install, ["install_id"], main_thread=False, timeout=MAX_WAIT + 60),
            Tool("download_mod", "Download a Nexus file into MO2's downloads folder through MO2's own Nexus login "
                 "(needs Premium). ONLY after the user approved this exact file (mod name, file name, Nexus page) in "
                 "chat. Get mod_id and file_id with nexus_files. Waits up to wait_seconds (default 300) and returns the "
                 "archive name for install_mod.",
                 {"mod_id": {"type": "integer"}, "file_id": {"type": "integer"}, "wait_seconds": {"type": "integer"}},
                 self.download_mod, ["mod_id", "file_id"], writes=True, while_open=True, main_thread=False, timeout=MAX_WAIT + 70 + 320),
            Tool("wait_for_download", f"Wait (max {MAX_WAIT} s per call) for a download started with download_mod to finish.",
                 {"download_id": {"type": "integer"}, "timeout_seconds": {"type": "integer"}},
                 self.wait_for_download, ["download_id"], main_thread=False, timeout=MAX_WAIT + 70),
            Tool("nexus_files", "A Nexus mod's details (name, version, author, last update, page) and its files with "
                 "the file_id that download_mod needs: main, update and optional files first, newest first; old and "
                 "archived files only with all=true. Also which installed MO2 mods come from this Nexus page, with "
                 "their version and installed file_ids, to spot an update. Reads only public Nexus data through Nexus's "
                 "GraphQL API: no API key, no account. mod_id is the number in the mod page's address.",
                 {"mod_id": {"type": "integer"}, "all": b}, self.nexus_files, ["mod_id"], main_thread=False,
                 open_world=True, timeout=60),
            Tool("check_updates", "Which enabled mods have newer files on Nexus: for each installed Nexus file (from the "
                 "mods' meta.ini), a newer file in the same file group on the mod's Files tab, or the installed file now "
                 "old or archived by its author, or no longer listed. Also part of The Full Moth Report. Information "
                 "only: lists often keep versions on purpose, so never update without the user. Reads only public Nexus "
                 "data (no API key, no account), 25 mods per request; answers are reused for a day unless refresh=true. "
                 "include_disabled=true checks switched-off mods too.",
                 {"refresh": b, "include_disabled": b}, self.check_updates, main_thread=False, open_world=True,
                 timeout=150),
        ]
