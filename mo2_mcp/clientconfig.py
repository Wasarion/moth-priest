"""Adds Moth Priest to the Claude desktop app's list of MCP servers, so the user never has to edit its settings
file (claude_desktop_config.json) by hand.

The file belongs to another program and holds much more than the server list (the app's preferences, folder
grants): one wrong character and the app ignores all of it. So this module changes only the "mcpServers" part,
keeps everything else as it was, never touches a file it can't read as JSON, and makes a backup copy first.
No Qt and no mobase here.
"""

from __future__ import annotations

import glob
import json
import ntpath
import os
import shutil
import time
from dataclasses import dataclass, field

FILE = "claude_desktop_config.json"
NAME = "moth-priest"


def entry(bridge: str) -> dict[str, object]:
    """How the Claude app starts the bridge."""
    return {"command": "powershell.exe", "args": ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", bridge]}


def find(env: dict[str, str] | os._Environ[str] | None = None) -> str | None:
    """The Claude app's settings file: the normal app keeps it in %APPDATA%\\Claude, the Microsoft Store app in
    %LOCALAPPDATA%\\Claude-Data\\claude_<id>. Of several, the one written last. With no file yet, the normal app's
    folder if it exists (a new file is made there). None: no Claude app found."""
    env = os.environ if env is None else env
    appdata, local = env.get("APPDATA", ""), env.get("LOCALAPPDATA", "")
    normal = os.path.join(appdata, "Claude") if appdata else ""
    folders = ([normal] if normal else []) + (sorted(glob.glob(os.path.join(glob.escape(local), "Claude-Data", "claude_*")))
                                             if local else [])
    files = [os.path.join(f, FILE) for f in folders if os.path.isfile(os.path.join(f, FILE))]
    if files:
        return max(files, key=os.path.getmtime)
    for folder in folders:
        if os.path.isdir(folder):
            return os.path.join(folder, FILE)
    return None


@dataclass
class Plan:
    """What would be done to the file. state: "add" (text is the whole new file), "already" (name is the entry
    that starts this bridge), "tidy" (already connected as name, and text is the file without the old entries in
    stale) or "broken" (problem says why nothing can be done). stale: (name, bridge path) of entries that start a
    Moth Priest bridge which no longer exists, e.g. from a deleted or moved MO2; "add" removes them as well."""
    path: str
    state: str
    name: str = ""
    text: str = ""
    problem: str = ""
    existed: bool = False
    stale: list[tuple[str, str]] = field(default_factory=list)


def _same(a: object, b: str) -> bool:
    """The same Windows path (letter case and doubled separators aside)."""
    return isinstance(a, str) and ntpath.normpath(a).lower() == ntpath.normpath(b).lower()


def _gone_bridge(server: object, bridge: str) -> str:
    """The path of a Moth Priest bridge (...\\mo2_mcp\\bridge.ps1) this entry starts, if that file is gone and it is
    not this MO2's own bridge; otherwise ""."""
    args = server.get("args") if isinstance(server, dict) else None
    for a in args if isinstance(args, list) else []:
        if (isinstance(a, str) and ntpath.basename(a).lower() == "bridge.ps1"
                and ntpath.basename(ntpath.dirname(a)).lower() == "mo2_mcp" and not _same(a, bridge) and not os.path.isfile(a)):
            return a
    return ""


def plan(path: str, bridge: str) -> Plan:
    """Work out the change without writing anything."""
    existed = os.path.isfile(path)
    data: object = {}
    if existed:
        try:
            with open(path, encoding="utf-8-sig") as f:
                raw = f.read()
        except OSError as e:
            return Plan(path, "broken", problem=f"the file can't be read ({type(e).__name__})", existed=True)
        if raw.strip():
            try:
                data = json.loads(raw)
            except ValueError as e:
                where = f" at line {e.lineno}, column {e.colno}" if isinstance(e, json.JSONDecodeError) else ""
                return Plan(path, "broken", existed=True,
                            problem=f"the file has an error{where}, so the Claude app may already be ignoring it. Fix that "
                                    "first (or put back an older copy), then try again")
    if not isinstance(data, dict):
        return Plan(path, "broken", existed=existed, problem="the file is not laid out the way the Claude app writes it")
    servers = data.get("mcpServers", {})
    if not isinstance(servers, dict):
        return Plan(path, "broken", existed=existed, problem="its list of MCP servers is not laid out the way the Claude app writes it")
    stale = [(str(n), g) for n, s in servers.items() if (g := _gone_bridge(s, bridge))]
    kept = {n: s for n, s in servers.items() if n not in {k for k, _ in stale}}
    new = dict(data)
    for name, server in servers.items():
        args = server.get("args") if isinstance(server, dict) else None
        if isinstance(args, list) and any(_same(a, bridge) for a in args):
            if not stale:
                return Plan(path, "already", name=str(name), existed=existed)
            new["mcpServers"] = kept
            return Plan(path, "tidy", name=str(name), text=json.dumps(new, indent=2, ensure_ascii=False) + "\n",
                        existed=existed, stale=stale)
    name, n = NAME, 1
    while name in kept:
        n += 1
        name = f"{NAME}-{n}"
    new["mcpServers"] = {**kept, name: entry(bridge)}
    return Plan(path, "add", name=name, text=json.dumps(new, indent=2, ensure_ascii=False) + "\n", existed=existed,
                stale=stale)


def backup_name(path: str) -> str:
    return f"{path}.{time.strftime('%Y%m%d-%H%M%S')}.moth-priest-backup"


def write(p: Plan) -> str:
    """Carry out an "add" or "tidy" plan: a backup of the file as it is first, then the new file (written beside it and
    moved into place, so the app never reads half a file). Returns the backup's path, or "" for a new file.
    Raises OSError on any trouble; the file is then as it was."""
    if p.state not in ("add", "tidy"):
        raise ValueError("nothing to write")
    json.loads(p.text)  # never write something the app can't read
    backup = ""
    if p.existed:
        backup = backup_name(p.path)
        shutil.copy2(p.path, backup)
    os.makedirs(os.path.dirname(p.path), exist_ok=True)
    tmp = p.path + ".moth-priest-tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(p.text)
    os.replace(tmp, p.path)
    return backup
