# Cleanup of deferred review points (v0.30.2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the deferred review points from PRs #60, #62, #65, #66, #69 and #72 that change what Wasarion or the AI gets; skip pure code tidying.

**Architecture:** Small, local changes in the modules that own each point; no new modules, no new tools.

**Tech Stack:** Python stdlib, mobase, PyQt6.

**Spec:** the list Wasarion approved in chat on 24 Nov 2026 (no separate spec: each point is a review finding with its PR named below).

## Global Constraints

- Standard library + `mobase` + PyQt6 only; f-string logging; no personal paths in the repo.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` → `FAILURES: []`.
- Version 0.30.2 (`plugin.py`, README status line, CHANGELOG); 47 tools.

## Review Focus

1. The FOMOD "at least one" detection must not mislabel a plain "pick any" group (no label before it, Next not disabled for it).
2. The narrower email pattern must still catch real addresses (`name@example.com`, `a.b+c@sub.example.co.uk`).
3. The status light's minimum width only grows; it must not make MO2's status bar overflow with one very long text (the text itself is cut to 60 characters).
4. install_mod's second window check must run in the same MO2-thread job as the Yes/No question.

---

### Task 1: status light polish (#69)

**Files:** `mo2_mcp/activity.py`, `mo2_mcp/statusui.py`, `mo2_mcp/plugin.py`; test `tests/test_e2e.py`.

- `activity.cut(text: str, limit: int) -> str` (public name for `_cut`).
- The light shows `cut(text, 60)`; the tooltip's first line is the full text.
- The light's minimum width grows to its widest text so far and never shrinks (no jumping).
- `plugin._server_error(e: OSError, port: int) -> str`: errno 98/10048 → "port N in use", 13/10013 → "port N blocked", else `str(e)`.
- `summarize_result`: a dict with no scalar values shows its first keys as `k: n items` (lists) or `k: {…}`.
- If MO2's `logDock` is hidden when the Claude tab is first placed, the Claude tab starts hidden too.

- [ ] Failing tests: 120-character light text → shown ≤ 60 characters, tooltip has all of it; width never shrinks after a long then short text; `_server_error` for 10048, 10013, other; `summarize_result({"mods": [1,2], "x": {}})` == "mods: 2 items, x: {…}"; hidden `logDock` → `ui.dock.isHidden()`.
- [ ] Implement; both checks green; commit "Status light polish".

### Task 2: sharing check (#62)

**Files:** `mo2_mcp/lol.py`, `mo2_mcp/tools.py` (`share_load_order`); test `tests/test_e2e.py`.

- `EMAIL` only matches a domain ending in a letters-only part of 2+ letters (so `Mod@1.0` is no address).
- `lol.personal_kinds(line: str, username: str, computer: str = "") -> list[str]` (the existing checks + "computer name" as a whole word); `personal_hits(paths, username, computer="")` uses it.
- `share_load_order` passes `COMPUTERNAME` and also checks its `name` and `description` arguments; a hit refuses before anything is sent ("Not shared: … Nothing was sent.").

- [ ] Failing tests: `Mod@1.0` no hit; `a.b+c@sub.example.co.uk` hit; computer name as a word hit, inside another word no hit; e2e: a description holding `C:\Users\x\` is refused and the fake server receives nothing.
- [ ] Implement; checks green; commit "Sharing check: fewer false alarms, computer name, name and description".

### Task 3: FOMOD "at least one" groups and the install question (#66)

**Files:** `mo2_mcp/fomod.py`, `mo2_mcp/tools.py` (`install_mod`); `tests/fixtures.py`, `tests/test_e2e.py`.

- In MO2's FOMOD dialog a SelectAtLeastOne group is check boxes with a QLabel `tr("Select one or more of these options:")` (context "FomodInstallerDialog") right before its group box in the page's layout, and Next is disabled with the group named in its tooltip while nothing is ticked (modorganizer-installer_fomod `readGroup`, `updateNextbtnText`). `_kind` reports such a group as "pick at least one" (found by the label, or by its name in a disabled Next button's tooltip).
- Fixture: kind "atleast" builds exactly that and needs a selection like MO2.
- `install_mod` checks for an open MO2 window in the same MO2-thread job right before showing its Yes/No question; one open → ToolError naming it, no question shown.

- [ ] Failing tests: describe shows "pick at least one" for an "atleast" group before and after ticking, "pick any" for an "any" group; install_mod called directly with a modal window open → refused, confirm not called.
- [ ] Implement; checks green; commit "FOMOD: at-least-one groups; window check before the install question".

### Task 4: backups, instructions, README and test gaps (#60, #65, #72) — v0.30.2

**Files:** `mo2_mcp/backups.py`, `mo2_mcp/plugin.py` (INSTRUCTIONS, VERSION), `README.md`, `CHANGELOG.md`; test `tests/test_e2e.py`.

- `backups.make`: creating the `.partial` folder retries with the next "(n)" name on FileExistsError; any exception (not only OSError) removes the unfinished `.partial` folder.
- INSTRUCTIONS gain one line on backups (`_backup`, `backups`, `compare`, restoring is the user's job with MO2 closed).
- README Safety: a program started from MO2's own window does not block the plugin's changes (only programs started with `run_executable` do).
- Tests that #72's review listed as missing: a separator differing in case from a mod ("Fixes" mod + "fixes_separator"), an ambiguous `loot_sort` `executable` title, `run_executable` with an absolute binary path.

- [ ] Failing tests: pre-made `.partial` with `os.path.exists` patched to False → "(2)" name; a ValueError during copy → no `.partial` left; instructions mention `backups`; the three #72 cases.
- [ ] Implement; version 0.30.2, CHANGELOG; checks green; commit "Backups, instructions, README; missing tests (v0.30.2)".
