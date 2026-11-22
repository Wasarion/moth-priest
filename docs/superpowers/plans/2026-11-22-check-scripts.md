# check_scripts (PR 4, v0.19.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool that checks Papyrus scripts in three ways:
- overridden scripts whose winning copy lacks what another mod's copy has;
- script properties that plugins set but the winning script doesn't declare;
- errors in `Papyrus.0.log`, by script and by the mod that wins it.

**Architecture:**
- `pex.py` reads compiled Papyrus (`.pex`).
- `scripts.py` holds the pure logic:
  - the VMAD reader;
  - declared properties through the parent chain;
  - the override comparison;
  - the Papyrus log reader.
- `check_scripts` in `tools.py` joins these with the `vfs.py` index and the `records.py` scanner. It runs on the worker thread.

**Tech Stack:** Python standard library (`struct`, `re`); mobase only in `tools.py`.

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md`, section "PR 4 — check_scripts (Papyrus) and pex.py". Versions moved up by one after check_textures got its own PR, so this is 0.19.0.

## Global Constraints

- Standard library + `mobase` + PyQt6 only.
- `mobase` is used only through `self.invoke`.
- The tool reads only: `writes=False`, `main_thread=False`, `timeout=900`.
- Log with f-strings; no personal paths.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.19.0:
  - `plugin.py`;
  - README row and status line;
  - CHANGELOG;
  - tool count 37.
- Anti-goals:
  - no noise: tune on the live build;
  - no slow tool: about a minute for the whole build.

## Facts from the spike on the live build (22 Nov, throwaway scripts in %TEMP%)

**Scripts**
- 16,754 winning `scripts\*.pex`; 2,087 have more than one source.
- The parser below read every one, winners and losers, with no failure.
- Reading all of them took about 5 s, plus 5 s for the VFS index.
- The object's `size` field always equals the bytes of the object data + 4.

**Overridden scripts**
- 246 overrides have a loser with properties, states or functions the winner lacks.
- 196 of them only lose against the base game's archives. These are mostly USSEP emptying unused fragments on purpose.
- 50 lose against another mod. Examples:
  - AYOP Companions lacks `peltstorage`, `playeralias` and `targetskins` from Cutting Room Floor;
  - WACCF's SPID patch and SPID for Footprints replace whole scripts;
  - DynDOLOD DLL NG replaces DynDOLOD Resources' scripts.

**Properties set by plugins (VMAD)**
- 32,158 winning records have scripts: 34,870 scripts and 99,895 properties.
- In mod plugins (16 of them), 288 set properties are not declared by the winning script. WACCF's SPID patch accounts for 186 and CACO for 65; AYOP Companions, Moon and Star and TGR have 5–7 each.
- In official plugins (Dawnguard, Dragonborn, CC), 33 are not declared: these are vanilla leftovers.
- 14 records name a script that no mod or archive provides: 2 in mod plugins (AYOP Companions, Thieves Guild Requirements), 12 in official plugins.
- One damaged VMAD, in CompassNavigationOverhaul.esp.
- Time: 64 s for all winning records. Skipping record types that cannot have scripts should bring this down; measure in Task 4.

**Papyrus log**
- `bEnableLogging=0` in the profile's INI, and there is no `Logs\Script` folder.
- The log part is tested on a synthetic log only. A live check needs Wasarion to turn logging on and play once (stated in the PR).

## PEX layout (big-endian; verified on all 16,754 files)

`wstring` = u16 length + bytes (cp1252).

**Header and tables**
- **Header:**
  - magic u32 `0xFA57C0DE`. If the file is little-endian (`DE C0 57 FA`, Fallout 4), raise `PexError("not a Skyrim script")`.
  - major u8, minor u8, game id u16, compile time u64;
  - source name, user name, machine name: each a wstring.
- **String table:** u16 count, then that many wstrings. Every name below is a u16 index into it.
- **Debug info:** u8 flag. If not 0:
  - modification time u64;
  - u16 function count, then for each: object u16, state u16, function u16, type u8, u16 n, then n × u16 line numbers.
- **User flags:** u16 count, then for each: name u16, flag u8.

**Objects:** u16 count. For each object:
- name u16, size u32;
- parent u16 (`""` = none), doc u16, user flags u32, auto state u16;
- **variables:** u16 count; each is name u16, type u16, user flags u32, value.
- **properties:** u16 count. Each is name u16, type u16, doc u16, user flags u32, flags u8, then:
  - an auto-variable name u16 if `flags & 4`;
  - a read function if `flags & 5 == 1`;
  - a write function if `flags & 6 == 2`.
- **states:** u16 count. Each is name u16, u16 function count, then for each function: name u16 + function.

**Values and functions**
- **Value:** type u8.
  - 0 = none;
  - 1 = identifier, u16;
  - 2 = string, u16;
  - 3 = int, i32;
  - 4 = float, f32;
  - 5 = bool, u8.
  - Any other type: `PexError`.
- **Function:**
  - return type u16, doc u16, user flags u32, flags u8;
  - u16 params of (name u16, type u16);
  - u16 locals of (name u16, type u16);
  - u16 instructions, each an opcode u8 plus its arguments as values.
- **Arguments per opcode** 0..35: `[0,3,3,3,3,3,3,3,3,3,2,2,2,2,2,3,3,3,3,3,1,2,2,3,2,3,1,3,3,3,2,2,3,3,4,4]`.
  - Opcodes 23 (callmethod), 24 (callparent) and 25 (callstatic) are then followed by an int value n and n more values.
  - An opcode above 35: `PexError`.
- **Truncated data:** `struct.error` / `IndexError` → `PexError`.

## VMAD layout (little-endian; verified on 32,158 records)

**Header:** version i16, object format i16, u16 script count. Then for each script:
- name: wstring;
- status u8, only if version ≥ 4;
- u16 property count.

**Each property:**
- name: wstring;
- type u8;
- status u8, only if version ≥ 4;
- value, by type:
  - 1 object: 8 bytes;
  - 2: wstring;
  - 3 int, 4 float: 4 bytes;
  - 5 bool: 1 byte;
  - 11–15: arrays of 1–5. Each array is a u32 count, then that many items.
- Any other type: `ValueError`.

**Not read:** fragment and alias data after the scripts (QUST, INFO, PACK, PERK, SCEN). The quest's own fragment script (`QF_…`) is in the scripts list and is checked; scripts on quest aliases are not (Ruling 3).

## Rulings made while planning (from the spike)

1. **Overrides against the base game are not listed by default.**
   - Losers that are the base game's archives or official plugins' archives (the `game` set as in `check_textures`) are only counted, as `official_losers`.
   - `include_official` lists them.
   - Why: those differences are USSEP's and other fixes' deliberate cleanups.
   - Cost: a mod that drops a vanilla property by mistake is shown only as a count.
2. **Undeclared properties set by official plugins are only counted** (`official_undeclared`, `official_missing_scripts`) unless `include_official`. Like `missing_assets`.
3. **Quest alias scripts are not checked.** The fragment and alias layout varies per record type.
   - Cost: a property-not-found error on an alias script is not found. The Papyrus log part still shows it.
4. **An override that lacks a property some winning record sets** is marked: the example lists it under `set_by_records`. This ties part 1 to part 2, as in the VSO/USSEP elevator case.
5. **Record types that cannot carry VMAD are skipped** when scanning: `LAND, NAVM, NAVI, CELL, WRLD, DIAL, GRAS, TXST, STAT`. Measure the time saved in Task 4. Cost: none if xEdit's definitions agree; check them in Task 4.

## Review Focus

1. A PEX without debug info, one with user flags, a Fallout 4 PEX, or a truncated PEX → listed under `unreadable`, never a crash.
2. VMAD version 3 (no status bytes), object format 1, arrays of each type, and a truncated VMAD → counted per plugin under `unreadable`, and the rest is still checked.
3. Parent chains:
   - a missing parent → the script's properties are "unknown" and not reported;
   - a cycle (A extends B extends A) → stops;
   - a parent named in a different letter case.
4. Papyrus log: missing, empty, non-UTF-8 bytes, CRLF line ends, and continuation lines without a timestamp.
5. Name case everywhere: VMAD `MyScript` vs file `myscript.pex`; property `MyProp` vs declared `myprop`.

---

### Task 1: `pex.py` — read compiled Papyrus

**Files:**
- Create: `mo2_mcp/pex.py`
- Modify: `tests/fixtures.py` (add `make_pex`)
- Test: `tests/test_e2e.py` (pure section, after DDS)

**Interfaces:**
- Produces:
  - `class PexError(ValueError)`;
  - `@dataclass class Script: name: str; parent: str; properties: list[str]; states: dict[str, list[str]]`. `parent` is lower case and `""` for none. `properties` are lower case. `states` maps each lower-case state name (`""` = the empty state) to its lower-case function names.
  - `def read(data: bytes) -> Script` returns the first object.
- `fixtures.make_pex(name, parent="", props=(), states=None, debug=True, user_flags=False, little_endian=False) -> bytes`:
  - `props` is a list of `(name, kind)`, where kind is `"auto"` (flags 4), `"read"` (flags 1, with a read function) or `"full"` (flags 3, read + write functions);
  - `states` is a dict of state name → function names; default `{"": ["OnInit"]}`;
  - every function has 2 instructions: `assign` (opcode 13, 2 args) and `callmethod` (opcode 23, 3 args + int 2 + 2 values), so the varargs rule is used.

- [ ] **Step 1: Write the failing tests**

```python
from mo2_mcp import pex
from fixtures import make_pex
s = pex.read(make_pex("MyQuestScript", "Quest", [("PlayerRef", "auto"), ("Count", "read"), ("Gold", "full")],
                      {"": ["OnInit", "OnUpdate"], "Busy": ["OnUpdate"]}))
