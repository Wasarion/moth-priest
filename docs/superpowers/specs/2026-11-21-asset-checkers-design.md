# Design: asset checkers and helpers (v0.15 – v0.22)

Date: 21 Nov 2026 · Status: **draft, waiting for Wasarion's approval** · Author: Claude, with Wasarion

## Intent

mo2-mcp can already read plugin records (`plugin_header`, `record_conflicts`), logs and output folders.
Wasarion wants "full control over every file" in his Step 3.0 build **and** in the personal additions he
may suggest for the guide: animations, interface files, scripts, meshes, textures and saves. Today
(21 Nov) every one of those checks was done by hand with one-off Python scripts. Each found something
real:

- VSO's `blackreachexitelevatorscript.pex` lacked a USSEP property (found by comparing PEX strings by hand);
- Pandora wrote its behavior output into the Ice skating mod instead of Pandora_Output, and USSEP's
  behavior fixes were lost without the USSEP Behaviour Patch (found by a one-off .hkx scan);
- the interface scan had to work out BSA-vs-BSA winners (RaceMenu vs SkyUI) by hand.

The goal is to turn these checks into tools, so the same questions take one call and give the same,
tested answers every time.

## Goals

- A **shared virtual Data folder** (VFS) index: every file from loose mods, mod BSAs and the game's own
  archives, with the winner of each, worked out the way the game and MO2 do it.
- Read-only checkers for **scripts, animations, interface, meshes, textures and missing assets**.
- **build_patch**: turn a `record_conflicts` result into a plan and a generic xEdit script (what we did by
  hand for the NPC patch), so Wasarion runs it and saves the plugin himself.
- **snapshot / diff_since**: record a known-good state and show exactly what changed since.
- **inspect_save**: plugins a save needs that are gone, and how the save's size is made up.

## Non-goals

- No Creation Kit integration yet (Wasarion: "we wait with the CK").
- No editing of NIF, DDS, PEX, HKX, SWF or plugin files. Checkers only read.
- No full Havok behavior-graph or ActionScript decompiling; only what's needed for the checks below.
- No "go look" tool in mo2-mcp: Claude already has DevBench's in-game tools. The checkers just give
  FormIDs, cells and paths that DevBench can use.

## Anti-goals (would make this a failure even if it works)

- Noise. `record_conflicts` v0.14.0 reported 16,340 records, mostly false alarms; every checker must be
  tried on the live build and tuned before it's called done.
- Tools that change files without Wasarion asking. Only `build_patch` (plan + script into xEdit's
  `Edit Scripts`) and `snapshot` (its own snapshot file) write anything, and both are `writes=True`.
- Anything outside the standard library + what MO2 ships (CLAUDE.md).
- Slow tools. A full-build check should take seconds to a minute, not many minutes.

## Constraints (from CLAUDE.md and the project)

- Python standard library only (plus `mobase`, PyQt6). Formats are read with `struct`, `zlib`, `lzma`
  and our own small LZ4 decoder.
- Every `mobase` call on the GUI thread; heavy work on the worker thread (`main_thread=False`, `self.invoke`).
- Each tool: tests in `tests/test_e2e.py` with small synthetic files, pyright clean, one topic per PR,
  README + CHANGELOG + version bump, live test on Wasarion's build reported in the PR.
- Log with f-strings. No personal paths in the repo.

## Approaches considered

1. **Shared VFS module first, checkers on top (chosen).** One index of the virtual Data folder that
   every checker uses. Costs one extra PR up front; every later tool is smaller and agrees on who wins
   a file.
2. **Each checker scans on its own.** Faster to start, but repeats BSA reading and winner rules in every
   tool, and the rules drift apart (today's scripts already disagreed on BSA-vs-BSA order).
3. **Lean on MO2's own file tree (`getFileOrigins`, data tab).** MO2 knows loose files but not reliably
   the files inside BSAs or their order between archives, and calling it for hundreds of thousands of
   paths on the GUI thread would be slow.

## The foundation: `vfs.py` + `bsa.py` (PR 1, v0.15.0)

**`bsa.py`**: read SSE BSA (version 105, also 104): folder and file names, offsets, sizes, the
compressed flag (archive flag, toggled per file by bit 30 of the size), embedded names (flag 0x100).
`read_file(path, name)` extracts one file, decompressing **LZ4 frames** (v105) or zlib (v104). The LZ4
frame and block decoder is our own (~80 lines, stdlib only).

**`vfs.py`**: `build_index(org-snapshot)` returns `path (lower, backslashes) → [Source …]` with the
winner first:
1. loose files in enabled mods, by mod priority (higher wins); Overwrite wins over all mods;
2. then archives, by the load order of the plugin that loads them: `<Plugin>.bsa` and
   `<Plugin> - Textures.bsa` (and `<Plugin> - *.bsa` variants SSE loads) for every active plugin;
3. then the game's own archives from `sResourceArchiveList`/`sResourceArchiveList2` (Skyrim.ini
   defaults if not set), lowest.

