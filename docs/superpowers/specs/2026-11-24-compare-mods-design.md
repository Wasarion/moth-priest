# compare_mods and the SKSE game-version check — design

## Intent and why

Wasarion tests mods for the Step Guide 3.0 build. When a mod he uses gets an update, or a newer mod could replace an
older one (VSO and its successor, 24 Nov), he wants to know **before swapping it in**:

1. is it still compatible with his list — including with his installed SKSE and game version;
2. does it need a new game (save safety);
3. does he have to rerun anything from the LOD section (xLODGen, TexGen, DynDOLOD, grass cache), Pandora, or PGPatcher;
4. what new kinds of content it brings ("whole new elements": an SKSE DLL, animations, an MCM…).

The tool gathers the facts; Claude adds what only research can tell (the author's changelog, the Step forum) and
gives the verdict. The idea came from Spooky's AutoMod Toolkit (`archive diff`, MIT; no code taken).

## Goals

- New read-only tool **`compare_mods(old, new)`**: one report comparing two **installed** mods (enabled or not).
  Works for two versions of one mod and for two different mods doing the same job (same algorithm, see Records).
- The SKSE game-version check is also added to the existing **`list_skse_plugins`**, for every DLL in the list.

## Non-goals

- Reading downloaded archives: .7z/.rar can't be read with the standard library and MO2 offers no extraction to plugins
  outside an install. The new version is installed under another name first (e.g. "VSO (new)", disabled).
- Any change to MO2, files or plugins. Fetching the Nexus changelog (Claude does that with its own tools).
- A yes/no verdict on save safety or compatibility. The tool lists facts and warning signs with reasons.

## Anti-goals

- Never says "safe for an existing save" or "compatible" as a certainty.
- Never slows MO2: the reading runs on a worker thread; only mobase lookups (mod paths, load order, enabled state)
  go to MO2's thread through `invoke`. `writes=False`, so it works while a program runs or a window is open.
- No personal paths in the answer: paths are relative to each mod folder.

## Approaches (Wasarion picked A)

- **A. One tool, one report** + the SKSE check in `list_skse_plugins` too. Picked: answers the questions in one go,
  before anything is replaced.
- B. `snapshot` → install the update over the old one → `diff_since`. Sees only file winners, not records, scripts or
  DLL details, and only after replacing.
- C. Several smaller tools (files, records, …): more calls for the same answer.

## Inputs

- `old`, `new`: mod names, resolved like every other tool (`_mod_name`, exact name or the one case-insensitive fit).
- `limit` (default 20): items shown per list; counts are always complete. `full: true` shows every item.

## The report (sections in this order)

1. **`content`** — the kinds of content each side has, in MO2's Content-column categories (plugin, bsa, mesh,
   texture, script, skse, interface, sound, music, menu (MCM), inifile, facegen, animation, string) plus
   `new_kinds` / `gone_kinds`. Something the new side brings that the old didn't comes first in the answer.
2. **`files`** — loose files and the files inside each side's BSAs, by path relative to Data: added, removed,
   changed. Loose files: changed when size differs, or same size and different content (hashed). BSA entries: by
   stored size only (said in a note). Also **`conflicts`**: for added/changed paths, the other enabled mods that
   provide the same path and whether the new mod would win or lose them **at the old mod's place in the left pane**.
3. **`plugins`** — per plugin file: added/removed; header changes (masters added/removed, ESM/ESL flags, form
   version); record counts. **Records**:
   - Overrides of master records are matched by their master-resolved FormID (the same key `records.Scanner` uses),
     so two different mods editing the same vanilla/USSEP records match too.
   - Records the plugin adds itself (owned by the plugin) are matched by EditorID; the report says when it did that.
   - Per record type: added, removed, changed counts and the first items (EditorID, FormID).
   - **Record conflicts**: new or changed records that other enabled plugins also override, and who wins at the old
     plugin's load-order place (like `record_conflicts`).
4. **`skse`** — DLLs added/removed/changed (file version), and for every DLL on the new side the **game-version
   fit** (see below).
5. **`scripts`** — compiled scripts (.pex, loose and in BSAs): added, removed, changed; for changed ones the
   properties and states added or removed (from the PEX reader).
6. **`animations`** — .hkx added/removed/changed (behaviour vs animation, from the HKX header), OAR/DAR folders
   added/removed, Nemesis/Pandora patch folders added/removed.
7. **`new_game_signs`** — warning signs, each with its reason and examples:
   records the old side added itself that the new side lacks; own records whose EditorID now has a different FormID
   (renumbered, e.g. compacted for ESL); masters removed; scripts removed; script properties or states removed;
   quest records added, removed or changed. Plus **`newest_save`**: how many of the old side's scripts the newest
   save of the active profile uses (from the `inspect_save` reader), or why it couldn't tell.
8. **`reruns`** — per Step tool, rerun yes/no with the reason and the first files/records:
   PGPatcher, xLODGen (terrain), TexGen, DynDOLOD, grass cache (GRAS records, grass/landscape files), Pandora
   (behaviour .hkx, OAR/DAR, Nemesis/Pandora patches, FNIS lists). Uses the same rules as `check_outputs`
   (`outputs.relevant`, `LOD_GROUPS`).
