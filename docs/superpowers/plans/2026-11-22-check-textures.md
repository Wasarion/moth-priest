# check_textures (PR 4, v0.18.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool that reads the header of every texture the game sees and reports, per mod: count, file size, estimated video memory, and textures that are likely problems.

**Architecture:** A pure module `dds.py` reads the DDS header (128 bytes + the 20-byte DX10 header). `bsa.read_file` and the LZ4/zlib decoders get a `limit` so only the first bytes of a compressed texture are unpacked. `check_textures` walks the `vfs.py` winners ending in `.dds` on the worker thread.

**Tech Stack:** Python standard library (`struct`, `zlib`); mobase only in `tools.py`.

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md` (section "PR 3 — check_textures"; split into its own PR in #43, so this is v0.18.0)

## Global Constraints

- Standard library + `mobase` + PyQt6 only; `mobase` only through `self.invoke`; the tool reads only (`writes=False`, `main_thread=False`).
- Log with f-strings; no personal paths.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.18.0: `plugin.py`, README row + status line, CHANGELOG, tool count 36.
- Anti-goals: no noise (tune on the live build), no slow tool (about a minute for the whole build at most).

## Facts from the spike on the live build (22 Nov)

- 58,973 `.dds` winners, 58.7 GB: 40,182 loose, 18,791 in BSAs. The base game's `Skyrim - Textures0..8.bsa` are LZ4-compressed; most mod BSAs are not (5,068 plain, 929 compressed, plus Book Covers' 2,175 compressed).
- 8,000 loose headers in 11 s (cold disk), all valid. Formats seen: DX10 98 (BC7), DXT1, DXT5, uncompressed, DXT3, BC4U, DX10 99 (BC7 sRGB).

## DDS header (Microsoft's documented layout)

`b"DDS "`, then `DDS_HEADER` (124 bytes): `dwSize` (124), `dwFlags`, `dwHeight`, `dwWidth`, `dwPitchOrLinearSize`, `dwDepth`, `dwMipMapCount`, 11 reserved u32, `DDS_PIXELFORMAT` (32 bytes: size, flags, fourCC, RGB bit count, R/G/B/A masks), `dwCaps`, `dwCaps2` (0x200 = cubemap), 3 more u32. If fourCC is `DX10`, `DDS_HEADER_DXT10` follows (20 bytes): `dxgiFormat`, `resourceDimension`, `miscFlag` (0x4 = cubemap), `arraySize`, `miscFlags2`.

Format names and bytes per 4×4 block (or per pixel for uncompressed):
- `DXT1`, DXGI 70–72 → `BC1` (8 per block); `DXT2`/`DXT3`, 73–75 → `BC2` (16); `DXT4`/`DXT5`, 76–78 → `BC3` (16); `ATI1`/`BC4U`/`BC4S`, 79–81 → `BC4` (8); `ATI2`/`BC5U`/`BC5S`, 82–84 → `BC5` (16); 94–96 → `BC6H` (16); 97–99 → `BC7` (16).
- Uncompressed: DXGI 28/29 `RGBA8`, 87/91 `BGRA8`, 88/93 `BGRX8` (4 bytes per pixel), 61 `R8` (1), 49 `RG8` (2), 10 `RGBA16F` (8), 2 `RGBA32F` (16); legacy (no fourCC) from the RGB bit count: 32 → `RGBA8`, 24 → `RGB8`, 16 → `RGB16`, 8 → `L8`.
- Anything else: `"DXGI <n>"` / the fourCC text, with size unknown (VRAM not estimated).

VRAM estimate = sum over mip levels of `max(1, ceil(w/4)) * max(1, ceil(h/4)) * block bytes` (or `w * h * bytes per pixel`) × 6 for a cubemap × array size; mip count 0 counts as 1.

## Flags (reported per texture, grouped per mod)

- `uncompressed_large`: uncompressed format and the larger side over 2048.
- `no_mipmaps`: mip count ≤ 1, larger side over 256, and the path not under `textures\interface\` (menus need no mipmaps).
- `not_power_of_two`: width or height is not a power of two (and the texture is not under `textures\interface\`).
- `normal_map_format`: a `_n.dds` (or `_msn.dds`) in `BC1`, `BC4` or `BC5`: BC1 and BC4 have no alpha, so the specular mask in the alpha channel is lost; BC5 has only two channels.
- `unreadable`: not a DDS (`dds.DdsError`) or the archive entry could not be read.

These rules are a starting point; Task 4 tunes them on the live build.

## Review Focus

- A cubemap (caps2 0x200 or DX10 miscFlag 0x4): VRAM counts six faces. → Task 1 test `dds cubemap vram`.
- A texture inside an LZ4-compressed BSA: the header is read without unpacking the whole file (`limit`), and the result equals a full read's first bytes. → Task 2 test.
- A file named `.dds` that is not a DDS, or a header cut short: `DdsError` (a `ValueError`), listed, the run goes on. → Task 1 + Task 3 tests.
- Mip count 0 (some tools write 0 for "one level"): treated as one level, flagged `no_mipmaps` only by the size rule. → Task 1 test.
- `mod` and `path` filters: only matching winners are read. → Task 3 test.

---

### Task 1: `dds.py`

**Files:** Create `mo2_mcp/dds.py`; Modify `tests/fixtures.py` (`make_dds(width, height, fmt, mips=1, cubemap=False, dx10=None)`); Test `tests/test_e2e.py` (`pure_tests()`).

**Interfaces:**
```python
class DdsError(ValueError): ...
@dataclass
class DdsInfo:
    width: int; height: int; mips: int        # mips >= 1
    format: str                               # "BC1", "BC7", "RGBA8", "DXGI 123", ...
    compressed: bool                          # block-compressed
    cubemap: bool; array_size: int
    vram: int | None                          # estimated bytes, None if the format is unknown
