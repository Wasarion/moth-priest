"""Builds the release zip of Moth Priest: the file that goes on GitHub Releases and on Nexus Mods.

    python tools/build_release.py                 builds dist/Moth-Priest-<version>.zip
    python tools/build_release.py --tag v1.0.0    the same, but stops if the tag is not "v" + the plugin's version

The zip holds one folder, mo2_mcp, to unpack into Mod Organizer 2's "plugins" folder. It needs only Python's
standard library. Building the same commit twice gives the same file, byte for byte."""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / "mo2_mcp"

# Files the plugin writes on a user's PC (the connection files hold a token) and Python's cache: never in a release.
LEFT_OUT_NAMES = {"connection.json", "connection.secret.json", "tools.json", "kept.local.json"}
LEFT_OUT_ENDINGS = (".tmp", ".pyc")
LEFT_OUT_FOLDERS = {"__pycache__"}

INSTALL = """Moth Priest {version} - AI assistant for Mod Organizer 2 (MCP server)

Install
1. Close Mod Organizer 2.
2. Unpack this zip into the "plugins" folder of your Mod Organizer 2 install. You then have the folder
       <MO2>\\plugins\\mo2_mcp
   with plugin.py, bridge.ps1 and the other files in it. When you update, let the new files replace the old ones.
   Don't use MO2's own "Install a new mod" button or Nexus's "Mod Manager Download" for this zip: Moth Priest
   is a plugin for MO2 itself, not a mod for the game.
3. Start Mod Organizer 2. "Moth Priest" is now in MO2's Tools menu (the puzzle-piece button).
   The Moth Priest theme for MO2 is copied in too: choose it in Settings > General > Style, if you like.
4. Connect your AI app: in MO2 open Tools > Moth Priest > Connect.
   - Claude desktop app: click "Connect the Claude app for me". MO2 asks first.
   - Another AI app: the same page shows the exact lines to add, with a Copy button.
5. Quit the AI app completely (also from the system tray) and start it again. Do that after every update too.

Needs Windows and Mod Organizer 2 2.5.x.
The full guide, the safety notes and the list of tools: https://github.com/Wasarion/moth-priest
Licence: see LICENSE.txt.
"""


def version() -> str:
    """The plugin's version, as plugin.py states it."""
    found = re.search(r'^VERSION = "([^"]+)"', (PLUGIN / "plugin.py").read_text(encoding="utf-8"), re.MULTILINE)
    if not found:
        raise SystemExit("No VERSION line found in mo2_mcp/plugin.py.")
    return found.group(1)


def check_tag(tag: str) -> None:
    """A release must be tagged v + the plugin's version, so that the zip, the tag and what MO2 shows agree."""
    want = "v" + version()
    if tag != want:
        raise SystemExit(f"The release tag {tag!r} does not match the plugin's version: it should be {want!r}. "
                         f"Change VERSION in mo2_mcp/plugin.py (in a pull request) or use the tag {want}.")


def changelog_has(ver: str) -> bool:
    """True when CHANGELOG.md has a section for this version."""
    return re.search(rf"^## {re.escape(ver)}\s*$", (REPO / "CHANGELOG.md").read_text(encoding="utf-8"), re.MULTILINE) is not None


def _stamp() -> tuple[int, int, int, int, int, int]:
    """The date every file in the zip gets: the time of the commit being built (the same on every PC, so the zip
    is too). Without git, a fixed date."""
    try:
        seconds = int(subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=REPO, capture_output=True, text=True, check=True).stdout)
    except (OSError, ValueError, subprocess.CalledProcessError):
        return (2020, 1, 1, 0, 0, 0)
    return time.gmtime(seconds)[:6]


def _wanted(path: Path, source: Path) -> bool:
    relative = path.relative_to(source)
    return (path.is_file() and path.name not in LEFT_OUT_NAMES and not path.name.endswith(LEFT_OUT_ENDINGS)
            and not LEFT_OUT_FOLDERS.intersection(relative.parts))


def build(out: str | Path, source: str | Path = PLUGIN) -> Path:
    """Writes Moth-Priest-<version>.zip into the folder `out` and returns its path."""
    ver = version()
    source = Path(source)
    files: dict[str, bytes] = {f"mo2_mcp/{path.relative_to(source).as_posix()}": path.read_bytes()
                               for path in source.rglob("*") if _wanted(path, source)}
    files["mo2_mcp/LICENSE.txt"] = (REPO / "LICENSE").read_bytes()
    files["mo2_mcp/INSTALL.txt"] = INSTALL.format(version=ver).replace("\n", "\r\n").encode("utf-8")  # Windows line ends

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"Moth-Priest-{ver}.zip"
    stamp = _stamp()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):  # a fixed order, a fixed date and fixed file rights: the same zip every time
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name], compresslevel=9)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the release zip of Moth Priest.")
    parser.add_argument("--tag", help="the release's tag; must be v + the plugin's version")
    parser.add_argument("--out", default=str(REPO / "dist"), help="folder for the zip (default: dist)")
    args = parser.parse_args()
    ver = version()
    if args.tag is not None:
        check_tag(args.tag)
        if not changelog_has(ver):
            raise SystemExit(f"CHANGELOG.md has no section '## {ver}': write what is new before releasing.")
    target = build(args.out)
    with zipfile.ZipFile(target) as archive:
        count = len(archive.namelist())
    print(f"{target}  ({count} files, {target.stat().st_size // 1024} KB)")
    print(f"sha256 {hashlib.sha256(target.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
