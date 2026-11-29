# check_game_folder: control of the game's root folder (t14)

Wasarion, 29 Nov 2026: "Wrong files in root folder is a real danger. We need control of it."

## Why
MO2 never installs into the game's own folder, but SKSE, the Creation Kit, CKPE, ENB, ReShade and Engine Fixes part 2
do. A DLL there with a name Windows looks up first (dxgi.dll, d3d11.dll, winhttp.dll, version.dll, dinput8.dll …)
is loaded into the game at start, whatever MO2 shows. Files in the real Data folder are outside MO2 as well: a
plugin there is always in the load order, a DLL in Data\SKSE\Plugins is always loaded by SKSE. Today no tool shows
any of this. On Wasarion's PC: SKSE 2.3.1, the Creation Kit with CKPE 0.6 (its winhttp.dll), and in Data
Source\Scripts (14,302 files), DialogueViews, ShaderCache, Scripts.zip.

## What the tool does (reads only)
- Every file and folder in the game folder, grouped by what it belongs to (the game, SKSE, Creation Kit, CKPE,
  ENB, ReShade, Engine Fixes part 2, unknown), by name and, for DLL/EXE/ASI, by the version information inside the
  file (ProductName, FileDescription, FileVersion), read in pure Python so it can be tested anywhere.
- **Attention** list: unknown DLL/EXE/ASI files; a DLL the game loads by its name whose owner isn't known; ASI
  files; SKSE built for another game version than SkyrimSE.exe (or SKSE's DLL without its loader); plugins and SKSE
  DLLs in the real Data folder; the game updated since the last check.
- The real Data folder: what isn't the base game (official plugins and their archives, Creation Club content,
  "Skyrim - *.bsa", the intro video), by top folder with file count and size, and what it likely belongs to.
- **Remembers** the last check (sizes, times, versions of the root files and the Data folder summary) in the user's
  own Moth Priest folder (next to kept.json) and reports what was added, removed or changed since. `remember=false`
  only looks.

## Not done
Nothing is moved, renamed or deleted. No hashing of the game's own files (Steam's job). No other games' lists.
