"""Files and conflicts: which mod wins a file or a record, what two mods' files and records have in common, a patch
plan for xEdit, and what swapping one mod for another would change.

get_mod_conflicts follows the approach of Antiarc123's "MCP - MO2" plugin (Nexus Mods site mod 2549,
GPL-3.0-or-later). Marking copies that are byte for byte the same (a conflict that changes nothing in game) is an idea
from houseCARL (Avick3110, Nexus 181738); no code was taken.
"""
from __future__ import annotations

import collections
import fnmatch
import os
import re
import time
from typing import Any

import mobase
from PyQt6.QtCore import QSettings

from . import cells, largerefs, modcompare, outputs, patches, pex, records, saves, skseinfo, toollogs, vfs
from .mcp import ToolError
from .skse import dll_file_version, parse_skse_log
from .tools_base import OFFICIAL, ToolsBase, _flag, _unreadable_archives, _walk_visible, log


COMPARE_LIMIT = 512 * 1024 * 1024  # bytes: a bigger file is not compared (same_as_winner / identical left out)
COMPARE_BUDGET = 2 * 1024 * 1024 * 1024  # bytes read in all by one get_mod_conflicts call before it stops comparing


def same_loose(a: str, b: str) -> bool | None:
    """Whether two loose files hold the same bytes: False at once when the sizes differ; None when either can't be
    read or is past COMPARE_LIMIT."""
    try:
        size = os.path.getsize(a)
        if size != os.path.getsize(b):
            return False
        if size > COMPARE_LIMIT:
            return None
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                x, y = fa.read(1 << 20), fb.read(1 << 20)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return None


