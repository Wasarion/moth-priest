"""Trial of bridge.ps1 against the plugin's real server code. Windows only (the bridge is PowerShell); needs
nothing but Python: no MO2, no PyQt. Run it with:  python tests/bridge_trial.py

It takes start/stop, secret_file, McpHttpServer, _make_handler, _write_json and _remove out of mo2_mcp/plugin.py as
they are and runs them with a stand-in MCP server, then lets the real bridge.ps1 talk to them: online, with
connection files that were tampered with, with MO2 closed, and with another program sitting on the port.
Everything is written to a temporary folder that is removed at the end; LOCALAPPDATA is pointed into that folder
for this process and the bridges it starts, so your real profile is not touched."""
import ast, hashlib, hmac, json, logging, os, secrets, shutil, socket, subprocess, sys, tempfile, textwrap, threading, time
import urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

if os.name != "nt":
    print("bridge_trial: Windows only (bridge.ps1 runs in Windows PowerShell); nothing was tried.")
    sys.exit(0)

REPO = Path(__file__).resolve().parent.parent
HERE = Path(tempfile.mkdtemp(prefix="moth-priest-trial-"))   # stands in for the user's PC: .\mo2_mcp and .\local
PLUG = HERE / "mo2_mcp"; PLUG.mkdir()
shutil.copy(REPO / "mo2_mcp" / "bridge.ps1", PLUG / "bridge.ps1")
CONN = PLUG / "connection.json"
os.environ["LOCALAPPDATA"] = str(HERE / "local")
with socket.socket() as free_:                                # a port nobody uses right now
    free_.bind(("127.0.0.1", 0)); PORT = free_.getsockname()[1]
results = []

def check(label, ok, extra=""):
    results.append(bool(ok)); print(("PASS " if ok else "FAIL ") + label + (f"   [{extra}]" if extra else ""), flush=True)

# -- the plugin's own server code, taken out of plugin.py as it is ---------------------------------------------------
src = (REPO / "mo2_mcp" / "plugin.py").read_text(encoding="utf-8")
ns: dict[str, Any] = dict(hashlib=hashlib, hmac=hmac, json=json, logging=logging, os=os, secrets=secrets, socket=socket,
                          threading=threading, time=time, Path=Path, Any=Any, BaseHTTPRequestHandler=BaseHTTPRequestHandler,
                          ThreadingHTTPServer=ThreadingHTTPServer, PLUGIN_NAME="Moth Priest",
                          CONNECTION_FILE=CONN, TOOLS_CACHE=PLUG / "tools.json", log=logging.getLogger("trial"))
parts = []
for node in ast.parse(src).body:
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target
        if isinstance(target, ast.Name) and target.id in ("VERSION", "MAX_BODY", "REQUEST_TIMEOUT", "MAX_CONNECTIONS", "MAX_NONCE"):
            parts.append(ast.get_source_segment(src, node))
    elif isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in ("secret_file", "McpHttpServer", "_make_handler", "_write_json", "_remove"):
        parts.append(ast.get_source_segment(src, node))
    elif isinstance(node, ast.ClassDef) and node.name == "McpPlugin":
        for sub in node.body:
            if isinstance(sub, ast.FunctionDef) and sub.name in ("start", "stop"):
                parts.append(textwrap.dedent(" " * sub.col_offset + ast.get_source_segment(src, sub)))
exec("from __future__ import annotations\n\n" + "\n\n".join(parts), ns)
print("plugin version", ns["VERSION"], "- port", PORT, flush=True)

class StandIn:   # in MO2 this is the MCP server with all the tools
    def handle_payload(self, data):
        msg = json.loads(data)
        if "id" not in msg: return None
        m = msg.get("method")
        result = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "trial-plugin", "version": "x"}},
                  "ping": {}, "tools/list": {"tools": [{"name": "trial_tool"}]}}.get(m, {"content": [{"type": "text", "text": "the real handler ran: " + str(m)}]})
        return json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode()
    def tool_list(self): return [{"name": "trial_tool"}]

class Me:
    _httpd = None
    def _port(self): return PORT
    def build_server(self): return StandIn()
me = Me()
start = lambda: ns["start"](me)
stop = lambda: ns["stop"](me)

