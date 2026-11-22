# check_animations (PR 5, v0.20.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool that checks every animation file (`.hkx`) the game sees:
- where it comes from;
- whether its format works in SE;
- whether OAR and DAR folders are set up right;
- whether Pandora's output is intact.

**Architecture:**
- A pure module, `animations.py`, holds:
  - the HKX header reader;
  - classification;
  - the OAR/DAR folder checks;
  - the Pandora checks.
- `check_animations` in `tools.py` joins it with the `vfs.py` index on the worker thread.

**Tech Stack:** Python standard library (`struct`, `json`); mobase only in `tools.py`.

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md`, section "PR 5 — check_animations". Versions moved up by one, so this is 0.20.0.

## Global Constraints

- Standard library + `mobase` + PyQt6 only.
- `mobase` is used only through `self.invoke`.
- The tool reads only: `writes=False`, `main_thread=False`, `timeout=600`.
- Log with f-strings; no personal paths.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.20.0:
  - `plugin.py`;
  - README row and status line;
  - CHANGELOG;
  - tool count 38.

## Facts from the spike on the live build (22 Nov)

**Animation files**
- 8,011 winning `.hkx` files. Reading their first 64 bytes took 6 s, plus 4 s for the VFS index.
  - 8,005 are packfiles with pointer size 8, little-endian, `hk_2010.2.0-r1`: the SE format.
  - 6 are tagfiles (magic `1E 0D B0 CA CE FA 11 D0`), all in Creation Club fishing (`ccbgssse001-fish.esm`). They work in game.
  - No LE (pointer size 4) files and no XML files.
- Classes:
  - 7,578 are base-game winners;
  - 127 replace base-game files;
  - 276 are new;
  - 8 are under OAR;
  - 22 are under DAR.

**OAR and DAR**
- OAR: 3 `config.json`, all valid JSON; 2 folders with OAR animations, each with a `config.json`.
- DAR: 3 numbered `_CustomConditions` folders, each with `_conditions.txt`.

**Pandora**
- Output mod `Pandora_Output`.
- `Pandora_Engine\PreviousOutput.txt` holds absolute paths into the game's Data folder, one per line. The 6 lines are the behaviors of `0_master`, `1hm_behavior` and `magic*` (third and first person).
- All 6 are won by Pandora_Output. 4 of them override USSEP's BSA copies; USSEP Behaviour Patch (code `ussep`) is installed.

## HKX header (first 64 bytes)

- **Packfile:** magic `57 E0 E0 57 10 C0 C0 10` (u32 `0x57E0E057`, `0x10C0C010`), user tag i32, file version i32 at 12.
  - Layout rules at 16: pointer size u8, little-endian u8, reuse padding u8, empty base class u8.
  - Content version: a NUL-ended string at `0x28` (up to 16 bytes).
  - Pointer size 8 → `"se"`. Pointer size 4 → `"le"`: the Oldrim/LE format, which crashes SE.
- **Tagfile:** bytes 0–8 = `1E 0D B0 CA CE FA 11 D0`, or bytes 4–8 = `TAG0` (newer Havok) → `"tagfile"`. Noted, not a problem.
- **XML:** the first non-space byte is `<` → `"xml"`. The game doesn't load XML Havok files.
- **Anything else, or fewer than 8 bytes:** `"unknown"`, listed as unreadable.

## Rulings made while planning

1. **The Pandora checks live in `check_animations`, not `check_outputs`.** The spec says "extends `check_outputs`", but the checks need the VFS index (4 s), and `check_outputs` stays a quick staleness check. The animation tool is where a user looks for behavior problems.
   - `check_outputs` already reports patches ticked vs installed. That part is not repeated.
   - Cost: two tools to run for Pandora.
2. **Only winners are read.** Losers never reach the game.
3. **Base-game winners are counted, not listed.** Their format is Bethesda's.
4. **OAR rule:** every folder under `\openanimationreplacer\` that directly holds `.hkx` files needs a `config.json` in that folder (OAR ignores a submod without one). Every `config.json` and `user.json` under OAR must parse as JSON (`utf-8-sig`).
   - Cost if OAR accepts comments or trailing commas: false "bad JSON". The spike found none; re-check in Task 3.
5. **DAR rule:** every `\dynamicanimationreplacer\_customconditions\<number>\` folder that holds `.hkx` files needs `_conditions.txt`. Legacy DAR folders (`<plugin>\<FormID>`) need none.

## Review Focus

1. A damaged or short `.hkx`, an empty file, or one inside a compressed BSA → read by header only, listed as unreadable when unknown, never a crash.
2. OAR `config.json` with a BOM, invalid JSON, or non-UTF-8 bytes → listed with the parse error; `user.json` likewise.
3. `PreviousOutput.txt` with forward slashes, other drive letters, blank lines, a BOM, or a path without `\Data\` → still mapped to a VFS path, or listed as not understood.
4. No Pandora output mod, or one with no `PreviousOutput.txt` → `pandora: {found: false, ...}`, not an error.
5. Name case: `OpenAnimationReplacer`, `_CustomConditions`, `Behaviors`, `Config.json` in any case.

---

### Task 1: `animations.py` — headers, classes, OAR/DAR, Pandora

**Files:**
- Create: `mo2_mcp/animations.py`
- Modify: `tests/fixtures.py` (add `make_hkx(kind)`, where kind is `"se" | "le" | "tagfile" | "xml" | "junk"`)
- Test: `tests/test_e2e.py`, pure section after Papyrus

**Interfaces:**
- **Header:**
  - `def header(data: bytes) -> str` returns `"se" | "le" | "tagfile" | "xml" | "unknown"`.
- **Classification:**
  - `def classify(path: str, sources: list[vfs.Source], game: set[str]) -> str` returns `"oar" | "dar" | "game" | "replaces_game" | "new"`. OAR and DAR come first, by path. A game source is `kind == "bsa"` with its owner (lower case) in `game`.
- **Folder checks:**
  - `def oar_folders_without_config(paths: Iterable[str]) -> list[str]`: folders (VFS form) that hold OAR `.hkx` files but have no `config.json`, sorted.
  - `def dar_folders_without_conditions(paths: Iterable[str]) -> list[str]`: same, for DAR numbered folders and `_conditions.txt`.
  - `def oar_config_paths(paths) -> list[str]`: every `config.json` / `user.json` under OAR.
- **Pandora:**
  - `def previous_output(lines: Iterable[str]) -> tuple[list[str], list[str]]` returns (VFS paths, lines not understood). Each path is the part after `\data\` (any case, either slash), normalized with `vfs.norm`. Blank lines are skipped.

The tool does the Pandora winner checks inline (Task 2); they need only `index.files`.

- [ ] **Step 1: Write the failing tests**

```python
from mo2_mcp import animations as an
from fixtures import make_hkx
check("hkx header kinds", [an.header(make_hkx(k)) for k in ("se", "le", "tagfile", "xml", "junk")] == ["se", "le", "tagfile", "xml", "unknown"]
      and an.header(b"") == "unknown")
