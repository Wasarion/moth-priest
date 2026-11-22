# inspect_save: Papyrus scripts and orphans (PR 10, v0.25.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `inspect_save` also reads the start of the save's Papyrus block and adds a `papyrus` section:
- how many scripts the save defines and how many script instances it holds;
- which scripts have the most instances, and the mod that provides each one's `.pex`;
- **orphaned scripts**: scripts the save defines or uses whose `.pex` no longer exists in the virtual Data folder. These are what ReSaver lists as undefined and cleans.

**Architecture:**
- `saves.py`: `read()` keeps the raw Papyrus block (global data type 1001). The new `papyrus(block) -> Papyrus` reads its version, string table, script definitions and script instances. Reading stops there; the rest (references, arrays, active scripts) is not read.
- `inspect_save` builds the VFS index (as the checkers do) to find each script's `.pex` and the mod that wins it.

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md`, PR 9, "reading the Papyrus section (script instances whose `.pex` no longer exists = orphaned scripts) is a later step". This is that step.

## Global Constraints

- Standard library + `mobase` + PyQt6 only.
- `mobase` is used only through `self.invoke`.
- `inspect_save` stays read-only: `main_thread=False`, `timeout=300`.
- Log with f-strings; no personal paths.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.25.0: `plugin.py`, README row, CHANGELOG. The tool count stays 43.

## Facts from the spike on the live saves (22 Nov, all 14 saves)

- **Papyrus block (global data type 1001), 7.0 MB in the newest save:**
  - u16 version: **6**;
  - **u32** string count (39,298), then that many wstrings (u16 length + cp1252);
  - u32 script count (5,852). Each script is a u32 name index, a u32 type index, a u32 member count, then the members at 8 bytes each (u32 name index + u32 type index);
  - u32 instance count (55,922). Each instance is **20 bytes**: u64 id, **u32 script-name index at offset 8**, then 8 bytes not needed here.
- **Validation:** in all 14 saves, every instance's index at offset 8 names one of the defined scripts. Offsets 0 and 12 never do, and offset 4 only by chance. My first guess (offset 4) gave nonsense ("iLearnedSomething" 31,402), which is why the tool must check every index.
- **Top scripts (all saves alike):** ReferenceAlias 9,512, ObjectReference about 6,400, mineorefurniturescript 1,851, GlobalVariable about 1,700.
- **No orphans** in any save: every defined script has a `.pex` in the VFS. Instances total 54,110–56,622 per save.
- **Speed:** reading the strings, scripts and instances of a 7 MB block in pure Python takes a fraction of the 0.6 s save read.

## Rulings made while planning

1. **Reading is SE only** (u32 string count and indexes). Every index must point into the string table, and every instance's name must be a defined script. Otherwise `papyrus` becomes `{"error": …}` and the rest of `inspect_save` still answers.
2. **Orphan rule:** a script is orphaned when it is defined in the save or named by an instance, and `scripts\<name>.pex` is not in the VFS. The engine's built-in types also have `.pex` files in `Skyrim - Misc.bsa`, so they never show as orphans; the spike confirms 0.
3. **Top scripts:** up to `max_scripts` (default 15), as `{script, instances, mod}`. The mod is the owner of the winning `.pex`, or "" if there is none.
4. **No cleaning, ever.** The note points to ReSaver for cleaning orphans and says to use a throwaway save first.
5. **The VFS index** (about 4 s on the live build) is only built when the save has a Papyrus block.

## Review Focus

1. A damaged Papyrus block (counts past the end, an index out of range) → `papyrus.error`, never a crash and never a failed `inspect_save`.
2. A save without a Papyrus block, or one of 0 bytes → `papyrus: {"found": false}`.
3. Script name case: `.pex` lookup is case-insensitive (VFS paths are lower case).
4. Huge counts with small blocks (a crafted save): the loops are bounded by the block size.

---

### Task 1: `saves.papyrus`

**Files:**
- Modify: `mo2_mcp/saves.py`; `tests/fixtures.py` (`make_ess(..., scripts=None)` builds a valid Papyrus block: version 6, string table, script definitions with one member, instances 20 bytes each)
- Test: `tests/test_e2e.py`, pure section

**Interfaces:**
- `Save.papyrus: bytes` (the raw block; `b""` when absent)
- `@dataclass class Papyrus: version: int, strings: int, scripts: list[str], instances: dict[str, int]`
- `def papyrus(block: bytes) -> Papyrus`. Raises `SaveError` for anything malformed (Ruling 1).

- [ ] **Step 1: Failing tests:**
  - `make_ess(..., scripts={"MyQuestScript": 3, "ObjectReference": 2})` gives a Papyrus with those scripts and instance counts;
  - an index past the string table → `SaveError`;
  - an instance count larger than the block can hold → `SaveError`;
  - `read()` on a save made without `scripts` has a `papyrus` field that `papyrus()` can still read (zero-filled block → `SaveError`, which the tool will turn into an error entry).
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run both checks; expect PASS**
- [ ] **Step 5: Commit** `saves.py: read the Papyrus block's scripts and instances`

### Task 2: `papyrus` in `inspect_save` (v0.25.0)

**Files:** `mo2_mcp/tools.py`, `plugin.py`, `README.md`, `CHANGELOG.md`, `tests/test_e2e.py` (MCP section)

**Interfaces:**
- `inspect_save` gets `max_scripts` (default 15).
- The result gets `papyrus`:
  - `{found: true, version, strings, scripts_defined, instances, top_scripts: [{script, instances, mod}], orphaned: [{script, instances}]}`;
  - or `{found: false}`, or `{found: true, error}`.
- The note says how to read orphans, and that ReSaver is the cleaning tool (Ruling 4).

- [ ] **Step 1: Failing e2e test.**
  - Write a fixture save using `MyQuestScript` (5 instances) and `GoneScript` (2 instances).
  - Put `scripts/myquestscript.pex` in a fake mod; there is no `.pex` for `GoneScript`.
  - **Checks:**
    - `top_scripts` starts with `{"script": "MyQuestScript", "instances": 5, "mod": <that mod>}`;
    - `orphaned == [{"script": "GoneScript", "instances": 2}]`;
    - a save with a broken Papyrus block → `papyrus.error`, and the rest of the result is still there.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Version, README row text, CHANGELOG**; run both checks.
- [ ] **Step 5: Commit** `inspect_save: Papyrus scripts, top scripts and orphans (v0.25.0)`

### Task 3: live test

- [ ] **Step 1:** Run the branch code on all 14 saves outside MO2. Expected: 0 orphans; instance totals match the spike; the top scripts with their mods (vanilla BSA, USSEP).
- [ ] **Step 2:** Fake one orphan. In a copy of the newest save's data, rename one script name in the string table and check it's reported. Not a real file; in memory only.
- [ ] **Step 3: Commit** (only if anything changed).
