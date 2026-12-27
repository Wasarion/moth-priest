"""Upload a profile backup to Load Order Library (https://loadorderlibrary.com), with the standard library only.

The API (docs.loadorderlibrary.com): POST /v1/lists creates a list (multipart: name, game, description, private,
expires, files[]); POST /v1/lists/<slug> with _method=PATCH replaces one of the token owner's lists (the docs say PUT, but the
live site answers 405 to PUT and lists GET, HEAD, PATCH, DELETE). A token is sent as
"Authorization: Bearer <token>"; without one the upload is anonymous. The token never appears in an error, a log
line or a return value from here. No MO2 import.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import urllib.error
import urllib.request
from typing import Any

API = "https://api.loadorderlibrary.com/v1"
SITE = "https://loadorderlibrary.com/lists/"
SKYRIM_SE = 4
EXPIRES = ("3h", "24h", "3d", "1w", "perm")
SHARED = ("modlist.txt", "plugins.txt", "loadorder.txt")
INIS = ("skyrim.ini", "skyrimprefs.ini", "skyrimcustom.ini")
SLUG = re.compile(r"^[a-z0-9-]+$")
# An email address needs a letters-only ending that isn't a mod file's extension: not "Mod@1.0" or "Foo@Bar.esm".
FILE_ENDINGS = "esp|esm|esl|bsa|ba2|ini|txt|json|7z|zip|rar|dll|pex|psc|nif|dds|hkx|swf|exe|log"
EMAIL = re.compile(rf"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.(?!(?:{FILE_ENDINGS})(?![\w-]))[A-Za-z]{{2,}}(?![\w-])", re.IGNORECASE)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: a 3xx becomes an HTTPError, so the token can't follow it to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


class LolError(Exception):
    """A failed upload. The message never holds the token."""


def pick(folder: str, include_ini: bool) -> list[str]:
    """The files of a backup folder to share: the three lists, then the INIs (if wanted), matched without case."""
    present = {n.lower(): n for n in os.listdir(folder)}
    wanted = SHARED + (INIS if include_ini else ())
    return [os.path.join(folder, present[n]) for n in wanted if n in present]


def _text(path: str) -> str:
    """A file's text: UTF-8 (how MO2 writes its lists), else cp1252 (how the game and BethINI write INIs)."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


# Usernames and computer names too common to be personal: looking for them would refuse almost every upload.
GENERIC_NAMES = {"admin", "administrator", "computer", "default", "desktop", "game", "gamer", "gaming", "guest", "home",
                 "laptop", "owner", "pc", "player", "skyrim", "user", "windows"}


def _personal_name(word: str) -> bool:
    return len(word.strip()) >= 3 and word.strip().lower() not in GENERIC_NAMES


def personal_kinds(line: str, username: str, computer: str = "") -> list[str]:
    """What in this line would publish something personal: a \\Users\\ path, OneDrive, an email address, the
    Windows username or the computer's name (both as whole words; a generic one such as User or PC is not looked
    for)."""
    low = line.lower()
    kinds = []
    if "\\users\\" in low or "/users/" in low:
        kinds.append("\\Users\\ path")
    if "onedrive" in low:
        kinds.append("OneDrive")
    if EMAIL.search(line):
        kinds.append("email address")
    for word, kind in ((username, "Windows username"), (computer, "computer name")):
        if word and _personal_name(word) and re.search(rf"(?<!\w){re.escape(word.strip())}(?!\w)", line, re.IGNORECASE):
            kinds.append(kind)
    return kinds


def personal_hits(paths: list[str], username: str, computer: str = "") -> list[str]:
    """Lines of these files that would publish something personal (see personal_kinds).
    Each hit as "<file> line <n>: <kind>", without the text itself."""
    hits = []
    for p in paths:
        for n, line in enumerate(_text(p).splitlines(), 1):
            hits += [f"{os.path.basename(p)} line {n}: {k}" for k in personal_kinds(line, username, computer)]
    return hits


def multipart(fields: list[tuple[str, str]], files: list[str]) -> tuple[bytes, str]:
    """A multipart/form-data body: the text fields, then each file as a "files[]" part."""
    blobs = []
    for p in files:
        with open(p, "rb") as f:
            blobs.append((os.path.basename(p), f.read()))
    while True:
        boundary = "mo2mcp" + secrets.token_hex(16)
        b = boundary.encode()
        if not any(b in v.encode("utf-8") for _, v in fields) and not any(b in d for _, d in blobs):
            break
    out = []
    for name, value in fields:
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode() + value.encode("utf-8") + b"\r\n")
    for fname, data in blobs:
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="files[]"; filename="{fname}"\r\n'
                   f"Content-Type: text/plain\r\n\r\n".encode() + data + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def send(fields: list[tuple[str, str]], files: list[str], token: str = "", slug: str = "",
         timeout: float = 60) -> dict[str, Any]:
    """Create a list, or with `slug` replace one of the token owner's lists. Returns the API's "data"."""
    if slug and not SLUG.match(slug):
        raise LolError(f"Not a list slug: {slug!r} (only a-z, 0-9 and -)")
    if slug:
        fields = [("_method", "PATCH")] + fields  # the docs say PUT; the live site only accepts PATCH (405 on PUT)
    body, ctype = multipart(fields, files)
    headers = {"Accept": "application/json", "Content-Type": ctype, "User-Agent": "mo2-mcp"}
    url = f"{API}/lists/{slug}" if slug else f"{API}/lists"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    if token:  # never copied onto a redirected request, and redirects are refused anyway
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    problem = ""
    answer: dict[str, Any] = {}
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            answer = json.loads(r.read().decode("utf-8", errors="replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = str(json.loads(e.read().decode("utf-8", errors="replace")).get("message", ""))
        except (ValueError, AttributeError, OSError):
            msg = ""
        problem = f"Load Order Library refused the upload: HTTP {e.code}" + (f": {msg}" if msg else "")
        if e.code == 401:
            problem += " The Load Order Library token was refused: the user can replace it in MO2 under Tools > Moth Priest > Settings."
    except (urllib.error.URLError, OSError, ValueError) as e:
        problem = f"Could not reach Load Order Library (network): {type(e).__name__}"
    if problem:
        raise LolError(problem.replace(token, "<token>") if token else problem)  # raised outside except: no chained context
    data = answer.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("slug"), str):
        raise LolError("Load Order Library answered without a list")
    return data
