# NIF reader (PR 3, v0.17.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read Skyrim SE NIF files: a new `inspect_nif` tool, and texture paths inside meshes added to `missing_assets`.

**Architecture:** A pure module `nif.py` (no `mobase`) reads the header, every block's type and size, and decodes only the few blocks that hold textures and shader settings; every other block is skipped by its size. `inspect_nif` finds the winning copy of a mesh through the `vfs.py` index (loose or BSA). `missing_assets` reads the winning NIF of every model the winning records use and checks its texture paths against the same index.

**Tech Stack:** Python standard library (`struct`), the existing `bsa.py`/`lz4.py`/`vfs.py`/`assets.py`; mobase only in `tools.py`.

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md` (sections "PR 3 — inspect_nif and nif.py" and "PR 2 — missing_assets": "the texture paths inside each winning NIF")

**Split from the spec (ruling, see the PR):** the spec's PR 3 also holds `check_textures` (DDS headers). That is its own topic, so it becomes the next PR (v0.18.0) and later versions move up by one.

## Global Constraints

- Plugin code: standard library + `mobase` + PyQt6 only. Layouts follow niftools' `nif.xml` (BSD licence): credited in the module docstring and README, no code copied.
- Every `mobase` call on the GUI thread; both tools read only (`writes=False`), `main_thread=False`.
- Log with f-strings. No personal paths in the repo.
- Checks before pushing: `pyright` (0 errors) and `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` (FAILURES: []).
- Version 0.17.0: `plugin.py`, README (tool row + credit + status line), CHANGELOG, tool count 35 in the tests.
- Anti-goals: no noise (tune on the live build), no slow tools.

## Facts from the spike on the live build (22 Nov)

- 7,209 NIFs from SMIM, DynDOLOD_Output and PGPatcher_Output all parse with this layout. Header: text line ending in `\n`; `u32 version` (0x14020007), `u8 endian`, `u32 user version` (12), `u32 block count`, `u32 BS version` (100 SSE, 83 LE), three `u8`-length strings (author, process script, export script); `u16 type count` + types (`u32` length strings); `u16 type index` per block (mask 0x7FFF); `u32 size` per block; `u32 string count`, `u32 max length`, strings (`u32` length); `u32 group count` + `u32` each; the blocks; footer `u32 root count` + `i32` roots, which must end exactly at the end of the file.
- `BSShaderTextureSet`: `u32 count`, then that many `u32`-length strings.
- `BSEffectShaderProperty` (BS version ≤ 130): `i32 name`, `u32 extra count` + `i32` each, `i32 controller`, `u32 flags1`, `u32 flags2`, 4 floats (UV offset and scale), source texture (`u32`-length string), 4 bytes, 4 floats (falloff), 4 floats (base colour), 2 floats, greyscale texture. Slots after greyscale exist only from BS version 130 (Fallout 4).
- Speed: loose NIFs about 300 MB/s; NIFs inside LZ4 BSAs about 17 MB/s (`Skyrim - Meshes0.bsa`: 18,862 NIFs, all compressed). So the game's own archives are skipped by default (their textures are the base game's).
- 73 of 6,000 NIFs in PGPatcher_Output have BS version 83 (Skyrim LE format).

## Review Focus

- A NIF in Skyrim LE format (BS version 83): parsed, and `inspect_nif` says it is LE format. → Task 1 test `nif le header`, Task 3 test.
- A truncated or non-NIF file: `NifError` (a `ValueError`), never an `IndexError`/`struct.error`; `missing_assets` lists it under `unreadable_nifs` and goes on. → Task 1 test `nif truncated`, Task 4 test.
- Texture paths without `textures\`, with `Data\Textures\`, forward slashes or upper case: normalised like record paths. → Task 4 test.
- A mesh that exists only inside a compressed BSA: `inspect_nif` reads it. → Task 3 test.
- A NIF whose texture set has empty slots: empty slots are not reported. → Task 1 test.

---

### Task 1: `nif.py` – header, blocks, texture sets

**Files:**
- Create: `mo2_mcp/nif.py`
- Modify: `tests/fixtures.py` (`make_nif`)
- Test: `tests/test_e2e.py` (`pure_tests()`, "nif" section)

**Interfaces:**
- Produces:
  ```python
  class NifError(ValueError): ...
  @dataclass
  class TexSlot:
      block: int          # block index
      kind: str           # "set" (BSShaderTextureSet) | "effect" (BSEffectShaderProperty)
      slot: str           # "diffuse", "normal", "glow", "parallax", "cubemap", "envmask", "multilayer", "backlight"; "source"/"greyscale" for effects
      path: str           # as written in the file
  @dataclass
  class Nif:
      version: int; user_version: int; bs_version: int
      blocks: list[str]                      # type name per block
      strings: list[str]
      textures: list[TexSlot]                # empty paths left out
      shaders: list["Shader"]                # filled in Task 2
  def read(data: bytes) -> Nif
  ```
  `SET_SLOTS = ("diffuse", "normal", "glow", "parallax", "cubemap", "envmask", "multilayer", "backlight")`.
- `tests/fixtures.py`: `make_nif(blocks: list[tuple[str, bytes]], bs_version=100, strings=()) -> bytes` (header, the given blocks, a one-root footer) and helpers `nif_texture_set(paths) -> bytes`, `nif_effect_shader(source, greyscale) -> bytes`.

- [ ] **Step 1: Failing tests** in `pure_tests()`:
  - `nif texture set`: a NIF with `NiNode` (8 zero bytes) + `BSShaderTextureSet` (`["textures\\a_d.dds", "textures\\a_n.dds", "", ...8 slots]`) → `blocks == ["NiNode", "BSShaderTextureSet"]`, `textures` gives diffuse + normal only, `bs_version == 100`.
  - `nif effect shader`: `BSEffectShaderProperty` with source `textures\\fx\\a.dds`, greyscale `textures\\fx\\g.dds` → two TexSlots `source`, `greyscale`.
  - `nif le header`: same NIF with `bs_version=83` → parses, `bs_version == 83`.
  - `nif truncated`: the first NIF cut by 10 bytes, and `b"not a nif"` → `NifError` (use `raises`).
- [ ] **Step 2: Run** the tests. Expected: `ImportError` for `nif`.
- [ ] **Step 3: Implement** `read()` from the layout above. All `struct.error`/`IndexError`/`UnicodeDecodeError` become `NifError`; a block size that runs past the end, a type index out of range, a BS version above 130, or a footer that does not end the file → `NifError`.
- [ ] **Step 4: Run** the tests. Expected: PASS, FAILURES: [].
- [ ] **Step 5: Commit** `nif.py: NIF header, blocks and texture paths`.

### Task 2: shader blocks

**Files:** Modify `mo2_mcp/nif.py`, `tests/fixtures.py`; Test `tests/test_e2e.py`.

**Interfaces:**
- Produces:
  ```python
  @dataclass
  class Shader:
      block: int
      kind: str                 # "lighting" | "effect"
      name: str                 # from the string table ("" if none)
      shader_type: str | None   # lighting only: "Default", "EnvironmentMap", "Glow", "Parallax", ... (nif.xml BSLightingShaderType 0..20)
      flags: list[str]          # names of the set bits of flags1 + flags2 that matter here
      texture_set: int | None   # block index of the BSShaderTextureSet (lighting only; -1 → None)
  ```
- `BSLightingShaderProperty` (BS 83..130): `u32 shader type`, `i32 name`, `u32 extra count` + `i32` each, `i32 controller`, `u32 flags1`, `u32 flags2`, 4 floats, `i32 texture set`.
- Flags reported (names in our words, bits from nif.xml): flags1 bit 0 `specular`, 1 `skinned`, 7 `environment_map`, 11 `parallax`, 12 `model_space_normals`, 24 `multiple_textures`, 26 `decal`, 28 `parallax_occlusion`; flags2 bit 4 `double_sided`, 5 `vertex_colors`, 6 `glow_map`, 21 `anisotropic_lighting`, 24 `multi_layer_parallax`, 25 `soft_lighting`, 26 `rim_lighting`, 27 `back_lighting`, 29 `tree_anim`, 31 `hd_lod_objects`.

- [ ] **Step 1: Failing tests:** `nif lighting shader` (type 1, flags1 bit 7 + bit 0, texture set ref 2, name "Plate") → `Shader(kind="lighting", name="Plate", shader_type="EnvironmentMap", flags ⊇ {"specular", "environment_map"}, texture_set=2)`; an effect shader gives `kind="effect"`, `shader_type=None`.
- [ ] **Step 2: Run.** Expected: FAIL (`shaders` empty).
- [ ] **Step 3: Implement** the two decoders in `read()`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `nif.py: lighting and effect shaders`.

### Task 3: the `inspect_nif` tool

**Files:** Modify `mo2_mcp/tools.py`; Test `tests/test_e2e.py` (MCP section).

**Interfaces:**
- Consumes: `nif.read`, `vfs.build`, `Tools._vfs_input`, `bsa.read_file`.
- Produces: tool `inspect_nif` with `path` (required; relative to Data, `meshes\` optional), optional `source` (a mod name, to read that mod's copy instead of the winner). Result:
  ```json
  {"path": "meshes\\x.nif", "from": {"kind": "mod", "owner": "SMIM", "archive": null},
   "format": "Skyrim SE (BS 100)", "blocks": 12, "block_types": {"NiNode": 3, "BSTriShape": 2},
   "shapes": ["Plate01"], "shaders": [{"block": 4, "kind": "lighting", "type": "EnvironmentMap", "flags": [...],
   "textures": [{"slot": "diffuse", "path": "textures\\x_d.dds", "status": "SMIM"}]}],
   "other_textures": [...], "markers": ["environment map + mask (complex material if the mask has alpha)", "PBR textures"]}
  ```
  `status` = winning source owner, or `"missing"`. `format` says "Skyrim LE (BS 83) – convert with Cathedral Assets Optimizer" for 83. Shape names: string-table names of `BSTriShape`/`BSDynamicTriShape`/`NiTriShape`/`BSSubIndexTriShape` blocks (their `i32 name` is the first field). Markers: `PBR textures` when any path is under `textures\pbr\`; the environment-map line when a lighting shader has `environment_map` and its `envmask` slot is set; `parallax` when `parallax`/`parallax_occlusion` is set or a `parallax` slot is filled.
- Registered after `file_winner`; `timeout=120`.

- [ ] **Step 1: Failing MCP test:** put a loose NIF in a fake mod and the same path inside a compressed BSA of another (use `make_bsa(compress=True)`): `inspect_nif` returns the loose winner with its textures and statuses (one present texture, one `missing`); with `source` = the BSA's plugin name it reads the BSA copy; an LE NIF says `Skyrim LE`; a path that does not exist → error; tool count 35 (inspect_nif is the only new tool).
- [ ] **Step 2: Run.** Expected: FAIL (unknown tool, count 34).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run both checks.** Expected: PASS, pyright 0.
- [ ] **Step 5: Commit** `inspect_nif tool`.

### Task 4: NIF textures in `missing_assets`

**Files:** Modify `mo2_mcp/assets.py`, `mo2_mcp/tools.py`; Test `tests/test_e2e.py`.

**Interfaces:**
- Produces in `assets.py`:
  ```python
  def nif_textures(nif_paths: set[str], index: vfs.Vfs, read_file, include_official: bool) -> tuple[dict[str, list[tuple[str, str]]], list[dict[str, str]]]
  # nif path -> [(slot, normalised texture path)], and unreadable NIFs [{nif, owner, error}]
  ```
  `read_file(source, path) -> bytes` reads the winner (loose file, or `bsa.read_file` for an archive); NIFs whose winner is one of the game's own archives (`Source.kind == "bsa"` and the owner is in `vfs.game_archives`) are skipped unless `include_official`. Texture paths go through `asset_path(raw, "textures")`.
- `missing_assets` gains `nif_textures` (bool, default true). Result adds `"nif_textures": {"nifs_read": n, "missing": m, "groups": [{"mod": owner of the NIF, "nifs": k, "missing": m, "files": f, "examples": [{"nif": ..., "slot": ..., "path": ...}]}], "unreadable_nifs": [...]}` with the same `ALLOW` rule. There is no vanilla rule here: base-game NIFs are not read, so every NIF checked is a mod's mesh and a missing texture in it is the mod's to fix.
- [ ] **Step 1: Failing test:** a plugin record asks for `meshes\test\tex.nif`, which a fake mod ships loose; the NIF names one present texture, one missing `textures\nope_d.dds`, one under `textures\lod\` (allowed) and one in `Data\Textures\` form that exists → only `textures\nope_d.dds` is reported, under the mod that ships the NIF; a broken NIF in the same mod lands in `unreadable_nifs`; `nif_textures:false` leaves the section out.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Bump VERSION to 0.17.0; README row + nif.xml credit; CHANGELOG 0.17.0.
- [ ] **Step 4: Run both checks.** Expected: PASS.
- [ ] **Step 5: Commit** `missing_assets: textures inside NIFs (v0.17.0)`.

### Task 5: live run and tuning

- [ ] **Step 1:** Run the modules standalone on the Step 3.0 profile (as for v0.16.0): time, NIFs read, missing textures by mod, unreadable NIFs; `inspect_nif` on a few known meshes (a SMIM mesh, a PGPatcher PBR mesh, one of the 73 LE-format meshes).
- [ ] **Step 2:** Check the top reported paths by hand; every false alarm becomes a rule with a test (RED → GREEN).
- [ ] **Step 3:** Both checks; commit if anything changed; final whole-branch review; PR with the numbers and what was not tested through MO2.
