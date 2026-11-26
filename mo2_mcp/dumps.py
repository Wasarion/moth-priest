"""Windows minidumps (.dmp) of the game or the Creation Kit: the exception, the loaded modules and a stack scan
of the crashing thread.

Windows writes a dump when a program crashes, also when Crash Logger writes nothing (on shutdown, on the way back
to the main menu, or when Crash Logger itself goes down). Without debug symbols there is no real call stack, so,
like Crash Logger's "stack scan", every value on the crashing thread's stack that points into a loaded module is
a lead.

Written from Microsoft's published minidump format (MINIDUMP_HEADER, MINIDUMP_DIRECTORY, and the module list,
thread list, exception and Memory64 list streams). The idea of reading dumps comes from SkyLink AI
(github.com/jarvann/SkryimMCM, MIT); no code is taken from it. Dumps are 100-200 MB, so only the needed parts are
read, with seeks. Read-only.
"""

from __future__ import annotations

import bisect
import dataclasses
import os
import struct
from typing import BinaryIO

SIGNATURE = 0x504D444D  # "MDMP"
THREAD_LIST, MODULE_LIST, EXCEPTION, MEMORY64_LIST = 3, 4, 6, 9

CODES = {
    0xC0000005: "EXCEPTION_ACCESS_VIOLATION",
    0xC0000374: "STATUS_HEAP_CORRUPTION",
    0xC0000409: "STATUS_STACK_BUFFER_OVERRUN (fail-fast)",
    0x80000003: "EXCEPTION_BREAKPOINT",
    0xC00000FD: "EXCEPTION_STACK_OVERFLOW",
    0xE06D7363: "C++ exception (MSVC throw)",
    0xC0000096: "EXCEPTION_PRIV_INSTRUCTION",
    0xC000001D: "EXCEPTION_ILLEGAL_INSTRUCTION",
    0xC0000094: "EXCEPTION_INT_DIVIDE_BY_ZERO",
    0xC0000006: "EXCEPTION_IN_PAGE_ERROR",
}
ACCESS = {0: "read", 1: "write", 8: "execute"}
FAIL_FAST = {  # a fail-fast's first parameter (FAST_FAIL_* in Windows' winnt.h)
    2: "a stack cookie check failed: memory on the stack was overwritten (FAST_FAIL_STACK_COOKIE_CHECK_FAILURE)",
    5: "an invalid argument was passed to a C runtime function (FAST_FAIL_INVALID_ARG)",
    7: "abort() was called: a program stopped itself on purpose (FAST_FAIL_FATAL_APP_EXIT)",
}
MAX_STACK = 4 * 1024 * 1024  # a thread's stack copy is a few hundred KB at most; more means a damaged entry


class DumpError(Exception):
    """The file isn't a usable Windows crash dump."""


@dataclasses.dataclass
class Dump:
    time: int                        # when it was written (Unix seconds, from the header)
    code: int                        # exception code
    name: str                        # its name, or the code in hex
    address: int                     # where it happened
    module: str | None               # the module holding that address
    offset: int | None               # the address inside that module
    access: str | None               # for an access violation: "tried to read 0x…"
    fail_fast: str | None            # for a fail-fast: why, from its first parameter
    modules: list[str]               # loaded module file names, in the dump's order
    stack: list[tuple[str, int]]     # stack scan of the crashing thread: (module, offset), in stack order
    stack_found: bool                # False when the dump holds no copy of that thread's stack


class _File:
    def __init__(self, f: BinaryIO):
        self.f = f
        self.size = os.fstat(f.fileno()).st_size

    def read(self, rva: int, size: int) -> bytes:
        if rva < 0 or size < 0 or rva + size > self.size:
            raise DumpError("The dump is cut short or damaged (a part points past its end).")
        self.f.seek(rva)
        data = self.f.read(size)
        if len(data) != size:
            raise DumpError("The dump is cut short or damaged (a part points past its end).")
        return data


def _streams(fl: _File) -> dict[int, tuple[int, int]]:
    fl.f.seek(0)
    head = fl.f.read(32)
    if len(head) < 32 or struct.unpack_from("<I", head, 0)[0] != SIGNATURE:
        raise DumpError("This is not a Windows crash dump (.dmp).")
    count, dir_rva = struct.unpack_from("<II", head, 8)
    if count > 4096:
        raise DumpError("The dump is damaged (impossible stream count).")
    found: dict[int, tuple[int, int]] = {}
    raw = fl.read(dir_rva, 12 * count)
    for i in range(count):
        kind, size, rva = struct.unpack_from("<III", raw, 12 * i)
        found.setdefault(kind, (size, rva))
    return found


def _name(fl: _File, rva: int) -> str:
    length = struct.unpack("<I", fl.read(rva, 4))[0]
    if length > 4096:
        raise DumpError("The dump is damaged (a module name is too long).")
    full = fl.read(rva + 4, length).decode("utf-16-le", errors="replace")
    return full.replace("/", "\\").rsplit("\\", 1)[-1]


