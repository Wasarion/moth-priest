"""The health checks: each one reads the whole build as the game sees it and reports what looks wrong
(missing files, textures, meshes, animations, interface files, scripts, archives, tool outputs, Community Shaders,
menus and hotkeys).
"""
from __future__ import annotations

import collections
import datetime
import fnmatch
import json
import os
import struct
import time
from typing import Any, Callable, Mapping

import mobase

from . import (animations, archives, assets, bsa, coverage, dds, fileerrors, gamefolder, hotkeys, interface, menus, nif,
               outputs, pex, records, saves, scripts, swf, vfs)
from .cshaders import ini_version, newer, parse_cs_log, parse_preset, parse_settings, weather_plugin
from .espm import read_plugin
from .mcp import ToolError
from .skse import dll_file_version
from .tools_base import OFFICIAL, ToolsBase, _child_dir, _flag, _unreadable_archives, log

MENU_STATE = "mo2mcp_menus.json"  # in the profile folder: the menus check_menus saw last time



def _count_shader_caches(cache_sources: list[tuple[str, str]], core_dll_time: float) -> list[dict[str, Any]]:
    """Each source's ShaderCache folder: how many files and the newest. Plain file reads, any thread."""
    caches: list[dict[str, Any]] = []
    for name, folder in cache_sources:
        cache_dir = _child_dir(folder, "ShaderCache")
        if cache_dir is None:
            continue
        count, newest = 0, 0.0
        stack = [cache_dir]
        while stack:
            try:
                with os.scandir(stack.pop()) as it:
                    for entry in it:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                stack.append(entry.path)
                            elif entry.is_file():
                                count += 1
                                newest = max(newest, entry.stat().st_mtime)
                        except OSError:
                            continue
            except OSError:
                continue
        cache: dict[str, Any] = {"mod": name, "files": count}
        if count:
            cache["newest"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(newest))
            if core_dll_time and newest < core_dll_time:
                cache["note"] = "older than the installed CommunityShaders.dll"
        caches.append(cache)
    return caches

