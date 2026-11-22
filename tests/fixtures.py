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


def make_pex(name, parent="", props=(), states=None, debug=True, user_flags=False, little_endian=False):
    """A compiled Papyrus script (Skyrim, big-endian) with one object. props: (name, kind) with kind "auto",
    "read" (a read function) or "full" (read and write functions). states: state name -> function names.
    Every function has an assign and a callmethod with two extra arguments (the varargs rule)."""
    e = "<" if little_endian else ">"
    strings: list[str] = []

    def si(s):
        if s not in strings:
            strings.append(s)
        return struct.pack(e + "H", strings.index(s))

    def ws(s):
        b = s.encode("cp1252")
        return struct.pack(e + "H", len(b)) + b

    def ident(s):
        return b"\x01" + si(s)

    def func():
        code = b"\x0d" + ident("::temp0") + b"\x03" + struct.pack(e + "i", 1)           # assign
        code += b"\x17" + ident("Foo") + ident("self") + ident("::nonevar") + b"\x03" + struct.pack(e + "i", 2)
        code += b"\x03" + struct.pack(e + "i", 5) + b"\x02" + si("text")               # callmethod + 2 varargs
        return (si("None") + si("") + struct.pack(e + "IB", 0, 0) + struct.pack(e + "H", 1) + si("a") + si("Int")
                + struct.pack(e + "H", 0) + struct.pack(e + "H", 2) + code)

    states = {"": ["OnInit"]} if states is None else states
    body = si(parent) + si("") + struct.pack(e + "I", 0) + si("")
    body += struct.pack(e + "H", 1) + si("::count_var") + si("Int") + struct.pack(e + "I", 0) + b"\x03" + struct.pack(e + "i", 7)
    body += struct.pack(e + "H", len(props))
    for pname, kind in props:
        body += si(pname) + si("Int") + si("") + struct.pack(e + "I", 0)
        if kind == "auto":
            body += b"\x07" + si(f"::{pname}_var")
        elif kind == "read":
            body += b"\x01" + func()
        else:
            body += b"\x03" + func() + func()
    body += struct.pack(e + "H", len(states))
    for sname, funcs in states.items():
        body += si(sname) + struct.pack(e + "H", len(funcs))
        for fn in funcs:
            body += si(fn) + func()
    obj = si(name) + struct.pack(e + "I", len(body) + 4) + body
    dbg = b"\x00"
    if debug:
        dbg = b"\x01" + struct.pack(e + "Q", 0) + struct.pack(e + "H", 1) + si(name) + si("") + si("OnInit") + b"\x00" + struct.pack(e + "HHH", 2, 3, 4)
    flags = struct.pack(e + "H", 1) + si("hidden") + b"\x00" if user_flags else struct.pack(e + "H", 0)
    head = struct.pack(e + "IBBHQ", 0xFA57C0DE, 3, 2, 1, 0) + ws(f"{name}.psc") + ws("user") + ws("pc")
    table = struct.pack(e + "H", len(strings)) + b"".join(ws(s) for s in strings)
    return head + table + dbg + flags + struct.pack(e + "H", 1) + obj


def make_vmad(scripts, version=5, obj_format=2):
    """A VMAD subrecord: scripts is [(name, [(property, type, raw value bytes)])]."""
    def ws(s):
        b = s.encode("cp1252")
        return struct.pack("<H", len(b)) + b

    out = struct.pack("<hhH", version, obj_format, len(scripts))
    for name, props in scripts:
        out += ws(name) + (b"\0" if version >= 4 else b"") + struct.pack("<H", len(props))
        for pname, ptype, raw in props:
            out += ws(pname) + bytes([ptype]) + (b"\1" if version >= 4 else b"") + raw
    return out


def make_hkx(kind):
    """The first bytes of a Havok file: "se" (64-bit packfile), "le" (32-bit, Oldrim), "tagfile", "xml", "junk"."""
    if kind in ("se", "le"):
        head = struct.pack("<IIii", 0x57E0E057, 0x10C0C010, 0, 8) + bytes([8 if kind == "se" else 4, 1, 0, 1])
        head += struct.pack("<iiii", 3, 1, 0, 0) + struct.pack("<ii", 2, 0)
        return head + b"hk_2010.2.0-r1\0\xff" + bytes(64)
    if kind == "tagfile":
        return struct.pack("<II", 0xCAB00D1E, 0xD011FACE) + bytes(60)
    if kind == "xml":
        return b'  <?xml version="1.0" encoding="ascii"?>\n<hkpackfile classversion="8">' + bytes(10)
    return b"not havok at all, really" + bytes(40)


def make_swf(compression="none", version=15, exports=(), imports=(), fonts=(), as3=False, bad_tag=False):
    """A small Flash file: FileAttributes, DefineFont2 per font, ImportAssets per url, ExportAssets, End.
    compression: "none" (FWS), "zlib" (CWS) or "lzma" (ZWS). bad_tag: the last tag claims more bytes than exist."""
    import lzma

    def tag(code, data):
        if len(data) < 0x3F:
            return struct.pack("<H", code << 6 | len(data)) + data
        return struct.pack("<HI", code << 6 | 0x3F, len(data)) + data

    tags = tag(69, bytes([0x08 if as3 else 0, 0, 0, 0]))
    for i, f in enumerate(fonts):
        name = f.encode("latin-1") + b"\0"
        tags += tag(48, struct.pack("<HBBB", i + 1, 0, 0, len(name)) + name + bytes(4))
    for u in imports:
        tags += tag(57, u.encode() + b"\0" + struct.pack("<HH", 1, 1) + b"x\0")
    if exports:
        tags += tag(56, struct.pack("<H", len(exports)) + b"".join(struct.pack("<H", i) + e.encode() + b"\0"
                                                                    for i, e in enumerate(exports)))
    tags += struct.pack("<H", 0x3F << 6 | 0x3F) + struct.pack("<I", 1000) + b"ab" if bad_tag else tag(0, b"")
    body = b"\x00" + struct.pack("<HH", 30 << 8, 1) + tags  # empty RECT (nbits 0), 30 fps, 1 frame
    length = struct.pack("<I", 8 + len(body))
    if compression == "zlib":
        return b"CWS" + bytes([version]) + length + zlib.compress(body)
    if compression == "lzma":
        lc, lp, pb, dict_size = 3, 0, 2, 1 << 16
        packed = lzma.compress(body, format=lzma.FORMAT_RAW,
                               filters=[{"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": dict_size}])
        props = bytes([(pb * 5 + lp) * 9 + lc]) + struct.pack("<I", dict_size)
        return b"ZWS" + bytes([version]) + length + struct.pack("<I", len(packed)) + props + packed
    return b"FWS" + bytes([version]) + length + body
