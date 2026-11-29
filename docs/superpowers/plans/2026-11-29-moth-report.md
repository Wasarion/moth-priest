# The Moth Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One click in MO2 opens a plain-text Moth Report: is the game safe to play, what needs you, what changed since the last report; The Full Moth Report adds the slow checks.

**Architecture:** `mothreport.py` (no mobase) turns gathered facts and the previous report's state into a verdict, items and text. `tools_report.py` gathers the facts in MO2 (reusing existing tools), saves state + text in the profile folder, and is the `moth_report` tool. `reportui.py` is the window; `plugin.py` adds a toolbar button and a Tools-menu entry.

**Tech Stack:** Python stdlib, mobase, PyQt6.

**Spec:** `docs/superpowers/specs/2026-11-29-moth-report-design.md`

## Global Constraints
- Stdlib + mobase + PyQt6 only. Every mobase call on MO2's GUI thread (`self.invoke`, `main_thread=True`).
- Read only: the report changes nothing in the build. It writes only `mo2mcp_moth_report.json` and `Moth Report.txt` in the profile folder (not with `remember=false`, and not when `read_only` is on).
- Log with f-strings. No "Claude" as the AI in plugin text (test "no text in the plugin speaks of Claude").
- Verdict words exactly: `🟢 Your game is safe to play.` / `🟡 Play, but read this first.` / `🔴 Don't play yet.`
- New tool gets tests in `tests/test_e2e.py`; tool count 64 → 65 (tests, README, Nexus description).

## Review Focus
1. First report ever (no state file) → "This is the first report. Next time I'll tell you what changed."; no crash-log alarm for old logs.
2. A damaged state file → treated as no previous report, never an error.
3. A quick check that raises (e.g. MO2 notifications window busy) → one 🟡 line "could not check …", report still made.
4. Profile switch → each profile has its own state; changes never compare two profiles.
5. The window never blocks MO2: checks run on a worker thread; closing the window while the Full report runs is harmless.

---

### Task 1: `mothreport.py` — facts → report → text
**Files:** Create `mo2_mcp/mothreport.py`; Test: `tests/test_e2e.py` (`mothreport_pure`, added to the pure list in `client()`).
**Interfaces (produces):**
- `@dataclass Item(level: str, text: str)` — level "red" | "amber".
- `@dataclass Facts`: `profile: str, when: float, mods: list[dict]` (`name, enabled, version`, in priority order), `plugins: list[dict]` (`name, enabled`, in load order), `game_version: str, skse_version: str, items: list[Item]` (already judged quick-check findings), `game_folder_changes: dict | None` (check_game_folder's `changes_since`), `crash_logs: list[tuple[str, float]]`, `last_backup: float | None`, `mods_total/enabled`, `plugins_enabled`.
- `build(facts: Facts, previous: dict | None, extra: list[Item] = ()) -> Report` with `verdict` ("green"|"amber"|"red"), `items`, `changes: list[str] | None` (None = first report), `since: str`.
- `render(report: Report, full: list[str] | None = None) -> str`; `state(facts) -> dict`; `load(profile_dir) -> dict | None`; `save(profile_dir, state, text) -> str` (returns the text file's path).
- Crash logs newer than `previous["when"]` become a 🟡 item; none on the first report.
- Changes: mods added/removed/switched on/off/updated (version a → b), plugins switched on/off, load-order moves (count, difflib like snapshots), game version, game folder added/removed/changed — each a short line; long name lists cut to 5 + "and N more".

- [ ] Write `mothreport_pure` tests: verdict from levels; first report text; changes lines for each kind; crash-log rule; render contains verdict, sections, the Full offer; state round-trip; damaged file → None. Run → FAIL (no module).
- [ ] Implement; run → PASS; pyright clean. Commit.

### Task 2: the `moth_report` tool (quick checks)
**Files:** Create `mo2_mcp/tools_report.py` (`class ReportTools(LookTools, BackupTools, LogsTools)`); Modify `mo2_mcp/tools.py` (base list + Tool entry, `main_thread=False`, timeout 120 quick / 1800 full); Test: `tests/test_e2e.py`.
**Interfaces:** `moth_report(args)` args `full: bool=False`, `remember: bool=True` → `{"verdict", "text", "saved"?, "full"?}`. `quick_report() -> tuple[Report, Facts]` and `full_report() -> list[Item], list[str]` usable by the window.
Quick checks → Items: active plugins with masters off/missing (red); `list_skse_plugins` rows whose `game_fit` doesn't fit (red); game-folder attention starting "SKSE" or "skse64_loader" (red), other attention (amber) — via `check_game_folder(remember)`; `self.runs.active()` (red); `list_notifications` rows (amber; error → amber "could not read MO2's notifications"); Overwrite files (amber).
- [ ] Tests via `call("moth_report")` on the fake org: verdict and lines for a missing master and Overwrite files, second call shows a mod switched off since the first, `remember=false` saves nothing, state per profile folder. Run → FAIL. Implement → PASS. Commit.

### Task 3: The Full Moth Report
**Files:** `mo2_mcp/tools_report.py`, `mo2_mcp/mothreport.py` (`full_lines(results: dict[str, Any | Exception]) -> tuple[list[Item], list[str]]`).
Runs check_outputs, missing_assets, check_scripts, check_archives, check_animations, check_interface, check_facegen, check_textures; one line per check with its own problem count (read each check's result fields); "out of date" outputs → amber item; an exception → "could not run: …".
- [ ] Pure tests on hand-made result dicts shaped like each check's real output; tool test `full=true` gives 8 lines and a "The Full Moth Report" section. FAIL → implement → PASS. Commit.

### Task 4: The window, toolbar button, Tools entry
**Files:** Create `mo2_mcp/reportui.py` (`ReportWindow(QDialog)`: title "The Moth Report", moth icon, read-only text, buttons Copy / The Full Moth Report / Close; `install_toolbar_button(window, on_click)`); Modify `mo2_mcp/plugin.py` (`ReportTool(IPluginTool)` "Moth Report" under the master; toolbar button when the main window is ready; `show_report()` runs `quick_report` on a worker thread, Full the same).
- [ ] Offscreen tests: window shows text, Full button replaces "looking deeper…" with the section, Copy puts the text on the clipboard; toolbar button added once to the main window's toolbar; ReportTool's displayName/master. FAIL → implement → PASS. Commit.

### Task 5: Docs and counts
README (tool row + "The Moth Report" section), CHANGELOG (unreleased 1.0.1), Nexus description (65 tools, a line about the report), tool count tests. Run pyright + full e2e. Commit, push, PR.