check("pex reads name, parent, properties, states",
      (s.name, s.parent, s.properties, s.states) == ("MyQuestScript", "quest", ["playerref", "count", "gold"],
                                                     {"": ["oninit", "onupdate"], "busy": ["onupdate"]}))
check("pex without debug info or with user flags", pex.read(make_pex("A", debug=False, user_flags=True)).name == "A")
check("pex refuses Fallout 4 (little-endian)", raises(pex.PexError, pex.read, make_pex("A", little_endian=True)))
check("pex refuses truncated data", raises(pex.PexError, pex.read, make_pex("A", props=[("P", "full")])[:-5]))
check("pex refuses not a pex", raises(pex.PexError, pex.read, b"DDS " + bytes(100)))
```

- [ ] **Step 2: Run them; expect FAIL** (`No module named 'mo2_mcp.pex'`)

Run: `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py > /tmp/e2e.txt 2>&1; grep -n "pex\|FAILURES" /tmp/e2e.txt`

- [ ] **Step 3: Implement `pex.py`** exactly per "PEX layout" above. Use a small reader class with `u(fmt)`, `ws()` and `value()` methods. Credit the layout source in the docstring: UESP's "Compiled Script File Format", checked on the live build.

- [ ] **Step 4: Run both checks; expect the pex tests PASS, FAILURES: [], pyright 0**

- [ ] **Step 5: Commit** `pex.py: read compiled Papyrus scripts`

### Task 2: `scripts.py` — VMAD, declared properties, comparison, Papyrus log

**Files:**
- Create: `mo2_mcp/scripts.py`
- Modify: `tests/fixtures.py` (add `make_vmad`)
- Test: `tests/test_e2e.py` (pure section)

**Interfaces:**
- Consumes: `pex.read`, `pex.Script`, `pex.PexError`.
- Produces:
  - `def vmad_scripts(raw: bytes) -> list[tuple[str, list[str]]]`: script names as written, and their property names as written. Raises `ValueError` on damaged data.
  - `def declared(name: str, load) -> set[str] | None`. `load(script_lower) -> pex.Script | None` (`None` = no file). Returns every property declared by the script and its parents (lower case). Returns `None` if the script itself is missing, or if any parent is missing or unreadable. Stops at a cycle. Results are cached by the caller.
  - `@dataclass class Lacks: properties: list[str]; states: list[str]; functions: list[str]`. Functions are written `"state.function"` (`".oninit"` for the empty state).
  - `def compare(winner: pex.Script, loser: pex.Script) -> Lacks | None` returns `None` when the winner lacks nothing.
  - `@dataclass class LogEntry: kind: str; category: str; script: str; message: str`.
    - `kind`: `"error"` | `"warning"`.
    - `category`: `"property_not_found"` | `"missing_script"` | `"unbound_script"` | `"other"`.
    - `script`: lower case, `""` if unknown.
  - `def read_log(lines) -> tuple[list[LogEntry], dict[str, int]]`. The dict holds `{"lines": n, "stack_dumps": n, "max_suspended_stacks": n}`.
- `fixtures.make_vmad(scripts, version=5, obj_format=2) -> bytes`:
  - `scripts` is a list of `(name, [(prop, type, payload)])`;
  - `payload` is the raw value bytes for that type; the test builds them with `struct`.

**Log rules:**
- **Timestamp:** a line starting with `[` that is not a tab-indented stack frame starts an entry. The timestamp ends at the first `] `.
- **Kind:** the message starts with `error: ` or `warning: `.
- **Script and category**, first match wins:
  1. `Property (\S+) on script (\S+) attached to .* cannot be initialized` → `property_not_found`, group 2.
  2. `Cannot open store for class "(\w+)"` → `missing_script`.
  3. `Unable to bind script (\w+) to` → `unbound_script`.
  4. Otherwise, the first following tab-indented frame's `- "(\w+)\.psc"` → `other`.
- **Counters:**
  - `Suspended stack count is (\d+)` → the max;
  - each `Dumping stack` / `Dumping stacks` line → `stack_dumps`.
- **Message text:** trimmed to 200 characters.

- [ ] **Step 1: Write the failing tests**

```python
from mo2_mcp import scripts as sc
from fixtures import make_vmad
obj = struct.pack("<HhI", 0, 0, 0x14)            # object format 2: unused, alias, FormID
raw = make_vmad([("MyScript", [("PlayerRef", 1, obj), ("Name", 2, struct.pack("<H", 2) + b"hi"),
                               ("Items", 11, struct.pack("<I", 2) + obj + obj), ("Flags", 15, struct.pack("<I", 3) + b"\1\0\1")]),
                 ("Other", [])])
