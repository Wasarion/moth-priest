# check_archives (v0.32.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool that checks every BSA of the build for damage, LE format and whether anything loads it.

**Architecture:** Pure checks in a new `archives.py` (no MO2); `tools.py` collects mods, plugins and the game INI on MO2's thread and runs the checks on the worker thread.

**Tech Stack:** Python stdlib, mobase.

**Spec:** `docs/superpowers/specs/2026-11-24-check-archives-design.md`

## Global Constraints

- Standard library + mobase + PyQt6 only; f-string logging; no personal paths in answers (archive names and mod names only).
- `writes=False`, `main_thread=False`, timeout 900 s.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` → `FAILURES: []`.
- Version 0.32.0, 49 tools; README tool row and status line; CHANGELOG.

## Review Focus

1. An LE (v104) archive is a problem even though `bsa.read_index` reads it fine.
2. `<stem> - Textures.bsa` is loaded by `<stem>.esp`; an archive matching no active plugin but listed in the INI is loaded.
3. A damaged compressed file is only found with `deep`; the quick check stays fast (no file data read).
4. The same archive name in two mods: the higher-priority mod's copy wins; the other is reported as overridden.

---

### Task 1: `archives.py`

**Interfaces (produces):**
- `def check(path: str, deep: bool = False, max_damaged: int = 10) -> dict` — `{"files", "bytes", "version", "problems": [str], "damaged": [str]}`; problems: "unreadable: …", "LE archive (version 104): Skyrim SE can't use it", "N damaged files" (deep only; `damaged` holds the first paths).
- `def loaded_by(archive: str, active_plugins: list[str], ini_archives: list[str]) -> str` — the active plugin or "game INI" that loads it, or "".
- `def unloaded_reason(archive: str, all_plugins: dict[str, bool]) -> str` — "its plugin X is disabled" when a plugin with the stem exists but is off, else "no plugin named <stem>.esp/.esm/.esl".

- [ ] Failing pure tests (fixtures `make_bsa`): an SE archive → no problems, counts right; `version=104` → LE problem; a truncated copy → "unreadable"; a compressed archive with one corrupted file → quick check clean, deep finds 1 damaged; `loaded_by` for `Mod.bsa`/`Mod - Textures.bsa` with `Mod.esp`, case-insensitive, INI-listed archive, nothing; `unloaded_reason` with a disabled plugin and with none.
- [ ] Implement; both checks green; commit.

### Task 2: the tool (v0.32.0)

**Interfaces:** `check_archives(args)`: `deep`, `mod`, `include_disabled`, `full`. One `invoke`: mods in priority order with folders and enabled state (skip separators, overwrite and backups), plugin names with active state, active plugins in load order, game Data folder, game INI path (as `_vfs_input`). Worker: collect `(archive name, mod, path)` for every root `.bsa` (Data folder first, then mods lowest priority first); winners per lower-case name = last seen; run `check` on winners and, for overridden copies, report `overridden by <mod>` without reading them (deep never reads overridden copies). Problems also: not loaded (with reason), overridden. Report `{"summary": {...}, "problems": [...], "archives": [...] (full only), "note"}`.

- [ ] Failing e2e tests on fake mods: a good archive loaded by an active plugin; an LE archive; an archive with no plugin; one whose plugin is disabled; the same archive name in two mods (higher wins); `deep` finds a damaged file the quick check doesn't; `mod` filter; tools/list has 49 and the cache 49.
- [ ] Implement; version, README, CHANGELOG; both checks green; commit.
