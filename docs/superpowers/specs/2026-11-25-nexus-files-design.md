# nexus_files: a mod's Nexus files, without a key (short design)

## Intent
`download_mod` needs a Nexus file ID. Claude can't read a mod's Files tab: Nexus hides it from a browser that isn't signed in, so Wasarion had to copy links by hand. `nexus_files` looks the IDs up itself.

## Goals
- One call gives a mod's Nexus details and its files, with file IDs ready for `download_mod`.
- It also says which installed MO2 mods come from that Nexus mod, and their version, so an update is easy to spot.

## Non-goals
- Checking every installed mod for updates. That may come in a later PR.
- Downloading. That stays in `download_mod`, with the user's OK per file.
- Anything that needs a Nexus account: endorsements, tracking, collections.

## Anti-goals
- The plugin must never read, store or send the Nexus API key. This design uses none.

## Approaches
- **A. Nexus's public GraphQL API v2, no key (picked by Wasarion, 25 Nov).** One POST to `https://api.nexusmods.com/v2/graphql` with Python's `urllib`. Tested from the PC on 25 Nov: `game(domainName)` gives the game ID (1704 for Skyrim SE), `legacyMods(ids)` gives the mod's details, and `modFiles(modId, gameId)` gives every file. An unknown mod returns an empty list, not an error.
- B. MO2's own Nexus bridge (`IOrganizer.createNexusBridge()`). It gives the mod's details, but Python can't receive its file list: connecting `filesAvailable` fails with "C++ type 'QList<ModRepositoryFileInfo*>' is not supported as a signal argument type" (spike, 25 Nov). It would still need A for the files, so it's not used.
- C. The user signs in to Nexus in the built-in browser, and Claude reads the Files tab. That's not a tool and depends on page layout.

## Design
- **Tool `nexus_files`**, arguments `mod_id` (required) and `all` (boolean, default false).
- **Result:**
  - `mod`: id, name, version, author, summary, status, last update and page URL.
  - `files`: file_id, name, version, category, size in MB, upload date and description (cut to 200 characters). They are ordered by category (main, update, optional, miscellaneous), newest first within each.
  - Old and archived files are left out unless `all` is true; their number is given as `hidden_old`.
  - `installed`: the MO2 mods with this Nexus ID, with their version and installed file ID from meta.ini, and whether each is enabled in the active profile.
- **Game:** the domain comes from `managedGame().gameNexusName()`, and its game ID is looked up once per MO2 session.
- **Threads:** the tool runs off the GUI thread. Only the mobase reads (game name, installed mods) go through `self.invoke`.
- **Errors**, each a plain `ToolError`:
  - no network or an HTTP error;
  - errors returned by GraphQL;
  - a mod that isn't found ("No Nexus mod <id> for <game>").
- **Annotations:** `open_world=True` (it reaches a website) and not `writes`. Its description says it only reads public Nexus data, uses no key and needs no account. No separate OK is needed before each lookup: it is read-only and the mod is the one already being discussed.
- **Code:**
  - New module `nexus.py`: query texts, plus shaping the GraphQL answer into the result.
  - In `tools.py`: the HTTP call goes through one replaceable method, so tests can feed answers without the network.
  - `download_mod`'s description now says "get file_id with nexus_files".
- **Version:** 0.39.0, 57 tools. README gets a tool row and a safety line. The spike's `nexus_probe` tool isn't merged.

## Left to the builder
- Exact field names in the result, and the user agent string (`mo2-mcp/<version>`).
- The size of `hidden_old`.
- Test fixtures, which come from the real answers seen on 25 Nov.
