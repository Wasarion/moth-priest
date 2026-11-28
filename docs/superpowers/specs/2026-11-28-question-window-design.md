# A window of our own for the questions (0.54.0)

From the look review of the plugin inside MO2 (28 Nov 2026). Second of three changes.

## Why

The questions the plugin asks in MO2 (install, download, upload, program start, replacing files, compiling into a downloaded mod) were Windows message boxes: a question mark, all text in one block, and for two of them a very long third button ("Yes, and don't ask again for this exact command until MO2 restarts"). They said the right things but had no headline, so you had to read the block to know what was asked. The download question showed only numbers ("mod 12604, file 35407").

## Goals

- You see at a glance what is asked and by whom.
- The details are a list you can scan.
- The download question says which mod and which file.
- Nothing about safety gets weaker: plain text only, No as the default, the AI can't answer.

Not goals: a filter for the tab, the moth on the tab, a settings panel (third change).

## Approaches

1. **A dialog of our own, questions as data** (chosen). `Ask` holds a headline, an intro line, the details as (name, value) pairs, a note and the tick box's text. `questionui.QuestionDialog` draws it. One layout for all questions, and the tests can look at each part.
2. **Keep QMessageBox and add an icon and informative text.** Less code, but the long third button stays, the details stay one block, and its layout can't be shaped.
3. **Rich text in the message box (bold headline, a table).** Rejected outright: the questions show text from the AI and from files, and that text must never be rendered as rich text.

## Design

- **`mcp.Ask`**: `title`, `headline`, `intro`, `rows`, `note`, `again`, `remember`. `text` gives the whole question as plain text (headline, intro, "name: value" lines, note).
- **`questionui.py`**: `QuestionDialog(parent, ask)`. The moth (`mo2_mcp/moth.png`, 64 px) at the left and as the window's icon; headline bold and a little larger; intro, row names and note in the theme's quieter colour; values in the normal colour. Every label is `Qt.TextFormat.PlainText`. `soft_breaks()` adds invisible break points after `\` and `/` and inside long runs, so a long path wraps. A tick box with the `again` text when there is one. Buttons Yes and No: No is the default and has the focus, Yes can never be the default; Esc and closing are a no. `answer()` gives "yes", "again" (yes with the box ticked) or "no".
- **`plugin.py`**: `_question(ask)` shows the dialog; `_confirm_install` uses the same dialog with `install_ask(...)`. The install question keeps its own title, which the status light looks for.
- **The download question** is now asked from inside `download_mod` (the tool's own thread), because it first asks Nexus what the mod and the file are called: `_nexus_names` uses the public lookup that `nexus_files` uses, with a 6-second limit. The names are Nexus's, never the AI's. No answer from Nexus: the numbers alone, and a line that says so.
- Each question's wording: see `_ask_program` (tools_change.py), `_ask_download` and `install_ask` (tools_install.py), `share_load_order` (tools_backups.py), `create_mod_from_overwrite` (tools_change.py), `ask_compile_papyrus` (tools_creationkit.py).

## Tests

In `tests/test_e2e.py`: the real window is opened off-screen and looked at part by part (title, headline, intro, rows, note, tick box, picture, plain-text format of every label); the answers for Yes, Yes with the box ticked, No, closing, Enter, and No with the box ticked; `soft_breaks`; the plain-text form; the install question in the real window; the download question with names, without names, and the lookup itself. The older checks of each question's content still run against the plain-text form.

## Not tested here

How the window looks in MO2 with a light and a dark theme, and its size with real texts: looked at live after the change is installed.
