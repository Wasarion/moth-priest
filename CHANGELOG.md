# Changelog

## 1.3.0

- **No more silently lost masters.** `set_mods_enabled` and `set_plugins_enabled` now refuse to switch something off when an active plugin would lose a master (the game crashes on that), and name the plugins. A file another enabled mod, Overwrite or the game also has does not count as lost. `break_masters` does it anyway. Masters that were missing already do not block anything.
- **Changes wait for programs you start yourself.** Before, only a program started with `run_executable` held back changes. Now the game, the Creation Kit, xEdit, the LOD tools, LOOT and the like do too, whoever started them, as does any program you start from MO2 while it runs. That also closes a gap: after the AI started the game, the SKSE loader quit and changes were allowed while the game ran. `snapshot`, `download_mod`, `compile_papyrus`, `decompile_papyrus`, `make_seq` and `fomod` still work. `get_status` lists what is open. Idea from MO2 ApI Bridge by Vhodnoylogin (MIT).
- **Fixed: switching a plugin on or off was not saved.** `set_plugins_enabled` changed the box in MO2 but `plugins.txt` stayed as it was, so the game started with the old choice and the next refresh put the box back (seen live on 27 Dec, MO2 2.5.2: its `setState` for plugins does not save). The tool now makes MO2 save, waits until the file says the same, and reports `not_saved` when it does not.
- **The launch check.** When you start the game, TexGen or DynDOLOD from MO2, Moth Priest looks over the build first and asks "Start … anyway?" only when something would spoil the run. Before the game: the Moth Report's red items (a missing master, too many plugins, a newest save that needs plugins that aren't on, SKSE that doesn't fit, a program from MO2 still running). Before TexGen: an earlier TexGen output that is still on. Before DynDOLOD: an out-of-date TexGen output and LOD outputs that don't fit together. Nothing is shown when all is well; a slower check shows a small window with Skip; an error or a check past its time lets the program start. "Don't check again" skips that program until MO2 restarts. Programs the AI starts with `run_executable` are not checked. New setting `launch_check` (on), also a box in the Settings page. Nothing is written. Idea from lodlite by Mentally0Unstable, which checks its setup before each game start; no code was taken (topic t46, part 2).
- **Empty folders are no TexGen output.** `check_outputs` took a mod for TexGen output when it only had an empty `textures/terrain` or `textures/lod` folder, which the Creation Kit leaves behind (seen on the PC: `ck_output`, with the CK's scripts and dialogue views, was called an out-of-date TexGen output). Those folders now count only when they hold files.
- **Small fixes from the code reviews.**
  - `share_load_order` no longer looks for a generic Windows username or computer name (such as User, PC or Gaming): with such a name every upload was refused.
  - Two backups made in the same second by two calls no longer make the second one fail: it takes the next name, "(2)".
  - The list of recent tool calls (the status light) shows an empty value in a result as "none" instead of `{…}`.
  - New mods and separators can't be named CON, NUL, COM1, LPT1 and the other names Windows keeps for devices; MO2 would have failed on them.
  - An empty JSON-RPC batch gets an "Invalid request" error, as the JSON-RPC rules ask.
  - `compare_mods`:
    - files that moved between loose and the mod's own BSA are listed as `repacked` instead of all showing as changed (their contents aren't compared, so they still count as reasons to rerun tools);
    - a removed file counts as a rerun reason only where the old mod's copy won (a higher mod's copy, or any loose copy over the old mod's BSA, means nothing changes in game);
    - only DLLs right in SKSE/Plugins count as SKSE plugins;
    - placed objects ask for a DynDOLOD rerun only when one in a worldspace changed, not in interiors.
  - `decompile_papyrus` indexes only the Scripts folder instead of the whole virtual Data folder (it took about 3 s per call).
  - `lint_papyrus` with several hundred named scripts runs the linter more than once instead of refusing a command line that is too long.
  - The tests stand in for the backup code's own file calls instead of patching Python's for the whole process.
- **New tool `cell_overlaps`: which world cells two or more mods edit.** It reads the enabled plugins and lists every cell that two or more of them carry, busiest first: for each plugin its mod, the placed references it adds or changes there, whether it changes the landscape or the navmesh, and whether it changes the cell record itself (which fields: lighting, water and so on) or only carries an identical copy. Exterior cells are named by worldspace and grid (`Tamriel -6,0`), interior cells by editor ID. Cells in Skyrim's main worldspace get a link that opens them on modmapper.com. Each copy of the cell record is compared with the plugin before it (Bethesda's own Update.esm, DLCs and Creation Club files included) and with the master: `changed: <fields>` is the plugin's own change, `reverts earlier changes` puts back the master's value over an earlier plugin's change (often a missing patch), `keeps earlier changes` carries them forward. A copy that is the same as its own masters' version, with nothing else in the cell, is named as an ITM by xEdit's rules (`itm_copies`), judged by the plugin's own masters as Quick Auto Clean does. Many are on purpose (an ITM that loads after another plugin's change reverts it), so the tool says to clean only what LOOT or the mod's author says to clean. Bethesda's own plugins are left out (`include_official` adds them), and so are Occlusion.esp and DynDOLOD's plugins, which carry almost every exterior cell (`include_generated` adds them; the result names what was left out). Not counted: persistent references in exterior cells (doors, map markers, many NPCs), which the game keeps in the worldspace's persistent cell. Filters: `plugins`, `worldspace` (or `interior`), `interiors`, `ignore`, `min_plugins`, `max_cells`. Reads only. The idea and the map links come from Modmapper by Tyler Hallada; no code was taken (topic t45).
- **`compile_papyrus` keeps the source line to the file name.** Each `.pex` header also names its source file. The official compiler, called the way `compile_papyrus` calls it, writes only the file name there (`MyScript.psc`), checked live on 15 Dec. A script compiled another way could carry a full path (`C:\Users\<you>\…`, your user name again), so `anonymize` now cuts any path in that line to the file name, along with replacing the user and computer names. Nothing changes for scripts that already had just the file name. Idea from SkQE Papyrus Compiler Decompiler by Cecell, which stores only the file name; no code taken.
- **No pause in MO2 for the shader cache.** The Shaders tab and `check_community_shaders` counted the Community Shaders shader cache (about 9,400 files on the Step build, roughly 0.6 s) on MO2's own thread, so MO2 froze for a moment at every re-check of the tab. What MO2 knows is still asked on its thread; the cache is now counted beside it, with one directory read per folder instead of a separate file lookup per file. The answer is the same. Found in the 1.1.0 code review ("Later").
- **A clearer Moth Report window.** The report used to be a block of typewriter text. The window now draws it: the profile and time as a small line on top, the verdict in a coloured band (green, amber or red), *What needs you*, *What has changed* and *The build* as gold headings, the changes as a list, and the offer of the Full Moth Report muted. The colours follow MO2's theme: the Moth Priest theme and other dark themes get dark bands, light themes light ones. The words are exactly the same, and **Copy** and the saved `Moth Report.txt` are still plain text. Mod names are shown as text, never as formatting. The text area no longer takes the keyboard focus when the window opens.
- **Modmapper in the Moth Report and `get_mod`.** The Full Moth Report has a new line, *Shared cells*: how many cells two or more mods edit and the three busiest. (A first version also counted ITM copies; on the Step build that was 8,364 copies in plugins such as Embers XD and Ambiance, many of them on purpose, so the line no longer gives cleaning advice.) It is information only and never changes the verdict. A new **Open Modmapper** button in the Moth Report window opens modmapper.com, MO2's mods folder and the profile's folder: drag the mods folder into the page first (the page reads the plugins in the browser), then `plugins.txt` for the load order. `get_mod` gives a link to every cell the mod edits on Modmapper when it has a Nexus id and is a Skyrim SE mod (topic t45, part 2).
- **How the LOD outputs fit together.** `check_outputs` knows the newer LOD tools: lodlite (EasyLod), which rebuilds its own output before each game start and so is never out of date, and PenguLOD and AnvilLOD. A new `lod_setup` part reports two LOD systems enabled at once (for example lodlite next to TexGen, DynDOLOD or xLODGen output, which lodlite says to switch off), and an output winning files over the output made from it (TexGen output above DynDOLOD output), with the files they share and which one wins them. An order is only reported when the two outputs share files, since otherwise it changes nothing. `check_outputs` also says when DynDOLOD.esm or DynDOLOD.esp is switched off while its output is on, and when the game uses the DynDOLOD plugin from another, older output than the LOD files. The Full Moth Report shows each LOD setup problem as an item to read. The idea of checking that no other LOD output overrides the one in use comes from lodlite by Mentally0Unstable; no code was taken (topic t46, part 3).
- **New tool `check_large_refs`: which plugins break large references.** Large references are the big objects the game shows in full out to `uLargeRefLODGridSize`, hiding their LOD meanwhile. When a plugin breaks the rules, the LOD isn't hidden: texture flicker between the full model and its LOD, or objects vanishing between the two distances. The tool follows DynDOLOD's documented rules: a plugin that isn't a master overriding a large reference (an ESL-flagged .esp is not a master), the Initially Disabled flag (directly or through an enable parent), a base record that isn't a static (or an MSTT without flag 0x4), and a reference moved to another cell. Each problem is credited to the plugin that brought it, not to a later one that only carries it on. Per plugin it shows the counts, the worst cells (with Modmapper links) and a fix; for a plugin that isn't a master, it says whether ESM-flagging it is safe (it adds no references of its own) or needs care. Bethesda's own vanilla bugs and DynDOLOD's own plugins are counted apart, and lists that do nothing (a plugin that isn't a master listing large references, a master listing references it doesn't add) are notes. It reads `uLargeRefLODGridSize` and `uGridsToLoad` to say whether the system is on in this profile, and DynDOLOD's DLL and its log's "Large reference bugs workarounds" line to say whether the workarounds look active. On the Step build it took 9 seconds for 380 plugins and found 13 plugins, led by IcyFixes.esp (205 overrides). The Full Moth Report gets a *Large references* line, amber only when the system is on and nothing hides the bugs (topic t46, part 1).

## 1.2.0

No zip was made for this release: its changes are in the 1.3.0 zip.

- **Texture slots by shader type.** `inspect_nif` says what each texture slot is for under its shader type (on a face, slot 3 is the detail map and slot 6 the tint) and whether the vanilla shader reads it. `missing_assets` gives each missing texture inside a mesh its shader type and use; a missing file in a slot the vanilla shader doesn't read stays counted but is marked and counted apart (`vanilla_unread`), since Community Shaders may read it. The Full Moth Report names that count. Sources: nif.xml and CommonLibSSE-NG's lighting materials; the idea comes from houseCARL by Avick3110 (no code taken).
- **Identical copies.** `file_winner` marks each losing copy that holds exactly the winner's bytes (`same_as_winner`), BSA copies included, and `get_mod_conflicts` counts per mod how many conflicting files are byte for byte the same (`identical`): that part of a conflict changes nothing in game. `get_mod_conflicts` now reads the files on a worker thread, asking MO2 for the conflicts on its own thread. Idea from houseCARL (no code taken).
- **Files other programs are using.** A check that reads a plugin, archive, mesh, script or save that xEdit, the Creation Kit, Synthesis, BSArch or MO2 holds or changes during the read now says so in plain words and what to do (run it again once that program is done), instead of a Windows error with the file's whole path or "damaged". Plugins are now read with a handle that lets other programs move or rename them meanwhile, and never mapped into memory, so saving a plugin in xEdit during a long check (such as the Full Moth Report) no longer has to wait for the check. Loose files and BSAs are checked for a change during the read; a file error a tool didn't catch is now named by its file only. Idea from houseCARL (no code taken).
- **Only the steps still owed.** `build_patch` with `verify` now ends with `next_steps` naming only what MO2 still needs: saving the patch where MO2 sees it, switching it on, or moving it below a plugin it should beat, and nothing when the patch is right. `create_mod_from_overwrite`, when MO2 is still refreshing, names only the steps the call couldn't finish (placing, enabling), not ones already true. Idea from houseCARL (no code taken).

## 1.1.0

- **The Moth Report.** One click on the moth in MO2's toolbar (or Tools → Moth Report) opens a short plain-text report: a verdict first (🟢 *Your game is safe to play*, 🟡 *Play, but read this first*, 🔴 *Don't play yet*), what needs you, what has changed since your last report of this profile (mods, plugins, load order, game version, game folder), and the build in one line. The quick checks take seconds: missing masters, SKSE and SKSE plugins that don't fit the game, a program from MO2 still running, the game folder, MO2's notifications, Overwrite and new crash logs. **The Full Moth Report** button adds the slow checks in the background. The last report is kept as `Moth Report.txt` in the profile folder. New tool `moth_report` gives the AI the same report. Reads only.
- **New tool `check_updates`: which mods have newer files on Nexus.** For each enabled mod's installed Nexus file (from its `meta.ini`), it looks for a newer file in the same file group on the mod's Files tab (Nexus links the versions of one file that way), and it also lists installed files their author has moved to old or archived, and files Nexus no longer lists. It uses Nexus's public API, with no API key and no account, 25 mods per request (about 20 requests for a 450-mod list), and keeps the answers for a day. **The Full Moth Report** has a new line for it, "Nexus updates", which is information only: an update never changes the verdict, because many lists (Step's too) keep older versions on purpose. The idea comes from MO2 ApI Bridge by Vhodnoylogin (MIT); no code was taken.
- **Retry protection.** An AI app that gets no answer in time can send the same call again while MO2 is still busy with the first one. For tools that change something, such a second call with the same arguments now waits for the first one and gets its answer (or its error), marked `"repeat": true`: nothing is done twice, and no second question opens in MO2. Once a call has finished, nothing is remembered, so the same call later runs normally. (A one-minute memory after a call was tried first and dropped: it also caught calls that are meant to be repeated, such as checking a patch again after editing it or running LOOT again.) The idea comes from MO2 ApI Bridge by Vhodnoylogin (MIT); no code was taken. **Honest time-outs** (found in the code review before 1.1.0): a call that MO2 never got to in time says "Nothing was done"; a change that had already started and runs past its time limit now says it is still running in MO2 and may still finish, so check before trying again (it used to say only that MO2 did not respond). The same call stays held back until that change has really ended, so it can't be done twice.
- **A Shaders tab and more in `check_community_shaders`.** A new **Shaders** tab after Hotkeys shows Community Shaders before you start the game: problems first, then the core and how the last start went, every feature (version, mod, status at the last start, switched off in your settings or not), the presets with the chosen ones marked, your settings (features off at boot, CS's general switches), per-weather settings by plugin and the shader cache. `check_community_shaders` now also reads your `SettingsUser.json`, every preset (`Presets/<id>/<name>.json`) and the per-weather files. A chosen preset that isn't installed, needs a feature that isn't installed or is switched off at boot, or was made for a newer CS is a problem. The Moth Report gets a Community Shaders line under *The build* (version, features, chosen presets) and turns yellow for CS problems. In a profile where CS is switched off, the check and the tab just say so.
- **The Moth Report checks your newest save.** A new line under *The build* names the save that Continue would load and says whether it fits the load order. If the save needs plugins that aren't on, the report is red and names each one with why (switched off, in a switched-off mod, or not installed), as `inspect_save` does. Only the save's plugin list is read: on a real 3.7 MB save that took 9 ms, against 666 ms for the whole save. A save that can't be read is named, without an alarm. The idea comes from SkyLink AI by Jarvann; no code was taken.
- **The Moth Priest theme for MO2.** A new style, **Moth Priest**: slate green with parchment text and gold accents, the look of the Nexus page and the moth icon. The plugin copies it into MO2's `stylesheets` folder when MO2 starts (only its own files; other themes are never touched); choose it in Settings → General → Style. It is VS15 Dark by chintsu_kun, holt59 and the MO2 Team (GPL-3.0), recoloured by `tools/build_theme.py`. Asked for by the author (topic t35).
- **Let the Moth loose.** In the Moth Priest window, the box for starting programs is now called *Let the Moth loose*: ticked, the AI may start programs from MO2's list without MO2 asking first (the setting `ask_before_programs` off; the setting's name stays, so saved settings keep working). A start with arguments or a working folder the AI chose is still asked about, as before. Off by default. Named by the author.
- **Shorter save names in the Moth Report and the Hotkeys tab.** The game's long save file names (`Save19_00000000_0_5072…_1_1.ess`) made the *Newest save* line wrap, and the Hotkeys tab's *Save read* line run far off to the right. Both now say "Save 19" (or "Autosave 2", "Quicksave") before the character and level; other save names lose `.ess` and are cut at 32 characters. Asked for by the author.
- **The Moth Report shows the plugin slots.** The build line now says how many of the game's slots the enabled plugins use, for example "373 plugins on (212 of 254 full slots, 161 of 4096 light)". Past 240 full plugins (or 4000 light) the report turns yellow and names full plugins that could be flagged light as they are (from `plugin_header`; flagging stays your choice, in xEdit, before a new game). More than the game can load turns it red. `plugin_header` and the report now count the same way, in one shared function. The idea comes from SkyLink AI by Jarvann; no code was taken.
- `check_game_folder` no longer remembers its check when the `read_only` setting is on.
- **New tool `check_game_folder`: control of the game's own folder.** MO2 never installs there, but SKSE, the Creation Kit, CKPE, ENB, ReShade and Engine Fixes part 2 do, and what lies there is used in every profile. The tool lists everything in the game folder that isn't the plain game, grouped by what it belongs to, with the version inside each program file (read in plain Python). It warns about unknown program files, DLLs Windows loads into the game by their name (dxgi.dll, d3d11.dll, winhttp.dll …) when nothing says what they are, .asi files, an SKSE built for another game version, and plugins, SKSE DLLs or loose scripts in the real Data folder. Creation Kit material there (Source, Scripts.zip, DialogueViews, ShaderCache) is listed for information. It remembers each check in a small file next to `kept.json` and shows what was added, removed or changed since, and a game update. Reads only. Asked for by the author: "Wrong files in root folder is a real danger."
- **Connect cleans up old entries.** If the Claude app's settings still list a Moth Priest whose MO2 was deleted or moved, the app shows an error for it at every start. **Tools → Moth Priest → Connect → "Connect the Claude app for me"** now finds such entries (they start a `…\mo2_mcp\bridge.ps1` that no longer exists) and offers to remove them, also when this MO2 is already connected. It asks first, makes a backup, and never touches other servers or an entry whose bridge file still exists. Found on the author's PC after deleting a test MO2.
- **Every MO2 call on MO2's own thread.** `check_game_folder` and the Moth Report read the `read_only` setting straight from a worker thread; they now ask MO2 on its GUI thread, like every other call (MO2's plugin interface is not thread-safe). The test now checks this for every MO2 call the plugin makes, so a new tool can't slip. Found in the code review before 1.1.0.

