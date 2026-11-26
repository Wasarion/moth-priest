# read_crash_dump: Windows crash dumps of the game and the Creation Kit (short design)

## Intent
Crash Logger writes nothing for some crashes: on shutdown, on the way back to the main menu, or when Crash Logger itself goes down. Windows still saves a minidump (`.dmp`). `read_crash_dump` reads it and gives the same kind of leads as `read_crash_log`: where it crashed and which mods' DLLs are involved. The idea comes from SkyLink AI (jarvann/SkryimMCM, MIT). No code is taken: this is written from Microsoft's published minidump format.

## Goals
- The newest dump, or one named: the error in plain words, the address, and the DLL and offset it crashed in.
- The DLLs found on the crashing thread's stack, in order (a stack scan, as Crash Logger does), each with the mod that provides it, and Windows and game files marked.
- Whether Crash Logger wrote a log at about the same time, and a list of the other dumps.
- `read_crash_log` says when a newer dump exists than the newest log.

## Non-goals
- A real call stack. That needs debug symbols; the stack scan gives leads, not a call chain.
- Deleting, moving or archiving dumps.
- Turning Windows' dump settings on or off.

## Anti-goals
- Never load a whole dump into memory: they are 100–200 MB. Read only the streams needed, with seek.
- Never show the user's paths in errors.

## Approaches
- **A. A new tool, `read_crash_dump` (picked by Wasarion, 26 Nov).**
- B. Fold dumps into `read_crash_log`: one tool, but a mixed answer.

## Spike (26 Nov, the real dump `SkyrimSE.exe.14196.dmp`, 21 Nov 15:36, 180 MB)
- Read in 0.8 s. It has 15 streams; the useful ones are module list (4), thread list (3), exception (6), memory list (5) and system info (7). There is no Memory64 list, because it isn't a full dump.
- Exception `0xC0000409` (fail-fast, parameter 7 = abort) in `ucrtbase.dll+0xa527e`.
- The crashing thread's stack (20 KB) points into SkyrimSE.exe 128 times, CrashLogger.dll 77, ntdll 57, d3d11 36, NVIDIA's `nvwgf2umx.dll` 17 and EngineFixes.dll 12. Crash Logger itself was running when the game aborted.
- Where dumps lie: Windows writes `SkyrimSE.exe.<pid>.dmp` to `%LOCALAPPDATA%\CrashDumps`, which also holds other programs' dumps (a PaxDei one). The game folder had none.

## Design
- **New module `dumps.py`:** `read(path) -> Dump` with seek-based reads.
  - `DumpError` for a file that isn't MDMP, has no exception stream, or is cut short.
  - Exception codes get names, as in `read_crash_log`. An access violation adds "tried to read / write / execute 0x…" from its parameters.
  - Stack scan: every 8-byte value on the crashing thread's stack that points into a loaded module, as `module+offset`. The stack memory comes from the thread's own memory descriptor, or from the Memory64 list in full dumps.
- **Tool `read_crash_dump`**, argument `file` (optional):
  - **Folders:** `%LOCALAPPDATA%\CrashDumps`; Windows Error Reporting's `LocalDumps\DumpFolder` from the registry, if set; and the game folder.
  - **Files:** names that start with the game's binary name (`SkyrimSE.exe`) or with `CreationKit`. Other programs' dumps are ignored.
  - **Result:**
    - file, program, size in MB and written time;
    - the exception: code, name, address, module, offset, kind and mod;
    - up to 25 stack leads, with consecutive repeats collapsed;
    - the modules on the stack with counts, kind and mod;
    - the mod DLLs on the stack, in order of first appearance;
    - the Crash Logger log written within 5 minutes, if any;
    - up to 5 other dumps;
    - a note on how to read the leads.
  - DLLs are mapped to mods the same way `read_crash_log` does: the shared helper moves into a method.
- **`read_crash_log`** adds `newer_dump: <file>` when a dump is newer than the newest crash log, or when there are no crash logs at all.
- **Threads:** it runs on MO2's thread like `read_crash_log`. Seek-based reading takes well under a second (the spike, including Python's start-up, took 0.8 s), so a worker thread would only add code.
- **Annotations:** read-only. Version 0.40.0, 58 tools. README gets a tool row and the SkyLink credit for the idea.

## Left to the builder
- Exact field names in the result.
- The minimal dump that the test fixture builds.
- The time window for the matching Crash Logger log (5 minutes is suggested).
