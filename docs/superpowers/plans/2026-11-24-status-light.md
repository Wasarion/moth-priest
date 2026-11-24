# Status light and Claude log tab (v0.30.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A coloured light with a short text in MO2's status bar shows what Claude is doing; a "Claude" tab next to MO2's Log tab lists every tool call. Clicking the light shows or hides the tab.

**Architecture:** A new thread-safe `Activity` record (`activity.py`, no Qt) is fed by `McpServer._call_tool` for every call, refusals and bad arguments included. A new `statusui.py` builds the light and the tab in `_on_ui` and redraws them from `Activity` on a 500 ms QTimer on MO2's thread. The UI never calls `mobase`, and tool calls never touch the UI.

**Tech Stack:** Python stdlib, PyQt6 (QStatusBar, QDockWidget, QTreeWidget, QToolButton, QPainter).

**Spec:** `docs/superpowers/specs/2026-11-24-status-light-design.md`

## Global Constraints

- Standard library + `mobase` + PyQt6 only.
- Qt widgets only on MO2's GUI thread: built in `_on_ui`, updated by a QTimer. Server threads only touch `Activity` (under its lock).
- Log with f-strings; no personal paths in the repo.
- No token is ever shown: argument keys containing `token` or `key` (any case) are shown as `***`.
- `_on_ui` must never raise because of the UI: a failure is logged once ("Claude MCP: status light not shown: …") and tools keep working.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` → `FAILURES: []`.
- Version 0.30.0 in `plugin.py`, README status line, CHANGELOG. Tool count stays 47.

## Rulings

1. **Recording point:** `McpServer._call_tool`, after the tool is found. Bad arguments and `ToolError` refusals are recorded as failed calls. Unknown tool names (an `RpcError`) are not recorded.
2. **Light order** (first match wins):
   1. `server_error` set → red, "Claude: server off – <error>";
   2. a call in progress → blue, "Claude: working – <tool> (<n> s)", the newest call in progress;
   3. an install in progress → amber, "Claude: waiting for you – <what>" ("FOMOD installer" when its window is open, else the archive's file name);
   4. a program started by Claude is running → blue, "Claude: running <title>";
   5. the last finished call failed → red, "Claude: last call failed – <tool>";
   6. any call finished → green, "Claude: idle";
   7. else grey, "Claude: not connected yet".
3. **Refresh by timer only** (500 ms), no callbacks from server threads into Qt. A glance does not need faster.
4. **No status bar** (`win.findChild(QStatusBar)` is None) → no light; MO2's own window has one. A status bar is never created.
5. **Dock placement:** `objectName "mo2mcpClaudeDock"`. If `win.restoreDockWidget(dock)` returns True (MO2 restored the user's own layout) keep it; else tabify with the dock named `logDock`, behind it (not raised); without `logDock`, add it to the bottom area.
6. **Click on the light:** if the dock is hidden or behind another tab (`dock.visibleRegion().isEmpty()`) → `show()` and `raise_()`; else `hide()`.
7. **Kept:** the last 200 calls, in memory only.

## Review Focus

1. **Server threads and the GUI thread** both touching `Activity`: `recent()` must return copies taken under the lock; a call finishing while the UI redraws must not lose or duplicate a row.
2. **During `installMod`** (GIL pump): the 500 ms timer must not call anything that blocks; `fomod.find()` is the only Qt lookup in the waiting callback.
3. **Big arguments and results** (`select` lists, long JSON results, multi-line errors): summaries stay one line and short.
4. **MO2 without `logDock`/status bar, or a future MO2 layout:** no exception reaches MO2.
5. **Offscreen click test:** `visibleRegion()` on an offscreen shown window must be non-empty for the front tab; if not, the test must show the window first.

---

### Task 1: `Activity` record, fed by every tool call

**Files:**
- Create: `mo2_mcp/activity.py`
- Modify: `mo2_mcp/mcp.py` (`McpServer.__init__`, `_call_tool`), `mo2_mcp/plugin.py` (`__init__`, `init`, `build_server`)
- Test: `tests/test_e2e.py` (`pure_tests` and the HTTP part)

**Interfaces:**
- Produces, in `activity.py`:
  - `@dataclass class Call: id: int; tool: str; asked: str; clock: str; started: float; finished: float | None = None; ok: bool | None = None; result: str = ""; backup: str = ""`. `clock` is `time.strftime("%H:%M:%S")` at start; `started`/`finished` are `time.monotonic()`.
  - `class Activity:`
    - `server_error: str` (default "");
    - `start(tool: str, args: dict[str, Any]) -> int`;
    - `finish(call_id: int, ok: bool, result: Any) -> None`, where `result` is the tool's value on success or the error text on failure; it sets `backup` from a dict's `_backup`;
    - `recent() -> list[Call]` (copies, oldest first, at most `KEEP = 200`);
    - `light(installing: str = "", running: str = "", now: float | None = None) -> tuple[str, str]`, returning (colour, text) per Ruling 2; colours `"grey" | "green" | "blue" | "amber" | "red"`.
  - `summarize_args(args: dict[str, Any]) -> str`: `k=v` joined by ", "; strings cut to 60 characters with "…"; lists as their first 2 items plus "+n"; `***` for keys containing token/key; whole line at most 80 characters.
  - `summarize_result(value: Any) -> str`: a str → its first line; a dict → up to 3 `k: v` pairs of its scalar top-level values, skipping `_backup`; a list → "<n> items"; at most 80 characters, newlines removed.
- Produces, in `mcp.py`: `McpServer(name, version, tools, instructions, executor, activity: Activity | None = None)`.
- Produces, in `plugin.py`: `self._activity = Activity()` in `__init__`; `init` sets `self._activity.server_error = f"port {port} in use"` (or the OSError text) when `start()` fails; `build_server` passes `activity=self._activity`.

- [ ] **Step 1: Write the failing pure tests** in `pure_tests()`:
  - `a = Activity(); a.light() == ("grey", "Claude: not connected yet")`;
  - `i = a.start("set_mods_enabled", {"names": ["A","B","C"], "enabled": True})`; `a.light(now=a.recent()[0].started + 2)[0] == "blue"` and "working – set_mods_enabled (2 s)" is in the text;
  - `a.finish(i, True, {"changed": 3, "_backup": "2026-11-24 183000 set_mods_enabled"})` → `light()[0] == "green"`, `recent()[0].backup` is that name, and `"changed: 3"` is in `recent()[0].result`;
  - a failed call → red "last call failed – fomod"; a following ok call → green;
  - `light(installing="FOMOD installer")` while idle → amber, "waiting for you – FOMOD installer"; `light(running="xEdit")` → blue "running xEdit";
  - `server_error = "port 52525 in use"` → red "server off – port 52525 in use" beats everything;
  - `summarize_args({"lol_token": "abc", "api_key": "x"})` contains no "abc" and no "x", only `***`;
  - a 300-character string arg → the summary is ≤ 80 characters and ends with "…";
  - `summarize_result("line1\nline2") == "line1"`;
  - 250 calls → `len(recent()) == 200` and the first kept id is 51;
  - `recent()` returns copies: changing one doesn't change the next `recent()`.

- [ ] **Step 2: Write the failing HTTP tests:**
  - after `get_status`, `plug._activity.recent()[-1]` has tool `get_status`, `ok is True`;
  - after a bad-argument call (e.g. `set_mod_priority` without `priority`) the last entry has `ok is False` and the light is red;
  - after a refused change (the existing modal-dialog test spot), the entry has `ok is False` and "A window is open" is in `result`;
  - while `wait_for_download` with `timeout_seconds: 2` runs in a thread, after 0.5 s the light is blue with "working – wait_for_download"; after the thread is joined it isn't blue (unless something else runs).

- [ ] **Step 3: Run both checks, and verify that they fail.**
  - Run: `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py 2>&1 | tail -3`
  - Expected: the import of `mo2_mcp.activity` fails, or the new checks FAIL.

- [ ] **Step 4: Implement `activity.py` and the hooks in `mcp.py` and `plugin.py`.**
  - Use one `threading.Lock`, a `collections.deque(maxlen=KEEP)` and an id counter.
  - `_call_tool` starts after `tool` is found. It calls `finish` on every return path: bad arguments, ToolError, other exceptions, and success. A `try/finally` or a small inner function both work.

- [ ] **Step 5: Run `pyright` and the e2e test.** Expected: 0 errors, `FAILURES: []`.

- [ ] **Step 6: Commit:**
  ```bash
  git add mo2_mcp/activity.py mo2_mcp/mcp.py mo2_mcp/plugin.py tests/test_e2e.py
  git commit -m "Record every tool call for the status light"
  ```

### Task 2: status light and Claude tab in MO2's window (v0.30.0)

**Files:**
- Create: `mo2_mcp/statusui.py`
- Modify: `mo2_mcp/plugin.py` (`_on_ui`, new `_waits`, `VERSION = "0.30.0"`), `README.md`, `CHANGELOG.md`
- Test: `tests/test_e2e.py`

**Interfaces:**
- Consumes: `Activity.recent()`, `Activity.light(...)`, `Call` (Task 1).
- Produces, in `statusui.py`:
  - `class StatusUi:` with `__init__(self, win: QMainWindow, activity: Activity, waits: Callable[[], tuple[str, str]])`, which builds the widgets and starts a 500 ms QTimer that calls `update()`;
    - `update() -> None`;
    - attributes `light: QToolButton | None` (objectName `mo2mcpStatusLight`, `ToolButtonTextBesideIcon`, flat, an icon of a filled round dot painted in the colour, with a tooltip saying `Claude MCP <version> on 127.0.0.1:<port>` and the number of calls);
    - `dock: QDockWidget` (title "Claude", objectName `mo2mcpClaudeDock`, holding a QTreeWidget `tree` with the columns Time, Tool, Asked, Result, Took, Backup).
  - Rows: ✓ or ✗ before Result; failed rows in red text; a call in progress shows "…" and is filled in when it finishes; newest at the bottom; scrolls to the bottom when a row is added; at most 200 rows (rows whose call left `recent()` are removed).
- Produces, in `plugin.py`:
  - `_waits() -> tuple[str, str]`: (installing, running) for `light()`. Installing is "FOMOD installer" if `fomod.find()`, else the install's archive file name, else "". Running is the title of `self._runs.active()[0]`, else "".
  - `_on_ui` keeps `self._main_window = window`, then `self._status = StatusUi(window, self._activity, self._waits)` inside `try/except Exception` (log once).
- The tooltip needs the version and port: pass them as `StatusUi(..., version: str, port: int)`.

- [ ] **Step 1: Write the failing tests**, on fresh windows so the existing `win` stays as it is:
  - **an MO2-like window**: `QMainWindow` with `setStatusBar(QStatusBar())` and a `QDockWidget` named `logDock` in the bottom area, shown offscreen. Then:
    - `StatusUi` builds a light whose `text()` is "Claude: not connected yet";
    - `dock in w.tabifiedDockWidgets(logDock)`;
    - after `a.start` + `a.finish(ok=False, "boom")` + `ui.update()`, the tree has 1 row with "✗" and "boom", and the light text has "last call failed";
    - a call in progress shows "…", then is filled after `finish` + `update()` (still 1 row for it);
    - 210 calls → 200 rows;
    - `ui.light.click()` → the dock is shown and in front; a second click → `dock.isHidden()`;
  - **a bare `QMainWindow`**: no exception; `ui.light is None`; `w.dockWidgetArea(ui.dock) == Qt.DockWidgetArea.BottomDockWidgetArea`;
  - **plugin**: after `plug._on_ui(win)`, `plug._status` exists; `plug._waits() == ("", "")` when idle;
  - **a failing build** (monkeypatch `statusui.StatusUi` to raise) → `_on_ui` still sets `_main_window`, and the next `get_status` works.

- [ ] **Step 2: Run the e2e test, and verify that it fails.** Expected: the import of `mo2_mcp.statusui` fails, or the new checks FAIL.

- [ ] **Step 3: Implement `statusui.py` and the `plugin.py` changes** per the Interfaces and Rulings 3–6.
  - The colours and the dot's look (a soft radial glow is welcome) are your call.
  - `update()` must not call `mobase`.

- [ ] **Step 4: Bump the version and update the docs:**
  - `VERSION = "0.30.0"`;
  - README: the status line says v0.30.0; add a short "Status light" section under "How it works", listing the colours (from Ruling 2) and the Claude tab, and saying the light lives in MO2's status bar (View menu) and the list is kept only while MO2 runs;
  - CHANGELOG: a `## 0.30.0` entry.

- [ ] **Step 5: Run `pyright` and the e2e test.** Expected: 0 errors, `FAILURES: []`.

- [ ] **Step 6: Commit:**
  ```bash
  git add mo2_mcp/statusui.py mo2_mcp/plugin.py README.md CHANGELOG.md tests/test_e2e.py
  git commit -m "Status light and Claude log tab in MO2's window (v0.30.0)"
  ```
