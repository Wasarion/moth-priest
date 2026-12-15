"""Small asset files built in code for the tests (no binary test data in the repo)."""

import json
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


def make_pex(name, parent="", props=(), states=None, debug=True, user_flags=False, little_endian=False, extra_strings=(),
             text_sets=(), user="user", machine="pc", source=None):
    """A compiled Papyrus script (Skyrim, big-endian) with one object. props: (name, kind) with kind "auto",
    "read" (a read function) or "full" (read and write functions). states: state name -> function names.
    extra_strings: more entries for the string table (names the code would use).
    text_sets: (property, text) pairs set in the first state function's code (`Property = "text"`, a propset;
    a property named "::X_var" is an assign to that variable instead). source: the header's source string (default <name>.psc).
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

    def func(sets=()):
        code = b"\x0d" + ident("::temp0") + b"\x03" + struct.pack(e + "i", 1)           # assign
        code += b"\x17" + ident("Foo") + ident("self") + ident("::nonevar") + b"\x03" + struct.pack(e + "i", 2)
        code += b"\x03" + struct.pack(e + "i", 5) + b"\x02" + si("text")               # callmethod + 2 varargs
        for prop, text in sets:
            if prop.startswith("::"):
                code += b"\x0d" + ident(prop) + b"\x02" + si(text)                    # assign to the hidden variable
            else:
                code += b"\x1d" + ident(prop) + ident("self") + b"\x02" + si(text)      # propset
        return (si("None") + si("") + struct.pack(e + "IB", 0, 0) + struct.pack(e + "H", 1) + si("a") + si("Int")
                + struct.pack(e + "H", 0) + struct.pack(e + "H", 2 + len(sets)) + code)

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
    first = True
    for sname, funcs in states.items():
        body += si(sname) + struct.pack(e + "H", len(funcs))
        for fn in funcs:
            body += si(fn) + func(text_sets if first else ())
            first = False
    obj = si(name) + struct.pack(e + "I", len(body) + 4) + body
    for x in extra_strings:
        si(x)
    dbg = b"\x00"
    if debug:
        dbg = b"\x01" + struct.pack(e + "Q", 0) + struct.pack(e + "H", 1) + si(name) + si("") + si("OnInit") + b"\x00" + struct.pack(e + "HHH", 2, 3, 4)
    flags = struct.pack(e + "H", 1) + si("hidden") + b"\x00" if user_flags else struct.pack(e + "H", 0)
    head = struct.pack(e + "IBBHQ", 0xFA57C0DE, 3, 2, 1, 0) + ws(source if source is not None else f"{name}.psc") + ws(user) + ws(machine)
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


def make_ess(plugins, light=(), compression=2, papyrus=1000, change_forms=(("REFR", 2, 10), ("ACHR", 1, 300)),
             player="Tester", version=12, ulen_override=None, damage=None, scripts=None, papyrus_block=None):
    """A small Skyrim SE save (.ess): header, 2x2 screenshot, then the body (none / zlib / an LZ4 block of
    literals only, so no compressor is needed) with plugin lists, location table, global data tables 1-3
    (table 3's stored count one short, as in real saves), change forms, form ID array, visited worldspaces and
    the unknown table 3. damage: "shot" (huge screenshot size), "filetime" (date past year 9999), "loc_offset"
    (an offset past the end), "gd_length" (a global data block longer than the save), "cf_lensize" (a change form
    with length size 3), "overlap" (unknown table 3 pointing into the form ID array), "lz4_offset" (a match
    reaching before the start), "zlib" (broken zlib data), "bomb" (a body far bigger than it claims).
    scripts: {name: instance count} builds a real Papyrus block (version 6, string table, one script definition
    with one member per name, 20-byte instances), zero-padded up to `papyrus` bytes; without it the block is
    `papyrus` zero bytes. Papyrus damage: "pap_index" (an instance naming a string past the table),
    "pap_count" (an instance count far bigger than the block), "pap_undef" (the first instance names "self",
    a string but no defined script, as after a removed mod), "pap_misread" (every instance names "self").
    papyrus_block: the Papyrus block's bytes as given (e.g. from make_papyrus_data)."""
    types = ["REFR", "ACHR", "PMIS", "PGRE", "PBEA", "PFLA", "CELL", "INFO", "QUST", "NPC_"]

    def ws(s):
        b = s.encode("cp1252")
        return struct.pack("<H", len(b)) + b

    head = struct.pack("<II", version, 7) + ws(player) + struct.pack("<I", 3) + ws("Riverwood") + ws("000.01.02") + ws("NordRace")
    ft = 0xFFFFFFFFFFFFFFFF if damage == "filetime" else 132_000_000_000_000_000
    shot = 0xFFFFFFFF if damage == "shot" else 2
    head += struct.pack("<HffQII", 0, 1.0, 2.0, ft, shot, 2) + struct.pack("<H", compression)
    pre = b"TESV_SAVEGAME" + struct.pack("<I", len(head)) + head + bytes(2 * 2 * 4)
    body_start = len(pre)
    info = struct.pack("<B", len(plugins)) + b"".join(ws(p) for p in plugins)
    info += struct.pack("<H", len(light)) + b"".join(ws(p) for p in light)

    def gd(t, n):
        return struct.pack("<II", t, n) + bytes(n)

    t1 = b"".join(gd(t, 10) for t in range(9))
    if damage == "gd_length":
        t1 = struct.pack("<II", 0, 0x7FFFFFF0) + t1[8:]
    t2 = b"".join(gd(t, 4) for t in range(100, 115) if t != 104)
    def pap_block():
        names = list(scripts)
        strings = names + ["Form", "self"]
        b = struct.pack("<H", 6) + struct.pack("<I", len(strings)) + b"".join(ws(x) for x in strings)
        b += struct.pack("<I", len(names))
        for i, _n in enumerate(names):  # name, type, one member (name "self", type "Form")
            b += struct.pack("<IIIII", i, strings.index("Form"), 1, strings.index("self"), strings.index("Form"))
        inst = [(i, c) for i, c in enumerate(scripts.values())]
        total = sum(c for _, c in inst)
        b += struct.pack("<I", 0x0FFFFFFF if damage == "pap_count" else total)
        k = 0
        for i, c in inst:
            for _ in range(c):
                name = len(strings) + 5 if damage == "pap_index" else i
                if damage == "pap_misread" or (damage == "pap_undef" and k == 0):
                    name = strings.index("self")
                b += struct.pack("<QIQ", 0x1000 + k, name, 0)
                k += 1
        return b + bytes(max(0, papyrus - len(b)))

    def gd3(t):
        if t == 1001 and papyrus_block is not None:
            return struct.pack("<II", t, len(papyrus_block)) + papyrus_block
        if t == 1001:
            return gd(t, papyrus) if scripts is None else struct.pack("<II", t, len(pb := pap_block())) + pb
        return gd(t, 6)

    t3 = b"".join(gd3(t) for t in range(1000, 1006))
    cf = b""
    for name, count, size in change_forms:
        ls = 0 if size < 256 else 1
        fmt = "B" if ls == 0 else "H"
        for i in range(count):
            bits = 3 if damage == "cf_lensize" else ls
            cf += bytes(3) + struct.pack("<IBB", 0, types.index(name) | bits << 6, 74) + struct.pack("<" + fmt * 2, size, 0) + bytes(size)
    n_cf = sum(c for _, c, _ in change_forms)
    tail_ids = struct.pack("<I", 3) + bytes(12)
    visited = struct.pack("<I", 1) + bytes(4)
    unknown = struct.pack("<I", 4) + bytes(4)
    lead = 1 + 4 + len(info) + 100
    off_t1 = lead
    off_t2 = off_t1 + len(t1)
    off_cf = off_t2 + len(t2)
    off_t3 = off_cf + len(cf)
    off_fa = off_t3 + len(t3)
    off_u3 = off_fa + len(tail_ids) + len(visited)
    if damage == "loc_offset":
        off_t2 = 0x7FFFFFF0
    if damage == "overlap":
        off_u3 = off_fa
    loc = struct.pack("<10I", off_fa + body_start, off_u3 + body_start, off_t1 + body_start, off_t2 + body_start,
                      off_cf + body_start, off_t3 + body_start, 9, 14, 5, n_cf) + bytes(60)
    body = struct.pack("<BI", 78, len(info)) + info + loc + t1 + t2 + cf + t3 + tail_ids + visited + unknown
    if compression == 0:
        return pre + body
    if damage == "bomb":
        body = bytes(len(body) * 50)  # unpacks to far more than the claimed length
    if compression == 1:
        packed = zlib.compress(body)
        if damage == "zlib":
            packed = packed[:10] + bytes(10) + packed[20:]
    elif damage == "lz4_offset":
        packed = bytes([0x10]) + b"A" + struct.pack("<H", 500) + bytes([0x10]) + b"B"  # a match 500 bytes back after 1 byte
    else:
        n = len(body)
        token = bytes([0xF0]) if n >= 15 else bytes([n << 4])
        ext = b""
        if n >= 15:
            rest = n - 15
            ext = b"\xff" * (rest // 255) + bytes([rest % 255])
        packed = token + ext + body
    ulen = len(body) if ulen_override is None else ulen_override
    if damage == "bomb":
        ulen = len(body) // 50
    return pre + struct.pack("<II", ulen, len(packed)) + packed


class FakeLol:
    """A local stand-in for the Load Order Library API: records every request and answers with `status`/`reply`."""

    def __init__(self):
        import http.server
        import threading
        fake = self
        self.requests: list[dict] = []
        self.status = 201
        self.reply: dict = {"data": {"slug": "test-list", "private": True, "expires": None, "files": []}}

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                fake.requests.append({"path": self.path, "headers": dict(self.headers), "body": self.rfile.read(n)})
                out = json.dumps(fake.reply).encode()
                self.send_response(fake.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def do_GET(self):
                fake.requests.append({"path": self.path, "headers": dict(self.headers), "body": b""})
                self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def parts(self, i: int = -1) -> list[tuple[str, str | None, bytes]]:
        """(field name, file name or None, content) of a recorded multipart request."""
        from email.parser import BytesParser
        from email.policy import default
        r = self.requests[i]
        msg = BytesParser(policy=default).parsebytes(
            b"Content-Type: " + r["headers"]["Content-Type"].encode() + b"\r\n\r\n" + r["body"])
        return [(p.get_param("name", header="content-disposition"), p.get_filename(), p.get_payload(decode=True))
                for p in msg.iter_parts()]

    def close(self):
        self.server.shutdown()


def make_fomod_dialog(pages, mod_name="Test Mod"):
    """A stand-in for MO2's FomodInstallerDialog with the real object names (modorganizer-installer_fomod).
    pages: [{"title": str (a title starting "skip:" is skipped by Next), "groups": [{"name": str,
    "kind": "one" | "one_or_none" | "any" | "atleast" | "all", "options": [(name, description, enabled)]}]}].
    "atleast" is MO2's SelectAtLeastOne: check boxes after a "Select one or more of these options:" label, and
    Next stays disabled (tooltip lists the group) until one is ticked.
    Next is disabled while a "one" group has nothing checked (tooltip lists it); its text is "Install" on the last
    shown page, which accepts the dialog. Build and use on the GUI thread."""
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QGroupBox, QLabel, QPushButton, QRadioButton,
                                 QStackedWidget, QVBoxLayout)
    tr = lambda t: QCoreApplication.translate("FomodInstallerDialog", t)
    dlg = QDialog(); dlg.setObjectName("FomodInstallerDialog"); dlg.setWindowTitle("Install Mods")
    lay = QVBoxLayout(dlg)
    combo = QComboBox(); combo.setObjectName("nameCombo"); combo.addItem(mod_name); combo.setEditable(True); lay.addWidget(combo)
    stack = QStackedWidget(); stack.setObjectName("stepsStack"); lay.addWidget(stack)
    nxt, prev, cancel = QPushButton(tr("Next")), QPushButton(tr("Back")), QPushButton(tr("Cancel"))
    nxt.setObjectName("nextBtn"); prev.setObjectName("prevBtn"); cancel.setObjectName("cancelBtn")
    for b in (nxt, prev, cancel):
        lay.addWidget(b)
    history: list[int] = []
    needs: list[list[tuple[str, list]]] = []
    for p in pages:
        page = QGroupBox(p["title"]); pl = QVBoxLayout(page); page_needs = []
        for g in p["groups"]:
            box = QGroupBox(g["name"]); gl = QVBoxLayout(); gl.setObjectName("grouplayout"); box.setLayout(gl)
            buttons = []
            for name, desc, enabled in g["options"]:
                b = QRadioButton(name) if g["kind"] in ("one", "one_or_none") else QCheckBox(name)
                b.setObjectName("choice"); b.setProperty("description", desc)
                if g["kind"] == "all":
                    b.setChecked(True); b.setEnabled(False)
                else:
                    b.setEnabled(enabled)
                gl.addWidget(b); buttons.append(b)
            if g["kind"] == "one_or_none":
                none = QRadioButton("None"); none.setObjectName("none"); gl.addWidget(none)
            if g["kind"] in ("one", "atleast"):
                page_needs.append((g["name"], buttons))
            if g["kind"] == "atleast":
                pl.addWidget(QLabel(tr("Select one or more of these options:")))
            pl.addWidget(box)
        stack.addWidget(page); needs.append(page_needs)

    def shown_after(i):
        j = i + 1
        while j < len(pages) and pages[j]["title"].startswith("skip:"):
            j += 1
        return j

    def update():
        if not pages:  # MO2's transformToSmallInstall: no pages, the stack is hidden, Next keeps "Next" and installs
            stack.setVisible(False); prev.setEnabled(False); return
        i = stack.currentIndex()
        missing = [n for n, bs in needs[i] if not any(b.isChecked() for b in bs)]
        prev.setEnabled(bool(history))
        if missing:
            nxt.setText(tr("Disabled")); nxt.setEnabled(False)
            nxt.setToolTip("This button is disabled because the following group(s) need a selection: " + ", ".join(missing))
        else:
            nxt.setEnabled(True); nxt.setToolTip("")
            nxt.setText(tr("Install") if shown_after(i) >= len(pages) else tr("Next"))

    def on_next():
        if not pages:
            dlg.chosen = []; dlg.accept(); return
        i = stack.currentIndex()
        j = shown_after(i)
        if j >= len(pages):
            dlg.chosen = [b.text() for k in history + [i] for b in stack.widget(k).findChildren(QRadioButton) + stack.widget(k).findChildren(QCheckBox)
                          if b.isChecked() and b.objectName() == "choice"]
            dlg.accept(); return
        history.append(i); stack.setCurrentIndex(j); update()

    def on_prev():
        if history:
            stack.setCurrentIndex(history.pop()); update()

    nxt.clicked.connect(on_next); prev.clicked.connect(on_prev); cancel.clicked.connect(dlg.reject)
    for k in range(stack.count()):
        for b in stack.widget(k).findChildren(QRadioButton) + stack.widget(k).findChildren(QCheckBox):
            b.clicked.connect(update)
    dlg.chosen = []
    update()
    return dlg


def make_skse_dll(path, exports=("SKSEPlugin_Version",), version_data=None):
    """A minimal PE32+ DLL with an export table naming `exports`. With "SKSEPlugin_Version" among them, the export
    points at SKSE's PluginVersionData filled from version_data: plugin_version (int), name, author,
    independence (int bits: 1 Address Library, 2 signatures, 4 structs), independence_ex (1 no struct use,
    2 Address Library v5), compatible (packed ints), min_skse (int), timestamp (the DLL's build time)."""
    vd = dict(version_data or {})
    section_rva, raw_ptr = 0x1000, 0x200
    names = sorted(exports)
    # export directory (40) + functions + names + ordinals + name strings + version data
    n = len(names)
    off_funcs = 40
    off_names = off_funcs + 4 * n
    off_ords = off_names + 4 * n
    off_strs = off_ords + 2 * n
    strs = b""
    name_rvas = []
    for nm in names:
        name_rvas.append(section_rva + off_strs + len(strs))
        strs += nm.encode() + b"\0"
    off_data = (off_strs + len(strs) + 15) & ~15
    data = bytearray(848)
    struct.pack_into("<II", data, 0, 1, vd.get("plugin_version", 0x01020000))
    data[8:8 + len(vd.get("name", "Test").encode())] = vd.get("name", "Test").encode()
    data[264:264 + len(vd.get("author", "Someone").encode())] = vd.get("author", "Someone").encode()
    struct.pack_into("<II", data, 772, vd.get("independence_ex", 0), vd.get("independence", 0))
    for i, v in enumerate(vd.get("compatible", [])[:16]):
        struct.pack_into("<I", data, 780 + 4 * i, v)
    struct.pack_into("<I", data, 844, vd.get("min_skse", 0))
    funcs = [section_rva + off_data if nm == "SKSEPlugin_Version" else section_rva + off_data + 848 for nm in names]
    sec = bytearray(off_data + 848 + 16)
    struct.pack_into("<IIHHIIIIIII", sec, 0, 0, 0, 0, 0, section_rva + off_strs, 1, n, n,
                     section_rva + off_funcs, section_rva + off_names, section_rva + off_ords)
    for i in range(n):
        struct.pack_into("<I", sec, off_funcs + 4 * i, funcs[i])
        struct.pack_into("<I", sec, off_names + 4 * i, name_rvas[i])
        struct.pack_into("<H", sec, off_ords + 2 * i, i)
    sec[off_strs:off_strs + len(strs)] = strs
    if "SKSEPlugin_Version" in names:
        sec[off_data:off_data + 848] = data
    head = bytearray(raw_ptr)
    head[0:2] = b"MZ"; struct.pack_into("<I", head, 0x3C, 0x40)
    head[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", head, 0x44, 0x8664, 1, vd.get("timestamp", 0), 0, 0, 240, 0x2022)  # build time
    opt = 0x58
    struct.pack_into("<H", head, opt, 0x20B)
    struct.pack_into("<I", head, opt + 108, 16)  # NumberOfRvaAndSizes
    if n:
        struct.pack_into("<II", head, opt + 112, section_rva, len(sec))  # export directory
    shdr = opt + 240
    head[shdr:shdr + 8] = b".rdata\0\0"
    struct.pack_into("<IIII", head, shdr + 8, len(sec), section_rva, len(sec), raw_ptr)
    with open(path, "wb") as f:
        f.write(bytes(head) + bytes(sec))
    return path


# Answers seen from https://api.nexusmods.com/v2/graphql on 25 Nov 2026 (Faster Objects, mod 196070), trimmed.
NEXUS_MOD_196070 = {"modId": 196070, "name": "Faster Objects", "version": "1.0.4", "author": "Asciim0v",
                    "summary": "Improves performance by adding runtime precombines to Skyrim",
                    "status": "published", "updatedAt": "2026-11-19T14:09:55Z"}
NEXUS_FILES_196070 = [
    {"fileId": 823751, "name": "Faster Objects", "version": "1.0.0", "category": "ARCHIVED", "sizeInBytes": "1110841",
     "date": 1792573710, "description": "Skyrim SE 1.5.97, AE 1.6.1170."},
    {"fileId": 825451, "name": "Faster Objects", "version": "1.0.3", "category": "OLD_VERSION", "sizeInBytes": "1179083",
     "date": 1792872444, "description": "Old."},
    {"fileId": 841491, "name": "Faster Objects", "version": "1.0.4", "category": "MAIN", "sizeInBytes": "1201234",
     "date": 1795097395, "description": "Skyrim SE 1.5.97, AE 1.6.640, AE 1.7.104. Requires SKSE."},
]


class FakeNexus:
    """A local stand-in for Nexus's GraphQL API: records each request (with its parsed JSON body) and answers with
    `status` and `reply` - a dict, or a callable taking the parsed body."""

    def __init__(self):
        import http.server
        import threading
        fake = self
        self.requests: list[dict] = []
        self.status = 200
        self.reply = lambda body: {"data": {}}
        self.truncate = False   # announce a longer body than is sent, then close: a cut-off answer
        self.trickle = 0.0      # seconds to wait before each byte of the answer: a server that sends slowly

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                fake.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                answer = fake.reply(body) if callable(fake.reply) else fake.reply
                out = json.dumps(answer).encode()
                self.send_response(fake.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out) + (100 if fake.truncate else 0)))
                self.end_headers()
                if fake.trickle:
                    import time
                    try:
                        for i in range(len(out)):
                            time.sleep(fake.trickle); self.wfile.write(out[i:i + 1]); self.wfile.flush()
                    except OSError:
                        pass  # the client gave up
                else:
                    self.wfile.write(out)

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v2/graphql"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def queries(self, word: str) -> int:
        """How many recorded requests had `word` in their query."""
        return sum(word in r["body"].get("query", "") for r in self.requests)

    def standard(self, body: dict) -> dict:
        """Answer game and lookup queries like the live API did for mod 196070; other mods are unknown."""
        q, v = body.get("query", ""), body.get("variables") or {}
        if "game(" in q:
            return {"data": {"game": {"id": 1704}}}
        if v.get("mod") == 196070:
            return {"data": {"legacyMods": {"nodes": [NEXUS_MOD_196070]}, "modFiles": NEXUS_FILES_196070}}
        return {"data": {"legacyMods": {"nodes": []}, "modFiles": []}}


def make_minidump(path, modules, exception, stack_values, full=False, thread_id=7, rsp=None, m64_base=None):
    """A minimal Windows minidump (MDMP) with a module list (stream 4), a thread list (3) and an exception (6).
    modules: [(name, base, size)]; exception: (code, address, params); stack_values: 64-bit values on the crashing
    thread's stack. With full=True the stack is kept in a Memory64 list (stream 9), as in a full dump, and the
    thread's own stack descriptor has RVA 0. rsp: the crashing thread's stack pointer in the exception's context
    (the stack copy starts at 0x71B7FFB160). m64_base: a forced Memory64 data RVA, to damage a full dump.
    Layout from Microsoft's minidump format documentation."""
    import struct as st
    stack_start = 0x71B7FFB160
    stack = b"".join(st.pack("<Q", v) for v in stack_values)
    streams = [4, 3, 6] + ([9] if full else [])
    out = bytearray(32 + 12 * len(streams))
    dir_entries = {}

    def add(blob: bytes) -> int:
        rva = len(out); out.extend(blob)
        return rva

    names = [add(st.pack("<I", len(n.encode("utf-16-le"))) + n.encode("utf-16-le") + b"\0\0") for n, _, _ in modules]
    ml = st.pack("<I", len(modules)) + b"".join(
        st.pack("<QIIII", base, size, 0, 0, name_rva) + bytes(108 - 24) for (n, base, size), name_rva in zip(modules, names))
    dir_entries[4] = (len(ml), add(ml))
    stack_rva = 0 if full else add(stack)
    tl = st.pack("<I", 1) + st.pack("<IIIIQQII", thread_id, 0, 0, 0, 0, stack_start, len(stack), stack_rva) + st.pack("<II", 0, 0)
    dir_entries[3] = (len(tl), add(tl))
    code, address, params = exception
    ctx = bytearray(1232)
    if rsp is not None:
        st.pack_into("<Q", ctx, 0x98, rsp)
    ctx_rva = add(bytes(ctx))
    rec = st.pack("<IIQQII", code, 0, 0, address, len(params), 0) + b"".join(st.pack("<Q", p) for p in params) \
        + bytes(8 * (15 - len(params)))
    ex = st.pack("<II", thread_id, 0) + rec + st.pack("<II", 1232, ctx_rva)
    dir_entries[6] = (len(ex), add(ex))
    if full:
        head = st.pack("<QQ", 1, 0) + st.pack("<QQ", stack_start, len(stack))
        m64_rva = add(head)
        base_rva = add(stack)
        out[m64_rva + 8:m64_rva + 16] = st.pack("<Q", base_rva if m64_base is None else m64_base)
        dir_entries[9] = (len(head), m64_rva)
    st.pack_into("<IIIIIIQ", out, 0, 0x504D444D, 0xA793, len(streams), 32, 0, 1795271759, 0x121)
    for i, s in enumerate(streams):
        size, rva = dir_entries[s]
        st.pack_into("<III", out, 32 + 12 * i, s, size, rva)
    with open(path, "wb") as f:
        f.write(bytes(out))


def make_papyrus_data(definitions, instances, refs=1, arrays=((1, "Form", 2), (13, None, 3)), active=1, damage=None):
    """A Papyrus block (SE, version 6) down to the instances' variables, as saves.script_data reads it.
    definitions: [(script, parent, [(member, type)])]; instances: [(id, script, state, flag, [(type code, value)])]
    with type codes 0 none, 1 object (value: (type name, handle)), 2 text, 3 int, 4 float, 5 bool, 11 object
    array (value: (type name, id)), 12-15 arrays (value: id). refs / arrays / active: tables to step over.
    damage: "unknown_type" (a variable of type 9), "stray_id" (data for an id the instance table lacks)."""
    strings: list[str] = []

    def si(x):
        if x not in strings:
            strings.append(x)
        return strings.index(x)

    def ws(x):
        b = x.encode("cp1252")
        return struct.pack("<H", len(b)) + b

    body = struct.pack("<I", len(definitions))
    for script, parent, members in definitions:
        body += struct.pack("<III", si(script), si(parent), len(members))
        for m, t in members:
            body += struct.pack("<II", si(m), si(t))
    body += struct.pack("<I", len(instances))
    for ident, script, *_ in instances:
        body += struct.pack("<QIHhBBBB", ident, si(script), 0, 0, 1, 2, 3, 0)
    body += struct.pack("<I", refs) + b"".join(struct.pack("<QI", 0x9000 + i, si("Form")) for i in range(refs))
    body += struct.pack("<I", len(arrays))
    for et, tname, length in arrays:
        body += struct.pack("<QB", 0x8000 + length, et) + (struct.pack("<I", si(tname)) if et in (1, 11) else b"") + struct.pack("<I", length)
    body += struct.pack("<I", 0) + struct.pack("<I", active) + bytes(5 * active)
    for k, (ident, script, state, flag, values) in enumerate(instances):
        body += struct.pack("<QBII", 0x7777 if damage == "stray_id" and k == 0 else ident, flag, si(state), 0)
        if flag & 0x04:
            body += struct.pack("<I", 0)
        body += struct.pack("<I", len(values))
        for t, v in values:
            if damage == "unknown_type":
                t = 9
            body += struct.pack("<B", t)
            if t == 0:
                body += struct.pack("<I", 0)
            elif t == 1:
                body += struct.pack("<IQ", si(v[0]), v[1])
            elif t == 2:
                body += struct.pack("<I", si(v))
            elif t == 3:
                body += struct.pack("<i", v)
            elif t == 4:
                body += struct.pack("<f", v)
            elif t == 5:
                body += struct.pack("<I", int(v))
            elif t == 11:
                body += struct.pack("<IQ", si(v[0]), v[1])
            elif 12 <= t <= 15:
                body += struct.pack("<Q", v)
            else:
                body += struct.pack("<I", 0)
    return struct.pack("<H", 6) + struct.pack("<I", len(strings)) + b"".join(ws(x) for x in strings) + body + bytes(16)


def version_node(key, value=b"", text=False, children=(), value_length=None):
    """One node of a Windows version resource: wLength, wValueLength, wType, the key, the value, then the children,
    each part padded to 4 bytes from the node's start."""
    def pad(b):
        return b + bytes(-len(b) % 4)
    body = pad(bytearray(6) + key.encode("utf-16-le") + b"\0\0")
    body = pad(body + value)
    for child in children:
        body = pad(body + child)
    if value_length is None:
        value_length = len(value) // 2 if text else len(value)
    struct.pack_into("<HHH", body, 0, len(body), value_length, 1 if text else 0)
    return bytes(body)


def version_blob(strings=None, file_version="1.2.3.4", product_version=None, tables=None):
    """VS_VERSION_INFO with a fixed part (signature 0xFEEF04BD) and one StringTable per entry of tables
    (language code -> strings); strings alone goes into table 040904b0."""
    def ms_ls(v):
        a, b, c, d = (int(x) for x in v.split("."))
        return (a << 16) | b, (c << 16) | d
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x10000, *ms_ls(file_version), *ms_ls(product_version or file_version),
                        0x3F, 0, 0x40004, 2, 0, 0, 0)
    tables = tables if tables is not None else {"040904b0": strings or {}}
    string_tables = [version_node(lang, children=[version_node(k, (v + "\0").encode("utf-16-le"), text=True)
                                                  for k, v in kv.items()]) for lang, kv in tables.items()]
    sfi = version_node("StringFileInfo", text=True, children=string_tables)
    var = version_node("VarFileInfo", text=True, children=[version_node("Translation", struct.pack("<HH", 0x409, 1200))])
    return version_node("VS_VERSION_INFO", fixed, children=[sfi, var])