check("vmad scripts and properties", sc.vmad_scripts(raw) == [("MyScript", ["PlayerRef", "Name", "Items", "Flags"]), ("Other", [])])
check("vmad version 3 has no status bytes", sc.vmad_scripts(make_vmad([("A", [("P", 3, b"\0" * 4)])], version=3)) == [("A", ["P"])])
check("vmad damaged raises ValueError", raises(ValueError, sc.vmad_scripts, raw[:-3]))
lib = {"child": pex.read(make_pex("Child", "Base", [("Own", "auto")])), "base": pex.read(make_pex("Base", "", [("Inherited", "auto")])),
       "loopa": pex.read(make_pex("LoopA", "LoopB")), "loopb": pex.read(make_pex("LoopB", "LoopA")),
       "orphan": pex.read(make_pex("Orphan", "Gone"))}
check("declared walks parents", sc.declared("Child", lib.get) == {"own", "inherited"})
check("declared: missing script or parent is None, a cycle stops",
      sc.declared("Nope", lib.get) is None and sc.declared("Orphan", lib.get) is None and sc.declared("LoopA", lib.get) == set())
w = pex.read(make_pex("S", props=[("A", "auto")], states={"": ["OnInit"]}))
l = pex.read(make_pex("S", props=[("A", "auto"), ("B", "auto")], states={"": ["OnInit", "OnLoad"], "Busy": ["OnLoad"]}))
check("compare lists what the winner lacks", sc.compare(w, l) == sc.Lacks(["b"], ["busy"], [".onload", "busy.onload"])
      and sc.compare(l, w) is None)