S = vfs.Source
g = {"skyrim - animations.bsa"}
check("hkx classify", [an.classify(p, s, g) for p, s in [
    ("meshes\\actors\\character\\animations\\openanimationreplacer\\m\\s\\a.hkx", [S("mod", "M")]),
    ("meshes\\actors\\character\\animations\\dynamicanimationreplacer\\_customconditions\\100\\a.hkx", [S("mod", "M")]),
    ("meshes\\a.hkx", [S("bsa", "Skyrim - Animations.bsa", "x")]),
    ("meshes\\b.hkx", [S("mod", "M"), S("bsa", "Skyrim - Animations.bsa", "x")]),
    ("meshes\\c.hkx", [S("mod", "M")])]] == ["oar", "dar", "game", "replaces_game", "new"])
oar = "meshes\\actors\\character\\animations\\OpenAnimationReplacer\\Mod\\".lower()
files = [oar + "config.json", oar + "sub1\\config.json", oar + "sub1\\a.hkx", oar + "sub2\\b.hkx", oar + "sub2\\user.json"]
check("oar folders without config", an.oar_folders_without_config(files) == [oar + "sub2"])
check("oar config paths", an.oar_config_paths(files) == [oar + "config.json", oar + "sub1\\config.json", oar + "sub2\\user.json"])
dar = "meshes\\actors\\character\\animations\\dynamicanimationreplacer\\_customconditions\\"
check("dar folders without conditions", an.dar_folders_without_conditions(
    [dar + "100\\_conditions.txt", dar + "100\\a.hkx", dar + "200\\b.hkx", dar + "skyrim.esm\\00000007\\c.hkx"]) == [dar + "200"])
paths, odd = an.previous_output(["\ufeffH:\\Games\\Skyrim Special Edition\\Data\\meshes\\actors\\character\\Behaviors\\0_Master.hkx",
                                 "", "D:/SSE/data/Meshes/x.hkx", "nonsense line"])
check("pandora previous output paths", paths == ["meshes\\actors\\character\\behaviors\\0_master.hkx", "meshes\\x.hkx"]
      and odd == ["nonsense line"])
