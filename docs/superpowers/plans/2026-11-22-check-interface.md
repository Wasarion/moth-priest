# check_interface (PR 6, v0.21.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only tool that checks every interface file the game sees:
- every Flash menu (`.swf`): where it comes from, its format, and whether a SkyUI-based menu has been replaced by one that isn't;
- `interface\fontconfig.txt`: every font library exists and every mapped font is defined in one;
- `interface\translations\*.txt`: the encoding SkyUI and SKSE need, and files more than one mod provides.

**Architecture:**
- `swf.py` (pure): reads a SWF file (uncompressed, zlib or LZMA) and returns its version, compression, ActionScript 3 flag, exported names, imported files and font names.
- `interface.py` (pure): the checks — fontconfig parsing, the SkyUI base test, missing fonts, translation encoding.
- `check_interface` in `tools.py` joins them with the `vfs.py` index on the worker thread.

**Tech Stack:** Python standard library (`struct`, `zlib`, `lzma`, `re`); mobase only in `tools.py`. MO2's Python 3.12 ships `_lzma.pyd` (checked on the PC).

**Spec:** `docs/superpowers/specs/2026-11-21-asset-checkers-design.md`, section "PR 6 — check_interface". Versions moved up by one, so this is 0.21.0.

## Global Constraints

- Standard library + `mobase` + PyQt6 only.
- `mobase` is used only through `self.invoke`.
- The tool reads only: `writes=False`, `main_thread=False`, `timeout=600`.
- Log with f-strings; no personal paths.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.21.0: `plugin.py`, README row and status line, CHANGELOG, tool count 39.

## Facts from the spike on the live build (22 Nov)

