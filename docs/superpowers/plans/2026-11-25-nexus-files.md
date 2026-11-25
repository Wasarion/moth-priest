# nexus_files Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool `nexus_files(mod_id, all)` that returns a Nexus mod's details and file IDs from Nexus's public GraphQL API (no key), plus the installed MO2 mods from that Nexus page.

**Architecture:** A new pure module `mo2_mcp/nexus.py` does the HTTP POST and shapes the answer. `tools.py` adds the tool: it reads the game's Nexus domain and the installed mods on MO2's GUI thread (`self.invoke`), and calls `nexus.py` on the worker thread.

**Tech Stack:** Python stdlib (`urllib.request`, `json`, `configparser`), mobase, PyQt6 (tests only, offscreen).

**Spec:** `docs/superpowers/specs/2026-11-25-nexus-files-design.md`

## Global Constraints
- Stdlib, mobase and PyQt6 only. No Nexus API key anywhere: no `apikey` header, nothing read from MO2's settings.
- Endpoint `https://api.nexusmods.com/v2/graphql`, POST JSON `{"query": ..., "variables": ...}`, header `User-Agent: mo2-mcp/<VERSION>`, timeout 20 s.
- mobase calls only on the GUI thread (`self.invoke`); the tool itself is `main_thread=False`, `open_world=True`, not `writes`.
- f-string logging. No personal paths in errors.
- Version 0.39.0; tools/list has 57 tools.
- Checks: `pyright` and `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py`.

## Review Focus
1. Nexus is unreachable or slow: a clear ToolError within about 20 s, and MO2's GUI never waits on the network.
2. Nexus answers HTTP 200 with `errors` (e.g. a bad game ID): a ToolError carrying the first message, not a crash on missing `data`.
3. A mod ID that doesn't exist: `legacyMods` has no node and `modFiles` is `[]`. Expect "No Nexus mod <id> for <game>", not an empty success.
4. Installed mods whose `meta.ini` is missing, or lacks `[installedFiles]`: they are still listed, with `file_id` null.
5. Odd field values from Nexus (null version, null description, `sizeInBytes` as a string or null, an unknown category): no crash; they show as null or the raw text.

---

### Task 1: `nexus.py`: request and shaping

**Files:**
- Create: `mo2_mcp/nexus.py`
- Modify: `tests/fixtures.py` (add `FakeNexus`, modelled on `FakeLol`)
- Test: `tests/test_e2e.py` (new `nexus_pure()`, called next to the other `*_pure()` functions)

**Interfaces:**
- Produces:
  - `API: str` (module constant, tests point it at the fake);
  - `class NexusError(Exception)`;
  - `post(query: str, variables: dict, version: str, timeout: float = 20) -> dict`, which returns `data`;
  - `game_id(domain: str, version: str) -> int`;
  - `lookup(game: int, mod_id: int, version: str) -> tuple[dict | None, list[dict]]` (one request: `legacyMods` + `modFiles`);
  - `shape(domain: str, mod_id: int, node: dict | None, files: list[dict], installed: list[dict], show_all: bool) -> dict`.
- Constants: `ORDER = ["MAIN", "UPDATE", "OPTIONAL", "MISCELLANEOUS"]`, `OLD = {"OLD_VERSION", "ARCHIVED", "REMOVED"}`, `DESC_MAX = 200`.

- [ ] **Step 1: Write `FakeNexus`** in fixtures: a local HTTP server that records each request (path, headers, parsed JSON body) and answers with `status` / `reply`, where `reply` may be a callable taking the parsed body.
- [ ] **Step 2: Write failing checks in `nexus_pure()`:**
  - `shape` orders categories MAIN, UPDATE, OPTIONAL, MISCELLANEOUS, and newest first within each.
  - With `show_all=False`, OLD_VERSION and ARCHIVED files are left out and `hidden_old == 2`; with `show_all=True` all files are kept and `hidden_old == 0`.
  - A file shows as `{"file_id", "name", "version", "category", "size_mb", "uploaded", "description"}`:
    - `size_mb` is `round(int(sizeInBytes)/1048576, 2)`, or null when `sizeInBytes` is null;
    - `uploaded` is a UTC date `YYYY-MM-DD` from `date`;
    - the description is cut to 200 characters with "…".
  - `mod` has `url == "https://www.nexusmods.com/skyrimspecialedition/mods/196070"`.
  - A null version or description shows as null, and an unknown category keeps its raw text, sorted last.
  - `node is None and files == []` raises `NexusError` with "No Nexus mod 999 for skyrimspecialedition".
  - With `FakeNexus`:
    - `post` sends `User-Agent: mo2-mcp/0.39.0` and no `apikey` or `Authorization` header;
    - HTTP 500 raises `NexusError` containing "HTTP 500";
    - a 200 answer with `{"errors":[{"message":"bad id"}]}` raises `NexusError` containing "bad id";
    - an unreachable port raises `NexusError` containing "network".
  - `game_id("skyrimspecialedition")` returns 1704 from the fake's `{"data":{"game":{"id":1704}}}`; a null game raises `NexusError`.
