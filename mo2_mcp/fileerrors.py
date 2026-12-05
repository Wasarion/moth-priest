"""Plain words for a file a check couldn't read, and a guard against a file that changes while it is read.

Other programs write the files the checks read: xEdit, the Creation Kit, Synthesis, BSArch or MO2 itself. Windows
then refuses to open a file another program holds without sharing it, or the bytes change half-way through a read.
describe() turns such an error into a sentence that says what happened and what to do, without the file's full path
(it can hold the user's Windows name). The idea follows houseCARL (Avick3110, Nexus 181738); no code was taken.
"""
from __future__ import annotations

import os
from typing import BinaryIO

SHARING = {32, 33}  # Windows: ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION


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
