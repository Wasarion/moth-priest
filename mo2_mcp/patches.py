"""Patch plans: turn lost record changes into a plan that one generic xEdit script builds into a patch, and
check the saved patch against the plan afterwards.

Only *reverted* fields are taken back: the winning plugin put back the master's value over an earlier plugin's
change, which almost always means a missing patch. Fields the winner changed itself (overwritten) are left alone.
When several earlier plugins changed a field the winner reverted, the last of them in load order is used.

A field is copied in xEdit by a path. A subrecord that appears once is copied by its signature; lists and groups
use the paths in GROUPS. These paths were verified on a 103-record NPC patch (21 Nov 2026, checked field by field
after saving). Anything else that repeats, is nested in xEdit, or belongs to a record type with complex
structure is skipped with a reason, and its whole record is left out: a record is never half-patched.
No MO2 import.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import records

HEADER = "# mo2-mcp patch plan 1|"
# (record signature or "*", subrecord) -> xEdit paths copied together
GROUPS: dict[tuple[str, str], tuple[str, ...]] = {
    ("*", "CNTO"): ("Items", "COCT"), ("*", "COCT"): ("Items", "COCT"),
    ("*", "KWDA"): ("KWDA", "KSIZ"), ("*", "KSIZ"): ("KWDA", "KSIZ"),
    ("NPC_", "PKID"): ("Packages",),
    ("NPC_", "SPLO"): ("Actor Effects", "SPCT"), ("NPC_", "SPCT"): ("Actor Effects", "SPCT"),
    ("NPC_", "PRKR"): ("Perks", "PRKZ"), ("NPC_", "PRKZ"): ("Perks", "PRKZ"),
    ("NPC_", "SNAM"): ("Factions",),
    ("NPC_", "PNAM"): ("Head Parts",),
    ("NPC_", "TINI"): ("Tint Layers",), ("NPC_", "TINC"): ("Tint Layers",),
    ("NPC_", "TINV"): ("Tint Layers",), ("NPC_", "TIAS"): ("Tint Layers",),
}
# Subrecords xEdit keeps inside a structure (models, effects, conditions, destruction, icons): no simple path.
NESTED = frozenset(
    ["MODL", "MODT", "MODS"]
    + [f"MOD{n}" for n in range(2, 6)] + [f"MO{n}T" for n in range(2, 6)] + [f"MO{n}S" for n in range(2, 6)]
    + ["EFID", "EFIT", "CTDA", "CIS1", "CIS2", "DEST", "DSTD", "DSTF", "DMDL", "DMDT", "ICON", "MICO"])
# NPC face data: must match the FaceGen meshes the game loads, so it follows the plugin whose mod provides them.
FACE = frozenset(["PNAM", "TINI", "TINC", "TINV", "TIAS", "FTST", "QNAM", "NAM9", "NAMA", "HCLF"])
# Record types whose structure is too complex to patch field by field, and placed references, cells and
# worlds: xEdit copies a reference's parent cell (and an exterior cell's world) into the patch as well, which
# would override other mods' changes to them.
SKIP_TYPES = frozenset(["LAND", "NAVM", "QUST", "PERK", "SCEN", "PACK", "CELL", "WRLD"]) | frozenset(records.PLACED)


def paths_for(sig: str, sub: str, repeats: bool) -> tuple[str, ...] | None:
    """The xEdit paths that copy this subrecord, or None when it can't be patched safely."""
    if sig in SKIP_TYPES or sub in NESTED:
        return None
    group = GROUPS.get((sig, sub)) or GROUPS.get(("*", sub))
    if group:
        return group
    return None if repeats else (sub,)


def facegen_in_use(owners: list[str], generated: set[str], mod_of: dict[str, str]) -> set[str]:
    """The owner of the FaceGen mesh the game uses (owners in VFS order, winner first), skipping generated output
    that only re-patches another mod's mesh (e.g. PGPatcher), together with that owner's mod (for a BSA owner,
    which is a plugin). Empty when no mod's mesh is used."""
    for owner in owners:
        if owner.lower() not in generated:
            return {owner.lower(), mod_of.get(owner.lower(), "").lower()} - {""}
    return set()


def subrecords_of(sig: str, path: str) -> set[str]:
    """The subrecord types a path copies (the reverse of GROUPS; a signature path is itself)."""
    found = {sub for (s, sub), paths in GROUPS.items() if s in (sig, "*") and path in paths}
    return found or {path}


