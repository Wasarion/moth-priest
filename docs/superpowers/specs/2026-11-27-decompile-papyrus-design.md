# decompile_papyrus: script sources from compiled scripts (short design)

## Intent
`compile_papyrus` fails when a script builds on another mod's script whose source (`.psc`) isn't installed. On the test build that is MCM Helper's `MCM_ConfigBase` and SkyUI's `SKI_ConfigBase`: both exist only as `.pex` inside their BSAs. `decompile_papyrus` makes the missing sources from the compiled scripts, with **Papyrus Analyzer** (SARDONYX, MIT/Apache-2.0, Nexus 196862), a program the user installs himself.

## Goals
- Name scripts; get their `.psc` in a mod of your own, ready as imports for `compile_papyrus`.
- Also decompile what those scripts need: the parent, and other scripts they name that have a `.pex` but no source.
- Never write into another author's mod, and never replace a source that exists.

## Non-goals
- Linting, tests, or compiling with Papyrus Analyzer. Those may come as later PRs.
- Downloading or installing Papyrus Analyzer.
- Decompiling a whole mod in one call.

## Anti-goals
- Passing decompiled scripts off as originals: every file keeps Papyrus Analyzer's "DECOMPILED … not the original source" header, and the answer says they are for compiling against and reading.

## Approaches
- **A. Papyrus Analyzer's decompiler, run by the tool (picked; the user approved Papyrus Analyzer for PR 2 on 27 Nov).** Checked on the PC, 0.6.0:
  - `papyrus_analyzer decompile -o OUT IN` writes `<file name>.psc` for each `.pex` in IN;
  - it prints `path: message` for a file it can't read, then "decompiled N of M files";
  - the exit code is 1 if any file failed.
- B. Champollion: older, and needs another download.
- C. Ask the user to install each mod's SDK sources. That needs no tool, but it is manual, and not every mod has them.

## Design
- **Where the program is:** the MO2 plugin setting `papyrus_analyzer` (full path of `papyrus_analyzer.exe`). If the setting is empty, the tool looks for `Papyrus Analyzer\papyrus_analyzer.exe` beside MO2's program folder. If it isn't found, the tool says where to put it and where to get it.
- **Tool `decompile_papyrus`:**
  - `scripts`: names, with or without `.pex`.
  - `into`: a mod of your own; a mod installed from a download is refused.
  - `with_needed`: default true.
  - `replace`: default false.
  - `dry_run`.
- **Steps:**
  1. Find each script's winning `Scripts\<name>.pex` in the virtual Data folder, loose or inside a BSA.
  2. Skip a script that already has a source in any script source folder (the mod's own, Overwrite, enabled mods, game Data). A script named by the user is reported as "already has a source".
  3. With `with_needed`: read each `.pex`; add its parent, and every name in its string table that is a script with a `.pex` and no source. This repeats for the added ones, up to 300 scripts.
  4. Copy the `.pex` files to a temporary folder, each named after the source name in its header (proper case).
  5. Run the decompiler once into a second temporary folder.
  6. Copy each `.psc` into the target mod's source folder (the existing one, else `Source\Scripts`). An existing file is kept unless `replace`.
  7. Refresh MO2.
- **Result:** the scripts decompiled, with where each came from (mod or archive) and which script needed it; skipped ones with the reason; failed ones with the decompiler's message; the output folder; a note.
- **Threads:** off the GUI thread; the mobase reads go through `self.invoke`. `writes=True`.
- **Code:** helpers in `papyrus.py` (`decompile_command`, `read_decompile_output`, `script_sources`); the tool in `tools.py`.
- **Version:** 0.46.0, 61 tools. README: tool row, setup line, credit.

## Review focus
1. A script that exists nowhere: named in `not_found`, and the others still decompile.
2. The target mod already holding a `.psc` of that name: kept unless `replace`.
3. A `.pex` that the plugin can't read (damaged, or Fallout 4): reported as failed. The needed-scripts step must not crash on it.
4. Papyrus Analyzer missing, or it fails to start, or it times out: a clear ToolError; nothing is written.
5. A string in a script's string table that happens to equal a script name: decompiling that script too is harmless, and it is marked as needed.
