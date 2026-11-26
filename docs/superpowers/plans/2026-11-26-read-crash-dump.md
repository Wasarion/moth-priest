# read_crash_dump Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool `read_crash_dump(file)` that reads a Windows minidump of SkyrimSE or the Creation Kit: the exception, the DLL and offset it crashed in, and a stack scan of the crashing thread mapped to mods. `read_crash_log` points to a newer dump.

**Architecture:** A pure module `mo2_mcp/dumps.py` reads the minidump streams with seeks. `tools.py` finds the dumps, maps DLLs to mods with a shared helper (moved out of `read_crash_log`), and shapes the answer.

**Tech Stack:** Python stdlib (`struct`, `os`; `winreg` only on Windows, behind a guarded import), mobase, PyQt6 (tests only).

**Spec:** `docs/superpowers/specs/2026-11-26-read-crash-dump-design.md`

## Global Constraints
- Stdlib, mobase and PyQt6 only. Read-only: no file is changed, moved or deleted.
- Never read a whole dump into memory: seek to each stream.
- No personal paths in errors or results. Return file names, not full paths; folders are named by kind ("Windows CrashDumps", "WER LocalDumps folder", "game folder").
- f-string logging. Version 0.40.0; 58 tools.
- Checks: `pyright` and `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py`.

## Review Focus
1. A cut-off or damaged dump (a stream pointing past the end of the file, or a zero-size stack): a `ToolError` that names the file. No `struct.error` or `IndexError` should get out.
2. A full dump with no stack copy in its thread entry (`Stack.Memory.Rva == 0`): the stack comes from the Memory64 list instead.
3. The CrashDumps folder holding other programs' dumps (PaxDei): these are never picked, not even as "other dumps".
4. No CrashDumps folder, no `LOCALAPPDATA`, or not on Windows (no `winreg`): an empty result with a note, not an error.
5. A dump whose exception address lies in no module (for example jumped-to garbage): module null, kind "not in any loaded module", still a result.

---

### Task 1: `dumps.py`: read a minidump

**Files:**
- Create: `mo2_mcp/dumps.py`
- Modify: `tests/fixtures.py`: `make_minidump(path, modules, exception, stack_values, full=False)` writes a minimal MDMP with streams 4, 3 and 6. With `full=True`, the stack lives in a Memory64 list (stream 9) and the thread's stack RVA is 0.
- Test: `tests/test_e2e.py`: a new `dumps_pure()`, called next to `nexus_pure()`.

**Interfaces:**
- Produces:
  - `class DumpError(Exception)`;
  - `CODES: dict[int, str]`;
  - a dataclass `Dump`:
    - `time: int` (header TimeDateStamp, Unix seconds);
    - `code: int`;
    - `name: str`;
    - `address: int`;
    - `module: str | None` and `offset: int | None`;
    - `access: str | None` (e.g. "tried to read 0x0000000000000010");
    - `modules: list[str]` (loaded module file names);
    - `stack: list[tuple[str, int]]` (every hit in stack order).
  - `read(path: str) -> Dump`.
- Layout, from Microsoft's minidump format:
  - the header (`<IIIIIIQ`, signature `0x504D444D`) points to a directory of 12-byte entries (`type, size, rva`);
  - the module list has 108-byte entries (`base Q`, `size I` at +8, `name rva I` at +20), and names are `MINIDUMP_STRING` (a length, then UTF-16-LE);
  - the thread list has 48-byte entries (`id I` at 0, stack `start Q` at +24, `size I` at +32, `rva I` at +36);
  - the exception stream has the thread id at 0; the exception record at +8 is code `I`, flags `I`, record `Q`, address `Q`, params count `I`, alignment, then `15Q`;
  - the Memory64 list is `count Q, base_rva Q`, then `(start Q, size Q)` entries stored one after another from `base_rva`.

- [ ] **Step 1: Write `make_minidump` and the failing checks in `dumps_pure()`:**
  - A dump with modules `SkyrimSE.exe` at `0x140000000` (size `0x4000000`), `ucrtbase.dll`, `CrashLogger.dll` and `SomeMod.dll`, exception `0xC0000409` at `ucrtbase+0xa527e`, and stack values pointing into SomeMod, CrashLogger, a non-module value and SkyrimSE. Expect:
    - `name == "STATUS_STACK_BUFFER_OVERRUN (fail-fast)"`;
    - `module == "ucrtbase.dll"` and `offset == 0xa527e`;
    - `stack` lists only the three in-module hits, in order, with offsets.
  - An access violation with params `[1, 0x10]` gives `access == "tried to write 0x0000000000000010"`. 0 gives "read" and 8 gives "execute".
  - `full=True` gives the same `stack`, taken from Memory64.
  - An exception address in no module gives `module is None`.
  - A file that isn't MDMP raises `DumpError` with "not a Windows crash dump".
  - A dump cut to half its size raises `DumpError` with "cut short", not a `struct.error`.
  - A dump with no exception stream raises `DumpError` with "no exception".
