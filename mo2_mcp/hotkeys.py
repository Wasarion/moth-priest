"""Hotkeys in the build: the game's own controls and the keys mods bind, by key, and where two collide.

Keys come in two code systems, so every key is turned into a name before comparing:
- DirectInput scan codes (DIK; what the game, SkyUI/MCM Helper, SSE Display Tweaks, OAR and Risa's menu use);
- Windows virtual-key codes (VK; Community Shaders, Improved Camera, Crash Logger).
Windows' F13-F24 have no key on a normal keyboard: Risa's All In One Menu moves the keys of menus it
launches there, so they are listed but never count as a conflict.

Sources:
- the game's control map (Interface\\Controls\\PC\\controlmap.txt, or ControlMap_Custom.txt in My Games when the
  keys were remapped in game): the Gameplay block only, keyboard column;
- MCM Helper menus: options of type "keymap" in MCM\\Config\\<menu>\\config.json, valued from the user's
  MCM\\Settings\\<menu>.ini, else the menu's settings.ini (SkyUI's own "Controls" keys work in its menus only);
- MCM Helper's MCM\\Settings\\keybinds.json (keys bound to a menu action);
- known SKSE plugin settings (KNOWN below);
- as guesses, listed apart and never counted as conflicts: settings of other SKSE plugins that look like a hotkey
  (guessed_bindings), and the hotkeys plain SkyUI menus keep in the save (save_bindings).

Each binding has a context. Two bindings collide when they have the same key and modifiers, come from
different places and their contexts overlap: "global" (an overlay or tool key that works everywhere) overlaps
everything, the others only themselves ("game", "menu", "photo mode").
No MO2 import.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from typing import Iterable, Mapping

from . import menus

DIK = {
    0x01: "Esc", 0x02: "1", 0x03: "2", 0x04: "3", 0x05: "4", 0x06: "5", 0x07: "6", 0x08: "7", 0x09: "8", 0x0A: "9",
    0x0B: "0", 0x0C: "-", 0x0D: "=", 0x0E: "Backspace", 0x0F: "Tab", 0x10: "Q", 0x11: "W", 0x12: "E", 0x13: "R",
    0x14: "T", 0x15: "Y", 0x16: "U", 0x17: "I", 0x18: "O", 0x19: "P", 0x1A: "[", 0x1B: "]", 0x1C: "Enter",
    0x1D: "Left Ctrl", 0x1E: "A", 0x1F: "S", 0x20: "D", 0x21: "F", 0x22: "G", 0x23: "H", 0x24: "J", 0x25: "K",
    0x26: "L", 0x27: ";", 0x28: "'", 0x29: "§/~", 0x2A: "Left Shift", 0x2B: "\\", 0x2C: "Z", 0x2D: "X", 0x2E: "C",
    0x2F: "V", 0x30: "B", 0x31: "N", 0x32: "M", 0x33: ",", 0x34: ".", 0x35: "/", 0x36: "Right Shift",
    0x37: "Num *", 0x38: "Left Alt", 0x39: "Space", 0x3A: "Caps Lock", 0x3B: "F1", 0x3C: "F2", 0x3D: "F3",
    0x3E: "F4", 0x3F: "F5", 0x40: "F6", 0x41: "F7", 0x42: "F8", 0x43: "F9", 0x44: "F10", 0x45: "Num Lock",
    0x46: "Scroll Lock", 0x47: "Num 7", 0x48: "Num 8", 0x49: "Num 9", 0x4A: "Num -", 0x4B: "Num 4",
    0x4C: "Num 5", 0x4D: "Num 6", 0x4E: "Num +", 0x4F: "Num 1", 0x50: "Num 2", 0x51: "Num 3", 0x52: "Num 0",
    0x53: "Num .", 0x56: "<>", 0x57: "F11", 0x58: "F12", 0x64: "F13", 0x65: "F14", 0x66: "F15", 0x9C: "Num Enter", 0x9D: "Right Ctrl", 0xB5: "Num /",
    0xB7: "Print Screen", 0xB8: "Right Alt", 0xC5: "Pause", 0xC7: "Home", 0xC8: "Up", 0xC9: "Page Up",
    0xCB: "Left", 0xCD: "Right", 0xCF: "End", 0xD0: "Down", 0xD1: "Page Down", 0xD2: "Insert", 0xD3: "Delete",
    0xDB: "Left Win", 0xDC: "Right Win", 0xDD: "Apps", 0x94: "Kanji",
    # mouse buttons and wheel as SkyUI and SKSE number them (0x10A and up are gamepad buttons: not read)
    0x100: "Left Mouse", 0x101: "Right Mouse", 0x102: "Middle Mouse", 0x103: "Mouse 4", 0x104: "Mouse 5",
    0x105: "Mouse 6", 0x106: "Mouse 7", 0x107: "Mouse 8", 0x108: "Wheel Up", 0x109: "Wheel Down",
}

VK = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt", 0x13: "Pause",
    0x14: "Caps Lock", 0x1B: "Esc", 0x20: "Space", 0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home",
    0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down", 0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete",
    0x5B: "Left Win", 0x5C: "Right Win", 0x5D: "Apps", 0x60: "Num 0", 0x61: "Num 1", 0x62: "Num 2", 0x63: "Num 3",
    0x64: "Num 4", 0x65: "Num 5", 0x66: "Num 6", 0x67: "Num 7", 0x68: "Num 8", 0x69: "Num 9", 0x6A: "Num *",
    0x6B: "Num +", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /", 0x90: "Num Lock", 0x91: "Scroll Lock",
    0xA0: "Left Shift", 0xA1: "Right Shift", 0xA2: "Left Ctrl", 0xA3: "Right Ctrl", 0xA4: "Left Alt",
    0xA5: "Right Alt", 0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "§/~", 0xDB: "[",
    0xDC: "\\", 0xDD: "]", 0xDE: "'", 0xE2: "<>",
}
VK.update({0x30 + i: str(i) for i in range(10)})
VK.update({0x41 + i: chr(0x41 + i) for i in range(26)})
VK.update({0x70 + i: f"F{i + 1}" for i in range(24)})
NO_KEY = {f"F{n}" for n in range(13, 25)}          # no such key on a normal keyboard

CONTROL_MAP = "interface\\controls\\pc\\controlmap.txt"
CUSTOM_CONTROL_MAP = "ControlMap_Custom.txt"      # in My Games\Skyrim Special Edition, written by the game's remap


@dataclass
class Binding:
    key: str                         # the key's name ("End", "F10", "Left Mouse")
    action: str                      # what it does, as the source names it
    mod: str                         # the mod (or "Skyrim" for the game's controls)
    source: str                      # file and setting it was read from
    context: str = "game"            # game | menu | photo mode | global
    modifiers: list[str] = field(default_factory=list)  # "Shift", "Ctrl", "Alt"
    file: str = ""                   # the file alone: keys from one file never conflict with each other

    def combo(self) -> str:
        return "+".join(self.modifiers + [self.key])


GAMEPAD_FIRST = 0x10A


def dik_name(code: int) -> str | None:
    """A DirectInput key's name; None for "no key" (0, 0xFF, -1) and for gamepad buttons (this is a
    keyboard and mouse check)."""
    if code <= 0 or code == 0xFF or code >= GAMEPAD_FIRST:
        return None
    return DIK.get(code, f"key {code:#x}")


def vk_name(code: int) -> str | None:
    if code <= 0:
        return None
    return VK.get(code, f"vk {code:#x}")


def overlaps(a: str, b: str) -> bool:
    return a == b or "global" in (a, b)


def _int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        v = value.strip().strip('"')
        try:
            return int(v, 16) if v.lower().startswith("0x") else int(float(v))
        except ValueError:
            return None
    return None


# -- the game's controls -----------------------------------------------------------
def control_map(text: str, source: str) -> list[Binding]:
    """The keyboard keys of the Gameplay block (the first block) of a control map. A field may hold
    alternatives ("0x02,0x4f") and combos ("0x1d+0xb7"); "!0,Event" references and 0xff are skipped."""
    out: list[Binding] = []
    for line in text.splitlines():
        if line.startswith("//"):
            continue
        if not line.strip():
            if out:
                break                                  # the Gameplay block ends at its first blank line
            continue
        fields = [f for f in line.split("\t") if f.strip()]
        if len(fields) < 2 or fields[1].startswith("!"):
            continue
        event = fields[0].strip()
        for alt in fields[1].split(","):
            parts = [_int(p) for p in alt.split("+")]
            names = [dik_name(p) for p in parts if p is not None]
            if not names or any(n is None for n in names):
                continue
            keys = [n for n in names if n]
            mods = [k.split()[-1] for k in keys[:-1]]  # "Left Ctrl" -> "Ctrl"
            b = Binding(keys[-1], event, "Skyrim", source, "game", mods, source)
            if not any((o.combo(), o.action) == (b.combo(), b.action) for o in out):  # Left and Right Ctrl: one Ctrl
                out.append(b)
    return out


# -- MCM Helper -----------------------------------------------------------------------
def label_text(text: str, table: Mapping[str, str]) -> str:
    """An option's label as shown: a "$key" translated; SkyUI's templates ("$Group {1}", "{$Group}/{$Ungroup}")
    with each $word translated or, if the key isn't found, just stripped of its $ and braces."""
    whole = menus.translate(text, table)
    if "$" not in whole:
        return whole

    def word(m: re.Match[str]) -> str:
        return menus.translate(m.group(0), table).lstrip("$")
    out = re.sub(r"\$[A-Za-z0-9_]+", word, text)
    return out.replace("{", "").replace("}", "").strip()