class FilesTools(ToolsBase):
    """Tools about who wins what. Only build_patch writes anything (a plan and an xEdit script)."""

    SCRIPT_NAME = "Step - Apply Patch Plan.pas"
    SCRIPT_MARK = "{ mo2-mcp: Step - Apply Patch Plan"

    def file_origins(self, args: dict[str, Any]) -> Any:
        rel = str(args["path"]).replace("/", "\\").lstrip("\\")
        if rel.lower().startswith("data\\"):
            rel = rel[5:]
        origins = list(self.org.getFileOrigins(rel))
        if not origins:
            raise ToolError(f"'{rel}' is not in the virtual Data folder.")
        return {"path": rel, "winner": origins[0], "also_provided_by": origins[1:], "resolved": self.org.resolvePath(rel)}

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
        cache: dict[str, Any] = {}

        def same(p: str, win: vfs.Source, other: vfs.Source) -> bool | None:
            if win.kind != "bsa" and other.kind != "bsa":
                if win.size != other.size:
                    return False
            if max(win.size, other.size) > COMPARE_LIMIT:
                return None
            try:
                return vfs.read(inp, p, win, cache) == vfs.read(inp, p, other, cache)
            except (OSError, KeyError, ValueError):
                return None

        def match(p: str) -> dict[str, Any]:
            win, *rest = index.files[p]
            overridden = []
            for x in rest:
                row = show(x)
                same_ = same(p, win, x)
                if same_ is not None:
                    row["same_as_winner"] = same_
                overridden.append(row)
            return {"path": p, "winner": show(win), "overridden": overridden}

        result: dict[str, Any] = {"matches": [match(p) for p in paths[:limit]]}
        if len(paths) > limit:
            result["more"] = len(paths) - limit
        if any(m["overridden"] for m in result["matches"]):
            result["note"] = ("same_as_winner: whether a losing copy holds exactly the winner's bytes (true: that "
                              "conflict changes nothing in game). Left out for a copy that couldn't be read or is over "
                              f"{COMPARE_LIMIT // (1024 * 1024)} MB.")
        if index.unreadable:
            result["archives_unreadable"] = _unreadable_archives(index)
        return result

    def get_mod_conflicts(self, args: dict[str, Any]) -> Any:
        examples = min(max(0, int(args.get("examples", 5))), 100)

        def collect() -> dict[str, Any]:  # every MO2 call, on MO2's GUI thread
            ml = self.org.modList()
            name = self._mod_name(args["name"])
            mod = ml.getMod(name)
            if mod.isSeparator():
                raise ToolError(f"'{name}' is a separator.")
            if not _flag(ml.state(name), mobase.ModState.ACTIVE):
                raise ToolError(f"'{name}' is disabled. MO2 only tracks conflicts of enabled mods.")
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
            others = set(beats) | set(loses)
            return {"name": name, "root": root, "priority": ml.priority(name), "checked": checked, "unique": unique,
                    "truncated": truncated, "beats": beats, "loses": loses,
                    "priorities": {k: ml.priority(k) if k in known else None for k in others},
                    "folders": {k: ml.getMod(k).absolutePath() for k in others if k in known},
                    "data": self.org.managedGame().dataDirectory().absolutePath()}

        c = self.invoke(collect, 120)
        folders = dict(c["folders"], data=c["data"])
        budget = [COMPARE_BUDGET]
        skipped = [0]

        def identical(other: str, files: list[str]) -> int | None:
            folder = folders.get(other)
            if folder is None:
                return None
            n = 0
            for f in files:
                a, b = os.path.join(c["root"], *f.split("/")), os.path.join(folder, *f.split("/"))
                try:
                    size = os.path.getsize(a)
                except OSError:
                    continue
                if budget[0] < 2 * size:
                    skipped[0] += 1
                    continue
                same_ = same_loose(a, b)
                if same_ is not False:
                    budget[0] -= 2 * size
                n += same_ is True
            return n

        def summary(d: dict[str, list[str]]) -> list[dict[str, Any]]:
            rows = sorted(d.items(), key=lambda kv: (-len(kv[1]), kv[0].lower()))
            out = []
            for k, v in rows:
                row: dict[str, Any] = {"mod": k, "priority": c["priorities"].get(k), "files": len(v)}
                same_ = identical(k, v)
                if same_ is not None:
                    row["identical"] = same_
                row["examples"] = v[:examples]
                out.append(row)
            return out

        result: dict[str, Any] = {
            "mod": c["name"],
            "priority": c["priority"],
            "files_checked": c["checked"],
            "truncated": c["truncated"],
            "files_without_conflict": c["unique"],
            "overrides": summary(c["beats"]),
            "overridden_by": summary(c["loses"]),
            "note": "Loose files only, without files MO2 hides (.mohidden); BSA contents are not compared. 'data' means "
                    "the game's own Data folder. identical: of those files, how many are byte for byte the same in both "
                    "mods (that part of the conflict changes nothing in game; file_winner compares BSA copies too).",
        }
        if skipped[0]:
            result["identical_not_compared"] = skipped[0]
        return result

    def _patch_steps(self, patch: str, problems: list[patches.Check]) -> list[str]:
        """The MO2 steps a verified patch still needs, and only those: listing, switching on, loading after its winners."""
        def state() -> str:
            pl = self.org.pluginList()
            listed = {p.lower(): p for p in pl.pluginNames()}
            name = listed.get(patch.lower())
            if name is None:
                return "missing"
            return "active" if pl.state(name) == mobase.PluginState.ACTIVE else "inactive"

        where = self.invoke(state, 30)
        if where == "missing":
            return [f"'{patch}' isn't in MO2's plugin list: save it in xEdit (it goes to the mod set as xEdit's output), "
                    "make sure that mod is enabled, then verify again."]
        if where == "inactive":
            return [f"Switch on '{patch}' in the plugin list (set_plugins_enabled), then verify again."]
        later = sorted({c.problem.split(": ", 1)[1] for c in problems if c.problem.startswith("not winning: ")}, key=str.lower)
        if later:
            names = ", ".join(f"'{n}'" for n in later)
            return [f"Move '{patch}' below {names} in the load order (set_plugin_priority, or a LOOT rule), then verify again."]
        return []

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
                    "order": list(ml.allModsByProfilePriority()), "vfs": vfs_in,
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

        # A removed file matters to the game only where the old mod's copy won: a higher mod still giving the file
        # after the swap means nothing changes in game for it.
        old_place = priority.get(st["old"], -1)

        def old_won(rel: str) -> bool:
            sources = index.files.get(vfs.norm(rel), [])
            top = sources[0] if sources else None
            if top is None:
                return True  # nothing gives the file any more
            if old_files[rel].bsa:
                return top.kind == "bsa"  # any loose copy beat the old mod's archive
            return not (top.kind == "overwrite" or (top.kind == "mod" and priority.get(top.owner, -1) > old_place))
        conflicts, game_files = [], 0
        seen_in_game = [rel for rel in diff_files["removed"] if old_won(rel)]
        for rel in diff_files["added"] + diff_files["changed"] + diff_files["repacked"]:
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
        dlls = {"old": old_files, "new": new_files}
        dll_names = {side: {r.rsplit("/", 1)[-1]: e for r, e in files.items() if r.startswith("skse/plugins/")
                            and r.count("/") == 2 and r.endswith(".dll") and e.path}  # SKSE loads only these
                     for side, files in dlls.items()}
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

    def cell_overlaps(self, args: dict[str, Any]) -> Any:
        focus = self._plugin_names_lower(args.get("plugins"))
        ignore = self._plugin_names_lower(args.get("ignore"))
        want_world = str(args.get("worldspace") or "").strip().lower()
        interiors = args.get("interiors") is not False
        min_plugins = max(2, int(args.get("min_plugins") or 2))
        max_cells = int(args.get("max_cells") or 30)
        include_official = bool(args.get("include_official"))
        include_generated = bool(args.get("include_generated"))

        sources, origin, unreadable = self._plugin_sources(ignore)
        res = cells.find_overlaps(sources, include_official, min_plugins, include_generated)
        rows: list[dict[str, Any]] = []
        itm: list[dict[str, str]] = []
        by_world: collections.Counter[str] = collections.Counter()
        for c in res.cells:
            names = [sources[t.plugin].name for t in c.touches]
            if focus and not any(n.lower() in focus for n in names):
                continue
            master = res.masters.get(c.key)
            any_version = master or next((res.versions[(t.plugin, c.key)] for t in c.touches
                                          if (t.plugin, c.key) in res.versions), None)
            edid = any_version.edid if any_version else ""
            row: dict[str, Any] = {}
            if c.world is None:
                if not interiors or (want_world and want_world not in ("interior", "interiors")):
                    continue
                world = "interiors"
                row["cell"] = edid or cells.label(res.scan, c.key)
                row["interior"] = True
            else:
                world = res.world_names.get(c.world) or cells.label(res.scan, c.world)
                if want_world and world.lower() != want_world:
                    continue
                xy = cells.grid(any_version)
                row["cell"] = f"{world} {xy[0]},{xy[1]}" if xy else f"{world} {cells.label(res.scan, c.key)}"
                if edid:
                    row["editor_id"] = edid
                if xy and world.lower() == cells.MODMAPPER_WORLD:
                    row["modmapper"] = cells.modmapper_cell(*xy)
            notes, same_as_masters = cells.record_notes(c, res, sources)
            touches = []
            for t in c.touches:
                entry: dict[str, Any] = {"plugin": sources[t.plugin].name, "mod": origin.get(sources[t.plugin].name)}
                note = notes.get(t.plugin)
                has_content = bool(t.refs_new or t.refs_changed or t.land or t.navmesh)
                if note is None:
                    entry["cell_record"] = "not found"
                elif t.plugin in same_as_masters and not has_content:
                    entry["cell_record"] = ("same as its masters' copy, nothing else (an ITM by xEdit's rules; clean "
                                            "only if LOOT or the mod's author says so)"
                                            + (f"; in game it {note}" if note else ""))
                    itm.append({"plugin": entry["plugin"], "cell": row["cell"]})
                elif note:
                    entry["cell_record"] = note
                else:
                    entry["cell_record"] = "identical copy"
                entry["refs_new"] = t.refs_new
                entry["refs_changed"] = t.refs_changed
                if t.land:
                    entry["landscape"] = True
                if t.navmesh:
                    entry["navmeshes"] = t.navmesh
                touches.append(entry)
            row["plugins"] = touches
            row["count"] = len(touches)
            row["_heavy"] = sum(1 for e in touches if e.get("landscape") or "changed:" in e["cell_record"]
                                or "reverts" in e["cell_record"])
            rows.append(row)
            by_world[world] += 1
        rows.sort(key=lambda r: (-r["count"], -r["_heavy"], r["cell"]))
        for r in rows:
            del r["_heavy"]
        unreadable.extend({"plugin": name, "error": f"{n} record(s) could not be read (damaged data); the rest was checked."}
                          for name, n in res.scan.errors.items())
        result: dict[str, Any] = {
            "plugins_scanned": sum(1 for s in sources if include_official or not s.official) - len(res.left_out),
            "cells_edited": res.cells_edited,
            "cells_shared": len(rows),
            "shared_by_worldspace": dict(by_world.most_common()),
            "cells": rows[:max_cells],
        }
        if len(rows) > max_cells:
            result["more_cells"] = len(rows) - max_cells
        if itm:
            result["itm_copies"] = {"count": len(itm), "plugins": sorted({x["plugin"] for x in itm}), "examples": itm[:10]}
        if res.left_out:
            result["left_out"] = {"plugins": res.left_out, "why": "made by LOD tools from the whole load order; they carry "
                                  "almost every exterior cell (include_generated: true counts them)"}
        if unreadable:
            result["unreadable"] = unreadable
        result["note"] = ("A plugin 'edits' a cell when it carries the cell, as on Modmapper: to place, move or remove "
                          "anything there (references, landscape, navmesh) it must. Sharing a cell is often fine (one mod "
                          "adds a tree, another a house); look closer where several plugins change the landscape or the "
                          "cell record itself (lighting, water, ...), and check the spot in game or in xEdit. "
                          "cell_record compares each plugin's copy of the cell record with the plugin before it (Bethesda's "
                          "own included) and with the master: 'new' (it adds the cell), 'changed: <fields>' (its own "
                          "change), 'reverts earlier changes: <fields>' (it puts back the master's value over an earlier "
                          "plugin's change: often a missing patch, unless a later plugin fixes it), 'keeps earlier "
                          "changes: <fields>' (it carries them forward), or 'identical copy' (it only carries the cell "
                          "for its references). A copy the same as its own masters', with nothing else in the cell, is an ITM by "
                          "xEdit's rules (itm_copies). Many are on purpose: an ITM that loads after another plugin's "
                          "change reverts it, so cleaning can change the game. Clean only what LOOT or the mod's "
                          "author says to clean. Not seen: persistent references in exterior "
                          "cells (doors, map markers, many NPCs), which the game keeps in the worldspace's persistent cell, "
                          "so a mod whose only change somewhere is such a reference shows no overlap there. Bethesda's own "
                          "plugins are left out unless include_official. 'modmapper' opens the cell on modmapper.com "
                          "(Tyler Hallada's map of every Nexus mod's cell edits). Reads files only.")
        return result

    def check_large_refs(self, args: dict[str, Any]) -> Any:
        focus = self._plugin_names_lower(args.get("plugins"))
        max_plugins = max(1, int(args.get("max_plugins") or 15))

        def settings() -> tuple[list[str], str | None, list[str]]:
            folder = (self.org.profilePath() if self.org.profile().localSettingsEnabled()
                      else self.org.managedGame().documentsDirectory().absolutePath())
            inis = [os.path.join(folder, n) for n in ("Skyrim.ini", "SkyrimPrefs.ini", "SkyrimCustom.ini")]
            dll = self.org.getFileOrigins("SKSE/Plugins/DynDOLOD.dll")
            return inis, (dll[0] if dll else None), [str(x["binary"]) for x in self.list_executables({})]

        inis, dll_mod, binaries = self.invoke(settings, 60)
        values = largerefs.ini_values([p for p in inis if os.path.isfile(p)], {"ulargereflodgridsize", "ugridstoload"})
        grid = values.get("ulargereflodgridsize", ("", ""))[0]
        grids = values.get("ugridstoload", ("5", "the game's default"))[0]
        system: dict[str, Any] = {"uLargeRefLODGridSize": grid or "not set (the game's own default)",
                                  "uGridsToLoad": grids}
        on = not (grid.isdigit() and grids.isdigit() and int(grid) <= int(grids))
        system["on"] = on

        log = None
        for b in binaries:
            name = os.path.basename(b).lower()
            if name.startswith("dyndolod") and name.endswith(".exe"):
                cand = os.path.join(os.path.dirname(b), "Logs", "DynDOLOD_SSE_log.txt")
                if os.path.isfile(cand):
                    log = cand
                    break
        line = largerefs.workarounds_line(log) if log else None
        likely = bool(dll_mod and line and ": enabled" in line.lower())
        workarounds: dict[str, Any] = {"dll": dll_mod or "DynDOLOD's DLL is not in an enabled mod",
                                       "last_log_line": line or ("no DynDOLOD log found" if not log else "not in the log"),
                                       "likely_active": likely}
        if log:
            workarounds["log_date"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(log)))

        sources, origin, unreadable = self._plugin_sources()
        res = largerefs.find(sources)
        scan = res.scan

        def cell_name(ck: int | None) -> tuple[str, str | None]:
            if ck is None:
                return "unknown cell", None
            world = res.world_names.get(res.cell_world.get(ck, -1), "")
            xy = res.cell_grid.get(ck)
            if xy is None:
                return f"{world} {cells.label(scan, ck)}".strip(), None
            link = cells.modmapper_cell(*xy) if world.lower() == cells.MODMAPPER_WORLD else None
            return f"{world} {xy[0]},{xy[1]}".strip(), link

        by_plugin: dict[int, list[largerefs.Finding]] = {}
        vanilla: dict[str, int] = {}     # Bethesda's own plugins: the game's own bugs, which no load order can fix
        generated: dict[str, int] = {}   # DynDOLOD's own plugins: it knows what it does there
        for f in res.findings:
            src = sources[f.plugin]
            if src.official:
                vanilla[f.rule] = vanilla.get(f.rule, 0) + 1
            elif src.name.lower().startswith("dyndolod") or src.name.lower() in outputs.GENERATED:
                generated[f.rule] = generated.get(f.rule, 0) + 1
            else:
                by_plugin.setdefault(f.plugin, []).append(f)
        rows: list[dict[str, Any]] = []
        for i, fs in by_plugin.items():
            name = sources[i].name
            if focus and name.lower() not in focus:
                continue
            counts: dict[str, int] = {}
            for f in fs:
                counts[f.rule] = counts.get(f.rule, 0) + 1
            per_cell: dict[int | None, int] = {}
            for f in fs:
                per_cell[f.cell] = per_cell.get(f.cell, 0) + 1
            worst = []
            for ck, n in sorted(per_cell.items(), key=lambda x: -x[1])[:3]:
                label, link = cell_name(ck)
                entry: dict[str, Any] = {"cell": label, "large_references": n}
                if link:
                    entry["modmapper"] = link
                worst.append(entry)
            row: dict[str, Any] = {"plugin": name, "mod": origin.get(name), "master": res.masters[i],
                                   "problems": {RULE: n for RULE, n in counts.items()},
                                   "what": [largerefs.RULES[r] for r in counts], "cells": len(per_cell),
                                   "worst_cells": worst,
                                   "examples": [f"{cells.label(scan, f.ref)} ({f.rule})" for f in fs[:3]]}
            if "overrides" in counts:
                added = largerefs.new_references(scan, i)
                row["references_it_adds"] = added
                row["fix"] = ("Flag it as a master (ESM flag in its file header, in xEdit). It adds no references of its "
                              "own, so the flag only changes where it loads: before every .esp, so look at its "
                              "conflicts afterwards." if added == 0 else
                              f"Flagging it as a master would fix this, but it adds {added} references of its own: "
                              "make them persistent first where scripts or quests point to them (xEdit), or rely on "
                              "DynDOLOD's large reference bugs workarounds. Or ask its author.")
            else:
                row["fix"] = ("Only its author or a patch can change this; DynDOLOD's large reference bugs workarounds "
                              "hide it in game.")
            rows.append(row)
        rows.sort(key=lambda r: (-sum(r["problems"].values()), r["plugin"].lower()))

        notes = []
        if vanilla:
            notes.append(f"Bethesda's own plugins already have {sum(vanilla.values())} of these ("
                         + ", ".join(f"{n} {r.replace('_', ' ')}" for r, n in sorted(vanilla.items(), key=lambda x: -x[1]))
                         + "): the vanilla game's large reference bugs, which only DynDOLOD's workarounds fix.")
        if generated:
            notes.append(f"DynDOLOD's own plugins touch {sum(generated.values())} large references: its large reference "
                         "fixes, not counted here.")
        for i, n in sorted(res.non_master_lists.items()):
            notes.append(f"{sources[i].name} lists {n} large references but isn't a master, so the game ignores that "
                         "list (harmless; DynDOLOD warns about it too).")
        for i, n in sorted(res.lists_not_own.items()):
            if sources[i].official:
                continue  # Bethesda's DLCs repeat Skyrim.esm's lists; nothing for a list builder to do
            notes.append(f"{sources[i].name} lists {n} references it doesn't add: those entries do nothing (DynDOLOD: "
                         "'Large Reference Added By ... Not Defined In Master Plugin').")

        if not on:
            verdict = ("the large reference system is off in this profile (uLargeRefLODGridSize is not above "
                       "uGridsToLoad): nothing here can cause flicker")
        elif not rows:
            verdict = "no plugin breaks large references"
        elif likely:
            verdict = (f"{len(rows)} plugins break large references; DynDOLOD's large reference bugs workarounds look "
                       "active, so these are most likely handled in game (best fixed at the source all the same)")
        else:
            verdict = f"{len(rows)} plugins break large references: expect flicker or vanishing objects in their cells"
        result: dict[str, Any] = {"verdict": verdict, "system": system, "dyndolod_workarounds": workarounds,
                                  "large_references": len(res.large), "plugins_breaking": len(rows),
                                  "plugins": rows[:max_plugins]}
        if len(rows) > max_plugins:
            result["more_plugins"] = len(rows) - max_plugins
        if notes:
            result["notes"] = notes
        unreadable.extend({"plugin": name, "error": f"{n} record(s) could not be read (damaged data); the rest was "
                                                    "checked."} for name, n in scan.errors.items())
        if unreadable:
            result["unreadable"] = unreadable
        result["note"] = ("Rules from DynDOLOD's documentation (sheson): a reference is large when the master plugin "
                          "that adds it lists it in its worldspace; overriding it in a plugin that isn't a master, "
                          "setting it initially disabled (directly or through its enable parent), giving it a base "
                          "that isn't a static, or moving it to another cell triggers the bugs: texture flicker "
                          "between the full model and its LOD, or objects vanishing between the two distances. Not "
                          "checked: scale or bounds below fLargeRefMinSize. Reads files only.")
        return result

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
            steps = self._patch_steps(patch, problems)
            if steps:
                out["next_steps"] = steps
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
