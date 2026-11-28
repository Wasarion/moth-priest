# vanilla_assets: which base-game textures and meshes are still the game's own

Date: 2026-11-28. Asked for by Wasarion after reading "Skyrim Vanilla Asset Auditor" (Nexus 200758, BaHTsIzBEdEvi).
The idea is from that tool; no code is taken (it is a PowerShell script around BSArch and Excel).

## Why

A texture or mesh list such as the Step guide's is meant to cover the game. Nothing in the plugin says where it
does not: which folders of the base game no mod touches. `check_textures` reports per mod; this reports per folder
of the base game.

## What it does

For every texture (`.dds` under `textures\`) or mesh (`.nif` under `meshes\`) that is in one of the base game's own
archives, it looks at which copy the game uses:

- **vanilla**: the winner is still one of the base game's archives;
- **replaced**: a mod wins it, as a loose file or from a BSA its plugin loads (also loose files in the real Data
  folder and Overwrite).

It groups by folder and answers, per folder: files, replaced, vanilla, percent replaced, the mods that replace
most, and for textures still vanilla their sizes in five steps (256 or less, 512, 1K, 2K, 4K+), with a few example
files. Folders with the most vanilla files come first.

## Decisions

- **Base game** = the archives the game's INI lists (`vfs.game_archives`). Creation Club archives are left out
  unless `creation_club` is true: they are loaded by plugins and are not what a texture list aims at.
- **Read-only**, off MO2's thread (`main_thread=False`), like the other checks. One index build, then only the
  headers of the textures still vanilla are read.
- **Arguments**: `kind` (`textures` default, `meshes`, `both`), `path` (a folder or a `*` glob), `depth` (folder
  levels per group, default 3: `textures\architecture\whiterun`), `creation_club`, `max_groups` (30), `examples` (3).
- **Honest limits, in the note**: replaced means only that the same path is won by a mod. A mod that adds new
  files and points records at them leaves the old file "vanilla" though the game no longer shows it; a mod that
  replaces a file with an identical or fixed copy (Unofficial Patch) counts as replaced.
- Pure logic in `coverage.py` (grouping, classification, size steps), the tool in `tools_checks.py`.

## Tests

- `coverage`: folder of a path at a depth; size steps; classification (base only, loose over base, plugin BSA
  over base, a later base archive over an earlier one, a mod-only file, wrong extension, Creation Club on/off).
- End to end: a fake game with two base archives, a mod replacing some files and a plugin BSA replacing one:
  counts per folder, order, replaced_by, sizes, examples, `path`, `kind=meshes`, `depth`, `max_groups`.