class ChecksTools(ToolsBase):
    """Tools that look for problems in the build. They change nothing in MO2."""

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
                unreadable.append({"path": path, "owner": src.owner, "error": fileerrors.describe(e)})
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
                bad_configs.append({"path": path, "owner": owner(path), "error": fileerrors.describe(e)[:200]})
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
            result["archives_unreadable"] = _unreadable_archives(index)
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

        # other SKSE plugins' settings files: settings that look like a hotkey, as guesses
        guesses: list[hotkeys.Binding] = []
        for path in sorted(index.files):
            src = index.files[path][0]
            # loose files only: an SKSE plugin reads its settings from disk, never from a BSA
            if hotkeys.guess_here(path) and src.kind != "bsa" and src.size <= hotkeys.GUESS_MAX_BYTES:
                got = files.raw(path)
                if got:
                    guesses += hotkeys.guessed_bindings(path, got[0], files.holder(path) or "?")

        # plain SkyUI menus keep their hotkeys in the save: the menu scripts of the newest save, as guesses too
        save_read = False
        if args.get("save") is None or args.get("save"):
            try:
                save_note = self._save_hotkeys(files, guesses)
            except Exception as e:      # a save this code can't make sense of must not take the whole answer down
                log.warning(f"check_hotkeys: reading the newest save failed: {e!r}")
                save_note = f"reading the newest save failed: {e}"
            save_read = isinstance(save_note, dict)
            result["save"] = save_note if isinstance(save_note, dict) else {"not_read": save_note}

        def shown(b: hotkeys.Binding) -> dict[str, Any]:
            d: dict[str, Any] = {"key": b.combo(), "action": b.action, "mod": b.mod, "context": b.context, "from": b.source}
            if b.key in hotkeys.NO_KEY or b.key.startswith(("key 0x", "vk 0x")):
                d["note"] = "no such key on a normal keyboard (Risa's All In One Menu moves the keys of menus it opens there)"
            return d

        clashes = hotkeys.conflicts(bindings)
        mods_ = [b for b in bindings if b.mod != "Skyrim"]
        result["summary"] = {"conflicts": len(clashes), "mod_hotkeys": len(mods_), "guessed": len(guesses), "game_controls": game}
        result["conflicts"] = [{"key": c["key"], "bindings": [shown(b) for b in c["bindings"]]} for c in clashes]
        result["mod_hotkeys"] = [shown(b) for b in sorted(mods_, key=lambda b: (b.combo().lower(), b.mod.lower()))]
        guessed_rows = []
        for g in sorted(guesses, key=lambda b: (b.combo().lower(), b.mod.lower(), b.source)):
            row: dict[str, Any] = {"key": g.combo(), "setting": g.action, "mod": g.mod, "from": g.source}
            same = [shown(b) for b in bindings if b.combo() == g.combo() and b.key not in hotkeys.NO_KEY]
            if same:
                row["same_key_as"] = same
            guessed_rows.append(row)
        result["guessed_hotkeys"] = guessed_rows
        if show_game:
            result["game_controls"] = [shown(b) for b in bindings[:game]]
        known = ", ".join(k.name for k in hotkeys.KNOWN)
        if save_read:
            result["not_read"] = ("Hotkeys of plain SkyUI menus (no MCM Helper) live in the save and SKSE plugins not in "
                                  f"the known list ({known}) have no known settings: both are guessed "
                                  "(guessed_hotkeys), by name.")
        else:
            result["not_read"] = ("Hotkeys of plain SkyUI menus (no MCM Helper) live in the save, which was not read "
                                  f"here. SKSE plugins not in the known list ({known}) have no known settings: those "
                                  "are only guessed (guessed_hotkeys).")
        result["not_read"] += (" Not read at all: a hotkey an MCM Helper menu keeps in a script property instead of a "
                               "settings file, and the keys of a SkyUI menu that hasn't started in the save.")
        result["note"] = ("Every hotkey from the game's control map (Gameplay keys), MCM Helper menus (keymap options, "
                          "keybinds.json) and known SKSE plugin settings, by key name (DirectInput and Windows key codes "
                          "are both turned into names). conflicts: the same key and modifiers from different places in "
                          "overlapping contexts - global (overlay and tool keys, work everywhere), game, menu (SkyUI's "
                          "inventory keys), photo mode. F13-F24 have no key on a keyboard and never conflict. "
                          "guessed_hotkeys: settings in other SKSE plugins' .ini, .toml and .json files whose name looks "
                          "like a hotkey and whose value is a key code, read as DirectInput codes. Each is a guess: the "
                          "setting may be something else, and a plugin that uses Windows key codes gets the wrong key "
                          "name. Guessed too, from the newest save (save: which one was read, or why none): the hotkeys "
                          "plain SkyUI menus keep there - whole-number variables of a menu's script named like a hotkey, "
                          "shown as 'menu: variable'; a menu that hasn't started in that save is not in it. save=false "
                          "skips the save. Guesses are never counted as conflicts; same_key_as lists the known uses of "
                          "that key. "
                          "game_controls=true lists the game's keys too. Reads only.")
        return result

    def _save_hotkeys(self, files: menus.Files, guesses: list[hotkeys.Binding]) -> dict[str, Any] | str:
        """Add the hotkeys the plain SkyUI menus keep in the newest save to guesses. Returns which save was read,
        or why none was."""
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

        def bases(script: str) -> list[str]:
            chain: list[str] = []
            cur = script.lower()
            while cur and cur in data.definitions and cur not in chain:
                chain.append(cur)
                cur = data.definitions[cur][0]
            return chain

        skip = len(data.members(menus.SKYUI_BASE))
        seen: set[str] = set()
        for ident, script in data.instances.items():
            chain = bases(script)
            # a menu script of SkyUI's own kind. MCM Helper menus are left out: most keep their keys in files,
            # read above (one that ties a key to a script property is read nowhere - not_read says so)
            if script.lower() in seen or menus.SKYUI_BASE not in chain[1:] or menus.HELPER_BASE in chain:
                continue
            seen.add(script.lower())
            members = data.members(script)
            _state, values = data.values.get(ident, ("", []))
            title = next((v for (m, _k), v in zip(members, values) if m.lower() == "::modname_var"), None)
            # a title written as a $KEY is looked up in the translation files; a key nobody translates
            # is no name, so the script's name stands in
            shown_title = menus.translate(title, files.table(script)) if isinstance(title, str) else ""
            menu = shown_title if shown_title and not shown_title.startswith("$") else script
            mod = files.holder(f"scripts\\{script.lower()}.pex") or "?"
            guesses += hotkeys.save_bindings(script, menu, members, values, skip, mod, save_name)
        return {"save": save_name, "player": sv.header.player, "level": sv.header.level}

    def check_menus(self, args: dict[str, Any]) -> Any:
        want_settings = args.get("settings") is not False
        # in read-only mode the check still answers, but keeps no note of the menus it saw (nothing is written)
        remember = args.get("remember") is not False and not self.invoke(lambda: self._on("read_only", False), 30)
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
                unreadable.append({"path": path, "owner": src.owner, "error": fileerrors.describe(e)[:200]})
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
            result["archives_unreadable"] = _unreadable_archives(index)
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
                unreadable.append({"path": path, "owner": srcs[0].owner, "error": fileerrors.describe(e)[:200]})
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
                unreadable.append({"path": path, "owner": src.owner, "error": fileerrors.describe(e)})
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
            result["archives_unreadable"] = _unreadable_archives(index)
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
                unreadable.append({"path": path, "owner": src.owner, "error": fileerrors.describe(e)})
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
            result["archives_unreadable"] = _unreadable_archives(index)
        result["note"] = ("Every texture the game sees (loose and in BSAs), by the mod or archive that wins it, largest "
                          "estimated video memory first. vram_bytes is an estimate from the header (all mip levels, six "
                          "faces for cubemaps). Flags (textures\\ only; not for generated LOD, terrain, facegen or flowmap "
                          "textures, nor for the base game's and Creation Club archives): uncompressed_large (uncompressed, "
                          "over 2048), no_mipmaps (over 256, not interface), not_power_of_two, normal_map_format (a _n map "
                          "in BC4/BC5 has only one or two channels). Only the 148-byte header is read. Reads only.")
        return result

    def vanilla_assets(self, args: dict[str, Any]) -> Any:
        kind = str(args.get("kind") or "textures").lower()
        if kind not in ("textures", "meshes", "both"):
            raise ToolError("kind is 'textures' (default), 'meshes' or 'both'.")
        kinds = ("textures", "meshes") if kind == "both" else (kind,)
        pattern = vfs.norm(str(args.get("path") or ""))
        depth = max(1, int(args.get("depth") or 3))
        max_groups = max(1, int(args.get("max_groups") or 30))
        n_examples = max(0, int(args["examples"])) if args.get("examples") is not None else 3
        inp = self.invoke(self._vfs_input, 60)
        index = vfs.build(inp)
        base = {n.lower() for n in vfs.game_archives(inp.game_ini)}
        # Bethesda's own archives: the base game's and those of the Creation Club plugins. A copy from any of them is
        # "vanilla"; which files are counted at all is the base game's, plus the Creation Club's when asked for.
        official = base | {p.lower() for p in inp.plugins if OFFICIAL.match(p)}
        if args.get("creation_club"):
            base = official
        groups, still, skipped = coverage.survey(index.files, base, kinds, pattern, depth, bool(args.get("include_generated")),
                                                 official)
        # the size of each texture still vanilla, from its header; the files named as examples, in path order
        sizes: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
        examples: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
        no_size: collections.Counter[str] = collections.Counter()
        unreadable: list[dict[str, str]] = []
        cache: dict[str, dict[str, Any]] = {}
        for path, src in sorted(still, key=lambda item: item[0]):
            name = coverage.folder(path, depth)
            row = {"path": path}
            if path.endswith(".dds"):
                try:
                    info = dds.read_header(vfs.read(inp, path, src, cache, limit=dds.HEADER_BYTES))
                except (OSError, KeyError, ValueError) as e:
                    unreadable.append({"path": path, "owner": src.owner, "error": fileerrors.describe(e)})
                    no_size[name] += 1
                else:
                    sizes[name][coverage.size_label(info.width, info.height)] += 1
                    row["size"] = f"{info.width}x{info.height}"
            if len(examples[name]) < n_examples:
                examples[name].append(row | {"archive": os.path.basename(src.archive or "")})
        rows = []
        for g in sorted(groups.values(), key=lambda g: (-g.vanilla, g.folder)):
            row_out: dict[str, Any] = {"folder": g.folder, "files": g.files, "vanilla": g.vanilla, "replaced": g.replaced,
                                       "replaced_percent": coverage.percent(g.replaced, g.files)}
            if g.by:
                row_out["replaced_by"] = dict(g.by.most_common(3))
                if len(g.by) > 3:
                    row_out["replaced_by_more_mods"] = len(g.by) - 3
            if sizes[g.folder]:
                row_out["vanilla_sizes"] = {label: sizes[g.folder][label] for label in coverage.SIZE_ORDER if sizes[g.folder][label]}
            if no_size[g.folder]:
                row_out["size_unknown"] = no_size[g.folder]
            if examples[g.folder]:
                row_out["examples"] = examples[g.folder]
            rows.append(row_out)
        total = sum(g.files for g in groups.values())
        replaced = sum(g.replaced for g in groups.values())
        result: dict[str, Any] = {"summary": {"base_game_files": total, "replaced": replaced, "vanilla": total - replaced,
                                              "replaced_percent": coverage.percent(replaced, total)},
                                  "groups": rows[:max_groups]}
        if skipped:
            result["summary"]["left_out"] = {c: skipped[c] for c in coverage.LEFT_OUT_ORDER if skipped[c]}
        if len(rows) > max_groups:
            result["more_groups"] = len(rows) - max_groups
        if unreadable:
            result["unreadable"] = unreadable[:20]
            if len(unreadable) > 20:
                result["more_unreadable"] = len(unreadable) - 20
        if index.unreadable:
            result["archives_unreadable"] = _unreadable_archives(index)
        if not total:
            result["note"] = ("No base-game file of this kind matched. path is a folder ('textures/architecture') or a * "
                              "glob, or one file; textures are .dds files under textures, meshes .nif files under meshes.")
            return result
        result["note"] = ("The textures (.dds) or meshes (.nif) in the base game's own archives, by folder; folders with "
                          "the most files still vanilla first. vanilla: the game still uses the base game's copy. "
                          "replaced: a mod wins that path, loose or from a BSA its plugin loads (replaced_by: who wins "
                          "most - a mod's name, or the plugin that loads its BSA). A copy from a Creation Club archive "
                          "is Bethesda's too and counts as vanilla. vanilla_sizes: the longer side of the textures still "
                          "vanilla (size_unknown: headers that could not be read, see unreadable). Files in an archive "
                          "named in archives_unreadable are missing from every count. Limits: a mod "
                          "that adds new files and points records at them leaves the old file 'vanilla' though the game "
                          "may no longer show it; a mod that replaces a file with a fixed or identical copy (the "
                          "Unofficial Patch) counts as replaced. Left out (summary.left_out) unless "
                          "include_generated=true: each NPC's generated face (facegen), LOD and distant-terrain files "
                          "(lod; xLODGen, TexGen and DynDOLOD make those), and the developers' test files (test). "
                          "Creation Club archives only with creation_club=true. Use path and depth to look closer at "
                          "one folder. Reads only.")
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
            raise ToolError(f"Could not read '{rel}' from {src.owner}: {fileerrors.describe(e)}") from e

        def texture(t: nif.TexSlot) -> dict[str, Any]:
            path = assets.asset_path(t.path.encode("cp1252", "replace"), "textures")
            win = index.files.get(path)
            row: dict[str, Any] = {"slot": t.slot, "path": path, "status": win[0].owner if win else "missing"}
            _shader, use, reads = nif.texture_use(mesh, t)
            if use is not None:
                row.update(use=use, vanilla_reads=reads)
            return row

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

    def check_community_shaders(self, args: dict[str, Any]) -> Any:
        """The tool (worker thread): what MO2 knows is read on its GUI thread, then the shader cache, thousands of
        small files, is counted here so MO2 doesn't pause for it."""
        result = self.invoke(lambda: self._cs_check(args | {"_cache_later": True}), 60)
        cache_sources, core_dll_time = result.pop("_cache_todo", ([], 0.0))
        caches = _count_shader_caches(cache_sources, core_dll_time)
        if caches:  # in its old place, before the settings
            ordered: dict[str, Any] = {}
            for key, value in result.items():
                if key == "settings":
                    ordered["shader_cache"] = caches
                ordered[key] = value
            result = ordered if "shader_cache" in ordered else result | {"shader_cache": caches}
        return result

    def _cs_check(self, args: dict[str, Any]) -> Any:
        """check_community_shaders on MO2's GUI thread. With _cache_later the shader cache is not counted: the
        folders to count go back as _cache_todo. With _skip_cache (the Moth Report) it is left out."""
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
        if core is None:  # with feature files enabled (CS switched off entirely is handled below)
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
        if core is None and not copies:
            # Nothing of CS is enabled: the log, settings and presets are left from another profile, so say just that.
            note = ("Community Shaders isn't enabled in this profile (its DLL is only in switched-off mods)." if dll_copies
                    else "Community Shaders isn't installed (no CommunityShaders.dll in any mod).")
            off: dict[str, Any] = {"core": {"mod": None, "dll_copies": dll_copies, "note": note},
                                   "summary": {"features": 0, "loaded_last_start": 0, "problems": 0},
                                   "features": [], "presets": [], "weathers": []}
            if not log:
                off["core"]["log"] = f"not found: {log_path}"
            return off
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
        cache_sources = [(n, f) for n, f, on in sources if on] + [("(Overwrite)", self.org.overwritePath())]
        if args.get("_skip_cache"):  # the Moth Report: thousands of cache files aren't worth the time
            cache_sources = []
        caches = [] if args.get("_cache_later") else _count_shader_caches(cache_sources, core_dll_time)

        # -- the user's settings, presets and per-weather files (SKSE/Plugins/CommunityShaders/...)
        folders = {name: folder for name, folder, _ in sources}
        enabled_folders = [folder for _, folder, on in sources if on]
        cs_dir = ("SKSE", "Plugins", "CommunityShaders")

        def winning_file(parts: tuple[str, ...]) -> tuple[str, str] | None:
            """(mod, path) of the file that wins in the virtual Data folder, matched case-insensitively."""
            mod = origin(os.path.join(*parts))
            folder = _child_dir(folders[mod], *parts[:-1]) if mod in folders else None
            if mod is None or folder is None:
                return None
            name = next((f for f in os.listdir(folder) if f.lower() == parts[-1].lower()), None)
            return (mod, os.path.join(folder, name)) if name else None

        settings: dict[str, Any]
        found = winning_file(cs_dir + ("SettingsUser.json",))
        if found is None:
            settings = {"note": "not found: Community Shaders writes SettingsUser.json when something is changed in "
                                "its menu in game"}
        else:
            settings = {"mod": found[0], "written": fmt(os.path.getmtime(found[1]))}
            try:
                with open(found[1], encoding="utf-8-sig") as f:
                    settings.update(parse_settings(f.read()))
            except (OSError, ValueError) as e:
                settings["error"] = f"could not be read: {e}"
        off_at_boot = {f.lower() for f in settings.get("off_at_boot", [])}
        chosen = {i.lower(): "baseline" for i in settings.get("baseline", [])}
        if settings.get("active"):
            chosen[str(settings["active"]).lower()] = "active"
        installed = {r["feature"].lower() for r in rows if "mod" in r}
        cs_version = (log.version if log else None) or settings.get("version") or None

        preset_files: dict[str, tuple[str, str]] = {}  # lower "id/file" -> (id, file) as first found
        weather_files: dict[str, str] = {}             # lower file name -> file name
        for folder in enabled_folders:
            presets_dir = _child_dir(folder, *cs_dir, "Presets")
            if presets_dir is not None:
                for pack in sorted(os.listdir(presets_dir)):
                    pack_dir = os.path.join(presets_dir, pack)
                    if os.path.isdir(pack_dir):
                        for f in sorted(os.listdir(pack_dir)):
                            if f.lower().endswith(".json"):
                                preset_files.setdefault(f"{pack}/{f}".lower(), (pack, f))
            weathers_dir = _child_dir(folder, *cs_dir, "Weathers")
            if weathers_dir is not None:
                for f in sorted(os.listdir(weathers_dir)):
                    if weather_plugin(f):
                        weather_files.setdefault(f.lower(), f)
        presets: list[dict[str, Any]] = []
        for pack, f in preset_files.values():
            won = winning_file(cs_dir + ("Presets", pack, f))
            if won is None:
                continue
            row = {"id": pack, "mod": won[0]}
            try:
                with open(won[1], encoding="utf-8-sig") as fh:
                    row.update(parse_preset(fh.read()))
            except (OSError, ValueError) as e:
                row["error"] = f"could not be read: {e}"
                presets.append(row)
                continue
            if pack.lower() in chosen:
                row["chosen"] = chosen[pack.lower()]
            trouble = [f"needs {feat}, which isn't installed" for feat in row["requires"] if feat.lower() not in installed]
            trouble += [f"needs {feat}, which is switched off at boot in your settings" for feat in row["requires"]
                        if feat.lower() in installed and feat.lower() in off_at_boot]
            if newer(row["cs_version"], cs_version):
                trouble.append(f"was made for Community Shaders {row['cs_version']} (installed: {cs_version})")
            if trouble and row.get("chosen"):
                problems.extend(f"The chosen {row['chosen']} preset '{row['name'] or pack}' {t}." for t in trouble)
            elif trouble:
                row["note"] = "; ".join(trouble)
            presets.append(row)
        presets.sort(key=lambda r: (r.get("chosen") is None, str(r.get("name") or r["id"]).lower()))
        for pack_id, kind in chosen.items():
            if not any(r["id"].lower() == pack_id for r in presets):
                name = next((i for i in settings.get("baseline", []) + [settings.get("active", "")] if i.lower() == pack_id), pack_id)
                problems.append(f"The chosen {kind} preset '{name}' isn't installed (no Presets\\{name} folder in an "
                                "enabled mod).")
        pl = self.org.pluginList()
        loaded = {p.lower() for p in pl.pluginNames() if pl.state(p) == mobase.PluginState.ACTIVE}
        per_plugin: dict[str, int] = collections.Counter(weather_plugin(f) or "" for f in weather_files.values())
        weathers = [{"plugin": p, "files": n, "in_load_order": p.lower() in loaded}
                    for p, n in sorted(per_plugin.items(), key=lambda x: x[0].lower())]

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
        if args.get("_cache_later"):
            result["_cache_todo"] = (cache_sources, core_dll_time)
        result["settings"] = settings
        result["presets"] = presets
        result["weathers"] = weathers
        return result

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
            result["archives_unreadable"] = _unreadable_archives(index)
        if args.get("nif_textures", True):
            cache: dict[str, dict[str, Any]] = {}
            # the base game's archives, and those of Bethesda's plugins (Creation Club)
            game = {n.lower() for n in vfs.game_archives(inp.game_ini)} | {p.lower() for p in inp.plugins if OFFICIAL.match(p)}

            def read_nif(p: str, src: vfs.Source) -> bytes:
                return vfs.read(inp, p, src, cache)

            textures, bad_nifs = assets.nif_textures(meshes, index, read_nif, game, include_official)
            ngroups: dict[str, dict[str, Any]] = {}
            n_missing = n_vanilla = n_unread = 0
            for mesh_path, (owner, slots) in textures.items():
                base: set[str] | None = None
                for slot, tex, (shader, use, reads) in slots:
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
                    if reads is False:  # still counted: Community Shaders may read the slot
                        n_unread += 1
                        g["vanilla_unread"] = g.get("vanilla_unread", 0) + 1
                    if len(g["examples"]) < n_examples:
                        row: dict[str, Any] = {"nif": mesh_path, "slot": slot, "path": tex}
                        if shader is not None:
                            row.update(shader=shader, use=use, vanilla_reads=reads)
                        g["examples"].append(row)
            nrows = sorted(ngroups.values(), key=lambda g: (-g["missing"], g["mod"]))
            for g in nrows:
                g["nifs"], g["files"] = len(g["nifs"]), len(g["files"])
            section: dict[str, Any] = {"nifs_read": len(textures), "missing": n_missing, "vanilla_missing": n_vanilla,
                                       "groups": nrows[:max_groups]}
            if n_unread:
                section["vanilla_unread"] = n_unread
            if len(nrows) > max_groups:
                section["more_groups"] = len(nrows) - max_groups
            if bad_nifs:
                section["unreadable_nifs"] = bad_nifs
            result["nif_textures"] = section
        result["note"] = ("Meshes and textures that the winning version of a record asks for and that no loose file or BSA "
                          "provides, grouped by the plugin that wins the record ('missing': record fields, 'files': different files). vanilla_missing: missing paths Bethesda's own "
                          "plugins ask for too (counted, not listed). nif_textures: textures named inside the winning copy of each mesh "
                          "those records use, grouped by the mod that ships the mesh (meshes from the game's own archives "
                          "are skipped unless include_official); each example names the lighting shader type and what "
                          "the slot is for, and vanilla_reads=false (counted in vanilla_unread) marks a slot the vanilla "
                          "shader of that type doesn't read: still counted, as Community Shaders may read it "
                          "(Extended Materials, True PBR). Look a record "
                          "up in xEdit by its FormID, or in game with DevBench. Reads files only.")
        return result

    def check_game_folder(self, args: dict[str, Any]) -> Any:
        remember = args.get("remember", True) is not False and not self.invoke(lambda: self._on("read_only", False), 30)

        def collect() -> tuple[str, str, str, str]:
            game = self.org.managedGame()
            return (game.gameDirectory().absolutePath(), game.dataDirectory().absolutePath(), game.gameVersion(),
                    game.binaryName())

        game_dir, data_dir, mo2_version, binary = self.invoke(collect, 60)
        found = gamefolder.scan(game_dir, data_dir, mo2_version, binary)
        state = found.pop("state")
        before = gamefolder.load(game_dir)
        attention = found["attention"]
        if before is None:
            since: dict[str, Any] = {"first_check": True}
        else:
            since = {"since": time.strftime("%Y-%m-%d %H:%M", time.localtime(before.get("when", 0)))}
            since |= gamefolder.changes(before, state)
            was, now = before.get("game_version", ""), state.get("game_version", "")
            if was and now and was != now:
                attention.insert(0, f"The game changed from {was} to {now} since the last check: SKSE and SKSE "
                                    "plugins must fit the new version.")
        if remember:
            try:
                gamefolder.save(game_dir, state)
            except OSError as e:
                log.warning(f"check_game_folder: could not remember this check: {e}")
                remember = False
        return {"game_folder": game_dir, "game_version": found["game_version"], "attention": attention,
                "groups": found["groups"], "data_folder": {"path": data_dir, "outside_mo2": found["data_outside_mo2"]},
                "changes_since": since, "remembered": remember,
                "note": ("Reads only: nothing is moved, renamed or deleted. Owners are judged from file names and the "
                         "version information inside program files, which any file can claim: a guide, not proof. "
                         "Files in the game folder and the real Data folder are used in every profile, whatever MO2 "
                         "shows. Creation Kit material in Data (Source, Scripts.zip, DialogueViews, ShaderCache) is "
                         "listed for information. The check is remembered in the user's Moth Priest folder (a small "
                         "file), so the next one shows what changed; remember=false only looks.")}

    def check_outputs(self, args: dict[str, Any]) -> Any:
        names = args.get("names")
        max_mods = max(1, int(args.get("max_mods", 15)))

        def collect() -> tuple[list[tuple[str, str, bool]], list[str] | None, list[str], str, dict[str, str]]:
            ml = self.org.modList()
            pl = self.org.pluginList()
            mods = []
            for name in self._mods_in_order():
                mod = ml.getMod(name)
                if not mod.isSeparator():
                    mods.append((name, mod.absolutePath(), _flag(ml.state(name), mobase.ModState.ACTIVE)))
            chosen = [self._mod_name(n) for n in names] if names else None
            enabled = sorted((p for p in pl.pluginNames() if pl.state(p) == mobase.PluginState.ACTIVE), key=pl.priority)
            origins = {p.lower(): pl.origin(p) for p in pl.pluginNames()  # which mod's copy of LOD plugins is used
                       if p.lower().startswith("dyndolod") or p.lower() in outputs.GENERATED}
            return mods, chosen, enabled, self.org.profilePath(), origins

        mods, chosen, enabled_plugins, profile_dir, origins = self.invoke(collect, 60)
        kinds = {n: outputs.detect_kind(path, n) for n, path, _ in mods
                 if "output" in n.lower() or outputs.named_kind(n) is not None}
        if chosen is not None:
            kinds |= {n: outputs.detect_kind(path, n) for n, path, _ in mods if n in chosen}
        targets = chosen if chosen is not None else list(kinds)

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
                                    "not recognized as Pandora, PGPatcher, xLODGen, TexGen, DynDOLOD, lodlite, "
                                    "PenguLOD or AnvilLOD output"})
                continue
            made[name] = (kind, t)

        # One pass over every enabled mod, keeping only files newer than the oldest output.
        oldest = min((t for k, t in made.values() if k not in outputs.SELF_UPDATING), default=None)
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
            for other, files in (newer.items() if kind not in outputs.SELF_UPDATING else ()):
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
            saved = [f for f in watch_files if profile_times.get(f, 0) > since + outputs.GRACE
                     and kind not in outputs.SELF_UPDATING]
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
                    row.setdefault("plugins", []).append({"plugin": entry, "error": fileerrors.describe(e)})
                    continue
                prow: dict[str, Any] = {"plugin": entry}
                missing = [m for m in info.masters if m.lower() not in plugin_set]
                if missing:
                    prow["missing_masters"] = missing
                    reasons.append(f"{entry} needs master(s) that are not enabled: {', '.join(missing)}")
                lod_plugin = entry.lower().startswith("dyndolod") or entry.lower() in outputs.GENERATED
                if entry.lower() in position:
                    after = enabled_plugins[position[entry.lower()] + 1:]
                    if after and entry.lower() == "dyndolod.esp":  # it should load after what it covers
                        prow["plugins_loading_after"] = after
                    used = origins.get(entry.lower())
                    if enabled and lod_plugin and used and used != name:
                        prow["copy_in_use_from"] = used
                        reasons.append(f"the game uses {entry} from {used}, not this output's own copy: the LOD files "
                                       "and the plugin come from different runs (switch the older output off)")
                else:
                    prow["enabled"] = False
                    if enabled and lod_plugin and entry.lower() != "occlusion.esp":
                        reasons.append(f"{entry} is switched off in the plugin list, but this output's LOD needs it")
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

            if kind in outputs.SELF_UPDATING and not reasons:
                row["verdict"] = "rebuilds itself before each game start"
            elif reasons:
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
        priority = {n: i for i, (n, _, _) in enumerate(mods)}
        setup = outputs.lod_setup([(n, k, priority[n], paths[n][0]) for n, (k, _) in made.items() if paths[n][1]])
        if setup:
            result["lod_setup"] = setup
        if not_checked:
            result["not_checked"] = not_checked
        result["note"] = ("Compares file times only: a newer file means 'look again', not that the output is wrong. "
                          "Disabled mods are ignored. lod_setup checks how the enabled LOD outputs fit together: one "
                          "LOD system, and each output winning the files of the ones it is made from. It never reruns "
                          "anything.")
        return result