Loose always beats archives. Files hidden with `.mohidden` are skipped. The index stores
`(mod, kind loose|bsa, archive path, size, mtime)` per source. It is built on the worker thread from a
small snapshot taken on the GUI thread (mod list with paths and priority, active plugins in order,
game paths). One build of the full index is expected to take a few seconds (names only, no contents).

**Tool `file_winner`** (replaces the BSA blind spot of `file_origins`): for one path or a glob, every
source in order and the winner, including BSAs.

## The checkers

### PR 2 — `missing_assets` (v0.16.0)

Walk the winning records of every active plugin (reuse `records.Scanner`) and collect asset paths:
`MODL/MOD2–MOD5` (+ `DMDL`), `TX00–TX07` in TXST, `ICON/MICO`, `NAM1`-style sound paths where simple,
and the texture paths inside each **winning** NIF those records use (via `nif.py`, below). Report paths no
source provides, grouped by the plugin/mod that asks for them, with record FormIDs (for DevBench). Known
engine-supplied paths (e.g. generated LOD, facegen built at runtime) are allow-listed.

### PR 3 — `inspect_nif` and `nif.py`

`nif.py` reads SSE NIFs (version 20.2.0.7, user version 12, BS version 100): header, block types, block
sizes, string table. With block sizes every block can be skipped; only these are decoded:
`BSShaderTextureSet` (texture paths), `BSLightingShaderProperty` / `BSEffectShaderProperty` (shader
type, flags, texture-set ref), `NiNode`/`BSTriShape` names and counts.