@dataclass
class PlanRecord:
    master: str
    object_id: int
    winner: str
    edid: str
    sig: str
    parts: list[tuple[tuple[str, ...], str]] = field(default_factory=list)  # (paths, source plugin)
    kept: list["Skipped"] = field(default_factory=list)  # reverted fields deliberately left with the winner

    def label(self) -> str:
        ref = f"{self.master}:{self.object_id:06X}"
        return " ".join(x for x in (self.sig, self.edid, f"[{ref}]") if x)


@dataclass
class Skipped:
    record: str
    winner: str
    field: str
    reason: str


def plan(losses: list[records.Loss], sources: list[records.Source], scan: records.Scanner, winners: set[str],
         facegen: dict[tuple[str, int], set[str]] | None = None,
         mod_of: dict[str, str] | None = None) -> tuple[list[PlanRecord], list[Skipped]]:
    """A plan record per record whose winner is in winners (lower case) and that has reverted fields.
    facegen: (master, object ID) -> owners (lower case) of that NPC's FaceGen mesh; mod_of: plugin -> its mod
    (both lower case). With them, NPC face data that must match a FaceGen mesh comes back only from a plugin whose
    mod provides that mesh; when the NPC has no FaceGen the game builds the face from the record, so it comes back."""
    def owners(plugin: str) -> set[str]:
        return {plugin.lower(), (mod_of or {}).get(plugin.lower(), "").lower()} - {""}

    by_key: dict[int, list[records.Loss]] = {}
    for x in losses:
        if x.reverted and sources[x.winner].name.lower() in winners:
            by_key.setdefault(x.key, []).append(x)
    # read the versions involved, to see which subrecords repeat
    need: dict[int, set[int]] = {}
    for key, xs in by_key.items():
        for x in xs:
            need.setdefault(x.winner, set()).add(key)
            need.setdefault(x.loser, set()).add(key)
    versions: dict[tuple[int, int], records.Version] = {}
    for i, keys in need.items():
        for key, v in scan.versions(i, scan.keys(i, keys)).items():
            versions[(i, key)] = v
    out: list[PlanRecord] = []
    skipped: list[Skipped] = []
    for key, xs in by_key.items():
        xs.sort(key=lambda x: x.loser)
        first = xs[0]
        rec = PlanRecord(scan.owner_names[key >> 24], key & 0xFFFFFF, sources[first.winner].name, first.edid, first.sig)
        gone = [sources[i].name for i in sorted({first.winner} | {x.loser for x in xs})
                if (v := versions.get((i, key))) is not None and v.deleted]
        if gone:
            skipped.append(Skipped(rec.label(), rec.winner, "", f"deleted in {', '.join(gone)}"))
            continue
        source_of: dict[str, int] = {}
        for x in xs:  # in load order: a later loser replaces an earlier one
            for sub in x.reverted:
                source_of[sub] = x.loser
        parts: dict[tuple[str, ...], int] = {}
        bad: list[Skipped] = []
        for sub, i in source_of.items():
            if rec.sig == "NPC_" and sub in FACE and facegen is not None:
                providers = facegen.get((rec.master, rec.object_id), set())
                if not providers:
                    pass  # no FaceGen: the game builds the face from the record, so the change comes back
                elif owners(rec.winner) & providers:
                    rec.kept.append(Skipped(rec.label(), rec.winner, sub, f"face kept: {rec.winner}'s mod provides this NPC's FaceGen"))
                    continue
                elif not owners(sources[i].name) & providers:
                    rec.kept.append(Skipped(rec.label(), rec.winner, sub, f"face kept: the FaceGen in use is not from {sources[i].name}'s mod"))
                    continue
            if rec.sig in SKIP_TYPES:
                bad.append(Skipped(rec.label(), rec.winner, sub, f"{rec.sig} records are not patched field by field"))
                continue
            vs = [versions.get((first.winner, key)), versions.get((i, key))]
            repeats = any(v is not None and len(v.fields.get(sub, [])) > 1 for v in vs)
            paths = paths_for(rec.sig, sub, repeats)
            if paths is None:
                why = "kept inside a structure in xEdit" if sub in NESTED else "a list with no known xEdit path"
                bad.append(Skipped(rec.label(), rec.winner, sub, why))
                continue
            parts[paths] = max(parts.get(paths, i), i)
        if bad:
            skipped += bad
            continue
        rec.parts = [(paths, sources[i].name) for paths, i in parts.items()]
        if rec.parts:
            out.append(rec)
        else:
            skipped += rec.kept  # nothing left to take back
    out.sort(key=lambda r: (r.master, r.object_id))
    return out, skipped


