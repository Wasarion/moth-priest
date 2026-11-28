"""What the plugin keeps for the user outside MO2's own settings: today only the Load Order Library token.

MO2 shows every plugin setting in plain text in its Settings window and stores it in ModOrganizer.ini, a file
people post when they ask for help. A token does not belong there. This file lies in the user's own Windows
profile (%LOCALAPPDATA%\\Moth Priest), which other accounts on the PC can't read. It is the user's, not one MO2
install's: every MO2 on this account shares it. No Qt and no mobase here.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
FOLDER = "Moth Priest"  # the same folder in LOCALAPPDATA that holds the connection token (plugin.secret_file)
FILE: Path | None = None  # set by the tests; None: the place below


def place() -> Path:
    """Where the file lies: the user's LOCALAPPDATA; without that folder (the tests), next to the plugin."""
    if FILE is not None:
        return FILE
    local = os.environ.get("LOCALAPPDATA", "")
    return Path(local) / FOLDER / "kept.json" if local else HERE / "kept.local.json"


def _all() -> dict[str, str]:
    try:
        found = json.loads(place().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in found.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(found, dict) else {}


def get(name: str) -> str:
    """The kept value, or "" when there is none or the file can't be read."""
    return _all().get(name, "")


def put(name: str, value: str) -> None:
    """Keep a value; an empty one removes it. Raises OSError when the file can't be written."""
    kept = _all()
    if value:
        kept[name] = value
    else:
        kept.pop(name, None)
    target = place()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, target)