def helper_keymaps(cfg: dict) -> list[tuple[str, str, str]]:
    """(section, key, label) of every option of type "keymap" in an MCM Helper config.json."""
    out: list[tuple[str, str, str]] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            ident = node.get("id")
            if node.get("type") == "keymap" and isinstance(ident, str) and ":" in ident:
                key, section = ident.split(":", 1)
                text = node.get("text")
                out.append((section, key, text if isinstance(text, str) else key))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(cfg)
    return out


def helper_bindings(ident: str, name: str, mod: str, cfg: dict, defaults: dict, user: dict,
                    table: Mapping[str, str] | None = None) -> list[Binding]:
    """The keys of one MCM Helper menu. defaults / user: menus.read_ini results. SkyUI's own menu binds keys
    for its inventory menus only (context "menu")."""
    out = []
    for section, key, label in helper_keymaps(cfg):
        k = (section.lower(), key.lower())
        raw = (user.get(k) or defaults.get(k) or (None, None, None))[2]
        code = _int(raw)
        kname = dik_name(code) if code is not None else None
        if kname is None:
            continue
        file = f"MCM\\Settings\\{ident}.ini" if k in user else f"MCM\\Config\\{ident}\\settings.ini"
        context = "menu" if ident.lower() == "skyui_se" else "game"
        out.append(Binding(kname, f"{name}: {label_text(label, table or {})}", mod, f"{file} [{section}] {key}", context,
                           file=f"MCM\\Config\\{ident}"))
    return out


