"""Read and change the Creation Kit's settings files, one setting at a time.

Three files sit beside CreationKit.exe:
- CreationKit.ini: the Creation Kit's own settings. Bethesda replaces it on updates and the Creation Kit
  rewrites it, so it is only read here.
- CreationKitCustom.ini: the user's overrides. A setting here wins over CreationKit.ini, and nothing but
  the user (and this module) writes it. Changes to INI settings go here.
- CreationKitPlatformExtended.toml: the settings of Creation Kit Platform Extended (CKPE). Every line has
  the form  name=value  # comment ; changing a value keeps the comment and the layout.

Files are handled as text with their line ends kept, so a change touches one line only.
No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

INI_MAIN = "CreationKit.ini"
INI_CUSTOM = "CreationKitCustom.ini"
CKPE = "CreationKitPlatformExtended.toml"

_SECTION = re.compile(r"^\s*\[([^\]\r\n]+)\]\s*$")
_INI_LINE = re.compile(r"^\s*([^=;\[\r\n][^=\r\n]*?)\s*=\s*(.*?)\s*$")
# name=value, then optional spaces and a # comment; a value is 'text' (may hold #) or anything up to a # or the end
_TOML_LINE = re.compile(r"^(\s*)([A-Za-z_][\w.]*)(\s*=\s*)('[^']*'|[^#\r\n]*?)(\s*(?:#.*)?)$")
_BAD_NAME = re.compile(r"[\r\n\[\]=]")


@dataclass
class Setting:
    section: str
    key: str
    value: str
    line: int          # index into the file's lines
    comment: str = ""  # CKPE only: the text after # on the same line


def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _end(line: str) -> str:
    return line[len(line.rstrip("\r\n")):]


def read_ini(text: str) -> list[Setting]:
    out: list[Setting] = []
    section = ""
    for i, raw in enumerate(_lines(text)):
        line = raw.rstrip("\r\n")
        m = _SECTION.match(line)
        if m:
            section = m.group(1).strip()
            continue
        m = _INI_LINE.match(line)
        if m:
            out.append(Setting(section, m.group(1), m.group(2), i))
    return out


def read_ckpe(text: str) -> list[Setting]:
    out: list[Setting] = []
    section = ""
    for i, raw in enumerate(_lines(text)):
        line = raw.rstrip("\r\n")
        m = _SECTION.match(line)
        if m:
            section = m.group(1).strip()
            continue
        m = _TOML_LINE.match(line)
        if m:
            out.append(Setting(section, m.group(2), m.group(4).strip(), i, m.group(5).strip().lstrip("#").strip()))
    return out


def find(settings: list[Setting], section: str, key: str) -> Setting | None:
    """The setting with this section and name (upper/lower case ignored); the last one if it is there twice."""
    hits = [s for s in settings if s.section.lower() == section.lower() and s.key.lower() == key.lower()]
    return hits[-1] if hits else None


def check_names(section: str, key: str, value: str) -> None:
    if not section.strip() or not key.strip() or _BAD_NAME.search(section) or _BAD_NAME.search(key):
        raise ValueError("Give 'section' and 'key' as they are written in the file, without [ ] or =.")
    if "\n" in value or "\r" in value:
        raise ValueError("A value must fit on one line.")


def set_ini(text: str, section: str, key: str, value: str) -> tuple[str, str | None]:
    """The text of CreationKitCustom.ini with one setting changed or added, and the old value (None: new)."""
    check_names(section, key, value)
    lines = _lines(text)
    newline = next((_end(ln) for ln in lines if _end(ln)), "\r\n")
    old = find(read_ini(text), section, key)
    if old:
        lines[old.line] = f"{old.key}={value}{_end(lines[old.line]) or newline}"
        return "".join(lines), old.value
    if lines and not _end(lines[-1]):
        lines[-1] += newline
    last = None  # the last line of this section, so the setting is added at its end
    current = ""
    for i, raw in enumerate(lines):
        m = _SECTION.match(raw.rstrip("\r\n"))
        if m:
            current = m.group(1).strip()
        if current.lower() == section.lower() and raw.strip():
            last = i
    if last is None:
        blank = [newline] if lines and lines[-1].strip() else []
        lines += blank + [f"[{section}]{newline}", f"{key}={value}{newline}"]
    else:
        lines.insert(last + 1, f"{key}={value}{newline}")
    return "".join(lines), None


def _kind(value: str) -> str:
    if value in ("true", "false"):
        return "true/false"
    if value.startswith("'") and value.endswith("'") and len(value) >= 2:
        return "text"
    try:
        float(value)
        return "number"
    except ValueError:
        return "other"


def set_ckpe(text: str, section: str, key: str, value: str) -> tuple[str, str]:
    """The text of the CKPE settings file with one existing setting changed, and the old value. The new value
    must be of the same kind as the old one (true/false, a number, or text, which is put in 'quotes')."""
    check_names(section, key, value)
    old = find(read_ckpe(text), section, key)
    if old is None:
        raise ValueError(f"CKPE has no setting '{key}' in [{section}]; only existing settings can be changed.")
    kind = _kind(old.value)
    new = value.strip()
    if kind == "text":
        new = new[1:-1] if len(new) >= 2 and new[0] == new[-1] == "'" else new
        if "'" in new:
            raise ValueError("Text values can't hold a ' character.")
        new = f"'{new}'"
    elif kind == "true/false":
        new = new.lower()
        if new not in ("true", "false"):
            raise ValueError(f"{old.key} is true or false.")
    elif kind == "number":
        try:
            float(new)
        except ValueError:
            raise ValueError(f"{old.key} is a number (now {old.value}).") from None
    else:
        raise ValueError(f"{old.key} has a value this tool can't change safely ({old.value}). Edit the file by hand.")
    lines = _lines(text)
    raw = lines[old.line]
    m = _TOML_LINE.match(raw.rstrip("\r\n"))
    assert m is not None
    lines[old.line] = f"{m.group(1)}{m.group(2)}{m.group(3)}{new}{m.group(5)}{_end(raw)}"
    return "".join(lines), old.value


def effective(main: list[Setting], custom: list[Setting]) -> list[dict[str, str]]:
    """Every INI setting with the value the Creation Kit uses: CreationKitCustom.ini wins over CreationKit.ini."""
    out: dict[tuple[str, str], dict[str, str]] = {}
    for s in main:
        out[(s.section.lower(), s.key.lower())] = {"section": s.section, "key": s.key, "value": s.value, "from": INI_MAIN}
    for s in custom:
        k = (s.section.lower(), s.key.lower())
        row = {"section": s.section, "key": s.key, "value": s.value, "from": INI_CUSTOM}
        if k in out and out[k]["value"] != s.value:
            row["overrides"] = out[k]["value"]
        out[k] = row
    return list(out.values())
