"""Minimal MCP (Model Context Protocol) server core: JSON-RPC 2.0, tools only.

No MO2 dependency, so it can be tested outside Mod Organizer.
"""

from __future__ import annotations

import json
import logging
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable

from . import fileerrors
from .activity import Activity

log = logging.getLogger("mo2_mcp")

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


class ToolError(Exception):
    """An expected failure, reported to the model as a tool result with isError=true."""


class Declined(ToolError):
    """The user said no in MO2. The model gets it like any ToolError (nothing was done, here is why); in MO2 it
    is shown as the user's own choice, not as a failure."""


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def shown(value: object, limit: int = 200) -> str:
    """Text that came from the AI (an argument, a name) or from a file, made safe to show in a question window:
    line breaks and tabs become visible marks, other control and direction characters a replacement mark, and
    long text is cut with a count. Without this, such text could fake a line of the question or push its real
    lines off the screen."""
    text = str(value)
    out = []
    for ch in text[:limit]:
        if ch in "\r\n":
            out.append("⏎")
        elif ch == "\t":
            out.append("␣")
        elif unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp"):
            out.append("\ufffd")
        else:
            out.append(ch)
    cut = f"… ({len(text) - limit} more characters)" if len(text) > limit else ""
    return "".join(out) + cut


@dataclass
class Ask:
    """A question MO2 puts to the user before a tool acts (questionui.py shows it).
    title: the window's title. headline: what is asked, in a few words ("Start xEdit?"). intro: one line saying
    who asks what. rows: the details as (name, value) pairs; a value that comes from the AI or from a file goes
    through shown() first. note: a closing line. again: the text of a tick box "Don't ask again ...", or "" when
    the question must be asked every time; `remember` is called when the user says yes with the box ticked."""
    title: str
    headline: str
    intro: str = ""
    rows: list[tuple[str, str]] = field(default_factory=list)
    note: str = ""
    again: str = ""
    remember: Callable[[], None] | None = None

    @property
    def text(self) -> str:
        """The whole question as plain text."""
        lines = [self.headline] + ([self.intro] if self.intro else []) + [""]
        lines += [f"{name}: {value}" for name, value in self.rows]
        if self.note:
            lines += ["", self.note]
        return "\n".join(lines)


@dataclass
class Tool:
    name: str
    description: str
    properties: dict[str, Any]
    handler: Callable[[dict[str, Any]], Any]
    required: list[str] = field(default_factory=list)
    writes: bool = False          # changes MO2 state
    main_thread: bool = True      # must run on MO2's GUI thread
    timeout: float = 60.0         # seconds to wait for the GUI thread
    destructive: bool = False
    backs_up: bool = False        # back up the profile's lists and INIs first (see backups.py)
    on_fomod: bool = False        # may run while MO2's FOMOD window is open (it drives that window)
    while_open: bool = False      # may run while the game or a tool is open: it only adds files of its own
    open_world: bool = False      # reaches outside this PC (a website): never marked read-only; uploads ask the user first
    sends: bool = False           # uploads the user's files to a website (refused in read-only mode, like a change)
    # The question to put to the user in MO2 before this call runs, or None when none is needed. Called on MO2's
    # thread; may raise ToolError for arguments that are wrong anyway. Not called for a dry run.
    ask: Callable[[dict[str, Any]], Ask | None] | None = None

    def schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": self.properties,
                "required": self.required,
                "additionalProperties": False,
            },
            "annotations": {
                "readOnlyHint": not self.writes and not self.open_world,
                "destructiveHint": self.destructive,
                "openWorldHint": self.open_world,
            },
        }


_JSON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "array": (list,),
    "object": (dict,),
}


def _check_args(tool: Tool, args: dict[str, Any]) -> None:
    for key in tool.required:
        if key not in args:
            raise RpcError(INVALID_PARAMS, f"{tool.name}: missing required argument '{key}'")
    for key, value in args.items():
        spec = tool.properties.get(key)
        if spec is None:
            raise RpcError(INVALID_PARAMS, f"{tool.name}: unknown argument '{key}'")
        expected = _JSON_TYPES.get(spec.get("type", ""))
        if expected is None:
            continue
        ok = isinstance(value, expected)
        if spec["type"] in ("integer", "number") and isinstance(value, bool):
            ok = False
        if not ok:
            raise RpcError(INVALID_PARAMS, f"{tool.name}: argument '{key}' must be {spec['type']}")


