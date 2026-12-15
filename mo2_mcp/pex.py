"""Read compiled Papyrus scripts (.pex) for Skyrim: name, parent, properties, states and their functions,
and the string table.

Layout from UESP's "Compiled Script File Format" (Skyrim: big-endian), checked on every script of a
live Step build. Only names are kept; code is stepped over. No MO2 import.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

MAGIC = 0xFA57C0DE
# number of arguments for opcodes 0..35; callmethod (23), callparent (24) and callstatic (25) then have
# an int argument count followed by that many more arguments
ARGS = [0, 3, 3, 3, 3, 3, 3, 3, 3, 3, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 1, 2, 2, 3, 2, 3, 1, 3, 3, 3, 2, 2, 3, 3, 4, 4]
VARARGS = (23, 24, 25)
ASSIGN = 13   # assign destination source
PROPSET = 29  # propset name object value: what `Property = value` compiles to


class PexError(ValueError):
    pass


@dataclass
class Script:
    name: str
    parent: str                      # lower case; "" for none
    properties: list[str]            # lower case
    states: dict[str, list[str]]     # lower-case state ("" = the empty state) -> lower-case function names
    strings: list[str] = field(default_factory=list)  # the string table: every name and text the script uses
    text_sets: list[tuple[str, str]] = field(default_factory=list)  # (property, text) for `Property = "text"` in code
    # (a propset of the property, or an assign to its hidden variable ::Property_var)
    variables: dict[str, int | float | bool | str | None] = field(default_factory=dict)  # lower-case name -> initial value


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0
        self.strings: list[str] = []
        self.text_sets: list[tuple[str, str]] = []

    def u(self, fmt: str) -> int:
        (v,) = struct.unpack_from(">" + fmt, self.data, self.pos)
        self.pos += struct.calcsize(">" + fmt)
        return v

    def skip(self, fmt: str) -> None:
        struct.unpack_from(">" + fmt, self.data, self.pos)     # raises struct.error if cut short
        self.pos += struct.calcsize(">" + fmt)

    def ws(self) -> str:
        n = self.u("H")
        if self.pos + n > len(self.data):
            raise PexError("script cut short")
        s = self.data[self.pos:self.pos + n].decode("cp1252", "replace")
        self.pos += n
        return s

    def name(self) -> str:
        return self.strings[self.u("H")]

    def value(self) -> int | float | None:
        return self.typed()[1]

    def typed(self) -> tuple[int, int | float | None]:
        t = self.u("B")
        return t, self._value(t)

    def _value(self, t: int) -> int | float | None:
        if t == 0:
            return None
        if t in (1, 2):
            return self.u("H")
        if t == 3:
            return self.u("i")
        if t == 4:
            return self.u("f")
        if t == 5:
            return self.u("B")
        raise PexError(f"unknown value type {t}")

    def _text_set(self, target: int | float | None, text: int | float | None, var: str) -> None:
        """Note `Property = "text"`: a propset of the property (var ""), or an assign to its hidden
        variable ::Property_var (var "::"), which is how some scripts set an inherited auto property."""
        if not isinstance(target, int) or not isinstance(text, int) or max(target, text) >= len(self.strings):
            return
        name = self.strings[target]
        if var:
            if not (name.startswith("::") and name.lower().endswith("_var")):
                return
            name = name[2:-4]
        self.text_sets.append((name, self.strings[text]))

    def function(self) -> None:
        self.skip("HHIB")                                           # return type, doc, user flags, flags
        for _ in range(self.u("H")):                                # parameters
            self.skip("HH")
        for _ in range(self.u("H")):                                # locals
            self.skip("HH")
        for _ in range(self.u("H")):                                # instructions
            op = self.u("B")
            if op >= len(ARGS):
                raise PexError(f"unknown opcode {op}")
            args = [self.typed() for _ in range(ARGS[op])]
            if op == PROPSET and args[0][0] in (1, 2) and args[2][0] == 2:
                self._text_set(args[0][1], args[2][1], "")
            elif op == ASSIGN and args[0][0] == 1 and args[1][0] == 2:
                self._text_set(args[0][1], args[1][1], "::")
            if op in VARARGS:
                extra = self.value()
                if not isinstance(extra, int) or extra < 0:
                    raise PexError("bad argument count")
                for _ in range(extra):
                    self.value()


ANONYMOUS = "anonymous"  # what anonymize() writes in place of the user and machine names


@dataclass
class Header:
    source: str    # the source file as the compiler was given it: MyScript.psc, or a full path
    user: str      # the Windows user name of whoever compiled it
    machine: str   # and their computer's name


def _header_fields(data: bytes) -> list[tuple[int, int]]:
    """(start, end) of the bytes of the three header strings (source, user, machine), without their length words.
    The header: magic, version (2 bytes), game id, compile time, then the three length-prefixed strings."""
    if len(data) < 4 or struct.unpack_from(">I", data)[0] != MAGIC:
        if data[:4] == struct.pack("<I", MAGIC):
            raise PexError("not a Skyrim script (little-endian: Fallout 4?)")
        raise PexError("not a compiled Papyrus script")
    pos, out = 16, []
    for _ in range(3):
        if pos + 2 > len(data):
            raise PexError("script cut short")
        (n,) = struct.unpack_from(">H", data, pos)
        if pos + 2 + n > len(data):
            raise PexError("script cut short")
        out.append((pos + 2, pos + 2 + n))
        pos += 2 + n
    return out


def header(data: bytes) -> Header:
    """Who compiled a script and from which source file, as the compiler wrote it in the header."""
    src, user, machine = (data[a:b].decode("cp1252", errors="replace") for a, b in _header_fields(data))
    return Header(src, user, machine)


def _file_name(source: bytes) -> bytes:
    """Only the file name of a source path. The official compiler, as compile_papyrus calls it, already writes only the
    file name; a script compiled another way could carry a full path (C:\\Users\\<name>\\...)."""
    return re.split(rb"[\\/]", source)[-1]


def anonymize(data: bytes, mask: str = ANONYMOUS) -> tuple[bytes, bool]:
    """The script with its user and machine names replaced by `mask` and its source path cut to the file name,
    and whether anything changed. The official compiler writes the Windows user name and the computer's name into
    every .pex, and the source line could hold a full path (which often has the user name too); the game reads none
    of them.
    The strings are length-prefixed and nothing else in the file points at a position, so a string of another
    length is fine. Empty names and names that already are the mask are left alone."""
    (sa, sb), (ua, ub), (ma, mb) = _header_fields(data)
    new = mask.encode("ascii")
    keep = (b"", new)
    source = _file_name(data[sa:sb])
    if data[ua:ub] in keep and data[ma:mb] in keep and source == data[sa:sb]:
        return data, False
    user = data[ua:ub] if data[ua:ub] == b"" else new
    machine = data[ma:mb] if data[ma:mb] == b"" else new
    out = (data[:sa - 2] + struct.pack(">H", len(source)) + source + struct.pack(">H", len(user)) + user
           + struct.pack(">H", len(machine)) + machine + data[mb:])
    return out, True


def read(data: bytes) -> Script:
    """The first object of a compiled script."""
    if len(data) < 4 or struct.unpack_from(">I", data)[0] != MAGIC:
        if data[:4] == struct.pack("<I", MAGIC):
            raise PexError("not a Skyrim script (little-endian: Fallout 4?)")
        raise PexError("not a compiled Papyrus script")
    r = _Reader(data)
    try:
        r.pos = 4
        r.skip("BBHQ")                                              # version, game id, compile time
        for _ in range(3):
            r.ws()                                                  # source, user, machine
        r.strings = [r.ws() for _ in range(r.u("H"))]
        if r.u("B"):                                                # debug info
            r.u("Q")
            for _ in range(r.u("H")):
                r.skip("HHHB")
                lines = r.u("H")
                r.pos += 2 * lines
        for _ in range(r.u("H")):                                   # user flags
            r.skip("HB")
        if r.u("H") < 1:
            raise PexError("script has no object")
        name = r.name()
        r.u("I")                                                    # object size
        parent = r.name().lower()
        r.skip("HIH")                                               # doc, user flags, auto state
        variables: dict[str, int | float | bool | str | None] = {}
        for _ in range(r.u("H")):                                   # variables: name, type, user flags, initial value
            vname = r.name()
            r.skip("HI")
            t, v = r.typed()
            if t == 2 and isinstance(v, int) and v < len(r.strings):
                variables[vname.lower()] = r.strings[v]
            elif t == 5:
                variables[vname.lower()] = bool(v)
            elif t in (3, 4):
                variables[vname.lower()] = v
            else:
                variables[vname.lower()] = None                     # none, or an object (identifier)
        props: list[str] = []
        for _ in range(r.u("H")):
            pname = r.name()
            r.skip("HHI")                                           # type, doc, user flags
            flags = r.u("B")
            if flags & 4:
                r.u("H")                                            # auto variable
            if flags & 5 == 1:
                r.function()                                        # read
            if flags & 6 == 2:
                r.function()                                        # write
            props.append(pname.lower())
        states: dict[str, list[str]] = {}
        for _ in range(r.u("H")):
            sname = r.name().lower()
            funcs = states.setdefault(sname, [])
            for _ in range(r.u("H")):
                funcs.append(r.name().lower())
                r.function()
    except (struct.error, IndexError) as e:
        raise PexError(f"script cut short or damaged ({e})") from None
    return Script(name, parent, props, states, r.strings, r.text_sets, variables)
