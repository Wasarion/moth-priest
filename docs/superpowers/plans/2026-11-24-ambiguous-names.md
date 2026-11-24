# Refuse ambiguous names (v0.30.1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** No tool silently picks one of several things a name could mean.

**Architecture:** One helper `_pick` in `tools.py` for name lists (mods, executable titles); `inspect_nif`'s source choice fixed in place; `list_mods` hints clashing separators.

**Tech Stack:** Python stdlib, mobase.

**Spec:** `docs/superpowers/specs/2026-11-24-ambiguous-names-design.md`

## Global Constraints

- Standard library + `mobase` + PyQt6 only; f-string logging; no personal paths.
- Refusals are `ToolError`s ending in "Nothing was changed." for changing tools; they list the exact names.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` → `FAILURES: []`.
- Version 0.30.1 (`plugin.py`, README status line, CHANGELOG); 47 tools.

## Review Focus

1. Every caller of `_mod_name` still works for plain names (exact, other case, separator without suffix when no mod clashes).
2. A separator named like a mod but differing in case ("Fixes" mod, "fixes_separator") — exact "Fixes" is the mod; "fixes" exact-matches neither full name → both fit → refused.
3. `run_executable` given a binary path instead of a title keeps working (no title match → as before).
4. Error text stays one line and names candidates with their exact spelling.

---

### Task 1: refuse ambiguous names (v0.30.1)

**Files:** Modify `mo2_mcp/tools.py` (`_mod_name`, new `_pick`, `list_mods`, `run_executable`, `loot_sort`, `inspect_nif`), `mo2_mcp/plugin.py` (VERSION), `README.md`, `CHANGELOG.md`. Test: `tests/test_e2e.py`.

**Interfaces:**
- `def _pick(name: str, candidates: list[str], what: str, suffix_ok: str = "") -> str | None`: exact match → it; else the candidates equal to `name` case-insensitively (or to `name + suffix_ok` when `suffix_ok`) → one: it; none: None; several: `ToolError(f"'{name}' fits more than one {what}: {', '.join(repr each)}. Use the exact name. Nothing was changed.")`. For mods the message for the mod/separator case reads "'X' is both a mod and a separator: use 'X' for the mod or 'X_separator' for the separator. Nothing was changed."
- `_mod_name` uses `_pick(name, mods, "mod", "_separator")`; None → the existing "No mod named …" error.

- [ ] **Step 1: Failing tests** (the fake ModList gets a mod "Fixes" next to the existing separator "Fixes_separator" for these, removed after):
  - `get_mod {"name": "Fixes"}` → the mod; `get_mod {"name": "Fixes_separator"}` → the separator;
  - `set_mods_enabled {"names": ["fixes"]}` → error "both a mod and a separator", mod states unchanged;
  - `list_mods` shows "== Fixes == (use 'Fixes_separator')";
  - without the clash, `set_mod_priority {"name": "fixes", ...}` still moves the separator (old behaviour);
  - `run_executable` with two fake executables "xEdit" and "XEdit": "xedit" refused listing both; "XEdit" runs "XEdit";
  - `loot_sort {"dry_run": true}` with two LOOT.exe executables → refused, both titles named;
  - `inspect_nif` with a mesh loose and in the mod's BSA: `source` = mod name → loose; = BSA file name → BSA; a mod with the mesh in two BSAs and no loose copy → refused naming both archives.
- [ ] **Step 2: Run; expected FAIL** on the new checks.
- [ ] **Step 3: Implement** per Interfaces and the spec.
- [ ] **Step 4: Version 0.30.1, README Safety bullet ("A name that fits more than one mod, separator or program is refused, with the exact names"), CHANGELOG.**
- [ ] **Step 5: Run both checks; expected 0 errors, `FAILURES: []`.**
- [ ] **Step 6: Commit** `Refuse names that fit more than one thing (v0.30.1)`.