class McpServer:
    """Turns JSON-RPC messages into tool calls.

    `executor(tool, args)` decides how a tool runs (thread, guards); the default
    just calls the handler.
    """

    def __init__(
        self,
        name: str,
        version: str,
        tools: list[Tool],
        instructions: str = "",
        executor: Callable[[Tool, dict[str, Any]], Any] | None = None,
        activity: Activity | None = None,
    ):
        self.name = name
        self.version = version
        self.instructions = instructions
        self.tools = {t.name: t for t in tools}
        self.executor = executor or (lambda tool, args: tool.handler(args))
        self.activity = activity  # records every call for the status light

    def tool_list(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self.tools.values()]

    # -- transport entry point ------------------------------------------------
    def handle_payload(self, data: bytes) -> bytes | None:
        try:
            message = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            return _dump(_error(None, PARSE_ERROR, f"Parse error: {e}"))
        if isinstance(message, list):
            if not message:  # JSON-RPC: an empty batch is an invalid request, answered with one error
                return _dump(_error(None, INVALID_REQUEST, "Invalid request: empty batch"))
            replies = [r for r in (self.handle(m) for m in message) if r is not None]
            return _dump(replies) if replies else None
        reply = self.handle(message)
        return _dump(reply) if reply is not None else None

    def handle(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, INVALID_REQUEST, "Invalid request")
        if "method" not in message:
            return None  # a response to something we never send; ignore
        is_notification = "id" not in message
        msg_id = message.get("id")
        params = message.get("params") or {}
        try:
            if not isinstance(params, dict):
                raise RpcError(INVALID_PARAMS, "params must be an object")
            result = self._dispatch(str(message["method"]), params)
        except RpcError as e:
            return None if is_notification else _error(msg_id, e.code, str(e))
        except Exception as e:  # noqa: BLE001 - never let the server die
            log.exception("MCP request failed")
            return None if is_notification else _error(msg_id, INTERNAL_ERROR, f"{type(e).__name__}: {e}")
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    # -- methods --------------------------------------------------------------
    def _dispatch(self, method: str, params: dict[str, Any]) -> Any:
        if method == "initialize":
            requested = params.get("protocolVersion")
            version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            result: dict[str, Any] = {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": self.version},
            }
            if self.instructions:
                result["instructions"] = self.instructions
            return result
        if method.startswith("notifications/"):
            return {}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.tool_list()}
        if method == "tools/call":
            return self._call_tool(params)
        raise RpcError(METHOD_NOT_FOUND, f"Method not found: {method}")

    def _call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        tool = self.tools.get(name) if isinstance(name, str) else None
        if tool is None:
            raise RpcError(INVALID_PARAMS, f"Unknown tool: {name}")
        args = params.get("arguments") or {}
        call_id = self.activity.start(tool.name, args if isinstance(args, dict) else {}) if self.activity else 0
        ok, result = False, "the call stopped unexpectedly"
        try:
            ok, result, reply = self._run_tool(tool, args)
            return reply
        finally:  # also when something unexpected escapes, so the light never stays on "working"
            if self.activity:
                self.activity.finish(call_id, ok, str(result) if isinstance(result, Declined) else result,
                                     declined=isinstance(result, Declined))

    def _run_tool(self, tool: Tool, args: Any) -> tuple[bool, Any, dict[str, Any]]:
        """(ok, the value or the error text, the MCP reply)."""
        def failed(text: str) -> tuple[bool, Any, dict[str, Any]]:
            return False, text, {"content": [{"type": "text", "text": text}], "isError": True}
        try:
            if not isinstance(args, dict):
                raise RpcError(INVALID_PARAMS, "arguments must be an object")
            _check_args(tool, args)
        except RpcError as e:
            # Bad arguments are a tool error the model can see and fix, not a protocol error.
            return failed(str(e))
        try:
            value = self.executor(tool, args)
        except Declined as e:  # the model reads it as an error; the record keeps that it was the user's No
            return False, e, failed(str(e))[2]
        except ToolError as e:
            return failed(str(e))
        except OSError as e:  # a file the tool didn't expect trouble with: in plain words, without its folder path
            name = f"'{str(e.filename).replace(chr(92), '/').rsplit('/', 1)[-1]}'" if e.filename else "a file"
            log.warning(f"tool {tool.name}: {type(e).__name__} {e.errno} on {name}")
            return failed(f"{tool.name} could not use {name}: {fileerrors.describe(e)}.")
        except Exception as e:  # noqa: BLE001
            log.exception(f"tool {tool.name} failed")
            return failed(f"{type(e).__name__}: {e}")
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
        return True, value, {"content": [{"type": "text", "text": text}], "isError": False}


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _dump(obj: Any) -> bytes:
    # One line, no raw newlines: the stdio bridge frames messages by line.
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