def helper_keybinds(data: bytes, mod: str) -> list[Binding]:
    """MCM Helper's MCM\\Settings\\keybinds.json: keys bound to menu actions ({"keybinds": [{"keycode", "modName",
    "id"}]}); anything else in the file is ignored."""
    try:
        doc = json.loads(data.decode("utf-8-sig", "replace"))
    except ValueError:
        return []
    items = doc.get("keybinds") if isinstance(doc, dict) else doc
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        code = _int(item.get("keycode"))
        kname = dik_name(code) if code is not None else None
        if kname:
            what = f"{item.get('modName', '?')}: {item.get('id', '?')}"
            out.append(Binding(kname, what, mod, "MCM\\Settings\\keybinds.json", "game", file="MCM\\Settings\\keybinds.json"))
    return out


# -- known SKSE plugin settings -----------------------------------------------------
@dataclass
class Known:
    name: str                        # the mod's usual name, for the action text
    files: tuple[str, ...]           # candidate paths under Data (lower case), first found wins
    keys: tuple[tuple[str, str], ...]  # (setting, action)
    codes: str                       # "dik" | "vk"
    context: str = "global"
    shift: str = ""                  # settings that switch a modifier on (same section), "" if none
    ctrl: str = ""
    alt: str = ""
    combo: str = ""                  # SSE Display Tweaks: ComboKey 1 Shift, 2 Ctrl, 3 Alt
    enabled: str = ""                # a true/false setting that must be on for the keys to count


