"""Compile Papyrus scripts with the game's own compiler (PapyrusCompiler.exe, installed with the Creation Kit).

The compiler needs to know where every script source (.psc) is that the script being compiled mentions.
Inside the Creation Kit that is the virtual Data folder; here the same list is built from the enabled
mods: every mod's Source\\Scripts (the Special Edition layout) and Scripts\\Source (the old layout, which
SKSE64 still uses), highest priority first, so a mod's own version of a script wins exactly as it does
in MO2. The compiler then runs directly, without MO2's virtual file system, and its messages are read
from its output.

Its messages look like this (checked with the compiler of Creation Kit 1.7.99 on 25 Nov 2026):
    Compiling "MyScript"...
    C:\\...\\MyScript.psc(12,6): type mismatch while assigning to a int (cast missing or types unrelated)
    No output generated for C:\\...\\MyScript.psc, compilation failed.
    Batch compile of 1 files finished. 0 succeeded, 1 failed.

No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

COMPILER = os.path.join("Papyrus Compiler", "PapyrusCompiler.exe")  # relative to the game folder
FLAGS = "TESV_Papyrus_Flags.flg"  # the flags file; it lies among the base game's script sources
SOURCE_FOLDERS = (("Source", "Scripts"), ("Scripts", "Source"))
MAX_COMMAND = 30000  # Windows allows about 32,000 characters for one command line

_ISSUE = re.compile(r"^(.+?)\((\d+),(\d+)\):\s*(.*)$")
_BATCH = re.compile(r"Batch compile of (\d+) files? finished\. (\d+) succeeded, (\d+) failed")


@dataclass
class Issue:
    file: str      # the script's file name, without its folder
    line: int
    column: int
    message: str
    warning: bool = False


def source_folders(folder: str) -> list[str]:
    """The script source folders inside one mod (or the Data folder) that exist."""
    out = []
    for parts in SOURCE_FOLDERS:
        path = os.path.join(folder, *parts)
        if os.path.isdir(path):
            out.append(path)
    return out


def import_folders(first: list[str], mods: list[tuple[str, str]], overwrite: str, data_dir: str) -> list[str]:
    """Where the compiler looks for sources, in order: `first` (the folders of the scripts being compiled),
    Overwrite, the enabled mods from highest to lowest priority, then the game's Data folder.
    mods: (name, folder), lowest priority first, as MO2 lists them."""
    out: list[str] = []
    seen: set[str] = set()
    for path in first + source_folders(overwrite) + [p for _, folder in reversed(mods) for p in source_folders(folder)] \
            + source_folders(data_dir):
        key = os.path.normcase(os.path.normpath(path))
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def find_source(folder: str, script: str) -> str | None:
    """The .psc of a script (name with or without .psc, any case) in a mod's source folders."""
    wanted = (script[:-4] if script.lower().endswith(".psc") else script).lower() + ".psc"
    for path in source_folders(folder):
        for name in os.listdir(path):
            if name.lower() == wanted:
                return os.path.join(path, name)
    return None


def all_sources(folder: str) -> list[str]:
    """Every .psc in a mod's source folders, by name."""
    found = {}
    for path in source_folders(folder):
        for name in os.listdir(path):
            if name.lower().endswith(".psc"):
                found.setdefault(name.lower(), os.path.join(path, name))
    return [found[k] for k in sorted(found)]


def command(compiler: str, source: str, imports: list[str], output: str, optimize: bool = False) -> list[str]:
    """The compiler's command line for one script."""
    args = [compiler, source, f"-f={FLAGS}", f"-i={';'.join(imports)}", f"-o={output}"]
    if optimize:
        args.append("-op")
    if sum(len(a) + 3 for a in args) > MAX_COMMAND:
        raise ValueError(f"The list of source folders is too long for one command line ({len(imports)} folders).")
    return args


def read_output(text: str) -> tuple[list[Issue], bool]:
    """The compiler's errors and warnings, and whether it said the script compiled."""
    issues: list[Issue] = []
    for line in text.splitlines():
        m = _ISSUE.match(line.strip())
        if m:
            message = m.group(4)
            issues.append(Issue(os.path.basename(m.group(1).replace("\\", "/")), int(m.group(2)), int(m.group(3)), message,
                                message.lower().startswith("warning")))
    batch = _BATCH.search(text)
    ok = bool(batch) and int(batch.group(3)) == 0 and int(batch.group(2)) > 0
    return issues, ok


# -- Papyrus Analyzer (github.com/SARDONYX-sard/papyrus_analyzer): a program the user installs; used to decompile --
ANALYZER = "papyrus_analyzer.exe"
ANALYZER_FOLDER = "Papyrus Analyzer"   # looked for beside MO2's program folder when the plugin setting is empty
ANALYZER_PAGE = "https://www.nexusmods.com/skyrimspecialedition/mods/196862"
DECOMPILED_MARK = "; DECOMPILED from"  # how every file Papyrus Analyzer decompiles begins