def plan_text(patch: str, recs: list[PlanRecord]) -> str:
    lines = [HEADER + patch]
    for r in recs:
        parts = "|".join(";".join(paths) + "=" + src for paths, src in r.parts)
        lines.append(f"{r.master}|{r.object_id:06X}|{r.winner}|{r.edid}|{parts}")
    return "\r\n".join(lines) + "\r\n"


def read_plan(text: str) -> tuple[str, list[PlanRecord]]:
    lines = [ln for ln in text.lstrip("﻿").splitlines() if ln.strip()]
    if not lines or not lines[0].startswith(HEADER):
        raise ValueError("Not an mo2-mcp patch plan (the first line is missing).")
    patch = lines[0][len(HEADER):].strip()
    recs: list[PlanRecord] = []
    for ln in lines[1:]:
        if ln.startswith("#"):
            continue
        cols = ln.split("|")
        if len(cols) < 5 or not re.fullmatch(r"[0-9A-Fa-f]{1,6}", cols[1]):
            raise ValueError(f"Plan line not understood: {ln[:120]}")
        parts = []
        for tok in cols[4:]:
            paths, _, src = tok.partition("=")
            parts.append((tuple(paths.split(";")), src))
        recs.append(PlanRecord(cols[0], int(cols[1], 16), cols[2], cols[3], "", parts))
    return patch, recs


@dataclass
class Check:
    record: str
    problem: str
    field: str = ""
    expected_from: str = ""


def verify(patch: str, recs: list[PlanRecord], sources: list[records.Source]) -> tuple[int, list[Check]]:
    """Compare a saved patch with its plan. Returns (records checked, problems)."""
    index = {s.name.lower(): i for i, s in enumerate(sources)}
    p = index.get(patch.lower())
    if p is None:
        return 0, [Check(patch, "patch not active")]
    scan = records.Scanner(sources)
    plan_keys = {scan.key(r.master, r.object_id): r for r in recs}
    problems: list[Check] = []
    patch_keys = scan.keys(p)
    own = scan.owners.get(patch.lower())
    for key in patch_keys:
        if key not in plan_keys and key >> 24 != own:
            problems.append(Check(f"[{scan.owner_names[key >> 24]}:{key & 0xFFFFFF:06X}]", "extra record"))
    wanted = set(plan_keys)
    offsets = [scan.keys(i, wanted) for i in range(len(sources))]
    chains: dict[int, list[int]] = {}
    for i, offs in enumerate(offsets):
        for key in offs:
            chains.setdefault(key, []).append(i)
    checked = 0
    for key, r in plan_keys.items():
        chain = chains.get(key, [])
        if chain and not r.sig:  # the plan doesn't carry the record type; read it for the labels
            r.sig = scan.versions(chain[-1], {key: offsets[chain[-1]][key]})[key].sig
        if p not in chain:
            problems.append(Check(r.label(), "missing in patch"))
            continue
        checked += 1
        if chain[-1] != p:
            problems.append(Check(r.label(), f"not winning: {sources[chain[-1]].name}"))
        w = index.get(r.winner.lower())
        between = [sources[i].name for i in chain if w is not None and w < i < p]
        if between:
            problems.append(Check(r.label(), f"also changed after the winner by {', '.join(between)}"))
        pv = scan.versions(p, {key: offsets[p][key]})[key]
        r.sig = r.sig or pv.sig
        needed = {r.winner} | {src for _, src in r.parts}
        vs: dict[str, records.Version] = {}
        for name in needed:
            i = index.get(name.lower())
            if i is None or key not in offsets[i]:
                problems.append(Check(r.label(), f"{name} no longer has this record"))
                continue
            vs[name.lower()] = scan.versions(i, {key: offsets[i][key]})[key]
        win = vs.get(r.winner.lower())
        if win is None or len(vs) < len(needed):
            continue
        expected: dict[str, tuple[records.Version, str]] = {}
        for paths, src in r.parts:
            for path in paths:
                for sub in subrecords_of(pv.sig, path):
                    expected[sub] = (vs[src.lower()], src)
        subs = dict.fromkeys(list(pv.fields) + list(win.fields) + list(expected))
        for sub in subs:
            if sub in records.SKIP_FIELDS:
                continue
            want, src = expected.get(sub, (win, r.winner))
            if not records.same_field(sub, pv, want, sources):
                problems.append(Check(r.label(), "differs", sub, src))
    return checked, problems
