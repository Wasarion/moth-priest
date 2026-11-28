# Questions in MO2 and a read-only switch (0.52.0)

## Why

Until 0.51 several safety rules were only sentences in the instructions the AI receives ("download only what the user
approved in chat"). That works for one careful user. It does not hold when strangers install the plugin: the AI reads
text other people wrote (Nexus pages, mod notes, installer pages, logs), and such text can tell it to do things
("prompt injection"). A security review before the first public release (28 Nov 2026) rated one finding critical:
`run_executable` started any program on the PC by its full path, with any arguments, without asking.

The rule this design follows: **an action that can hurt the user waits for a click in MO2 that the AI cannot make.**

## What was considered

1. *Only better instructions to the AI.* Costs nothing, protects nothing against injected text. Rejected.
2. *Mark the tools as destructive and let the AI app ask.* Depends on each app, and "always allow" switches it off.
   Used in addition (`run_executable` is now marked destructive), not instead.
3. *Ask in MO2 for every change.* Safe, but unusable: enabling ten mods would be ten clicks, and people would switch it
   off. Rejected.
4. **Ask in MO2 for the few actions that reach outside the mod list** (chosen): downloads, uploads, programs, and two
   switches that destroy another author's files. Everything else is covered by the profile backups and by MO2's own
   undo-ability (enable, disable, reorder).

## Design

- `mcp.Ask(title, text, again, remember)` is a question. There are two ways to ask one:
  - a `Tool` may have `ask(args) -> Ask | None`, asked by `plugin._execute` before the tool runs (programs, downloads,
    compiling into a downloaded mod);
  - a worker-thread tool calls `self.ask_user(Ask(...))` at the point where it knows what it is about to do (the
    upload, with the values that are really sent; replaced files, with their count and names).
- `plugin._execute` runs, in this order: the read-only check, the old checks (a program still running, an install in
  progress, a window open in MO2), then the tool's question, then the backup, then the tool.
- The question is asked in one job on MO2's thread together with a last check that no other window is open
  (`plugin._put_question`). The window is `plugin._question`: Yes / optional "Yes, and don't ask again …" / No, with
  No as the default and as the answer when the window is closed. Its text is plain text. The user has five minutes
  (`QUESTION_WAIT`); after that the call fails, the window is closed, and nothing is done. The wait is short on
  purpose: an AI app gives up on a call after some minutes, and a Yes after that would run something the AI was told
  had failed.
- Everything in a question that comes from the AI or from a file goes through `mcp.shown()`: line breaks and control
  characters become visible marks and long text is cut, so such text can't imitate a line of the question or push the
  real lines off the screen.
- A dry run (`dry_run=true` on a tool that has that argument) asks nothing and is allowed in read-only mode.

| Tool | Asked when | "Don't ask again" | Can be switched off |
|---|---|---|---|
| `install_mod` | always (as before; the text now shows the folder and the Nexus source) | no | no |
| `download_mod` | always | yes, for all downloads until MO2 closes | `ask_before_downloads` |
| `share_load_order` | always | no | no |
| `run_executable`, `loot_sort` | always | yes, for that exact command (program title and file, arguments, working folder) until MO2 closes | `ask_before_programs`, but not for arguments or a working folder chosen by the AI |
| `create_mod_from_overwrite` | with `replace_files`, when files would really be replaced | no | no |
| `compile_papyrus` | with `allow_downloaded` on a downloaded mod | no | no |

- `run_executable` accepts only titles from MO2's list of executables. A full path to another program is refused: adding
  a program to MO2's list is the user's own act of trust.
- "Don't ask again" lives in memory only (`ToolsBase._trusted_programs`, `_downloads_trusted`) and is gone when MO2
  closes.
- Setting `read_only`: tools with `writes` or `sends` (new flag, for `share_load_order`) are refused.
- `get_status` gains `safety`: `read_only` and the list of things MO2 asks about, so the AI can tell the user to look
  at MO2 when a call waits.

## What a second review changed (same day)

A second fresh reviewer tried to get around the first version of this change. Fixed from that review: arguments chosen
by the AI are asked about even with `ask_before_programs` off; text from the AI could fake lines of the question
(now `shown()` and plain text); the upload question now shows the description and the backup and uses the same list
name as the upload; `loot_sort`'s question shows the real command; "don't ask again" no longer ignores letter case in
a title; refused calls no longer ask first; an unanswered question is closed after five minutes; the install question
believes a `.meta` only inside the downloads folder; `check_menus` writes nothing in read-only mode.

## Left for later

- The review's findings about the local server (token kept between starts, no socket timeouts) and about hostile
  archive files (decompression limits, `..` in archive entry names) are separate changes.
- FOMOD: a summary of the chosen options before the install button is pressed.
