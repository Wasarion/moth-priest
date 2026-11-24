# compare_mods and the SKSE game-version check (v0.31.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool `compare_mods(old, new)` that tells, before a swap, what a mod update (or a replacement mod) changes for compatibility, save safety and reruns; plus a game-version verdict for every SKSE DLL in `list_skse_plugins`.

**Architecture:** Pure comparison code in a new `modcompare.py` (no MO2, testable on its own) and a PE/SKSE reader in a new `skseinfo.py`. `tools.py` collects MO2 state on MO2's thread (mods, priorities, load order, paths) and runs the comparison on the worker thread. Existing readers are reused: `bsa`, `records`, `pex`, `animations`, `outputs`, `skse`, `saves`, `vfs`.

**Tech Stack:** Python stdlib, mobase, PyQt6 (tests).

**Spec:** `docs/superpowers/specs/2026-11-24-compare-mods-design.md` (read the "Decisions after the builder check" section: it binds).

## Global Constraints

- Standard library + `mobase` + PyQt6 only; f-string logging; no personal paths or names in the repo or in answers (paths in answers are relative to a mod folder or to Data).
- `compare_mods` is `writes=False`, `main_thread=False`, timeout 900 s; every mobase call goes through `self.invoke`.
- A damaged plugin/BSA/PEX/DLL never stops the report: it goes under `unreadable` with the reason.
- Lists show at most `limit` items (default 20; `full: true` = all); counts are always complete.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` → `FAILURES: []`.
- Version 0.31.0; 48 tools (README tool table, status line, CHANGELOG; tools.json cache test counts 48).

## Review Focus

1. A plugin renamed between versions (one old, one new plugin, different names): records still match (overrides by master-resolved FormID, own records by EditorID) and fields pointing at the side's own records are not all "changed".
2. ESL compaction: own records keep their EditorIDs but get new object IDs → reported as renumbered (a new-game sign) and as broken overrides in dependents.
3. A disabled old mod (no load-order place for its plugins): the swap simulation still answers and says it assumed "loads last".
4. A file the new side adds that another enabled mod wins anyway: not a rerun reason, but listed under file conflicts.
5. A Query-only DLL on game 1.7.104 → "won't load on this game version"; the same DLL with game 1.5.97 → "unknown (old-style plugin)".

---

### Task 1: SKSE DLL reader and game-version verdict

**Files:** Create `mo2_mcp/skseinfo.py`; modify `tests/fixtures.py` (new `make_skse_dll`); test `tests/test_e2e.py` (`pure_tests`).

**Interfaces (produces):**
- `@dataclass class SkseInfo: kind: str  # "version_data" | "query_only" | "none"`; `plugin_version: str = ""`; `name: str = ""`; `author: str = ""`; `address_library: bool = False`; `signatures: bool = False`; `struct_independent: bool = False`; `compatible: list[str] = []` (runtime versions as "1.6.1170"); `min_skse: str = ""`.
- `def read(path: str) -> SkseInfo` — raises `ValueError` for a file that isn't a readable PE.
- `def pack_version(text: str) -> int` / `def unpack_version(v: int) -> str` — SKSE's packing: `major<<24 | minor<<16 | (patch & 0xFFF)<<4 | (build & 0xF)`.
- `def game_fit(info: SkseInfo, game: str, skse: str = "", address_library_files: set[str] = frozenset()) -> list[str]` — the verdicts from the spec (fits / needs Address Library / other game versions / needs newer SKSE / won't load on this game version / unknown (old-style plugin) / not an SKSE plugin). `address_library_files` holds the lower-case paths present under `skse/plugins/`; the needed file is `versionlib-<a>-<b>-<c>-<d>.bin` from game 1.6 on and `version-<a>-<b>-<c>-<d>.bin` before.

**Facts:** `SKSEPlugin_Version` points at SKSE's `PluginVersionData`: `u32 dataVersion @0, u32 pluginVersion @4, char name[256] @8, char author[256] @264, char supportEmail[252] @520, u32 versionIndependenceEx @772, u32 versionIndependence @776, u32 compatibleVersions[16] @780 (0-terminated), u32 seVersionRequired @844`. `versionIndependence` bits: 1 = Address Library (post-AE), 2 = signature scanning, 4 = struct layout post-629. Read exports from the PE32+ export directory (data directory 0), resolving RVAs through the section table. AE threshold for the Query-only rule: game ≥ 1.6.629.

- [ ] **Step 1: Failing tests** with `make_skse_dll(path, exports=..., version_data=dict(...))` (a minimal valid PE32+ with an export table; `version_data` fills the struct): version data with 1.7.104 listed → `["fits"]`; Address-Library-independent with `versionlib-1-7-104-0.bin` present → `["fits"]`, absent → contains "needs Address Library"; only 1.6.1170 listed → "other game versions: 1.6.1170"; `seVersionRequired` 2.3.2 with SKSE 2.3.1 → contains "needs newer SKSE"; Query-only on 1.7.104 → "won't load on this game version", on 1.5.97 → "unknown (old-style plugin)"; no export → "not an SKSE plugin"; a truncated file → `ValueError`; `pack_version("1.7.104.0")` round-trips.
- [ ] **Step 2: Run; expect FAIL** (module missing).
- [ ] **Step 3: Implement `skseinfo.py`.**
- [ ] **Step 4: Run both checks; expect green.**
- [ ] **Step 5: Commit** `SKSE DLL reader: game-version verdict`.

### Task 2: game-version verdict in list_skse_plugins

**Files:** `mo2_mcp/tools.py` (`list_skse_plugins`), tests.

**Interfaces:** consumes Task 1. Each row gains `game_fit: list[str]` and, when present, `plugin_version`. Rows whose verdict is not `fits`/`not an SKSE plugin` get `problem: true`. The game version comes from `managedGame().gameVersion()`, the SKSE version from the parsed skse64.log (`SkseLog` already has it, or "" when no log). The DLL reading moves off MO2's thread: collect (mods, folders, states, origins, game version, log path) in one `invoke`, then read files on the worker thread (`main_thread=False` for this tool).

- [ ] **Step 1: Failing e2e tests:** put a `make_skse_dll` DLL listing the fake game's version into a fake mod's `SKSE/Plugins` → row `game_fit == ["fits"]`; a Query-only DLL → "won't load …" (the fake game reports 1.6.1170, which is ≥ 1.6.629) and `problem` true.
- [ ] **Step 2–4:** run (FAIL) → implement → both checks green.
- [ ] **Step 5: Commit** `list_skse_plugins: game-version fit for every DLL`.

### Task 3: file side of the comparison (files, content kinds, animations, file reruns)

**Files:** Create `mo2_mcp/modcompare.py`; tests (`pure_tests`).

**Interfaces (produces):**
- `@dataclass class Entry: rel: str  # lower case, "/" separated, relative to Data`; `size: int`; `bsa: str = ""  # archive file name when inside a BSA`; `path: str = ""  # loose file path for hashing`.
- `def mod_files(folder: str, unreadable: list[dict[str, str]]) -> dict[str, Entry]` — loose files (skipping `meta.ini` and `.mohidden`) plus every BSA's entries (`bsa.read_index`); a loose file wins over the same path inside the mod's own BSA.
- `def compare_files(old: dict[str, Entry], new: dict[str, Entry]) -> dict[str, list[str]]` — `added`, `removed`, `changed` (loose: size, then chunked sha1 when sizes match; BSA entries: stored size only).
- `KINDS` and `def content_kinds(files: Iterable[str], menu_scripts: bool = False) -> set[str]` — plugin, bsa, mesh, texture, script, skse, interface, sound, music, menu (MCM Helper `mcm/config/*/config.json`, or `menu_scripts` true when a script's parent is `ski_configbase`), inifile (`.ini` at the root or in `skse/plugins`), facegen, animation (`.hkx`), string (`strings/`, `interface/translations/`).
- `def animation_changes(diff: dict[str, list[str]]) -> dict[str, list[str]]` — `behaviors`, `animations` (by path: `/behaviors/` or `_behavior` names vs the rest), `oar_dar` (folders under `openanimationreplacer`/`dynamicanimationreplacer`), `engine_patches` (`nemesis_engine/`, `pandora_engine/`).
- `def file_reruns(paths_seen_in_game: list[str]) -> dict[str, list[str]]` — for each of `pgpatcher`, `xlodgen`, `texgen`, `dyndolod`, `pandora` the paths for which `outputs.relevant(kind, path)` is true, plus `grass` for `meshes/landscape/grass/` and `textures/landscape/grass/` (and NGIO `grass/` caches are output, not input: ignored).

- [ ] **Step 1: Failing pure tests** on two temp mod folders: an added loose texture, a removed mesh, a same-size changed file detected by hash, a BSA entry with a different size, a loose file shadowing its own BSA entry; `content_kinds` gives `{"skse","animation"}` as new kinds when only the new side has a DLL and `.hkx`; a script with parent `SKI_ConfigBase` makes `menu`; `animation_changes` sorts behaviour/animation/OAR/engine paths; `file_reruns` maps a LOD mesh to texgen and dyndolod, a `_p.dds` to pgpatcher, a behaviour `.hkx` to pandora, a grass texture to grass.
- [ ] **Step 2–4:** FAIL → implement → green.
- [ ] **Step 5: Commit** `compare_mods: files, content kinds, animations, file reruns`.

### Task 4: record side (records, renumbering, dependents, record reruns)

**Files:** `mo2_mcp/modcompare.py`; tests (`pure_tests`, fixtures `make_plugin`).

**Interfaces (produces):**
- `@dataclass class RecordDiff`: `plugins: dict[str, list[str]]` (`kept`, `added`, `removed`, `renamed` as "old → new"); `headers: list[dict]` (per kept/renamed plugin: masters added/removed, ESM/ESL flag changes, form version); `by_type: dict[str, dict[str, int]]` (sig → added/removed/changed counts); `examples: dict[str, list[dict]]` (`added`, `removed`, `changed`: `{"type", "editor_id", "form_id"}`); `own_removed`, `renumbered`: lists of `{"editor_id", "old", "new"}`; `quests: dict[str, list[str]]`; `changed_types: set[str]`; `matched_by_editor_id: int`.
- `def compare_records(old: list[records.Source], new: list[records.Source], masters: list[records.Source]) -> RecordDiff` — one `records.Scanner` over masters + both sides. Overrides of master records match by scanner key; records owned by a side's own plugins match by EditorID across the side (records without EditorID: by object ID within a kept/renamed plugin). Fields compare with `records.same_field`, after mapping references to the side's own records onto the other side's equivalents by EditorID (Review Focus 1).
- `def dependents(diff: RecordDiff, old_names: list[str], new_names: list[str], others: list[records.Source], scanner) -> list[dict]` — enabled plugins (not on either side) with an old plugin as master: `{"plugin", "missing_masters", "broken_overrides"}` (overrides of old own records the new side lacks or renumbered).
- `def record_reruns(diff: RecordDiff) -> dict[str, list[str]]` — `xlodgen`/`dyndolod` when `changed_types ∩ outputs.LOD_GROUPS`; `grass` when `{"GRAS","LTEX","LAND"} ∩ changed_types`; values are the record types.

- [ ] **Step 1: Failing pure tests** with `make_plugin`: a base master; old/new plugin pairs covering an override changed (`DATA` differs), an own record added and one removed, an own record renumbered (same EditorID, new object ID), a renamed plugin with identical content (→ no changes, `renamed` set, `matched_by_editor_id` > 0), masters added/removed, ESL flag added, a changed `QUST`, a changed `STAT` (→ `record_reruns` gives xlodgen/dyndolod) and a changed `QUST` only (→ no LOD rerun); a dependent patch overriding a renumbered record → `broken_overrides` 1, and one whose master was renamed away → `missing_masters`.
- [ ] **Step 2–4:** FAIL → implement → green.
- [ ] **Step 5: Commit** `compare_mods: records, renumbering, dependents`.

### Task 5: scripts and new-game signs

**Files:** `mo2_mcp/modcompare.py`, `mo2_mcp/tools.py` (extract `_newest_save()` from `inspect_save`, behaviour unchanged); tests.

**Interfaces (produces):**
- `def compare_scripts(old: dict[str, bytes], new: dict[str, bytes]) -> dict` — by script name (lower case): `added`, `removed`, `changed` with `{"script", "properties_added", "properties_removed", "states_added", "states_removed", "parent_changed"}`; unreadable PEX → `unreadable`.
- `def new_game_signs(diff: RecordDiff, scripts: dict, dependents: list[dict]) -> list[dict]` — each `{"sign", "why", "examples"}`: own records removed; records renumbered; masters removed; scripts removed; properties/states removed; quests added/removed/changed; dependents with broken overrides.
- `tools._newest_save() -> tuple[str, saves.Save] | None` (the save folder logic from `inspect_save`); `inspect_save` keeps its answers.
- `def save_use(save_scripts: Iterable[str], old_scripts: Iterable[str]) -> dict` — `{"save", "uses", "examples"}`: old-side script names present in the save's Papyrus script table.

- [ ] **Step 1: Failing tests:** `make_pex` pairs: a property removed, a state added, a parent changed, a script removed; `new_game_signs` lists "scripts removed" and "properties removed" with examples; `save_use` counts names; `inspect_save` e2e tests stay green after the extraction.
- [ ] **Step 2–4:** FAIL → implement → green.
- [ ] **Step 5: Commit** `compare_mods: scripts and new-game signs`.

### Task 6: the tool (v0.31.0)

**Files:** `mo2_mcp/tools.py` (`compare_mods`, registration), `mo2_mcp/plugin.py` (VERSION), `README.md`, `CHANGELOG.md`; tests (`test_e2e.py`).

**Interfaces:** consumes Tasks 1–5. `compare_mods(args)` with `old`, `new` (required), `limit`, `full`. Steps:
1. One `invoke`: both mods' folders and priorities (refuse a separator; refuse `old == new`), enabled mods in priority order with folders, active plugins in load order with paths and origins, game version, skse64.log path, Data folder, game ini (as `_vfs_input`).
2. Worker thread: `mod_files` both sides; `compare_files`; side plugins = root `.esp/.esm/.esl` of each side; masters = active plugins not on either side, in load order; `compare_records`; `compare_scripts` (PEX bytes from loose files and BSAs); DLLs under `skse/plugins/` with `skseinfo.read` + `game_fit`.
3. Swap simulation (spec decision 3): the VFS of enabled mods without the old mod, with the new mod's folder at the old mod's priority and its plugins at the old plugins' load-order places (new ones last; say so in `assumptions`). File `conflicts`: for added/changed paths, the other mods that provide them and `wins`/`loses`; record conflicts: for new/changed records, the other plugins overriding them and the winner. Only paths the new side wins count for `file_reruns`.
4. Report keys in this order: `old`, `new`, `content` (`old_kinds`, `new_kinds`, `new_kinds_only`, `gone_kinds`), `files` (counts + lists + `conflicts`), `plugins` (RecordDiff + record `conflicts`), `dependents`, `skse`, `scripts`, `animations`, `new_game_signs`, `newest_save`, `reruns` (per tool: `rerun`, `why`), `assumptions`, `unreadable`, `note` ("The tool lists facts; read the mod's changelog and the Step forum before deciding.").
5. Registration: `Tool("compare_mods", <one-line description naming the sections>, {"old": s, "new": s, "limit": i, "full": b}, self.compare_mods, required=["old","new"], main_thread=False, timeout=900)`.

- [ ] **Step 1: Failing e2e tests** on two fake mods (old enabled with a plugin, a BSA, a PEX, a DLL; new disabled with a renamed plugin, a renumbered own record, a new behaviour `.hkx`, a LOD mesh, a Query-only DLL, a script with a removed property; a third enabled mod that wins one of the new side's files; a dependent patch plugin): `content.new_kinds_only` has `animation`; `reruns.pandora.rerun` true, `reruns.dyndolod.rerun` true, the file another mod wins is not in any rerun reason but in `files.conflicts` as `loses`; `skse` shows "won't load on this game version"; `new_game_signs` has renumbered and properties removed; `dependents` names the patch; `assumptions` mentions the disabled old/new plugin placement where it applies; `limit: 1` cuts lists but not counts; `old == new` and a separator are refused; tools/list has 48 tools and the cache test counts 48.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement**; VERSION 0.31.0; README (tool table row, status line), CHANGELOG `## 0.31.0`.
- [ ] **Step 4: Run both checks; expect green.**
- [ ] **Step 5: Commit** `compare_mods: compare two installed mods before a swap (v0.31.0)`.