## 1.0.0

The first public release, on Nexus Mods and GitHub. What the plugin does is the same as in 0.56.0; this section sums up what Moth Priest is. The sections below are the versions made while it was developed.

- **63 tools** in nine groups: look at the build, files and conflicts, health checks, saves, crashes and logs, snapshots and backups, change the mod list, run programs, download and install mods, and Creation Kit and Papyrus. The README lists them all.
- **You stay in charge.** MO2 asks you, in a window the AI can't answer, before an install, a download, an upload, a program start or replacing files in a mod. No is the default. New mods arrive disabled, files are moved but never deleted, and nothing changes while xEdit, DynDOLOD or a window in MO2 is busy. The `read_only` setting lets the AI only look.
- **Safe connection.** The server listens only on your own PC, with a new token at every MO2 start, kept in your Windows profile.
- **Easy to set up.** Unpack the zip into MO2's plugins folder, then Tools → Moth Priest → Connect → "Connect the Claude app for me". No other software to install.
- **In MO2:** a status light in the status bar, a Moth Priest tab that lists what the AI did, Menus and Hotkeys tabs, and a panel for settings and connecting.
- Tested on MO2 2.5.2 with Skyrim Special Edition 1.7.104 and the Claude desktop app.

## 0.56.0

Connecting the AI app without touching its settings file. Found when installing from the release zip on a fresh MO2, as a new user would: pasting lines into the Claude app's JSON settings by hand went wrong twice (a missing comma, then one too many), and the app then ignores the whole file.