- **119 winning `.swf`**, read whole in 4.7 s including the VFS index. 112 zlib (`CWS`), 7 uncompressed (`FWS`), no LZMA. Versions 8–17. All ActionScript 2; none unreadable.
- Classes: 21 base game, 32 replace base-game files, 66 new. Biggest winners: SkyUI_SE.esp (42), CoMAP (10), RaceMenu.esp (8).
- **SkyUI base:** SkyUI's item menus export `__Packages.skyui.*` and import `skyui/…` files; its quest journal only imports `skyui\ConfigPanel.swf`. RaceMenu's `racesex_menu.swf` exports `__Packages.skyui.*`; SkyUI's own copy of that file doesn't.
  - 6 menus where a mod beats another mod: craftingmenu (Completionist over SkyUI, both SkyUI-based), inventorylists (same), racesex_menu (RaceMenu over SkyUI), bookmenu (Convenient Reading UI over SkyUI; SkyUI's copy is not SkyUI-based), console (More Informative Console over SkyUI; neither is), lootmenuie (QuickLoot skin over QuickLoot). **None loses a SkyUI-based copy.**
- **fontconfig.txt:** won by "Font Overhaul - Natural Typefaces for Skyrim (FONTS)", no BOM. 5 `fontlib` lines, 20 `map` lines. Mapped font names are the names in the font libraries' DefineFont tags (e.g. "Interface" from Font Overhaul's `interface.swf`, "Dragon_script" from the game's `fonts_en.swf`), not their exported `$` names. All 5 libraries exist; all 20 mapped fonts are defined; "Controller  Buttons" has two spaces in both places.
- **Translations:** 187 files, all UTF-16 LE with BOM (`FF FE`), none provided by more than one mod.
- So the live build is clean; the tool's value is catching the next mistake.

## SWF layout (what `swf.py` reads)

- **Header:** 3-byte signature `FWS` (uncompressed), `CWS` (zlib from byte 8) or `ZWS` (LZMA); u8 version; u32 file length (uncompressed, header included).
  - `ZWS`: u32 compressed length at 8, 5 LZMA property bytes at 12, raw LZMA1 data from 17. Properties: byte 0 = `(pb * 5 + lp) * 9 + lc`, bytes 1–4 = dictionary size (LE). Decode with `lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[{"id": lzma.FILTER_LZMA1, "lc", "lp", "pb", "dict_size"}])`.
- **Body:** RECT (first 5 bits = bits per field; `ceil((5 + 4 * nbits) / 8)` bytes), u16 frame rate, u16 frame count, then tags.
- **Tag:** u16 `code << 6 | length`; length `0x3F` means a u32 length follows. Stop at tag 0 or the end.
  - 56 ExportAssets: u16 count, then (u16 id, NUL-ended name) × count.
  - 57 ImportAssets: NUL-ended url, u16 count, (u16 id, name) × count. 71 ImportAssets2: url, 2 reserved bytes, then the same.
  - 48 DefineFont2 / 75 DefineFont3: u16 id, u8 flags, u8 language, u8 name length, name (strip trailing NULs; latin-1).
  - 69 FileAttributes: bit `0x08` of the first byte = ActionScript 3. Tags 72/82 (DoABC) also mean AS3.

## Rulings made while planning

1. **Only winners are read** for formats and fonts; for the SkyUI test the losing mod copies are read too (only for paths more than one mod provides — 6 files live).
2. **SkyUI-based** = exports a name starting `__Packages.skyui.`, or imports a file whose path has a folder named `skyui`. The check flags a winner that isn't SkyUI-based while a losing copy from a mod (not the base game) is. Cost if wrong: a SkyUI-based menu with neither mark would be missed; the spike found none.
3. **AS3 is a problem** (`as3` flag): Skyrim's Scaleform runs ActionScript 2 only. Not in the spec's list, but it's one bit already read. Cost: none on the live build (0 files).
4. **Font names compare case-insensitively, spaces kept as they are.** Cost if the game is case-sensitive: a wrongly-cased name would pass. Spike: all match exactly.
5. **Only `interface\fontconfig.txt`** is checked (the English one the build uses); the base game's `fontconfig_<lang>.txt` are left alone.
6. **Size cap:** a SWF whose header claims more than 128 MB uncompressed is refused (listed as unreadable), so a damaged header can't make the tool unpack gigabytes. The largest live SWF is far below that.
7. **Filters `mod` and `path` limit the SWF part only.** Fonts and translations are build-wide and always checked, as OAR/DAR are in `check_animations`.

## Review Focus

1. A damaged SWF: short file, wrong signature, bad zlib or LZMA data, a tag length past the end → `SwfError`, listed as unreadable, never a crash.
2. A header claiming a huge length → refused before decompressing (Ruling 6).
3. `fontconfig.txt` with a BOM, CRLF, blank lines, comment lines, extra spaces, or lines the tool doesn't know → parsed or ignored, never an error.
4. No `fontconfig.txt` at all, or a font library that can't be read → `fonts.found: false` / the library under unreadable; a map whose font can only be in an unreadable library is not reported as missing.
5. Name case: `Interface\Translations\X_ENGLISH.TXT`, `Interface\Fonts_EN.swf` in `fontlib` lines → found through `vfs.norm`.

---

### Task 1: `swf.py` — the SWF reader

**Files:**
- Create: `mo2_mcp/swf.py`
- Modify: `tests/fixtures.py` (add `make_swf`)
- Test: `tests/test_e2e.py`, pure section after the animations tests

**Interfaces:**
- `class SwfError(ValueError)`
- `@dataclass class Swf: compression: str` (`"none" | "zlib" | "lzma"`)`, version: int, as3: bool, exports: list[str], imports: list[str]` (urls, in file order, duplicates kept once)`, fonts: list[str]`
- `MAX_SIZE = 128 * 1024 * 1024`
- `def read(data: bytes) -> Swf`
- Fixture: `make_swf(compression="none", version=15, exports=(), imports=(), fonts=(), as3=False, bad_tag=False) -> bytes` (`bad_tag`: last tag claims more bytes than the file has).

- [ ] **Step 1: Write the failing tests**

```python
from mo2_mcp import swf
from fixtures import make_swf
for comp in ("none", "zlib", "lzma"):
    s_ = swf.read(make_swf(comp, 10, exports=["__Packages.skyui.A", "X"], imports=["skyui/itemcard.swf"], fonts=["Futura Condensed"]))
    check(f"swf {comp}: version, exports, imports, fonts",
          (s_.compression, s_.version, s_.exports, s_.imports, s_.fonts, s_.as3)
          == (comp, 10, ["__Packages.skyui.A", "X"], ["skyui/itemcard.swf"], ["Futura Condensed"], False))
check("swf as3 flag", swf.read(make_swf(as3=True)).as3)
check("swf refuses junk", raises(swf.SwfError, swf.read, b"not a flash file at all"))
check("swf refuses truncated zlib", raises(swf.SwfError, swf.read, make_swf("zlib", exports=["A"] * 50)[:30]))
check("swf refuses a tag past the end", raises(swf.SwfError, swf.read, make_swf(bad_tag=True)))
huge = bytearray(make_swf("zlib")); huge[4:8] = struct.pack("<I", swf.MAX_SIZE + 1)
check("swf refuses a huge claimed size", raises(swf.SwfError, swf.read, bytes(huge)))
```

- [ ] **Step 2: Run; expect FAIL** (`cannot import name 'swf'`)
- [ ] **Step 3: Implement `swf.py`** per the layout above. All `struct.error`, `zlib.error`, `lzma.LZMAError`, `IndexError` and `ValueError` raised while reading become `SwfError`. Decompress with a bound (`zlib.decompressobj().decompress(data, MAX_SIZE)`, LZMA `max_length`). Docstring credits the format to Adobe's SWF File Format Specification v19.
- [ ] **Step 4: Run both checks; expect PASS, FAILURES: [], pyright 0**
- [ ] **Step 5: Commit** `swf.py: read SWF headers, exports, imports and fonts`

### Task 2: `interface.py` — the checks

**Files:**
- Create: `mo2_mcp/interface.py`
- Test: `tests/test_e2e.py`, after the swf tests

**Interfaces:**
- `def skyui_based(s: swf.Swf) -> bool` (Ruling 2)
- `def fontconfig(text: str) -> tuple[list[str], list[tuple[str, str]]]`: (`fontlib` paths in VFS form via `vfs.norm`, `map` pairs `(name, font)`). Lines are matched with `^\s*fontlib\s+"([^"]+)"` and `^\s*map\s+"([^"]+)"\s*=\s*"([^"]+)"`, case-insensitive keyword; anything else is ignored.
- `def missing_fonts(maps: list[tuple[str, str]], defined: Iterable[str]) -> list[dict[str, str]]`: `[{name, font}]` whose font is not in `defined` (case-insensitive; Ruling 4), in file order.
- `def utf16(data: bytes) -> bool`: starts with `FF FE`.
- `TRANSLATIONS = "interface\\translations\\"`

- [ ] **Step 1: Write the failing tests**

```python
from mo2_mcp import interface as ui
check("skyui base by export or import", [ui.skyui_based(swf.Swf("zlib", 15, False, e, i, [])) for e, i in
      [(["__Packages.skyui.util.Tween"], []), ([], ["skyui\\ConfigPanel.swf"]), (["__Packages.Shared.GlobalFunc"], ["gfxfontlib.swf"])]]
      == [True, True, False])
libs, maps = ui.fontconfig('﻿fontlib "Interface\\Fonts_EN.swf"\r\n\r\n  FONTLIB   "Interface\\x.swf"\n'
                           'map "$A" = "Dragon_script" Normal\nmap "$B"="Controller  Buttons" Normal\nvalidNameChars "abc"\n# x\n')
check("fontconfig libs and maps", libs == ["interface\\fonts_en.swf", "interface\\x.swf"]
      and maps == [("$A", "Dragon_script"), ("$B", "Controller  Buttons")])
check("missing fonts, case-insensitive, spaces kept",
      ui.missing_fonts(maps + [("$C", "Nope")], ["dragon_script", "Controller Buttons"]) ==
      [{"name": "$B", "font": "Controller  Buttons"}, {"name": "$C", "font": "Nope"}])
check("utf16 bom", [ui.utf16(b) for b in (b"\xff\xfe$\x00", b"$TEXT", b"")] == [True, False, False])
```

- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement `interface.py`**
- [ ] **Step 4: Run both checks; expect PASS**
- [ ] **Step 5: Commit** `interface.py: SkyUI base, fontconfig and translation checks`

### Task 3: the `check_interface` tool (v0.21.0)

**Files:**
- Modify: `mo2_mcp/tools.py` (add `check_interface`, register it after `check_animations`), `mo2_mcp/plugin.py` (0.21.0), `README.md` (tool row; status line "except `check_interface` (new; tested on the live build outside MO2)"), `CHANGELOG.md`.
- Test: `tests/test_e2e.py`, MCP section after `check_animations`.

**Interfaces:**
- **Arguments:** `mod`, `path` (glob, as in `check_animations`), `max_groups` (30), `examples` (5, 0 allowed).
- **Result:**
  - `files`: winning `.swf` count; `classes`: `{game, replaces_game, new}` (`animations.classify`); `compression`: `{none, zlib, lzma}`; `versions`: `{"<n>": count}`.
  - `groups`, one per winning owner that is not a base-game archive: `{mod, files, replaces_game, new, examples}`; an example is `{path, class, version, compression, skyui, also}` (`also`: other sources' owners). Problem files (in `as3` or `lost_skyui`) first. Groups sorted by problem files, then file count.
  - `problems`: `{as3: n, lost_skyui: n}`.
  - `as3: [{path, owner}]`; `lost_skyui: [{path, winner, skyui_copies: [owner]}]`.
  - `fonts`: with a fontconfig `{found: true, owner, fontlibs: [{path, owner, fonts: n}], missing_fontlibs: [path], missing_fonts: [{name, font}]}`; without one `{found: false}`. Fonts that could only be in an unreadable library are not reported (Review Focus 4): if any library is unreadable, `missing_fonts` is left out and `note` says why.
  - `translations`: `{files, not_utf16: [{path, owner, start}]` (`start`: first 4 bytes, hex)`, same_name: [{path, winner, also: [owner]}]}`.
  - `unreadable` (max 50, plus `unreadable_more`), `archives_unreadable`, `note` as the other checkers.
- **Reading:** SWF winners whole; losers only for paths with another mod source; fontconfig whole; translations `limit=4`.

- [ ] **Step 1: Write the failing e2e test.** Fixtures:
  - gamedata `Skyrim - Interface.bsa`: `interface\bookmenu.swf` (plain), `interface\fonts_en.swf` (fonts `Dragon_script`, `Controller  Buttons`), `interface\fontconfig.txt`.
  - mod "Address Library" (loose): `interface/bookmenu.swf` SkyUI-based (imports `skyui/itemcard.swf`), `interface/as3.swf` (as3), `interface/z.swf` (lzma), `interface/junk.swf` (junk), `interface/fontconfig.txt` (libs `Interface\Fonts_EN.swf` and `Interface\gone.swf`; maps `$A`→`dragon_script`, `$B`→`NoSuchFont`), `interface/translations/x_english.txt` (UTF-16 BOM), `interface/translations/y_english.txt` (UTF-8).
  - mod "New Behavior" (higher priority, already in the fake organizer): `interface/bookmenu.swf` plain → `lost_skyui` with `skyui_copies: ["Address Library"]`; `interface/translations/x_english.txt` → `same_name`.
  - Checks: `classes`, `compression` includes one `lzma`, `problems == {as3: 1, lost_skyui: 1}`, junk under `unreadable`, problem example first in its group, `fonts.missing_fontlibs == ["interface\\gone.swf"]`, `missing_fonts == [{"name": "$B", "font": "NoSuchFont"}]`, translations `not_utf16` (y) and `same_name` (x), `mod` filter, `examples: 0`, and with the fontconfig removed `fonts.found is False`. Remove all fixtures afterwards.
- [ ] **Step 2: Run; expect FAIL** (`Unknown tool`)
- [ ] **Step 3: Implement and register:** description says what it checks, the filters, "Reads only"; schema `{"mod": s, "path": s, "max_groups": int, "examples": int}`; `main_thread=False, timeout=600`.
- [ ] **Step 4: Version, README, CHANGELOG, tool count 39**; run both checks; expect FAILURES: [], pyright 0.
- [ ] **Step 5: Commit** `check_interface tool (v0.21.0)`

### Task 4: tune on the live build

- [ ] **Step 1: Run the branch code outside MO2** (stubbed mobase, `%TEMP%\mcp_live`, as for `check_animations`). Record time, counts and groups.
- [ ] **Step 2: Compare with the spike:** 119 files (112 zlib, 7 none), classes 21 / 32 / 66, `problems` all 0, 5 font libraries and 0 missing fonts, 187 translations, none `not_utf16` or `same_name`. Explain each difference.
- [ ] **Step 3: Review the noise.** For each rule change: test first, fix, suite, `Ruling:` line in the ledger.
- [ ] **Step 4: Commit** `check_interface: tuned on the live build` (only if anything changed).
