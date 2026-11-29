# The Moth Report (t21)

Wasarion, 29 Nov 2026: one click in MO2 gives a short report "on current status of installed mods", in a Moth
Priest window. Plain text. Two questions answered first: **is my game safe to play?** and **what has changed?**
Only quick checks; at the end the report offers **The Full Moth Report**, which runs the slow ones. Later (t22) a
separate in-game mod shows the same report (spell → book/note, a button in Risa's All In One Menu, FOMOD), so the
report is also saved as text.

## Approaches
- **A (chosen): a Moth Report window in MO2**, opened with one click (a toolbar button with the moth, and Tools →
  Moth Priest → Moth Report), plus a `moth_report` tool so the AI can give the same report.
- B: a tab next to MO2's Log tab — always there, but not "click, read, close".
- C: AI tool only — not one click, needs the AI app running.

## What the report says (plain text, Moth Priest voice, short)
```
THE MOTH REPORT — Step Guide 3.0 — 29 Nov 2026 09:58

🟢 Your game is safe to play.        (🟡 Play, but read this first. / 🔴 Don't play yet.)

What needs you
  • (only what was found, the worst first, one line each with what to do)

What has changed since your last report (28 Nov 21:10)
  • 3 mods added: …   • 1 mod updated: X 1.2 → 1.3   • 2 switched off: …
  • 4 plugins switched on, load order changed for 6
  • Game folder: winhttp.dll changed 0.6.233.0 → 0.7.0.0
  (first report: "This is the first report. Next time I'll tell you what changed.")

The build
  396 of 412 mods on, 512 plugins on · game 1.7.104 · SKSE 2.3.1 · last backup today 08:12

Shall the moths look deeper? → The Full Moth Report (a few minutes)
```

## Quick checks (all in the report, seconds in total) and the verdict
| Check | 🔴 don't play | 🟡 read first |
|---|---|---|
| Plugins switched on whose masters are off or missing | ● | |
| SKSE plugins (DLLs) that don't fit the game version | ● | |
| SKSE itself not fitting the game, or missing (game folder check) | ● | |
| A program started from MO2 still running (xEdit, DynDOLOD …) | ● | |
| Other game-folder attention (unknown DLLs, plugins in the real Data …) | | ● |
| MO2's own notifications | | ● |
| Files waiting in Overwrite | | ● |
| A crash log newer than the last report | | ● |
None found: 🟢. The report names each found item and what to do; it never changes anything.

## What has changed
Compared with the last Moth Report of this profile: mods added, removed, switched on/off, updated (version), plugins
switched on/off, load order moves (count), game version, game folder (check_game_folder's change list). The state
is kept in the profile folder (`mo2mcp_moth_report.json`, like check_menus' note); the last report's text is kept
next to it as `Moth Report.txt` (for t22). A report the AI asks for with `remember=false` changes nothing.

## The Full Moth Report
Button at the end of the window (and `moth_report full=true`). Runs the slow checks in the background, the window
shows "The moths are looking deeper…" and stays usable; the result is added as a section, one line per check with
its count, and can lower the verdict: generated outputs out of date (Pandora, PGPatcher, xLODGen, TexGen,
DynDOLOD), missing meshes/textures, scripts, archives, animations, interface files, FaceGen.

## The window
Moth Priest style (the moth icon, the same look as its question windows). Read-only text, buttons **Copy**,
**The Full Moth Report**, **Close**. Opening never blocks MO2: checks run on a worker thread; mobase calls go
through the GUI thread as everywhere else.

## Not now
- t22 (the in-game mod): how the game reads the saved report is decided then. The saved text is plain and short
  enough for a book page.
- No automatic report at MO2 start, no fixing from the report.
