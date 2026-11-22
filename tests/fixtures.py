"""Small asset files built in code for the tests (no binary test data in the repo)."""

import struct
import zlib


def lz4_stored_frame(data: bytes) -> bytes:
    """An LZ4 frame holding data as one stored (uncompressed) block: valid, needs no compressor."""
    return (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + \
        (len(data) | 0x80000000).to_bytes(4, "little") + data + bytes(4)


def make_bsa(path, files, compress=False, toggled=frozenset(), version=105):
    """Write a BSA (v105 SSE or v104 LE) with folder and file names. files: {'dir\\\\name.ext': bytes}."""
    folders = {}
    for name, data in files.items():
        d, f = name.lower().replace("/", "\\").rsplit("\\", 1)
        folders.setdefault(d, []).append((f, data))
    flags = 0x1 | 0x2 | (0x4 if compress else 0)
    rec = 24 if version == 105 else 16
    total_dir = sum(len(d) + 1 for d in folders)
    total_file = sum(len(f) + 1 for fl in folders.values() for f, _ in fl)
    nfiles = sum(len(fl) for fl in folders.values())
    head = b"BSA\0" + struct.pack("<8I", version, 36, flags, len(folders), nfiles, total_dir, total_file, 0)
    records_start = 36 + rec * len(folders)
    blocks_size = sum(1 + len(d) + 1 + 16 * len(fl) for d, fl in folders.items())
    data_start = records_start + blocks_size + total_file
    # encode file contents
    payloads = []
    for d, fl in folders.items():
        for f, data in fl:
            full = d + "\\" + f
            packed = compress != (full in toggled)
            if packed:
                body = struct.pack("<I", len(data)) + (lz4_stored_frame(data) if version == 105 else zlib.compress(data))
            else:
                body = data
            payloads.append((body, full in toggled))
    folder_records, blocks, names, data_blob = b"", b"", b"", b""
    offset, k, pos = data_start, 0, records_start
    for d, fl in folders.items():
        if version == 105:
            folder_records += struct.pack("<QIIQ", 0, len(fl), 0, pos + total_file)
        else:
            folder_records += struct.pack("<QII", 0, len(fl), pos + total_file)
        block = bytes([len(d) + 1]) + d.encode() + b"\0"
        for f, _ in fl:
            body, toggle = payloads[k]
            size = len(body) | (0x40000000 if toggle else 0)
            block += struct.pack("<QII", 0, size, offset)
            offset += len(body)
            data_blob += body
            names += f.encode() + b"\0"
            k += 1
        blocks += block
        pos += len(block)
    with open(path, "wb") as fh:
        fh.write(head + folder_records + blocks + names + data_blob)


def make_plugin(path, masters, recs, flags=0):
    """Write a minimal Skyrim plugin. recs: (sig, form_id, [(subrecord, bytes)], record_flags);
    record flag 0x40000 stores the body zlib-compressed, as the game does."""
    def sub(t, v):
        return t.encode() + struct.pack("<H", len(v)) + v

    hdr = sub("HEDR", struct.pack("<fII", 1.71, len(recs), 0x800))
    for m in masters:
        hdr += sub("MAST", m.encode() + b"\0") + sub("DATA", b"\0" * 8)
    data = b"TES4" + struct.pack("<IIIIHH", len(hdr), flags, 0, 0, 44, 0) + hdr
    groups: dict[str, bytes] = {}
    for sig, form_id, fields, rflags in recs:
        body = b"".join(sub(t, v) for t, v in fields)
        if rflags & 0x40000:
            body = struct.pack("<I", len(body)) + zlib.compress(body)
        groups[sig] = groups.get(sig, b"") + sig.encode() + struct.pack("<IIIIHH", len(body), rflags, form_id, 0, 44, 0) + body
    for sig, body in groups.items():
        data += b"GRUP" + struct.pack("<I4sIHHHH", 24 + len(body), sig.encode(), 0, 0, 0, 0, 0) + body
    with open(path, "wb") as f:
        f.write(data)
    return path


def _sized(s: str) -> bytes:
    b = s.encode("cp1252")
    return struct.pack("<I", len(b)) + b


def make_nif(blocks, bs_version=100, strings=()):
    """A minimal Skyrim NIF: header, the given (type name, block bytes) blocks, a one-root footer."""
    types: list[str] = []
    for t, _ in blocks:
        if t not in types:
            types.append(t)
    out = b"Gamebryo File Format, Version 20.2.0.7\n"
    out += struct.pack("<IBII", 0x14020007, 1, 12, len(blocks))
    out += struct.pack("<I", bs_version) + b"\x00" * 3  # author, process script, export script: empty
    out += struct.pack("<H", len(types)) + b"".join(_sized(t) for t in types)
    out += b"".join(struct.pack("<H", types.index(t)) for t, _ in blocks)
    out += b"".join(struct.pack("<I", len(b)) for _, b in blocks)
    out += struct.pack("<II", len(strings), max((len(s) for s in strings), default=0)) + b"".join(_sized(s) for s in strings)
    out += struct.pack("<I", 0)  # groups
    out += b"".join(b for _, b in blocks)
    return out + struct.pack("<Ii", 1, 0)


def nif_texture_set(paths):
    return struct.pack("<I", len(paths)) + b"".join(_sized(p) for p in paths)


def nif_effect_shader(source, greyscale, name=-1):
    return (struct.pack("<iIiII", name, 0, -1, 0, 0) + struct.pack("<4f", 0, 0, 1, 1) + _sized(source)
            + bytes(4) + struct.pack("<4f", 0, 0, 0, 0) + struct.pack("<4f", 1, 1, 1, 1) + struct.pack("<2f", 1, 0)
            + _sized(greyscale))


def nif_lighting_shader(shader_type, flags1, flags2, texture_set, name=-1):
    return (struct.pack("<IiIi", shader_type, name, 0, -1) + struct.pack("<II", flags1, flags2)
            + struct.pack("<4f", 0, 0, 1, 1) + struct.pack("<i", texture_set) + bytes(60))


def nif_shape(name):
    return struct.pack("<i", name) + bytes(40)


def make_dds(width, height, fmt, mips=1, cubemap=False, dx10=None, bits=32, array_size=1):
    """A DDS header (and no pixel data): fmt is a fourCC like b"DXT1", b"DX10" (with dx10 = DXGI format),
    or None for uncompressed RGB with 'bits' bits per pixel."""
    pf = struct.pack("<II4sI4I", 32, 0x4 if fmt else 0x41, fmt or b"\0\0\0\0", 0 if fmt else bits, 0, 0, 0, 0)
    caps2 = 0x200 | 0xFC00 if cubemap else 0
    head = struct.pack("<7I", 124, 0x1007, height, width, 0, 0, mips) + bytes(44) + pf + struct.pack("<5I", 0x1000, caps2, 0, 0, 0)
    out = b"DDS " + head
    if fmt == b"DX10":
        out += struct.pack("<5I", dx10, 3, 0x4 if cubemap else 0, array_size, 0)
    return out