def read(path: str) -> Dump:
    """Read one dump. Raises DumpError for anything that isn't a readable dump with an exception."""
    try:
        with open(path, "rb") as f:
            return _read(_File(f))
    except (struct.error, ValueError, OverflowError):
        raise DumpError("The dump is cut short or damaged.") from None


def _read(fl: _File) -> Dump:
    streams = _streams(fl)
    time = struct.unpack("<I", fl.read(20, 4))[0]
    if EXCEPTION not in streams:
        raise DumpError("The dump has no exception record (it wasn't written for a crash).")

    modules: list[tuple[int, int, str]] = []
    if MODULE_LIST in streams:
        _, rva = streams[MODULE_LIST]
        count = struct.unpack("<I", fl.read(rva, 4))[0]
        if count > 10000:
            raise DumpError("The dump is damaged (impossible module count).")
        raw = fl.read(rva + 4, 108 * count)
        for i in range(count):
            base, size, _checksum, _stamp, name_rva = struct.unpack_from("<QIIII", raw, 108 * i)
            modules.append((base, size, _name(fl, name_rva)))
    ordered = sorted(modules)
    bases = [m[0] for m in ordered]

    def where(addr: int) -> tuple[str | None, int | None]:
        i = bisect.bisect_right(bases, addr) - 1
        if i >= 0 and addr < ordered[i][0] + ordered[i][1]:
            return ordered[i][2], addr - ordered[i][0]
        return None, None

    _, rva = streams[EXCEPTION]
    raw = fl.read(rva, 8 + 152 + 8)
    thread_id = struct.unpack_from("<I", raw, 0)[0]
    code, _flags, _record, address, nparams = struct.unpack_from("<IIQQI", raw, 8)
    params = struct.unpack_from("<15Q", raw, 8 + 32)[:min(nparams, 15)]
    ctx_size, ctx_rva = struct.unpack_from("<II", raw, 8 + 152)
    module, offset = where(address)
    access = None
    if code == 0xC0000005 and len(params) >= 2:
        access = f"tried to {ACCESS.get(params[0], 'access')} 0x{params[1]:016X}"
    fail_fast = None
    if code == 0xC0000409:
        fail_fast = FAIL_FAST.get(params[0], f"fail-fast code {params[0]}") if params else "no fail-fast code given"

    # The scan starts at the crashing thread's stack pointer when the crash happened (Rsp in the exception's x64
    # CONTEXT, offset 0x98), as Crash Logger's does: the thread's stack copy starts deeper, where it waited while
    # Windows wrote the dump, and that part holds Windows' own exception handling.
    rsp = struct.unpack("<Q", fl.read(ctx_rva + 0x98, 8))[0] if ctx_size >= 0xA0 else None
    found, start, raw_stack = _thread_stack(fl, streams, thread_id)
    skip = rsp - start if rsp is not None and start <= rsp < start + len(raw_stack) else 0
    body = raw_stack[skip - skip % 8:]
    stack: list[tuple[str, int]] = []
    for (value,) in struct.iter_unpack("<Q", body[:len(body) - len(body) % 8]):
        mod, off = where(value)
        if mod is not None and off is not None:
            stack.append((mod, off))

    return Dump(time=time, code=code, name=CODES.get(code, f"0x{code:08X}"), address=address, module=module,
                offset=offset, access=access, fail_fast=fail_fast, modules=[m[2] for m in modules], stack=stack,
                stack_found=found)


def _thread_stack(fl: _File, streams: dict[int, tuple[int, int]], thread_id: int) -> tuple[bool, int, bytes]:
    """The crashing thread's stack memory, as (found, start address, bytes): from the thread's own descriptor, or
    from the Memory64 list in a full dump."""
    if THREAD_LIST not in streams:
        return False, 0, b""
    _, rva = streams[THREAD_LIST]
    count = struct.unpack("<I", fl.read(rva, 4))[0]
    if count > 100000:
        raise DumpError("The dump is damaged (impossible thread count).")
    raw = fl.read(rva + 4, 48 * count)
    for i in range(count):
        tid, _sc, _pc, _prio, _teb, start, size, st_rva = struct.unpack_from("<IIIIQQII", raw, 48 * i)
        if tid != thread_id:
            continue
        if size == 0 or size > MAX_STACK:
            return False, start, b""
        data = fl.read(st_rva, size) if st_rva else _from_memory64(fl, streams, start, size)
        return bool(data), start, data
    return False, 0, b""


def _from_memory64(fl: _File, streams: dict[int, tuple[int, int]], start: int, size: int) -> bytes:
    if MEMORY64_LIST not in streams:
        return b""
    _, rva = streams[MEMORY64_LIST]
    count, data_rva = struct.unpack("<QQ", fl.read(rva, 16))
    if count > 1000000:
        raise DumpError("The dump is damaged (impossible memory range count).")
    ranges = fl.read(rva + 16, 16 * count)
    for i in range(count):
        lo, length = struct.unpack_from("<QQ", ranges, 16 * i)
        if lo <= start < lo + length:
            take = min(size, lo + length - start)
            return fl.read(data_rva + (start - lo), take)
        data_rva += length
    return b""
