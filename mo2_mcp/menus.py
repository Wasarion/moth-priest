"""Settings menus in the game: Mod Configuration Menus (MCM) and the overlay menus of SKSE plugins.

An MCM is a quest whose script extends SKI_ConfigBase (SkyUI). MCM Helper menus extend MCM_ConfigBase,
which extends SKI_ConfigBase itself. The quest's script property ModName is the menu's name in game
(a "$key" is looked up in the mod's interface translation file); for MCM Helper it is also the name of
the menu's folder under MCM\\Config.

How a menu keeps its settings:
- MCM Helper writes every change to MCM\\Settings\\<id>.ini (the defaults are in MCM\\Config\\<id>\\settings.ini),
  and every new character starts with those values;
- a plain SkyUI menu keeps its values in the save only; some can still save and load a preset file of their
  own through PapyrusUtil (JsonUtil), JContainers or FISS. That is read from the script's string table, so
  it is a strong hint, not proof.

Overlay menus (Community Shaders, IED, OAR and so on) are drawn by SKSE plugins and keep their settings in
files under SKSE\\Plugins. Only plugins known to have one are listed (OVERLAYS).

No MO2 import.
"""

from __future__ import annotations

import collections
import json
from typing import Callable, Iterable, Mapping

from . import bsa, pex, vfs

SKYUI_BASE = "ski_configbase"
HELPER_BASE = "mcm_configbase"

# script type names (lower case) in a script's string table -> the framework they belong to
FRAMEWORKS = {"jsonutil": "PapyrusUtil", "jvalue": "JContainers", "jmap": "JContainers", "jarray": "JContainers",
              "jcontainers": "JContainers", "fissfactory": "FISS", "fissinterface": "FISS"}
FRAMEWORK_DLLS = {"PapyrusUtil": "papyrusutil.dll", "JContainers": "jcontainers64.dll", "FISS": "fiss.dll"}
# words a script that saves or loads its settings uses somewhere (function names, page and option text)
PRESET_WORDS = ("preset", "export", "import", "savesetting", "loadsetting", "saveconfig", "loadconfig",
                "saveprofile", "loadprofile")

# SKSE plugin DLL (lower case) -> (menu name, first part of the names under SKSE\Plugins that hold its settings)
OVERLAYS: dict[str, tuple[str, tuple[str, ...]]] = {
    "communityshaders.dll": ("Community Shaders", ("communityshaders",)),
    "immersiveequipmentdisplays.dll": ("Immersive Equipment Displays (IED)", ("immersiveequipmentdisplays", "ied")),
    "openanimationreplacer.dll": ("Open Animation Replacer", ("openanimationreplacer",)),
    "improvedcamerase.dll": ("Improved Camera", ("improvedcamerase", "improvedcamera")),
    "sksemenuframework.dll": ("SKSE Menu Framework", ("sksemenuframework",)),
    "risaallinonemenu.dll": ("Risa's All In One Menu", ("risaallinonemenu", "risaui")),
}
LAUNCHER_DLL = "risaallinonemenu.dll"
CONFIG_EXT = (".ini", ".toml", ".json", ".yaml", ".yml")
MAX_FILES = 8


def base_of(name: str, load: Callable[[str], pex.Script | None]) -> str | None:
    """"skyui" or "mcm_helper" when the script (lower-case name) extends SKI_ConfigBase, through
    MCM_ConfigBase for "mcm_helper"; None when it doesn't, or a script in the chain can't be read.
    The two base scripts themselves are not menus."""
    kind = "skyui"
    seen: set[str] = set()
    cur = name.lower()
    if cur in (SKYUI_BASE, HELPER_BASE):
        return None
    while cur and cur not in seen:
        seen.add(cur)
        if cur == HELPER_BASE:
            kind = "mcm_helper"
        if cur == SKYUI_BASE:
            return kind
        script = load(cur)
        if script is None:
            return None
        cur = script.parent
    return None


def saving(strings: Iterable[str], dlls: set[str]) -> tuple[str, str | None]:
    """How a plain SkyUI menu keeps its settings, from its script's string table: ("presets", framework)
    when it uses a framework that writes files and a save/load word; ("presets_need", framework) when that
    framework's DLL isn't installed; ("save_only", None) otherwise."""
    low = [s.lower() for s in strings]
    framework = next((FRAMEWORKS[s] for s in low if s in FRAMEWORKS), None)
    if framework is None or not any(w in s for s in low for w in PRESET_WORDS):
        return "save_only", None
    return ("presets" if FRAMEWORK_DLLS[framework] in dlls else "presets_need"), framework


