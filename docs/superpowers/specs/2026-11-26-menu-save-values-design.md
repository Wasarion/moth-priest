# Menu values from the save (design)

## Why

Idea 2 of 3 (Mercury71, 26 Nov: "do 1-3"): a settings sheet for a new character. 23 of the build's 32 MCMs keep
their values in the save only; the Menus tab should list, under each, the values to set again.

## Approaches considered

1. **Read the running game through DevBench** (call each menu script's functions): needs the game running with
   a save loaded, and Papyrus has no generic way to list a script's variables.
2. **Read the save file (chosen)**: the Papyrus block holds every script instance's variables by name (from
   the script definitions in the save). Works offline, from MO2, for any menu, in seconds.

## How

- `saves.script_data`: steps past the references, array and active-script tables, then reads each instance's
  state and variables. Checked on a real save: 56,980 instances, every data record matched an instance.
- Starting values: the `.pex` variable table's initial values (pex now keeps them), the type's default when a
  variable has none, and the values the quest's VMAD sets on properties (`::Name_var`).
- `menus.saved_changes`: values that differ from the starting values, leaving out SkyUI's base variables,
  option IDs, objects and arrays.

## Real-build result (newest save, 26 Nov)

About 12 s with the rest of check_menus. E.g. TK Dodge: Carry off, ForwardRoll 2, InputMethod 2, StaminaCost 2
(starts 10), dodge key 56 (Left Alt); Lanterns of Skyrim: road lanterns off; Farmhouse Chimneys: 5 patches on.
The first run was noisy ("default None" for variables without an initial value, iHUD/GIST option IDs); fixed.

## Not done

Values in global variables (menus whose properties point to `GlobalVariable` forms, e.g. Simple Drop Lit
Torches): needs the save's Global Variables block and the form ID array. TK Dodge's key from the save could feed
check_hotkeys: a later PR.
