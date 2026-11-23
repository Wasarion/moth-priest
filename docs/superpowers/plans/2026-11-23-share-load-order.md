# Share a backup on Load Order Library (PR 13, v0.27.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new tool, `share_load_order`, uploads one of the profile backups (PR 12) to Load Order Library. It creates a new list, or updates one of the user's own lists. The user's API token stays in an MO2 plugin setting, which the plugin reads and never shows.

**Architecture:**
- **`lol.py`** (new, standard library only):
  - builds the multipart body;
  - sends it with `urllib.request`;
  - scans the files for personal paths before anything is sent.
- **`tools.py`** has the `share_load_order` tool.
- **`plugin.py`** has the new setting `lol_token` (default empty).
- **`mcp.py`**: `Tool` gets `open_world: bool`, which becomes the MCP `openWorldHint`.

**Facts from the live test (23 Nov 18:33, anonymous):**
- **Creating a list:** `POST https://api.loadorderlibrary.com/v1/lists`, multipart, header `Accept: application/json`.
- **Fields:** `name`, `game=4` (TESV Skyrim SE, from `GET /v1/games`), `description`, `private=1`, `expires=3h`, and `files[]` once per file.
- **The answer:** HTTP 201 with `data.slug`, `data.private`, `data.expires`, and `data.files[].clean_name`.
- **Files accepted:** `modlist.txt`, `plugins.txt`, `loadorder.txt`, `skyrim.ini`, `skyrimprefs.ini`, `skyrimcustom.ini`.
- **The web page** is `https://loadorderlibrary.com/lists/<slug>`.

**From the API docs (not yet tried live):**
- **The token** goes in `Authorization: Bearer <token>`. The update page shows the header without "Bearer", so the live test settles which one works.
- **Updating a list:** `POST /v1/lists/{slug}` with `_method=PUT`. Every field has to be sent again, because "Updating a list effectively replaces it".
- **Expiry values:** `3h`, `24h`, `3d`, `1w`, `perm`. With a token the default is `perm`; anonymous lists default to `24h`.
- **The testing server** in the docs (`testingapi.…`) does not exist (no DNS), so tests use a local fake server.

## Global Constraints

- Standard library + `mobase` + PyQt6 only (`urllib.request`, no `requests`).
- `mobase` is used only through `self.invoke`.
- **The token is never logged, returned, put in an error or written to a file by the plugin.**
- Log with f-strings; no personal paths in the repo.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.27.0: `plugin.py`, README (new row, a token section, tool count 45), CHANGELOG.

## Rulings made while planning

