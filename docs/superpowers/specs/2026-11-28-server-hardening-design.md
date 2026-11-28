# The local server, hardened (0.53.0)

Last part of the security review before the first public release (findings F2, F6, F7, F12).

## Why

The bridge talks to the plugin over HTTP on `127.0.0.1`. Four weaknesses were found:

- **F2: the token never changed, and the port could be shared.** The token was made once and reused at every start. Python's server sets address reuse, and on Windows that lets a second program bind the same port beside MO2. A program that held the port while MO2 was closed received the bridge's next request, token included.
- **F6: other accounts on the PC could read the token.** `connection.json` lies in the plugin's folder. An MO2 installed outside the user's profile is usually readable (often writable) by every account.
- **F7: no time limits.** A connection that sent nothing held a server thread for ever.
- **F12: the bridge put whatever `connection.json` called the port into a URL** without checking that it is a number.

## Goals

- A token from an earlier run opens nothing.
- Another account on the PC can't read the token.
- No other program can listen on MO2's port beside MO2, and one that takes the port while MO2 is closed can't pose as MO2 to the bridge.
- A silent or slow caller can't use up the server.

Not goals: protecting against a program that runs as the user (it can do anything the user can), or against an account that may write to MO2's folder (it can change the plugin itself; SECURITY.md says so).

## Approaches

1. **Keep HTTP, fix each weakness** (chosen). A new token per start, kept in `%LOCALAPPDATA%\Moth Priest`; the port taken exclusively (`SO_EXCLUSIVEADDRUSE`); the server proves itself before the bridge sends anything, and again with every answer; time limits and a cap on connections. Small, stays within the standard library and PowerShell 5.1, and the bridge keeps working the same way for every MCP client.
2. **A named pipe with an ACL instead of HTTP.** Windows would then check the caller's account itself. But named pipes with a security descriptor need `ctypes` or `pywin32` on the Python side and more code in the bridge, and the server could no longer be tried on Linux in CI. Too much new, untestable code for the gain.
3. **Let Windows protect `connection.json` (set an ACL on the file with `icacls`).** Starts a program at every MO2 start, depends on the file system (no ACLs on exFAT), and does nothing for port sharing.

## Design

**Plugin (`plugin.py`)**

- `start()` binds the port first, then removes any `connection.json` left by a crash, and writes two files: the token file (`secret_file()`) with `port` and `token`, then `connection.json` with `port`, `version` and `token_file`. If a write fails, the server is stopped again. `stop()` removes both files first and gives up the port after.
- `secret_file()`: `%LOCALAPPDATA%\Moth Priest\connection-<16 hex>.json`, where the hex is taken from the plugin folder's path, so two MO2 installs don't share a file. Without `LOCALAPPDATA` (the tests): `connection.secret.json` next to `connection.json`.
- `connection()` reads port and token the way the bridge does (used by the tests).
- `McpHttpServer(ThreadingHTTPServer)`: no address reuse on Windows, `SO_EXCLUSIVEADDRUSE` where the platform has it, at most `MAX_CONNECTIONS = 32` at a time (more are closed at once).
- Handler: `REQUEST_TIMEOUT = 15` s, both for each single read or write (the socket's own limit) and for the request as a whole (a timer that shuts the connection, stopped once the body is in); one request per connection (`Connection: close`); the token compared as bytes; a `Content-Length` that is no number gives 400.
- Proof: a request may carry `X-MO2-Nonce` (at most 128 bytes); the answer then has `X-MO2-Proof` = HMAC-SHA256(token, nonce) in hex.
- `POST /hello` gives the proof without the token (204; 400 without a usable nonce). It lets the bridge find out who is on the port before it sends the token. Giving the proof to anyone is safe: it can't be turned back into the token, and a proof only fits the one random number it was made for. A program can only use it while it stands between the bridge and the plugin, and the exclusive port keeps it from standing there.
- `POST /mcp` is as before, with the token; without the right token there is no proof.

**Bridge (`bridge.ps1`)**

- Reads `connection.json` only for `token_file`, which must lie in `%LOCALAPPDATA%\Moth Priest` or be `connection.secret.json` next to the script. Port (a number from 1 to 65535) and token come from that file. An account that can write MO2's folder but not the user's profile can therefore not point the bridge at another port.
- For every message: first `/hello` (no token, 15 s limit), then the message to `/mcp` (40 minutes, as long as a tool may take). Each request carries a fresh 16-byte random nonce and its answer is used only with the right proof, which is checked from the headers before the body is read. No proof, a wrong one or no answer: the AI gets the usual "MO2 is not reachable" reply with the reason.
- What the first step buys: a program on the port that is not the plugin is sent neither the token nor the AI's message, and one that never answers costs 15 seconds instead of 40 minutes.

## What is left to the user

Old bridge and new plugin don't fit together (and the other way round). Both come in the same folder, but an AI app that is running keeps the old bridge in memory: after the update the app must be restarted too. The changelog says so.

## Tests

In `tests/test_e2e.py` ("the local server, hardened"): no token in `connection.json`; the proof and when it is withheld; a non-ASCII token header; bad `Content-Length`; half-sent requests dropped after the time limit; the connection cap; a new token after a restart and both files removed on stop; where the token file lies; no address reuse on Windows.

The bridge is PowerShell, so it has its own trial, `tests/bridge_trial.py` (Windows only, a job of its own in CI): it takes the server code out of `plugin.py` as it is, starts it with a stand-in MCP server, and runs the real `bridge.ps1` against it: online, with changed connection files, with MO2 closed, and with other programs on the port (no proof, a wrong proof, an answer without end, no answer at all, an older plugin). It also tries that the port can't be bound a second time and that slow callers are dropped.

## After the review

A fresh reviewer read the first version. Fixed from its findings: the time limit was per read, so a caller sending a byte now and then was never dropped (now a limit for the whole request); the bridge sent the token and the message before it knew who was listening, and waited up to 40 minutes on a silent program (now `/hello` first); `connection.json` could name the port (now taken from the token file); start and stop wrote and removed the files in an order that left small gaps; a failed write left the server running unseen; the connection counter could leak. Known and accepted: a program on the same PC that keeps opening connections can keep the server busy while it runs (it gets no access); SECURITY.md says so.
