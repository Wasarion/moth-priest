# Profile backups before changes (PR 12, v0.26.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Before any tool changes the profile's lists, the plugin copies the profile's list files and game INIs into a dated folder, so any change can be undone by hand. Each such folder is also ready to upload to Load Order Library as it is. A new read-only tool, `backups`, lists the folders and shows what changed since one of them.

**Idea from:** MO2 Agent Control 1.1.0, which backs up the list files before a change. No code is taken from it. Load Order Library accepts these same files.

**Architecture:**
- **`backups.py`** (new, no MO2 import) makes, lists and compares backup folders.
- **`Tool`** gets `backs_up: bool`. `plugin._execute` calls `Mo2Tools.backup_now(tool.name)` before running such a tool, unless the arguments say `dry_run`. If the backup fails, the change is refused.
- **`tools.py`** has the `backups` tool.

## Global Constraints

- Standard library + `mobase` + PyQt6 only. `mobase` is used only on the GUI thread (`self.invoke`).
- Log with f-strings; no personal paths in the repo.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.26.0: `plugin.py`, README (new row, status line, tool count 44), CHANGELOG.
- **The plugin never deletes or overwrites a backup.** Removing old ones is the user's job.

## Rulings made while planning

1. **What is saved:**
   - from the profile folder: `modlist.txt`, `plugins.txt`, `loadorder.txt`, `archives.txt`;
   - the game INIs `Skyrim.ini`, `SkyrimPrefs.ini`, `SkyrimCustom.ini`: from the profile folder when the profile uses local settings, otherwise from the game's Documents folder;
   - a file that doesn't exist is skipped;
   - plus `backup.json`: the time, the tool, the profile name, and for each file its name, size and SHA-256.
2. **Where:** `<profile>\mo2mcp_backups\<YYYY-MM-DD HHMMSS> <tool>\`. If that name is taken, add " (2)", " (3)" and so on, never overwriting.
3. **No duplicates:** when every file is byte-identical to the newest backup, no new folder is made. The tool's answer then names the existing backup. Repeated calls don't fill the folder.
4. **Which tools back up** (`backs_up=True`): `set_mods_enabled`, `set_mod_priority`, `set_plugins_enabled`, `set_plugin_priority`, `create_separator`, `rename_mod`, `create_mod_from_overwrite`, `install_mod`, `loot_sort` and `run_executable`. A program started by `run_executable` (xEdit, LOOT, DynDOLOD) can change the lists or INIs, so it backs up too. Not backed up:
   - `switch_profile`: it changes no files;
   - `snapshot`, `build_patch`, `download_mod`, `refresh`: they don't touch the profile's lists.
5. **`dry_run: true`** makes no backup.
6. **A failed backup refuses the change**, with a `ToolError` that says the change was not made and why (for example a full disk).
7. **Answer field:** every backed-up tool's answer gets `"backup": "<folder name>"`, added in `_execute`. That works only for tools that return a dict, and all ten do.
8. **No restore tool.** MO2 holds the lists in memory and writes them back itself, so a restore only works with MO2 closed. The `backups` note says how: close MO2, then copy the files back into the profile folder.
9. **What MO2 has saved is what's backed up.** MO2 writes its list files soon after a change, and the backup copies what is on disk at that moment. The note says this.
10. **The `backups` tool** (read-only, `main_thread=False`):
    - with no `compare`, it lists every backup, newest first: name, time, tool, files, total size, plus the folder's path and the total size of all backups;
    - with `compare: "<name or start of the name>"`, it shows what is different now:
      - mods: enabled, disabled, added, removed, moved;
      - plugins: activated, deactivated, added, removed, moved;
      - INIs: changed `[section] key` lines (old → new), added and removed lines;
      - each list stops at 50 entries, with `_more`;
      - "moved" uses the same longest-common-order rule as `diff_since` (`snapshots._moved`).

## Review Focus

1. A backup during a change that fails part-way (a locked file, a full disk) must not leave a half-written folder counted as the newest backup. Write into `<name>.partial` and rename only when complete; `listing` ignores `.partial` folders.
2. Two backups in the same second: the second gets " (2)", and neither is overwritten.
3. A profile without local settings: the INIs are read from Documents, and `compare` reads the same places.
4. `modlist.txt` lines: `+` enabled, `-` disabled, `*` unmanaged (DLC/CC) and `_separator` suffixes. `compare` treats separators as mods, and `*` lines as enabled, not as changes.
5. A `compare` name that matches no backup, or more than one: a clear error listing the candidates, never a guess (the MO2 Agent Control rule).

---

### Task 1: `backups.py`

**Files:** create `mo2_mcp/backups.py`; tests in `tests/test_e2e.py` (pure section)

**Interfaces:**
- `PROFILE_FILES = ("modlist.txt", "plugins.txt", "loadorder.txt", "archives.txt")`
- `INI_FILES = ("Skyrim.ini", "SkyrimPrefs.ini", "SkyrimCustom.ini")`
- `def sources(profile_dir: str, ini_dir: str) -> list[str]`: the existing files, profile files first.
- `def make(root: str, files: list[str], tool: str, profile: str, now: float) -> tuple[str, bool]`: returns (folder name, created). Rulings 1–3; written via `.partial`.
- `def listing(root: str) -> list[dict]`: newest first; skips `.partial` folders and folders without a readable `backup.json`.
- `def find(root: str, name: str) -> str`: raises `ValueError` listing the candidates when the name matches none or several (Review Focus 5).
- `def compare(folder: str, files: list[str]) -> dict`: Ruling 10.

- [ ] **Step 1: Failing tests:**
  - `make` copies the existing files plus `backup.json` with the hashes, and skips a missing one;
  - a second `make` with identical files returns the first folder with created=False;
  - after a change, a new folder is made;
  - two calls in the same second → " (2)";
  - a `.partial` folder is not listed;
  - `find`: exact match, unique start of a name, no match and two matches → `ValueError` with the candidates;
  - `compare` on a changed `modlist.txt` (one mod disabled, one moved, a separator added, a `*` line unchanged), `plugins.txt` (one deactivated) and `Skyrim.ini` (one value changed, one line added) gives exactly those changes.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run both checks; expect PASS**
- [ ] **Step 5: Commit** `backups.py: dated, upload-ready copies of the profile's lists and INIs`