def is_decompiled(path: str) -> bool:
    """Whether a .psc is a decompiled file (it starts with Papyrus Analyzer's header), not a hand-written source."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(200).lstrip("\ufeff \t\r\n").startswith(DECOMPILED_MARK)
    except OSError:
        return False


def decompile_command(analyzer: str, in_dir: str, out_dir: str) -> list[str]:
    """Papyrus Analyzer's command line to decompile every .pex of in_dir into out_dir (<file name>.psc each)."""
    return [analyzer, "decompile", "-o", out_dir, in_dir]


def read_decompile_output(text: str) -> dict[str, str]:
    """The decompiler's failures: lower-case script name -> its message. It prints "<path>.pex: <message>" for a
    file it can't read, then "decompiled N of M files ..."."""
    failed: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^(.+?\.pex): (.+)$", line.strip(), re.IGNORECASE)
        if m:
            name = m.group(1).replace("/", "\\").rsplit("\\", 1)[-1]
            failed[name[:-4].lower()] = m.group(2).strip()
    return failed


def script_sources(folders: list[str]) -> dict[str, str]:
    """Which scripts have a source: lower-case script name -> the first of `folders` that holds its .psc."""
    found: dict[str, str] = {}
    for folder in folders:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            if n.lower().endswith(".psc"):
                found.setdefault(n[:-4].lower(), folder)
    return found


@dataclass
class Finding:
    file: str
    line: int
    column: int
    level: str     # "error" | "warning"
    lint: str      # the lint's name, e.g. unused-local
    message: str


def _toml_path(path: str) -> str:
    """A path as a TOML string: forward slashes, so only a quote and control characters need escaping."""
    out = []
    for ch in path.replace("\\", "/"):
        if ch == '"':
            out.append('\\"')
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def lint_manifest(sources: list[str], imports: list[str], flags: str | None) -> str:
    """A papyrus.toml that tells Papyrus Analyzer's linter where the scripts are: the folders being checked, the
    folders of the other scripts they use, and the flags file. Without it the linter only knows the base game."""
    lines = ['[package]', 'name = "mo2-mcp-lint"', 'version = "0.0.0"', '', '[build]',
             'sources = [' + ", ".join(_toml_path(p) for p in sources) + ']',
             'imports = [' + ", ".join(_toml_path(p) for p in imports) + ']']
    if flags:
        lines.append('flags = ' + _toml_path(flags))
    return "\n".join(lines) + "\n"


def lint_command(analyzer: str, paths: list[str], pedantic: bool = False) -> list[str]:
    """Papyrus Analyzer's command line to check scripts or folders. Never --fix: the tool only reads."""
    args = [analyzer, "lint"] + (["-W", "pedantic"] if pedantic else []) + paths
    if sum(len(a) + 3 for a in args) > MAX_COMMAND:
        raise ValueError(f"Too many scripts for one command line ({len(paths)}).")
    return args


def lint_commands(analyzer: str, paths: list[str], pedantic: bool = False) -> list[list[str]]:
    """The command lines to check these scripts or folders, as few as Windows' limit on one command line allows
    (several hundred named scripts need more than one). ValueError for a single path too long for any."""
    head = [analyzer, "lint"] + (["-W", "pedantic"] if pedantic else [])
    base = sum(len(a) + 3 for a in head)
    out: list[list[str]] = []
    part: list[str] = []
    used = base
    for p in paths:
        cost = len(p) + 3
        if base + cost > MAX_COMMAND:
            raise ValueError(f"A script path is too long for a command line: {p[-80:]}")
        if part and used + cost > MAX_COMMAND:
            out.append(head + part)
            part, used = [], base
        part.append(p)
        used += cost
    if part or not out:
        out.append(head + part)
    return out


def read_lint_output(text: str) -> tuple[list[Finding], list[str], int | None]:
    """The linter's findings ("path(line,col): warning[lint]: message"), the other lines it printed, and the
    number of scripts it says it checked ("E errors, W warnings in N scripts"; None without that line)."""
    findings: list[Finding] = []
    notes: list[str] = []
    checked: int | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^(.+)\((\d+),(\d+)\): (error|warning)\[([\w-]+)\]: (.*)$", line)
        if m:
            findings.append(Finding(m.group(1), int(m.group(2)), int(m.group(3)), m.group(4), m.group(5), m.group(6)))
            continue
        s = re.match(r"^\d+ errors?, \d+ warnings? in (\d+) scripts?$", line)
        if s:
            checked = int(s.group(1))
        else:
            notes.append(line)
    return findings, notes, checked
