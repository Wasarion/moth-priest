<p align="center"><img src="docs/img/moth-priest-priestess.png" width="240" alt="A priestess in a hood with a blindfold, a pale moth resting on it, holding an open scroll: an ink drawing on old parchment"></p>

<h1 align="center"><img src="docs/img/moth-priest-icon.png" width="36" height="36" align="top" alt="Icon: a moth drawn in ink on parchment, the veins of its wings like circuit lines"> Moth Priest</h1>

**Let your AI assistant work together with you in Mod Organizer 2 when modding Skyrim Special Edition.**

**New here? Watch the video (4 minutes):** [Moth Priest - Plugin for MO2](https://www.youtube.com/watch?v=IkyTsVTP-g4) on YouTube. It shows what Moth Priest does and how to install it.

Moth Priest is a small plugin for [Mod Organizer 2](https://github.com/ModOrganizer2/modorganizer) (MO2). It lets an AI assistant that speaks [MCP](https://modelcontextprotocol.io), such as the Claude desktop app, see and use your running MO2 directly, instead of you clicking through it or sending screenshots.

You can ask things like:

- "Which mods overwrite files from SMIM, and which win over it?"
- "Which of the game's own textures does no mod replace yet?"
- "Turn on everything under the Extenders separator and put Address Library right after the separator."
- "Run xEdit Quick Auto Clean, wait until it finishes, then move what it wrote in Overwrite into the xEdit_Output mod."
- "DynDOLOD is done: make a mod called DynDOLOD Output from Overwrite and put it under my LOD separator."
- "Did all my SKSE plugins load the last time I started the game?"
- "I added a few mods since yesterday. Do I need to rerun Pandora, TexGen or DynDOLOD?"
- "How many full plugin slots am I using, and which plugins could be flagged light without changing FormIDs?"
- "Is my game safe to play right now?" (or one click on the moth in MO2's toolbar: the Moth Report)
- "Did every Community Shaders feature load, is my chosen preset installed, and is an old feature mod overriding the AIO?"
- "Which of my mods have newer files on Nexus?"
- "Is there anything in the game folder that shouldn't be there?"
- "Sort with LOOT and tell me what moved."
- "The game just crashed. Which mods does the crash log point at?"
- "Which menu settings will I have to set again by hand on a new character?" / "Do any hotkeys collide?"
- "I want to replace this mod with that one. What changes, and does my save survive it?"
- "Compile my script and show me the errors."
- "Switch to my Mod Dev profile." / "What is MO2 warning me about?"

The assistant reads and changes MO2 through MO2's own plugin interface, so everything it does is exactly what you would have clicked, and MO2 keeps its own files consistent.

Some of it works without any AI at all, right in MO2: **the Moth Report** (one click on the moth in the toolbar: is the game safe to play, and what changed since last time), a status light, and **Menus**, **Hotkeys** and **Shaders** tabs that show your settings menus, your hotkeys and Community Shaders before you start the game.

![MO2 in the Moth Priest theme on a Step SkyrimSE build, with Moth Priest's parts framed in red: the Moth Report button at the right end of the toolbar, the Menus, Hotkeys and Shaders tabs, the Moth Priest tab beside the Log, and the status light in the bottom right](docs/img/mo2-overview.png)

**You stay in charge:** installing a mod always needs your **Yes** in an MO2 dialog, new mods arrive disabled, files are moved but never deleted, and nothing can be changed while a tool such as xEdit or DynDOLOD is still running, or while a window in MO2 is waiting for you (Settings, an install question, a FOMOD installer).

No extra software is needed: the plugin runs on MO2's own Python, and the bridge to the AI app is a PowerShell script that comes with Windows. A few tools use a program you may already have, such as LOOT or the Creation Kit (see [Install](#install)).

> Status: a personal learning project, in daily use on one Step SkyrimSE build (MO2 2.5.2, Skyrim Special Edition 1.7.104). The current version and what changed are in the [changelog](CHANGELOG.md); what has been tested on a live MO2 is under [Development](#development). Feedback and pull requests welcome.

## Quick start

1. Download `Moth-Priest-<version>.zip` from [Releases](https://github.com/Wasarion/moth-priest/releases) (or the Files tab on Nexus Mods).
2. Close MO2 and unpack the zip into MO2's `plugins` folder, so you get `<MO2>\plugins\mo2_mcp`. Don't install it with MO2's own install button: it is a plugin for MO2, not a mod for the game.
3. Start MO2 and open **Tools → Moth Priest → Connect**. Click **Connect the Claude app for me**.
4. Quit the Claude app completely (also from the system tray) and start it again.
5. Ask it: *"What is MO2 warning me about?"*

More detail is under [Install](#install).

## How it works

```
AI client ⇄ (stdio) ⇄ bridge.ps1 ⇄ (HTTP, 127.0.0.1 + token) ⇄ mo2_mcp plugin inside MO2 ⇄ MO2 plugin API (mobase)
```

- The plugin starts a small HTTP server bound to `127.0.0.1` only. Every request must carry a random token. The token is new every time MO2 starts and is kept, with the port, in a file in your own Windows profile (`%LOCALAPPDATA%\Moth Priest`); `connection.json` in the plugin's folder only says where that file is.
- MO2's plugin API is not thread-safe, so every call is handed to MO2's GUI thread and runs exactly as if you had clicked it.
- `bridge.ps1` is what your MCP client starts. Before it sends anything, it asks the program on the port to prove that it is the plugin; then it forwards each JSON-RPC message. When MO2 is closed it answers by itself, so the client keeps the tools listed and simply gets "MO2 is not running" until you start it.

### Status light

A light in MO2's status bar (bottom right; View → Status bar if you've hidden it) shows what the AI is doing:

| Light | Means |
|---|---|
| <img src="docs/img/light-grey.svg" width="16" height="16" alt=""> grey | "no AI connected yet": the server is up, no tool call so far |
| <img src="docs/img/light-green.svg" width="16" height="16" alt=""> green | "idle", or "idle – you said no to <tool>" after you answered No to a question: your No is not a failure |
| <img src="docs/img/light-blue.svg" width="16" height="16" alt=""> blue | "working – <tool> (n s)", or "running …" while a program the AI started runs or MO2 unpacks an install |
| <img src="docs/img/light-amber.svg" width="16" height="16" alt=""> amber | "waiting for you": the install question, a FOMOD installer or another MO2 question during an install is open (shown even while a call runs) |
| <img src="docs/img/light-red.svg" width="16" height="16" alt=""> red | "last call failed – <tool>" (until a call works again), or "server off" when the plugin couldn't start |

Click it to show or hide the **Moth Priest** tab next to MO2's Log tab: one line per tool call with the time, the tool, a short summary of what it was asked, ✓ or ✗ with the result or error (a grey dash when you said no), how long it took, and the backup it made. Refusals and bad arguments are listed too. The last 200 calls are kept, only while MO2 runs; token and key values are never shown. The light only shows status: to steer or stop the AI, tell it in chat.

### The Moth Report

One click on the moth in MO2's toolbar (or **Tools → Moth Report**) opens a short report: the verdict in a coloured band, then what needs you, what has changed and the build under their own headings. **Copy** gives it as plain text, ready for a forum post:

![The Moth Report window in the Moth Priest theme on a Step SkyrimSE build: green, your game is safe to play; what changed since the last report (six mods added, three updated, two plugins added), and the build with its plugin slots, the newest save and Community Shaders](docs/img/moth-report.png)

```
THE MOTH REPORT — Step Guide 3.0 — 2026-11-29 09:58

🟢 Your game is safe to play.

What needs you
  Nothing. The moths found no trouble.

What has changed since your last report (2026-11-28 21:10)
  • 1 mod updated: USSEP 4.3.9 → 4.3.10
  • Load order: 2 plugins moved

The build
  396 of 412 mods on · 512 plugins on (231 of 254 full slots, 281 of 4096 light) · game 1.7.104 · SKSE 2.3.1 · last backup 2026-11-29 08:12
  Newest save: Save41_Whiterun.ess (Lydia, level 12, Whiterun), 2026-11-29 08:05 — fits the load order
  Community Shaders 2-0-1-0: 31 features (1 off at boot) · baseline Azurite III CS

Shall the moths look deeper? Ask for The Full Moth Report (it takes a few minutes).
```

- **The verdict:** 🔴 *Don't play yet* for a plugin whose master is off or missing, more plugins on than the game can load (254 full, 4096 light), a newest save that needs plugins that aren't on (Continue would load it without them), an SKSE plugin or SKSE itself that doesn't fit the game, or a program from MO2 still running. 🟡 *Play, but read this first* when the plugin slots are nearly full (past 240 full or 4000 light; it then names full plugins that could be flagged light as they are, which only you decide, in xEdit), for Community Shaders problems (a feature that didn't load at the last start, a chosen preset that's missing or needs a missing feature), for warnings in the game folder, MO2's own notifications, files left in Overwrite or a crash log newer than the last report. 🟢 otherwise.
- **What has changed** is compared with the last report of the same profile: mods added, removed, switched on or off and updated, plugins, load order, the game version and the game folder.
- These quick checks take seconds. **The Full Moth Report** button adds the slow ones (outputs, missing meshes and textures, scripts, archives, animations, interface, FaceGen, textures, which world cells two or more mods edit, which plugins break large references, and which mods have newer files on Nexus) in the background. The shared-cells and Nexus lines are information only and never change the verdict. **Open Modmapper** opens [modmapper.com](https://modmapper.com), MO2's mods folder and the profile's folder: drag the mods folder into the page (it reads the plugins in your browser; nothing is uploaded), then drag `plugins.txt` from the profile folder, and the map shows your load order's cell edits.

  ![The Full Moth Report on the same build: yellow, play but read this first; four generated outputs are out of date, 636 asset paths nothing provides, two scripts missing, three dark-face risks, and one line for each slow check, the last one the Nexus updates (4 of 432 mods have newer files)](docs/img/moth-report-full.png)

- **Copy** puts the report on the clipboard. The last report is kept in the profile folder as `Moth Report.txt`. The report changes nothing in your build. Your AI app gets the same report with `moth_report`.

### Launch check

When you start the game, TexGen or DynDOLOD from MO2, the moths look over the build first and ask only when something would spoil the run: **"Start the game anyway?"**, with what they found. No is the default.

- **The game** (`skse64_loader.exe` or `SkyrimSE.exe`): the Moth Report's red items: a master that is off or missing, more plugins than the game can load, a newest save that needs plugins that aren't on, SKSE or an SKSE plugin that doesn't fit the game, a program from MO2 still running.
- **TexGen:** an earlier TexGen output that is still on (TexGen would find its own old textures and warn).
- **DynDOLOD:** a TexGen output that is out of date (newer textures since it was made), and LOD outputs that don't fit together (as `check_outputs` reports them).

When all is well nothing is shown. A check that takes more than a moment shows a small window with **Skip the check**. The check never stops a start by itself: an error, or a check that runs past its time (8 s for the game, 15 s for TexGen, 2 minutes for DynDOLOD), lets the program start and writes a line to MO2's log. "Don't check again" in the question skips that program's check until MO2 restarts. Programs your AI app starts with `run_executable` are not checked. Switch it off with the setting `launch_check`. Nothing is written. The idea comes from [lodlite (EasyLod)](https://github.com/YoucefNabil/lodlite) by Mentally0Unstable, whose MO2 plugin checks its setup before each game start; no code was copied.

### Menus tab

A **Menus** tab sits in MO2's right-hand tab row, after Downloads (or, if that row isn't found, next to the Moth Priest tab): every settings menu in your build (`check_menus`), grouped by how it keeps its settings:

| Group | Means |
|---|---|
| Won't show | the mod is enabled but the plugin with the menu's quest is switched off |
| Saved automatically (MCM Helper) | every change goes to `MCM\Settings\<menu>.ini`, and every new character starts with it; the values you changed from the menu's defaults are listed under the menu, with the mod that holds the file |
| Own save/load | the menu can save its settings to a file and load them again (PapyrusUtil, JContainers or FISS; read from its script, so a strong hint) |
| Set by hand for each new character | the values live in the save only; the values in your newest save that differ from the menu's starting values are listed under the menu, as a checklist for a new character (values kept in global variables are not read yet) |
| Other menus (SKSE plugins) | Community Shaders, IED, OAR, Improved Camera, SKSE Menu Framework, Risa's All In One Menu: their settings files and the mod holding each |

![The Menus tab in MO2 in the Moth Priest theme on a Step SkyrimSE build: 33 MCMs and 5 other menus, grouped by how they keep their settings, with values from the newest save](docs/img/menus-tab.png)

Menus new since the last check are marked ★, and gone ones are listed at the end. Adding, removing or switching mods, plugins or the profile makes the list out of date; it checks again a few seconds later if the tab is in view, otherwise when you open it (about 10 s on a Step build), or press **Check now**.

### Hotkeys tab

A **Hotkeys** tab sits after the Menus tab: every hotkey in the build (`check_hotkeys`) and the keys that collide. **Conflicts** come first, each key with the mods that use it; then the mods' hotkeys and the game's own controls, with where each works (everywhere, in game, in menus, in photo mode). It reads the game's control map (or your in-game remap), MCM Helper menus and the settings of known SKSE plugins; hotkeys set in plain SkyUI menus live in the save, so they are read from your newest save and listed under **Guessed hotkeys**, together with settings in other SKSE plugins that look like a hotkey. A guess never counts as a conflict.

![The Hotkeys tab in MO2 on a Step SkyrimSE build: one conflict (Page Up, used by two mods), 34 mod hotkeys with the mod and where each works, 5 guessed hotkeys, 46 game controls, and the save that was read](docs/img/hotkeys-tab.png)

### Shaders tab

A **Shaders** tab sits after the Hotkeys tab: Community Shaders as it is before you start the game (`check_community_shaders`). **Problems** come first; then the core (`CommunityShaders.dll`, which mod gives it, how the last start went), every feature with its version, mod and status at the last start (and whether you switched it off in CS's menu), the **presets** with the ones chosen in your settings marked, **your settings** (`SettingsUser.json`: features off at boot and CS's general switches), per-weather settings by plugin, and the shader cache. It checks again a few seconds after the mod list changes. In a profile where Community Shaders is switched off, it just says so: the settings and presets other profiles share aren't checked there.

![The Shaders tab in MO2 on a Step SkyrimSE build: Community Shaders 2-0-1-0 from the AIO, 46 features, 4 presets with the chosen baseline in bold, your settings (Effects11 off at boot), per-weather settings for A Clear Map of Skyrim and a shader cache of 9370 files](docs/img/shaders-tab.png)

### Moth Priest theme

The plugin brings its own look for MO2: **Moth Priest**, slate green with parchment text and gold accents, like the Nexus page and the moth icon. MO2 starts with your usual style; choose the theme in **Settings → General → Style**. When MO2 starts, the plugin copies the theme into MO2's `stylesheets` folder (only `Moth Priest.qss` and its `Moth Priest` image folder; other themes are never touched) and updates it after a new version of the plugin. The pictures on this page show it.

## Tools

The tools, in nine groups: [Look at the build](#look-at-the-build) · [Files and conflicts](#files-and-conflicts) · [Health checks](#health-checks) · [Saves, crashes and logs](#saves-crashes-and-logs) · [Snapshots and backups](#snapshots-and-backups) · [Change the mod list](#change-the-mod-list) · [Run programs](#run-programs) · [Download and install mods](#download-and-install-mods) · [Creation Kit and Papyrus](#creation-kit-and-papyrus).

Read-only tools are marked `readOnlyHint` so clients can auto-approve them.

### Look at the build

What is installed, switched on and loaded.

| Tool | What it does |
|---|---|
| `get_status` | MO2/game versions, paths, profile, mod and plugin counts, files in Overwrite, running tools; a note when the game or MO2 version is one the plugin has never run on |
| `list_mods` | Left pane in priority order; filter by text, enabled, or one separator |
| `list_plugins` | Right pane with load order, flags (master/light/medium/no records) and providing mod |
| `get_mod` | Version, Nexus id, notes, plugins and (optionally) file list of one mod, and a link to every cell it edits on Modmapper when it has a Nexus id |
| `list_notifications` | MO2's notifications (the warning-triangle list) with details and whether MO2 offers a guided fix. Briefly opens and closes MO2's notifications window |
| `plugin_header` | Reads plugin files directly: flags, header version, masters, records and new records, and whether each could be a light (ESL) plugin as is, needs header 1.71, needs FormID compacting, or has too many records. Without names it checks every enabled full plugin and counts your full plugin slots. Reads only |
| `list_skse_plugins` | Every SKSE plugin DLL in your mods (enabled or not) and the game's Data folder: its mod, whether another copy wins, and whether it loaded in the last game start (read from `skse64.log`, with the plugin's name and version). Also `game_fit`: whether each DLL is built for your game version, from the DLL's own SKSE data (fits, needs Address Library, other game versions, needs newer SKSE, won't load) |

### Files and conflicts

Which mod wins a file or a record, and what a swap would change.

| Tool | What it does |
|---|---|
| `file_origins` | Which mod wins a file in the virtual Data folder, and which it overrides |
| `file_winner` | Every source of a file in the virtual Data folder - loose files, Overwrite, the game's Data folder, mod BSAs and the game's own archives - in the order the game uses, and which one wins. BSAs count by the load order of the plugin that loads them. Each losing copy says whether it holds exactly the winner's bytes (`same_as_winner`: that conflict changes nothing in game), BSA copies included. Accepts `*` globs. Reads only |
| `get_mod_conflicts` | Loose-file conflicts of one mod: which mods it overrides and which override it, with examples, and how many of those files are byte for byte the same in both mods (`identical`) |
| `check_large_refs` | Which plugins break Skyrim's large references, the cause of texture flicker between full models and their LOD and of objects vanishing at a distance. It follows DynDOLOD's rules: plugins that aren't masters overriding large references, large references made initially disabled (directly or through an enable parent), bases that aren't statics, references moved to another cell. Per plugin: how many, the worst cells (with Modmapper links), and a fix, including whether ESM-flagging the plugin is safe. Bethesda's own vanilla bugs and DynDOLOD's own plugins are counted apart. It also says whether the system is on in this profile and whether DynDOLOD's large reference bugs workarounds look active. Reads only |
| `cell_overlaps` | Which world cells two or more enabled plugins edit, busiest first: per cell the plugins and their mods, the references each adds or changes there, landscape and navmesh edits, and what it does to the cell record compared with the plugin before it: its own change, reverting an earlier change, keeping one, or only carrying a copy (a copy the same as its own masters', with nothing else in the cell, is named as an ITM by xEdit's rules; many are on purpose, so clean only what LOOT or the mod's author says). Links to the cell on [Modmapper](https://modmapper.com). Filters for plugins, worldspace and interiors. Reads only |
| `record_conflicts` | Record conflicts between enabled plugins, like xEdit's conflict losers: for every record two or more plugins override, which changes of earlier plugins the winning plugin doesn't keep, grouped by loser and winner, with the lost fields and example records. "Reverted" means the winner brings back the master's value, usually a missing patch. Filters for plugins, record types and plugins to leave out. Reads only |
| `build_patch` | Turns lost record changes into a patch you make yourself in xEdit. For records won by the plugins you name, every change an earlier plugin made that the winner reverted is taken back from the last such plugin (NPC face data only from the mod whose FaceGen the game uses). Writes a plan and one generic xEdit script (`Step - Apply Patch Plan`) into xEdit's `Edit Scripts` folder; never writes a plugin. Fields without a known xEdit path (some lists, models, effects, conditions; landscape, quests, perks, scenes, packages, cells, worlds and placed references) are skipped, with the whole record. With `verify`, checks the saved patch against the plan field by field and that it wins every record, and names only the MO2 steps still owed (save it where MO2 sees it, switch it on, move it below a plugin it should beat). Writes only into xEdit's `Edit Scripts` |
| `compare_mods` | Two installed mods side by side before you swap one for the other (an update installed under another name, or a mod that replaces another): new kinds of content first, files (also inside BSAs; files moved between loose and the mod's BSA are listed as repacked: their contents aren't compared, so they still count as reasons to rerun tools) and which other mods they win or lose against, plugins and records (renamed plugins, renumbered records, masters, ESL flag), patches in your list that depend on the old mod, SKSE DLLs and whether they fit your game, scripts, animations, signs that the swap needs a new game, and which tools to rerun (PGPatcher, xLODGen, TexGen, DynDOLOD, grass cache, Pandora). Reads only |

### Health checks

Each one reads the whole build as the game sees it and reports what looks wrong.

| Tool | What it does |
|---|---|
| `missing_assets` | Meshes and textures that plugin records ask for (models, texture sets, icons, head-part tri files, skeletons) and that no loose file or BSA provides. Only the version of each record that wins in game counts. Grouped by the plugin that wins the record, with FormIDs to look up in xEdit or in game. Missing paths that Bethesda's own plugins also ask for are only counted. Also checks the textures named inside the winning copy of each mesh those records use, grouped by the mod that ships the mesh (meshes from the game's own archives are skipped), with the shader type and what each slot is for. A missing file in a slot the vanilla shader of that type doesn't read is still counted, but marked `vanilla_reads: false` and counted apart, because Community Shaders (Extended Materials, True PBR) may read it. Reads only |
| `check_textures` | Reads the header of every texture the game sees (loose and in BSAs, only the first 148 bytes even in compressed archives) and reports per mod: count, file size and estimated video memory, largest first. Flags large uncompressed textures, missing mipmaps, sizes that are not a power of two and normal maps in a one- or two-channel format, with examples (generated LOD/terrain/facegen textures and the base game's archives are counted, not flagged); lists files that are not valid textures. Filters by mod or path. Reads only |
| `vanilla_assets` | Which of the base game's textures or meshes are still the game's own. For every texture (or mesh) in the base game's archives it looks at which copy the game uses: still the base game's (vanilla), or a mod's (replaced). The answer is per folder: files, vanilla, replaced, percent replaced, the mods that replace most, the sizes of the textures still vanilla (256 or less, 512, 1K, 2K, 4K+) and a few example files. Folders with the most vanilla files come first, so it shows the gaps in a texture or mesh list. `kind`: `textures` (default), `meshes` or `both`; `path`: a folder or a `*` glob; `depth`: folder levels per group. Each NPC's generated face, LOD and terrain files and the developers' test files are left out unless `include_generated`; Creation Club archives count only with `creation_club`. A copy from a Creation Club archive is Bethesda's too and counts as vanilla. Limits: only paths are compared, so a mod that adds new files and points records at them leaves the old file "vanilla", and a fixed copy (Unofficial Patch) counts as replaced. Reads only |
| `inspect_nif` | Look inside a mesh (.nif), loose or in a BSA: format (Skyrim SE, or LE that needs converting), block types, shape names, each shader with its type and main flags, and every texture it uses with the mod that provides it or "missing", what the slot is for under that shader type (on a face, slot 3 is the detail map and slot 6 the tint), and whether the vanilla shader reads it; markers for PBR, parallax and environment-map meshes. Can read another mod's copy instead of the winner. Reads only |
| `check_animations` | Checks every animation file (`.hkx`) the game sees, by the mod or archive that wins it: the format (SE; Oldrim/LE 32-bit files that crash SE; XML files the game can't load; tagfiles), and whether it replaces a base-game file, is new, or belongs to OAR or DAR. Lists OAR mod and submod folders without `config.json`, OAR configs that are not valid JSON and DAR folders without `_conditions.txt`. For Pandora's output: files of its last run that another mod now wins or that are gone, mod behavior files it replaces, and whether USSEP's behavior fixes are lost (USSEP patch not ticked). Filters by mod or path. Reads only |
| `check_interface` | Checks every interface file (`.swf`) the game sees, by the mod or archive that wins it: compression, SWF version, and whether it replaces a base-game file or is new. Flags menus made for ActionScript 3 (Skyrim can't run them) and SkyUI-based menus that another mod's copy, not built on SkyUI, now beats. Checks `interface/fontconfig.txt` (missing font libraries, mapped fonts no library defines) and translation files (not UTF-16 with a BOM, or provided by more than one mod). Filters by mod or path (menus only). Reads only |
| `check_scripts` | Checks Papyrus scripts in three parts. **Overrides:** a script more than one mod provides where the winning copy lacks properties, states or functions another mod's copy has (marked when plugin records still set a missing property). **Properties:** script properties the winning plugin records set that the winning script and its parents don't declare (the game logs "property not found"; DynDOLOD warns about them), and scripts records name that nothing provides. **Log:** errors and warnings in `Papyrus.0.log` by script and the mod that wins it (needs `bEnableLogging=1`). Base-game copies and Bethesda's own records are only counted unless `include_official`; scripts on quest aliases are not checked. Reads only |
| `check_archives` | Every BSA archive in your enabled mods and the game's Data folder: can it be read, is it an LE archive (version 104, which Skyrim SE can't use), does anything load it (an active plugin with the same name, `<name> - Textures.bsa` included, or the game INI), is its plugin disabled, and is the same archive name in two mods (the higher one wins). `deep` (with `mod`, one mod at a time) also unpacks every file to find damaged ones. Reads only |
| `moth_report` | The Moth Report (see above): a verdict (safe to play / play, but read this first / don't play yet), what needs you, what changed since the last report of this profile, and the build in one line. full=true adds The Full Moth Report (the slow checks). Reads only |
| `check_game_folder` | What lies in the game's own folder and its real Data folder besides the plain game, where MO2 doesn't look: files grouped by owner (SKSE, Creation Kit, CKPE, ENB, ReShade, Engine Fixes part 2, unknown) with the version inside each program file; attention for unknown program files, DLLs Windows loads into the game by their name (dxgi.dll, d3d11.dll, winhttp.dll …), .asi files, an SKSE that doesn't fit the game version, and plugins, SKSE DLLs or loose scripts in the real Data folder; and what was added, removed or changed since the last check (kept in a small file in your Moth Priest folder). Reads only |
| `check_outputs` | Whether generated output is out of date: for each Pandora, PGPatcher, xLODGen, TexGen, DynDOLOD, lodlite, PenguLOD and AnvilLOD output mod, when it was made, which enabled mods have relevant files newer than it, whether the profile's lists were saved since, masters its plugins need that are no longer enabled, DynDOLOD plugins switched off or used from an older output, and for Pandora which patches were ticked in the last run. It also checks how the LOD outputs fit together: two LOD systems enabled at once, or an output winning files over the output made from it, with the files they share. Reads only |
| `check_community_shaders` | Community Shaders: which mod provides `CommunityShaders.dll` (and other copies), every feature `.ini` with its version and winning mod, separate feature mods that override the version the core ships, each feature's status at the last game start and the warnings in `CommunityShaders.log`, the shader cache, your settings (`SettingsUser.json`: features off at boot, the chosen presets, CS's general switches), every installed preset (type, author, version, the CS version and features it needs) and the per-weather settings by plugin. A chosen preset that isn't installed, needs a feature that isn't installed or is switched off at boot, or was made for a newer CS is a problem. The same is in the Shaders tab. Reads only |
| `check_menus` | Every settings menu and how it keeps its settings: MCMs by their name in game (from the quest's `ModName`, the script's code and the translation files) with mod, plugin and quest; MCM Helper menus (saved to `MCM\Settings\<plugin>.ini` for every new character) with the values changed from the menu's defaults; plain SkyUI menus that can save and load a preset file themselves, and those that keep their values in the save only; menus that won't show because their plugin is off; overlay menus of SKSE plugins with their settings files; menus new or gone since the last check (kept in `<profile>\mo2mcp_menus.json`). The same list is in the Menus tab. Reads only, apart from that file |
| `check_hotkeys` | Every hotkey and where two collide: the game's keys (control map, or `ControlMap_Custom.txt` when remapped in game), MCM Helper menus' `keymap` options and `keybinds.json`, and known SKSE plugin settings (Community Shaders, Improved Camera, OAR, SSE Display Tweaks, Risa's All In One Menu, Crash Logger, Immersive Equipment Displays), all by key name with modifiers. Settings in other SKSE plugins' `.ini`, `.toml` and `.json` files that look like a hotkey (a name such as `iHotkey` or `ToggleKey` and a key code as value) are listed apart as guesses (`guessed_hotkeys`), with the known uses of the same key; a guess is never counted as a conflict. Guessed in the same way, from the newest save: the hotkeys plain SkyUI menus keep there (`save: false` skips the save). Conflicts: the same key from different files in overlapping contexts (global, game, menu, photo mode); F13-F24 never conflict. `game_controls` lists the game's keys too. The same list is in the Hotkeys tab. Reads only |

### Saves, crashes and logs

| Tool | What it does |
|---|---|
| `inspect_save` | Opens a Skyrim SE save (the newest, or one you name): player, level, location, save number and game date; the plugins the save needs that are missing now (unticked, in a switched-off mod, or not installed), and active plugins it didn't have; how its size is made up (Papyrus, change forms by type, form ID array and the other blocks); the SKSE co-save size; the 10 newest saves; and its Papyrus scripts: how many, the scripts with the most instances and the mod giving each, and orphaned scripts (in the save, no `.pex` any more). Reads only |
| `read_crash_log` | The newest Crash Logger crash log (or one you name): the exception, the probable call stack with each DLL mapped to its mod, the plugins and meshes/textures in the relevant objects mapped to their mods, a short ranked list of suspect mods, **known crash patterns** the log shows (strong or hint, with what to try and which tools help), and older crash logs to see whether a crash repeats. The patterns are in `crash_patterns.json` next to the plugin, so you can add your own. Reads only |
| `read_crash_dump` | The newest Windows crash dump (`.dmp`) of the game or the Creation Kit (or one you name), for crashes Crash Logger didn't log: the exception in plain words, the DLL and offset it crashed in, a stack scan of the crashing thread with each DLL mapped to its mod, and whether Crash Logger wrote a log at the same time. Reads only the parts it needs; other programs' dumps are ignored |
| `read_log` | Last lines of a log: MO2's own or usvfs, or a tool run through MO2 — DynDOLOD, TexGen, xLODGen and xEdit (last session only, found from the configured executables; for xEdit also what Quick Auto Clean removed, for DynDOLOD its summary topics and any `bugreport.txt`), the Creation Kit (`creationkit`, needs Creation Kit Platform Extended: versions, archives loaded, the Creation Kit's messages counted by kind, CKPE fixes missing for this Creation Kit version and CKPE's start-up errors; the log is locked while the Creation Kit runs, then CKPE's start-up log is shown), Pandora's `Engine.log`, LOOT, or any SKSE plugin's log. Filters: text, warnings and errors only |

### Snapshots and backups

| Tool | What it does |
|---|---|
| `snapshot` | Saves the build as it is now, as a known-good state: every mod (on/off, version, Nexus id, order), every plugin (on/off, flags, load order, file size and time) and the winning mod of every file in the virtual Data folder. Writes only its own file, `<profile>\mo2mcp_snapshots\<date> <name>.json.gz` (about 3 MB); old snapshots are kept until you delete them |
| `diff_since` | What changed since a snapshot: mods and plugins added, removed, switched on or off, updated, moved (relative order) or re-flagged; plugins changed on disk; files whose winning mod or content changed, grouped by mod; and generated outputs now out of date. Without a name it lists the snapshots. Reads only |
| `backups` | The profile backups made automatically before a tool changes the mod list, plugins or INIs: each dated folder holds `modlist.txt`, `plugins.txt`, `loadorder.txt`, `archives.txt` and the game INIs as they were (ready to upload to Load Order Library). `compare` shows what changed since one: mods and plugins switched on or off, added, removed or moved, and INI lines. Reads only |
| `share_load_order` | Uploads a profile backup (mod list, plugins, load order, game INIs) to [Load Order Library](https://loadorderlibrary.com): a new list, or `update` one of your own lists. Private by default. Refused when a file holds a personal path, an email address, your Windows username or your computer's name (a generic name such as User or PC isn't looked for). Publishes on a website, so the AI asks you first |

### Change the mod list

Every change is one you could have made by hand in MO2. Before most of them the profile's lists and INIs are backed up (see `backups`).

| Tool | What it does |
|---|---|
| `set_mods_enabled` / `set_mod_priority` | Enable/disable and move mods (`priority` or `after` another mod/separator); a move refreshes MO2 so file conflicts are right straight away. Switching off is refused if an active plugin would lose a master (`break_masters` overrides) |
| `set_plugins_enabled` / `set_plugin_priority` | Enable/disable and move plugins. Switching off is refused if an active plugin would lose a master (`break_masters` overrides) |
| `create_separator` / `rename_mod` | Add a separator (optionally placed), rename mods and separators |
| `create_mod_from_overwrite` | Move Overwrite (or some of its folders) into a new or existing mod; `dry_run` shows the plan first. Files are moved, never deleted, unless `replace_files` is set: then files already in the mod are replaced, and MO2 asks you first |
| `list_profiles` / `switch_profile` | List profiles; switch the active one exactly as MO2's profile box does (refused while MO2 is locked by a running program) |
| `refresh` | Refresh MO2 (F5) and wait until it has finished |
| `loot_sort` | Sort with your standalone LOOT (the LOOT executable configured in MO2, not MO2's built-in sort): runs it with LOOT's `--auto-sort` option, waits, refreshes and lists only the plugins that moved, plus LOOT's messages for your enabled plugins. `dry_run` shows LOOT's last messages and what its last sort moved without sorting |

### Run programs

| Tool | What it does |
|---|---|
| `list_executables` | Executables configured in MO2 |
| `run_executable` / `wait_for_run` / `list_runs` | Start a program from MO2's list of executables through the VFS, wait for it, refresh afterwards. Only programs in that list can be started, and MO2 asks you first |

### Download and install mods

Only what you approved in chat, and an install always needs your Yes in MO2.

| Tool | What it does |
|---|---|
| `nexus_files` | A Nexus mod's details and its files with the file IDs `download_mod` needs (main, update and optional first; old versions with `all`), plus which installed mods come from that Nexus page and their version and file IDs. Uses Nexus's public GraphQL API: no API key, no account |
| `check_updates` | Which enabled mods have newer files on Nexus: a newer file in the same file group as the installed one, an installed file its author has retired (old or archived), or one Nexus no longer lists. Uses Nexus's public GraphQL API (no API key, no account), 25 mods per request; answers are kept for a day. Information only |
| `download_mod` / `wait_for_download` | Download a Nexus file into MO2's downloads folder through MO2's own Nexus login (needs Nexus Premium), and wait for it. MO2 asks you first |
| `install_mod` | Install an archive — **only after the user confirms a Yes/No dialog in MO2**. Comes back as soon as MO2's FOMOD installer opens, with its first page |
| `fomod` | Read the FOMOD installer's current page, tick or untick options and press Next, Back, Install or Cancel — **only options the user approved in chat** |
| `wait_for_install` | Wait for an install started with `install_mod` to finish |

### Creation Kit and Papyrus

For making your own mods and patches.

| Tool | What it does |
|---|---|
| `ck_settings` | The Creation Kit's settings: the INI values it uses (`CreationKitCustom.ini` wins over `CreationKit.ini`, with the value it replaces) and the settings of Creation Kit Platform Extended with the comment that explains each. `find` searches setting names, `section` shows one section, `file` picks `ini` or `ckpe`. Reads only |
| `set_ck_setting` | Changes one Creation Kit setting. `file: ini` writes it to `CreationKitCustom.ini` (never to `CreationKit.ini`); `file: ckpe` changes an existing setting in `CreationKitPlatformExtended.toml` and keeps its comment. The file is copied to the profile's `mo2mcp_backups\creation kit` folder first; `dry_run` shows the old and new value only |
| `ck_changes` | What a Creation Kit session left behind. Lists the files written since the Creation Kit last started (or in the last `minutes`) in its output mod and in Overwrite, by kind: plugins, FaceGen meshes and tints, voice and lip files, compiled scripts, SEQ files. Each plugin among them is read against its masters: records it adds, records it changes with the fields that differ, records identical to the one they override (the Creation Kit copies records it merely touched; they can undo other mods' changes) and deleted records (a crash risk), with a verdict. Reads only |
| `check_seq` | SEQ files: a start-game-enabled quest's dialogue stays silent until a save and reload unless `seq\<plugin>.seq` names the quest. Lists plugins whose file is missing, lacks a quest with dialogue, or can't be read (loose files and BSAs both count). Most plugins with such quests need no file, because the quests have no dialogue (MCM menus, setup quests); `full` lists those too. Reads only |
| `make_seq` | Writes `seq\<plugin>.seq` for one plugin, as the Creation Kit's *File > Create SEQ File* does: every start-game-enabled quest the plugin adds or switches on. Into the plugin's own mod, or `mod`. An existing file is only replaced with `replace: true` and kept as `.seq.bak`; refused when no quest has dialogue unless `force: true`; `dry_run` shows what would be written |
| `check_facegen` | Dark-face check. An NPC's pre-built head (FaceGen mesh and tint) is made by the Creation Kit from one plugin's version of the NPC. For every NPC that needs a head: is the file there, and was it built from the look that wins in game? `head_mismatch`: other head parts, race or sex than the winning record (a dark face). `old_look`: only tints, morphs, hair colour or face texture differ (the game shows the head's older look). Grouped by where the head comes from, the plugin it was built for and the plugin that changed the look. Also NPCs without FaceGen and heads from mods with no plugin for the NPC. `plugins` limits it to the NPCs those plugins hold, e.g. to see which NPCs of a plugin just saved in the Creation Kit need Ctrl+F4. Reads only |
| `compile_papyrus` | Compiles Papyrus scripts of one of your own mods with the game's compiler (installed with the Creation Kit) and returns its errors by file, line and column. The sources are in the mod's `Source\Scripts` (or `Scripts\Source`); the `.pex` files go to its `Scripts` folder. Sources of other scripts are found in the enabled mods by priority, Overwrite and the game's Data folder, as in MO2's virtual folder, so the Creation Kit need not be open. `scripts` (names) or `all`; `all` leaves out files made by `decompile_papyrus`, which are only compiled when named (their `.pex` could override the original scripts). A mod installed from a download is refused unless `allow_downloaded: true`. The official compiler writes your Windows user name and computer name into every `.pex`; they are replaced with `anonymous` in the scripts it just compiled, and if the header's source line holds a folder path, it is cut to the file name, unless `anonymize: false` |
| `decompile_papyrus` | Script sources (`.psc`) for scripts that only exist compiled, e.g. `MCM_ConfigBase` or `SKI_ConfigBase`, so `compile_papyrus` can build against them. Uses [Papyrus Analyzer](https://www.nexusmods.com/skyrimspecialedition/mods/196862)'s decompiler, which you install yourself (a `Papyrus Analyzer` folder beside MO2's, or the plugin setting `papyrus_analyzer`). Finds each script loose or in a BSA, also decompiles what it builds on, writes into a mod of your own, and never replaces an existing source (`replace` only rewrites decompiled files in that mod) |
| `lint_papyrus` | Likely mistakes in one mod's script sources, found by Papyrus Analyzer's linter: a variable never read, `GoToState` with a state that doesn't exist, an event name one typo away from a real one, `RegisterForUpdate` that can pile up. Findings by script, line and lint. `pedantic` adds the optional checks. Decompiled files are left out unless asked for. Never fixes or changes a script |

## Install

Requirements: Windows, Mod Organizer 2 **2.5.x** (with its Python plugin support), an MCP client that can start a local (stdio) server. Tested with the Claude desktop app.

1. Close MO2. Download `Moth-Priest-<version>.zip` from [Releases](https://github.com/Wasarion/moth-priest/releases) or Nexus Mods and unpack it into `<MO2 install>\plugins`, so you get `<MO2 install>\plugins\mo2_mcp`. To update, unpack the new zip over the old folder. (From the source code: copy the repository's `mo2_mcp` folder there.)
2. Start MO2. **Moth Priest** is now in MO2's **Tools** menu (the puzzle-piece button), and its light is at the right end of the status bar. The plugin writes `connection.json` and `tools.json` next to itself (`connection.json` is removed again when MO2 closes).
3. Connect your AI app. In MO2: **Tools → Moth Priest → Connect**.
   - **Claude desktop app:** click **Connect the Claude app for me**. MO2 asks first, then adds Moth Priest to the app's list of tools. It changes nothing else in the app's settings and keeps a copy of them as they were. It finds the settings of the normal app and of the Microsoft Store version.
   - **Another AI app, or by hand:** the same page shows the exact lines for your PC, with a Copy button. They go into the app's list of MCP servers (for the Claude app: *Settings → Desktop app → Extensions*, in older versions *Settings → Developer → Edit Config*, inside `"mcpServers"`, with a comma between them and the entry before). They look like this:

   ```json
   "moth-priest": {
     "command": "powershell.exe",
     "args": ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
              "C:\\path\\to\\Mod Organizer\\plugins\\mo2_mcp\\bridge.ps1"]
   }
   ```
4. Quit the AI app completely (also from the system tray) and start it again. Moth Priest's tools then appear in it.

### Programs some tools use

The plugin itself needs nothing more. A few tools use a program you may already have; without it, only that tool says what is missing:

| Tool | Needs |
|---|---|
| `loot_sort` | standalone [LOOT](https://loot.github.io), set up as an executable in MO2 |
| `read_crash_log` | a crash log written by [Crash Logger](https://www.nexusmods.com/skyrimspecialedition/mods/59818) |
| `compile_papyrus` | the Papyrus compiler and the base game's script sources, both installed with the Creation Kit |
| `read_log` with `creationkit` | Creation Kit Platform Extended |
| `decompile_papyrus`, `lint_papyrus` | [Papyrus Analyzer](https://www.nexusmods.com/skyrimspecialedition/mods/196862) (see the `papyrus_analyzer` setting) |
| `download_mod` | Nexus Premium, logged in through MO2 |

### Settings (MO2 → Tools → Moth Priest → Settings)

The panel says each setting in plain words. The same settings are also listed, by the names below, under MO2 → Settings → Plugins → Moth Priest; only the Load Order Library token is not kept there.

| Setting | Default | |
|---|---|---|
| `port` | `52525` | Local port. Change it if something else uses it. |
| `extra_instructions` | *(empty)* | Text appended to the instructions the AI receives, e.g. "Follow the Step SkyrimSE 3.0 guide; personal mods go under My Additions." |
| `papyrus_analyzer` | *(empty)* | Full path of `papyrus_analyzer.exe` for `decompile_papyrus` and `lint_papyrus`. Empty: the plugin looks in a folder `Papyrus Analyzer` beside MO2's program folder. |
| Load Order Library token | *(none)* | Your [Load Order Library](https://loadorderlibrary.com) API token (create one under your profile → API on the site) for `share_load_order`. None: uploads are anonymous and expire. Set it in the panel only: it is kept in your Windows profile (`%LOCALAPPDATA%\Moth Priest`), not in MO2's settings, and the panel never shows a saved token again. The plugin never logs or returns it. A token typed into MO2's own `lol_token` setting is moved there when MO2 starts. |
| `read_only` | off | Only let the AI look. Every tool that changes, downloads or uploads something, or starts a program the AI names, is refused; reading tools and dry runs keep working. |
| `ask_before_downloads` | on | MO2 asks you before the AI downloads a file from Nexus. The question has a "don't ask again until MO2 restarts" tick box. |
| `launch_check` | on | Before you start the game, TexGen or DynDOLOD from MO2, check the build and ask only when something would spoil the run (see [Launch check](#launch-check)). |
| `ask_before_programs` | on | MO2 asks you before the AI starts a program from MO2's list, and shows the command. In the Moth Priest window this is the box **Let the Moth loose** (ticked = this setting off). "Don't ask again" covers that exact command until MO2 restarts. Off: programs start unasked with the arguments set in MO2; a start with arguments or a working folder chosen by the AI is still asked about. |

### Sharing on Load Order Library

`share_load_order` uploads one of the profile backups (see `backups`) to [Load Order Library](https://loadorderlibrary.com), so you can link your load order in a forum post. To own your lists (update them later, keep them permanently, delete them on the site), log in there, create an API token under your profile → API, and paste it into the panel (Tools → Moth Priest → Settings). Without a token, lists are anonymous: they can't be changed or deleted and expire after at most a week. The AI asks you before every upload.

## Safety

- Listens on `127.0.0.1` only; requests need the token, a local `Host` header and no browser `Origin` header. The token is new at every start of MO2 and lies in your own Windows profile, where other accounts on the PC can't read it (administrators can read everything). The port is taken for MO2 alone, and the bridge first makes the program on the port prove that it is the plugin, so another program that gets hold of the port can't pose as MO2 and is sent neither the token nor what the AI asked.
- **The plugin asks you in MO2, in a window the AI can't answer, before:** installing a mod, downloading from Nexus, uploading your load order, starting a program, replacing files that are already in a mod (`replace_files`), and compiling scripts into a mod you downloaded (`allow_downloaded`). No is the default in every one of these windows, you have five minutes to answer (after that the call fails and the window closes), and text that comes from the AI is shown as plain text with line breaks made visible, so it can't imitate a line of the question. While a question is open the status light is amber. With the `read_only` setting on, none of this can happen at all. A few reading tools still do small things in that mode: `lint_papyrus` runs Papyrus Analyzer on your sources, `nexus_files` and `check_updates` ask Nexus about mods, and `wait_for_run` refreshes MO2.
- `run_executable` and `loot_sort` start only programs from MO2's own list of executables. A path to any other program is refused, so text the AI has read on a mod page or in a log can never make it start one. If you want the AI to use a program, add it to MO2's executables first. Arguments decide what a program does, so a start with arguments chosen by the AI is always shown to you first.
- `install_mod` always shows a Yes/No dialog in MO2. It names the file, says whether it lies in MO2's downloads folder (a file from anywhere else is shown with its whole folder), and shows what the download's `.meta` says of Nexus. In a FOMOD installer, `fomod` only ticks options by name, and the AI is told to choose only what you approved in chat; every name is checked before anything is clicked. While an install is in progress, every other change is refused, and a FOMOD window you opened yourself can't be driven. Changes are refused while a program started with `run_executable` is still running.
- **Changes also wait for programs you start yourself.** While the game, the Creation Kit, xEdit, TexGen, DynDOLOD, xLODGen, LOOT, Synthesis, PGPatcher, Nemesis, Pandora or BodySlide is running (the plugin looks at the list of running processes), or another program you started from MO2, every change is refused and the answer names the program. This also covers the game when the AI started it: `skse64_loader.exe` quits at once, `SkyrimSE.exe` goes on. Still allowed, because they only add files of their own: `snapshot`, `download_mod`, `compile_papyrus`, `decompile_papyrus`, `make_seq` and `fomod`. `get_status` lists the open programs. The idea comes from MO2 ApI Bridge by Vhodnoylogin (MIT).
- A name that fits more than one thing is refused with the exact names to use: a mod and a separator with the same name (the separator is then `<name>_separator`, and `list_mods` says so), two MO2 programs whose titles differ only in case, more than one LOOT when `loot_sort` isn't told which, or a mesh `source` that has the file in more than one archive. An exact, full name always works.
- **Retry protection:** if the AI app sends the same change call again while the first one is still running (its own wait ran out, say), the second call waits for the first and gets its answer or error, marked `"repeat": true`. Nothing is done twice and no second question opens in MO2. A call made after the first has finished runs normally. When a change has already started in MO2 but runs past its time limit, the AI is told that it is still running and may still finish (not that nothing was done), and the same call is held back until it has really ended.
- **Files other programs are using.** When xEdit, the Creation Kit, Synthesis, BSArch or MO2 holds a file a check reads, or changes it during the read, the check says so in plain words ("another program has it open", "it changed on disk during the check") and what to do: run it again once that program is done. It never reports such a file as damaged, and the messages name only the file, never its folder (which can hold your Windows name). Plugins are read with a handle that lets another program move them aside and rename a new file in while a check runs (xEdit's way of saving), and they are never mapped into memory, which Windows would refuse to let anyone replace.
- Changes are also refused while a modal window is open in MO2: MO2 blocks your own input to the mod list then, but such a window still runs the plugin's queued calls, so without this check a change could slip in underneath (found 24 Nov). The error names the window. Reading tools keep working.
- `download_mod` uses MO2's own Nexus login (`IDownloadManager.startDownloadNexusFile`). The plugin never reads, stores or returns your Nexus API key. MO2 asks you before each download and shows the mod and the file as Nexus names them (with version and size), their numbers and the page's address (setting `ask_before_downloads`); the download only lands in MO2's downloads folder, and installing it still goes through `install_mod`'s question.
- `nexus_files` and `check_updates` send only Nexus mod IDs and the game to Nexus's public API, with no key or login, and are marked as reaching the internet. They never download anything. The Full Moth Report runs `check_updates` too, so it sends the Nexus mod IDs of your enabled mods.
- `share_load_order` is the only tool that uploads your files (`download_mod` only fetches from Nexus). MO2 asks you before every upload and shows the profile, the list's name, whether it is private or public, the files and how long the list is kept; this question can't be switched off. The tool sends only the backup's lists and INIs, it refuses files with personal paths, and your Load Order Library token is used only in the request's `Authorization` header.
- `connection.json` and `tools.json` are machine-specific and must never be committed (see `.gitignore`).
- A program that runs as you can read the token — the same trust boundary as MO2 itself. See [SECURITY.md](SECURITY.md).

## Development

```bash
pip install PyQt6 mobase-stubs pyright
pyright                                   # type check against the official mobase stubs
QT_QPA_PLATFORM=offscreen python tests/test_e2e.py   # end-to-end test against a fake MO2
```

Version numbers follow [semantic versioning](https://semver.org), MAJOR.MINOR.PATCH: PATCH for bug fixes only (1.1.**1**), MINOR for new features that break nothing (1.**2**.0), MAJOR when something stops working the way it did, such as a removed tool or setting (**2**.0.0). The version is `VERSION` in `mo2_mcp/plugin.py`; each release has its section in `CHANGELOG.md`, and its tag is `v` + the version.

Where the code is: `mo2_mcp/plugin.py` is the plugin MO2 loads, `mcp.py` the small server the AI talks to, and `tools.py` the list of all tools. The tools themselves are in `tools_*.py`, one file per group in the table above (`tools_checks.py`, `tools_install.py`, ...), with what they share in `tools_base.py`. The other files each read one kind of thing (`bsa.py` archives, `saves.py` saves, `records.py` plugin records, ...).

The test starts the real plugin and HTTP server against a fake organizer (`tests/mobase.py` is a tiny runtime stand-in for `mobase`) and exercises every tool over HTTP. Every fake MO2 object also notes calls the plugin makes to it from another thread than MO2's GUI thread; one check fails if there are any.

Every tool has also run against a live MO2 2.5.2 with Skyrim SE 1.7.104. `fomod` drove a 3-page FOMOD installer (AI Overhaul) live on 24 Nov 2026. The status light and the tab that lists the tool calls (then called "Claude", now "Moth Priest") were checked in the real MO2 window the same day (grey, blue while a call ran, a refused call in red). `compare_mods` compared Vanilla Script (micro)Optimizations with Ultimate Optimized Scripts Compilation on the live build (about 600 mods) in 5 s, and `list_skse_plugins`' game check matched what SKSE loaded (every DLL that loaded fits 1.7.104). `check_archives` checked all 183 archives (33 GB) of the build in about a second.

What ran live, and what did not yet:

- The Creation Kit tools ran on 25 Nov 2026; `make_seq` and `set_ck_setting` as dry runs only.
- `nexus_files` (25 Nov) and `read_crash_dump` (26 Nov, on a real 172 MB dump) ran live.
- `check_menus` found 32 MCMs and 5 other menus in about 10 s, every name as shown in game, and reads the values of the plain SkyUI menus from the newest save (27 Nov). The Menus and Hotkeys tabs run in the real MO2 window; `check_hotkeys` found 2 real conflicts.
- The known crash patterns in `read_crash_log` matched a real crash log (27 Nov).
- `compile_papyrus` (with the name replacing), `decompile_papyrus` and `lint_papyrus` ran on 27 Nov with Papyrus Analyzer 0.6.0.
- `check_game_folder` ran live on 29 Nov: nothing needed attention (SKSE fits 1.7.104, CKPE's `winhttp.dll` was recognised, only Creation Kit material in the real Data folder).
- The Moth Report ran live from 29 Nov: the quick report was green, and the Full Moth Report found three LOD and patcher outputs out of date. Its Nexus update check (`check_updates`), the plugin slots and the newest-save check ran live on 1 Dec.
- The Shaders tab and the Community Shaders line in the Moth Report ran live on 5 Dec: 46 features, 4 presets with the chosen baseline marked and 0 problems on the Step build; in a profile with Community Shaders switched off, the tab just says so.
- Not yet: the log part of `check_scripts` is only tested on a made-up log, because Papyrus logging is off on the test build.

## Limits

- Only tested with Skyrim Special Edition and MO2 2.5.2. Other games MO2 manages may work but are untested.
- Only tested with the Claude desktop app. Other AI apps that can start a local MCP server should work, but haven't been tried.
- `switch_profile` and `list_notifications` work through MO2's own window (MO2's plugin interface has no way to do them), so they depend on MO2's window layout and may need updating for a future MO2 version.

## Credits

The NIF layouts in `nif.py` follow niftools' [nif.xml](https://github.com/niftools/nifxml) (BSD licence); no code was copied. What each texture slot is for, by shader type, follows nif.xml and the lighting material classes in [CommonLibSSE-NG](https://github.com/CharmedBaryon/CommonLibSSE-NG) (MIT); the idea of naming slots by shader type comes from [houseCARL](https://www.nexusmods.com/skyrimspecialedition/mods/181738) by Avick3110. No code was copied from either.

The large-reference rules in `check_large_refs` follow DynDOLOD's documentation by sheson ([Large References](https://dyndolod.info/Help/Large-References)); the layout of the large-reference lists is xEdit's.

The LOD checks in `check_outputs` (two LOD systems at once, lodlite's output) and the idea of a large-reference check outside the LOD generator were inspired by [lodlite (EasyLod)](https://github.com/YoucefNabil/lodlite) by Mentally0Unstable. No code was copied.

Cell overlaps (`cell_overlaps`) and its map links come from [Modmapper](https://modmapper.com) by Tyler Hallada ([modmapper-web](https://github.com/thallada/modmapper-web)), a map of every cell edit of every Skyrim SE mod on Nexus. No code was copied: Moth Priest reads the plugins itself and only links to the site.

`create_separator`, `rename_mod`, `get_mod_conflicts`, `read_log` and waiting for MO2's refresh follow the approach of [MCP - MO2](https://www.nexusmods.com/site/mods/2549) by Antiarc123 (GPL-3.0-or-later), a larger MO2 MCP plugin worth a look.

`decompile_papyrus` and `lint_papyrus` run [Papyrus Analyzer](https://github.com/SARDONYX-sard/papyrus_analyzer) by SARDONYX (MIT / Apache-2.0), installed separately; none of its code is in this repo.

Listing the hotkeys of SKSE plugins by the names of their settings (`check_hotkeys`, `guessed_hotkeys`) follows the idea of [MO2 Hotkey Manager](https://www.nexusmods.com/skyrimspecialedition/mods/200842) by MissLafka; no code was copied.

Marking conflicting copies that are byte for byte the same (`file_winner`, `get_mod_conflicts`) and saying in plain words when another program holds or changes a file a check reads are ideas from [houseCARL](https://www.nexusmods.com/skyrimspecialedition/mods/181738) by Avick3110; no code was copied.

The idea of `vanilla_assets` comes from [Skyrim Vanilla Asset Auditor](https://www.nexusmods.com/skyrimspecialedition/mods/200758) by BaHTsIzBEdEvi; no code was copied.

Replacing the user and computer names in compiled scripts (`compile_papyrus`) follows the idea of [AFKPexAnon](https://github.com/namralkeeg/AFKPexAnon) by Larry Lopez (MIT); no code was copied.

The ideas of checking for updates on Nexus (`check_updates`) and of retry protection come from MO2 ApI Bridge by Vhodnoylogin (MIT); no code was copied.

The ideas of reading Windows crash dumps (`read_crash_dump`), of showing the plugin slots in the Moth Report and of checking the newest save against the load order come from [SkyLink AI](https://github.com/jarvann/SkryimMCM) by Jarvann (MIT). `dumps.py` is written from Microsoft's published minidump format; no code was copied.

The known crash patterns (`crash_patterns.json`) take many of their signs and much of their advice from [Phostwood's Skyrim Crash Log Analyzer](https://github.com/Phostwood/crash-analyzer) (GPL-3.0). Its game-version-specific offsets are left out; the matching code and the wording are ours.

The Moth Priest theme is [VS15 Dark](https://github.com/nikolay-borzov/modorganizer-themes) 2.5.0 by chintsu_kun, holt59 and the MO2 Team (GPL-3.0), recoloured by `tools/build_theme.py`.

The two pictures at the top (the priestess and the moth icon) were made with the image model Nano Banana 2, through Artlist.
The idea of looking at the running processes before a change, since the game outlives the SKSE loader that started it, comes from [MO2 ApI Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge) by Vhodnoylogin (MIT). No code was copied.

Refusing to switch off a master that another active plugin needs is also an idea from MO2 ApI Bridge (MIT). No code was copied.

## License

[GPL-3.0-or-later](LICENSE). Mod Organizer 2 is GPL-3 as well.

Written with AI assistance (Claude), reviewed and tested by the author.
