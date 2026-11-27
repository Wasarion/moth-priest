# lint_papyrus: check a mod's script sources for mistakes (short design)

## Intent
The compiler only says whether a script compiles. Papyrus Analyzer's linter also finds likely mistakes: a variable never read, `GoToState` with a state that doesn't exist, an event name one typo away from a real one, `RegisterForUpdate` that can pile up. `lint_papyrus` runs it on one mod's sources, so scripts can be checked before the game is started.

## Goals
- One call: the findings of a mod's scripts by script, line and lint, with counts.
- The linter sees the same other scripts as `compile_papyrus` (the enabled mods' source folders, Overwrite, game Data).

## Non-goals
- Fixing anything: `--fix` is never passed. The tool is read-only.
- Formatting, tests, or compiling with Papyrus Analyzer.
- Changing lint levels per lint. Only `pedantic` (the optional group) can be switched on.

## Approach
Papyrus Analyzer's `lint` command (checked on the PC, 0.6.0):
- It prints `path(line,col): warning[lint-name]: message` per finding and ends with `E errors, W warnings in N scripts`.
- The exit code is 1 only when an error is reported.
- It takes the other scripts from a `papyrus.toml` in the working folder. Without one, it only knows the base game's scripts.

So the tool writes a temporary `papyrus.toml` (sources, imports, flags file) into a temporary folder and runs the linter there. The alternative, running it without a `papyrus.toml`, would miss the scripts of other mods.

## Design
- **Tool `lint_papyrus`:**
  - `mod`: any mod. Reading another author's sources is fine; nothing is written.
  - `scripts`: names; default every source in the mod.
  - `pedantic`: also the optional `pedantic` group (`-W pedantic`).
  - `include_decompiled`: default false. Files that start with Papyrus Analyzer's "DECOMPILED" header are someone else's code made by `decompile_papyrus`, so they are left out.
  - `max_findings`: default 200.
- **Result:** scripts checked, errors, warnings, counts by lint, the findings (script, line, column, level, lint, message), how many decompiled files were left out, and lines the linter printed that aren't findings.
- **Program:** found as for `decompile_papyrus` (shared helper).
- **Threads:** off the GUI thread; the mobase reads go through `self.invoke`. Read-only (`writes` not set).
- **Code:** helpers in `papyrus.py` (`lint_manifest`, `lint_command`, `read_lint_output`); the tool in `tools.py`.
- **Version:** 0.47.0, 62 tools.

## Review focus
1. A path with a quote or an apostrophe (`powerofthree's Tweaks`) in the `papyrus.toml`.
2. A mod with hundreds of sources: the command line stays short (folders are passed, not files).
3. The linter missing, failing to start or timing out: a clear ToolError.
4. Output lines that aren't findings (a `papyrus.toml` problem, a file that can't be read): shown as notes, not dropped.
5. A finding in a file outside the asked scripts (the linter is given folders): filtered out.