HEADER_BYTES = 148
def read_header(data: bytes) -> DdsInfo
```

- [ ] **Step 1: Failing tests** (`dds bc7 dx10`, `dds legacy dxt1`, `dds uncompressed 32bit`, `dds cubemap vram`, `dds mip count 0`, `dds not a dds`, `dds short header`), with exact values: e.g. a 1024×1024 BC7 with 11 mips → `vram == 1398128` (sum of 16-byte blocks over 1024…1); a 256×256 DXT1 cubemap with 1 mip → `vram == 32768 * 6`.
- [ ] **Step 2: Run.** Expected: `ImportError`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `dds.py: DDS header reader`.

### Task 2: read only the first bytes of a compressed file

**Files:** Modify `mo2_mcp/lz4.py` (`frame_decompress(data, limit=None)`, `block_decompress(..., limit=None)`), `mo2_mcp/bsa.py` (`read_file(path, entry, limit=None)`: reads only enough raw bytes when the entry is not compressed; for zlib uses `zlib.decompressobj().decompress(body, limit)`; skips the size check when limited), `mo2_mcp/vfs.py` (`read(..., limit=None)`, loose files read `limit` bytes).

- [ ] **Step 1: Failing tests:** `lz4 frame limit` (a frame of a 4 KB block decoded with `limit=10` returns exactly the first 10 bytes and stops early), `bsa read_file limit` for v105 LZ4, v104 zlib and an uncompressed entry (each equals `read_file(...)[:148]`).
- [ ] **Step 2: Run.** Expected: FAIL (`unexpected keyword argument 'limit'`).
- [ ] **Step 3: Implement.** In the LZ4 decoder, stop when the output reaches `limit` (return `out[:limit]`).
- [ ] **Step 4: Run.** Expected: PASS, all earlier `lz4`/`bsa`/`vfs`/`inspect_nif` tests still pass.
- [ ] **Step 5: Commit** `lz4/bsa/vfs: read only the first bytes of a file`.

### Task 3: the `check_textures` tool

**Files:** Modify `mo2_mcp/tools.py`, `mo2_mcp/plugin.py` (0.18.0), README, CHANGELOG; Test `tests/test_e2e.py` (MCP section).

**Interfaces:** tool `check_textures`, arguments `mod` (only winners from this mod/archive owner, case-insensitive), `path` (glob like `file_winner`'s), `max_groups` (default 30), `examples` (default 5). Result:
```json
{"textures": 0, "size_bytes": 0, "vram_bytes": 0, "formats": {"BC7": 0},
 "groups": [{"mod": "...", "textures": 0, "size_bytes": 0, "vram_bytes": 0,
             "flags": {"no_mipmaps": 0}, "examples": [{"path": "...", "flag": "no_mipmaps", "format": "BC1", "size": "2048x2048", "mips": 1}]}],
 "more_groups": 0, "unreadable": [], "archives_unreadable": [], "note": "..."}
```
Groups sorted by `vram_bytes` (largest first); `size_bytes` is the stored size from the index. Registered next to `inspect_nif`; `timeout=900`.

- [ ] **Step 1: Failing MCP test:** loose textures in a fake mod (a clean BC7 2048² with mips, an uncompressed 4096² `RGBA8`, a BC1 `_n.dds`, a 1000×1000 non-power-of-two, an `interface\` texture without mipmaps, a junk `.dds`) and one in a compressed BSA → each flag appears once on the right texture, the interface texture is not flagged, the BSA texture is counted, the junk file is listed under `unreadable`, `mod` filter keeps one group, `path` glob keeps only matches, tool count 36.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**, bump VERSION, README row (+ status line "except `check_textures` (new; tested outside MO2)"), CHANGELOG 0.18.0.
- [ ] **Step 4: Run both checks.** Expected: PASS.
- [ ] **Step 5: Commit** `check_textures tool (v0.18.0)`.

### Task 4: live run and tuning

- [ ] **Step 1:** Run the modules standalone on the Step 3.0 profile: time (cold and warm), totals, top groups by VRAM, flag counts per mod.
- [ ] **Step 2:** Check the flagged textures by hand (sample per flag and mod); every false alarm becomes a rule with a test (RED → GREEN).
- [ ] **Step 3:** Both checks; commit; final whole-branch review; PR with the numbers and what was not tested through MO2.