9. **`note`** — what the tool can't know: the author's own notes; Claude should read the mod's changelog / Step
   forum before deciding.

## SKSE game-version fit (both tools)

For a DLL, read its PE export table:
- **`SKSEPlugin_Version`** (CommonLibSSE / SKSE 2.x plugin version data): data version, plugin version, name,
  author; the version-independence flags (Address Library, signature scanning, struct layout); the list of
  compatible runtime versions; the minimum SKSE version. Verdict:
  - `fits` — the game version is listed, or the plugin is version-independent through Address Library and the
    matching Address Library file for the game version is in the virtual Data folder;
  - `needs Address Library` — version-independent through Address Library but the file for this game version is
    missing;
  - `other game versions` — only other runtimes listed (shows them);
  - `needs newer SKSE` — the minimum SKSE version is above the installed one (from skse64.log / the loader).
- Only **`SKSEPlugin_Query`** (older plugins): `unknown (old-style plugin)`; `list_skse_plugins` already shows
  whether skse64.log reports it loaded.
- No SKSE export at all: `not an SKSE plugin` (helpers like msdia140.dll).

The game version comes from `get_status`'s source (the managed game); the SKSE version from skse64.log.

## Decisions after the builder check (Claude's calls, for Wasarion to check)

1. **Sides, not plugin pairs.** All plugins of one mod form its side. Overrides of master records are matched by
   master-resolved FormID across the side; records a side adds itself are matched by EditorID across the side.
   Plugin files are listed as kept / added / removed (a single old and a single new plugin with different names
   count as a rename). When fields are compared, a reference to one of the side's own records counts as the same
   when the target records have the same EditorID, so a renamed plugin doesn't make every field "changed".
2. **Dependents (new section `dependents`).** Enabled plugins that have one of the old side's plugins as a master
   (patches, add-ons): whether their masters still exist on the new side, and how many of their overrides point at
   the old side's own records the new side lacks or renumbered. Each such case is also a compatibility problem and,
   for renumbering, a new-game sign.
3. **Simulating the swap.** The old mod is left out of "other mods"; the new mod takes the old one's place: its
   left-pane priority, and for a plugin with the same name the old plugin's load-order place. New plugins with no
   counterpart are assumed to load last (the answer says LOOT would place them). A disabled old mod still has its
   left-pane priority; its plugins have no load-order place, so they are treated as loading last, and the answer
   says so. Files inside BSAs win or lose by the load order of the plugin that loads the BSA, after loose files.
4. **SKSE verdicts by game version.** On 1.6.629 and later (the user's 1.7.104) a DLL with only `SKSEPlugin_Query`
   gets `won't load on this game version` (SKSE logs "no version data" and skips it). On older runtimes it is
   `unknown (old-style plugin)`. The Address Library file is `versionlib-<version>.bin` from 1.6 on and
   `version-<version>.bin` before. When several problems apply, all are listed.
5. **Content kinds** use the plugin's own file rules mirroring MO2's Content-column categories, and **count files
   inside BSAs too**, so packing loose files into a BSA doesn't show up as content gone. "menu" means an MCM of either
   kind: MCM Helper config files, or a script whose parent is `SKI_ConfigBase` (SkyUI).
6. **Rerun rules.** Added, changed **and removed** files and records count. A file counts only if the new side would
   win it at the old mod's place (another mod winning it means the game never sees the change). For LOD tools,
   plugins count by the record types that actually changed (not the whole plugin), so a quest-only update doesn't
   ask for DynDOLOD. Grass cache: changed GRAS, LTEX or LAND records, or grass models/textures.
7. **Record conflicts** show who wins each new or changed record at the old plugin's place, with counts — not
   field-level losses. Claude can run `record_conflicts` on the new plugin afterwards for detail.
8. **A "changed" DLL** is a different file content (hash); the report also shows the `SKSEPlugin_Version` plugin
   version, and the Windows file version where available.
9. `list_skse_plugins` keeps its MO2-thread part to the mobase lookups; reading DLLs moves to the worker thread.
   Hashing reads files in chunks; the tool's timeout is 900 s like the other big checks.

## Constraints

- Standard library + mobase + PyQt6 only; f-string logging; no personal data in the repo or the answer.
- Reuse the existing readers (`bsa`, `records`, `pex`, `animations`, `outputs`, `skse`, `saves`, `vfs`); new code only
  where none exists (PE export reading; the comparison).
- A damaged plugin, BSA, PEX or DLL never stops the report: it is listed under `unreadable` with the reason.
- New tool needs e2e tests with fixtures: two mod folders with plugins, a BSA, PEX files, an HKX, and a fake SKSE
  DLL with a `SKSEPlugin_Version` export (a minimal PE built in `tests/fixtures.py`).
- Version 0.31.0, 48 tools. README tool table and status line, CHANGELOG.

## Left to the builder

The exact JSON field names inside each section, how hashing is chunked, the order of items within lists (stable,
alphabetical is fine), and how the fake PE is built.