- [ ] **Step 3: Run the suite.** Expected: the new checks FAIL (`ModuleNotFoundError: mo2_mcp.nexus` / check failures).
- [ ] **Step 4: Implement `nexus.py`**, following the interfaces above.
  - `lookup` sends one query with variables `$game: Int!, $mod: Int!`, asking for `legacyMods(ids: [{modId: $mod, gameId: $game}]) { nodes { modId name version author summary status updatedAt } }` and `modFiles(modId: $mod, gameId: $game) { fileId name version category sizeInBytes date description }`.
  - Errors are raised outside the `except` block, as `lol.send` does.
- [ ] **Step 5: Run the suite.** Expected: `FAILURES: []`.
- [ ] **Step 6: Commit** `nexus.py: public Nexus GraphQL lookups and shaping`.

### Task 2: the `nexus_files` tool

**Files:**
- Modify: `mo2_mcp/tools.py`:
  - import `nexus`;
  - new method `nexus_files`;
  - a `Tool(...)` entry after `wait_for_download`;
  - `download_mod`'s description gets "get file_id with nexus_files".
- Modify: `mo2_mcp/plugin.py` (`VERSION = "0.39.0"`), `README.md` (tool row next to download_mod, safety line, status version), `CHANGELOG.md` (0.39.0).
- Test: `tests/test_e2e.py`:
  - the fake `Game` gets `gameNexusName()` → `"skyrimspecialedition"`;
  - one fake mod gets a `meta.ini` with `[installedFiles]` `1\modid=42`, `1\fileid=777`;
  - the tools/list check becomes 57 with `"nexus_files"`.

**Interfaces:**
- Consumes: `nexus.game_id`, `nexus.lookup`, `nexus.shape`, `nexus.NexusError` (Task 1).
- Produces: tool `nexus_files` with properties `{"mod_id": integer, "all": boolean}`, required `["mod_id"]`, `main_thread=False`, `open_world=True`, `timeout=60`.

- [ ] **Step 1: Write failing e2e checks** (with `nexus.API` pointed at a `FakeNexus` that answers the game and lookup queries from the 25 Nov live answers for mod 196070):
  - `call("nexus_files", {"mod_id": 196070})` gives `mod.name == "Faster Objects"` and the first file has `file_id == 841491` and `category == "MAIN"`;
  - `hidden_old` is greater than 0;
  - `installed` lists the fake mods with `nexus_id` 42 only when `mod_id` is 42. For 196070 it is `[]`; for 42 each entry has `{"name", "version", "enabled", "file_id"}`, where `file_id` is 777 from meta.ini, or null for a mod without one;
  - a second call doesn't ask for the game again (the game ID is cached; the fake counts `game(` queries);
  - `mod_id: 0` is refused with "positive";
  - the fake answering `errors` gives `isError` with the message;
  - `tools/list` has 57 tools, with `nexus_files` carrying `openWorldHint: true` and `readOnlyHint: false`.
- [ ] **Step 2: Run the suite.** Expected: the new checks FAIL (unknown tool `nexus_files`).
- [ ] **Step 3: Implement `nexus_files(self, args)`:**
  - Check that `mod_id > 0`.
  - One `self.invoke` collects the domain and, from `modList().allMods()` where `nexusId() == mod_id`, each mod's name, `version().displayString()`, whether it is active, and its path.
  - Off the GUI thread: read `meta.ini` `[installedFiles]` with `configparser` (`interpolation=None`; key `1\fileid`, missing → None).
  - Cache the game ID in `self._nexus_game`, keyed by domain.
  - Call `lookup` and `shape`, and turn `NexusError` into `ToolError`.
  - The tool's description says it reads public Nexus data only, uses no key or account, and gives the file_id for download_mod.
- [ ] **Step 4: Run the suite and pyright.** Expected: `FAILURES: []`, and `0 errors, 0 warnings`.
- [ ] **Step 5: Commit** `nexus_files: a mod's Nexus files and IDs without a key (0.39.0)`, including the README and CHANGELOG.
