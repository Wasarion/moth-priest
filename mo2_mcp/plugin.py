"""MO2 plugin: serves MO2's tools to an AI app over MCP on 127.0.0.1 only."""

from __future__ import annotations

import errno
import hmac
import json
import logging
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import mobase
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QMainWindow, QMessageBox

from .activity import Activity
from .invoker import MainThreadInvoker
from . import dialogs, fomod, menusui, statusui
from .mcp import McpServer, Tool, ToolError
from .procs import RunTracker
from .tools import Mo2Tools
from .tools_base import PLUGIN_NAME

# MO2's log handler prints the raw message without %-formatting, so log with f-strings.
log = logging.getLogger("mo2_mcp")

VERSION = "0.51.0"
HERE = Path(__file__).resolve().parent
CONNECTION_FILE = HERE / "connection.json"   # port + token, read by bridge.ps1
TOOLS_CACHE = HERE / "tools.json"            # tool list for the bridge while MO2 is closed
MAX_BODY = 1 << 20

INSTRUCTIONS = """Controls the user's running Mod Organizer 2 instance.
- Read before you change: get_status, list_mods, list_plugins.
- Mod priority 0 is the top of the left pane; higher priority wins file conflicts.
- Never install a mod unless the user approved that exact archive in chat. MO2 also asks them to confirm.
- Never download a Nexus file (download_mod) unless the user approved that exact file in chat.
- FOMOD installs: install_mod comes back when MO2's FOMOD window opens. Show the user the page and propose options; never choose an option the user didn't approve in chat. Then call fomod with select/unselect/action, page by page, and finish with action "install".
- Changes are refused while a window is open in MO2 (Settings, an install question, a FOMOD installer); the error names it. Ask the user to answer or close it.
- Never call share_load_order unless the user approved the list name, private or public, and the files in chat: it publishes their load order on Load Order Library.
- Changes are refused while a program started with run_executable is still running.
- Before most changes the plugin backs up the profile's lists and INIs; the answer names it in _backup. backups lists them and compare shows what changed since one. Restoring is the user's job, with MO2 closed.
- After xEdit, DynDOLOD, Nemesis/Pandora etc. write output, refresh (wait_for_run does it for you)."""


CONFIRM_TITLE = "Moth Priest – install mod?"  # the Yes/No box install_mod shows
DIALOG_CHECK_TIMEOUT = 60.0  # seconds to wait for MO2's thread before a change (it can be busy: profile switch, refresh)


def _server_error(e: OSError, port: int) -> str:
    """Why the server could not start, short enough for the status light."""
    if e.errno in (errno.EADDRINUSE, 10048):  # 10048: WSAEADDRINUSE
        return f"port {port} in use"
    if e.errno in (errno.EACCES, 10013):  # 10013: WSAEACCES, e.g. a port Windows keeps for itself
        return f"port {port} blocked"
    return str(e)


def _refuse_if_dialog(title: str) -> None:
    if title:
        raise ToolError(f"A window is open in MO2 (\"{title}\"): answer or close it first, then try again. Nothing was changed.")


