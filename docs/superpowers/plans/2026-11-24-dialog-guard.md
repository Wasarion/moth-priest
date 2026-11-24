# Refuse changes while an MO2 dialog is open (PR 14, v0.28.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A tool that changes MO2 state (`writes=True`) is refused while a modal dialog is open in MO2: a Settings window, an install question, a FOMOD installer, or any other window MO2 waits on. The error names the window. Reading tools keep working.

**Idea from:** MO2 Agent Control 1.1.0 ("requests are answered while a dialog is open").

**Architecture:** `plugin._execute` asks the GUI thread for `QApplication.activeModalWidget()` before any write tool runs, and refuses if one is open. For tools that run on the GUI thread, the same check runs again in the same job, right before the handler.

## Facts from the live test (24 Nov 17:19, MO2's Settings window open)

- **The server answered at once:** `get_status` took 0.2 s.
- **Changes also went through:** `set_mods_enabled` switched Smooth Sky Mesh on, then off, in 0.4 s and 0.2 s. A modal dialog's own event loop runs the plugin's queued calls, so nothing waits. Yet MO2 itself blocks the user's mouse and keyboard on the main window during such a dialog.
- **Both answers named the same backup.** MO2 had not yet written the first change to disk when the second backup ran. This is the known Ruling 9 of the backups plan, not a new bug.

## Global Constraints

- Standard library + `mobase` + PyQt6 only.
- Qt calls happen only on the GUI thread, via `self._invoker.invoke`.
- Log with f-strings; no personal paths in the repo.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.28.0: `plugin.py`, README (Safety bullet, "You stay in charge"), CHANGELOG. The tool count stays 45.

## Rulings

1. **Which tools are refused:** every tool with `writes=True`, 15 in all:
   - the ten backed-up tools;
   - `download_mod`, `switch_profile`, `refresh`;
   - `build_patch` and `snapshot`, which write files into the xEdit folder or the profile.

   Tools that only read (including `backups`, `inspect_save`) and `share_load_order` (`writes=False`) are not refused.
2. **Order:** the check runs after the "a program is still running" check and before the backup, so a refused call makes no backup.
3. **Same job:** for `main_thread` tools, the check runs a second time inside the same GUI-thread job as the handler. Then no dialog can open between the check and the change.
4. **Our own dialogs:** `install_mod` opens its Yes/No dialog inside its own handler, after the check. While that dialog or a FOMOD window is open, any other change is refused, which is the point.
5. **The error message:** "A window is open in MO2 ("<title>"): answer or close it first, then try again. Nothing was changed." The title comes from `windowTitle()`, or the class name when the title is empty.
6. **No waiting:** the tool refuses at once instead of waiting for the window to close. The AI can tell the user which window to close.

## Review Focus

1. **Window-modal dialogs** (QDialog `.open()`) as well as application-modal ones. `activeModalWidget()` covers both.
2. **A hidden or closed dialog** that is still alive but not visible must not block.
3. **Worker-thread write tools** (`download_mod`, `create_mod_from_overwrite`, `loot_sort`, `run_executable`, `install_mod`): the check runs through `invoke`, never Qt from a worker thread.
4. **The fake test environment:** an offscreen modal `QDialog` must register as `activeModalWidget()`.

---

### Task 1: the dialog check (v0.28.0)

**Files:** `mo2_mcp/plugin.py`, `README.md`, `CHANGELOG.md`, `tests/test_e2e.py`

**Interfaces:**
- `def _open_dialog() -> str`: the open modal window's title, or "". GUI thread only.
- In `_execute` for `tool.writes`: `title = invoker.invoke(_open_dialog, 10)`; when set, raise `ToolError(<Ruling 5>)`. For `main_thread` tools, the job is `lambda: (_guard(), tool.handler(args))[1]`.

- [ ] **Step 1: Failing e2e tests:**
  - with a modal `QDialog` titled "Test window" shown, `set_mods_enabled` errors with "Test window" and "Nothing was changed"; the mod's state is unchanged and no new backup folder is made;
  - `get_status` still answers;
  - `download_mod` and `loot_sort` (worker-thread tools) are refused the same way;
  - after the dialog is closed, `set_mods_enabled` works;
  - a dialog that is created but hidden does not block.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Version, README, CHANGELOG**; run both checks.
- [ ] **Step 5: Commit** `Refuse changes while an MO2 dialog is open (v0.28.0)`

### Task 2: live test

- [ ] With MO2's Settings window open, `set_mods_enabled` on Smooth Sky Mesh is refused, naming the window, and `get_status` answers. After the window is closed, switching it on and off works.