- [ ] **Step 2: Run the suite.** Expected: FAIL (`ModuleNotFoundError: mo2_mcp.dumps`).
- [ ] **Step 3: Implement `dumps.py`.**
  - `read` opens the file once and seeks.
  - Every read checks it got the bytes it asked for; a short read raises `DumpError("… cut short …")`.
  - Each stream is looked up from the directory.
  - Module lookup uses a list sorted by base address and `bisect`.
- [ ] **Step 4: Run the suite.** Expected: `FAILURES: []`.
- [ ] **Step 5: Commit** `dumps.py: read Windows minidumps (exception, modules, stack scan)`.

### Task 2: the `read_crash_dump` tool and the `read_crash_log` hint

**Files:**
- Modify: `mo2_mcp/tools.py`:
  - move `mod_of_dll` out of `read_crash_log` into `self._dll_mod(module, cache) -> str | None`, with the same rules;
  - new helpers `_dump_folders(self) -> list[tuple[str, str]]` (kind, path) and `_dumps(self) -> list[tuple[str, str, float]]` (kind, path, mtime), newest first, filtered by prefix;
  - new method `read_crash_dump`, with its `Tool(...)` entry after `read_crash_log`;
  - `read_crash_log` gains `newer_dump`.
- Modify: `mo2_mcp/plugin.py` (`VERSION = "0.40.0"`), `README.md` (tool row, credit for the SkyLink AI idea, status version), `CHANGELOG.md`.
- Test: `tests/test_e2e.py`:
  - the fake game gets `binaryName()` → `"SkyrimSE.exe"` if it doesn't have one;
  - `LOCALAPPDATA/CrashDumps` gets fixture dumps: an older SkyrimSE one, a newer SkyrimSE one, and a `PaxDeiClient-Win64-Shipping.exe.1.dmp`.

**Interfaces:**
- Consumes: `dumps.read`, `dumps.DumpError`, `dumps.Dump` (Task 1); `crashlog.is_game`, `crashlog.is_system`.
- Produces: tool `read_crash_dump` with properties `{"file": string}` and no required arguments, read-only, `main_thread=True`.
- Result keys:
  - `file`, `program`, `folder`, `size_mb`, `written` (`YYYY-MM-DD HH:MM:SS` local);
  - `exception`: `{code: "0x…", name, address: "0x…", module, offset: "0x…", kind, mod?, access?}`;
  - `stack_leads`: ≤ 25 entries `{module, offset, kind, mod?}`, with consecutive identical modules collapsed;
  - `modules_on_stack`: ≤ 15 entries `{module, count, kind, mod?}` by count;
  - `mod_dlls`: `[{module, mod, count}]` in order of first appearance;
  - `crash_logger_log`: a file name or null;
  - `other_dumps`: ≤ 5 entries `{file, written, size_mb}`;
  - `note`.
- `kind` values match `read_crash_log`'s: "game", "Windows, runtime or driver", "mod", "not found in the mods", plus "not in any loaded module".

- [ ] **Step 1: Write failing e2e checks:**
  - `read_crash_dump` with no dumps gives `{"dumps": [], "note": …}` with no error.
  - With fixtures:
    - the newest SkyrimSE dump is read;
    - the exception module is `ucrtbase.dll` with kind "Windows, runtime or driver";
    - `mod_dlls` holds SomeMod.dll mapped to its fake mod;
    - CrashLogger.dll is also mapped;
    - `other_dumps` holds only the older SkyrimSE dump (no PaxDei);
    - `crash_logger_log` names the fixture crash log written 2 minutes before the dump, and is null when the nearest log is an hour away.
  - `file` picks the older dump; an unknown `file` is refused, naming the newest dumps.
  - A damaged dump gives `isError` naming the file.
  - `read_crash_log` shows `newer_dump` when a dump is newer than the newest log.
  - `tools/list` has 58 tools, with `read_crash_dump` marked read-only; the tools-cache count is 58.
- [ ] **Step 2: Run the suite.** Expected: FAIL (unknown tool `read_crash_dump`).
- [ ] **Step 3: Implement**, as in Interfaces:
  - Folders: `%LOCALAPPDATA%\CrashDumps`, the registry `HKLM\SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps` value `DumpFolder` (expanded, if set and existing) through a guarded `winreg` import, and the game folder. Folders are taken once each, even if two point to the same place.
  - Files: `.dmp` files whose name starts (case-insensitive) with the game's `binaryName()` or with `creationkit`.
  - The `program` is from the file name: "Skyrim SE" or "Creation Kit".
  - Crash Logger logs come from the same folder `read_crash_log` uses; one counts as matching if its mtime is within 300 s of the dump's mtime.
  - The `note` says that fail-fast in ucrtbase means a program called abort(), and that the leads are values on the stack, not a call chain.
- [ ] **Step 4: Run the suite and pyright.** Expected: `FAILURES: []`, and `0 errors, 0 warnings`.
- [ ] **Step 5: Commit** `read_crash_dump: Windows crash dumps of the game and the Creation Kit (0.40.0)`, including the README and CHANGELOG.