class McpPlugin(mobase.IPlugin):
    def __init__(self) -> None:
        super().__init__()
        self._organizer: mobase.IOrganizer | None = None
        self._main_window: QMainWindow | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self._invoker: MainThreadInvoker | None = None
        self._runs = RunTracker()
        self._tools: Mo2Tools | None = None
        self._activity = Activity()  # every tool call, for the status light and the Moth Priest tab
        self._status: statusui.StatusUi | None = None
        self._menus: menusui.MenusUi | None = None
        self._hotkeys: menusui.HotkeysUi | None = None

    # -- IPlugin -----------------------------------------------------------------
    def name(self) -> str:
        return PLUGIN_NAME

    def author(self) -> str:
        return "Wasarion"

    def description(self) -> str:
        return ("Lets an AI assistant that speaks MCP (the Claude desktop app, for one) see and use MO2 through a local "
                "bridge (127.0.0.1 only).")

    def version(self) -> mobase.VersionInfo:
        return mobase.VersionInfo(VERSION)

    def settings(self) -> list[mobase.PluginSetting]:
        return [
            mobase.PluginSetting("port", "Local TCP port (127.0.0.1) for the MCP bridge", 52525),
            mobase.PluginSetting("extra_instructions", "Extra text appended to the instructions the AI client receives (e.g. your build's rules)", ""),
            mobase.PluginSetting("papyrus_analyzer", "Full path of papyrus_analyzer.exe for decompile_papyrus and lint_papyrus (leave empty to look in a 'Papyrus Analyzer' folder beside MO2's program folder)", ""),
            mobase.PluginSetting("lol_token", "Load Order Library API token for share_load_order (leave empty for anonymous uploads). Never shown to the AI.", ""),
        ]

    def init(self, organizer: mobase.IOrganizer) -> bool:
        self._organizer = organizer
        self._invoker = MainThreadInvoker()
        organizer.onUserInterfaceInitialized(self._on_ui)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.stop)
        try:
            self.start()
        except OSError as e:
            log.error(f"Moth Priest: could not start server: {e}")
            self._activity.server_error = _server_error(e, self._port())
        return True

    # -- server ------------------------------------------------------------------
    def _on_ui(self, window: QMainWindow) -> None:
        self._main_window = window
        try:
            self._status = statusui.StatusUi(window, self._activity, self._waits, VERSION, self._port())
        except Exception as e:  # noqa: BLE001 — the light is a nicety; the tools must keep working
            log.error(f"Moth Priest: status light not shown: {e}")
        try:
            assert self._organizer is not None and self._invoker is not None
            beside = self._status.dock if self._status is not None else None
            self._menus = menusui.MenusUi(window, self._scan_menus, self._invoker.post, beside)
            self._hotkeys = menusui.HotkeysUi(window, self._scan_hotkeys, self._invoker.post, beside)
            tabs = [self._menus, self._hotkeys]

            def stale(*_: Any) -> None:
                for tab in tabs:
                    tab.mark_stale()
            mods, plugins = self._organizer.modList(), self._organizer.pluginList()
            mods.onModStateChanged(stale)
            mods.onModInstalled(stale)
            mods.onModRemoved(stale)
            plugins.onPluginStateChanged(stale)
            plugins.onRefreshed(stale)
            self._organizer.onProfileChanged(stale)
        except Exception as e:  # noqa: BLE001 — the tabs are a nicety too
            log.error(f"Moth Priest: Menus/Hotkeys tabs not shown: {e}")

    def _scan_menus(self) -> dict[str, Any]:
        """The Menus tab's check (worker thread): check_menus, not counted as a tool call."""
        if self._tools is None:
            raise RuntimeError("the Moth Priest server isn't running (see MO2's log)")
        return self._tools.check_menus({})

    def _scan_hotkeys(self) -> dict[str, Any]:
        """The Hotkeys tab's check (worker thread): check_hotkeys with the game's own keys."""
        if self._tools is None:
            raise RuntimeError("the Moth Priest server isn't running (see MO2's log)")
        return self._tools.check_hotkeys({"game_controls": True})

    def _waits(self) -> tuple[str, str]:
        """For the light: (what waits for the user, what the AI has running). GUI thread."""
        busy = self._runs.active()
        running = busy[0].title if busy else ""
        title = dialogs.open_dialog()
        if title == CONFIRM_TITLE:
            return "install question", running
        install = self._tools.installs.running() if self._tools is not None else None
        if install is None:
            return "", running
        if fomod.find() is not None:
            return "FOMOD installer", running
        if title and not fomod.progress_open():  # e.g. MO2's name or merge question
            return f"\"{title}\" window", running
        return "", running or f"install of {os.path.basename(install.archive)}"  # extracting or copying files

    def _confirm_install(self, archive: str, name: str) -> bool:
        text = f"The AI wants to install:\n\n{os.path.basename(archive)}"
        if name:
            text += f"\n\nas \"{name}\""
        answer = QMessageBox.question(
            self._main_window, CONFIRM_TITLE, text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _execute(self, tool: Tool, args: dict[str, Any]) -> Any:
        if tool.writes:
            busy = self._runs.active()
            if busy:
                raise ToolError(f"{busy[0].title} (run {busy[0].id}) is still running. Wait for it with wait_for_run first.")
        if tool.writes:
            assert self._invoker is not None
            installing = self._tools.installs.running() if self._tools is not None else None
            if installing and not tool.on_fomod:
                raise ToolError(f"An install is in progress (install {installing.id}, "
                                f"{os.path.basename(installing.archive)}): finish it with fomod or wait_for_install "
                                "first, or the user finishes or cancels it in MO2. Nothing was changed.")
            budget = min(tool.timeout, DIALOG_CHECK_TIMEOUT)
            try:
                title, on_fomod_window = self._invoker.invoke(lambda: (dialogs.open_dialog(), fomod.find() is not None),
                                                              budget)
            except TimeoutError:
                raise ToolError(f"MO2 is busy and did not answer within {budget:.0f} s. Nothing was changed; try again "
                                "in a moment.") from None
            if not (tool.on_fomod and (on_fomod_window or installing)):
                _refuse_if_dialog(title)  # fomod checks the window itself during an install (progress, other windows)
        backup = ""
        if tool.backs_up and not args.get("dry_run") and self._tools is not None:
            backup = self._tools.backup_now(tool.name)
        if not tool.main_thread:
            result = tool.handler(args)
        else:
            assert self._invoker is not None

            def job() -> Any:
                if tool.writes:  # again in the same GUI-thread job, so no window can open in between
                    _refuse_if_dialog(dialogs.open_dialog())
                return tool.handler(args)
            result = self._invoker.invoke(job, tool.timeout)
        if backup and isinstance(result, dict):
            result = {**result, "_backup": backup}
        return result

    def build_server(self) -> McpServer:
        assert self._organizer is not None and self._invoker is not None
        tools = Mo2Tools(self._organizer, self._runs, self._confirm_install, self._invoker.invoke, lambda: self._main_window,
                         post=self._invoker.post)
        self._tools = tools
        extra = self._organizer.pluginSetting(self.name(), "extra_instructions")
        instructions = INSTRUCTIONS + (f"\n{extra.strip()}" if isinstance(extra, str) and extra.strip() else "")
        return McpServer("moth-priest", VERSION, tools.tools(), instructions, self._execute, activity=self._activity)

    def _port(self) -> int:
        assert self._organizer is not None
        setting = self._organizer.pluginSetting(self.name(), "port")
        return int(setting) if isinstance(setting, (int, str)) and str(setting).isdigit() else 52525

    def start(self) -> None:
        port = self._port()
        server = self.build_server()
        token = _load_or_create_token()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(server, token, port))
        self._httpd.daemon_threads = True
        threading.Thread(target=self._httpd.serve_forever, name="mo2-mcp", daemon=True).start()
        _write_json(CONNECTION_FILE, {"port": port, "token": token, "version": VERSION})
        _write_json(TOOLS_CACHE, server.tool_list())
        log.info(f"Moth Priest server listening on 127.0.0.1:{port}")

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None


def _make_handler(server: McpServer, token: str, port: int) -> type[BaseHTTPRequestHandler]:
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            log.debug("http: " + (format % args))

        def _send(self, code: int, body: bytes = b"") -> None:
            self.send_response(code)
            if body:
                self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            self._send(405)

        def do_POST(self) -> None:  # noqa: N802
            # Host check blocks DNS rebinding, Origin check blocks browsers, the token blocks
            # every other local program that has not read connection.json.
            if self.path != "/mcp" or self.headers.get("Host", "") not in allowed_hosts:
                return self._send(404)
            if self.headers.get("Origin"):
                return self._send(403)
            if not hmac.compare_digest(self.headers.get("X-MO2-Token", ""), token):
                return self._send(401)
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return self._send(413)
            reply = server.handle_payload(self.rfile.read(length))
            if reply is None:
                return self._send(202)
            self._send(200, reply)

    return Handler


def _load_or_create_token() -> str:
    try:
        token = json.loads(CONNECTION_FILE.read_text(encoding="utf-8"))["token"]
        if isinstance(token, str) and len(token) >= 32:
            return token
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return secrets.token_urlsafe(32)


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)
