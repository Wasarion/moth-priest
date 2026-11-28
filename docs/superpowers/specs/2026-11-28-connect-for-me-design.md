# "Connect the Claude app for me" (0.56.0)

## Why

The fresh-install test on 28 Nov 2026 (portable MO2 2.5.2, Moth Priest installed from the release zip by following INSTALL.txt) went smoothly up to connecting the AI app. Pasting the Connect lines into the Claude app's `claude_desktop_config.json` failed twice: first something went wrong, then one comma too many after the last entry. A broken file makes the Claude app ignore all of it (its other servers and the folder access too). Mercury71: "For regular users code like this makes no sense when looking at it." The help text also named a menu path (Settings → Developer → Edit Config) that his app version doesn't have (it is Settings → Desktop app → Extensions).

## Goals

- A Claude app user never edits JSON.
- Another program's settings are changed only with the user's Yes, only where needed, with a way back.

Not goals: writing other AI apps' settings (their formats and places differ; they keep the Copy text).

## Approaches

1. **A button in the panel that edits the file safely** (chosen).
2. **An MCP bundle (.mcpb / extension) the Claude app installs.** No JSON at all, but it would make Moth Priest a Claude-specific package, and the bridge path differs per MO2 install. Possible later.
3. **Better instructions only.** The test showed that even careful instructions fail at the comma.

## Design

- `clientconfig.py` (no Qt, no mobase): `find(env)` looks in `%APPDATA%\Claude` and `%LOCALAPPDATA%\Claude-Data\claude_*` (only that depth: the Store app has another copy deeper down, under `rpm`), takes the newest existing file, else offers the normal app's folder, else None. `plan(path, bridge)` reads (BOM allowed), refuses a file it can't parse or whose shape is unexpected, says "already" when any entry's args hold this bridge path (Windows path comparison: case and separators aside), else adds `moth-priest` (or `moth-priest-2`, … when that name starts another bridge) at the end of `mcpServers` and keeps all other keys in order. `write(plan)` copies the file to `<file>.<yyyymmdd-hhmmss>.moth-priest-backup`, writes the new text beside it and moves it into place.
- `panelui.py`: the Connect page now starts with the Claude app and the button; the result line says what happened (done + backup + restart the app, already connected, nothing changed and why, no Claude app found). The question uses the plugin's own question window. Pages scroll.
- The AI can't trigger this: it is only a button.

## Tests

`tests/test_e2e.py`: finding the file (normal, Store, none, the deeper copy ignored, newest wins); the plan (added with everything else kept, letters like ü, order; already connected under the same or another name; a second name when `moth-priest` is taken; broken file and odd shapes refused and untouched; new file; BOM); the write (backup equals the old file, result parses); the panel's button (asks first, No changes nothing, Yes adds, a second click says already connected).

## Not tested here

The real Claude app reading a file written this way, and whether a running app overwrites it (it did not when the same edit was made by hand while the app ran): tried live after the update.
