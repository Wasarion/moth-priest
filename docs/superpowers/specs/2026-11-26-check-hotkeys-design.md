# check_hotkeys and the Hotkeys tab (design)

## Why

Mercury71 asked for a hotkey conflict check (26 Nov, after the Menus tab), to see every key mods bind and where two
collide, and to back his Keybinds notes with real data.

## Goals and non-goals

- Every hotkey we can read reliably, by key name, with the mod, what it does and where it works.
- Conflicts: the same key and modifiers from different files whose contexts overlap.
- Not in scope: hotkeys of plain SkyUI menus (they live in the save; a later PR can read them in game through
  DevBench), gamepad buttons, SKSE plugins not in the known list.

## Approaches considered

1. **Search every settings file for "key"-like names**: tried on the real build. Far too noisy (Completionist's
   key items, Character Sheet's "key" fields, theme colours), and the code system (DirectInput or Windows) can't be told.
2. **Known places only (chosen)**: the game's control map, MCM Helper's `keymap` options (MCM Helper marks them),
   its `keybinds.json`, and a short table of SKSE plugins whose settings and code systems were checked on the real
   build (comments in the INIs; CS defaults match its documented End key).

## How

- `hotkeys.py` (no MO2): DIK and VK name tables, readers for each source, `conflicts`.
- `tools.check_hotkeys`: shares `menus.Files` (winning file bytes, holding mod, translations) with check_menus.
- `menusui.CheckTab`: the Menus tab's machinery as a base class; `HotkeysUi` draws conflicts, mod hotkeys and
  game controls.

## Checked against the real build (26 Nov, read-only spike on the PC)

4.5 s; 29 mod hotkeys, 46 game keys, 2 conflicts: Page Up (Risa's launcher and Community Shaders' previous
shader block) and Print Screen (the game's screenshot and Community Shaders'). The first run also flagged SkyUI's
own keys against each other and listed gamepad buttons; both fixed (keys from one file never conflict; gamepad
codes left out).