### Task 2: back up before changes, and the `backups` tool (v0.26.0)

**Files:** `mo2_mcp/mcp.py` (`Tool.backs_up`), `mo2_mcp/plugin.py` (`_execute`), `mo2_mcp/tools.py` (`backup_now`, `backups`, flags on the ten tools), `README.md`, `CHANGELOG.md`, `tests/test_e2e.py` (MCP section)

**Interfaces:**
- `Tool.backs_up: bool = False`
- `Mo2Tools.backup_now(tool: str) -> str`: reads the profile path, name and local-settings flag through `self.invoke`, then calls `backups.make`. Raises `ToolError` on `OSError` (Ruling 6).
- `plugin._execute`: after the busy check, when `tool.backs_up and not args.get("dry_run")`, call `backup_now`. After the handler, add `"backup"` to a dict result (Ruling 7).
- The `backups` tool: `{"compare": string}`, `writes=False`, `main_thread=False`.

- [ ] **Step 1: Failing e2e tests:**
  - `set_mods_enabled` makes a backup folder holding the fake profile's `modlist.txt` and `plugins.txt`, and its answer names it;
  - an identical second call names the same folder;
  - `loot_sort` with `dry_run` makes none;
  - a `backups` listing shows the folder;
  - `backups` with `compare` after a fake change to `modlist.txt` reports it;
  - a backup that can't be written (the backups folder blocked by a file of the same name) refuses `set_mods_enabled` and leaves the mod's state unchanged;
  - `tools/list` shows `backups` and the new count of 44.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Version, README, CHANGELOG**; run both checks.
- [ ] **Step 5: Commit** `Back up the profile before changes; backups tool (v0.26.0)`

### Task 3: live test

- [ ] **Step 1:** Run the branch's `backup_now` and `backups` outside MO2 on the Step Guide 3.0 profile. The backup folder goes inside the profile (Ruling 2), so this writes there and needs the user's OK first. Expected: one folder with the 4 list files and 3 INIs, plus `backup.json`. A second run makes no new folder.
- [ ] **Step 2:** `compare` against that folder: expected no changes.
- [ ] **Step 3:** After merge and an MO2 restart, one real change through MO2 that the user picks, such as disabling and then re-enabling a disabled mod in New Installs. Then check that `backups compare` shows it.
