"""Read Skyrim NIF files (meshes): header, block types, texture paths and shader settings.

Only the blocks that hold textures or shader settings are decoded; every other block is skipped
by its size from the header. Supports Skyrim SE (BS version 100) and Skyrim LE (BS version 82-83); Fallout 4 files (130) are refused.
Layouts follow niftools' nif.xml (https://github.com/niftools/nifxml, BSD licence), with one
deviation noted at the lighting shader (BS version 82); no code was copied from it. No MO2 import: works on the bytes of one file.

What each texture-set slot is for, by lighting shader type (slot_use), follows nif.xml's notes on BSShaderTextureSet
and BSLightingShaderType, checked against the texture members of the game's lighting materials as CommonLibSSE-NG
lists them (BSLightingShaderMaterial*.h, MIT). The idea of naming slots by shader type comes from houseCARL
(Avick3110, Nexus 181738); no code was taken. It describes the vanilla shader only: Community Shaders (Extended
Materials, True PBR) reads more slots, so "not read" is a label, never a reason to hide a missing file.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

SET_SLOTS = ("diffuse", "normal", "glow", "parallax", "cubemap", "envmask", "multilayer", "backlight")
# Shader types whose slots are known (every lighting material reads diffuse and normal; slot 2 with rim or soft
# lighting, slot 7 with back lighting or model-space normals); landscape, LOD, tree, snow and cloud types are not.
_EXTRA_SLOTS = {
    "Default": {}, "SkinTint": {}, "HairTint": {},
    "EnvironmentMap": {4: "cubemap", 5: "envmask"}, "EyeEnvironmentMap": {4: "cubemap", 5: "envmask"},
    "Glow": {2: "glow"}, "Parallax": {3: "height"}, "ParallaxOcclusion": {3: "height"},
    "FaceTint": {2: "subsurface", 3: "detail", 6: "tint"},
    "MultiLayerParallax": {4: "cubemap", 5: "envmask", 6: "inner layer"},
}


# BSLightingShaderProperty shader types, 0..20
SHADER_TYPES = ("Default", "EnvironmentMap", "Glow", "Parallax", "FaceTint", "SkinTint", "HairTint", "ParallaxOcclusion",
                "MultitextureLandscape", "LODLandscape", "Snow", "MultiLayerParallax", "TreeAnim", "LODObjects",
                "SparkleSnow", "LODObjectsHD", "EyeEnvironmentMap", "Cloud", "LODLandscapeNoise",
                "MultitextureLandscapeLODBlend", "Dismemberment")
# Shader flag bits worth showing: (flags word 1 or 2, bit) -> name
FLAGS = {
    (1, 0): "specular", (1, 1): "skinned", (1, 7): "environment_map", (1, 11): "parallax",
    (1, 12): "model_space_normals", (1, 24): "multiple_textures", (1, 26): "decal", (1, 28): "parallax_occlusion",
    (2, 4): "double_sided", (2, 5): "vertex_colors", (2, 6): "glow_map", (2, 21): "anisotropic_lighting",
    (2, 24): "multi_layer_parallax", (2, 25): "soft_lighting", (2, 26): "rim_lighting", (2, 27): "back_lighting",
    (2, 29): "tree_anim", (2, 31): "hd_lod_objects",
}
# Blocks whose first field is their name (string index); the shader blocks read their own
NAMED = {"NiNode", "BSFadeNode", "BSLeafAnimNode", "BSMultiBoundNode", "BSOrderedNode", "BSValueNode",
         "BSTriShape", "BSDynamicTriShape", "BSSubIndexTriShape", "BSMeshLODTriShape", "BSLODTriShape",
         "NiTriShape", "NiTriStrips"}
SHAPES = {"BSTriShape", "BSDynamicTriShape", "BSSubIndexTriShape", "BSMeshLODTriShape", "BSLODTriShape", "NiTriShape", "NiTriStrips"}


def slot_use(index: int, shader_type: str | None, flags: list[str]) -> tuple[str, bool | None]:
    """What texture-set slot `index` is for under a lighting shader of this type, and whether the vanilla shader reads
    it: True, False, or None when the type's slots aren't known (landscape, LOD, tree, snow, cloud)."""
    generic = SET_SLOTS[index] if 0 <= index < len(SET_SLOTS) else f"slot{index}"
    extra = _EXTRA_SLOTS.get(shader_type or "")
    if extra is None:
        return generic, None
    if index in (0, 1):
        return generic, True
    if index in extra:
        return extra[index], True
    if index == 2 and {"rim_lighting", "soft_lighting"} & set(flags):
        return "rim/soft light", True
    if index == 7 and "back_lighting" in flags:
        return "backlight", True
    if index == 7 and "model_space_normals" in flags:
        return "specular", True
    return generic, False


Use = tuple[str | None, str | None, bool | None]  # (shader type, what the slot is for, read by the vanilla shader)


def texture_use(mesh: Nif, tex: TexSlot) -> Use:
    """(shader type, use, read by the vanilla shader) for a texture-set slot, from the lighting shaders that use the
    set; (None, None, None) when no lighting shader does. A set shared by several shaders counts as read if any reads it."""
    if tex.kind != "set":
        return None, None, None
    users = [sh for sh in mesh.shaders if sh.kind == "lighting" and sh.texture_set == tex.block]
    if not users:
        return None, None, None
    uses = [slot_use(tex.index, sh.shader_type, sh.flags) for sh in users]
    reads = [r for _, r in uses]
    read: bool | None = True if True in reads else (None if None in reads else False)
    pick = next((i for i, r in enumerate(reads) if r is read), 0)
    return users[pick].shader_type, uses[pick][0], read


def flag_names(flags1: int, flags2: int) -> list[str]:
    words = {1: flags1, 2: flags2}
    return [name for (w, bit), name in FLAGS.items() if words[w] >> bit & 1]


class NifError(ValueError):
    """The bytes are not a NIF this module can read."""


@dataclass
class TexSlot:
    block: int      # block index
    kind: str       # "set" (BSShaderTextureSet) | "effect" (BSEffectShaderProperty)
    slot: str       # SET_SLOTS name, or "source"/"greyscale" for an effect shader
    path: str       # as written in the file
    index: int = -1  # slot number in a texture set (0..7); -1 for an effect shader


@dataclass
class Shader:
    block: int
    kind: str                       # "lighting" | "effect"
    name: str                       # from the string table ("" if none)
    shader_type: str | None         # lighting only
    flags: list[str] = field(default_factory=list)
    texture_set: int | None = None  # lighting only: block index of its BSShaderTextureSet


@dataclass
class Nif:
    version: int
    user_version: int
    bs_version: int
    blocks: list[str] = field(default_factory=list)
    strings: list[str] = field(default_factory=list)
    textures: list[TexSlot] = field(default_factory=list)
    shaders: list[Shader] = field(default_factory=list)
    names: dict[int, str] = field(default_factory=dict)  # block index -> name, for shapes and nodes


class _Reader:
    def __init__(self, data: bytes, pos: int = 0, end: int | None = None):
        self.data, self.pos, self.end = data, pos, len(data) if end is None else end

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > self.end:
            raise NifError("unexpected end of data")
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def unpack(self, fmt: str):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

    def u32(self) -> int:
        return self.unpack("<I")[0]

    def i32(self) -> int:
        return self.unpack("<i")[0]

    def sized(self) -> str:
        """A string with a u32 length."""
        return self.take(self.u32()).decode("cp1252", "replace")


def read(data: bytes) -> Nif:
    try:
        return _read(data)
    except (struct.error, IndexError, UnicodeDecodeError) as e:
        raise NifError(f"damaged NIF: {e}") from e


def _read(data: bytes) -> Nif:
    nl = data.find(b"\n", 0, 64)
    if not data.startswith(b"Gamebryo File Format") or nl < 0:
        raise NifError("not a NIF (no Gamebryo header)")
    r = _Reader(data, nl + 1)
    version, _endian, user_version, count = r.unpack("<IBII")
    bs_version = r.u32()
    if version != 0x14020007 or not 82 <= bs_version <= 100:
        raise NifError(f"not a Skyrim NIF (version {version:#x}, BS version {bs_version})")
    for _ in range(3):  # author, process script, export script
        r.take(r.take(1)[0])
    types = [r.sized() for _ in range(r.unpack("<H")[0])]
    if count > len(data):
        raise NifError("block count larger than the file")
    index = r.unpack(f"<{count}H")
    sizes = r.unpack(f"<{count}I")
    nstrings, _max_len = r.unpack("<II")
    if nstrings > len(data):
        raise NifError("string count larger than the file")
    strings = [r.sized() for _ in range(nstrings)]
    r.take(4 * r.u32())  # groups
    nif = Nif(version, user_version, bs_version, strings=strings)
    for i in range(count):
        t = index[i] & 0x7FFF
        if t >= len(types):
            raise NifError(f"block {i} has an unknown type index {t}")
        start = r.pos
        body = r.take(sizes[i])
        nif.blocks.append(types[t])
        _decode(nif, i, types[t], _Reader(data, start, start + len(body)))
    r.take(4 * r.u32())  # footer: root blocks
    if r.pos != len(data):
        raise NifError(f"{len(data) - r.pos} bytes after the last block")
    return nif


def _name(nif: Nif, index: int) -> str:
    return nif.strings[index] if 0 <= index < len(nif.strings) else ""


def _decode(nif: Nif, i: int, kind: str, b: _Reader) -> None:
    if kind in NAMED and b.end - b.pos >= 4:
        name = _name(nif, struct.unpack_from("<i", b.data, b.pos)[0])
        if name:
            nif.names[i] = name
    if kind == "BSLightingShaderProperty":
        # nif.xml has the shader type from BS version 83; real BS 82 files (Moon and Star's wg_0.nif on the live
        # build) carry it too and decode to sane values with it, so it is read for 82 as well.
        stype = b.u32()
        name = _name(nif, b.i32())
        b.take(4 * b.u32())          # extra data refs
        b.i32()                      # controller
        flags1, flags2 = b.unpack("<II")
        b.unpack("<4f")              # UV offset and scale
        tex = b.i32()
        if name:
            nif.names[i] = name
        nif.shaders.append(Shader(i, "lighting", name, SHADER_TYPES[stype] if stype < len(SHADER_TYPES) else f"type{stype}",
                                  flag_names(flags1, flags2), tex if tex >= 0 else None))
    elif kind == "BSShaderTextureSet":
        for n in range(b.u32()):
            path = b.sized()
            if path:
                nif.textures.append(TexSlot(i, "set", SET_SLOTS[n] if n < len(SET_SLOTS) else f"slot{n}", path, n))
    elif kind == "BSEffectShaderProperty":
        name = _name(nif, b.i32())
        b.take(4 * b.u32())          # extra data refs
        b.i32()                      # controller
        flags1, flags2 = b.unpack("<II")
        b.unpack("<4f")              # UV offset and scale
        if name:
            nif.names[i] = name
        nif.shaders.append(Shader(i, "effect", name, None, flag_names(flags1, flags2)))
        source = b.sized()
        b.take(4 + 16 + 16 + 8)      # clamp/lighting/LOD/unused bytes, falloff, base colour, scale + soft depth
        greyscale = b.sized()
        for slot, path in (("source", source), ("greyscale", greyscale)):
            if path:
                nif.textures.append(TexSlot(i, "effect", slot, path))
