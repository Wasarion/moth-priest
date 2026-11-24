# Refuse names that fit more than one thing — design (short)

**Why:** an idea from MO2 Agent Control 1.1.0 on Wasarion's to-do list. A tool must never silently
pick one of two things a name could mean: it could enable, move or run the wrong one.

**Rule (everywhere):** an exact, full name always picks exactly one thing. A looser name (other
upper/lower case) that fits exactly one thing still works. A name that fits more than one is refused,
nothing is changed, and the error lists the exact names to use.

**The four spots (found 24 Nov; the live build has none of these clashes today):**
1. Mods vs separators (`_mod_name`, used by 14 tool spots): "Fixes" is the mod, "Fixes_separator"
   the separator (MO2's own name). A case-different name that fits both is refused.
   `list_mods` shows a separator whose name a mod also has as `== Fixes == (use 'Fixes_separator')`.
2. `loot_sort` without `executable` and more than one LOOT.exe executable: refused, titles listed.
3. `run_executable` / `loot_sort` titles that differ only in case: exact title wins; otherwise refused.
4. `inspect_nif` `source`: an archive's file name picks that BSA; a mod name picks its loose file
   (what wins in MO2) when there is one; a mod with only several BSAs holding the file is refused,
   archive names listed.

**Approaches:** fixing each lookup in place (picked) vs one shared matcher for all lookups — the
lookups differ (mods/separators, executables, VFS sources), so a shared helper would mostly be
special cases. Mods and executables share `_pick(name, candidates, what) -> str`.

**Non-goals:** plugins, profiles, logs and crash logs (names unique on Windows' case-insensitive
file system); backups and FOMOD options (already refuse).

**Version:** 0.30.1, still 47 tools. README Safety line, CHANGELOG.
