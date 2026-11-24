# FOMOD installs with options the user approved (PR 15, v0.29.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Claude can take a FOMOD install through to the end with options the user approved in chat. There are three parts:
- `install_mod` comes back as soon as MO2's FOMOD installer opens, describing its first page;
- a new tool, `fomod`, reads the current page, ticks or unticks options, and presses Back, Next/Install or Cancel;
- a new tool, `wait_for_install`, reports when the install has finished.

**Ideas from:** MO2 Agent Control 1.1.0: answering an open dialog, and "a press that opens a dialog answers at once with the dialog described". No code is taken from it.

**Architecture:**
- **`fomod.py`** (new, Qt, GUI thread only) reads and drives MO2's `FomodInstallerDialog` through its widget names.
- **`installs.py`** (new) keeps install records, one per `install_mod` call: running, done, failed or cancelled, plus the result.
- **`install_mod`** now runs on a worker thread:
  - it shows the Yes/No question on MO2's thread, as now;
  - it then **posts** `installMod` to MO2's thread without waiting, using a new `MainThreadInvoker.post`;
  - it polls until the install is done, a FOMOD window opens, another window opens, or `wait_seconds` is up.
- **The dialog guard:** while an install record is running, other changes are refused. The `fomod` tool is the one change allowed while the FOMOD window is open.

## Facts from MO2's source (modorganizer-installer_fomod, `src/`)

- The dialog is `QDialog` with objectName **`FomodInstallerDialog`**. It is run with `dialog.exec()` (`installerfomod.cpp:236`), so it is modal and runs the plugin's queued calls (see the PR 14 spike).
- **`nameCombo`** (QComboBox) holds the mod name. **`stepsStack`** (QStackedWidget) has one **QGroupBox per page**, whose title is the page name. `currentIndex()` is the shown page. Some later pages are skipped by conditions.
- **On a page:**
  - each group is a QGroupBox whose title is the group name, with a QVBoxLayout named `grouplayout`;
  - each option is a QAbstractButton named **`choice`**: a QRadioButton for "exactly one" or "at most one" groups, a QCheckBox for "any" or "at least one";
  - a group whose options are all required has checked, disabled checkboxes;
  - "at most one" groups add a radio button named **`none`**, with the text "None";
  - each option has the property `description` (a string). `plugintypeinfo` holds a C++ struct that PyQt can't read, so it isn't used.
- **The buttons:**
  - **`nextBtn`**'s text is "Next", "Install" on the last page, or "Disabled". When it is disabled, its tooltip lists the groups that still need a choice (`:1479`, `:1508`).
  - **`prevBtn`**, **`cancelBtn`** and **`manualBtn`** are the other buttons.
- **Clicking:** options react to the `clicked()` signal (`:1033`), so code must use `QAbstractButton.click()`, never just `setChecked`.

## Global Constraints

- Standard library + `mobase` + PyQt6 only. Qt and mobase calls happen only on MO2's thread (`invoke` / `post`).
- **Claude never picks an option the user didn't approve in chat.** The tool descriptions and the server instructions say so.
- Log with f-strings; no personal paths in the repo.
- Checks: `pyright` 0 errors; `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` FAILURES: [].
- Version 0.29.0: `plugin.py`, README (rows, Safety), CHANGELOG. Tools: 45 → 47.

## Rulings

