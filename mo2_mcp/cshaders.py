"""Read Community Shaders' own files: feature .ini versions, CommunityShaders.log, the user's settings
(SettingsUser.json), presets (Presets/<id>/<name>.json) and per-weather settings (Weathers/<FormID>~<plugin>.json).

The log lines matched here come from Community Shaders' source (src/Feature.cpp, src/FeatureIssues.cpp).
No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

_LINE = re.compile(r"^\[[\d:.]+\]\s*\[\s*\d+\s*\]\s*\[(\w)\]\s?(.*)$")
_VERSION = re.compile(r"^Community ?Shaders v?(\d[\w.\-]*)")
_LOADED = re.compile(r"^(\S+)\.ini (\S+) successfully loaded$")
_FAILED = re.compile(r"^(\S+)\.ini failed to load, feature disabled$")
_AT_BOOT = re.compile(r"^Feature '(.+)' is disabled at boot\.$")
_OBSOLETE = re.compile(r"^Found (?:orphaned )?obsolete feature INI: (\S+) version (\S+)$")
_UNKNOWN = re.compile(r"^Found orphaned unknown feature INI: (\S+)$")
_FEATURE_ISSUE = re.compile(r"^(\S+) (\S+) is (an old feature version|too old|an unknown feature|an obsolete feature)")


@dataclass
class CsLog:
    version: str | None = None
    # feature short name (lower case) -> (status, detail)
    features: dict[str, tuple[str, str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)  # [W], [E] and [C] lines, without the time stamp
    names: dict[str, str] = field(default_factory=dict)  # lower case -> name as written


def parse_cs_log(text: str) -> CsLog:
    log = CsLog()

    def put(name: str, status: str, detail: str = "") -> None:
        log.names.setdefault(name.lower(), name)
        log.features[name.lower()] = (status, detail)

    for raw in text.splitlines():
        m = _LINE.match(raw)
        level, msg = (m.group(1), m.group(2).strip()) if m else ("I", raw.strip())
        if log.version is None:
            v = _VERSION.match(msg)
            if v:
                log.version = v.group(1).rstrip(".")
        if level in ("W", "E", "C") and msg not in log.warnings:
            log.warnings.append(f"[{level}] {msg}")
        if m := _LOADED.match(msg):
            put(m.group(1), "loaded", m.group(2))
        elif m := _FAILED.match(msg):
            put(m.group(1), "not installed", "no .ini found")
        elif m := _AT_BOOT.match(msg):
            put(m.group(1), "disabled at boot", "turned off in Community Shaders' menu")
        elif m := _OBSOLETE.match(msg):
            put(m.group(1), "obsolete", f"version {m.group(2)} is a feature Community Shaders removed")
        elif m := _UNKNOWN.match(msg):
            put(m.group(1), "unknown", "not a feature of this Community Shaders version")
        elif level in ("W", "E") and (m := _FEATURE_ISSUE.match(msg)):
            put(m.group(1), "not loaded", msg)
    return log


def ini_version(text: str) -> str | None:
    """[Info] Version = 1-3-0 from a feature .ini."""
    section = ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
        elif section == "info" and "=" in line:
            key, value = line.split("=", 1)
            if key.strip().lower() == "version":
                return value.strip()
    return None


def _texts(raw: object) -> list[str]:
    return [x for x in raw if isinstance(x, str)] if isinstance(raw, list) else []


def _object(text: str) -> dict[str, object]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def parse_settings(text: str) -> dict[str, object]:
    """SettingsUser.json: the settings version, features switched off at boot, the chosen presets (baseline packs
    and the active pack) and the simple General switches. Raises ValueError if it isn't a JSON object."""
    data = _object(text)
    boot = data.get("Disable at Boot")
    presets = data.get("Presets")
    presets = presets if isinstance(presets, dict) else {}
    general = data.get("General")
    general = general if isinstance(general, dict) else {}
    version = data.get("Version")
    active = presets.get("activePackId")
    return {
        "version": version if isinstance(version, str) else "",
        "off_at_boot": sorted(k for k, v in boot.items() if v is True) if isinstance(boot, dict) else [],
        "baseline": _texts(presets.get("baselinePackIds")),
        "active": active if isinstance(active, str) else "",
        "general": {k: v for k, v in general.items() if isinstance(v, (bool, int, float, str))},
    }


def parse_preset(text: str) -> dict[str, object]:
    """A preset's JSON: name, type (CS or Baseline), author, version, the CS version it was made for, the features it
    needs and the features it turns off at boot. Raises ValueError if it isn't a JSON object."""
    data = _object(text)
    boot = data.get("disableAtBoot")

    def text_of(key: str) -> str:
        value = data.get(key)
        return value if isinstance(value, str) else ""

    return {
        "name": text_of("name"), "type": text_of("type"), "author": text_of("author"), "version": text_of("version"),
        "cs_version": text_of("csVersion"), "requires": _texts(data.get("requiredFeatures")),
        "turns_off": sorted(k for k, v in boot.items() if v is True) if isinstance(boot, dict) else [],
    }


def weather_plugin(file_name: str) -> str | None:
    """Weathers/0xB8F~A Clear Map of Skyrim.esp.json -> "A Clear Map of Skyrim.esp"."""
    if not file_name.lower().endswith(".json") or "~" not in file_name:
        return None
    return file_name[:-5].split("~", 1)[1] or None


def _version(v: str | None) -> tuple[int, ...] | None:
    parts = re.split(r"[-.]", v.strip()) if v else []
    if not parts or not all(p.isdigit() for p in parts):
        return None
    numbers = [int(p) for p in parts]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def newer(a: str | None, b: str | None) -> bool:
    """Whether version a is newer than version b; CS writes both 2-0-1-0 and 2.0.1. False if either can't be read."""
    va, vb = _version(a), _version(b)
    return va is not None and vb is not None and va > vb
