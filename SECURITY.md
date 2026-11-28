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
- Every request needs a 256-bit random token (compared in constant time). The token is made anew every time MO2 starts, so one from an earlier run opens nothing. It is kept, together with the port, in `%LOCALAPPDATA%\Moth Priest`, inside your own Windows profile, which other accounts on the PC can't read (administrator accounts can read everything on a PC). `connection.json` next to the plugin only says where that file is, and both files are removed when MO2 closes.
- On Windows the port (`127.0.0.1:<port>`, the address the bridge uses) is taken for MO2's process alone, so no other program can listen on it beside MO2.
- The bridge checks who is on the port before it sends anything. It sends a random number and goes on only if the answer carries a keyed hash of that number, which takes the token to make. A program that has got hold of the port (after a crash of MO2, for one) can't make it: it is sent neither the token nor the AI's message, and the AI is told that MO2 is not reachable. The answer to every message is checked the same way. The bridge takes the port and the token only from the file in your profile, so a changed `connection.json` can't send it elsewhere.
- A caller has 15 seconds to send its whole request and each connection serves one request, so a stuck or half-sent request is dropped. At most 32 connections are served at a time. This keeps forgotten connections from piling up; it does not stop a program on your PC that keeps opening new ones from keeping the server busy while it runs. Such a program gets no access, it can only be in the way.
- Requests must use a `127.0.0.1`/`localhost` `Host` header (blocks DNS rebinding) and must not carry a browser `Origin` header (blocks web pages).
- Request bodies are limited to 1 MiB.
- Mod installs, downloads, uploads and program starts require your confirmation in MO2 (see above).

The trust boundary is your Windows user account: a program running as you can read the token, just as it could edit MO2's files directly.

One thing the plugin can't protect is its own folder. If MO2 is installed where other accounts on the PC may write (a folder made directly under `C:\` or on another drive often is), such an account could change the plugin's files, or any other file of MO2. On a PC you share with people you don't trust, keep MO2 in a folder only you can write to.

### The Claude app's settings

"Connect the Claude app for me" (Tools → Moth Priest → Connect) writes into another program's settings file, `claude_desktop_config.json`. It does so only after you say Yes in MO2, changes only the app's list of MCP servers, keeps everything else, makes a backup copy next to the file first, and never touches a file it can't read (it says so instead). The AI can't press this button: no tool does it.

### Your Load Order Library token

The token is kept in `%LOCALAPPDATA%\Moth Priest\kept.json`, in your own Windows profile, not in MO2's settings: MO2 shows every plugin setting as plain text in its Settings window and writes it to `ModOrganizer.ini`, a file people post when they ask for help. Moth Priest's panel takes a new token but never shows a saved one. No tool returns the token, and it is sent only to Load Order Library, in the request's `Authorization` header.

### Files from mods

The reading tools open files that came with mods: archives, plugins, meshes, scripts, DLLs, saves. They are read inside MO2's process, with limits so that a file made to cause trouble can't fill the memory or keep MO2 busy: nothing is unpacked past the size it states, archive names that point outside the archive are ignored, and tables of absurd size are refused.

## Never commit

`mo2_mcp/connection.json` (it names a folder in your Windows profile), `mo2_mcp/connection.secret.json`, `mo2_mcp/kept.local.json` and `mo2_mcp/tools.json`. All are in `.gitignore`. A token that leaked stops working the next time MO2 starts.

## Reporting a vulnerability

Please use GitHub's private reporting (**Security → Report a vulnerability**) instead of a public issue. You will get an answer as soon as possible.