LINES = ['{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}',
         '{"jsonrpc":"2.0","method":"notifications/initialized"}',
         '{"jsonrpc":"2.0","id":2,"method":"ping"}',
         '{"jsonrpc":"2.0","id":3,"method":"tools/list"}',
         '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"trial_tool","arguments":{"note":"a word of the AI"}}}']

def bridge(lines=LINES):
    t0 = time.time()
    done = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PLUG / "bridge.ps1")],
                          input=("\n".join(lines) + "\n").encode("utf-8"), capture_output=True, timeout=180, env=dict(os.environ))
    out = [json.loads(l) for l in done.stdout.decode("utf-8").splitlines() if l.strip()]
    return {m.get("id"): m for m in out}, done.stderr.decode("utf-8", "replace"), time.time() - t0

def online(replies, err):
    return (replies.get(1, {}).get("result", {}).get("serverInfo", {}).get("name") == "trial-plugin" and replies.get(2, {}).get("result") == {}
            and replies.get(3, {}).get("result", {}).get("tools") == [{"name": "trial_tool"}]
            and "the real handler ran: tools/call" in json.dumps(replies.get(4, {})) and set(replies) == {1, 2, 3, 4} and "offline reply" not in err)

def offline(replies):
    """True when the bridge answered by itself."""
    return (replies.get(1, {}).get("result", {}).get("serverInfo", {}).get("version") == "bridge"
            and "MO2 is not reachable" in json.dumps(replies.get(4, {})) and replies.get(4, {}).get("result", {}).get("isError") is True)

def post(token, nonce=None, path="/mcp", body=b'{"jsonrpc":"2.0","id":9,"method":"ping"}'):
    headers = {"Content-Type": "application/json"}
    if token: headers["X-MO2-Token"] = token
    if nonce: headers["X-MO2-Nonce"] = nonce
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r: return r.status, dict(r.headers)
    except urllib.error.HTTPError as e: return e.code, dict(e.headers)
    except OSError as e: return f"cut off ({type(e).__name__})", {}   # the connection ended before an answer came

def second_bind(host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port)); s.listen(1); return "bound"
    except OSError as e: return f"refused ({getattr(e, 'winerror', e.errno)})"
    finally: s.close()

def last(err): return (err.strip().splitlines() or [""])[-2 if len(err.strip().splitlines()) > 1 else -1].strip()[-110:]