`inspect_nif(path)`: the winning file's blocks summary, texture paths with "exists / missing / from mod",
shader type, and markers like complex material (env-mask with alpha), PBR (`textures\pbr\` paths or
PGPatcher's `_pbr` naming) and parallax. Layouts follow niftools' `nif.xml` (BSD licence; credited, no
code copied).

### PR 3 — `check_textures`

DDS header only (124-byte header + DX10 header): format (BC1/3/5/7, uncompressed…), size, mip count.
Per mod: count, total size and an estimated VRAM size; flags for uncompressed textures over 2K,
missing mipmaps, non-power-of-two sizes, and `_n` normal maps in a format that drops a channel.
Optional `mod` / `path` filters; BSA textures included through `vfs.py` (header read only).

### PR 4 — `check_scripts` (Papyrus) and `pex.py`

`pex.py` reads compiled Papyrus (big-endian, magic `0xFA57C0DE`): header, string table, objects with
parent, variables, properties, states and functions (names and parameter counts).

`check_scripts`:
1. **Overridden scripts:** for every `scripts\*.pex` with more than one source, compare the winner with
   each loser: properties, functions, states the loser has and the winner lacks → "the winning copy
   lacks …" (the VSO/USSEP elevator case).
2. **VMAD vs PEX:** for every winning record with a VMAD, the property names it sets that the winning
   script doesn't declare (DynDOLOD's "Property not found" warning, found before DynDOLOD runs).
3. **`Papyrus.0.log`** (if logging is on): errors and warnings grouped by script, each script mapped to the
   mod that wins its `.pex`; stack dumps and "suspended stack" counts summarised.

### PR 5 — `check_animations`

- Every `.hkx` with its sources and winner, split into replaces-game / new / OAR / DAR, like today's scan.
- **HKX header check:** packfile header pointer size 4 = Oldrim/LE (crash in SE) vs 8 = SE; tagfile and
  XML hkx noted. Reported per mod.
- **OAR/DAR config check:** every `config.json` / `user.json` in OAR folders parses as JSON; DAR
  `_conditions.txt` present where a numbered folder has animations.
- **Pandora health** (extends `check_outputs`): patches installed vs ticked (`ActiveMods.json`), files
  listed in `PreviousOutput.txt` that ended up in a mod other than the Pandora output mod (today's Ice
  skating case), and behavior files that override USSEP's behavior files while the `ussep` patch isn't
  ticked.

### PR 6 — `check_interface`

- Every `.swf` with sources and winner (BSA-vs-BSA by plugin order), replaces-game / new.
- SWF header (FWS/CWS-zlib/ZWS-LZMA), SWF version and exported symbol names (ExportAssets), used to
  recognise which base a menu comes from (e.g. SkyUI's `skyui.*` exports) and to flag a menu replaced by
  a file built on another base.
- `fontconfig.txt`: every `fontlib` file exists in the VFS; mapped font names exported by some loaded
  fontlib.
- `interface\translations\*.txt`: duplicate names across mods; files not UTF-16 LE with BOM (SkyUI
  and SKSE need UTF-16).

### PR 7 — `build_patch` (writes)

Input: the same filters as `record_conflicts` plus `winners` (which plugins' records to patch) and
`name` (patch file name). Output: a plan file and a **generic** xEdit script
`Step - Apply Patch Plan.pas` written to the configured xEdit's `Edit Scripts` folder. The plan has one
line per record: master, object ID, winning plugin, EditorID, `FieldGroup=SourcePlugin…`; the script copies
the winner's record and takes back each field group from its source (today's NPC script, made generic
with a per-signature table of field-group → xEdit path, e.g. `PKID→Packages`, `CNTO→Items` + `COCT`).
Never writes a plugin; Wasarion runs the script and saves. A `verify` mode compares the saved patch with
the plan, field by field (today's `npc_verify.py`).

### PR 8 — `snapshot` / `diff_since` (snapshot writes its own file)

`snapshot(name)`: gzip JSON in the profile folder (`mo2mcp_snapshots\<date> <name>.json.gz`): mods
(name, enabled, priority, version, Nexus id), plugins (order, enabled, flags, size+mtime), and the VFS
winner of every file (path → mod, size, mtime). `diff_since(name)`: mods added/removed/updated/moved/
enabled, plugins moved/flag changed, files whose winner changed (count per mod pair + examples),
generated outputs older than inputs (reuse `check_outputs`). Old snapshots are kept until deleted by hand.

### PR 9 — `inspect_save`

SSE `.ess`: header (save number, player, level, location, play time), then the body (none / zlib / LZ4
block). From the body: the plugin and light-plugin lists → plugins the save needs that are missing or
disabled now, and new ones it didn't have. Size breakdown by section. **v1 stops there**; reading the
Papyrus section (script instances whose `.pex` no longer exists = orphaned scripts) is a later step,
because the format is long and not needed for the first useful answer.

## Order and versions

| PR | Tool(s) | Version |
|---|---|---|
| 1 | `bsa.py`, `vfs.py`, `file_winner` | 0.15.0 |
| 2 | `missing_assets` (records only; NIF textures added in PR 3) | 0.16.0 |
| 3 | `nif.py`, `inspect_nif`, `check_textures`; NIF texture paths in `missing_assets` | 0.17.0 |
| 4 | `pex.py`, `check_scripts` | 0.18.0 |
| 5 | `check_animations` | 0.19.0 |
| 6 | `check_interface` | 0.20.0 |
| 7 | `build_patch` | 0.21.0 |
| 8 | `snapshot`, `diff_since` | 0.22.0 |
| 9 | `inspect_save` | 0.23.0 |

Each PR is merged by Wasarion before the next one builds on it (no stacked PRs — lesson from #28/#32).

## Testing

- Every format reader gets synthetic test files built in `tests/test_e2e.py`: a small BSA writer (plus a
  hand-made LZ4 frame with literals and one match), minimal NIF with a texture set, DDS headers, a tiny
  PEX, HKX headers (LE and SE), a zlib SWF with an ExportAssets tag, and a minimal `.ess`.
- Every tool is run on the live build (through MO2 after merge, or standalone before) and its noise
  reviewed before the PR is called done; numbers go into the PR.

## Decided by Wasarion

- All ten ideas, for Step and for his own additions; CK later.

## Calls made by Claude (check these)

- DevBench "go look" stays outside mo2-mcp.
- `inspect_save` v1 skips the Papyrus section.
- Snapshots live in the profile folder, gzip JSON, kept until deleted by hand.
- `build_patch` writes only to xEdit's `Edit Scripts` folder and never saves a plugin.
- Generated LOD/facegen paths are allow-listed in `missing_assets` rather than reported.

## Left to the builder

- Exact NIF block layouts (from `nif.xml`), exact PEX/ESS field order (UESP and community docs), and
  which extra subrecord types hold asset paths, verified against real files on the live build.
- Output size limits and grouping per tool, tuned on the live results.