KNOWN = [
    Known("Community Shaders", ("skse\\plugins\\communityshaders\\settingsuser.json",
                                "skse\\plugins\\communityshaders\\settingsdefault.json"),
          (("ToggleKey", "open the menu"), ("EffectToggleKey", "effects on/off"), ("OverlayToggleKey", "overlay"),
           ("CSEditorToggleKey", "editor"), ("Effects11ToggleKey", "Effects11 on/off"), ("Effects11EditorKey", "Effects11 editor"),
           ("ScreenshotKey", "screenshot"), ("ShaderBlockPrevKey", "previous shader block"),
           ("ShaderBlockNextKey", "next shader block")), "vk"),
    Known("Improved Camera", ("skse\\plugins\\improvedcamerase\\profiles\\default.json",),
          (("iCaptureKey", "photo mode: screenshot"), ("iHideUIKey", "photo mode: hide menu"),
           ("iToggleInputKey", "photo mode: switch UI / camera"), ("iKey", "key")), "vk", "photo mode"),
    Known("Open Animation Replacer", ("skse\\plugins\\openanimationreplacer.ini",),
          (("uToggleUIKey", "open the menu"),), "dik", shift="uToggleUIKeyShift", ctrl="uToggleUIKeyCtrl",
          alt="uToggleUIKeyAlt"),
    Known("SSE Display Tweaks", ("skse\\plugins\\ssedisplaytweaks.ini",),
          (("ToggleKey", "frame limit on/off"),), "dik", combo="ComboKey"),
    Known("Risa's All In One Menu", ("skse\\plugins\\risaallinonemenu\\settings\\risaallinonemenu.ini",
                                     "skse\\plugins\\risaallinonemenu\\defaults\\risaallinonemenu.ini"),
          (("HotkeyDIK", "open the launcher"),), "dik", shift="HotkeyShift", ctrl="HotkeyCtrl", alt="HotkeyAlt"),
    Known("Crash Logger", ("skse\\plugins\\crashlogger.ini",),
          (("Thread Dump Hotkey", "thread dump (hangs)"),), "vk", enabled="Enable Thread Dump Hotkey"),
    Known("Immersive Equipment Displays", ("skse\\plugins\\immersiveequipmentdisplays.ini",),
          (("ToggleKeys", "open the menu"), ("TogglePlayerDisplayKeys", "player's displays on/off")), "dik"),
]
MODIFIERS = ["Ctrl", "Shift", "Alt"]


