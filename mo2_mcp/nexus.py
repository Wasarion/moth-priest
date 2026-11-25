"""Nexus Mods' public GraphQL API (v2): a mod's details and its files, without an API key.

Used by the nexus_files tool, so Claude can find the file_id that download_mod needs. Nothing here reads, sends
or stores a Nexus API key: the queries below only ask for public data, which the API gives without signing in.
"""

from __future__ import annotations

import datetime
import http.client
import json
import urllib.error
import urllib.request
from typing import Any

API = "https://api.nexusmods.com/v2/graphql"
ORDER = ["MAIN", "UPDATE", "OPTIONAL", "MISCELLANEOUS"]   # how Nexus's Files tab lists them
OLD = {"OLD_VERSION", "ARCHIVED", "REMOVED"}             # left out unless all=true
DESC_MAX = 200

GAME_QUERY = "query Game($domain: String!) { game(domainName: $domain) { id } }"
# legacyMods takes Int ids and modFiles takes ID ids (seen live 25 Nov 2026: one variable for both fails).
LOOKUP_QUERY = """query Lookup($game: Int!, $mod: Int!, $gameId: ID!, $modId: ID!) {
  legacyMods(ids: [{modId: $mod, gameId: $game}]) { nodes { modId name version author summary status updatedAt } }
  modFiles(modId: $modId, gameId: $gameId) { fileId name version category sizeInBytes date description }
}"""


class NexusError(Exception):
    """Nexus couldn't be asked, or didn't have what was asked for."""


def post(query: str, variables: dict[str, Any], version: str, timeout: float = 20) -> dict[str, Any]:
    """Send one GraphQL query and return its "data". No key and no cookies: public data only."""
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": f"mo2-mcp/{version}"}
    req = urllib.request.Request(API, data=body, headers=headers, method="POST")
    problem = ""
    answer: Any = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            answer = json.loads(r.read().decode("utf-8", errors="replace") or "{}")
    except urllib.error.HTTPError as e:
        problem = f"Nexus answered HTTP {e.code}"
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        problem = f"Could not reach Nexus (network): {type(e).__name__}"
    if problem:
        raise NexusError(problem)  # raised outside except: no chained context
    if not isinstance(answer, dict):
        raise NexusError("Nexus answered with something that isn't JSON data")
    errors = answer.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0].get("message") if isinstance(errors[0], dict) else errors[0]
        raise NexusError(f"Nexus: {first}")
    data = answer.get("data")
    return data if isinstance(data, dict) else {}


def game_id(domain: str, version: str) -> int:
    """Nexus's number for a game, from its domain name (e.g. skyrimspecialedition → 1704)."""
    game = post(GAME_QUERY, {"domain": domain}, version).get("game")
    raw = game.get("id") if isinstance(game, dict) else None   # a GraphQL ID: a number or its text
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    raise NexusError(f"Nexus doesn't know the game {domain!r}")


def lookup(game: int, mod_id: int, version: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The mod's details (None if Nexus has no such mod) and all its files, in one request."""
    data = post(LOOKUP_QUERY, {"game": game, "mod": mod_id, "gameId": str(game), "modId": str(mod_id)}, version)
    nodes = (data.get("legacyMods") or {}).get("nodes") or []
    node = nodes[0] if nodes and isinstance(nodes[0], dict) else None
    files = [f for f in (data.get("modFiles") or []) if isinstance(f, dict)]
    return node, files


def _size_mb(raw: Any) -> float | None:
    try:
        return round(int(raw) / 1048576, 2)
    except (TypeError, ValueError):
        return None


def _date(raw: Any) -> str | None:
    try:
        return datetime.datetime.fromtimestamp(int(raw), datetime.timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _cut(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    return text if len(text) <= DESC_MAX else text[:DESC_MAX - 1] + "…"


def _file(f: dict[str, Any]) -> dict[str, Any]:
    return {"file_id": f.get("fileId"), "name": f.get("name"), "version": f.get("version"),
            "category": f.get("category"), "size_mb": _size_mb(f.get("sizeInBytes")),
            "uploaded": _date(f.get("date")), "description": _cut(f.get("description"))}


def _rank(f: dict[str, Any]) -> tuple[int, int]:
    cat = f.get("category")
    try:
        when = int(f.get("date") or 0)
    except (TypeError, ValueError):
        when = 0
    return (ORDER.index(cat) if cat in ORDER else len(ORDER), -when)


def shape(domain: str, mod_id: int, node: dict[str, Any] | None, files: list[dict[str, Any]],
          installed: list[dict[str, Any]], show_all: bool) -> dict[str, Any]:
    """The tool's answer: the mod, its files in Files-tab order (old ones hidden unless show_all) and the
    installed MO2 mods from this Nexus page."""
    if node is None and not files:
        raise NexusError(f"No Nexus mod {mod_id} for {domain}")
    node = node or {}
    kept = [f for f in files if show_all or f.get("category") not in OLD]
    return {
        "mod": {"mod_id": mod_id, "name": node.get("name"), "version": node.get("version"), "author": node.get("author"),
                "summary": node.get("summary"), "status": node.get("status"), "updated": node.get("updatedAt"),
                "url": f"https://www.nexusmods.com/{domain}/mods/{mod_id}"},
        "files": [_file(f) for f in sorted(kept, key=_rank)],
        "hidden_old": len(files) - len(kept),
        "installed": installed,
    }
