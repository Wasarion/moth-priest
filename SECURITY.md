# Security

## What this plugin can do

While MO2 is running with the plugin enabled, anything that can talk to it can enable, disable and reorder mods and plugins, refresh MO2, and move files from Overwrite into mods. It can also ask for the actions below, but each of them needs your Yes in a window in MO2 that only you can answer:

- installing an archive,
- downloading a file from Nexus (setting `ask_before_downloads`, on by default),
- uploading your load order to Load Order Library (always asked),
- starting a program the AI names (setting `ask_before_programs`, on by default). Only programs in MO2's own list of executables can be started at all; a path to any other program is refused. With the setting off, a start with arguments or a working folder chosen by the AI is still asked about,
- replacing files that are already in a mod, and compiling scripts into a mod you downloaded (always asked).

With the setting `read_only` on, everything that changes, downloads or uploads, and every start of a program the AI names, is refused.

Three tools start a fixed program without asking, because the program is not the AI's choice: `compile_papyrus` (the game's script compiler, on your own mods), `decompile_papyrus` and `lint_papyrus` (Papyrus Analyzer, from the path in your settings).

A program in MO2's list is trusted by its path. If that path lies inside the game's virtual Data folder (a tool installed as a mod), an enabled mod that provides the same file would be started in its place.

### Text the AI reads

The AI reads text that other people wrote: mod pages on Nexus, mod names and notes, installer pages, logs. Such text can try to give the AI instructions ("prompt injection"). The questions above exist for that reason: whatever the AI has been told, the risky actions wait for you. If you switch `ask_before_programs` or `ask_before_downloads` off, or press "don't ask again", you take that check away for programs from MO2's list or for downloads.

## How it is protected

- The HTTP server binds to `127.0.0.1` only and is never reachable from the network.
- Every request needs a 256-bit random token stored in `connection.json` next to the plugin (compared in constant time).
- Requests must use a `127.0.0.1`/`localhost` `Host` header (blocks DNS rebinding) and must not carry a browser `Origin` header (blocks web pages).
- Request bodies are limited to 1 MiB.
- Mod installs, downloads, uploads and program starts require your confirmation in MO2 (see above).

The trust boundary is your Windows user account: a program running as you can read `connection.json`, just as it could edit MO2's files directly.

### Files from mods

The reading tools open files that came with mods: archives, plugins, meshes, scripts, DLLs, saves. They are read inside MO2's process, with limits so that a file made to cause trouble can't fill the memory or keep MO2 busy: nothing is unpacked past the size it states, archive names that point outside the archive are ignored, and tables of absurd size are refused.

## Never commit

`mo2_mcp/connection.json` (your token) and `mo2_mcp/tools.json`. Both are in `.gitignore`. If you ever leaked a token, delete `connection.json` and restart MO2 to get a new one.

## Reporting a vulnerability

Please use GitHub's private reporting (**Security → Report a vulnerability**) instead of a public issue. You will get an answer as soon as possible.
