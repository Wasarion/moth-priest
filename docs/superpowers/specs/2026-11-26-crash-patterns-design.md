# Known crash patterns in read_crash_log (design)

## Why

Idea 3 of 3 (Mercury71, 26 Nov: "do 1-3"): read_crash_log ranks suspect mods but doesn't say what kind of
crash it is. A list of known patterns adds that, with what to try.

## Approaches considered

1. **Port Phostwood's analyzer code**: about 5,000 lines of JavaScript with page text mixed in, and its game
   offsets are for older game versions (they would misfire on 1.7.104).
2. **A data file of version-independent signs (chosen)**: object types, file kinds, DLL names, exception types,
   game state and memory use, matched only in the parts of a log that describe the crash. Address Library IDs
   (printed by Crash Logger, the same across 1.6/1.7) can be added as patterns are learned on this build.

## How

- `crashpatterns.parts` splits a log; `match` checks each pattern; `crash_patterns.json` holds the patterns.
- read_crash_log adds `known_patterns` (or `known_patterns_error` when the file can't be read).
- Credit: Phostwood's Skyrim Crash Log Analyzer (GPL-3.0), same licence as this repo.

## Real logs (26 Nov, read-only trial on the PC)

- 14 Nov: stack overflow (strong).
- 21 Nov: Community Shaders in the top frames, a mesh (horsetrough_bs2.nif), during a loading screen.
- 17 Nov: no pattern.
