"""FaceGen: the pre-built head of an NPC, and whether it still matches the NPC's record.

For every human-like NPC the game looks for two files made by the Creation Kit (select the NPCs in the
Object Window, Ctrl+F4), named after the plugin that first defined the NPC and its object ID:
    meshes\\actors\\character\\facegendata\\facegeom\\<plugin>\\<8 hex digits>.nif   (the head)
    textures\\actors\\character\\facegendata\\facetint\\<plugin>\\<8 hex digits>.dds (its skin tint)
The files are built from the NPC record as it was in ONE plugin. When another plugin wins the record
with different head parts (or race, or sex) while the head file still comes from the first mod, head and
record disagree: the well-known dark face. When only tints, morphs, hair colour or the face texture
differ, the game simply shows the old, pre-built look: no dark face, but the newer plugin's change to the
face is not seen.

This module reads every version of every NPC record in load order and works out, for each NPC:
- whether it needs FaceGen at all (its race has a FaceGen head; it is not a character-creation preset;
  it doesn't take its looks from a template);
- which plugin last changed its look.
The tool then compares that with where the head file comes from.

Tried on the test build on 25 Nov 2026: 7,273 NPCs, 3,712 need FaceGen, 38 have none (voice-type and
other dummy NPCs); 164 heads show an older look (nearly all of them Bethesda's heads for NPCs whose tints
or morphs the Unofficial Patch corrected) and 3 were built for other head parts than the winning record.

No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from . import records

# The fields of an NPC record that decide what the head looks like.
LOOK = ("RNAM", "PNAM", "HCLF", "FTST", "QNAM", "NAM9", "NAMA", "TINI", "TINC", "TINV", "TIAS")
NPC_FEMALE = 0x01           # ACBS flags
NPC_PRESET = 0x04           # "Is CharGen Face Preset": only shown in character creation
TEMPLATE_TRAITS = 0x0001    # ACBS template flags: looks come from the template NPC
RACE_FACEGEN_HEAD = 0x02    # RACE DATA flags
RACE_FLAGS_AT = 32          # offset of the flags in a race's DATA field
HEAD = ("RNAM", "PNAM", "sex")  # a difference in these gives the dark face; in the other look fields only an old look


@dataclass
class Npc:
    key: int                # as in records.Scanner: owner number << 24 | object ID
    master: str             # the plugin that defines the NPC (lower case)
    object_id: int
    edid: str
    chain: list[int]        # the plugins (indexes into the sources) that hold the NPC, in load order
    versions: dict[int, records.Version]
    needs: bool             # the game looks for FaceGen files for this NPC
    looks_by: int           # the last plugin in the chain that changed its look (the first, if none did)

    @property
    def label(self) -> str:
        return f"{self.edid} [{self.master}:{self.object_id:06X}]".strip()


def paths(master: str, object_id: int) -> tuple[str, str]:
    """(head mesh, tint texture) as paths in the Data folder, lower case."""
    name = f"{master.lower()}\\{object_id:08x}"
    return (f"meshes\\actors\\character\\facegendata\\facegeom\\{name}.nif",
            f"textures\\actors\\character\\facegendata\\facetint\\{name}.dds")


def _acbs(v: records.Version) -> tuple[int, int]:
    """(flags, template flags) of an NPC."""
    data = v.fields.get("ACBS", [b""])[0]
    if len(data) < 20:
        return 0, 0
    return struct.unpack_from("<I", data, 0)[0], struct.unpack_from("<H", data, 18)[0]


def look_differs(a: records.Version, b: records.Version, sources: list[records.Source]) -> list[str]:
    """The look fields in which two versions of an NPC differ ("sex" for the female flag)."""
    out = [t for t in LOOK if not records.same_field(t, a, b, sources)]
    if (_acbs(a)[0] ^ _acbs(b)[0]) & NPC_FEMALE:
        out.append("sex")
    return out


def read(sources: list[records.Source]) -> tuple[list[Npc], records.Scanner]:
    """Every NPC in the load order with its versions, whether it needs FaceGen, and who last changed its look."""
    scan = records.Scanner(sources)
    heads: dict[int, bool] = {}  # race key -> the race has a FaceGen head (the last plugin's word counts)
    found: dict[int, dict[int, records.Version]] = {}
    for i in range(len(sources)):
        for key, race in scan.versions(i, scan.keys(i, only={b"RACE"})).items():
            data = race.fields.get("DATA", [b""])[0]
            if len(data) >= RACE_FLAGS_AT + 4:
                heads[key] = bool(struct.unpack_from("<I", data, RACE_FLAGS_AT)[0] & RACE_FACEGEN_HEAD)
        for key, npc in scan.versions(i, scan.keys(i, only={b"NPC_"})).items():
            found.setdefault(key, {})[i] = npc
    out: list[Npc] = []
    for key, versions in found.items():
        chain = sorted(versions)
        win = versions[chain[-1]]
        flags, template = _acbs(win)
        rnam = win.fields.get("RNAM", [b""])[0]
        race = None
        if len(rnam) == 4:
            (form_id,) = struct.unpack("<I", rnam)
            masters = sources[chain[-1]].masters
            race = scan.key(masters[min(form_id >> 24, len(masters) - 1)], form_id)
        needs = (not flags & NPC_PRESET and not (template & TEMPLATE_TRAITS and "TPLT" in win.fields)
                 and race is not None and heads.get(race, False) and not win.deleted)
        looks_by = chain[0]
        for earlier, later in zip(reversed(chain[:-1]), reversed(chain[1:])):
            if look_differs(versions[earlier], versions[later], sources):
                looks_by = later
                break
        out.append(Npc(key, scan.owner_names[key >> 24], key & 0xFFFFFF, win.edid or versions[chain[0]].edid, chain, versions,
                       bool(needs), looks_by))
    return out, scan


def provider_plugin(npc: Npc, kind: str, owner: str, sources: list[records.Source], origin: dict[str, str]) -> int | None:
    """The plugin whose version of the NPC a head file was (most likely) built from: the last plugin in the
    NPC's chain that belongs to whoever provides the file. kind and owner as in vfs.Source: a mod's loose
    file, an archive loaded by a plugin (owner: the plugin) or the game's own archives and Data folder
    (Bethesda's plugins). None: the provider has no plugin with this NPC (a FaceGen-only mod), or the
    file lies in Overwrite. An archive whose plugin doesn't hold the NPC counts the other plugins of the
    mod it lies in (Default Face NPCs Fixed.bsa holds the heads for DFNF - CC FULL.esp), and Bethesda's
    plugins when none of them does (USSEP's archive holds heads for NPCs USSEP's plugin doesn't change)."""
    names = [sources[i].name.lower() for i in npc.chain]
    mod = origin.get(owner) if kind == "bsa" else None
    same_mod = [i for i in npc.chain if origin.get(sources[i].name) == mod] if mod not in (None, "data") else []
    if kind == "bsa" and owner.lower() in names:
        mine = [i for i in npc.chain if sources[i].name.lower() == owner.lower()]
    elif same_mod:
        mine = same_mod
    elif kind in ("bsa", "data"):
        mine = [i for i in npc.chain if sources[i].official]
    elif kind == "mod":
        mine = [i for i in npc.chain if origin.get(sources[i].name) == owner]
    else:
        mine = []
    return mine[-1] if mine else None


def judge(npc: Npc, built: int, sources: list[records.Source]) -> tuple[str, list[str]]:
    """Compare the version a head was built from with the version that wins:
    ("match", []), ("head", fields) - head parts, race or sex differ: a dark face - or ("look", fields)."""
    differs = look_differs(npc.versions[built], npc.versions[npc.chain[-1]], sources)
    if not differs:
        return "match", []
    return ("head" if any(t in HEAD for t in differs) else "look"), differs