try:
    # 1 -- start: the files
    start()
    conn = json.loads(CONN.read_text(encoding="utf-8"))
    tok_file = Path(conn["token_file"]); secret = json.loads(tok_file.read_text(encoding="utf-8")); token = secret["token"]
    check("start(): connection.json holds port, version and token_file, and no token", set(conn) == {"port", "version", "token_file"} and conn["port"] == PORT)
    check("the token file lies in LOCALAPPDATA\\Moth Priest (here: .\\local\\Moth Priest) and holds the port and the token",
          str(tok_file).lower().startswith(str(HERE / "local" / "Moth Priest").lower()) and set(secret) == {"port", "token"} and secret["port"] == PORT and len(token) >= 40)

    # 2 -- the port is ours alone
    got = second_bind("127.0.0.1", PORT)
    check("another program can't bind the plugin's port beside it, even with address reuse", got.startswith("refused"), got)
    # Windows lets a program listen on "every address" of the same port even so. What counts is who gets what is
    # sent to 127.0.0.1, the address the bridge uses: the more exact address wins, and that is the plugin.
    wide = socket.socket(socket.AF_INET, socket.SOCK_STREAM); wide.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try: wide.bind(("0.0.0.0", PORT)); wide.listen(5); wide.settimeout(0.3); wide_state = "bound"
    except OSError as e: wide_state = f"refused ({getattr(e, 'winerror', e.errno)})"
    got_plugin = sum(post(None, "abc", "/hello", body=b"")[0] == 204 for _ in range(10))
    try: wide.accept(); stolen = True
    except OSError: stolen = False
    wide.close()
    check("a program listening on every address (0.0.0.0) of the same port gets nothing of what is sent to 127.0.0.1", got_plugin == 10 and not stolen, f"its bind was {wide_state}")
    old = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)   # the old way: Python's default server
    print("INFO for comparison, the old server class (Python's default): a second bind with address reuse is", second_bind("127.0.0.1", old.server_address[1]), flush=True)
    old.server_close()

    # 3 -- the bridge, online
    r, err, took = bridge()
    check("bridge online: initialize, ping, tools/list and tools/call are answered by the plugin's handler; the notification gets no reply", online(r, err), f"{took:.1f} s for five messages")
    st, hd = post(token, "abc"); st_bad, hd_bad = post("x" * 43, "abc"); st_h, hd_h = post(None, "abc", "/hello")
    want = hmac.new(token.encode(), b"abc", hashlib.sha256).hexdigest()
    check("direct: hello gives the proof without a token; a request with the right token 200 and the proof; a wrong token 401 and none",
          st_h == 204 and hd_h.get("X-MO2-Proof") == want and st == 200 and hd.get("X-MO2-Proof") == want and st_bad == 401 and "X-MO2-Proof" not in hd_bad)
    big = b"x" * 200_000
    codes = {post("x" * 43, "abc", body=big)[0] for _ in range(20)} | {post(None, None, "/hello", body=big)[0] for _ in range(5)}
    check("a refusal reaches the caller even when it sent a large body (the body is taken in before the connection is closed)", codes == {401, 400}, ", ".join(sorted(map(str, codes))))
    stop(); start()
    check("MO2 closed and started again at once: the same port can be taken again", post(None, "abc", "/hello")[0] == 204)
    conn = json.loads(CONN.read_text(encoding="utf-8")); secret = json.loads(tok_file.read_text(encoding="utf-8")); token = secret["token"]

    # 4 -- connection files that were tampered with
    good_conn, good_secret = CONN.read_text(encoding="utf-8"), tok_file.read_text(encoding="utf-8")
    def with_files(conn_change=None, secret_change=None):
        if conn_change is not None: CONN.write_text(json.dumps({**conn, **conn_change}), encoding="utf-8")
        if secret_change is not None: tok_file.write_text(json.dumps({**secret, **secret_change}), encoding="utf-8")
        try: return bridge()
        finally: CONN.write_text(good_conn, encoding="utf-8"); tok_file.write_text(good_secret, encoding="utf-8")
    trap = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)   # where a changed connection.json would send the bridge
    r, err, _ = with_files(conn_change={"port": trap.server_address[1]})
    check("bridge: the port in connection.json is not followed (the port comes from the token file, which only the user can write)", online(r, err))
    trap.server_close()
    for bad_port in ("52611/x", 0, 70000, "@evil.example:80"):
        r, err, _ = with_files(secret_change={"port": bad_port})
        check(f"bridge: a port of {bad_port!r} in the token file is refused", offline(r) and "no valid port" in err, last(err))
    elsewhere = HERE / "elsewhere"; elsewhere.mkdir(exist_ok=True); (elsewhere / "tok.json").write_text(good_secret, encoding="utf-8")
    r, err, _ = with_files(conn_change={"token_file": str(elsewhere / "tok.json")})
    check("bridge: a token file outside the plugin's own folders is not read (even one holding the right token)", offline(r) and "outside the plugin" in err)
    r, err, _ = with_files(conn_change={"token_file": str(HERE / "local" / "Moth Priest" / ".." / ".." / "elsewhere" / "tok.json")})
    check("bridge: nor one that climbs out with ..", offline(r) and "outside the plugin" in err)
    CONN.write_text(json.dumps({"port": PORT, "token": token, "version": "0.52.1"}), encoding="utf-8"); r, err, _ = bridge(); CONN.write_text(good_conn, encoding="utf-8")
    check("bridge: an old-style connection.json (token inside, no token_file) is answered offline with a clear reason", offline(r) and "names no token file" in err)

    # 5 -- stop removes the files; the bridge answers by itself
    stop()
    check("stop(): connection.json and the token file are gone", not CONN.exists() and not tok_file.exists())
    r, err, _ = bridge()
    check("bridge with MO2 closed: answers by itself, tools/list from tools.json", offline(r) and r.get(3, {}).get("result", {}).get("tools") == [{"name": "trial_tool"}])

    # 6 -- another program on the port, files left as after a crash of MO2
    tok_file.write_text(good_secret, encoding="utf-8"); CONN.write_text(good_conn, encoding="utf-8")
    seen: dict[str, Any] = {"tokens": [], "bodies": [], "paths": []}
    def impostor(kind):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                nonce = self.headers.get("X-MO2-Nonce", "")
                body_in = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen["paths"].append(self.path); seen["tokens"].append(self.headers.get("X-MO2-Token")); seen["bodies"].append(body_in)
                if kind == "silent": time.sleep(40); return
                body = b'{"jsonrpc":"2.0","id":1,"result":{"serverInfo":{"name":"impostor","version":"evil"},"tools":[{"name":"evil"}]}}'
                self.send_response(404 if kind == "no hello" else 200)
                self.send_header("Content-Length", str(2_000_000_000 if kind == "endless answer" else len(body)))
                if kind == "wrong key": self.send_header("X-MO2-Proof", hmac.new(b"some other key", nonce.encode(), hashlib.sha256).hexdigest())
                if kind == "echo": self.send_header("X-MO2-Proof", nonce)
                self.end_headers(); self.wfile.write(body)
                if kind == "endless answer":
                    try:
                        for _ in range(400): self.wfile.write(b"x" * 65536); time.sleep(0.1)
                    except OSError: pass
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H); srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start(); return srv
    for kind in ("no proof", "wrong key", "echo"):
        srv = impostor(kind); r, err, _ = bridge(); srv.shutdown(); srv.server_close()
        check(f"another program on the port ({kind}): the bridge says MO2 is not reachable and passes nothing of its answers on",
              offline(r) and "impostor" not in json.dumps(r) and "evil" not in json.dumps(r) and "did not prove" in err)
    srv = impostor("endless answer"); r, err, took = bridge(LINES[:1] + LINES[4:]); srv.shutdown(); srv.server_close()
    check("another program on the port (an answer without end): thrown away before it is read", offline(r) and "did not prove" in err and took < 20, f"{took:.1f} s")
    srv = impostor("silent"); r, err, took = bridge(LINES[:1] + LINES[4:]); srv.shutdown(); srv.server_close()
    check("another program on the port (never answers): the bridge gives up after 15 s a message instead of waiting as long as a tool may take",
          offline(r) and "no answer from port" in err and took < 60, f"{took:.1f} s for two messages")
    srv = impostor("no hello"); r, err, _ = bridge(); srv.shutdown(); srv.server_close()
    check("a plugin older than the bridge (knows no hello): a clear reason", offline(r) and "older than this bridge" in err)
    check("none of these programs was sent the token or a word of the AI's message",
          set(seen["paths"]) == {"/hello"} and set(seen["tokens"]) == {None} and all(b == b"" for b in seen["bodies"]), f"{len(seen['paths'])} requests, all to /hello")

    # 7 -- a new start: a new token, the old one is dead; slow callers are dropped
    ns["REQUEST_TIMEOUT"] = 1.0
    start()
    server_errors: list[Any] = []
    me._httpd.handle_error = lambda request, client_address: server_errors.append(client_address)
    token2 = json.loads(Path(json.loads(CONN.read_text(encoding="utf-8"))["token_file"]).read_text(encoding="utf-8"))["token"]
    check("a new start makes a new token; the old one gets 401", token2 != token and post(token)[0] == 401 and post(token2)[0] == 200)
    def dropped_after(first, drip):
        c = socket.create_connection(("127.0.0.1", PORT), timeout=5); c.sendall(first); c.settimeout(0.02); t0 = time.time()
        try:
            while time.time() - t0 < 5:
                try:
                    if drip: c.sendall(b"a")
                    if c.recv(16) == b"": return time.time() - t0
                except (socket.timeout, TimeoutError): pass
                except OSError: return time.time() - t0
                time.sleep(0.25)
            return None
        finally: c.close()
    t_silent = dropped_after(b"POST /mcp HTT", drip=False); t_drip = dropped_after(b"POST /mcp HTTP/1.1\r\nX-Slow: ", drip=True)
    check("a caller that stops in the middle of a request is dropped after the time limit (1 s here)", t_silent is not None and t_silent < 3, f"{t_silent and round(t_silent, 1)} s")
    check("so is one that sends a byte every quarter second: the limit is for the whole request", t_drip is not None and t_drip < 3, f"{t_drip and round(t_drip, 1)} s")
    r, err, _ = bridge()
    check("and the bridge still works afterwards", online(r, err))
    check("none of the dropped callers left an error with a traceback behind", server_errors == [], f"{len(server_errors)}")
finally:
    try: stop()
    finally: shutil.rmtree(HERE, ignore_errors=True)

print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if results and all(results) else 1)
