# build_patch (PR 7, v0.22.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn lost record changes into a patch Wasarion makes himself in xEdit. The tool takes the `record_conflicts` result for the winning plugins he names and writes two files into xEdit's `Edit Scripts` folder: a plan, and one generic xEdit script that builds the patch from the plan. Once he has saved the patch, `verify` checks it against the plan, field by field.

**Architecture:**
- `patches.py` (pure, no MO2): the field-group table, picking which plugin each lost field comes back from, the plan file format (write and read), and the verify comparison. It reuses `records.py` (`find_losses`, `Scanner`, `same_field`).
- `mo2_mcp/apply_patch_plan.pas`: the generic xEdit script, shipped with the plugin and copied to `Edit Scripts\Step - Apply Patch Plan.pas`.
- `build_patch` in `tools.py`: finds xEdit through MO2's executables (`toollogs.tool_folders`), writes the files (`writes=True`), or verifies.

**Tech Stack:** Python standard library; xEdit Pascal script (JvInterpreter dialect, as in the 21 Nov scripts).

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md`, section "PR 7 — build_patch". Versions moved up by one, so this is 0.22.0.

## Global Constraints

- Standard library + `mobase` + PyQt6 only.
- `mobase` is used only through `self.invoke`.
- `writes=True`, `main_thread=False`, `timeout=600`. It writes only into xEdit's `Edit Scripts` folder, and never a plugin.
- Log with f-strings; no personal paths in the repo.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.22.0: `plugin.py`, README row and status line, CHANGELOG, tool count 40.

## Facts from the spike on the live build (22 Nov)

- `find_losses` over 291 plugins: 11 s. 9,435 losses; 1,755 records have **reverted** fields (the winner put back the master's value).
- By record type: CELL 812, REFR 385, LAND 206, SNDR 196, WEAP 183, WRLD 144, ARMO 76, NPC_ 52, others fewer.
- Biggest reverting winners: Occlusion.esp (367), Ambiance.esp (356), WACCF (217), Immersive Sounds (154), SLSR (138), Relighting (131). Several are generated (Occlusion, DynDOLOD) — patching those is pointless, which is why `winners` is required.
- 246 fields have more than one loser whose change was reverted (e.g. USSEP and Odin both changed a SPEL condition).
- Repeating subrecords (lists) in those records: LAND layers (ATXT/BTXT/VTXT), SNDR sounds (ANAM), NPC_ items/tints/head parts/perks/packages/factions, QUST/PERK/SCEN structures, effects (EFID/EFIT), conditions (CTDA).
- **The 21 Nov NPC patch** (103 NPCs, verified field by field after saving) used these xEdit paths, all of which worked:
  - single subrecords by signature: AIDT, NAM9, NAMA, SPOR, HCLF, ECOR, FTST, QNAM, INAM, ACBS, OBND, DNAM, OCOR, VMAD, TPLT;
  - groups: `Packages` (PKID), `Items` (CNTO + COCT), `Actor Effects` (SPLO + SPCT), `Perks` (PRKR + PRKZ), `KWDA` (+ KSIZ), `Factions` (SNAM), `Head Parts` (PNAM), `Tint Layers` (TINI, TINC, TINV, TIAS).
- The hand-made plan has 103 lines; its winners are EVE - Ghost Mechanics (65), FacegenForKids (24) and Consistent Older People (14). Rebuilding it with the tool (ignoring the saved patch) is the live test.

## Rulings made while planning

1. **Only reverted fields are taken back.** A reverted field is one where the winner put back the master's value, which almost always means a missing patch. Overwritten fields (the winner made its own change) are left alone: that's usually on purpose. This is what the 21 Nov NPC patch did.
2. **If several losers changed a field the winner reverted, the last one in load order is used.** That is the value the game would have had without the winner.
3. **Field-group table (verified only):**
   - NPC_: the groups listed above.
   - Any record: CNTO/COCT → `Items;COCT`; KWDA/KSIZ → `KWDA;KSIZ`.
   - Any other subrecord that appears **at most once** in every version involved is copied by its signature.
   - **Skipped with a reason**:
     - a subrecord that repeats and isn't in the table;
     - one that is nested in xEdit: MODL/MODT/MODS and MOD2–MOD5 with their T/S parts, EFID/EFIT, CTDA/CIS1/CIS2, DEST/DSTD/DSTF/DMDL/DMDT, ICON/MICO;
     - anything in LAND, NAVM, QUST, PERK, SCEN or PACK.

   A record with any skipped field is left out entirely, never half-patched. Cost if wrong: fewer records patched, never wrong ones. `verify` catches a path that turns out to be wrong.
4. **One generic script; the plan says what to do.**
   - A plan token is `path[;path…]=Source.esp`. The script copies each path from the source's version, so the Python table is the only list of paths.
   - The plan's first line is `# mo2-mcp patch plan 1|<Patch>.esp`.
   - Plans are kept in `Edit Scripts\mo2-mcp\<name>.txt`. `last.txt` holds the newest name, which the script offers as the default in an input box.
