"""Plain words for a file a check couldn't read, and a guard against a file that changes while it is read.

Other programs write the files the checks read: xEdit, the Creation Kit, Synthesis, BSArch or MO2 itself. Windows
then refuses to open a file another program holds without sharing it, or the bytes change half-way through a read.
describe() turns such an error into a sentence that says what happened and what to do, without the file's full path
(it can hold the user's Windows name). The idea follows houseCARL (Avick3110, Nexus 181738); no code was taken.

open_shared() opens a file for reading so that other programs may still rename, replace or delete it meanwhile. A plain
open() on Windows doesn't allow that (no FILE_SHARE_DELETE), and a file mapped into memory can't be replaced at all, so
a long check reading a plugin could make xEdit's save of that plugin fail. With a shared handle the check keeps reading
the old bytes while xEdit puts the new file in place.
"""
from __future__ import annotations

import os
import sys
from typing import BinaryIO

SHARING = {32, 33}  # Windows: ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION


if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _INVALID = wintypes.HANDLE(-1).value
    _GENERIC_READ, _SHARE_ALL, _OPEN_EXISTING, _NORMAL = 0x80000000, 0x7, 3, 0x80  # share read, write and delete

    def open_shared(path: str) -> BinaryIO:
        """Open a file for reading; other programs may still write, rename, replace or delete it meanwhile."""
        handle = _k32.CreateFileW(path, _GENERIC_READ, _SHARE_ALL, None, _OPEN_EXISTING, _NORMAL, None)
        if handle is None or handle == _INVALID:
            err = ctypes.get_last_error()
            e = ctypes.WinError(err)
            raise (FileNotFoundError if err in (2, 3) else PermissionError if err == 5 else OSError)(
                e.errno, e.strerror, path, err)
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        except OSError:
            _k32.CloseHandle(handle)
            raise
        return os.fdopen(fd, "rb")
else:
    def open_shared(path: str) -> BinaryIO:
        """Open a file for reading (elsewhere than Windows, other programs may rename or replace it anyway)."""
        return open(path, "rb")


def read_shared(path: str) -> bytes:
    """A whole file's bytes, read through open_shared, with ChangedDuringRead if it changed during the read."""
    with open_shared(path) as f:
        before = snapshot(f)
        data = f.read()
        check_unchanged(f, before)
        return data


class ChangedDuringRead(ValueError):
    """The file's size or time changed while it was being read: another program was writing it."""


def describe(e: BaseException) -> str:
    """What went wrong with a file, in a sentence that ends with what to do."""
    if isinstance(e, ChangedDuringRead):
        return "it changed on disk during the check (another program was saving it): run the check again"
    if isinstance(e, OSError):
        if getattr(e, "winerror", None) in SHARING:
            return ("another program has it open (xEdit, the Creation Kit, Synthesis, MO2 or a game tool): run the "
                    "check again once that program has closed it or finished saving")
        if isinstance(e, FileNotFoundError):
            return "it was removed or renamed during the check: run the check again"
        if isinstance(e, PermissionError):
            return "Windows refused access to it (it may be read-only, or locked by another program)"
        return e.strerror or type(e).__name__
    return str(e)


def snapshot(f: BinaryIO) -> tuple[int, int]:
    """The open file's size and time, to hand to check_unchanged after reading."""
    st = os.fstat(f.fileno())
    return st.st_size, st.st_mtime_ns


def check_unchanged(f: BinaryIO, before: tuple[int, int]) -> None:
    """Raise ChangedDuringRead when the open file's size or time differs from snapshot(f) taken before the read."""
    if snapshot(f) != before:
        name = str(getattr(f, "name", "") or "the file").replace("\\", "/").rsplit("/", 1)[-1]
        raise ChangedDuringRead(f"'{name}' changed on disk during the read")