1. **What gets sent:** the backup's `modlist.txt`, `plugins.txt`, `loadorder.txt` and the INIs, when present. `include_ini: false` leaves the INIs out. `archives.txt` and `backup.json` are never sent.
2. **Which backup:** the `backup` argument names one, by full name or a unique start, as in `backups compare`. Without it the tool first makes a fresh backup through `backup_now("share_load_order")`. Since a fresh backup isn't made when nothing changed, this shares the current state without piling up folders.
3. **The personal-path check:** before anything is sent, every file is searched (case-insensitive) for:
   - the Windows username (`USERNAME`) as a whole word;
   - `\Users\` and `/Users/`;
   - `OneDrive`;
   - an email address.

   Any hit refuses the upload with the file, line number and kind of hit, but not the text itself. `allow_paths` does not exist: the user removes the hit and shares again.
4. **Creating or updating:**
   - with `update: "<slug>"`, the tool updates that list (needs the token);
   - otherwise it creates a new list.
5. **Defaults:**
   - `name`: "<profile> (mo2-mcp)".
   - `description`: "Shared from MO2 with mo2-mcp, backup <name>.".
   - `private`: true.
   - `expires`: "perm" with a token, "24h" without one.
   - `game`: 4 when the managed game is Skyrim Special Edition. Any other game is refused for now, because only game 4 has been checked.
6. **Without a token** the tool uploads anonymously. The answer says the list can't be changed or deleted and expires as set. An `update` without a token is refused.
7. **Flags:** `writes=False`, `open_world=True`, `main_thread=False`, `timeout=180`.
   - `writes=False` because it changes nothing in MO2, so it isn't blocked while a program runs.
   - `open_world=True` makes `readOnlyHint` false as well, so an AI client doesn't treat it as safe to call without asking. The tool description says "always ask the user first, naming the list and the files".
8. **Errors:** an HTTP error becomes a `ToolError` with the status and the site's `message`. A 401 adds "check the lol_token setting". A network error says so. Neither contains the token.
9. **The answer:** `slug`, `page` (the web address), `api`, `private`, `expires`, `files_sent`, `backup`, `anonymous`, and `updated` or `created`.

## Review Focus

1. **The token never leaks:** not into an error (check every `raise`), the log, the answer, an exception's `repr`, or `urllib`'s own error text, which can include the request headers.
2. **A hit in a file refuses the whole upload:** none of the files is sent, and nothing is sent part-way.
3. **The multipart body:** file names with spaces, non-ASCII mod names (UTF-8 bytes), CRLF inside files kept, and a boundary that can't appear in the file data (random, and checked).
4. **An `update` slug** with `/`, `..` or spaces: refused before any request (`^[a-z0-9-]+$`).
5. **The fake-server tests** must not reach the real site. The API base URL is a module constant (`lol.API`) that the tests set to a local server.

---

### Task 1: `lol.py`

**Files:** create `mo2_mcp/lol.py`; tests in `tests/test_e2e.py` (pure section, with a local `http.server` fake on 127.0.0.1)

**Interfaces:**
- `API = "https://api.loadorderlibrary.com/v1"`, `SITE = "https://loadorderlibrary.com/lists/"`
- `SKYRIM_SE = 4`, `EXPIRES = ("3h", "24h", "3d", "1w", "perm")`, `SHARED = ("modlist.txt", "plugins.txt", "loadorder.txt")`, `INIS = ("skyrim.ini", "skyrimprefs.ini", "skyrimcustom.ini")`
- `class LolError(Exception)`: its message never holds the token.
- `def pick(folder: str, include_ini: bool) -> list[str]`: the files to send (Ruling 1), names matched case-insensitively.
- `def personal_hits(paths: list[str], username: str) -> list[str]`: lines such as `"plugins.txt line 12: username"` (Ruling 3).
- `def multipart(fields: list[tuple[str, str]], files: list[str]) -> tuple[bytes, str]`: the body and its content type.
- `def send(fields: list[tuple[str, str]], files: list[str], token: str = "", slug: str = "", timeout: float = 60) -> dict`: POST to `API/lists` or `API/lists/<slug>` (adding `_method=PUT`). Returns the decoded `data`, or raises `LolError` (Ruling 8).

- [ ] **Step 1: Failing tests** against a fake server that records each request:
  - `pick` with and without the INIs, never `archives.txt` or `backup.json`;
  - `personal_hits`: finds the username (whole word only, so "someuserX" isn't a hit), `C:\Users\`, `OneDrive` and an email; gives nothing on a clean file;
  - `multipart`: round-trips through `email.parser`, with a non-ASCII file name and CRLF content kept;
  - `send` creates a list:
    - the fake sees `Accept`, no `Authorization` when there's no token, the fields and three `files[]` parts;
    - `send` returns `data`;
  - `send` with a token and a slug: the fake sees `Authorization: Bearer …`, `_method=PUT` and the `/lists/<slug>` path;
  - a fake 401 → `LolError` naming the token setting, whose text and repr don't hold the token;
  - a 422 → `LolError` with the site's message;
  - the fake server unreachable → `LolError` saying the network failed;
  - a slug with `/` → `LolError` before any request.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run both checks; expect PASS**
- [ ] **Step 5: Commit** `lol.py: upload a backup to Load Order Library`

### Task 2: the `share_load_order` tool and the `lol_token` setting (v0.27.0)

**Files:** `mo2_mcp/mcp.py` (`open_world`), `mo2_mcp/plugin.py` (setting), `mo2_mcp/tools.py`, `README.md`, `CHANGELOG.md`, `tests/test_e2e.py` (MCP section)

**Interfaces:**
- `Tool.open_world: bool = False`. In the annotations: `"openWorldHint": self.open_world`, and `"readOnlyHint": not self.writes and not self.open_world`.
- The setting: `mobase.PluginSetting("lol_token", "Load Order Library API token for share_load_order (leave empty for anonymous uploads). Never shown to the AI.", "")`
- The tool's arguments: `{"backup": s, "name": s, "description": s, "update": s, "private": b, "expires": {"enum": [...]}, "include_ini": b}`.

- [ ] **Step 1: Failing e2e tests**, with `lol.API` pointed at the fake server and the fake organizer's `pluginSetting` returning a test token:
  - a share without `backup` makes or reuses a backup and creates a list, and the answer has `page`, `slug`, `files_sent` and `private: true`;
  - the token is nowhere in the answer, the tool's error text or the plugin log;
  - `update` with the token sends `_method=PUT` to `/lists/<slug>`;
  - with no token, `update` is refused and a plain share goes out anonymously (`anonymous: true`, expires `24h`);
  - a backup holding `C:\Users\Tester\` is refused with the file and line, and the fake gets no request;
  - a managed game other than Skyrim SE is refused;
  - `tools/list` has 45 tools, and `share_load_order` has `openWorldHint: true` and `readOnlyHint: false`.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Version, README (row, a short "Sharing on Load Order Library" section on where to put the token), CHANGELOG**; run both checks.
- [ ] **Step 5: Commit** `share_load_order: upload a backup to Load Order Library (v0.27.0)`

### Task 3: live test (needs the user; publishing is his call)

- [ ] **Step 1:** After merge, an MO2 restart, and the user entering his token in MO2 (Settings → Plugins → Claude MCP → `lol_token`). With his OK on the name and files, share the newest backup as a private list named "Step Guide 3.0 test build (mo2-mcp)", `expires: "3h"`. Expected: `created`, `anonymous: false`, the list under his account.
- [ ] **Step 2:** With his OK, update that list by its slug (`update`). Expected: `updated`, same slug. This settles the Bearer header question.
- [ ] **Step 3:** The user decides whether to keep the list or delete it on the site.