5. **The script creates the patch ESL-flagged and never saves.** It stops if a plugin with that name is already loaded. It reports records it can't find, and records that are now won by a plugin other than the one in the plan.
6. **Writing is refused:**
   - if a plan with that name exists, unless `overwrite: true`;
   - if `Step - Apply Patch Plan.pas` exists but wasn't written by mo2-mcp (its first line lacks the marker `{ mo2-mcp: Step - Apply Patch Plan`).
7. **`winners` is required.** Generated plugins (Occlusion, DynDOLOD, PGPatcher) must never be picked by accident.

## Review Focus

1. A name with path characters (`..\x`, `a/b`, `:`) or an empty name → refused before any file is written.
2. A plan line for a record whose winner or source plugin is no longer active or no longer has the record, in `verify` → reported per record, not a crash.
3. `verify` when the patch isn't active, isn't loaded after the winner, or has extra records not in the plan → each reported clearly.
4. No xEdit executable configured, or its `Edit Scripts` folder missing → a clear error, nothing written.
5. Field comparison in `verify` uses `records.same_field`, so FormIDs through other master indexes, reordered lists and float rounding don't count as differences.

---

### Task 1: `patches.py` — plan building

**Files:**
- Create: `mo2_mcp/patches.py`
- Test: `tests/test_e2e.py`, pure section after the interface tests

**Interfaces:**
- **Field groups:**
  - `GROUPS: dict[tuple[str, str], tuple[str, ...]]`: `(record sig or "*", subrecord) -> xEdit paths`. For example `("NPC_", "PKID"): ("Packages",)`, `("*", "CNTO"): ("Items", "COCT")`, `("*", "COCT"): ("Items", "COCT")`.
  - `NESTED: frozenset[str]` and `SKIP_TYPES: frozenset[str]` (Ruling 3).
  - `def paths_for(sig: str, field: str, repeats: bool) -> tuple[str, ...] | None`: the xEdit paths, or None when the field can't be patched.
- **Records:**
  - `@dataclass class PlanRecord: master: str, object_id: int, winner: str, edid: str, sig: str, parts: list[tuple[tuple[str, ...], str]]`. Each part is (paths, source plugin), in field order.
  - `@dataclass class Skipped: record: str, winner: str, field: str, reason: str`.
  - `def plan(losses: list[records.Loss], sources: list[records.Source], scan: records.Scanner, winners: set[str]) -> tuple[list[PlanRecord], list[Skipped]]`:
    - only losses whose winner's name (lower case) is in `winners` and that have reverted fields;
    - Ruling 2 picks the source of each field;
    - fields that share paths are merged into one part;
    - `repeats` is read from the versions (`scan.versions` for winner and source);
    - records sorted by master, then object ID.
