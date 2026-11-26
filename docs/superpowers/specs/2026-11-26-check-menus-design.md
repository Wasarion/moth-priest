# check_menus and the Menus tab (design)

## Why

Mercury71 sets up the same MCM menus again for every new character. Some menus remember their settings
(MCM Helper), some can save and load a preset, most keep their values in the save only. He wants to see,
whenever mods are added or removed, every menu in the build, its type and its mod, and later its settings,
both for mod-list work and for playing. He asked to build it straight away ("start building and be creative").

## Goals

- One list of every settings menu: MCMs by their name in game, plus the overlay menus of SKSE plugins.
- For each: how it keeps its settings, the mod and plugin, and (MCM Helper) the values changed from defaults.
- Menus that won't show (plugin switched off) stand out.
- What is new or gone since the last check.
- A window inside MO2 that keeps itself current as mods change, and the same data as a tool for Claude.

## Non-goals (this PR)

- Values of plain SkyUI menus: they live in the save (Papyrus instance data) or the running game. A later PR
  can read them from a save or through DevBench.
- Writing or applying settings.
- Detecting every possible ImGui/overlay menu: only plugins known to have one (list in `menus.OVERLAYS`).

## Approaches considered

1. **Read scripts by name** (`*mcm*.pex`): fast, but misses menus with other names and can't give the name in
   game or the plugin. Rejected.
2. **Read every script's parent chain**: finds all menu scripts, but not whether a quest uses them, nor names.
3. **Start from quests (chosen)**: every MCM is a quest with a script extending `SKI_ConfigBase`. Read the QUST
   records of every plugin (VMAD), follow each attached script's parents. Gives quest, plugin, `ModName`, and
   only reads the scripts that matter. MCM Helper config folders without a quest are added afterwards.

## How

- `menus.py` (no MO2): parent chain (`base_of`), save/load hint from the string table (`saving`), INI and
  translation readers, MCM Helper labels and changed values, overlay settings files, the last-check record.
- `pex.py`: keeps the string table and `Property = "text"` assignments (propset, or assign to `::Property_var`).
- `tools.check_menus`: VFS index; QUST records of active plugins (winning version) and of switched-off plugins
  (own records, scripts from their own BSA); names: code first (it runs in `OnConfigInit`, after the
  properties are set), then the quest's `ModName`, translated through the mod's file, then all files.
  MCM Helper folders are named after the plugin.
- `menusui.MenusUi`: a dock tab next to the Claude tab; MO2's change signals mark it stale; it checks on a
  worker thread when in view (3 s after the last change) and draws on the GUI thread.

## Checked against a real build (26 Nov 2026, read-only spike on the PC)

32 MCMs and 5 overlay menus in 9 s; every name matched the in-game MCM list; MCM Helper's changed values
(e.g. Compass Navigation Overhaul's scales) came out with their labels. Two bugs found that way and fixed:
MCM Helper folders are named after the plugin, not `ModName`; names set through `::ModName_var`.