log = ["[11/22/2026 - 10:00:00AM] Papyrus log opened (PC-64)",
       "[11/22/2026 - 10:00:01AM] warning: Property Gold on script MyScript attached to (0001A2B3) cannot be initialized because the script no longer contains that property",
       "[11/22/2026 - 10:00:02AM] error: Cannot open store for class \"GoneScript\", missing file?",
       "[11/22/2026 - 10:00:03AM] error: Cannot call Foo() on a None object, aborting function call",
       "stack:", "\t[ (00012345)].SomeScript.OnUpdate() - \"SomeScript.psc\" Line 12",
       "[11/22/2026 - 10:00:04AM] Suspended stack count is 64", "[11/22/2026 - 10:00:05AM] Dumping stacks",
       "garbage \udcff line"]
entries, stats = sc.read_log(log)
check("papyrus log entries", [(e.kind, e.category, e.script) for e in entries] ==
      [("warning", "property_not_found", "myscript"), ("error", "missing_script", "gonescript"), ("error", "other", "somescript")])
check("papyrus log counters", stats == {"lines": 9, "stack_dumps": 1, "max_suspended_stacks": 64})
```

- [ ] **Step 2: Run; expect FAIL** (`No module named 'mo2_mcp.scripts'`)
- [ ] **Step 3: Implement `scripts.py`** per the interfaces and rules above.
- [ ] **Step 4: Run both checks; expect PASS, FAILURES: [], pyright 0**
- [ ] **Step 5: Commit** `scripts.py: VMAD, declared properties, script comparison, Papyrus log`

### Task 3: the `check_scripts` tool (v0.19.0)

**Files:**
- Modify:
  - `mo2_mcp/tools.py`: import `pex` and `scripts`; add `check_scripts`; register it before `check_textures`;
  - `mo2_mcp/plugin.py`: `VERSION = "0.19.0"`;
  - `README.md`: tool row and status line ("except `check_scripts` (new; tested on the live build outside MO2)");
  - `CHANGELOG.md`: 0.19.0.
- Test: `tests/test_e2e.py`, MCP section after `check_textures`.

**Interfaces:**
- Consumes:
  - `self._vfs_input`, `vfs.build`, `vfs.read`;
  - `self._plugin_sources()` → (sources, origin, unreadable);
  - `records.Scanner`;
  - `OFFICIAL`, `vfs.game_archives`;
  - Task 1 and Task 2 APIs.
- Arguments:
  - `parts`: a list from `"overrides"`, `"properties"`, `"log"`; default all three;
  - `include_official`: bool;
  - `max_groups`: 30;
  - `examples`: 5;
  - `examples=0` is allowed and gives none (not `or 5`).
- Result:
  - `overrides` (if asked): `{scripts_compared, overridden, official_losers, groups, more_groups?}`.
    - Each group: `{winner, loser, scripts, lacks_properties, lacks_functions, lacks_states, examples}`. `winner` and `loser` are source owners.
    - Each example: `{script, properties, states, functions (≤ 8), set_by_records}`.
  - `properties` (if asked): `{records, scripts, properties, undeclared, missing_scripts, official_undeclared, official_missing_scripts, parents_missing, groups, more_groups?}`.
    - Each group: `{plugin, mod, records, undeclared, missing_scripts, examples}`.
    - Each example: `{record: "SIG EDID [Owner.esm:0ABCDE]", script, property}`. `property` is `null` for a missing script.
  - `log` (if asked):
    - with a log: `{found: true, path, modified, lines, errors, warnings, stack_dumps, max_suspended_stacks, groups, more_groups?}`.
      - Each group: `{script, mod, errors, warnings, categories, examples}`. `mod` is the winner of `scripts\<script>.pex`, `"missing"` if there is none, or `"?"` for an unknown script.
      - Groups are sorted by errors, then warnings.
    - with no log: `{found: false, note: "No Papyrus.0.log: set bEnableLogging=1 under [Papyrus] in Skyrim.ini (the profile's own INI if the profile uses local settings) and play once."}`.
  - `unreadable`: `[{path or plugin, owner, error}]`, at most 50, plus `unreadable_more`.
  - `archives_unreadable`, as the other tools.
  - `note`.
- Log path: `os.path.join(game.documentsDirectory().absolutePath(), "Logs", "Script", "Papyrus.0.log")`, taken through `self.invoke`. Read with `encoding="cp1252", errors="replace"`.
- Scanning: records are read as in `assets.wanted_assets`, keeping only winning versions, with `skip` = Ruling 5's set as bytes.
- PEX files: each one is read at most once per run (a dict cache of `pex.Script | None`).

- [ ] **Step 1: Write the failing e2e test.**
  - **Fixtures in the fake build:**
    - mod "Script Fix" with loose `scripts/shared.pex` (winner: lacks property `Extra` and state `Busy`) and `scripts/child.pex` (parent `Base`);
    - `ScriptBase.bsa`, owned by active `ScriptBase.esp`, holding the losing `scripts/shared.pex` (has `Extra`, state `Busy`) and `scripts/base.pex`;
    - `ScriptUser.esp`: active, with an ACTI whose VMAD sets `Shared.Extra` (undeclared → also `set_by_records`), `Child.Inherited` (declared via the parent), and script `Ghost` (missing);
    - a gamedata `Skyrim - Misc.bsa` with `scripts/vanilla.pex`, overridden by a loose copy that lacks a property, so it is counted under `official_losers` and not listed;
    - `documents/Logs/Script/Papyrus.0.log` with the three log lines from Task 2.
  - **Checks:**
    - one override group (Script Fix over ScriptBase.esp) with `set_by_records == ["extra"]`;
    - `official_losers == 1`;
    - `properties.undeclared == 1` and `missing_scripts == 1`, both in `ScriptUser.esp`'s group;
    - log groups for `myscript`, `gonescript` (mod `"missing"`) and `somescript`;
    - `parts=["log"]` returns only `log`;
    - with the log file renamed, `found` is false.
- [ ] **Step 2: Run; expect FAIL** (`Unknown tool: check_scripts`)
- [ ] **Step 3: Implement and register** the tool:
  - description: what the three parts find, `parts`, `include_official`, "Reads only; about a minute on a big build";
  - schema: `{"parts": {"type": "array", "items": s}, "include_official": {"type": "boolean"}, "max_groups": int, "examples": int}`;
  - `main_thread=False, timeout=900`.
- [ ] **Step 4: Version, README, CHANGELOG, tool count 37**; run both checks; expect FAILURES: [], pyright 0.
- [ ] **Step 5: Commit** `check_scripts tool (v0.19.0)`

### Task 4: tune on the live build

**Files:**
- Modify: `mo2_mcp/tools.py` and/or `mo2_mcp/scripts.py`, only as the live result requires; tests first for each rule change.

- [ ] **Step 1: Run the branch code outside MO2** on the Step Guide 3.0 profile: the same standalone way as `check_textures` (copy to `%TEMP%\mcp_live\mo2_mcp`, `python -I`, poll). Record time, counts and the top groups.
- [ ] **Step 2: Compare with the spike**:
  - 50 mod-loser overrides;
  - 288 undeclared properties in mod plugins;
  - 2 missing scripts in mod plugins (12 official);
  - one damaged VMAD.

  Explain each difference.
- [ ] **Step 3: Check Ruling 5's skip list** against xEdit's TES5 definitions (none of those types has a VMAD). Measure the time with and without the skip list.
- [ ] **Step 4: Review the noise.** For each rule change: write a test, see it fail, fix it, then run the suite. Add a `Ruling:` line to the ledger.
- [ ] **Step 5: Commit** `check_scripts: tuned on the live build` (only if anything changed).