- **Plan file:**
  - `def plan_text(patch: str, recs: list[PlanRecord]) -> str`: header line, then `master|OOOOOO|winner|edid|p1;p2=Source|…` per record, CRLF line ends.
  - `def read_plan(text: str) -> tuple[str, list[PlanRecord]]`: the patch name and the records. `sig` stays "" (the plan doesn't carry it). Raises `ValueError` on a bad header.

- [ ] **Step 1: Write the failing tests**

```python
from mo2_mcp import patches as pt
check("patch paths: table, single, repeating, nested, skipped type",
      [pt.paths_for("NPC_", "PKID", True), pt.paths_for("CONT", "CNTO", True), pt.paths_for("NPC_", "AIDT", False),
       pt.paths_for("SNDR", "ANAM", True), pt.paths_for("ARMO", "MOD4", False), pt.paths_for("LAND", "VHGT", False)]
      == [("Packages",), ("Items", "COCT"), ("AIDT",), None, None, None])
recs_ = [pt.PlanRecord("skyrim.esm", 0x013292, "FacegenForKids.esp", "Kayd", "NPC_",
                       [(("AIDT",), "AI Overhaul.esp"), (("Items", "COCT"), "AI Overhaul.esp")])]
txt_ = pt.plan_text("Test Patch.esp", recs_)
check("plan text format", txt_.splitlines() == ["# mo2-mcp patch plan 1|Test Patch.esp",
      "skyrim.esm|013292|FacegenForKids.esp|Kayd|AIDT=AI Overhaul.esp|Items;COCT=AI Overhaul.esp"] and "\r\n" in txt_)
name_, back_ = pt.read_plan(txt_)
check("plan round trip", name_ == "Test Patch.esp" and [(r.master, r.object_id, r.winner, r.edid, r.parts) for r in back_]
      == [(r.master, r.object_id, r.winner, r.edid, r.parts) for r in recs_])
check("plan refuses a file without the header", raises(ValueError, pt.read_plan, "skyrim.esm|000001|x|y|A=b"))
```

`plan()` itself is tested in Task 3 through real plugins (it needs a `Scanner`).

- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement** per the interfaces and Rulings 1–3. The docstring explains reverted vs overwritten, and says the paths were verified on the 21 Nov NPC patch.
- [ ] **Step 4: Run both checks; expect PASS**
- [ ] **Step 5: Commit** `patches.py: field groups and the patch plan format`

### Task 2: `patches.py` — verify

**Interfaces:**
- `@dataclass class Check: record: str, problem: str, field: str = "", expected_from: str = ""`
- `def verify(patch: str, recs: list[PlanRecord], sources: list[records.Source]) -> tuple[int, list[Check]]`, returning (records checked, problems):
  - Patch not among `sources` → one Check `problem="patch not active"`, 0 checked.
  - **Per plan record:**
    - the record must be in the patch (`missing in patch`);
    - the patch must be the last plugin with it (`not winning: <plugin>`);
    - the winner and every source must still have it (`<plugin> no longer has this record`);
    - every subrecord type in patch/winner/sources (except `records.SKIP_FIELDS`) must equal the source's version when it belongs to a planned part, otherwise the winner's version (`records.same_field`); a difference gives `problem="differs", field, expected_from`.
  - Records in the patch that aren't in the plan → `extra record`.
  - A part's paths map back to subrecord types through `GROUPS` (a path that is a signature is itself).

- [ ] **Step 1:** Failing tests come in Task 3 (they need plugins); write them there first. In this task, add only the dataclass and the function, then run pyright.
- [ ] **Step 2: Commit** together with Task 3's first green run. Recorded as a ruling in the ledger: verify has no test before Task 3.

### Task 3: the `build_patch` tool (v0.22.0) and the xEdit script

**Files:**
- Create: `mo2_mcp/apply_patch_plan.pas`.
  - First line: `{ mo2-mcp: Step - Apply Patch Plan`.
  - Based on the 21 Nov `Step - NPC Conflict Patch.pas`: `InputQuery` for the plan name (default from `mo2-mcp\last.txt`), read the plan, stop if the patch is loaded, `AddNewFileName(patch, True)`, then for each record: find it, copy the winner's version, and for each part copy each path from the source's version (remove first; copy if present).
  - It reports MISSING and NOTE lines, ends with `SortMasters`, `CleanMasters` and a count, and never saves.
- Modify:
  - `mo2_mcp/tools.py`: `build_patch`; register it after `record_conflicts`;
  - `plugin.py`: 0.22.0;
  - README: tool row; status line "except `build_patch` (new; tested on the live build outside MO2)";
  - CHANGELOG.
- Test: `tests/test_e2e.py`, MCP section after `record_conflicts`.

**Interfaces:**
- **Arguments:**
  - `name`: required; `[A-Za-z0-9 _.&()'-]{1,80}` after stripping a `.esp`;
  - `winners`: list, required unless `verify`;
  - `plugins`, `ignore`, `signatures`, `include_official`: as in `record_conflicts`;
  - `overwrite`: bool;
  - `verify`: bool.
- **xEdit:** from `customExecutables` in `ModOrganizer.ini`, then `toollogs.tool_folders(..., "xedit")` with `Edit Scripts` inside. Plans go in `Edit Scripts\mo2-mcp\`.
- **Result (build):**
  - `patch`, `plan_file`, `script_file`;
  - `records`, `fields`, `by_winner: {plugin: n}`;
  - `skipped: [{record, winner, field, reason}]` (at most 50, plus `skipped_more`);
  - `examples`: the first 10 plan lines;
  - `next_steps`: "Run xEdit through MO2 with all plugins, right-click a plugin > Apply Script > Step - Apply Patch Plan, enter <name>, check the records, close xEdit and save. Then run build_patch with verify: true."
  - Zero records → `ToolError`, nothing written.
- **Result (verify):** `{patch, records_checked, ok: bool, problems: [...] (max 100)}`.

- [ ] **Step 1: Write the failing e2e test.**
  - **Plugins** (reusing the `record_conflicts` fixtures' style): `PBase.esm` has NPC_ 0x100 with `AIDT`=a, two `PKID`, and `EDID`; it also has SNDR 0x200 with two `ANAM`. `PFix.esp` changes AIDT to b and the packages to c,d, and changes SNDR's ANAMs. `PWin.esp` reverts all of these to the base values.
  - **Executables:** point the test's `ModOrganizer.ini` SSEEdit binary at a temp folder that has an `Edit Scripts` folder, and restore it afterwards.
  - **Checks:**
    - `build_patch` without winners → error;
    - with `winners: ["PWin.esp"]` → 1 record (NPC_ with parts `AIDT=PFix.esp` and `Packages=PFix.esp`); the SNDR is skipped with field ANAM;
    - the plan file text, `last.txt` and the script file (its first line has the marker) all exist;
    - a second run without `overwrite` → error;
    - a script file without the marker → error;
    - a bad name → error.
  - **Verify:**
    - write `Test Patch.esp` as the correct patch (the winner's record with PFix's AIDT and packages) → `ok: true`;
    - write it with the wrong AIDT → `problems == [{"record": …, "problem": "differs", "field": "AIDT", "expected_from": "PFix.esp"}]`;
    - patch not active → `patch not active`.
  - Remove the plugins and files afterwards.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement `build_patch`, Task 2's `verify`, and the script.** Register the tool: `writes=True`, `main_thread=False`, `timeout=600`.
- [ ] **Step 4: Version, README, CHANGELOG, tool count 40**; run both checks; expect FAILURES: [], pyright 0.
- [ ] **Step 5: Commit** `build_patch: plan + generic xEdit script, and verify (v0.22.0)`

### Task 4: live test on the build

- [ ] **Step 1: Rebuild the NPC patch plan.** Run the branch code outside MO2 with `winners` = the three NPC winners and `ignore: ["Step Test - NPC Conflict Patch.esp"]`. Write it to a temporary `Edit Scripts`-like folder in `%TEMP%`, **not** xEdit's.
- [ ] **Step 2: Compare it with the hand-made `Step - NPC Conflict Patch.txt`**, record by record and field by field. Explain every difference (path naming such as `Items;COCT` vs `Items` is expected).
- [ ] **Step 3: Run `verify` on the saved `Step Test - NPC Conflict Patch.esp`** against the rebuilt plan. Expected: ok, or differences explained by the path naming.
- [ ] **Step 4: Fix any noise** test-first; each rule change gets a `Ruling:` line in the ledger.
- [ ] **Step 5: Commit** `build_patch: tuned on the live build` (only if anything changed).

Running the generic script in xEdit is Wasarion's step after the merge. It isn't part of this branch.