```

- [ ] **Step 2: Run; expect FAIL** (`cannot import name 'animations'`)
- [ ] **Step 3: Implement `animations.py`** per the interfaces, the header layout and Rulings 4–5. Credit the HKX header layout in the docstring (Havok packfile header as documented by the community, e.g. hkxpack/HKXPack notes; checked on the live build).
- [ ] **Step 4: Run both checks; expect PASS, FAILURES: [], pyright 0**
- [ ] **Step 5: Commit** `animations.py: HKX headers, OAR/DAR folders, Pandora output list`

### Task 2: the `check_animations` tool (v0.20.0)

**Files:**
- Modify:
  - `mo2_mcp/tools.py`: add `check_animations`; register it before `check_scripts`;
  - `mo2_mcp/plugin.py`: 0.20.0;
  - `README.md`: tool row and status line ("except `check_animations` (new; tested on the live build outside MO2)");
  - `CHANGELOG.md`.
- Test: `tests/test_e2e.py`, MCP section after `check_scripts`.

**Interfaces:**
- **Arguments:**
  - `mod`: one winner's name (mod, plugin or archive name);
  - `path`: glob, as in `check_textures`;
  - `max_groups`: 30;
  - `examples`: 5 (0 allowed).
- **Result:**
  - `files`: number of winning `.hkx` files;
  - `classes`: `{game, replaces_game, new, oar, dar}`;
  - `formats`: `{se, le, tagfile, xml, unknown}`.
  - `groups`, one per winning owner that is not a base-game archive:
    - `{mod, files, replaces_game, new, oar, dar, formats, examples}`;
    - an example is `{path, format, class}`. Files in `le`, `xml` or `unknown` format come first, then the rest.
    - Sorted by problem files (`le` + `xml`), then by file count.
  - `problems`: `{le: n, xml: n}`.
  - `oar`: `{configs, bad_configs: [{path, owner, error}], folders_without_config: [{path, owner}]}`.
  - `dar`: `{folders, folders_without_conditions: [{path, owner}]}`.
  - `pandora`:
    - with an output mod (an enabled mod where `outputs.detect_kind(folder) == "pandora"`, found through `self.invoke`):
      - `found: true, output_mod`;
      - `files_last_run`, taken from `PreviousOutput.txt`;
      - `not_won: [{path, winner}]`: files listed there that another mod or archive now wins;
      - `missing: [path]`: files listed there that nothing provides;
      - `overrides_mod_files: [{path, mods}]`: behavior files Pandora's output wins over non-base-game sources;
      - `ussep_patch_not_in_last_run: bool`. It is true when USSEP's behavior files are among those overridden and `ussep` is not in `outputs.pandora_last_run`. That means USSEP's behavior fixes are lost.
    - with no output mod or no list: `{found: false, note}`.
  - `unreadable` (at most 50, plus `unreadable_more`), `archives_unreadable`, `note`.
- **Reading:** `vfs.read(..., limit=64)` for headers. Config files are read whole (they are small).

- [ ] **Step 1: Write the failing e2e test.**
  - **Fixtures in the "Address Library" mod:**
    - `meshes/an/se.hkx`, `meshes/an/le.hkx`, `meshes/an/x.hkx` (XML), `meshes/an/junk.hkx`;
    - an OAR mod folder with `config.json`, `sub1/config.json` + `sub1/a.hkx`, `sub2/b.hkx` (no config), and `sub3/config.json` holding `{bad`;
    - DAR folders `100/_conditions.txt` + `100/a.hkx` and `200/b.hkx`;
    - a gamedata `Skyrim - Animations.bsa` with `meshes/an/se.hkx` (so the loose copy is `replaces_game`) and the two Pandora behavior paths.
  - **Pandora:** a mod "Pandora_Output" with `Pandora_Engine/PreviousOutput.txt` listing the two behavior paths, plus `Pandora_Engine/ActiveMods.json` without `ussep`. Only one of the two files is in that mod, so the other is `not_won`, won by the game archive. A plugin BSA `unofficial skyrim special edition patch.bsa` (its plugin made active for the test) holds the behavior file the output wins → `ussep_patch_not_in_last_run: true`.
  - **Checks:**
    - formats `{se: …, le: 1, xml: 1}` and junk under unreadable;
    - the `le` example comes first;
    - classes;
    - OAR (one folder without config, one bad config);
    - DAR (one folder without conditions);
    - Pandora (`not_won`, `overrides_mod_files`, the USSEP flag);
    - the `mod` filter;
    - `examples: 0`.
  - Remove all fixtures afterwards.
- [ ] **Step 2: Run; expect FAIL** (`Unknown tool`).
- [ ] **Step 3: Implement and register:**
  - description: what it checks, the filters, "Reads only";
  - schema: `{"mod": s, "path": s, "max_groups": int, "examples": int}`;
  - `main_thread=False, timeout=600`.
- [ ] **Step 4: Version, README, CHANGELOG, tool count 38**; run both checks; expect FAILURES: [], pyright 0.
- [ ] **Step 5: Commit** `check_animations tool (v0.20.0)`

### Task 3: tune on the live build

- [ ] **Step 1: Run the branch code outside MO2**, as for `check_scripts` (stubbed mobase, `%TEMP%\mcp_live`). Record time, counts and groups.
- [ ] **Step 2: Compare with the spike:**
  - 8,011 files;
  - 8,005 `se`, 6 `tagfile`;
  - classes 7,578 / 127 / 276 / 8 / 22;
  - OAR and DAR clean;
  - Pandora: 6 files, all won, 4 overriding USSEP, `ussep` ticked.

  Explain each difference.
- [ ] **Step 3: Review the noise.** For each rule change: write a test, see it fail, fix it, then run the suite. Add a `Ruling:` line to the ledger.
- [ ] **Step 4: Commit** `check_animations: tuned on the live build` (only if anything changed).
