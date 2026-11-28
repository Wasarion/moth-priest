# A panel of our own, and the token out of MO2's settings (0.55.0)

From the look review of the plugin inside MO2 (28 Nov 2026). Third of three changes.

## Why

- A new user has to find and edit their AI app's config by hand, with a path they must work out themselves.
- MO2 lists the plugin's settings as raw names (`ask_before_downloads = true`).
- MO2 shows every plugin setting as plain text and stores it in `ModOrganizer.ini`. The Load Order Library token was one of those settings: it showed in a screenshot of the Settings window during the review, and people post that ini file when they ask for help.
- The Moth Priest tab could not be filtered.

## Goals

- One place in MO2 that says how to connect, with the exact text for this PC.
- Settings in plain words.
- The token out of sight and out of MO2's settings, without the user having to do anything.

Not goals: encrypting the token (it lies in the user's own profile, like the connection token); moving the other settings out of MO2 (they are not secret, and MO2's own list keeps working).

## Approaches

1. **A tool plugin that opens a panel** (chosen). MO2 fills its Tools menu from plugins of the kind `IPluginTool`. A second, tiny plugin (`PanelTool`, with the main plugin as its master) adds the entry; the panel is a normal Qt window of ours. The MO2-native place, and found without any explanation.
2. **Only the status light's menu and a button in the tab.** No second plugin, but hard to find for someone who has just installed it. Kept as extra ways in.
3. **Leave the settings in MO2's list and only add a Connect window.** Does nothing for the token.

## Design

- **`keep.py`**: a small JSON file for what the user wants kept outside MO2's settings, today only `lol_token`. `%LOCALAPPDATA%\Moth Priest\kept.json` (one per Windows account, shared by all MO2 installs); without LOCALAPPDATA (the tests) `kept.local.json` next to the plugin, which is git-ignored and never goes into the release zip. Reading never fails (a missing or broken file reads as nothing); writing raises `OSError`.
- **The move** (`McpPlugin._move_token`, at every start): a token found in MO2's `lol_token` setting is put into the store (unless the store already has one, which wins) and the setting is emptied. If anything fails, the setting is left alone, and `share_load_order` still reads it as a fallback. The setting stays declared, with a description that says where the token lives now, so that it can be emptied and so that a token typed there later is moved too. No log line holds the token.
- **`panelui.py`**: `Panel` (not modal, one instance). Header: the moth, name and version, the server's state. Page "Connect": `connect_text(bridge)` (JSON made with `json.dumps`, so the backslashes are right), Copy, and a line for other MCP clients. Page "Settings": three tick boxes, port, extra instructions, Papyrus Analyzer with Browse, and the token field. The panel gets `Values` with `has_token` only: the token itself never reaches it. `changes()` gives only what differs; `save` (in `plugin.py`) writes them with `setPluginSetting`, and a new token with `keep.put`.
- **`PanelTool`** (`plugin.py`) and `createPlugins()` (`__init__.py`): MO2 is handed both plugins. `display()` calls `McpPlugin.show_panel()`.
- **`statusui.py`**: above the rows a filter box, "Only problems" and a "Settings and connect…" button; the light gets a right-click menu; the dock carries the moth as its icon.
- The suggested server name is `moth-priest` (was `mo2` in the README). It is only a name in the user's AI app; existing entries keep working.

## Tests

In `tests/test_e2e.py`: the store (empty, broken file, put, remove); the move (moved, store wins, store not writable, nothing logged); the Connect text parses and holds the path; the real panel off-screen (pages, values shown, not modal, nothing changed at first, Save writes only changes, the token never shown, remove, port note, Copy); `createPlugins` and the tool entry; the tab's filter and "Only problems"; the light's menu.

## Not tested here (only in MO2)

- Whether MO2 2.5.2 takes `createPlugins()` and shows the entry in its Tools menu with the icon.
- Whether `setPluginSetting` empties `lol_token` in MO2's Settings window and in `ModOrganizer.ini`.
- Whether MO2 shows a dock's icon on its tab.
- The panel's look in MO2.