def make_versioned_pe(path, blob=None, prefix=b"", resource_size=None, **kw):
    """A minimal PE32+ file whose .rsrc section (resource directory, data directory 2) holds `prefix` and then the
    version blob (version_blob(**kw) by default). No real resource tree: readers look for VS_VERSION_INFO in .rsrc."""
    blob = version_blob(**kw) if blob is None else blob
    prefix = prefix + bytes(-len(prefix) % 4)
    sec = prefix + blob + bytes(16)
    section_rva, raw_ptr = 0x1000, 0x200
    head = bytearray(raw_ptr)
    head[0:2] = b"MZ"; struct.pack_into("<I", head, 0x3C, 0x40)
    head[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", head, 0x44, 0x8664, 1, 0, 0, 0, 240, 0x2022)
    opt = 0x58
    struct.pack_into("<H", head, opt, 0x20B)
    struct.pack_into("<I", head, opt + 108, 16)
    struct.pack_into("<II", head, opt + 112 + 16, section_rva, resource_size if resource_size is not None else len(sec))
    shdr = opt + 240
    head[shdr:shdr + 8] = b".rsrc\0\0\0"
    struct.pack_into("<IIII", head, shdr + 8, len(sec), section_rva, len(sec), raw_ptr)
    with open(path, "wb") as f:
        f.write(bytes(head) + sec)
    return path