1. **`install_mod`'s answer** (new argument `wait_seconds`, default 60, at most 300):
   - finished in time → the same answer as today, plus `install_id`;
   - the FOMOD window is open → `{"status": "fomod", "install_id", "fomod": <page>}`;
   - another window is open (for example MO2's "mod already exists: merge / replace / rename" question, a BAIN or manual installer, or a C# script installer) → `{"status": "dialog", "install_id", "window": "<title>", "note": "answer it in MO2, then wait_for_install"}`;
   - still busy after `wait_seconds` → `{"status": "installing", "install_id"}`.
   - The Yes/No question stays first; "No" still gives "The user declined…".
2. **A page** looks like this: `{"mod_name", "page": {"number", "title"}, "groups": [{"name", "kind", "options": [{"name", "checked", "enabled", "description"}]}], "next": "Next"|"Install"|"Disabled", "next_blocked_by": "<tooltip>", "can_back"}`.
   - `kind` is one of "pick one" (radio buttons), "pick any" (checkboxes), or "all required" (every checkbox checked and disabled).
   - The `None` radio button is listed as an option named "None".
   - Each description is cut to 300 characters.
3. **The `fomod` tool's arguments:** `install_id` (required), `select: [names]`, `unselect: [names]`, `action: "next"|"back"|"install"|"cancel"`.
   - **Names:** matched on the current page without case. Use "Group/Option" when a name appears in two groups.
   - **Refused, before anything is clicked:** an unknown name (the error lists the page's options), a name that matches in several groups, a disabled option, or unselecting a radio button.
   - **Order:** first all `select`, then `unselect`, then the action. Each is a `click()`, and only when it would change something.
   - **The action:**
     - `"install"` is refused unless the Next button reads "Install";
     - `"next"` is refused on the last page, where it should be `"install"`;
     - a disabled Next button is refused with its tooltip.
   - **The answer** after the action: the new page; or, when the window has closed, the install result after up to 30 s of waiting. Without arguments, the tool only reads the page.
   - **Flags:** `writes=True`, `on_fomod=True` (allowed while the FOMOD window is open), `main_thread=False`.
4. **Cancel:** `"cancel"` presses `cancelBtn`. The install record then ends as `cancelled`, with "Installation cancelled or failed."
5. **`wait_for_install`** (`install_id`, `timeout_seconds` up to 300; it only reads) gives `status`, and when done, the same answer as `install_mod`.
6. **No changes during an install:** while an install record is running, every other change tool is refused: "An install is in progress (install N): finish it with fomod or wait_for_install first. Nothing was changed." This covers the gaps between windows, such as files being copied. Reading tools keep working.
7. **A FOMOD window the user opened himself** (not through `install_mod`): `fomod` refuses it ("Not an install started by Claude"), because its `install_id` is unknown.
8. **One install at a time:** a second `install_mod` while one is running is refused.

## Review Focus

1. **The post-and-poll race:** if the install finishes before the first poll, the result is still reported; if `installMod` raises on MO2's thread, the record ends as failed with the error text, and is never stuck in "running".
2. **A dialog closed by the user** in MO2 (Cancel, or the window's ×): the record ends as cancelled, and `fomod` then says the window is gone.
3. **Pages skipped by conditions:** after Next, the page shown may not be the next index. Always read `currentIndex()`, never count.
4. **The guard exemption is narrow:** `fomod` is allowed only while the open modal window is a `FomodInstallerDialog`, never another window on top of it (for example the screenshot viewer). The "Missing files / Install anyway" box at `:528` only appears after the FOMOD window has closed, so `install_mod` reports it as `status: "dialog"`.
5. **The fake dialog in the tests** must mirror the real object names, and use `click()` so its `clicked` handlers run.

---

### Task 1: `fomod.py`

**Files:** create `mo2_mcp/fomod.py`; `tests/fixtures.py` (`make_fomod_dialog(pages)` builds a QDialog with the real object names: pages of groups of choices, "pick one" with an optional None, "pick any" and "all required", Next/Back/Cancel. Next updates its text and checks "pick one" groups, skips pages named `skip:`, and accepts the dialog on Install); tests in `tests/test_e2e.py` (GUI thread via `plug._invoker.invoke`)

**Interfaces:**
- `def find() -> QWidget | None`: the visible active modal widget whose objectName is `FomodInstallerDialog`.
- `def describe(dlg) -> dict`: Ruling 2.
- `def apply(dlg, select: list[str], unselect: list[str], action: str) -> None`: Ruling 3. Raises `ValueError` with the reason, before clicking anything.

- [ ] **Step 1: Failing tests:**
  - `describe` of a two-page fake gives groups, kinds, options (including "None"), `next` "Next" and `can_back` false;
  - `apply(select=["Option B"])` checks it, and a "pick one" group's other option becomes unchecked;
  - "Group 2/Same" picks the right one of two options with the same name, and plain "Same" is a `ValueError` naming both groups;
  - an unknown name is a `ValueError` listing the options, and nothing is clicked;
  - a disabled option is refused;
  - `action="next"` with Next disabled is refused with its tooltip;
  - `next` moves past a `skip:` page, and `describe` shows the page after it;
  - `action="install"` on the last page accepts the dialog;
  - `install` before the last page is refused.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run both checks; expect PASS**
- [ ] **Step 5: Commit** `fomod.py: read and drive MO2's FOMOD installer window`

### Task 2: installs that come back early, `fomod` and `wait_for_install` (v0.29.0)

**Files:** `mo2_mcp/invoker.py` (`post`), create `mo2_mcp/installs.py`, `mo2_mcp/mcp.py` (`Tool.on_fomod`), `mo2_mcp/plugin.py` (guard: Rulings 6 and 8 and the narrow exemption), `mo2_mcp/tools.py`, README, CHANGELOG, `tests/test_e2e.py` (the fake `installMod` runs the fake FOMOD window with `exec()` for an archive named `fomod*.7z`, and records the choices)

**Interfaces:**
- `MainThreadInvoker.post(fn) -> None`: queued, does not wait.
- `installs.Install(id, archive, status, result, error)` and `installs.Installs` with `start`, `get`, `running`, `finish(id, result|error|cancelled)`, `wait(id, timeout)`.
- `Tool.on_fomod: bool = False`.

- [ ] **Step 1: Failing e2e tests:**
  - **An install without a FOMOD:** `install_mod` on a plain archive answers as before, now with `install_id`.
  - **The FOMOD path:**
    - `install_mod` on `fomod.7z` comes back with `status: "fomod"` and page 1;
    - `set_mods_enabled` is refused, naming the install in progress;
    - `fomod` with `select` and `next` shows page 2;
    - `fomod` with `install` comes back with the result, and the fake installMod saw exactly the chosen options;
    - `wait_for_install` reports "done";
    - after that, `set_mods_enabled` works again.
  - **Cancel:** `fomod` `cancel` → `cancelled`, and the error says "cancelled or failed".
  - **A second `install_mod`** while one is running is refused.
  - **A FOMOD window not started by Claude:** `fomod` with an unknown `install_id` is refused.
  - **A message box on top of the FOMOD window:** `fomod` is refused, naming the box.
  - **`installMod` raising:** the record ends as failed with the error text.
  - **Tool count:** `tools/list` has 47 tools.
- [ ] **Step 2: Run; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Version, README (two rows, Safety: options only as approved in chat), CHANGELOG, server instructions** ("Never choose FOMOD options the user didn't approve in chat: show the page and propose first"); run both checks.
- [ ] **Step 5: Commit** `install_mod comes back at a FOMOD window; fomod and wait_for_install (v0.29.0)`

### Task 3: live test (needs the user)

- [ ] With the user's OK, `install_mod` on `Rudy fix for Smoke-78495-1-0-1668050216.zip` (0.5 MB), named "FOMOD test - Rudy fix for Smoke":
  - the user answers Yes in MO2;
  - Claude shows the FOMOD page and proposes options;
  - with the user's OK, `fomod` selects them and installs.
  - **Expected:** a new, disabled mod at the bottom. The user deletes it afterwards.
