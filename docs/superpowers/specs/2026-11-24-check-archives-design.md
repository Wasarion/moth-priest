# check_archives — design (short)

**Why:** Wasarion wants to know that every BSA in the build is intact and actually loaded (idea 2 from Spooky's
AutoMod Toolkit's `archive validate`, MIT; no code taken). A broken or LE archive is a classic cause of crashes and
missing assets; a BSA no plugin loads silently does nothing.

**Approved 24 Nov (one sensible way):** a new read-only tool `check_archives` (v0.32.0, 49 tools).
- Archives: every `.bsa` in the root of enabled mods and the game's Data folder; `include_disabled` adds disabled mods;
  `mod` checks one mod only.
- Quick check (default): header and index readable, every file's data inside the archive, version 104 (LE) flagged
  as not working in SE.
- Deep check (`deep: true`): also unpacks every file and checks the unpacked size; slow, best per mod.
- Loading: which active plugin (`<stem>.esp/esm/esl` loads `<stem>.bsa` and `<stem> - Textures.bsa`) or the game
  INI's archive list loads each archive; archives nothing loads; archives whose plugin exists but is disabled; the
  same archive file name in two places, and which copy wins (the higher mod, as MO2 shows it).
- Answer: counts, then problems (archive, mod, reason); `full: true` lists every archive with file count and size.
- Reuses `bsa.py` and `vfs.game_archives`; the comparison of names uses `vfs`'s loading rule. No personal paths.