def _settings(path: str, data: bytes) -> dict[str, object]:
    """Every setting of an INI (any section) or a JSON file (any depth), lower-case name -> value."""
    out: dict[str, object] = {}
    if path.endswith(".json"):
        try:
            doc = json.loads(data.decode("utf-8-sig", "replace"))
        except ValueError:
            return out

        def walk(node: object) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    if isinstance(v, (dict, list)) and not (isinstance(v, list) and v and all(isinstance(x, (int, float)) for x in v)):
                        walk(v)
                    else:
                        out.setdefault(str(k).lower(), v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(doc)
        return out
    for (_section, key), (_s, _k, value) in menus.read_ini(data).items():
        out.setdefault(key, value)
    return out


def _true(value: object) -> bool:
    return str(value).strip().strip('"').lower() in ("1", "true", "yes", "on")


def known_bindings(spec: Known, path: str, data: bytes, mod: str) -> list[Binding]:
    s = _settings(path, data)
    if spec.enabled and not _true(s.get(spec.enabled.lower(), "true")):
        return []
    name_of = dik_name if spec.codes == "dik" else vk_name
    mods: list[str] = []
    for flag, label in ((spec.ctrl, "Ctrl"), (spec.shift, "Shift"), (spec.alt, "Alt")):
        if flag and _true(s.get(flag.lower(), "0")):
            mods.append(label)
    if spec.combo:
        mods += {1: ["Shift"], 2: ["Ctrl"], 3: ["Alt"]}.get(_int(s.get(spec.combo.lower())) or 0, [])
    out = []
    for setting, action in spec.keys:
        value = s.get(setting.lower())
        if isinstance(value, list):                    # a key combo as a list of codes, the main key last
            codes = value
        elif isinstance(value, str) and ("," in value or "+" in value):  # "17, 16, 123": Ctrl, Shift, F12; "0x2A+0x0E"
            codes = [x for x in re.split(r"[,+\s]+", value) if x]
        else:
            codes = [value]
        names = [name_of(c) for c in (_int(x) for x in codes) if c is not None]
        names = [n for n in names if n]
        if not names:
            continue
        out.append(Binding(names[-1], f"{spec.name}: {action}", mod, f"{path} {setting}", spec.context,
                           _held(mods + names[:-1]), path))
    return out


def _held(names: list[str]) -> list[str]:
    """The keys held with a hotkey: Ctrl, Shift, Alt first (Left/Right dropped), then any other key by name."""
    short = [n.split()[-1] if n.split()[-1] in MODIFIERS else n for n in names]
    return [m for m in MODIFIERS if m in short] + list(dict.fromkeys(n for n in short if n not in MODIFIERS))


# -- guesses: other SKSE plugins' settings that look like a hotkey ---------------------
# The idea of finding hotkeys by the names of settings is from "MO2 Hotkey Manager" by MissLafka (Nexus Mods,
# Skyrim Special Edition mod 200842); no code is taken from it.
GUESS_MAX_BYTES = 256 * 1024       # larger settings files are data, not settings
# A name that says "hotkey": one of these words anywhere, or the word Key at its end (ToggleKey, uToggleUIKey,
# toggle_key, key) - but not letters that merely end in "key" (iMonkey).
_GUESS_WORD = re.compile(r"hotkey|keycode|shortcut|keybind")
_GUESS_WORD_END = re.compile(r"(hotkey|keycode|shortcut|keybind|keybinding)s?$")
_GUESS_END = re.compile(r"Key(s|Code|DIK)?$|(^|_)key(s|code)?$")     # in a settings file: "ToggleKey", not "iMonkey"
_GUESS_END_SAVE = re.compile(r"key(s|code)?$")                       # script variables are often all in lower
#                                                                      case (TK Dodge's "dodgekey")
# ...and is not a setting about a key: its modifier, its name, a count, a gamepad button, a time,
_GUESS_NOT = ("keyword", "enable", "delay", "speed", "time", "duration", "repeat", "count", "cooldown", "modifier",
              "name", "index", "type", "max", "gamepad", "controller", "joy")
# or the key a script last saw ("iLastKey", "iNumKeys"),
_GUESS_SEEN = re.compile(r"(num|last|pressed|selected|current|prev|previous)_?key(s|code)?$")
# or, when the hotkey word is not the last one, something about the hotkey ("iHotkeyMode", "iShortcutSlot").
# "menu" is not in this list: "HotkeyOpenMenu" is the commonest hotkey of all.
_GUESS_ABOUT = ("opt", "state", "mode", "action", "slot", "level", "page")
_CODE = re.compile(r"^(0x[0-9a-fA-F]{1,4}|[0-9]{1,5})$")
_KNOWN_FILES = {f for spec in KNOWN for f in spec.files}
_KNOWN_FOLDERS = {f.split("\\")[2] for f in _KNOWN_FILES if f.count("\\") >= 3}


def _hotkey_name(setting: str, from_save: bool = False) -> bool:
    """Whether a setting's (or a script variable's) name looks like a hotkey."""
    name = setting.lower()
    if any(word in name for word in _GUESS_NOT) or _GUESS_SEEN.search(name):
        return False
    if _GUESS_WORD_END.search(name) or (_GUESS_END_SAVE.search(name) if from_save else _GUESS_END.search(setting)):
        return True
    return bool(_GUESS_WORD.search(name)) and not any(word in name for word in _GUESS_ABOUT)


def guess_here(path: str) -> bool:
    """Is this file (VFS path, lower case) searched for guessed hotkeys? An SKSE plugin's .ini, .toml or .json
    settings file that no known plugin (KNOWN) owns."""
    parts = path.split("\\")
    if parts[:2] != ["skse", "plugins"] or len(parts) < 3 or not path.endswith((".ini", ".toml", ".json")):
        return False
    return path not in _KNOWN_FILES and not (len(parts) > 3 and parts[2] in _KNOWN_FOLDERS)


def _code(value: object) -> int | None:
    """A whole-number key code: an int, or text like "34" or "0x22". Decimals and true/false are not codes."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip().strip('"')
        if _CODE.match(text):
            return int(text, 16) if text[:2].lower() == "0x" else int(text)
    return None


def guessed_bindings(path: str, data: bytes, mod: str) -> list[Binding]:
    """Settings in a file of an SKSE plugin this module doesn't know that look like hotkeys: the name says so
    (hotkey, keycode, shortcut, keybind, ...key) and the value is a DirectInput key code with a name, or several
    joined by + or commas. A guess: the setting may be something else, and a plugin that uses Windows key codes
    gets the wrong key name."""
    found: list[tuple[str, str, object]] = []          # (where in the file, setting, value)
    if path.endswith(".ini"):
        found = [(f"[{section}] ", key, value) for section, key, value in menus.read_ini(data).values()]
    else:
        def walk(node: object) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    if isinstance(v, list) and v and all(isinstance(x, int) and not isinstance(x, bool) for x in v):
                        found.append(("", str(k), v))          # a combination as a list of codes
                    elif isinstance(v, (dict, list)):
                        walk(v)
                    else:
                        found.append(("", str(k), v))
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        try:
            text = menus.decode(data)
            walk(json.loads(text) if path.endswith(".json") else tomllib.loads(text))
        except (ValueError, RecursionError):                   # not JSON/TOML, or nested absurdly deep
            return []
    out = []
    for where, setting, value in found:
        if not _hotkey_name(setting):
            continue
        if isinstance(value, list):
            parts = value
        else:
            parts = re.split(r"[,+\s]+", value.strip().strip('"')) if isinstance(value, str) else [value]
        codes = [_code(x) for x in parts if x != ""]
        if not codes or any(c is None or c < 2 or c not in DIK for c in codes):
            continue
        names = [DIK[c] for c in codes if c is not None]
        out.append(Binding(names[-1], setting, mod, f"{path} {where}{setting}", "guess", _held(names[:-1]), path))
    return out


# -- guesses: the hotkeys plain SkyUI menus keep in the save ---------------------------
def save_bindings(script: str, menu: str, members: list[tuple[str, str]], values: list, skip: int, mod: str,
                  save_name: str) -> list[Binding]:
    """The hotkeys a plain SkyUI menu keeps in a save: the whole-number variables of its script whose name looks
    like a hotkey and whose value is a DirectInput key code with a name. members/values: the script instance's
    variables in order (saves.ScriptData); skip: how many belong to SkyUI's own base script. Option IDs, unbound
    keys (0, -1) and everything that is not a whole number are left out. A guess, like guessed_bindings."""
    out = []
    for (member, _kind), value in list(zip(members, values))[skip:]:
        if isinstance(value, bool) or not isinstance(value, int) or menus.is_option_id(member, value):
            continue
        setting = menus.option_name(member)
        if not _hotkey_name(setting, from_save=True) or value < 2 or value not in DIK:
            continue
        out.append(Binding(DIK[value], f"{menu}: {setting}", mod, f"save {save_name}: {script} {member}", "guess",
                           [], f"save:{script}"))
    return out


# -- conflicts ---------------------------------------------------------------------
def conflicts(bindings: Iterable[Binding]) -> list[dict]:
    """Keys bound by more than one place (another file or mod) in overlapping contexts. Keys from one file never
    conflict with each other (a mod's own menus decide that), and F13-F24 (no key on a keyboard) never do."""
    by_combo: dict[str, list[Binding]] = {}
    for b in bindings:
        if b.key in NO_KEY:
            continue
        by_combo.setdefault(b.combo(), []).append(b)
    out = []
    for combo, group in sorted(by_combo.items()):
        clash = [b for b in group if any(o is not b and (o.mod, o.file) != (b.mod, b.file) and overlaps(o.context, b.context)
                                         for o in group)]
        if len({(b.mod, b.file) for b in clash}) > 1:
            out.append({"key": combo, "bindings": clash})
    return out
