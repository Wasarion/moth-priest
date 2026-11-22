# VFS Foundation (PR 1, v0.15.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A shared index of the virtual Data folder (loose files, mod BSAs, game archives, with the winner of each path) plus a `file_winner` tool that shows it.

**Architecture:** Three pure modules with no `mobase` import (`lz4.py`, `bsa.py`, `vfs.py`) so they can be tested and later run standalone; `tools.py` only takes a small snapshot of MO2 state on the GUI thread and builds the index on the worker thread.

**Tech Stack:** Python standard library (`struct`, `zlib`, `os`, `configparser`), mobase/PyQt6 only in `tools.py`.

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md` (section "The foundation")

## Global Constraints

- Plugin code: standard library + `mobase` + PyQt6 only.
- Every `mobase` call on the GUI thread (`self.invoke(...)` from a worker-thread tool).
- Log with f-strings.
- Checks before pushing: `pyright` (0 errors) and `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` (FAILURES: []).
- New tools need a test in `tests/test_e2e.py`.
- No personal paths, usernames or emails in the repo.
- Paths in the index: lower case, backslashes, relative to Data (e.g. `meshes\x\y.nif`).
- Winner rules (spec): Overwrite > loose files in enabled mods by mod priority (higher wins) > loose files in the game's Data folder > mod/plugin archives by the load order of the plugin that loads them (later wins) > the game's own archives from `sResourceArchiveList`/`sResourceArchiveList2` (lowest). `.mohidden` files are skipped.
- An archive belongs to a plugin when its name is exactly `<plugin stem>.bsa` or `<plugin stem> - Textures.bsa` (the two archives SSE loads per plugin; corrected after review).

## Review Focus

- A BSA whose files are compressed but one file has bit 30 of its size set (toggles compression for that file): `read_file` must return the right bytes. → Task 2 test `bsa toggled file`.
- A path that exists only inside a BSA of a **disabled** plugin: it must not be in the index. → Task 3 test `vfs disabled plugin bsa ignored`.
- Upper/lower case and forward slashes in the queried path (`Meshes/X.NIF`): `file_winner` must find it. → Task 4 test.
- A corrupt or truncated BSA in some mod: the index still builds, the archive is listed as unreadable. → Task 3 test `vfs bad bsa listed`.
- Game ini without `sResourceArchiveList` lines: fall back to SSE defaults. → Task 3 test `vfs default archive list`.

---

### Task 1: LZ4 decoder

**Files:**
- Create: `mo2_mcp/lz4.py`
- Test: `tests/test_e2e.py` (new section "lz4")

**Interfaces:**
- Produces: `lz4.block_decompress(data: bytes, size: int | None = None) -> bytes`, `lz4.frame_decompress(data: bytes) -> bytes` (raises `ValueError` on bad magic or truncated input).

- [ ] **Step 1: Write the failing tests**

```python
from mo2_mcp import lz4
# literals only: token 0x50 = 5 literals, no match
check("lz4 literals", lz4.block_decompress(bytes([0x50]) + b"hello") == b"hello")
# "abcabcabcabc": 3 literals, match offset 3 length 4+5=9 (token 0x35), then end with 0 literals
blk = bytes([0x35]) + b"abc" + (3).to_bytes(2, "little") + bytes([0x00])
check("lz4 overlapping match", lz4.block_decompress(blk) == b"abcabcabcabc")
# frame: magic, FLG 0x60 (version 1, block independence), BD 0x40, header checksum byte, one block, end mark
frame = (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + len(blk).to_bytes(4, "little") + blk + bytes(4)
check("lz4 frame", lz4.frame_decompress(frame) == b"abcabcabcabc")
check("lz4 bad magic", raises(ValueError, lz4.frame_decompress, b"xxxx"))
```
(`raises(exc, fn, *a)` is a small helper added to the test file if not there: returns True if `fn(*a)` raises `exc`.)

- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` — expected: ImportError / FAIL for the lz4 checks.
- [ ] **Step 3: Implement** both functions. Block format: token (high nibble literals, low nibble match length − 4, 15 = read extra bytes of 255), literals, 2-byte little-endian offset, overlapping copies byte by byte when offset < length. Frame: magic `0x184D2204`, FLG/BD (+ optional 8-byte content size if FLG bit 3, skip header checksum byte), then blocks `u32 size` (bit 31 = stored uncompressed) until size 0; skip the 4-byte block checksum after each block if FLG bit 4; ignore the content checksum.
- [ ] **Step 4: Run** the tests — expected: the lz4 checks PASS.
- [ ] **Step 5: Commit** `lz4: pure-Python LZ4 block and frame decoder`.

### Task 2: BSA reader

**Files:**
- Create: `mo2_mcp/bsa.py`
- Test: `tests/test_e2e.py` (section "bsa"; adds a helper `make_bsa(path, files: dict[str, bytes], compress: bool, toggled: set[str] = set(), version: int = 105)` that writes a valid BSA with dir and file names, zlib for v104 / LZ4 frame written as one *stored* block (bit 31) for v105 so the test needs no compressor)

**Interfaces:**
- Consumes: `lz4.frame_decompress`.
- Produces:
  - `@dataclass BsaEntry: path: str  # lower, backslashes; size: int; offset: int; compressed: bool`
  - `bsa.read_index(path: str) -> list[BsaEntry]` (raises `ValueError` on non-BSA / unsupported version / truncated)
  - `bsa.read_file(path: str, entry: BsaEntry) -> bytes`
  - `bsa.names(path: str) -> list[str]` (convenience: paths only)

- [ ] **Step 1: Write the failing tests**

```python
make_bsa(p105, {"meshes\\a\\x.nif": b"NIF1", "textures\\a\\y.dds": b"DDS1"}, compress=True)
idx = bsa.read_index(p105)
check("bsa names", sorted(e.path for e in idx) == ["meshes\\a\\x.nif", "textures\\a\\y.dds"])
check("bsa read lz4", bsa.read_file(p105, next(e for e in idx if e.path.endswith("x.nif"))) == b"NIF1")
make_bsa(p104, {"scripts\\s.pex": b"PEX!"}, compress=True, version=104)
check("bsa read zlib v104", bsa.read_file(p104, bsa.read_index(p104)[0]) == b"PEX!")
make_bsa(pt, {"a\\b.txt": b"plain"}, compress=True, toggled={"a\\b.txt"})
check("bsa toggled file", bsa.read_file(pt, bsa.read_index(pt)[0]) == b"plain")
check("bsa not a bsa", raises(ValueError, bsa.read_index, some_text_file))
```

- [ ] **Step 2: Run** — expected FAIL (module missing).
- [ ] **Step 3: Implement.** Header: `"BSA\0"`, version, folder-record offset (36), archive flags, folder count, file count, total folder name length, total file name length, file flags. Folder records 24 bytes (v105) / 16 (v104). Flags: 0x1 dir names, 0x2 file names, 0x4 compressed by default, 0x100 embedded file names (skip the bstring at the data offset). File size bit 30 toggles compression for that file, bit 31 is not part of the size. Compressed data starts with a u32 original size, then the LZ4 frame (v105) or zlib stream (v104).
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `bsa: read SSE (v105) and LE (v104) archive indexes and files`.

### Task 3: VFS index

**Files:**
- Create: `mo2_mcp/vfs.py`
- Test: `tests/test_e2e.py` (section "vfs", pure — no MO2 fake needed)

**Interfaces:**
- Consumes: `bsa.names`.
- Produces:
  - `@dataclass VfsInput: mods: list[tuple[str, str]]  # (name, folder) enabled mods, LOWEST priority first; overwrite: str; data_dir: str; plugins: list[str]  # active plugins in load order; game_ini: str | None  # path to the Skyrim.ini in use`
  - `@dataclass Source: kind: str  # "overwrite" | "mod" | "data" | "bsa"; owner: str  # mod name, "Overwrite", "data", or plugin name for archives; archive: str | None; size: int`
  - `@dataclass Vfs: files: dict[str, list[Source]]  # winner first; archives: list[tuple[str, str]]  # (archive path, owner) in load order; unreadable: list[dict[str, str]]`
  - `vfs.build(inp: VfsInput) -> Vfs`
  - `vfs.norm(path: str) -> str` (lower case, `/` → `\`, strip leading `\` and a leading `data\`)
  - `vfs.game_archives(game_ini: str | None) -> list[str]` (file names in load order)

- [ ] **Step 1: Write the failing tests** (folders and BSAs built with `make_bsa` from Task 2):
  - `vfs loose beats bsa`: mod A loose `meshes\x.nif`, plugin `B.esp` with `B.bsa` containing it → winner kind `mod`, owner `A`, second source kind `bsa`.
  - `vfs mod priority`: mods A (low) and C (high) both loose → winner `C`.
  - `vfs overwrite wins`: same path in Overwrite → winner `Overwrite`.
  - `vfs bsa by plugin order`: `B.bsa` and `D - Textures.bsa` both hold `textures\t.dds`, plugins `["B.esp", "D.esp"]` → winner owner `D.esp`; reversed plugin order → `B.esp`.
  - `vfs disabled plugin bsa ignored`: `E.bsa` in an enabled mod, `E.esp` not in `plugins` → its files absent.
  - `vfs mohidden skipped`: `a.nif.mohidden` not indexed as `a.nif`.
  - `vfs bad bsa listed`: a garbage `F.bsa` for active `F.esp` → in `unreadable`, build still returns other files.
  - `vfs default archive list`: `game_archives(None)` starts with `Skyrim - Misc.bsa` and contains `Skyrim - Textures8.bsa` and `Skyrim - Patch.bsa`; an ini with `[Archive] sResourceArchiveList=X.bsa` and `sResourceArchiveList2=Y.bsa` → `["X.bsa", "Y.bsa"]`.
  - `vfs norm`: `norm("Data/Meshes/X.NIF") == "meshes\\x.nif"`.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement `build`.** Order of adding sources, lowest first, then reverse each list so the winner is first: game archives (found in `data_dir`, missing ones skipped) → for each active plugin in order, its archives from any enabled mod folder or `data_dir` (a mod archive with the same name as a data one wins; later mod wins) → loose files in `data_dir` (skip `*.bsa`, `*.esp/esm/esl` are indexed too) → loose files per mod in priority order → Overwrite. SSE default lists (when the ini has no value): `sResourceArchiveList = Skyrim - Misc.bsa, Skyrim - Shaders.bsa, Skyrim - Interface.bsa, Skyrim - Animations.bsa, Skyrim - Meshes0.bsa, Skyrim - Meshes1.bsa, Skyrim - Sounds.bsa`; `sResourceArchiveList2 = Skyrim - Voices_en0.bsa, Skyrim - Textures0.bsa … Skyrim - Textures8.bsa, Skyrim - Patch.bsa`. Read the ini with `configparser` (strict=False, no interpolation, case-insensitive keys, tolerate lines before a section).
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `vfs: index of the virtual Data folder with winners (loose, BSAs, game archives)`.

### Task 4: `file_winner` tool, docs, version 0.15.0

**Files:**
- Modify: `mo2_mcp/tools.py` (new handler `file_winner` + `Tool(...)` entry next to `file_origins`; a helper `_vfs_input()` that collects `VfsInput` on the GUI thread)
- Modify: `mo2_mcp/plugin.py` (VERSION "0.15.0"), `README.md` (tool table row, status line), `CHANGELOG.md` (0.15.0 entry)
- Test: `tests/test_e2e.py` (tool section; tool count 32 → 33)

**Interfaces:**
- Consumes: `vfs.build`, `vfs.norm`, `VfsInput`.
- Produces (for later PRs): `Tools._vfs_input(self) -> vfs.VfsInput` (call with `self.invoke(self._vfs_input, 60)`), mods lowest priority first from `modList().allModsByProfilePriority()` filtered to active, `overwritePath()`, `managedGame().dataDirectory()`, active plugins sorted by `pluginList().priority`, game ini = `<profilePath>/skyrim.ini` if `profile().localSettingsEnabled()` else `<documents>/Skyrim.ini` (None if missing).
- Tool: `file_winner` — params `path` (required; relative to Data, any case/slashes; `*` and `?` allowed as a glob on the normalised path), `max` (default 50). Result per match: `{"path", "winner": {...source}, "overridden": [...sources]}` plus `"archives_unreadable"` when any. `main_thread=False`, `timeout=300`, read-only.

- [ ] **Step 1: Write the failing tests** using the fake `Org` (add a `B.esp` active plugin, a `B.bsa` in a fake mod folder via `make_bsa`, and a loose copy in another enabled mod):
  - `file_winner loose over bsa`: `call("file_winner", {"path": "Meshes/Test/X.NIF"})` → winner `{"kind": "mod", "owner": <mod>}`, overridden contains `{"kind": "bsa", "owner": "B.esp", "archive": "B.bsa"}`.
  - `file_winner glob`: `{"path": "meshes\\test\\*.nif"}` → all matches, sorted.
  - `file_winner missing`: unknown path → `{"matches": []}` and no error.
  - tool count check `len(names)==33` and `len(cache)==33`.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement** the helper and the handler; README row: "`file_winner` | Every source of a file in the virtual Data folder — loose files, BSAs and the game's archives — in the order the game uses, and which one wins. Accepts `*` globs. Reads only |". CHANGELOG 0.15.0: new modules `lz4.py`, `bsa.py`, `vfs.py` and the tool.
- [ ] **Step 4: Run** both checks — `pyright`: 0 errors; tests: FAILURES: [].
- [ ] **Step 5: Live test** on Wasarion's build (standalone script that imports `vfs.py` directly, before merge): index build time, file count, and three known answers from 21 Nov — `meshes\clutter\dwemer\dwarvenplate.nif` won by Ruins Clutter Improved (JS Dwemer copy hidden), `interface\racesex_menu.swf` won by RaceMenu's BSA over SkyUI's, `scripts\blackreachexitelevatorscript.pex` won by "VSO - USSEP Blackreach Elevator Script" (loose) over VSO's and USSEP's BSAs.
- [ ] **Step 6: Commit, push branch `vfs-foundation`, open PR** with the live numbers; stop for Wasarion's review.
