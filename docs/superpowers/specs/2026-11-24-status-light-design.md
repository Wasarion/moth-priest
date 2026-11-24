# Status light and Claude log tab — design (short)

**Why:** Wasarion wants to see at a glance, inside MO2, what Claude is doing. Status only:
to steer or stop Claude he tells Claude in chat. It should look nice ("cool lights").

**Goals**
- A coloured light with a few words in MO2's status bar (bottom of the main window).
- A "Claude" tab next to MO2's own Log tab with one line per tool call.
- Clicking the light shows or hides the tab.

**Non-goals:** no buttons that control Claude (no pause, no stop, no undo); no log on disk;
no toolbar button.

**Anti-goals:** the token or the Load Order Library token never appear; the UI never slows
or blocks tool calls; the plugin must keep working if MO2 has no status bar or log dock
(then the light/tab is just left out, with one line in MO2's log).

**Approaches considered**
- A. Light on MO2's toolbar — no API for toolbar buttons, no room for text, an MO2 update can break it.
- B. Log tab only — good detail, nothing to glance at.
- C. **Picked by Wasarion:** status-bar light + log tab. `QMainWindow.statusBar()` and
  `addDockWidget` are standard Qt parts of the main window, so less fragile than the toolbar.

**Design**
- New module `mo2_mcp/activity.py`: a thread-safe record of calls (`start(tool, args) -> id`,
  `finish(id, ok, summary, backup)`), the last 200 kept in memory, plus a state:
  - grey "Claude: not connected yet" (server up, no call yet),
  - green "Claude: idle",
  - blue "Claude: working – <tool> (<seconds> s)",
  - amber "Claude: waiting for you – <FOMOD page / install question>" while an install is in progress,
  - red "Claude: last call failed – <tool>" until the next call that succeeds.
  - Server not started (port in use): red "Claude: server off – port 52525 in use".
- `plugin._execute` records every call (refusals and errors too) around the existing checks.
- New module `mo2_mcp/statusui.py` (PyQt6): built in `_on_ui`. A round dot (QLabel, painted)
  + text as a permanent status-bar widget; a QDockWidget "Claude" tabified with MO2's
  `logDock` (found by objectName; if missing, docked at the bottom). Lines: time, tool,
  short argument summary (strings cut to 60 characters, never settings), ✓/✗, result
  summary or error, duration, backup name. Newest at the bottom, auto-scroll.
- Updates go to the GUI thread with `invoker.post`; a 1 s QTimer refreshes the "(n s)" counter.
- The UI never calls `mobase`.

**Left to the builder:** exact colours, fonts, column layout, how summaries are shortened per tool.

**Tests:** activity record/state rules in `tests/test_e2e.py` (fake organizer); the widgets
built offscreen against a fake QMainWindow with a status bar and a `logDock`, and without them.
Not testable here: how it looks in the real MO2 — live check after deploy.
