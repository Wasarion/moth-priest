# inspect_save (PR 9, v0.24.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool that opens a Skyrim SE save and tells you three things:
- what the save is: player, level, location, save number, game date, play time;
- which plugins the save needs that are missing or switched off now, and which active plugins are new to it;
- how its size is made up: header, plugin list, each global-data block (Papyrus and so on), change forms by type, form ID array.

**Architecture:**
- `saves.py` (pure, no MO2): reads the `.ess` header and body (none / zlib / LZ4 block, using `lz4.py`), and returns a `Save` with the plugin lists and a size breakdown.
- `inspect_save` in `tools.py`:
  - finds the save folder: the profile's `saves` when the profile has local saves, otherwise the game's saves folder;
  - compares the plugin lists with MO2's plugin list;
  - lists recent saves.

**Tech Stack:** Python standard library (`struct`, `zlib`) and the existing `lz4.py`.

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md`, section "PR 9 — inspect_save". Versions moved up by one, so this is 0.24.0. v1 stops at the size breakdown; reading inside the Papyrus block is not in this PR (spec).

## Global Constraints

- Standard library + `mobase` + PyQt6 only.
- `mobase` is used only through `self.invoke`.
- `writes=False`, `main_thread=False`, `timeout=300`.
- Log with f-strings; no personal paths.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.24.0: `plugin.py`, README row and status line, CHANGELOG, tool count 43.

## Facts from the spike on the live build (22 Nov)

- **Save folder:** the profile "Step Guide 3.0" has `LocalSaves=true`, so the saves are in `<profile>\saves`. There are 14 `.ess` files, each about 3.5 MB.
- **Newest save:** `Save5_…EmbershardMine01…ess`, 3,529,719 bytes. Header version 12, save 5, player "Claude Smasher", level 1, location "Embershard Mine", game date "000.29.21", race NordRace. Screenshot 320×192 (4 bytes per pixel). Compression 2 (LZ4).
- **Body:** u32 uncompressed length (9,480,865) and u32 compressed length (3,283,840), then the LZ4 block. `lz4.block_decompress` decompresses it in 0.6 s.
- **Decompressed body:**
  - formVersion 78 (u8);
  - pluginInfoSize u32 (10,769), then u8 count and 97 wstrings (u16 length + cp1252), then u16 count and 274 light-plugin wstrings (formVersion ≥ 78);
  - the file location table: 10 u32 (formIDArrayCountOffset, unknownTable3Offset, globalDataTable1/2Offset, changeFormsOffset, globalDataTable3Offset, globalDataTable1/2/3Count, changeFormCount), then 15 unused u32.
- **The offsets count from where the uncompressed body would start in the file** (after the header and screenshot, **before** the two length fields). Subtract `body_start` (here 245,871) to get a position in the decompressed body. With that, every section boundary matched exactly:
  - table 1 at 10,874: 9 entries, ending at table 2;
  - table 2: 14 entries, ending at the change forms;
  - change forms: 12,012, ending exactly at table 3;
  - table 3: **count + 1 = 6 entries** (the save's count is one short, as UESP documents), ending at the form ID array;
  - form ID array: 23,417 FormIDs; visited worldspace array: 1; unknown table 3 last, at its offset.
- **Global data entry:** u32 type + u32 length + data. Biggest blocks: Papyrus (type 1001) 7,028,006 bytes, about 74 % of the body; Global Variables (3) 15,976; Detection Manager (105) 10,804.
- **Change form:** 3-byte refID, u32 change flags, u8 type (low 6 bits = form type; top 2 bits = length size: 0 → u8, 1 → u16, 2 → u32), u8 version, length1, length2, then length1 bytes of data. By type: ACHR 2,970 forms / 1.89 MB, REFR 7,285 / 335 KB, QUST 923 / 57 KB.

## Names (UESP "Skyrim Mod:Save File Format", SE)

- **Global data:** 0 Misc Stats, 1 Player Location, 2 TES, 3 Global Variables, 4 Created Objects, 5 Effects, 6 Weather, 7 Audio, 8 SkyCells; 100 Process Lists, 101 Combat, 102 Interface, 103 Actor Causes, 104 Unknown 104, 105 Detection Manager, 106 Location MetaData, 107 Quest Static Data, 108 StoryTeller, 109 Magic Favorites, 110 PlayerControls, 111 Story Event Manager, 112 Ingredient Shared, 113 MenuControls, 114 MenuTopicManager; 1000 Temp Effects, 1001 Papyrus, 1002 Anim Objects, 1003 Timer, 1004 Synchronised Animations, 1005 Main.
- **Change form types 0–48:** REFR, ACHR, PMIS, PGRE, PBEA, PFLA, CELL, INFO, QUST, NPC_, ACTI, TACT, ARMO, BOOK, CONT, DOOR, INGR, LIGH, MISC, APPA, STAT, MSTT, FURN, WEAP, AMMO, KEYM, ALCH, IDLM, NOTE, ECZN, CLAS, FACT, PACK, NAVM, WOOP, MGEF, SMQN, SCEN, LCTN, RELA, PHZD, PBAR, PCON, FLST, LVLN, LVLI, LVSP, PARW, ENCH. An unknown number is shown as `type <n>`.

## Rulings made while planning

1. **SE saves only** (header version 12). Any other version is refused with a clear message; this is an SE build.
2. **Size cap:** an uncompressed length over 512 MB is refused before decompressing. That's far above any real save; the spike's is 9.5 MB.
3. **Plugin check:**
   - `missing`: in the save, not active now. Each is marked `disabled` when MO2 knows the plugin, or `not installed` when it doesn't.
   - `new`: active now, not in the save.
   - Load-order changes are not reported. The game matches records by plugin name, so order alone doesn't break a save.
4. **Which save:** `save` is a file name or part of one, case-insensitive; if several match, the newest wins. Without it, the newest save is used. The result always includes `recent`: the 10 newest saves with header facts only (cheap: no decompressing).
5. **The SKSE co-save** (`<save>.skse` next to the `.ess`) is reported by size only. Reading it is not in this PR.
6. **Sections:** `sections` lists every part with bytes and % of the uncompressed body, biggest first. Change forms also get `by_type` (type, count, bytes), the top 15.

## Review Focus

1. A truncated or damaged save (cut mid-body, bad LZ4/zlib data, an offset pointing past the end, a length field past the end) → a clear error naming the file, never a crash.
2. An uncompressed save (compression 0): no length fields; the body runs to the end of the file. The offsets still count from `body_start`.
3. A plugin name in the save that differs only in case from the active one → the same plugin, not missing.
4. No saves folder, or no `.ess` in it → a clear message, not an error trace.
5. Header strings in other code pages (a player name with å, ä, ö) → decoded as cp1252, never a crash.

---

### Task 1: `saves.py` — the save reader

**Files:**
- Create: `mo2_mcp/saves.py`
- Modify: `tests/fixtures.py` (add `make_ess`)
- Test: `tests/test_e2e.py`, pure section

**Interfaces:**
- `class SaveError(ValueError)`
- `@dataclass class Header`: `version, save_number, player, level, location, game_date, race, sex, filetime (int), shot_w, shot_h, compression`
- `@dataclass class Save`: `header: Header, form_version: int, plugins: list[str], light_plugins: list[str], body_size: int, sections: list[tuple[str, int]], change_forms: list[tuple[str, int, int]]`
- `def read_header(data: bytes) -> Header`, which reads only the header (for `recent`).
- `def read(data: bytes) -> Save`. Every `struct.error`, `IndexError`, `zlib.error` or LZ4 `ValueError` becomes a `SaveError`.
- `GLOBAL_NAMES: dict[int, str]`, `FORM_TYPES: list[str]`
- `def filetime_text(ft: int) -> str`: "YYYY-MM-DD HH:MM" (UTC; Windows FILETIME is 100 ns ticks since 1601).
- **Fixture:** `make_ess(plugins, light, compression=2, papyrus=1000, change_forms=(("REFR", 2, 10), ("ACHR", 1, 300)), player="Tester", truncate=False)` builds a valid small SE save.
  - The LZ4 block is written as literals only, so the fixture needs no compressor.
  - zlib uses `zlib.compress`.
  - It has the location table, tables 1, 2 and 3 (table 3's count one short, as in real saves), change forms, the form ID array, the visited array and the unknown table.

- [ ] **Step 1: Write the failing tests**
  - all three compressions: header fields, plugins and light plugins, `body_size`;
  - Papyrus is the biggest section;
  - `change_forms == [("ACHR", 1, …), ("REFR", 2, …)]`, sorted by bytes;
  - `read_header` matches `read(...).header`;
  - a truncated file → `SaveError`; a wrong magic → `SaveError`; header version 9 → `SaveError` ("SE saves only");
  - a claimed uncompressed size over 512 MB → `SaveError`;
  - a player name with "å" round-trips;
  - `filetime_text(132_000_000_000_000_000)` gives the right date.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**. The docstring credits the format to UESP's "Skyrim Mod:Save File Format" and says it was checked on a live SE save.
- [ ] **Step 4: Run both checks; expect PASS**
- [ ] **Step 5: Commit** `saves.py: read SE save headers, plugin lists and section sizes`

### Task 2: the `inspect_save` tool (v0.24.0)

**Files:**
- Modify: `mo2_mcp/tools.py`, `plugin.py`, `README.md`, `CHANGELOG.md`
- Test: `tests/test_e2e.py`, MCP section

**Interfaces:**
- **Arguments:** `save` (name or part of one), `max_types` (default 15).
- **Save folder** (through `self.invoke`): `<profilePath>\saves` if `profile().localSavesEnabled()`, otherwise `managedGame().savesDirectory().absolutePath()`.
- **Active plugins:** names (lower case → name) and MO2's known plugins, from `pluginList()`.
- **Result:**
  - `file`, `file_size`;
  - `save`: `{number, player, level, location, game_date, race, saved (filetime_text), compression: "none"|"zlib"|"lz4"}`;
  - `plugins`: `{in_save, light_in_save, missing: [{plugin, status}], new: [plugin]}`;
  - `sections`: `[{name, bytes, percent}]`; `change_forms`: `{count, by_type: [{type, count, bytes}]}`;
  - `skse_cosave_bytes` (or absent);
  - `recent`: up to 10 `{file, number, player, level, location, saved}`;
  - `note`.

  No saves → a `ToolError` that names the folder.

- [ ] **Step 1: Failing e2e test.**
  - Write two fixture saves into the fake profile's `saves` folder (the fake `Profile.localSavesEnabled()` is already True).
  - The newer save lists `Skyrim.esm`, `AsIs.esp`, `Gone.esp` (not in MO2) and `Overrides.ESP` (case differs), plus one light plugin `Light.esp`; also add a `.skse` co-save.
  - Make `Big.esp` active and absent from the save, so it shows under `new`.
  - **Checks:**
    - default picks the newer save;
    - `missing == [{"plugin": "Gone.esp", "status": "not installed"}]` (case-different `Overrides.ESP` isn't missing); `new` contains `Big.esp`;
    - Papyrus is first in `sections`; the co-save size is reported; `recent` has both saves, newest first;
    - `save: "older"` picks the older one;
    - a damaged save → an error naming the file;
    - an empty saves folder → an error naming the folder.
  - Remove the files afterwards.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement and register**. Description: what it reads and compares, "Reads only".
- [ ] **Step 4: Version, README, CHANGELOG, tool count 43**; run both checks.
- [ ] **Step 5: Commit** `inspect_save tool (v0.24.0)`

### Task 3: live test on the build

- [ ] **Step 1:** Run the branch's `saves.py` on all 14 live saves outside MO2. Every save must parse, and the sections must add up to the body size.
- [ ] **Step 2:** For the newest save, compare its plugin lists with the profile's `plugins.txt` and `loadorder.txt`, and explain each missing or new plugin.
- [ ] **Step 3:** Fix anything test-first and ledger it.
- [ ] **Step 4: Commit** (only if anything changed).