def decode(data: bytes) -> str:
    """Text of a settings or translation file: UTF-16 with a BOM or with NULs, else UTF-8, else cp1252."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if len(data) > 1 and b"\x00" in data[:200]:
        return data.decode("utf-16-le", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def read_ini(data: bytes) -> dict[tuple[str, str], tuple[str, str, str]]:
    """(section, key) in lower case -> (section, key, value) as written. Lines outside a section and
    comments (; #) are skipped; a later duplicate wins, like the game's own INI reading."""
    out: dict[tuple[str, str], tuple[str, str, str]] = {}
    section = ""
    for line in decode(data).splitlines():
        line = line.strip()
        if not line or line[0] in ";#":
            continue
        if line.startswith("[") and "]" in line:
            section = line[1:line.index("]")].strip()
            continue
        if "=" not in line or not section:
            continue
        key, value = line.split("=", 1)
        value = value.split(";", 1)[0].strip() if not value.strip().startswith('"') else value.strip()
        out[(section.lower(), key.strip().lower())] = (section, key.strip(), value)
    return out


def read_translations(data: bytes) -> dict[str, str]:
    """An interface translation file (Interface\\Translations\\<name>_english.txt): lower-case "$key" -> text."""
    out: dict[str, str] = {}
    for line in decode(data).splitlines():
        if line.startswith("$") and "\t" in line:
            key, text = line.split("\t", 1)
            out[key.strip().lower()] = text.strip()
    return out


def translate(text: str, table: Mapping[str, str]) -> str:
    return table.get(text.lower(), text) if text.startswith("$") else text


def read_config(data: bytes) -> dict:
    """An MCM Helper config.json; {} when it can't be read."""
    try:
        cfg = json.loads(decode(data))
    except ValueError:
        return {}
    return cfg if isinstance(cfg, dict) else {}


def labels(cfg: dict) -> dict[tuple[str, str], str]:
    """The text shown for each setting of an MCM Helper menu: (section, key) in lower case -> text.
    Options name their setting in "id" as "key:Section"."""
    out: dict[tuple[str, str], str] = {}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            ident, text = node.get("id"), node.get("text")
            if isinstance(ident, str) and ":" in ident and isinstance(text, str):
                key, section = ident.split(":", 1)
                out.setdefault((section.lower(), key.lower()), text)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(cfg)
    return out


def _same(a: str, b: str) -> bool:
    if a.strip().lower() == b.strip().lower():
        return True
    try:
        return abs(float(a) - float(b)) < 1e-6
    except ValueError:
        return False


def changed_settings(defaults: dict[tuple[str, str], tuple[str, str, str]],
                     user: dict[tuple[str, str], tuple[str, str, str]],
                     names: dict[tuple[str, str], str], table: Mapping[str, str]) -> list[dict[str, str | None]]:
    """The values in the user's settings file that differ from the menu's defaults (or have none),
    in the file's order."""
    out: list[dict[str, str | None]] = []
    for k, (section, key, value) in user.items():
        d = defaults.get(k)
        if d is not None and _same(d[2], value):
            continue
        label = names.get(k, "")
        out.append({"setting": f"{key}:{section}", "label": translate(label, table) if label else None,
                    "value": value, "default": d[2] if d else None})
    return out


def settings_files(prefixes: Iterable[str], paths: Iterable[str]) -> list[str]:
    """Config files under SKSE\\Plugins whose top folder or file name starts with one of the prefixes
    (lower case), user settings first, at most MAX_FILES."""
    found = []
    for p in paths:
        if not p.startswith("skse\\plugins\\") or not p.endswith(CONFIG_EXT):
            continue
        first = p[len("skse\\plugins\\"):].split("\\", 1)[0]
        if any(first.startswith(x) for x in prefixes):
            found.append(p)

    def rank(p: str) -> tuple[int, int, str]:
        name = p.rsplit("\\", 1)[-1]
        return (0 if ("user" in name or "setting" in name) else 1, p.count("\\"), p)
    return sorted(found, key=rank)[:MAX_FILES]


def remember(old: dict | None, now: dict[str, str], when: str, keep_gone: int = 50) -> tuple[dict, list[str], list[str]]:
    """Compare the menus found now (key -> name) with the state saved by the last check.
    Returns the new state, the keys new since then and the keys gone since then. The very first check
    records everything without calling any of it new."""
    first = not isinstance(old, dict) or not isinstance(old.get("menus"), dict)
    known: dict = {} if first or old is None else dict(old["menus"])
    gone_before: dict = {} if first or old is None or not isinstance(old.get("gone"), dict) else dict(old["gone"])
    new = [] if first else [k for k in now if k not in known]
    gone = [k for k in known if k not in now]
    menus = {}
    for k, name in now.items():
        seen = known.get(k, {}).get("first_seen", "") if isinstance(known.get(k), dict) else ""
        menus[k] = {"name": name, "first_seen": when if k in new else seen}
        gone_before.pop(k, None)
    for k in gone:
        entry = known[k] if isinstance(known[k], dict) else {}
        gone_before[k] = {"name": entry.get("name", k), "gone": when}
    if len(gone_before) > keep_gone:
        gone_before = dict(sorted(gone_before.items(), key=lambda kv: kv[1].get("gone", ""))[-keep_gone:])
    return {"checked": when, "menus": menus, "gone": gone_before}, new, gone


class Files:
    """The winning copy of files in the virtual Data folder: their bytes, the mod holding each, and the
    interface translations (shared by check_menus and check_hotkeys)."""

    def __init__(self, inp: vfs.VfsInput, index: vfs.Vfs, origin: dict[str, str] | None = None):
        self.inp, self.index = inp, index
        self.origin = origin or {}                     # lower-case plugin name -> its mod, for files in BSAs
        self.cache: dict[str, dict[str, bsa.BsaEntry]] = {}
        self.tables: dict[str, dict[str, str]] = {}

    def raw(self, path: str) -> tuple[bytes, vfs.Source] | None:
        srcs = self.index.files.get(path)
        if not srcs:
            return None
        try:
            return vfs.read(self.inp, path, srcs[0], self.cache), srcs[0]
        except (OSError, KeyError, ValueError):
            return None

    def holder(self, path: str) -> str | None:
        """The mod that wins the file (for a file in a BSA, the mod of the plugin that loads the BSA)."""
        srcs = self.index.files.get(path)
        if not srcs:
            return None
        return srcs[0].owner if srcs[0].kind != "bsa" else self.origin.get(srcs[0].owner.lower(), srcs[0].owner)

    def table(self, stem: str) -> Mapping[str, str]:
        """The translations of one mod's file, falling back to every English translation file: the game
        loads them all, and a patch plugin often uses the keys of the file of the mod it patches."""
        stem = stem.lower()
        if stem not in self.tables:
            got = self.raw(f"interface\\translations\\{stem}_english.txt")
            self.tables[stem] = read_translations(got[0]) if got else {}
        if "*" not in self.tables:
            self.tables["*"] = {}
            for path in self.index.files:
                if path.startswith("interface\\translations\\") and path.endswith("_english.txt"):
                    got = self.raw(path)
                    if got:
                        for k, v in read_translations(got[0]).items():
                            self.tables["*"].setdefault(k, v)
        return collections.ChainMap(self.tables[stem], self.tables["*"])


# -- values a plain SkyUI menu keeps in the save ------------------------------------
def option_name(member: str) -> str:
    """A script variable's name as a setting: an auto property's hidden variable ::Name_var becomes Name."""
    if member.startswith("::") and member.lower().endswith("_var"):
        return member[2:-4]
    return member


def is_option_id(member: str, value: object) -> bool:
    """SkyUI option IDs (which line of the menu an option is on), not settings: ints named ...OID..., ...ID,
    bid_..., or _name_X with a one-letter type suffix (_B, _S, _M: iHUD, DynDOLOD)."""
    if not isinstance(value, int) or isinstance(value, bool):
        return False
    low = option_name(member).lower()
    return ("oid" in low or low.endswith("id") or low.startswith(("bid_", "id_"))
            or (low.startswith("_") and len(low) > 3 and low[-2] == "_" and low[-1].isalpha()))


TYPE_DEFAULTS: dict[str, object] = {"bool": False, "int": 0, "float": 0.0, "string": ""}


def same_value(a: object, b: object) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b) if isinstance(a, (bool, int)) and isinstance(b, (bool, int)) else a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-4
    return a == b


def saved_changes(members: list[tuple[str, str]], values: list, skip: int,
                  defaults: Mapping[str, object]) -> list[dict]:
    """The settings a menu script keeps in the save that differ from the script's defaults. members/values: the
    instance's variables in order; skip: how many belong to SkyUI's own base scripts; defaults: lower-case
    variable name -> its starting value (the script's initial value, or the value the quest's properties set;
    None = declared without one, so false / 0 / 0.0 / "" by its type). Objects, arrays, option IDs and
    variables the script doesn't declare are left out."""
    out = []
    for (member, kind), value in list(zip(members, values))[skip:]:
        if value is None or isinstance(value, tuple) or is_option_id(member, value):
            continue
        low = member.lower()
        if low not in defaults:
            continue
        default = defaults[low]
        if default is None:                            # declared without a starting value: the type's own
            default = TYPE_DEFAULTS.get(kind.lower())
            if default is None:
                continue
        if same_value(value, default):
            continue
        shown = round(value, 4) if isinstance(value, float) else value
        was = round(default, 4) if isinstance(default, float) else default
        out.append({"setting": option_name(member), "type": kind, "value": shown, "default": was})
    return out