- **"Connect the Claude app for me"** on the panel's Connect page (Tools → Moth Priest → Connect). MO2 asks first, showing which file it changes and where the backup goes. Then it adds Moth Priest to the app's list of MCP servers.
  - Only that list is changed. Everything else in the file (the app's preferences, folder access, other servers) stays exactly as it was.
  - A backup copy of the file is made next to it first.
  - A file that already has an error is never changed; the panel says where the error is.
  - Already connected (also under another name, such as an older `mo2` entry): it says so and changes nothing.
  - It finds the normal Claude app's settings (`%APPDATA%\Claude`) and the Microsoft Store version's (`%LOCALAPPDATA%\Claude-Data\claude_…`).
- The Copy text for other AI apps stays, with plainer words and the Claude app's current menu path (Settings → Desktop app → Extensions).
- `loot_sort` without LOOT now says how to add it to MO2's executables.
- The panel's pages scroll instead of squeezing their contents.

## 0.55.0

A panel of its own in MO2, and a better home for your Load Order Library token.

- **Tools → Moth Priest** (MO2's puzzle-piece button) opens a panel with two pages. The status light's right-click menu and a button above the Moth Priest tab open it too. The panel is not modal: the AI can work while it is open.
  - **Connect:** the exact lines to put into your AI app's list of MCP servers, with your PC's real path to `bridge.ps1`, and a Copy button. Also what another MCP client needs.
  - **Settings:** the switches in plain words ("The AI may only look", "Ask me before the AI downloads a file from Nexus", "Ask me before the AI starts a program"), the port, your extra instructions, the path to Papyrus Analyzer, and the Load Order Library token.
- **Your Load Order Library token no longer lives in MO2's settings.** MO2 shows every plugin setting as plain text and writes it to `ModOrganizer.ini`, a file people post when asking for help. The token is now kept in your Windows profile (`%LOCALAPPDATA%\Moth Priest\kept.json`). The panel's field is masked and never shows a saved token; it only takes a new one, and a button removes the saved one.
  - **Nothing to do when you update:** at the next start the plugin moves a token it finds in MO2's `lol_token` setting to the new place and empties the setting. If it can't write the new file, the setting is left alone and still used.
- **The Moth Priest tab has a filter** (a tool's name or any text) and an "Only problems" box, which shows real failures and not the times you said No. The tab carries the moth.
- The entry suggested for your AI app is now called `moth-priest`. An existing entry under another name (such as `mo2`) keeps working unchanged.
- In the question window, a long name of a detail now wraps instead of pushing the values to the right.

## 0.54.0

The questions MO2 asks you have a window of their own.

- **One layout for every question** (install, download, upload, program, replacing files, compiling into a downloaded mod): the moth, a headline that says what is asked ("Start xEdit?"), one line of who asks, the details as a list, and Yes / No with No as the default. Before, they were plain Windows message boxes with all the text in one block.
- **"Don't ask again" is a tick box** above the buttons, not a long third button. It counts only together with Yes.
- **The download question names the mod and the file** as Nexus itself calls them, with the file's version and size, beside the numbers. Before, it showed only "mod 12604, file 35407". The names come from Nexus's public data (the same lookup `nexus_files` uses, no key, at most 6 seconds); if Nexus can't be asked, the question is still shown with the numbers and says so.
- Everything in the window is still plain text, and text from the AI or from a file still has its line breaks made visible. A long path now wraps instead of making the window very wide.
- Enter never says yes: No has the focus, and Esc or closing the window is a no.
- The window uses MO2's own colours, so it fits a light and a dark theme.

## 0.53.1

Small things found when looking at the plugin in MO2.

- **Your No is no longer shown as a failure.** After you answer No to a question (install, download, upload, program), the status light used to turn red with "last call failed" and the row in the Moth Priest tab was red with ✗. Now the light goes back to green ("idle – you said no to <tool>") and the row is grey with a dash. The AI is told exactly as before that you said no and that nothing was done. A question nobody answers in time still counts as a failure.
- **No more warnings in MO2's log at start.** MO2 2.5 logged two "deprecated" warnings from the plugin every time it started (`onModStateChanged`, `onPluginStateChanged`). The plugin now uses the form MO2 asks for.

## 0.53.0

The local server between the bridge and MO2, hardened. From the security review before the first public release; this is its last part.

- **A new token every time MO2 starts.** Before, the token was made once and kept for good, so a copy of it worked for ever.
- **The token is kept where other accounts on the PC can't read it** (administrators aside): in `%LOCALAPPDATA%\Moth Priest`, inside your own Windows profile, together with the port. Before, it lay in `connection.json` in the plugin's folder, and an MO2 installed outside your profile is often readable by every account. `connection.json` now only says where that file is (and shows the port and the version). Both files are removed when MO2 closes.
- **The port can't be shared.** On Windows the server takes its port for MO2's process alone. Before, another program could listen on the same port beside MO2.
- **The bridge checks who is on the port before it sends anything.** It sends a random number and goes on only if the answer comes with a keyed hash of that number, which takes the token to make. A program that has got hold of MO2's port (after a crash of MO2, for one) can't pose as MO2: it is sent neither the token nor the AI's message, and the AI is told that MO2 is not reachable, after 15 seconds at most. The answer to each message is checked the same way, before it is read. The bridge takes the port and the token only from the file in your profile, and checks that the port is a number.
- **Time limits.** A caller has 15 seconds to send its whole request; before, a connection that said nothing held a thread for ever. Each connection serves one request and at most 32 are served at once. A tool that runs for minutes is not affected.
- A `Content-Length` that is no number is answered with 400 instead of an error in MO2's log. If the connection files can't be written at start, the server is stopped again and the status light says why, instead of running where no bridge can find it.
- **The bridge is now tested on Windows with every change** (`tests/bridge_trial.py`, a new job in CI): the real `bridge.ps1` against the plugin's server code, with MO2 closed, with changed connection files and with other programs on the port.
- **After this update, restart your AI app as well as MO2**, so that it starts the new bridge. The old bridge can't read the new token file and would only say that MO2 is not reachable.

## 0.52.1

Limits for hostile files. The plugin reads archives, plugins and DLLs inside MO2's own process, so a file made to cause trouble could freeze or crash MO2. From the security review before the first public release.

- **A small file can no longer unpack to gigabytes.** A packed file in a BSA and a packed record in a plugin are never unpacked past the size they state; before, the size was only compared afterwards. A stated size above 1 GB (archive file) or 256 MB (plugin record) is refused outright. Honest files are read exactly as before.
- **File names in a BSA that point outside the archive** (with `..`, a drive letter or a leading backslash) are left out of its index, so no tool can be led to write or read outside its folders through them. `check_archives` reports such an archive.
- **A DLL that claims a huge table of exported names** (or sections) is treated as unreadable instead of keeping `list_skse_plugins` or `compare_mods` busy for many minutes.

## 0.52.0

Safety that sits in the plugin itself. Until now several of these rules were only instructions to the AI.

- **MO2 now asks you before more things**, in a window the AI can't answer, with No as the default:
  - **a download from Nexus** (`download_mod`): the mod and file numbers and the page's address;
  - **an upload** (`share_load_order`): the profile, the list's name, private or public, the files, how long it is kept. Always asked;
  - **a program** (`run_executable`, `loot_sort`): the program, its file and the whole command line, one argument per line;
  - **replacing files in a mod** (`create_mod_from_overwrite` with `replace_files`) and **compiling into a mod you downloaded** (`compile_papyrus` with `allow_downloaded`). Always asked.
  - Downloads and programs have a third button, "Yes, and don't ask again until MO2 restarts". For programs it covers that exact command only (program, arguments and working folder).
  - You have five minutes to answer. After that the call fails, the window closes, and nothing is done.
  - Text that comes from the AI (arguments, a list's name, a description) is shown as plain text, cut when it is very long, with line breaks made visible, so it can't imitate a line of the question.
  - While a question is open, the status light is amber ("waiting for you – your answer in MO2").
- **`run_executable` starts only programs from MO2's list of executables.** It used to accept a full path to any program on the PC. That is refused now: add the program to MO2's executables first.
- **The install question says more:** whether the archive lies in MO2's downloads folder (one from anywhere else is shown with its whole folder), and, for a file in the downloads folder, what its `.meta` says of Nexus. Before, it showed only the file name.
- **New setting `read_only`:** the AI can only look. Every tool that changes, downloads or uploads something, or starts a program the AI names, is refused; reading tools and dry runs keep working, and `check_menus` then keeps no note of the menus it saw.
- **New settings `ask_before_downloads` and `ask_before_programs`** (both on) to switch those two questions off. With `ask_before_programs` off, a start with arguments or a working folder chosen by the AI is still asked about.
- `get_status` tells the AI what MO2 asks about (`safety`), so it can tell you to look at MO2.
- These changes come from a security review of the whole plugin before the first public release. The review's other findings (the local server, hostile archive files) follow in separate updates.

## 0.51.0

- **The plugin is now called Moth Priest inside MO2**, and it no longer speaks of one AI product. Any AI app that speaks MCP can use it; the Claude desktop app is named only as an example.
  - In *Settings → Plugins* it is listed as **Moth Priest** (was "Claude MCP Server").
  - The tab next to MO2's Log tab is **Moth Priest** (was "Claude"), and the status light says "Moth Priest: idle", "Moth Priest: working – …" and so on. Before any AI has connected it says "no AI connected yet".
  - The install question reads "Moth Priest – install mod?" and "The AI wants to install: …".
  - To the AI app the server gives its name as `moth-priest` (was `mo2`). The name you chose in your app's config (`"mo2"` in the README's example) is yours and does not change.
  - Messages in MO2's log start with "Moth Priest:".
- **Your settings start empty once.** MO2 keeps a plugin's settings under the plugin's name, so after this update `port`, `extra_instructions`, `papyrus_analyzer` and `lol_token` are back at their defaults. Enter them again under *Settings → Plugins → Moth Priest*. The old values stay in MO2's settings file under the old name.
- The folder is still `mo2_mcp` and the bridge is still `bridge.ps1`, so the config of your AI app needs no change.

## 0.50.1

- `get_status` says when the plugin runs on a setup it was never tested on. The plugin has only run on Skyrim Special Edition 1.7.104 with Mod Organizer 2.5.2; on another game, game version (a downgraded 1.5.97 or 1.6.1170, say) or MO2 version, the answer gets an `untested` note naming what differs, so the AI can tell you once. On the tested versions nothing changes.

## 0.50.0

- `check_hotkeys` reads the hotkeys that plain SkyUI menus keep in the save. It reads the newest save of the profile, finds the menu scripts in it (scripts that build on SkyUI's `SKI_ConfigBase`, not MCM Helper's) and lists their whole-number variables that are named like a hotkey and hold a key code, as `menu: variable`.
  - They are guesses, in `guessed_hotkeys` with the other guesses: never counted as conflicts, with `same_key_as` naming the known uses of the same key.
  - `save` in the answer says which save was read, or why none was. `save: false` skips the save.
  - A menu that has not started in that save is not in it. Unbound keys (0, -1) are left out.
  - A save that can't be read never fails the check: the reason is in `save` (`not_read`), and the rest of the answer is as before.
- Guesses go by the name more carefully, in settings files and in the save: a setting *about* a hotkey (`iHotkeyMode`, `iHotkeyOption`, `iShortcutSlot`) or the key a script last saw (`iLastKey`, `iNumKeys`) is not a hotkey.
- The Hotkeys tab shows the guessed hotkeys as a group of their own, each with the known uses of the same key under it, and says which save was read (or why none).

## 0.49.0

- `check_hotkeys` lists guessed hotkeys of SKSE plugins it does not know (`guessed_hotkeys`). It searches the other `.ini`, `.toml` and `.json` settings files under `SKSE\Plugins` for settings whose name looks like a hotkey (`iHotkey`, `ToggleKey`, `KeyCode`, `Shortcut`, ...) and whose value is a key code, alone or several joined by `+` or commas.
  - A guess is listed apart and never counted as a conflict. `same_key_as` names the known uses of the same key.
  - The codes are read as DirectInput codes. A plugin that uses Windows key codes gets the wrong key name; the note says so.
  - Only loose files are searched (an SKSE plugin does not read settings from a BSA), and files over 256 KB are skipped.
  - The Hotkeys tab does not show the guesses yet.
  - The idea is from "MO2 Hotkey Manager" by MissLafka (Nexus 200842); no code was taken.
- `check_hotkeys` knows Immersive Equipment Displays (`ToggleKeys`, `TogglePlayerDisplayKeys`).
- F13, F14 and F15 now have names, so the rule that F13-F24 never conflict covers them. A key code that has no key name (shown as `key 0x67`) gets the same "no such key on a normal keyboard" note.
- Fixed: a key combination with a held key that is not Shift, Ctrl or Alt (for example `30, 31`) made `check_hotkeys` fail with an error. The held key now keeps its name (`A+S`).

## 0.48.0

- New tool `vanilla_assets`: which of the base game's textures or meshes are still the game's own. Per folder: files, still vanilla, replaced, percent replaced, the mods that replace most, and the sizes of the textures still vanilla. Folders with the most vanilla files come first.
  - `kind` (`textures`, `meshes`, `both`), `path` (a folder or a `*` glob), `depth` (folder levels per group), `max_groups`, `examples`.
  - Each NPC's generated face, LOD and terrain files and the developers' test files are left out unless `include_generated`; Creation Club archives count only with `creation_club`.
  - Only paths are compared: a mod that adds new files and points records at them leaves the old file "vanilla".
  - The idea is from "Skyrim Vanilla Asset Auditor" by BaHTsIzBEdEvi (Nexus 200758); no code was taken.

## 0.47.2

- Faster header reads from compressed archives. When a tool wants only the first bytes of a file in a BSA (`check_textures` reads 148 bytes of every texture, `check_animations` 64 bytes of every animation), only the start of the file is now read from disk. Before, the whole compressed file was read and then unpacked just far enough, which for textures meant reading tens of GB.
  - 4 KB more than the wanted bytes are read first. If that is not enough to unpack the start, the whole file is read as before, so the answer is the same either way.
  - Unpacking is faster too: a long repeat in LZ4 data (a run of zeros, common at the start of a texture) was copied one byte at a time, and past the bytes that were asked for. Now it is copied in one step and stops at the limit. This also helps `inspect_save`, whose saves are LZ4.
  - The answers of the tools don't change.

## 0.47.1

- `compile_papyrus` with `all` no longer compiles files made by `decompile_papyrus`. Those sources are there so your own scripts can be compiled against them; compiled, they became loose `.pex` files that can override the original mod's scripts while your mod is enabled. They are counted in `decompiled_left_out`, and the note says how to compile them anyway.
  - A decompiled source that is named in `scripts` is still compiled, with a warning on that script that its `.pex` can override the original.
  - A mod whose sources are all decompiled files: `all` compiles nothing and says why.

## 0.47.0

- New tool **`lint_papyrus`** (62 tools): checks one mod's script sources for likely mistakes with Papyrus Analyzer's linter. Examples: a variable never read, `GoToState` with a state that doesn't exist, an event or callback name one typo away from a real one, `RegisterForUpdate` that can pile up, unreachable code.
  - It gives the findings by script, line, column and lint, with counts per lint.
  - `scripts` names the scripts to check; the default is every source in the mod. `pedantic` adds the optional checks. `max_findings` (default 200) cuts the list, and the counts stay complete.
  - Files made by `decompile_papyrus` are left out unless they are named or `include_decompiled` is given.
  - Findings are matched to scripts by file name, so the way the linter spells a path doesn't matter. Findings in files that weren't asked for are counted, never silently dropped, and "No findings" is only said when the linter really checked the scripts.
  - The linter sees the same other scripts as `compile_papyrus`: the tool writes a temporary `papyrus.toml` with the enabled mods' source folders.
  - It reads only: `--fix` is never passed.
- Papyrus Analyzer is found as for `decompile_papyrus` (shared helper).
- The output of console programs is now read as UTF-8 when it is valid UTF-8 (Papyrus Analyzer), else in the PC's own code page (the Papyrus compiler). Before, a mod folder with å, ä or ö would have garbled Papyrus Analyzer's paths.

## 0.46.0

- New tool **`decompile_papyrus`** (61 tools): makes script sources (`.psc`) for scripts that only exist compiled (`.pex`), so `compile_papyrus` can build against another mod's scripts whose sources aren't installed (MCM Helper's `MCM_ConfigBase`, SkyUI's `SKI_ConfigBase`).
  - It runs the decompiler of **Papyrus Analyzer** (SARDONYX, MIT / Apache-2.0), a program you install yourself. The tool looks for `papyrus_analyzer.exe` in a `Papyrus Analyzer` folder beside MO2's program folder, or at the path in the new plugin setting `papyrus_analyzer`.
  - Each script is found as MO2's virtual folder has it, loose or inside a BSA.
  - With `with_needed` (default), the scripts it builds on are decompiled too when they have no source either: the parent, and scripts named in its string table.
  - Sources go to the `Source\Scripts` folder of a mod of your own; a mod installed from a download is refused.
  - Sources never go into Overwrite, a backup, or files MO2 doesn't manage (such as the game's own Data folder).
  - A script that already has a source anywhere is skipped. `replace` only rewrites a **decompiled** file in the target mod, where it lies; a hand-written source is never replaced.
  - `dry_run` lists what would be decompiled, and works before Papyrus Analyzer is installed.
  - It refuses to add needed scripts when the base game's sources aren't unpacked, because every vanilla script would then look needed.
  - A script that can't be read or written is reported and the others go on. Stopping at the limit of 300 scripts is said.
  - Decompiled files keep Papyrus Analyzer's "DECOMPILED … not the original source" header.
- New plugin setting `papyrus_analyzer`.

## 0.45.0

- **`compile_papyrus` removes your names from the scripts it compiles.** The official compiler writes the Windows user name and the computer's name into the header of every `.pex`. They are now replaced with `anonymous` in each script the call compiled; `anonymize: false` keeps them.
  - Only the files this call compiled are touched, never another script in the mod.
  - The game never reads these two fields. The source file name in the header is a bare name (checked on the live compiler), so it stays.
  - The answer marks each script `anonymized` and never repeats the names.
  - A script that can't be rewritten stays as compiled, with a warning.
- `pex.py` gains `header()` and `anonymize()`. The idea follows AFKPexAnon (namralkeeg, MIT); no code was copied.

## 0.44.0

- **`read_crash_log` names known crash patterns** (`known_patterns`): mesh, FaceGen head, texture, animation/behavior, NPC pathing/navmesh, NVIDIA or AMD graphics driver, Community Shaders, crash during a loading screen, memory nearly full (RAM or video memory 90 % or more), stack overflow, the quest journal. Each match says what it means, what to try and which tools help, and is **strong** or a **hint**.
  - Signs only count in the parts of a log that describe the crash: the exception line and its analysis, the probable call stack ([P] frames), the relevant objects and the game state. They never count in the module, SKSE plugin or plugin lists, which every log has.
  - A match is strong with enough signs, with a sign in the exception line, or with a sign in the first three probable frames.
  - Patterns may also name Address Library IDs, which Crash Logger prints after each game frame and which stay the same across 1.6/1.7 game versions (raw offsets don't).
- The list is data, `crash_patterns.json` next to the plugin, so new patterns need no code. Many signs and much advice come from Phostwood's Skyrim Crash Log Analyzer (GPL-3.0), without its version-specific offsets; credited in the module, the file and the README.
- New module `crashpatterns.py`.

## 0.43.0

- **`check_menus` reads the values plain SkyUI menus keep in the save.** For each such menu it adds `save_changed`: the values in the newest save of the profile that differ from the script's starting values (`setting`, `type`, `value`, `default`). This is the checklist for a new character.
  - Starting values come from the script's own variables (the initial value in the `.pex`, or the type's default when there is none: false, 0, 0.0, "") and from the values the menu's quest sets on its properties.
  - Left out: SkyUI's own base variables, option IDs (names like `...OID...`, `...ID`, `bid_...`, `_name_B`), objects and arrays.
  - Some lines are values the mod sets itself when it starts (e.g. patches it detects), so the tab says "differs", not "you changed".
  - Values kept in global variables (some menus only point to `GlobalVariable` forms) are not read yet.
  - A menu that hasn't started in the save says so (`save_note`); the result names the save, player and level.
- `saves.script_data` reads the Papyrus block on to the end of the script instances' variables: the references, array and active-script tables are stepped over, then each instance's state and values. Checked on a real save (56,980 instances, all matched).
- `pex.read` keeps each script's variables with their initial values; `scripts.vmad_values` reads the plain values a record's VMAD sets (int, float, bool, text).
- The Menus tab shows these values under each menu ("3 differ in your save") and which save they come from.

## 0.42.0

- New tool **`check_hotkeys`** (60 tools): every hotkey in the build and where two collide.
  - The game's own keys: the Gameplay block of its control map, or `ControlMap_Custom.txt` in My Games when keys were remapped in game.
  - MCM Helper menus: options of type `keymap` in `config.json`, valued from the user's `MCM\Settings\<menu>.ini`, else the menu's defaults; MCM Helper's `keybinds.json`.
  - Known SKSE plugin settings: Community Shaders, Improved Camera, Open Animation Replacer, SSE Display Tweaks, Risa's All In One Menu, Crash Logger, with their modifier settings.
  - DirectInput and Windows key codes both become key names, so keys compare across mods. Gamepad buttons are left out; F13-F24 (no key on a keyboard; Risa's menu moves the keys of menus it opens there) never count as a conflict.
  - A conflict is the same key and modifiers from two different files in overlapping contexts: global (overlay and tool keys), game, menu (SkyUI's inventory keys) or photo mode. Keys from one file never conflict with each other.
  - Hotkeys of plain SkyUI menus live in the save and are not read; the result says so.
- New **Hotkeys** tab after the Menus tab: conflicts first, each key with its uses under it, then the mod hotkeys and the game's controls. It checks again when the build changes, like the Menus tab.
- The Menus and Hotkeys tabs share one base class (`CheckTab`); `menus.Files` reads the winning files for both tools.

## 0.41.1

- The **Menus** tab now sits in MO2's right-hand tab row, after Downloads, so it gets the window's full height (it was a small panel at the bottom). It is found by MO2's own name for the Downloads page (`downloadTab`); if that isn't there, it is a panel next to the Claude tab as before.
- The list scrolls smoothly, pixel by pixel, instead of a row at a time; the status line wraps.
- It checks the menus when you switch to the tab, if they're out of date.

## 0.41.0

- New tool **`check_menus`** (59 tools): every settings menu in the build and how it keeps its settings.
  - MCMs are quests whose script extends SkyUI's `SKI_ConfigBase` (MCM Helper menus through `MCM_ConfigBase`). Plugins that are switched off are read too, with their own BSA, so a menu that won't show is found.
  - The name is the one shown in game: `ModName = "..."` in the script's code (also written to `::ModName_var`) wins over the quest's `ModName` property, as in game; `$keys` are looked up in the mod's translation file, then in every English translation file.
  - MCM Helper menus: found by the plugin's name (`MCM\Config\<plugin>`), with the settings file, the mod holding it and the values that differ from the menu's `settings.ini`, labelled with the option's text from `config.json`.
  - Plain SkyUI menus: "own save/load" when the script uses PapyrusUtil (JsonUtil), JContainers or FISS together with a save/load word, flagged when that framework isn't installed; otherwise the values live in the save only.
  - Overlay menus of known SKSE plugins (Community Shaders, IED, OAR, Improved Camera, SKSE Menu Framework, Risa's All In One Menu) with their settings files.
  - Menus new or gone since the last check, kept in `<profile>\mo2mcp_menus.json` (`remember: false` leaves it alone).
- New **Menus tab** next to the Claude tab with the same list, grouped, with the changed MCM Helper values under each menu. MO2's mod, plugin and profile change signals mark it out of date; it checks again on a worker thread when it's in view.
- `pex.py` keeps a script's string table and the `Property = "text"` assignments in its code.
- `scripts.vmad_strings`: the text properties a record's VMAD sets.

## 0.40.0

- New tool **`read_crash_dump`** (58 tools): reads a Windows crash dump (`.dmp`) of the game or the Creation Kit. Windows writes one when Crash Logger writes nothing: on shutdown, on the way back to the main menu, or when Crash Logger itself goes down. It shows:
  - the exception in plain words: for an access violation, the address it tried to read, write or execute; for a fail-fast, why (for example abort() was called);
  - the DLL and offset it crashed in;
  - a stack scan of the crashing thread from its stack pointer at the crash (leads, not a call chain), with each DLL mapped to its mod;
  - the mod DLLs in order of first appearance;
  - the Crash Logger log written within 5 minutes, if any;
  - the other dumps.
- It looks in `%LOCALAPPDATA%\CrashDumps`, Windows Error Reporting's `LocalDumps\DumpFolder` if set, and the game folder, and only picks files named after the game's exe or `CreationKit`.
- `read_crash_log` gives `newer_dump` when a game dump was written more than 5 minutes after the newest crash log, which means a crash Crash Logger didn't log.
- New module `dumps.py`, which reads only the streams it needs, with seeks (dumps are 100-200 MB). The idea comes from SkyLink AI (jarvann/SkryimMCM, MIT); the code is written from Microsoft's minidump format.
- The DLL-to-mod mapping of `read_crash_log` is now a shared helper.

## 0.39.1

Small points left over from the `nexus_files` review:

- A Nexus request now gets 20 s for the whole answer. Before, the limit counted per read, so a server that kept sending a byte now and then was never cut off.
- An HTTP error shows Nexus's own message when it sends one, for example `HTTP 400: Field 'foo' doesn't exist`.
- An error entry without a message shows the entry itself instead of "None".
- A network error names its reason, for example `Connection refused` or a certificate problem.
- A file category that isn't text no longer crashes the shaping.
- The comment on `open_world` now says that only uploads ask the user first.
- The tests remove the `meta.ini` files they write.

## 0.39.0

- New tool **`nexus_files`** (57 tools): a Nexus mod's details (name, version, author, last update, page link) and its files with the `file_id` that `download_mod` needs. Main, update and optional files come first, newest first within each; old and archived files are counted, and listed only with `all`. It also lists the installed MO2 mods from that Nexus page, with their version, whether they are enabled, and the file IDs from `meta.ini` (one per archive installed into the mod). It changes nothing, but it reaches nexusmods.com, so it is marked as reaching the internet and not as read-only.
- It asks Nexus's public GraphQL API (`api.nexusmods.com/v2/graphql`) with no API key and no account. MO2's own Nexus bridge can't be used for this: Python can't receive its file list (a spike on 25 Nov got "C++ type 'QList<ModRepositoryFileInfo*>' is not supported as a signal argument type").
- `download_mod`'s description now points to `nexus_files` for the file ID.
- New module `nexus.py`.

## 0.38.1

- `check_facegen`: a head in a mod's BSA is now judged against the other plugins of that mod when the plugin that loads the archive doesn't hold the NPC. Before, it fell back to Bethesda's plugin. Found on the live test build: Default Face NPCs Fixed.bsa holds the heads for the Creation Club NPCs that `DFNF - CC FULL.esp` changes, so 27 NPCs were wrongly reported as head mismatches, plus 3 as old looks. When none of the mod's plugins holds the NPC, Bethesda's plugin still counts, as before (USSEP's archive holds 17 such heads).

## 0.38.0

- New tool **`check_facegen`** (56 tools): the dark-face check. An NPC's pre-built head (`facegeom\<plugin>\<id>.nif` and `facetint\<plugin>\<id>.dds`) is made by the Creation Kit from ONE plugin's version of the NPC record. The tool reads every version of every NPC in load order and, for each NPC that needs a head (its race has a FaceGen head, it isn't a character-creation preset, it doesn't take its looks from a template), finds the head file the game uses and the plugin it was built from: the last plugin with that NPC that belongs to whoever provides the file (a mod's loose file, a plugin's BSA, or the game's own archives for Bethesda's plugins). Read-only.
  - `head_mismatch`: the winning record has other head parts, race or sex than the head was built for: a dark face in game.
  - `old_look`: only tints, morphs, hair colour or the face texture differ: no dark face, but the game shows the head's older look.
  - Both are grouped by head provider, the plugin the head was built for and the plugin that last changed the look, with example NPCs and the fields that differ.
  - `no_facegen` (the game builds the head itself; listed by winning plugin, Bethesda's own only counted unless `include_official`), `tint_missing`, and `facegen_without_plugin` (a head from a mod that has no plugin for that NPC: can't be judged).
  - `plugins`: only NPCs these plugins hold, e.g. a plugin just saved in the Creation Kit, to see which NPCs need a FaceGen export (Ctrl+F4). Heads re-saved by generated output (PGPatcher) are skipped, as in `build_patch`.
- Tried on the test build outside MO2 (372 plugins, 13 s): 7,273 NPCs, 3,712 need a head, 3,459 match, 38 have none (voice-type and other dummy NPCs), 164 show an older look (mostly Bethesda's heads for NPCs whose tints or morphs USSEP corrected), 48 come from a provider without a plugin for the NPC, and 3 are head mismatches: Gralnach (head from Simple Children, head parts now from AI Overhaul - USSEP Patch.esp), one Dawnguard vampire boss (USSEP) and one Creation Club vampire (USCCCP). Not checked in game yet.
- New module `facegen.py`.

## 0.37.0

- New tool **`ck_changes`** (55 tools): what a Creation Kit session left behind. The Creation Kit writes more than the plugin you meant to save, and a plugin it saves often holds records you never meant to change. Read-only.
  - **Files:** everything written since the Creation Kit last started (the time is in the first line of CKPE's start-up log), or in the last `minutes`. Two places are looked at: the mod set as "create files in mod instead of overwrite" for the Creation Kit executable in this profile (read from the profile's `settings.ini`), and Overwrite. Files are counted by kind: plugin, plugin backup, FaceGen mesh, FaceGen tint, voice and lip, compiled script, script source, SEQ, dialogue view, other.
  - **Plugins:** each plugin among those files is read against its masters (the active plugins, in load order). `new_records` and `changed_records` by type, with examples naming the fields that differ ("record flags" when only the record's flags differ); `identical_to_master` (the Creation Kit copied a record because a window was opened or a cell was loaded; such a record can undo another mod's change); `deleted` (a crash risk when another plugin uses the record). The verdict says to run xEdit's Quick Auto Clean when there are identical or deleted records.
  - Not counted as identical: an unchanged cell, worldspace or topic that holds changed records of the plugin (it must be there), and a record whose name or text can't be compared because the master is localized (`text_not_compared`; its texts are in strings files, which are not read).
- Checked against Bethesda's DLC files as shipped and after Quick Auto Clean (identical / deleted): Dawnguard.esm 299 / 154 → 25 / 72, Update.esm 275 / 100 → 7 / 7, HearthFires.esm 92 / 16 → 14 / 5, Dragonborn.esm 35 / 12 → 3 / 4. So what it calls identical is nearly all what xEdit removes; a few records xEdit keeps are still listed (some idle animations, cells, text game settings), which is why the advice is "run Quick Auto Clean", not "delete these".
- `records.Version` carries the record header's flags. New module `cksession.py`.

## 0.36.0

- New tool **`compile_papyrus`** (54 tools): compiles Papyrus scripts without opening the Creation Kit. `mod` is the mod that holds the sources (`Source\Scripts`, or the old `Scripts\Source`); `scripts` names them (with or without `.psc`), or `all: true` takes every source in the mod. The `.pex` files are written to the mod's `Scripts` folder and MO2 is refreshed. Each script reports `compiled`, and the compiler's errors and warnings as `File.psc(line,column): message`.
- The compiler (`<game>\Papyrus Compiler\PapyrusCompiler.exe`, installed with the Creation Kit) runs directly, not through MO2's virtual file system. It is told where the other scripts' sources are: the mod's own source folders first, then Overwrite, every enabled mod from highest to lowest priority, then the game's Data folder. That is the order in which MO2 lets files win, so SKSE's `Actor.psc` is used rather than the base game's.
- Safety: a mod installed from a download (it has a Nexus id or an archive name in MO2) is refused unless `allow_downloaded: true`, so someone else's compiled scripts aren't replaced by accident. Nothing is compiled when the compiler or the base game's script sources (`TESV_Papyrus_Flags.flg`) are missing; a compiler that doesn't finish in `timeout_seconds` (default 120) is reported.
- Tried on the test build outside MO2: 51 source folders in 472 enabled mods (a 6,000-character command line); SKSE64's `Actor.psc` compiled in 3 s. The error format was taken from a deliberately broken script.
- New module `papyrus.py`. The plugin can now run a console program and read its output (`Mo2Tools.run_process`); the tests replace it with a stand-in compiler.

## 0.35.0

- New tool **`ck_settings`** (53 tools): the Creation Kit's settings, read from the folder of the MO2 executable whose file is `CreationKit.exe`. For the INI files it shows the value the Creation Kit uses: a setting in `CreationKitCustom.ini` wins over `CreationKit.ini`, and `overrides` shows the value it replaces. For Creation Kit Platform Extended it shows every setting of `CreationKitPlatformExtended.toml` with the comment that explains it. Without filters: what the custom INI sets, and CKPE's settings without the hotkeys. `find` (text in a setting's name), `section`, `file` (`ini`/`ckpe`).
- New tool **`set_ck_setting`**: changes one setting. INI settings are always written to `CreationKitCustom.ini`, never to `CreationKit.ini` (Bethesda's updates and the Creation Kit itself rewrite that one); a setting `CreationKit.ini` doesn't know gets a spelling warning. A CKPE setting must exist already and keeps its kind (true/false, number, text) and its comment. Only the one line changes; line ends and bytes that aren't UTF-8 are kept. The file is first copied to `<profile>\mo2mcp_backups\creation kit\<date time> <file>`. `dry_run` shows old and new value.
- The line patterns were checked against the test build's real files: 164 CKPE settings, 98 + 8 INI settings, every line recognised and reproduced unchanged.
- New module `cksettings.py`.

## 0.34.0

- **`read_log` reads the Creation Kit's log** (`log: "creationkit"`). The Creation Kit keeps no log of its own; Creation Kit Platform Extended (CKPE) writes two: its log window's text (`ckpe.log` beside CreationKit.exe, or the name set as `sOutputFile` in `CreationKitPlatformExtended.toml`) and a start-up log (`Logs\CKPE\CreationKitPlatformExtended.log`). The tool shows the first, with a summary on top: Creation Kit and CKPE version, how many archives were loaded and the last one, the Creation Kit's messages counted by kind (`MASTERFILE 12, MODEL 3`…), the CKPE fixes this Creation Kit version doesn't have, and CKPE's start-up errors. While the Creation Kit runs it keeps `ckpe.log` locked: the tool says so and shows the start-up log. The folder is found from the MO2 executable whose file is `CreationKit.exe`. `lines`, `contains` and `problems_only` work as for the other logs.
- Tried on the test build's real logs (Creation Kit 1.7.99.0, CKPE 0.6): 18 archives, 5 CKPE fixes not available for this version (LipGen among them), 1 start-up error (no `CKPEPlugins` folder: harmless).

## 0.33.0

First of the Creation Kit helpers: things the Creation Kit does (or forgets) that can be checked without opening it.

- New tool **`check_seq`** (51 tools): a quest flagged "Start Game Enabled" starts by itself, but its dialogue stays silent until a save and reload unless the plugin has `seq\<plugin>.seq` naming it. The tool reads every enabled plugin, finds the start-game-enabled quests it adds or switches on (what the Creation Kit's *Create SEQ File* lists), marks the ones that have dialogue (topics in any enabled plugin), and compares with the `.seq` the game sees, loose or in a BSA. Verdicts: `missing`, `outdated` (the file lacks a quest with dialogue), `unreadable`; and with `full` also `ok`, `optional` (no file, and no quest with dialogue: fine) and `not_needed`. Filters: `plugins`, `include_official`.
- New tool **`make_seq`**: writes the file for one plugin into the plugin's own mod (or `mod`), then refreshes MO2. An existing file is only replaced with `replace: true` and is kept as `.seq.bak`; a plugin whose quests have no dialogue is refused unless `force: true`; `dry_run` writes nothing.
- Tried on the test build outside MO2 (372 plugins, 12 s): 19 mod plugins have a good `.seq`, 43 need none (no dialogue: SkyUI, USSEP, Alternate Start...), 1 has an MCM quest with a dialogue topic and no file. Quests in a `.seq` are matched by object ID only: several shipped files, HearthFires.esm's own included, were written when the plugin had another number of masters.
- `records.Scanner.keys` takes `only` (record types to keep). New module `seq.py`.

## 0.32.1

- `check_archives`: `MarketplaceTextures.bsa` (in the game's Data folder) is loaded by the game engine itself, with no plugin and no INI entry; it was reported as "not loaded" on the first live run (183 archives, 33 GB, checked in 1.3 s). MO2's own archive list makes the same mistake.

## 0.32.0

- New tool **`check_archives`** (49 tools; idea from Spooky's AutoMod Toolkit's `archive validate`, no code taken): every BSA in the enabled mods and the game's Data folder (`include_disabled` adds disabled mods, `mod` checks one). Quick check: header and index readable, every file inside the archive, LE archives (version 104) flagged. `deep: true` (with `mod`: one mod at a time, as unpacking takes about a minute per GB) also unpacks every compressed file and lists damaged ones; a named disabled mod is checked too. Loading: which active plugin (`<name>.bsa`, `<name> - Textures.bsa`) or the game INI loads each archive; archives nothing loads, with the reason (no such plugin, or its plugin is disabled); the same archive name in two mods (the higher one wins, the other is reported as overridden). `full: true` lists every archive with files, size and loader. New module `archives.py`.

## 0.31.1

Found in the first live run of `compare_mods` (VSO against UOSC, 24 Nov):

- `newest_save` listed every script name the save shares with the old mod (321 of them); the list is now cut to `limit` like the others, and `uses` still counts them all.
- "scripts removed" is only a new-game sign when nothing provides the script any more: a script the mod stops shipping but the game or another mod still has (vanilla scripts in a script-optimisation mod) isn't orphaned in a save.
- "masters removed" is no longer a new-game sign: it stays in `plugins.headers` as a compatibility fact. A plugin that drops a master it only overrode records from harms no save.

## 0.31.0

- New tool **`compare_mods`** (48 tools): two installed mods side by side before swapping one for the other — an update installed under another name, or a mod that replaces another (idea from Spooky's AutoMod Toolkit's `archive diff`; no code taken). One report, read-only:
  - **content**: the kinds of content each has (MO2's Content-column categories, counting files inside BSAs), new kinds first;
  - **files**: added, removed, changed (loose files by content, BSA entries by stored size), and the other mods each new or changed file wins or loses against, with the new mod in the old one's place;
  - **plugins**: renamed plugins, masters, ESM/ESL flags, form version; records added, removed, changed by type — overrides matched by FormID, the mods' own records by EditorID, so a successor mod still matches; renumbered records (e.g. after compacting for ESL); record conflicts at the simulated load-order place;
  - **dependents**: patches in the list that need the old plugin, with missing masters and overrides of removed or renumbered records;
  - **skse**: DLLs added, removed, changed, and whether each new one fits the game version;
  - **scripts** (properties, states, parent), **animations** (behaviours, animations, OAR/DAR, Nemesis/Pandora patches);
  - **new_game_signs** with reasons, and how many of the old mod's scripts the newest save uses;
  - **reruns** for PGPatcher, xLODGen, TexGen, DynDOLOD, the grass cache and Pandora: only files the game would see (another mod winning a file means no rerun for it), and plugins only by the record types that changed.
- **`list_skse_plugins`** shows `game_fit` for every DLL: read from the DLL's own SKSE version data (`SKSEPlugin_Version`): fits, needs Address Library, other game versions, needs newer SKSE, or won't load on this game version (old-style plugins on game 1.6.629 and later). The tool now reads files off MO2's thread.
- New modules `modcompare.py` and `skseinfo.py`.

## 0.30.2

Small points left over from earlier reviews (PRs #60, #62, #65, #66, #69, #72):

- **Status light:** texts longer than 60 characters are cut in the status bar (the tooltip has the whole text); the light no longer gets narrower, so the status bar doesn't jump as the seconds count; a port Windows won't give out says "port N blocked"; a result made only of lists and dicts still says something ("mods: 12 items"); when MO2's Log tab is hidden, the Claude tab starts hidden too.
- **Sharing on Load Order Library:** version strings like `Mod@1.0` no longer count as email addresses (they could block an upload); the computer's name is checked like the Windows username; the list's `name` and `description` are checked too.
- **FOMOD:** a "select at least one" group is reported as `pick at least one` (it was `pick any`, which could lead to proposing nothing). `install_mod` checks for an open MO2 window again in the same step that shows its Yes/No question.
- **Backups:** two backups made in the same second can no longer collide on the folder name, and any error removes the unfinished `.partial` folder. The server instructions explain `_backup`, `backups` and restoring.
- README: a program started from MO2's own window doesn't block the plugin's changes; only ones started with `run_executable` do.
- Tests for a separator differing only in case from a mod, an ambiguous `loot_sort` title and `run_executable` with a full path. The test data no longer holds a real Windows username.

## 0.30.1

- **Names that fit more than one thing are refused.** Idea from MO2 Agent Control 1.1.0. An exact, full name always picks one thing, and a name in other upper/lower case still works when it fits only one; when it fits more than one, the tool changes nothing and lists the exact names. Four spots used to pick silently: a mod and a separator with the same name (the separator's full name is `<name>_separator`; `list_mods` now shows `== Fixes == (use 'Fixes_separator')` when a mod has the same name), `run_executable` and `loot_sort` titles that differ only in case, `loot_sort` with more than one LOOT.exe set up and no `executable` given, and `inspect_nif`'s `source` when a plugin's two BSAs both hold the mesh (an archive's file name picks that BSA; a mod name picks its loose file). None of these clashes is in the test build today.

## 0.30.0

- **Status light and Claude tab.** A coloured light in MO2's status bar says what the AI is doing: grey (not connected yet), green (idle), blue (working on a tool, a program it started is running, or MO2 is unpacking an install), amber (the install question, a FOMOD installer or another MO2 question during an install waits for you; shown even while a call runs), red (the last call failed, or the server couldn't start). Clicking it shows or hides a "Claude" tab next to MO2's Log tab with one line per tool call: time, tool, a short summary of the arguments, ✓/✗ with the result or error, duration and backup name. Refusals and bad arguments are listed too. The last 200 calls are kept in memory only; argument values whose name contains "token" or "key" are shown as `***`. The light and the tab are redrawn by a 500 ms timer on MO2's thread, so tool calls never wait for them, and if MO2's window has no status bar or Log tab that part is left out. Status only: there are no buttons that control the AI. New modules `activity.py` and `statusui.py`; tool count unchanged (47).

## 0.29.1

- **FOMOD installs no longer freeze the plugin.** Found in the first live test of 0.29.0: while MO2's FOMOD window was open, the plugin answered nothing, not even a ping. MO2's Python bridge keeps Python's lock (the GIL) for the whole `installMod` call, so the plugin's server threads could not run. Now a timer on MO2's thread runs while `installMod` is in progress: every 50 ms it sleeps 5 ms, which gives the lock to the server threads. Calls are answered again during the install (a little slower), and the work they queue for MO2's thread runs inside the installer's own event loop. The automatic tests can only check that the timer runs during an install and stops after it: their stand-in for MO2 does not hold the lock.

## 0.29.0

- **FOMOD installs with the options the user approved.** `install_mod` now posts MO2's install and comes back as soon as the FOMOD installer opens (`status: "fomod"` with its first page: groups, options, ticked or not, descriptions, the Next button's state), when another MO2 window waits for the user (`status: "dialog"`), when the install is done (as before, plus `install_id`), or after `wait_seconds` (default 60). New argument `wait_seconds`.
- New tool **`fomod`**: reads the current page, `select` / `unselect` options by name (case-insensitive, "Group/Option" when a name is in two groups), and `action` next, back, install (last page only) or cancel. Unknown, ambiguous or disabled options are refused before anything is clicked. Only for installs started by `install_mod`; refused while another window (e.g. the screenshot viewer) is on top. Works with FOMODs that have no options (MO2's "small install": only `install`), with a translated MO2 (the Next button's text is compared with MO2's own translations), and with option and group names holding "/" or "&". Two options of the same pick-one group in one call are refused. MO2's extraction progress window counts as still installing, never as a window to answer.
- New tool **`wait_for_install`** (47 tools).
- While an install is in progress, every other change is refused ("An install is in progress … Nothing was changed"), also between windows while files are copied. One install at a time. An installer that raises is reported as failed, never left running.
- The server instructions tell the AI to show each FOMOD page and choose only options the user approved in chat.
- New modules `fomod.py` (from the object names in MO2's `modorganizer-installer_fomod`) and `installs.py`; `MainThreadInvoker.post`.

## 0.28.0

- **Changes are refused while a window is open in MO2.** A live test with MO2's Settings window open showed that tools could still switch mods on and off: a modal window's event loop runs the plugin's queued calls, although MO2 blocks the user's own input to the main window. Every tool that changes something (`writes=True`, 15 tools) now checks `QApplication.activeModalWidget()` first and is refused with "A window is open in MO2 ("<title>"): answer or close it first, then try again. Nothing was changed." No backup is made then. For tools that run on MO2's thread the check runs again in the same job, right before the change. Reading tools keep working. This also protects an open install question or FOMOD installer from other changes. Idea from MO2 Agent Control 1.1.0. `wait_for_run` doesn't refresh MO2 while such a window is open (it says so in `note`). When MO2's thread is busy (profile switch, refresh) a change now fails with "MO2 is busy … Nothing was changed" instead of a bare TimeoutError. New module `dialogs.py`.

## 0.27.1

- `share_load_order` with `update`: send `_method=PATCH`, not `PUT`. The API docs say PUT, but the live site answers HTTP 405 ("Supported methods: GET, HEAD, PATCH, DELETE"). Found in the first live test, where creating a list with a token worked.

## 0.27.0

- New tool **`share_load_order`** (45 tools): uploads a profile backup to Load Order Library: `modlist.txt`, `plugins.txt`, `loadorder.txt` and the game INIs (`include_ini: false` leaves them out; `archives.txt` and `backup.json` are never sent). Without `backup` it first makes (or reuses) a fresh backup. Creates a new list, or with `update: <slug>` replaces one of your lists. Defaults: private, `expires` perm with a token or 24h anonymous, name "<profile> (mo2-mcp)". Skyrim SE only (game 4). Refused, with file and line, when a file holds a `\Users\` path, OneDrive, an email address or the Windows username; nothing is sent then.
- New setting **`lol_token`** (Settings > Plugins > Claude MCP Server). The token is only put in the request's `Authorization: Bearer` header: never logged, returned, written or put in an error.
- MCP annotations: `share_load_order` gets `openWorldHint: true` and is never marked read-only. A redirect from the site is refused, so the token can't follow it to another host. Anonymous lists can't be `perm` (they could never be deleted). Usernames are also found in INIs saved as ANSI (cp1252). The server instructions tell the AI to ask before sharing.
- New module `lol.py` (standard library `urllib`).

## 0.26.0

- **Profile backups before changes.** Before `set_mods_enabled`, `set_mod_priority`, `set_plugins_enabled`, `set_plugin_priority`, `create_separator`, `rename_mod`, `create_mod_from_overwrite`, `install_mod`, `loot_sort` or `run_executable` change anything, the plugin copies the profile's `modlist.txt`, `plugins.txt`, `loadorder.txt`, `archives.txt` and the game INIs (from the profile with local settings, otherwise from Documents) into `<profile>\mo2mcp_backups\<date time> <tool>\`, with `backup.json` (time, tool, profile, each file's size and SHA-256). The tool's answer names it in `_backup`. Nothing new is made when nothing changed since the newest backup; `dry_run` makes none; a backup that fails refuses the change. Backups are written via a `.partial` folder and never deleted or overwritten by the plugin. Idea from MO2 Agent Control 1.1.0 (no code taken).
- New tool **`backups`** (44 tools): lists the backups, or with `compare` shows what changed since one. A name that matches none or several backups is refused with the candidates.
- New module `backups.py`.

## 0.25.0

- `inspect_save` now reads the save's Papyrus block and adds **papyrus**: the Papyrus version, string count, how many scripts the save defines and how many script instances it holds; **top_scripts** (up to `max_scripts`, default 15) with each script's instance count and the mod giving its `.pex`; and **orphaned** (up to 50, then `orphaned_more`): scripts in the save with no `scripts\<name>.pex` in the Data folder any more, with their instance counts; `undefined: true` when only instances are left (no definition). Unreadable archives are listed, and a **warning** says not to clean when built-in scripts such as `ObjectReference` look orphaned (the Data folder was not read in full). The note points to ReSaver (FallrimTools) for cleaning, on a copy of the save first. A damaged Papyrus block gives `papyrus.error`; the rest of the answer is unchanged.
- `saves.py`: new `papyrus()` reads the string table, script definitions and script instances (SE layout, checked on 14 live saves). Every count must fit in the block and every index must point into the string table, or it is a `SaveError`. Instances of undefined scripts are counted; more than 10 % of them means a misread and is a `SaveError` too.

## 0.24.0

- New tool `inspect_save` (reads only): opens a Skyrim SE save (`.ess`) from the profile's saves folder (or the game's, without local saves) — the newest, or one whose file name contains `save`.
  - **save**: player, level, location, race, save number, game date, when it was saved, compression (none, zlib, LZ4).
  - **plugins**: plugins and light plugins the save uses that are not active now, marked `disabled` (plugin unticked), `mod disabled: <mod>` (its mod is switched off) or `not installed`; active plugins the save didn't have. Names compare without case. Load order is not compared (the game matches records by plugin name).
  - **sections**: every part of the uncompressed save with bytes and percent (Papyrus, change forms, form ID array, the global data blocks), biggest first; change forms by form type (count and bytes).
  - **skse_cosave_bytes** for the `.skse` co-save, and **recent**: the 10 newest saves from their headers.
- New module `saves.py` (no MO2 import): SE save header, plugin lists and section sizes (format from UESP, checked on live saves). Refuses non-SE saves, damaged files and claimed sizes over 512 MB, and never unpacks more than the save claims (`lz4.block_decompress` now stops at the expected size).

## 0.23.0

- New tool `snapshot` (writes only its own file): saves the build as a known-good state in `<profile>\mo2mcp_snapshots\<date> <name>.json.gz` (gzip JSON, about 3 MB for a 278,000-file build): every mod (on/off, version, Nexus id, order, separators), every plugin (on/off, M/L/Md flags, load order, file size and time) and the winner of every file in the virtual Data folder (mod, size, time). Names are unique; old snapshots are kept until deleted by hand. Optional `note`.
- New tool `diff_since` (reads only): what changed since a snapshot. Mods and plugins added, removed, switched on or off, updated (version), moved (relative order: adding one mod doesn't count every later mod as moved) and re-flagged; plugins changed on disk; files whose winner changed (grouped by old → new mod), added, removed or with new content (same mod, other size or time), grouped by mod with examples; and the generated outputs `check_outputs` now finds out of date. Without a name it lists the snapshots. Options `max_groups`, `examples`.
- `vfs.py`: every source now carries its file time (from the folder walk; for an archive entry, the archive's time). New module `snapshots.py` (no MO2 import).

## 0.22.0

- New tool `build_patch` (writes, only into xEdit's `Edit Scripts` folder):
  - **plan**: for records won by the plugins given in `winners`, every field an earlier plugin changed and the winner reverted (put back the master's value) is taken back from the last such plugin in load order. Overwritten fields (the winner's own changes) are left alone. One line per record in `Edit Scripts\mo2-mcp\<name>.txt`.
  - **faces**: NPC face data (head parts, tint layers, face morphs, skin and hair colour) must match the FaceGen meshes the game loads. It comes back only from a plugin whose mod provides the FaceGen mesh the game uses (generated output such as PGPatcher's, which only re-patches another mod's mesh, is looked past), and stays with the winner when another mod's FaceGen is used (listed under `kept`). An NPC without FaceGen gets its face built from the record, so the change comes back as usual.
  - **script**: the generic `Step - Apply Patch Plan.pas` (shipped with the plugin) builds the ESL-flagged patch from a plan in xEdit. It asks for the plan name, never saves, and reports records it can't find or that another plugin now wins.
  - **skipped**: fields without a verified xEdit path (repeating lists outside the table, models, effects, conditions, destruction, icons) LAND, NAVM, QUST, PERK, SCEN and PACK records, CELL and WRLD records and placed references (xEdit would copy their parent cell and world into the patch too), and records an earlier plugin deleted are skipped with a reason; a record with any skipped field is left out entirely.
  - **verify**: compares the saved patch with its plan, field by field (FormIDs through other master indexes, reordered lists and rounding count as equal), and reports missing or extra records, records the patch doesn't win, and plugins that change a record between the winner and the patch.
  - Filters as `record_conflicts`: `plugins`, `signatures`, `ignore`, `include_official`. Refuses to replace an existing plan without `overwrite`, or a script it didn't write.
- New module `patches.py` (no MO2 import): the field-group table (verified on the 21 Nov NPC patch), the plan format and the verify comparison. `records.Scanner.key()` names a record by master and object ID.

## 0.21.0

- New tool `check_interface`:
  - **menus**: every `.swf` the game sees, by the mod or archive that wins it, with its compression (none, zlib, LZMA), SWF version and class (base game, counted only; replaces the base game; new). Files that are not valid SWF are listed as unreadable.
  - **as3**: menus made for ActionScript 3, which Skyrim's Scaleform can't run.
  - **lost_skyui**: a menu built on SkyUI (exports `__Packages.skyui.*` or imports from a `skyui` folder) that another mod's copy, not built on SkyUI, now beats.
  - **fonts**: `interface/fontconfig.txt` — font libraries it loads that are missing, and `map` lines whose font no loaded library defines (case-insensitive).
  - **translations**: `interface/translations/*.txt` not in UTF-16 LE with a BOM (SkyUI and SKSE need it), and files more than one mod provides.
  - Filters: `mod` and `path` (glob), for the menus only.
- New modules (no MO2 import): `swf.py` reads SWF files (compression, version, exports, imports, fonts, ActionScript 3 flag; refuses headers claiming over 128 MB or too little for a SWF, and caps the LZMA dictionary at the file size), `interface.py` holds the SkyUI, fontconfig and translation checks.

## 0.20.0

- New tool `check_animations`:
  - **files**: every `.hkx` the game sees, by the mod or archive that wins it, with its format from the first 64 bytes. The formats are `se`; `le` (Oldrim 32-bit, crashes SE); `xml` (the game can't load it); `tagfile`; and `unknown`, which is listed as unreadable.
  - **classes**: base game (counted only), replaces the base game, new, OAR, DAR.
  - **oar**: OAR mod and submod folders with animations but no `config.json` (OAR skips them), and `config.json`/`user.json` files that are not valid JSON (a byte order mark counts as invalid: OAR can't read it).
  - **dar**: numbered `_CustomConditions` folders with animations but no `_conditions.txt`.
  - **pandora**: files listed in the output's `PreviousOutput.txt` that another mod now wins or that are gone, mod behavior files the output replaces, and whether USSEP's behavior fixes are lost (USSEP among them and `ussep` not ticked in the last run).
  - Filters: `mod` and `path` (glob).
- New module `animations.py` (no MO2 import): HKX header kinds, classes, OAR/DAR folder checks, Pandora's output list.

## 0.19.0

- New tool `check_scripts`, in three parts (`parts` picks some):
  - **overrides**: every `scripts\*.pex` more than one source provides, where the winning copy lacks properties, states or functions a losing copy has. Grouped by winner and loser. A missing property that winning plugin records still set is listed under `set_by_records`.
  - **properties**: every script property the winning records set (VMAD) that the winning script and its parents don't declare, and scripts records name that nothing provides. Grouped by plugin, with record examples.
  - **log**: errors and warnings in `Papyrus.0.log`, by script and the mod that wins it, with counts of stack dumps and suspended-stack warnings (the game's sign of script overload).
  - Base-game copies and Bethesda's own records are only counted unless `include_official`.
  - Scripts on quest aliases are not checked.
  - Record types that never carry scripts are skipped when reading plugins.
- New module `pex.py` (no MO2 import): reads compiled Papyrus scripts (name, parent, properties, states, functions).
- New module `scripts.py` (no MO2 import): the VMAD script list, declared properties through parents, comparing two copies of a script, and the Papyrus log.

## 0.18.0

- New tool `check_textures`: the header of every texture the game sees (loose and in BSAs) and, per mod or archive that wins them, the count, file size and estimated video memory (all mip levels; six faces for cubemaps), largest first. Flags: `uncompressed_large` (uncompressed and over 2048), `no_mipmaps` (over 256, not under `textures\interface\`), `not_power_of_two` (not interface), `normal_map_format` (a `_n`/`_msn` map in BC4/BC5 has only one or two channels). Tuned on the live build: only `textures\` is judged; generated LOD, terrain, facegen and flowmap textures and the base game's and Creation Club archives are counted but not flagged; BC1 normal maps are not flagged (vanilla stores normal maps without specular that way). Files that are not valid textures are listed. Filters `mod` and `path` (glob).
- New module `dds.py` (no MO2 import): DDS header reader with format names for legacy fourCCs and DX10/DXGI formats. A damaged header (size over 16384, array over 2048) is listed as unreadable; an impossible mip count is cut to what the size allows.
- `lz4.frame_decompress`, `bsa.read_file` and `vfs.read` take `limit`: only the first bytes are read or unpacked (a texture header from a compressed BSA no longer unpacks the whole file).

## 0.17.0

- New tool `inspect_nif`: what is inside a mesh, loose or in a BSA (compressed ones too). Format (Skyrim SE, or Skyrim LE that needs converting), block types, shape names, each shader with its type and main flags, and every texture with the mod that provides it or "missing". Markers for PBR textures, parallax and environment map + mask (a complex material if the mask has alpha). `source` reads another mod's or archive's copy.
- `missing_assets` also checks the textures inside meshes: for every mesh the winning records use, it reads the winning copy and reports texture paths nothing provides, grouped by the mod that ships the mesh. Meshes from the game's own archives are skipped (their textures are the base game's) unless `include_official`; generated LOD meshes are skipped; meshes that can't be read are listed. `nif_textures: false` turns it off. Tuned on the live build (281 → 120 references): archives of Bethesda's plugins (Creation Club) count as the base game; a missing texture the base game's own copy of the mesh also names is only counted (`vanilla_missing`); absolute and build-folder paths (`c:\...`, `...\data\textures\...`) are cut at the folder as the game does (record paths too); skin and face tint shaders are skipped (their textures come from the race at runtime).
- New module `nif.py` (no MO2 import): Skyrim SE (BS 100) and LE (BS 82-83) NIFs; header, block types, texture sets, lighting and effect shaders. Layouts from niftools' nif.xml (credited). `vfs.read` returns the bytes of any source of a file.

## 0.16.0

- New tool `missing_assets`: meshes and textures that the winning records of the load order ask for and that nothing in the virtual Data folder provides (loose files and BSAs both count, through the `file_winner` index). Fields read: `MODL`/`MOD2`-`MOD5`/`DMDL` (models), `ICON`/`MICO` (icons), `TX00`-`TX07` in texture sets, head-part `NAM1` (tri files), race `ANAM` (skeletons), projectile `NAM1` (muzzle flash), effect-shader textures. Grouped by the plugin that wins the record, with the number of record fields and of different files. `MODL` in armor (`ARMO`) and armor-addon (`ARMA`) records holds FormIDs, not a path, and is skipped. To keep noise out: paths Bethesda's own plugins also ask for are only counted (`vanilla_missing`), records Bethesda's plugins win are skipped unless `include_official`, and generated LOD, terrain and facegen paths are never reported. Textures inside NIFs come with the NIF reader in 0.17.0.
- New module `assets.py` (no MO2 import). `records.Scanner.keys` can leave record types out.
- A record with damaged compressed data no longer stops `record_conflicts` or `missing_assets`: it is read as empty and its plugin is listed under `unreadable` with the count.
- `record_conflicts` and `missing_assets` look up the plugin names given in `plugins`/`ignore` on MO2's GUI thread (before, `record_conflicts` did it from its worker thread).

## 0.15.0

- New tool `file_winner`: every source of a file in the virtual Data folder and which one wins, **including files inside BSAs** (MO2's own file origins only know loose files). Order, lowest to highest: the game's archives from `sResourceArchiveList`/`sResourceArchiveList2` (Skyrim.ini, or the SSE defaults), the archives of each active plugin in load order (`<Plugin>.bsa` and `<Plugin> - Textures.bsa`, the two SSE loads), loose files in the game's Data folder, loose files in enabled mods by priority, Overwrite. `*`/`?` globs list several files.
- New modules, used by the tools that come next: `lz4.py` (pure-Python LZ4 block and frame decoder), `bsa.py` (reads SSE v105 and LE v104 archives: file lists and single files, LZ4 or zlib; a truncated or corrupt archive is reported as unreadable instead of stopping the index) and `vfs.py` (the index of the virtual Data folder, built from a small snapshot of MO2's state, no MO2 import).

## 0.14.1

- `record_conflicts` reports far less noise. The first live run (370 plugins, about 8 seconds) listed 16,340 records with lost changes, most of them not real. Now ignored: unused bytes the game skips and plugins fill with leftovers (condition padding, cell grid flags, the 4th byte of cell lighting colours, NPC skill and weapon critical-data padding), cell region lists (XCLR) that only changed order, and positions/rotations of placed references that differ only by rounding (under 0.01). About 7,500 records remain, real conflicts such as landscape, water, sounds, object bounds and NPC records.

## 0.14.0

- New tool `record_conflicts`: finds record conflicts between the enabled plugins, like the conflict losers xEdit shows (new module `records.py`). For every record that two or more plugins override, the version that wins in game is compared with each earlier override, subrecord by subrecord. A change an earlier plugin made (it differs from the master's record) is lost when the winner has another value: **reverted** when the winner carries the master's original value (usually a missing patch, e.g. an old mod bringing back vanilla data over USSEP), **overwritten** when the winner has its own value (often intended). Results are grouped by loser and winner plugin, with counts per record type and example records with the lost fields. FormIDs that point to the same plugin through a different master index, lists whose items only changed order, and localized string IDs against text count as equal. Filters: `plugins` (only records these plugins touch), `signatures` (record types), `ignore` (leave plugins out), `include_official` (Bethesda's own files as losers too), `reverted_only`. It only reads files and never makes a patch.
- `_ResourcePack.esl` counts as one of Bethesda's own files, like the `cc*` files.

## 0.13.1

- `set_mod_priority` refreshes MO2 after moving a mod (closes #34). A move made through MO2's plugin API changes the order, but MO2 keeps showing the old winner of each conflicting file until the next refresh, so `file_origins`, `get_mod_conflicts` and the other checks gave old answers right after a move. `create_separator` and `create_mod_from_overwrite` refresh after placing a mod too. Enabling or disabling mods is not affected (MO2 updates that at once).

## 0.13.0

- New tool `read_crash_log` (closes #26): reads Crash Logger's `crash-*.log` from My Games (the newest, or the one named in `file`; new module `crashlog.py`). It shows the exception and the module it happened in, the thread's likely role, the probable call stack with each DLL mapped to the mod that provides it (the game and Windows, runtime and driver modules are marked, not blamed), the plugins and meshes/textures named in the relevant objects with the mods that provide them, and a short list of suspect mods scored by how early and how often they appear (first mod DLL in the probable stack 3, another probable frame or a named mesh/texture 2, each repeat in the probable stack, a stack-scan frame or a named plugin 1). Older crash logs are listed with their exception and first mod DLL, to see whether a crash repeats. It only reads files and does not guess fixes.

## 0.12.0

- New tool `loot_sort` (closes #25): sorts with the standalone LOOT configured in MO2's executables (binary `LOOT.exe`, or a title you give), never MO2's built-in sort. It starts LOOT through the VFS with the configured arguments plus LOOT's documented `--auto-sort` option (sort, apply, quit), waits, refreshes MO2 and compares the load order before and after (new module `loot.py`): only the plugins that changed place are listed. It adds LOOT's messages for enabled plugins (from LOOT's own `old_messages.json`, links kept readable) and warnings or errors from `LOOTDebugLog.txt`. `dry_run` sorts nothing and shows LOOT's last messages and what its last sort moved (from LOOT's backup of the previous order). If LOOT's "Sorting made no changes" dialog is turned on, LOOT waits at that dialog instead of quitting; the tool notices this from LOOT's settings and debug log and says so instead of waiting for the timeout. Changing the load order counts as a write, so it is refused while another program started by the plugin runs.

## 0.11.0

- `read_log` reads the logs of tools run through MO2 (closes #24, new module `toollogs.py`): `dyndolod`, `texgen`, `xlodgen` and `xedit` (found next to the executables configured in MO2, or in their `Logs` folder; debug logs skipped), `pandora` (`Engine.log` in the enabled Pandora output mod), `loot` (`LOOTDebugLog.txt`) and `skse` with `name` for any SKSE plugin's log in My Games (without a name it lists them). xEdit-based tools append every run to one file, so only the last session is shown unless `session=false`. For xEdit it also lists what Quick Auto Clean removed and saved; for DynDOLOD it points to DynDOLOD's own summary of log messages with its topics, and for all of these to a `bugreport.txt` if one exists. New option `problems_only` keeps warnings and errors.

## 0.10.0

- New tool `check_community_shaders` (closes #23): which mod provides `CommunityShaders.dll` and which other mods carry a copy, every `Shaders/Features/*.ini` in the enabled mods with its `[Info] Version` and the winning mod, and a problem when a separate feature mod overrides the version that comes with the core (a common leftover after moving to the all-in-one download). From `CommunityShaders.log` (new module `cshaders.py`, matching the messages in Community Shaders' own source): the core version and each feature's status at the last game start (loaded, not installed, disabled at boot, old version, obsolete, unknown), plus its warnings and errors. Also lists shader cache folders and notes when they are older than the installed DLL. `problems_only` keeps the features that need a look.

## 0.9.0

- New tool `check_outputs` (closes #22): is generated output out of date? Output mods are found by name (containing "Output", or the names given) and recognized by their content as Pandora, PGPatcher, xLODGen, TexGen or DynDOLOD output (new module `outputs.py`). For each: when it was made (its newest file), the enabled mods with files that matter to that tool and are newer than it (with a count and examples; plugins count for xLODGen and DynDOLOD only when they hold worldspace or LOD object records, which `plugin_header`'s reader now also reports), whether the profile's mod list or load order was saved since, masters of its plugins that are no longer enabled, the plugins loading after them, and for Pandora the patches ticked in its last run compared with the ones installed now. A later step's output never makes an earlier step stale (TexGen output newer than PGPatcher's is fine), and files written within five minutes of the output count as the same run. It compares file times only and never reruns anything.

## 0.8.0

- New tool `plugin_header` (closes #19): reads plugin files directly (new module `espm.py`, record headers only, so a whole load order takes seconds) and reports flags, header version, masters, record and new-record counts, the new FormID range and a light-plugin verdict: `already_light`, `flag_as_is` (no new records, or all in the light range), `needs_header_171`, `needs_compacting` (with the enabled plugins that use it as a master) or `too_many`, plus a caution for new cells or worldspaces. Without names it checks every enabled full plugin except Bethesda's own and counts full plugin slots; `candidates_only` keeps the ones that need no FormID changes. It never changes a file.

## 0.7.0

- New tool `list_skse_plugins` (closes #18): every `SKSE/Plugins/*.dll` in the mods folder and the game's Data folder, with its mod and whether that mod is enabled, whether another mod's copy wins, and whether it loaded in the last game start. The last part comes from SKSE's own `skse64.log` (in My Games), which SKSE 2.3 writes per DLL with the plugin's name and version or the reason it was not loaded. Also shows each DLL's file version and lists DLLs in the log that no mod provides. Filters: text, `enabled_only`, `problems_only`.

## 0.6.0

- New tool `list_notifications` (closes #4, with `read_log` from 0.2.0): MO2's notifications, the list behind the warning-triangle button, with each problem's details and whether MO2 offers a guided fix. MO2 gives plugins no access to that list, so the tool opens MO2's own notifications window, reads it and closes it again; you may see it flash. It does nothing when MO2 counts no notifications, and refuses while another dialog is open or MO2 is locked.

## 0.5.0

- New tools `list_profiles` and `switch_profile` (closes #3). MO2's plugin API has no way to change profiles, so `switch_profile` selects the profile in MO2's own profile box, which runs MO2's normal switch: it saves the current lists, activates the profile and refreshes. The `<Manage...>` entry is never selected, and the switch is refused while the box is locked (MO2 locks it while a program it started is running) or while a program started with `run_executable` is running.

## 0.4.0

- New tool `create_mod_from_overwrite` (closes #1): moves what is in Overwrite into a new mod (enabled and optionally placed with `after`/`priority`) or, with `into_existing=true`, into an existing mod such as an xEdit output mod. `only` moves just some top-level folders, `dry_run` lists what would move without moving anything, and replacing a file in an existing mod needs `replace_files=true`. Files are moved, never deleted; folders the move leaves empty are removed. Refused while a program started with `run_executable` is still running.

## 0.3.1

- `wait_for_download` finds a finished download by its `.meta` file instead of MO2's download id (#13).

## 0.3.0

- New tools `download_mod` and `wait_for_download`: download a Nexus file through MO2's own Nexus login (#12).

## 0.2.1

- `get_mod` leaves out files and folders MO2 hides (`.mohidden`), counts them in `hidden_by_mo2`, and lists them under `hidden_files` with `list_files`. `get_mod_conflicts` also skips hidden folders, not only hidden files.
- A wrong, missing or unknown argument now comes back as a tool error (`isError`) the AI can read and fix, instead of a protocol error. An unknown tool name is still a protocol error, as MCP requires.
- Both ideas come from houseCARL 2.2.0.

## 0.2.0

- New tools: `create_separator`, `rename_mod`, `get_mod_conflicts`, `read_log` (closes #2, #5; #4 in part).
- `refresh` and `wait_for_run` now wait until MO2 has finished refreshing.
- Approach for these follows Antiarc123's MCP - MO2 (credited in the README).

## 0.1.0

- First release: 15 tools, PowerShell stdio bridge, token/Host/Origin checks, install confirmation dialog, end-to-end test and CI.
