import json, logging, os, re, shutil, struct, sys, threading, time, tempfile, urllib.request, configparser
from pathlib import Path
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mobase
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer

class Mod:
    def __init__(s,name,path,sep=False): s.n=name; s.p=path; s.sep=sep
    def name(s): return s.n
    def isSeparator(s): return s.sep
    def isOverwrite(s): return False
    def isBackup(s): return False
    def isForeign(s): return False
    def absolutePath(s): return s.p
    def version(s): return mobase.VersionInfo("1.0")
    def nexusId(s): return 42
    def url(s): return ""
    def categories(s): return ["Fixes"]
    def installationFile(s): return "x.7z"
    def comments(s): return ""
    def notes(s): return ""

class ModList:
    def __init__(s, root):
        s.order=["Extenders_separator","SKSE","Address Library","Fixes_separator","SSE Engine Fixes","Unused"]
        s.active={"SKSE","Address Library","SSE Engine Fixes"}
        s.mods={}; s.hooks=[]
        for n in s.order:
            p=os.path.join(root,n); os.makedirs(p,exist_ok=True)
            if n=="SSE Engine Fixes": open(os.path.join(p,"EngineFixes.esp"),"w").close()
            if n in ("SKSE","SSE Engine Fixes"): open(os.path.join(p,"engine.ini"),"w").close()
            if n=="SKSE": open(os.path.join(p,"skse64_loader.exe"),"w").close()
            if n=="SSE Engine Fixes":
                open(os.path.join(p,"old.esp.mohidden"),"w").close()
                os.makedirs(os.path.join(p,"Textures.mohidden","sub"),exist_ok=True)
                open(os.path.join(p,"Textures.mohidden","sub","a.dds"),"w").close()
            s.mods[n]=Mod(n,p,n.endswith("_separator"))
    def allMods(s): return list(s.order)
    def onModStateChanged(s,cb): s.hooks.append(("state",cb)); return True
    def onModInstalled(s,cb): s.hooks.append(("installed",cb)); return True
    def onModRemoved(s,cb): s.hooks.append(("removed",cb)); return True
    def allModsByProfilePriority(s, profile=None): return list(s.order)
    def getMod(s,n): return s.mods.get(n)
    def priority(s,n): return s.order.index(n)
    def state(s,n): return mobase.ModState.EXISTS | (mobase.ModState.ACTIVE if n in s.active else 0)
    def setActive(s,names,a):
        for n in names: (s.active.add if a else s.active.discard)(n)
        return len(names)
    def setPriority(s,n,p):
        s.order.remove(n); s.order.insert(p,n); return True
    def renameMod(s,mod,new):
        old=mod.name(); i=s.order.index(old); newp=os.path.join(os.path.dirname(mod.absolutePath()),new)
        os.rename(mod.absolutePath(),newp); m=Mod(new,newp,new.endswith("_separator"))
        s.order[i]=new; del s.mods[old]; s.mods[new]=m
        if old in s.active: s.active.discard(old); s.active.add(new)
        return m

class PluginList:
    def __init__(s): s.order=["Skyrim.esm","Update.esm","EngineFixes.esp"]; s.st={p:mobase.PluginState.ACTIVE for p in s.order}; s.light=set(); s.mast={}; s.hooks=[]
    def onPluginStateChanged(s,cb): s.hooks.append(("state",cb)); return True
    def onRefreshed(s,cb): s.hooks.append(("refreshed",cb)); return True
    def pluginNames(s):
        if threading.current_thread() is not threading.main_thread(): s.offthread = getattr(s, "offthread", 0) + 1
        return list(s.order)
    def priority(s,n): return s.order.index(n)
    def loadOrder(s,n): return s.order.index(n) if s.st[n]==mobase.PluginState.ACTIVE else -1
    def state(s,n): return s.st[n]
    def setState(s,n,v): s.st[n]=v
    save = None
    def setPriority(s,n,p):
        s.order.remove(n); s.order.insert(p,n)
        if s.save: s.save()  # like MO2: a move saves the lists, setState does not
        return True
    def isMasterFlagged(s,n): return n.endswith(".esm")
    def hasMasterExtension(s,n): return n.endswith(".esm")
    def isLightFlagged(s,n): return n in s.light
    def masters(s,n): return s.mast.get(n, [])
    def hasLightExtension(s,n): return False
    def isMediumFlagged(s,n): return False
    def hasNoRecords(s,n): return False
    def origin(s,n): return getattr(s, "origins", {}).get(n) or ("data" if n.endswith(".esm") else "SSE Engine Fixes")

class Game:
    def gameName(s): return "Skyrim Special Edition"
    def gameNexusName(s): return "skyrimspecialedition"
    def binaryName(s): return "SkyrimSE.exe"
    def gameVersion(s): return "1.6.1170"
    def __init__(s, root="/tmp"): s.root = root
    def gameDirectory(s):
        from PyQt6.QtCore import QDir; return QDir(os.path.join(s.root, "game"))
    def dataDirectory(s):
        from PyQt6.QtCore import QDir; return QDir(os.path.join(s.root, "gamedata"))
    def documentsDirectory(s):
        from PyQt6.QtCore import QDir; return QDir(os.path.join(s.root, "docs"))

class Profile:
    def localSavesEnabled(s): return True
    def localSettingsEnabled(s): return True

class Org:
    def __init__(s, root):
        s.root=root; s.ml=ModList(os.path.join(root,"mods")); s.pl=PluginList(); s.refreshed=0; s.started=[]
        s.origin_order=list(s.ml.order)
        os.makedirs(os.path.join(root,"overwrite"),exist_ok=True)
        os.makedirs(os.path.join(root,"logs"),exist_ok=True)
        with open(os.path.join(root,"logs","mo_interface.log"),"w") as f:
            f.write("\n".join(f"[I] line {i}" for i in range(10))+"\n[W] plugin warning here\n")
        s.pending=[]; s.on_refresh=[]
        s.profile_name="Step"; s.manage_opened=False; s.plugin_files={}
        s.pl.save = s.save_plugins
        for prof in ("Step","Mod Dev"): os.makedirs(os.path.join(root,"profiles",prof),exist_ok=True); s.dm=DownloadManager(root)
        with open(os.path.join(root,"ModOrganizer.ini"),"w") as f:
            f.write("[customExecutables]\nsize=2\n1\\title=SSEEdit\n1\\binary=H:/Tools/SSEEdit/SSEEdit.exe\n1\\arguments=\n1\\workingDirectory=\n2\\title=LOOT\n2\\binary=H:/Tools/LOOT/LOOT.exe\n2\\arguments=\n2\\workingDirectory=\n")
    def save_plugins(s):
        folder = os.path.join(s.root,"profiles",s.profile_name); os.makedirs(folder,exist_ok=True)
        with open(os.path.join(folder,"plugins.txt"),"w",encoding="cp1252",newline="\r\n") as f:
            f.write("# This file was automatically generated by Mod Organizer.\n")
            for n in s.pl.order:
                if n not in ("Skyrim.esm","Update.esm"): f.write(("*" if s.pl.st[n]==mobase.PluginState.ACTIVE else "") + n + "\n")
    def modList(s): return s.ml
    def pluginList(s): return s.pl
    def managedGame(s): return Game(s.root)
    def profile(s): return Profile()
    def appVersion(s): return mobase.VersionInfo("2.5.2")
    def basePath(s): return s.root
    def modsPath(s): return os.path.join(s.root,"mods")
    def downloadsPath(s): return os.path.join(s.root,"downloads")
    def overwritePath(s): return os.path.join(s.root,"overwrite")
    def profileName(s): return s.profile_name
    def profilePath(s): return os.path.join(s.root,"profiles",s.profile_name)
    lol_token = ""
    papyrus_analyzer = ""
    read_only = False; ask_downloads = True; ask_programs = True
    port_setting = 52599; extra = "Follow the Step guide."
    def setPluginSetting(s,p,k,v): setattr(s, {"lol_token": "lol_token", "papyrus_analyzer": "papyrus_analyzer", "read_only": "read_only", "ask_before_downloads": "ask_downloads",
                                                "ask_before_programs": "ask_programs", "port": "port_setting", "extra_instructions": "extra",
                                                "launch_check": "ask_launch"}[k], v)
    def pluginSetting(s,p,k): return {"port": s.port_setting, "extra_instructions": s.extra, "lol_token": s.lol_token, "papyrus_analyzer": s.papyrus_analyzer,
                                      "read_only": s.read_only, "ask_before_downloads": s.ask_downloads, "ask_before_programs": s.ask_programs,
                                      "launch_check": s.ask_launch}[k]
    def onUserInterfaceInitialized(s,cb): return True
    about_to_run = []; launch_binary = None; ask_launch = True
    def onAboutToRun(s,cb): s.about_to_run.append(cb); return True
    profile_hooks = []
    def onProfileChanged(s,cb): s.profile_hooks.append(cb); return True
    def getFileOrigins(s,p):
        # Like MO2: the order of file winners is only updated on refresh (#34); enabling/disabling is seen at once.
        order = [n for n in s.origin_order if n in s.ml.order] + [n for n in s.ml.order if n not in s.origin_order]
        return [n for n in reversed(order) if n in s.ml.active and os.path.exists(os.path.join(s.ml.mods[n].absolutePath(),p))]
    def resolvePath(s,p): return s.plugin_files.get(p, "/x/"+p)
    def refresh(s,save=True):
        s.refreshed+=1; s.origin_order=list(s.ml.order)
        for n in s.pending:
            p=os.path.join(s.modsPath(),n); s.ml.order.append(n); s.ml.mods[n]=Mod(n,p,n.endswith("_separator"))
        s.pending=[]
        cbs, s.on_refresh = s.on_refresh, []
        for cb in cbs: cb()
    def onNextRefresh(s,cb,immediate=True): s.on_refresh.append(cb); return True
    def createMod(s,name):
        p=os.path.join(s.modsPath(),str(name)); os.makedirs(p); s.pending.append(str(name)); return Mod(str(name),p,str(name).endswith("_separator"))
    def startApplication(s,exe,args=[],cwd=""):
        # Like MO2: the about-to-run hooks are asked first (with the program file the title stands for).
        if s.launch_binary and not all(cb(s.launch_binary, None, "") for cb in s.about_to_run): return 0
        s.started.append(exe); return 1234
    fomod_pages = None; fomod_chosen = None
    def installMod(s,path,name=""):
        base_ = os.path.basename(path)
        if base_ == "boom.7z": raise RuntimeError("archive is broken")
        if base_.startswith("fomod"):
            from fixtures import make_fomod_dialog
            d = make_fomod_dialog(s.fomod_pages, name or "Fomod Mod"); d.setModal(True)
            ok = d.exec() == 1; s.fomod_chosen = d.chosen; d.deleteLater()
            if not ok: return None
        elif base_ != "plain.7z":
            return None
        n = name or os.path.splitext(base_)[0]
        p_ = os.path.join(s.modsPath(), n); os.makedirs(p_, exist_ok=True)
        s.ml.order.append(n); s.ml.mods[n] = Mod(n, p_)
        return s.ml.mods[n]
    def downloadManager(s): return s.dm

class DownloadManager:
    """Fake: file 1 lands after a moment (with MO2's .meta), file 3 never finishes.
    Like the real MO2, the returned id says nothing about which file in the folder it is."""
    def __init__(s, root): s.root=root; s.started=[]
    def startDownloadNexusFile(s,mod_id,file_id):
        s.started.append((mod_id,file_id))
        folder=os.path.join(s.root,"downloads")
        def land():
            name=f"Mod {mod_id}-{file_id}.7z"
            open(os.path.join(folder,name),"w").close()
            with open(os.path.join(folder,name+".meta"),"w") as f: f.write(f"[General]\nmodID={mod_id}\nfileID={file_id}\n")
        if file_id==1: QTimer.singleShot(300, land)
        return 481

class FakeBackend:
    def __init__(s): s.alive=True
    def pid_from_handle(s,h): return 999
    def open(s,pid): return 7
    def exit_code(s,h): return None if s.alive else 0
    def close(s,h): pass

# Every MO2 call the plugin makes must run on MO2's GUI thread (MO2's API is not thread-safe). Each fake MO2 object
# notes calls that come from plugin code on another thread; one check at the end fails if there were any. Calls made
# by the test itself are not counted, nor the plugin's start and stop, which MO2 calls on its GUI thread.
import collections, traceback as tb_off_
OFF_THREAD = collections.Counter()
def _guard_thread(cls):
    for name_, fn_ in list(vars(cls).items()):
        if not callable(fn_) or name_.startswith("__"):
            continue
        def wrapped(*a, _fn=fn_, _name=name_, **k):
            if threading.current_thread() is not threading.main_thread():
                ours_ = [fr for fr in tb_off_.extract_stack()[:-1] if os.sep + "mo2_mcp" + os.sep in fr.filename]
                if ours_ and not (ours_[0].filename.endswith("plugin.py") and ours_[0].name in ("start", "stop")):
                    OFF_THREAD[f"{cls.__name__}.{_name} from " + " < ".join(
                        f"{os.path.basename(fr.filename)}:{fr.lineno} {fr.name}" for fr in ours_[::-1][:3])] += 1
            return _fn(*a, **k)
        setattr(cls, name_, wrapped)
    return cls
for cls_ in (Mod, ModList, PluginList, Game, Profile, Org, DownloadManager):
    _guard_thread(cls_)

app = QApplication([]); app.setQuitOnLastWindowClosed(False)  # test dialogs are the only windows here
tmp = tempfile.mkdtemp()
from mo2_mcp import plugin as P
P.CONNECTION_FILE = P.Path(tmp)/"connection.json"; P.TOOLS_CACHE=P.Path(tmp)/"tools.json"
from mo2_mcp import keep as KEEP_
KEEP_.FILE = P.Path(tmp)/"kept.json"   # the user's own store (the Load Order Library token) goes to the test folder
from mo2_mcp.procs import RunTracker
plug = P.McpPlugin()
backend = FakeBackend(); plug._runs = RunTracker(backend)
org = Org(tmp)
assert plug.init(org)
# A stand-in for MO2's main window: its profile box behaves like MO2's on_profileBox_currentIndexChanged.
from PyQt6.QtWidgets import QMainWindow, QComboBox
win = QMainWindow(); box = QComboBox(win); box.setObjectName("profileBox")
box.addItems(["<Manage...>", "Mod Dev", "Step"]); box.setCurrentText("Step")
def on_profile(index):
    if index == 0: org.manage_opened = True
    else: org.profile_name = box.itemText(index); org.refresh()
box.currentIndexChanged.connect(on_profile)
# ...and its notifications button, which opens a modal ProblemsDialog like MO2's on_actionNotifications_triggered.
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QDialog, QTreeWidget, QTreeWidgetItem, QPushButton
from PyQt6.QtCore import Qt
notif = QAction(win); notif.setObjectName("actionNotifications"); notif.setEnabled(False)
problems_seen = {"opened": 0, "left_open": False}
def open_problems():
    problems_seen["opened"] += 1
    dlg = QDialog(win); dlg.setObjectName("ProblemsDialog")
    tree = QTreeWidget(dlg); tree.setObjectName("problemsWidget"); tree.setColumnCount(2)
    a = QTreeWidgetItem(); a.setText(0, "Files in Overwrite"); a.setData(0, Qt.ItemDataRole.UserRole, "There are <b>3</b> files in Overwrite.")
    a.setText(1, "No guided fix"); tree.addTopLevelItem(a)
    b = QTreeWidgetItem(); b.setText(0, "Missing master"); b.setData(0, Qt.ItemDataRole.UserRole, "X.esp needs Y.esm")
    tree.addTopLevelItem(b); tree.setItemWidget(b, 1, QPushButton("Fix"))
    dlg.exec()
    problems_seen["left_open"] = dlg.isVisible()
notif.triggered.connect(open_problems)
plug._confirm_install = lambda a,n: False  # simulate "No" in the dialog
# the questions MO2 asks before a download, an upload or a program: recorded, answered "yes" unless a test says otherwise
asked_q = []; answer_q = {"next": "yes"}
plug._question = lambda q: (asked_q.append((q.title, q.text, q.again)), answer_q["next"])[1]
# Nexus is never asked for real in these tests: the download question gets its names from this stand-in
from mo2_mcp import tools_install as TIQ_
nexus_names_ = {"ok": True}; real_nexus_names_ = TIQ_.InstallTools._nexus_names
TIQ_.InstallTools._nexus_names = lambda self, domain, mod_id, file_id: (("Fake Mod <b>bold</b>", "Main File, version 1.2, 3.0 MB") if nexus_names_["ok"] else ("", ""))
# rebuild server so the patched confirm is used
plug.stop(); plug.start()
conn = P.connection()   # the port and the token, as the bridge finds them
results = {}; failures=[]

def rpc(method, params=None, id_=1, token=None, host=None):
    body = {"jsonrpc":"2.0","method":method}
    if id_ is not None: body["id"]=id_
    if params is not None: body["params"]=params
    req = urllib.request.Request(f"http://127.0.0.1:{conn['port']}/mcp", data=json.dumps(body).encode(), method="POST",
        headers={"X-MO2-Token": token or conn["token"], "Content-Type":"application/json", **({"Host":host} if host else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw=r.read(); return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e: return e.code, None

def call(name, args=None):
    st, r = rpc("tools/call", {"name":name,"arguments":args or {}})
    assert st==200, st
    return r["result"]["isError"], r["result"]["content"][0]["text"]

def check(label, cond):
    print(("PASS " if cond else "FAIL ")+label); 
    if not cond: failures.append(label)

def raises(exc, fn, *a):
    try: fn(*a)
    except exc: return True
    except Exception: return False
    return False

def pure_tests():
    """Format readers that need no MO2: run before the plugin tests."""
    from mo2_mcp import lz4
    check("lz4 literals", lz4.block_decompress(bytes([0x50]) + b"hello") == b"hello")
    blk = bytes([0x35]) + b"abc" + (3).to_bytes(2, "little") + bytes([0x00])
    check("lz4 overlapping match", lz4.block_decompress(blk) == b"abcabcabcabc")
    frame = (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + len(blk).to_bytes(4, "little") + blk + bytes(4)
    check("lz4 frame", lz4.frame_decompress(frame) == b"abcabcabcabc")
    stored = (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + (5 | 0x80000000).to_bytes(4, "little") + b"plain" + bytes(4)
    check("lz4 frame stored block", lz4.frame_decompress(stored) == b"plain")
    check("lz4 bad magic", raises(ValueError, lz4.frame_decompress, b"xxxx"))
    # -- hostile files: a small file must never unpack to gigabytes inside MO2 --
    import tracemalloc, zlib as zl_
    from mo2_mcp import bsa as B_
    def peak_(fn):
        tracemalloc.start()
        try:
            try: fn(); raised = False
            except ValueError: raised = True
            return raised, tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    # one LZ4 block: a single byte, then "repeat it" about 8 million times, written in 32 KB
    bomb_blk_ = bytes([0x1F]) + b"A" + (1).to_bytes(2, "little") + bytes([255]) * 32000 + bytes([0])
    bomb_ = (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + len(bomb_blk_).to_bytes(4, "little") + bomb_blk_ + bytes(4)
    r1_, p1_ = peak_(lambda: lz4.frame_decompress(bomb_, expect=1000))
    check("lz4 frame: told the size to expect, it stops there instead of unpacking 8 MB from 32 KB",
          r1_ and p1_ < 400_000 and len(lz4.frame_decompress(bomb_)) > 8_000_000)
    stored2_ = (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + (5 | 0x80000000).to_bytes(4, "little") + b"plain" + bytes(4)
    check("lz4 frame: the expected size also bounds blocks that are stored unpacked, and a right size still works",
          raises(ValueError, lz4.frame_decompress, stored2_, None, 3) and lz4.frame_decompress(stored2_, expect=5) == b"plain")
    ent_ = B_.BsaEntry("meshes\\bomb.nif", 0, 0, True)
    r2_, p2_ = peak_(lambda: B_._unpack(B_._Header(105, 0), ent_, (1000).to_bytes(4, "little") + bomb_, None))
    zbomb_ = zl_.compress(bytes(20_000_000), 9)
    r3_, p3_ = peak_(lambda: B_._unpack(B_._Header(104, 0), ent_, (1000).to_bytes(4, "little") + zbomb_, None))
    check("bsa: a packed file that unpacks to more than it says is refused without unpacking it all (SE archive and LE archive)",
          r2_ and p2_ < 400_000 and r3_ and p3_ < 400_000 and len(zbomb_) < 30_000)
    r4_, p4_ = peak_(lambda: B_._unpack(B_._Header(105, 0), ent_, (B_.MAX_UNPACKED + 1).to_bytes(4, "little") + bomb_, None))
    check("bsa: a file that claims to be larger than any real game file is refused before anything is unpacked", r4_ and p4_ < 400_000)
    check("bsa: honest packed files still unpack (SE and LE), whole and with a limit",
          B_._unpack(B_._Header(104, 0), ent_, (11).to_bytes(4, "little") + zl_.compress(b"hello world"), None) == b"hello world"
          and B_._unpack(B_._Header(104, 0), ent_, (11).to_bytes(4, "little") + zl_.compress(b"hello world"), 5) == b"hello"
          and B_._unpack(B_._Header(105, 0), ent_, (5).to_bytes(4, "little") + stored2_, None) == b"plain")
    check("bsa: names that climb out of the archive's folder (.., a drive, a leading backslash) are not safe; ordinary ones are",
          [B_.unsafe_name(n) for n in ("meshes\\..\\..\\x.nif", "..\\x.pex", "c:\\x.pex", "\\x.pex", "scripts\\a..b.pex", "scripts\\ok.pex", "ok.pex")]
          == [True, True, True, True, False, False, False])
    from mo2_mcp import records as R_
    r5_, p5_ = peak_(lambda: R_.inflate((1000).to_bytes(4, "little") + zbomb_))
    check("plugin records: a packed record that unpacks to more than it says is refused without unpacking it all; an honest one unpacks",
          r5_ and p5_ < 400_000 and R_.inflate((11).to_bytes(4, "little") + zl_.compress(b"hello world")) == b"hello world")
    from mo2_mcp import skseinfo as SI_
    from fixtures import make_skse_dll as mkdll_
    dllp_ = os.path.join(tempfile.mkdtemp(), "many.dll"); mkdll_(dllp_, exports=("SKSEPlugin_Version", "SKSEPlugin_Load", "Other"))
    ok_dll_ = SI_.read(dllp_).kind != "none"
    me0_, ms0_ = SI_.MAX_EXPORTS, SI_.MAX_SECTIONS
    try:
        SI_.MAX_EXPORTS = 2; many_names_ = raises(ValueError, SI_.read, dllp_)
        SI_.MAX_EXPORTS = me0_; SI_.MAX_SECTIONS = 0; many_sections_ = raises(ValueError, SI_.read, dllp_)
    finally:
        SI_.MAX_EXPORTS, SI_.MAX_SECTIONS = me0_, ms0_
    check("skse dll: a DLL that claims more exported names or more sections than the limits is refused as unreadable; a normal one is read",
          ok_dll_ and many_names_ and many_sections_ and SI_.MAX_EXPORTS >= 4096 and SI_.MAX_SECTIONS >= 32)
    from fixtures import make_bsa as mkbsa_
    from mo2_mcp import archives as AR_
    evil_ = os.path.join(tempfile.mkdtemp(), "evil.bsa")
    mkbsa_(evil_, {"scripts\\..\\..\\out.pex": b"PEX!", "scripts\\fine.pex": b"PEX!"})
    left_ = []
    check("bsa: file names that climb out of the archive's folder are left out of its index, and the caller can ask which",
          B_.names(evil_) == ["scripts\\fine.pex"] and [e.path for e in B_.read_index(evil_, left_)] == ["scripts\\fine.pex"]
          and left_ == ["scripts\\..\\..\\out.pex"])
    chk_ = AR_.check(evil_, False)
    check("check_archives: such an archive is reported, with the number of names left out", chk_["files"] == 1
          and any("outside the archive" in p_ and "1 " in p_ for p_ in chk_["problems"]))
    bad_tail = bytes([0xA0]) + b"0123456789" + b"\x00\x00"  # 10 literals, then a broken match (offset 0)
    lframe = (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + len(bad_tail).to_bytes(4, "little") + bad_tail + bytes(4)
    check("lz4 frame limit stops early", lz4.frame_decompress(lframe, limit=8) == b"01234567"
          and raises(ValueError, lz4.frame_decompress, lframe))
    check("lz4 truncated", raises(ValueError, lz4.block_decompress, bytes([0x50]) + b"he"))
    # a match that overlaps itself repeats the last bytes; long ones are common (runs of zeros in a texture header)
    def rep_(lit, offset, length):   # one block: literals, then a match of `length` bytes reaching `offset` back
        ext = length - 4 - 15
        return bytes([len(lit) << 4 | 15]) + lit + offset.to_bytes(2, "little") + bytes([255] * (ext // 255)) + bytes([ext % 255])
    for lit_, off_, len_ in ((b"a", 1, 1000), (b"ab", 2, 1001), (b"abc", 3, 4000), (b"hello", 5, 777), (b"xyz", 2, 300)):
        want_ = bytearray(lit_)
        for k_ in range(len_): want_.append(want_[len(want_) - off_])
        check(f"lz4 overlapping match of {len_} bytes, {off_} back", lz4.block_decompress(rep_(lit_, off_, len_)) == bytes(want_))
    out_ = bytearray()
    lz4._decode(rep_(b"a", 1, 100_000), out_, limit=10)
    check("lz4: with a limit, a long match is unpacked only as far as the limit", bytes(out_) == b"a" * 10)
    # -- BSA --
    from mo2_mcp import bsa
    from fixtures import make_bsa
    d = tempfile.mkdtemp()
    p105, p104, pt, junk = (os.path.join(d, n) for n in ("a.bsa", "b.bsa", "t.bsa", "junk.bsa"))
    make_bsa(p105, {"meshes\\a\\x.nif": b"NIF1", "textures\\a\\y.dds": b"DDS1"}, compress=True)
    idx = bsa.read_index(p105)
    check("bsa names", sorted(e.path for e in idx) == ["meshes\\a\\x.nif", "textures\\a\\y.dds"])
    check("bsa read lz4", bsa.read_file(p105, next(e for e in idx if e.path.endswith("x.nif"))) == b"NIF1")
    make_bsa(p104, {"scripts\\s.pex": b"PEX!"}, compress=True, version=104)
    check("bsa read zlib v104", bsa.read_file(p104, bsa.read_index(p104)[0]) == b"PEX!")
    make_bsa(pt, {"a\\b.txt": b"plain", "a\\c.txt": b"packed"}, compress=True, toggled={"a\\b.txt"})
    ti = {e.path: e for e in bsa.read_index(pt)}
    check("bsa toggled file", bsa.read_file(pt, ti["a\\b.txt"]) == b"plain" and bsa.read_file(pt, ti["a\\c.txt"]) == b"packed")
    check("bsa names helper", bsa.names(pt) == ["a\\b.txt", "a\\c.txt"])
    big = bytes(range(256)) * 4
    for ver, comp in ((105, True), (104, True), (105, False)):
        pl = os.path.join(d, f"lim{ver}{comp}.bsa"); make_bsa(pl, {"t\\x.dds": big}, compress=comp, version=ver)
        el = bsa.read_index(pl)[0]
        check(f"bsa read_file limit v{ver} compressed={comp}", bsa.read_file(pl, el, limit=148) == big[:148] and bsa.read_file(pl, el) == big)
    # Only the start of a compressed file is read from disk when only its start is wanted (check_textures reads the
    # 148-byte header of every texture: reading each whole file would mean tens of GB).
    import random as _rnd
    import fixtures as _fx
    huge = _rnd.Random(1).randbytes(300_000)   # random bytes: no compressor can make them smaller
    nread = [0]
    class _Counting:
        def __init__(self, f): self.f = f
        def __enter__(self): return self
        def __exit__(self, *a): self.f.close()
        def seek(self, *a): return self.f.seek(*a)
        def fileno(self): return self.f.fileno()
        def read(self, n=-1):
            got = self.f.read(n); nread[0] += len(got); return got
    setattr(bsa, "open", lambda path, mode: _Counting(open(path, mode)))
    try:
        for ver in (105, 104):
            ph = os.path.join(d, f"huge{ver}.bsa"); make_bsa(ph, {"t\\h.dds": huge}, compress=True, version=ver)
            eh = bsa.read_index(ph)[0]
            nread[0] = 0; start = bsa.read_file(ph, eh, limit=148)
            check(f"bsa v{ver}: the start of a big compressed file is read without reading the whole file",
                  start == huge[:148] and nread[0] < 8192)
            nread[0] = 0
            check(f"bsa v{ver}: without a limit the whole compressed file is still read",
                  bsa.read_file(ph, eh) == huge and nread[0] > 300_000)
        # a file whose start needs more packed bytes than were read first: the whole file is read instead
        slow = bytes(range(256)) * 12
        stored0 = _fx.lz4_stored_frame
        _fx.lz4_stored_frame = lambda data: (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + \
            b"".join((1 | 0x80000000).to_bytes(4, "little") + bytes([c]) for c in data) + bytes(4)   # one byte per block
        try:
            pslow = os.path.join(d, "slow.bsa"); make_bsa(pslow, {"t\\s.dds": slow}, compress=True)
        finally:
            _fx.lz4_stored_frame = stored0
        es = bsa.read_index(pslow)[0]
        nread[0] = 0
        check("bsa: when the first bytes read are not enough for the start, the whole file is read and the answer is right",
              bsa.read_file(pslow, es, limit=2000) == slow[:2000] and bsa.read_file(pslow, es) == slow and nread[0] > 15_000)
    finally:
        delattr(bsa, "open")
    # an LZ4 frame cut short still gives its start when a limit asks for no more than is there
    run = bytes(range(256)) * 20                                             # 5120 bytes as one literal run
    cut = (0x184D2204).to_bytes(4, "little") + bytes([0x60, 0x40, 0x82]) + (1 + 21 + len(run)).to_bytes(4, "little") + \
        bytes([0xF0]) + bytes([255] * 20) + bytes([len(run) - 15 - 255 * 20]) + run + bytes(4)
    check("lz4 frame: whole, it unpacks", lz4.frame_decompress(cut) == run)
    check("lz4 frame cut short: the start is returned when the limit fits in what is there",
          lz4.frame_decompress(cut[:400], limit=148) == run[:148])
    check("lz4 frame cut short: not enough for the limit is a ValueError, and so is no limit",
          raises(ValueError, lz4.frame_decompress, cut[:100], 148) and raises(ValueError, lz4.frame_decompress, cut[:400]))
    open(junk, "wb").write(b"not a bsa at all, just text")
    check("bsa not a bsa", raises(ValueError, bsa.read_index, junk))
    open(junk, "wb").write(open(p105, "rb").read()[:60])
    check("bsa truncated", raises(ValueError, bsa.read_index, junk))
    import struct as _st
    blob = bytearray(open(p105, "rb").read()); _st.pack_into("<I", blob, 20, 0xFFFFFFFF)  # absurd file count
    open(junk, "wb").write(bytes(blob))
    check("bsa absurd header is ValueError", raises(ValueError, bsa.read_index, junk))
    p104bad = os.path.join(d, "bad104.bsa")
    make_bsa(p104bad, {"scripts\\s.pex": b"PEX!" * 50}, compress=True, version=104)
    raw = bytearray(open(p104bad, "rb").read()); e104 = bsa.read_index(p104bad)[0]
    raw[e104.offset + 6:e104.offset + 12] = b"\xff" * 6; open(p104bad, "wb").write(bytes(raw))  # break the zlib stream
    check("bsa damaged zlib entry is ValueError", raises(ValueError, bsa.read_file, p104bad, e104))
    check("bsa compressed entry shorter than 4 bytes is ValueError",
          raises(ValueError, bsa.read_file, p104bad, bsa.BsaEntry(e104.path, 2, e104.offset, True)))
    open(junk, "wb").write(open(p105, "rb").read()[:-3])  # data area cut short (partial download)
    check("bsa truncated data area", raises(ValueError, bsa.read_index, junk))
    # -- virtual Data folder --
    from mo2_mcp import vfs
    root = tempfile.mkdtemp()
    def put(*parts, data=b"x"):
        fp = os.path.join(root, *parts); os.makedirs(os.path.dirname(fp), exist_ok=True); open(fp, "wb").write(data); return fp
    put("A", "meshes", "x.nif"); put("C", "meshes", "x.nif"); put("A", "meshes", "a.nif.mohidden"); put("A", "meta.ini")
    put("OW", "meshes", "x.nif"); put("data", "Skyrim.esm"); put("data", "meshes", "loose.nif")
    os.makedirs(os.path.join(root, "B"), exist_ok=True); os.makedirs(os.path.join(root, "D"), exist_ok=True)
    make_bsa(os.path.join(root, "B", "B.bsa"), {"meshes\\x.nif": b"b", "textures\\t.dds": b"b", "meshes\\onlyb.nif": b"b"})
    make_bsa(os.path.join(root, "D", "D - Textures.bsa"), {"textures\\t.dds": b"d"})
    make_bsa(os.path.join(root, "D", "E.bsa"), {"meshes\\fromdisabled.nif": b"e"})
    make_bsa(os.path.join(root, "data", "Skyrim - Misc.bsa"), {"meshes\\loose.nif": b"v", "meshes\\vanilla.nif": b"v"})
    put("D", "F.bsa", data=b"garbage")
    def inp(plugins=("Skyrim.esm", "B.esp", "D.esp", "F.esp"), mods=("A", "B", "C", "D"), ow="OW"):
        return vfs.VfsInput([(m, os.path.join(root, m)) for m in mods], os.path.join(root, ow), os.path.join(root, "data"), list(plugins), None)
    v = vfs.build(inp())
    w = lambda p: [(s.kind, s.owner) for s in v.files.get(p, [])]
    check("vfs overwrite wins", w("meshes\\x.nif")[0] == ("overwrite", "Overwrite"))
    v2 = vfs.build(inp(ow="nothere"))
    check("vfs mod priority and loose beats bsa", [(s.kind, s.owner) for s in v2.files["meshes\\x.nif"]] == [("mod", "C"), ("mod", "A"), ("bsa", "B.esp")])
    check("vfs bsa by plugin order", w("textures\\t.dds")[0] == ("bsa", "D.esp"))
    check("vfs bsa by plugin order reversed", vfs.build(inp(plugins=("Skyrim.esm", "D.esp", "B.esp"))).files["textures\\t.dds"][0].owner == "B.esp")
    check("vfs disabled plugin bsa ignored", "meshes\\fromdisabled.nif" not in v.files)
    put("A", "scripts", "s.pex"); make_bsa(os.path.join(root, "C", "C.bsa"), {"scripts\\fromc.pex": b"c", "meshes\\c.nif": b"c"})
    vs_ = vfs.build(inp(plugins=("Skyrim.esm", "B.esp", "C.esp", "D.esp")), only=("scripts\\",))
    check("vfs: an index of one folder (scripts) has only its files, loose and in archives, and nothing else",
          set(vs_.files) == {"scripts\\s.pex", "scripts\\fromc.pex"})
    os.remove(os.path.join(root, "A", "scripts", "s.pex")); os.remove(os.path.join(root, "C", "C.bsa"))
    check("vfs mohidden and meta.ini skipped", "meshes\\a.nif" not in v.files and "meshes\\a.nif.mohidden" not in v.files and "meta.ini" not in v.files)
    check("vfs bad bsa listed", any(u["archive"].endswith("F.bsa") for u in v.unreadable) and "meshes\\onlyb.nif" in v.files)
    check("vfs game data loose over game archive", w("meshes\\loose.nif") == [("data", "data"), ("bsa", "Skyrim - Misc.bsa")])
    check("vfs game archive file", w("meshes\\vanilla.nif") == [("bsa", "Skyrim - Misc.bsa")] and v.files["meshes\\vanilla.nif"][0].archive.endswith("Skyrim - Misc.bsa"))
    check("vfs archives in load order", [os.path.basename(a) for a, _ in v.archives] == ["Skyrim - Misc.bsa", "B.bsa", "D - Textures.bsa"])
    ga = vfs.game_archives(None)
    check("vfs default archive list", ga[0] == "Skyrim - Misc.bsa" and "Skyrim - Textures8.bsa" in ga and ga[-1] == "Skyrim - Patch.bsa")
    ini = put("Skyrim.ini", data=b"junk line\n[Archive]\nsResourceArchiveList=X.bsa, Y.bsa\nsResourceArchiveList2=Z.bsa\n")
    check("vfs archive list from ini", vfs.game_archives(ini) == ["X.bsa", "Y.bsa", "Z.bsa"])
    for n in ("Lux.bsa", "Lux - Resources.bsa", "Mid.bsa", "Mid - Extra.bsa", "Mid - Textures.bsa"):
        make_bsa(os.path.join(root, "D", n), {"textures\\lux.dds": n.encode()})
    v3 = vfs.build(inp(plugins=("Lux.esm", "Mid.esp", "Lux - Resources.esp")))
    check("vfs archive belongs to its own plugin", v3.files["textures\\lux.dds"][0].owner == "Lux - Resources.esp")
    check("vfs only <plugin>.bsa and <plugin> - Textures.bsa load",
          sorted(os.path.basename(a) for a, _ in v3.archives if "Mid" in a) == ["Mid - Textures.bsa", "Mid.bsa"])
    check("vfs norm", vfs.norm("Data/Meshes/X.NIF") == "meshes\\x.nif" and vfs.norm("\\textures\\A.dds") == "textures\\a.dds")
    os.utime(os.path.join(root, "C", "meshes", "x.nif"), (1_700_000_000, 1_700_000_000))
    v4 = vfs.build(inp(ow="nothere"))
    check("vfs file times: loose from the file, archive entry from the archive",
          abs(v4.files["meshes\\x.nif"][0].mtime - 1_700_000_000) < 2
          and abs(v4.files["meshes\\onlyb.nif"][0].mtime - os.path.getmtime(os.path.join(root, "B", "B.bsa"))) < 2)
    # -- snapshots --
    from mo2_mcp import coverage as cov
    from mo2_mcp.vfs import Source as CS_
    check("coverage folder of a path at a depth", cov.folder("textures\\architecture\\whiterun\\wrwall01.dds", 3) == "textures\\architecture\\whiterun"
          and cov.folder("textures\\architecture\\whiterun\\x\\y.dds", 3) == "textures\\architecture\\whiterun"
          and cov.folder("textures\\a.dds", 3) == "textures" and cov.folder("textures\\sky\\a.dds", 1) == "textures"
          and cov.folder("textures\\sky\\a.dds", 2) == "textures\\sky")
    check("coverage size steps", [cov.size_label(w_, h_) for w_, h_ in ((64, 128), (256, 256), (512, 256), (1024, 1024), (1024, 2048), (4096, 4096), (8192, 16), (1000, 600))]
          == ["256 or less", "256 or less", "512", "1K", "2K", "4K+", "4K+", "1K"])
    base_ = {"skyrim - textures0.bsa", "skyrim - textures1.bsa", "skyrim - meshes0.bsa"}
    cf_ = {
        "textures\\arch\\a.dds": [CS_("bsa", "Skyrim - Textures0.bsa", "t0")],
        "textures\\arch\\b.dds": [CS_("mod", "Retex"), CS_("bsa", "Skyrim - Textures0.bsa", "t0")],
        "textures\\arch\\c.dds": [CS_("bsa", "Retex.esp", "r"), CS_("bsa", "Skyrim - Textures0.bsa", "t0")],
        "textures\\arch\\d.dds": [CS_("bsa", "Skyrim - Textures1.bsa", "t1"), CS_("bsa", "Skyrim - Textures0.bsa", "t0")],
        "textures\\arch\\new.dds": [CS_("mod", "Retex")],
        "textures\\arch\\notes.txt": [CS_("bsa", "Skyrim - Textures0.bsa", "t0")],
        "textures\\cc\\e.dds": [CS_("bsa", "ccBGSSSE001-Fish.esm", "cc")],
        "meshes\\arch\\m.nif": [CS_("overwrite", "Overwrite"), CS_("bsa", "Skyrim - Meshes0.bsa", "m0")],
        "meshes\\arch\\m.dds": [CS_("bsa", "Skyrim - Meshes0.bsa", "m0")],
    }
    check("coverage: facegen, LOD and terrain, and the developers' test files are classes of their own",
          [cov.left_out(p_) for p_ in ("textures\\actors\\character\\facegendata\\facetint\\skyrim.esm\\00013bbd.dds",
                                       "meshes\\actors\\character\\facegendata\\facegeom\\skyrim.esm\\00013bbd.nif",
                                       "textures\\terrain\\tamriel\\tamriel.4.0.0.dds", "textures\\lod\\a.dds", "textures\\dlc02\\lod\\a.dds",
                                       "meshes\\terrain\\tamriel\\x.btr.nif", "meshes\\lod\\a.nif", "textures\\test\\a.dds",
                                       "textures\\shadertests\\a.dds", "textures\\architecture\\whiterun\\a.dds", "textures\\clutter\\test.dds")]
          == ["facegen", "facegen", "lod", "lod", "lod", "lod", "lod", "test", "test", None, None])
    cf_["textures\\terrain\\t.dds"] = [CS_("bsa", "Skyrim - Textures0.bsa", "t0")]
    cf_["textures\\actors\\character\\facegendata\\facetint\\f.dds"] = [CS_("mod", "Faces"), CS_("bsa", "Skyrim - Textures0.bsa", "t0")]
    g_, still_, out_ = cov.survey(cf_, base_, ("textures",), "", 2, True)
    check("coverage: with include_generated they are counted like any other file",
          sorted(g_) == ["textures\\actors", "textures\\arch", "textures\\terrain"] and not out_ and g_["textures\\actors"].replaced == 1)
    g_, still_, out_ = cov.survey(cf_, base_, ("textures",), "", 2)
    check("coverage: without it they are left out and counted by class", dict(out_) == {"lod": 1, "facegen": 1})
    ga_ = g_.get("textures\\arch")
    check("coverage: base-game textures are vanilla or replaced; mod-only files and other file types don't count",
          list(g_) == ["textures\\arch"] and ga_ is not None and (ga_.files, ga_.vanilla, ga_.replaced) == (4, 2, 2)
          and dict(ga_.by) == {"Retex": 1, "Retex.esp": 1}
          and sorted(p_ for p_, _s in still_) == ["textures\\arch\\a.dds", "textures\\arch\\d.dds"]
          and [s_.owner for p_, s_ in still_ if p_.endswith("d.dds")] == ["Skyrim - Textures1.bsa"])
    g_, still_, _out = cov.survey(cf_, base_ | {"ccbgssse001-fish.esm"}, ("textures", "meshes"), "", 2)
    check("coverage: Creation Club counts when its archives are given as base; meshes are .nif under meshes",
          sorted(g_) == ["meshes\\arch", "textures\\arch", "textures\\cc"] and (g_["meshes\\arch"].files, g_["meshes\\arch"].replaced) == (1, 1)
          and dict(g_["meshes\\arch"].by) == {"Overwrite": 1} and g_["textures\\cc"].vanilla == 1)
    cc_ = {"ccbgssse001-fish.esm"}
    cf2_ = {"textures\\x\\a.dds": [CS_("bsa", "ccBGSSSE001-Fish.esm", "cc"), CS_("bsa", "Skyrim - Textures0.bsa", "t0")],
            "textures\\x\\b.dds": [CS_("mod", "Retex"), CS_("bsa", "ccBGSSSE001-Fish.esm", "cc")]}
    g_, still_, _out = cov.survey(cf2_, base_, ("textures",), "", 2, official=base_ | cc_)
    check("coverage: a Creation Club archive that wins a base-game file is still Bethesda's copy, not a mod's; "
          "a file only Creation Club has does not count as base game",
          (g_["textures\\x"].files, g_["textures\\x"].vanilla, g_["textures\\x"].replaced) == (1, 1, 0) and not g_["textures\\x"].by
          and [s_.owner for _p, s_ in still_] == ["ccBGSSSE001-Fish.esm"])
    g_, _st, _out = cov.survey(cf_, base_, ("textures",), "textures\\arch\\b.dds", 2)
    check("coverage: path can also be one file", g_["textures\\arch"].files == 1 and g_["textures\\arch"].replaced == 1)
    check("coverage percent: never 100 while a file is still vanilla, never 0 once one is replaced",
          [cov.percent(r_, f_) for r_, f_ in ((199, 200), (1, 200), (200, 200), (0, 200), (1, 2), (0, 0), (5, 200))] == [99, 1, 100, 0, 50, 0, 3])
    g_, _st, _out = cov.survey(cf_, base_, ("textures",), "textures\\arch\\[ab].dds", 2)
    g2_, _st, _out = cov.survey(cf_, base_, ("textures", "meshes"), "meshes\\arch", 2)
    check("coverage: path is a glob or a folder", g_["textures\\arch"].files == 2 and list(g2_) == ["meshes\\arch"])
    from mo2_mcp import snapshots as sn
    def M(name, enabled=True, version="1.0", sep=False): return {"name": name, "enabled": enabled, "version": version, "nexus_id": 1, "separator": sep}
    def PL(name, enabled=True, flags="", size=10, mtime=100): return {"name": name, "enabled": enabled, "flags": flags, "size": size, "mtime": mtime}
    old_ = {"version": 1, "name": "A", "created": "2026-11-22 10:00:00", "profile": "Step",
            "mods": [M("One"), M("Two"), M("Three"), M("Four"), M("Gone"), M("Off", False), M("Upd", version="1.0")],
            "plugins": [PL("Skyrim.esm", flags="M"), PL("A.esp"), PL("B.esp"), PL("C.esp"), PL("D.esp", enabled=False), PL("E.esp")],
            "files": {"x\\1": ["One", 1, 5], "x\\2": ["One", 1, 5], "x\\3": ["One", 1, 5], "x\\gone": ["Two", 1, 5],
                      "x\\same": ["Two", 1, 5], "x\\touched": ["Three", 1, 5]}}
    new_ = {"version": 1, "name": "", "created": "2026-11-22 12:00:00", "profile": "Step",
            "mods": [M("Two"), M("Three"), M("One"), M("== Grass ==", sep=True), M("Four"), M("New"), M("Off"), M("Upd", version="2.0")],
            "plugins": [PL("Skyrim.esm", flags="M"), PL("B.esp"), PL("A.esp"), PL("C.esp", flags="L"), PL("D.esp"), PL("E.esp", size=11), PL("F.esp")],
            "files": {"x\\1": ["New", 1, 5], "x\\2": ["New", 1, 5], "x\\3": ["New", 1, 5], "x\\same": ["Two", 1, 5],
                      "x\\touched": ["Three", 1, 6], "x\\fresh": ["New", 1, 5]}}
    d_ = sn.diff(old_, new_, examples=2)
    check("snapshot diff: mods added, removed, switched, updated, moved (relative order only)",
          d_["mods"]["added"] == [{"name": "== Grass ==", "separator": True}, {"name": "New", "separator": False}]
          and d_["mods"]["removed"] == [{"name": "Gone", "separator": False}] and d_["mods"]["enabled"] == ["Off"]
          and d_["mods"]["disabled"] == [] and d_["mods"]["updated"] == [{"name": "Upd", "old": "1.0", "new": "2.0"}]
          and d_["mods"]["moved"] == ["One"])
    check("snapshot diff: plugins added, switched, moved, flags, changed on disk",
          d_["plugins"]["added"] == ["F.esp"] and d_["plugins"]["removed"] == [] and d_["plugins"]["enabled"] == ["D.esp"]
          and d_["plugins"]["moved"] in (["A.esp"], ["B.esp"]) and d_["plugins"]["flags"] == [{"name": "C.esp", "old": "", "new": "L"}]
          and d_["plugins"]["changed_on_disk"] == ["E.esp"])
    check("snapshot diff: files grouped by owner, examples cut",
          d_["files"]["winner_changed"] == [{"from": "One", "to": "New", "files": 3, "examples": ["x\\1", "x\\2"]}]
          and d_["files"]["added"] == [{"owner": "New", "files": 1, "examples": ["x\\fresh"]}]
          and d_["files"]["removed"] == [{"owner": "Two", "files": 1, "examples": ["x\\gone"]}]
          and d_["files"]["content_changed"] == [{"owner": "Three", "files": 1, "examples": ["x\\touched"]}]
          and d_["totals"]["files_winner_changed"] == 3)
    check("snapshot diff of identical snapshots is empty", sn.diff(old_, old_)["totals"] == {k: 0 for k in sn.diff(old_, old_)["totals"]})
    sd_ = tempfile.mkdtemp()
    snap_ = sn.make("Before grass", "Step", old_["mods"], old_["plugins"], v4, "2026-11-22 16:01:33")
    fn_ = os.path.join(sd_, sn.file_name(snap_["created"], snap_["name"]))
    sn.write(fn_, snap_)
    check("snapshot file name, round trip and VFS winners",
          os.path.basename(fn_) == "2026-11-22 1601 Before grass.json.gz" and sn.load(fn_) == snap_
          and snap_["files"]["meshes\\x.nif"] == ["C", 1, 1_700_000_000])
    open(os.path.join(sd_, "2026-11-22 1700 Broken.json.gz"), "w").write("not gzip")
    check("snapshot load names a damaged file", raises(ValueError, sn.load, os.path.join(sd_, "2026-11-22 1700 Broken.json.gz")))
    try:
        sn.load(os.path.join(sd_, "2026-11-22 1700 Broken.json.gz")); msg_ = ""
    except ValueError as e:
        msg_ = str(e)
    import gzip as _gz, json as _js
    good_ = bytearray(_gz.compress(_js.dumps(old_).encode()))
    good_[len(good_) // 2:len(good_) // 2 + 8] = b"\x00" * 8  # damaged in the middle: header fine, data not
    mid_ = os.path.join(sd_, "x mid.json.gz"); open(mid_, "wb").write(bytes(good_))
    shape_ = os.path.join(sd_, "x shape.json.gz"); open(shape_, "wb").write(_gz.compress(_js.dumps({"version": 1, "files": {}}).encode()))
    def _err(path):
        try:
            sn.load(path); return ""
        except ValueError as e:
            return str(e)
    check("snapshot load names a file damaged in the middle or with the wrong shape",
          "x mid.json.gz" in _err(mid_) and "x shape.json.gz" in _err(shape_))
    os.remove(mid_); os.remove(shape_)
    lst_ = sn.listing(sd_)
    check("snapshot listing newest first, damaged ones with an error, find is case-insensitive",
          "Broken.json.gz" in msg_ and [x["name"] for x in lst_] == ["Broken", "Before grass"] and "error" in lst_[0]
          and sn.find(sd_, "before GRASS") == fn_ and sn.find(sd_, "nope") is None)
    shutil.rmtree(sd_)
    # -- asset paths in records --
    from mo2_mcp import assets
    check("asset_path prefixes", assets.asset_path(b"Data/Meshes/Foo.NIF\0", "meshes") == "meshes\\foo.nif"
          and assets.asset_path(b"armor\\a.nif\0", "meshes") == "meshes\\armor\\a.nif"
          and assets.asset_path(b"\0", "meshes") == "")
    check("paths_in fields", assets.paths_in("TXST", {"TX00": [b"a_d.dds\0"], "TX01": [b"a_n.dds\0"], "EDID": [b"X\0"]})
          == [("TX00", "textures\\a_d.dds"), ("TX01", "textures\\a_n.dds")]
          and assets.paths_in("HDPT", {"NAM1": [b"x.tri\0"]}) == [("NAM1", "meshes\\x.tri")]
          and assets.paths_in("NPC_", {"NAM1": [b"x\0"]}) == [])
    check("ARMO and ARMA MODL are FormIDs, not paths",
          assets.paths_in("ARMO", {"MODL": [b"\x12\x34\x01\x04"], "MOD2": [b"a.nif\0"]}) == [("MOD2", "meshes\\a.nif")]
          and assets.paths_in("ARMA", {"MODL": [b"\x19\x00\x01\x00"], "MOD3": [b"f.nif\0"]}) == [("MOD3", "meshes\\f.nif")])
    check("asset_path ignores binary values and bare slashes", assets.asset_path(b"i\xab\x01\x04", "meshes") == ""
          and assets.asset_path(b"\\\0", "meshes") == "")
    from mo2_mcp import records
    from fixtures import make_plugin
    pd = tempfile.mkdtemp()
    def z(s): return s.encode() + b"\0"
    pb = make_plugin(os.path.join(pd, "Base.esm"), [], [
        ("STAT", 0x000800, [("EDID", z("Rock")), ("MODL", z("a.nif"))], 0),
        ("STAT", 0x000801, [("EDID", z("Packed")), ("MODL", z("packed.nif"))], 0x40000),
        ("REFR", 0x000802, [("MODL", z("ref.nif"))], 0)], flags=1)
    pm = make_plugin(os.path.join(pd, "Mod.esp"), ["Base.esm"], [("STAT", 0x000800, [("EDID", z("Rock")), ("MODL", z("b.nif"))], 0)])
    ps = make_plugin(os.path.join(pd, "Strip.esp"), ["Base.esm"], [("STAT", 0x000800, [("EDID", z("Rock"))], 0)])
    def srcs(*ps_): return [records.Source(os.path.basename(p), p, os.path.basename(p) == "Base.esm") for p in ps_]
    asks, official, _ = assets.wanted_assets(srcs(pb, pm))
    rock = [a for a in asks if a.edid == "Rock"]
    check("assets winner only", len(rock) == 1 and rock[0].path == "meshes\\b.nif" and rock[0].plugin == 1
          and rock[0].ref == "Base.esm:000800" and rock[0].field == "MODL" and rock[0].sig == "STAT")
    asks3, _, _ = assets.wanted_assets(srcs(pb, pm, ps))
    check("assets override without the model", not [a for a in asks3 if a.edid == "Rock"])
    check("assets compressed record", any(a.path == "meshes\\packed.nif" for a in asks))
    check("assets official paths", {"meshes\\a.nif", "meshes\\packed.nif"} <= official and "meshes\\b.nif" not in official)
    check("assets skipped types", not any("ref.nif" in a.path for a in asks) and "meshes\\ref.nif" not in official)
    # -- DDS --
    from mo2_mcp import dds
    from fixtures import make_dds
    i = dds.read_header(make_dds(1024, 1024, b"DX10", mips=11, dx10=98))
    check("dds bc7 dx10", (i.format, i.width, i.height, i.mips, i.compressed, i.vram) == ("BC7", 1024, 1024, 11, True, 1398128))
    i = dds.read_header(make_dds(512, 256, b"DXT1", mips=1))
    check("dds legacy dxt1", (i.format, i.vram, i.cubemap) == ("BC1", 128 * 64 * 8, False))
    i = dds.read_header(make_dds(64, 64, None, mips=1, bits=32))
    check("dds uncompressed 32bit", (i.format, i.compressed, i.vram) == ("RGBA8", False, 64 * 64 * 4))
    check("dds cubemap vram", dds.read_header(make_dds(256, 256, b"DXT1", cubemap=True)).vram == 32768 * 6
          and dds.read_header(make_dds(256, 256, b"DX10", dx10=71, cubemap=True)).vram == 32768 * 6)
    check("dds mip count 0", dds.read_header(make_dds(256, 256, b"DXT5", mips=0)).mips == 1)
    import time as time_
    t0 = time_.monotonic()
    i = dds.read_header(make_dds(256, 256, b"DXT5", mips=0xFFFFFFFF))
    check("dds corrupt mip count is capped (no stall)", i.mips == 9 and time_.monotonic() - t0 < 1)
    check("dds corrupt size or array count refused", raises(dds.DdsError, dds.read_header, make_dds(0xFFFFFFFF, 16, b"DXT1"))
          and raises(dds.DdsError, dds.read_header, make_dds(64, 64, b"DX10", dx10=98, array_size=0xFFFFFFFF)))
    check("dds unknown format", dds.read_header(make_dds(64, 64, b"DX10", dx10=200)).vram is None)
    check("dds not a dds", raises(dds.DdsError, dds.read_header, b"PNG not a texture" + bytes(200)))
    nomip = dds.read_header(make_dds(1000, 1000, b"DX10", mips=1, dx10=98))
    check("dds flags skip generated and runtime textures", all(dds.flags(p_, nomip) == [] for p_ in (
        "textures\\terrain\\tamriel\\x.dds", "textures\\dyndolod\\lod\\trees\\t.dds", "textures\\lod\\rat\\a.dds",
        "textures\\actors\\character\\facegendata\\facetint\\a.esm\\00000001.dds", "textures\\water\\flowmaps\\f.dds",
        "shaders\\screenspacegi\\lut.dds", "interface\\atlas\\title.dds", "textures\\dlc01\\interface\\constellation.dds"))
          and dds.flags("textures\\armor\\a.dds", nomip) == ["no_mipmaps", "not_power_of_two"])
    bc1n = dds.read_header(make_dds(1024, 1024, b"DXT1", mips=11))
    check("dds BC1 normal maps are fine (vanilla uses them), BC5 is flagged",
          dds.flags("textures\\a_n.dds", bc1n) == [] and dds.flags("textures\\a_n.dds", dds.read_header(make_dds(1024, 1024, b"ATI2", mips=11))) == ["normal_map_format"])
    check("dds short header", raises(ValueError, dds.read_header, make_dds(64, 64, b"DX10", dx10=98)[:140]))
    # -- PEX --
    from mo2_mcp import pex
    from fixtures import make_pex
    s_ = pex.read(make_pex("MyQuestScript", "Quest", [("PlayerRef", "auto"), ("Count", "read"), ("Gold", "full")],
                           {"": ["OnInit", "OnUpdate"], "Busy": ["OnUpdate"]}))
    check("pex reads name, parent, properties, states",
          (s_.name, s_.parent, s_.properties, s_.states) == ("MyQuestScript", "quest", ["playerref", "count", "gold"],
                                                            {"": ["oninit", "onupdate"], "busy": ["onupdate"]}))
    check("pex without debug info or with user flags", pex.read(make_pex("A", debug=False, user_flags=True)).name == "A")
    check("pex refuses Fallout 4 (little-endian)", raises(pex.PexError, pex.read, make_pex("A", little_endian=True)))
    check("pex refuses truncated data", raises(pex.PexError, pex.read, make_pex("A", props=[("P", "full")])[:-5]))
    check("pex refuses not a pex", raises(pex.PexError, pex.read, b"DDS " + bytes(100)))
    # -- Papyrus: VMAD, declared properties, comparison, log --
    from mo2_mcp import scripts as sc
    from fixtures import make_vmad
    obj_ = struct.pack("<HhI", 0, 0, 0x14)            # object format 2: unused, alias, FormID
    raw_ = make_vmad([("MyScript", [("PlayerRef", 1, obj_), ("Name", 2, struct.pack("<H", 2) + b"hi"),
                                    ("Items", 11, struct.pack("<I", 2) + obj_ + obj_), ("Flags", 15, struct.pack("<I", 3) + b"\1\0\1")]),
                      ("Other", [])])
    check("vmad scripts and properties", sc.vmad_scripts(raw_) == [("MyScript", ["PlayerRef", "Name", "Items", "Flags"]), ("Other", [])])
    check("vmad version 3 has no status bytes", sc.vmad_scripts(make_vmad([("A", [("P", 3, b"\0" * 4)])], version=3)) == [("A", ["P"])])
    check("vmad damaged raises ValueError", raises(ValueError, sc.vmad_scripts, raw_[:-3]))
    lib_ = {"child": pex.read(make_pex("Child", "Base", [("Own", "auto")])), "base": pex.read(make_pex("Base", "", [("Inherited", "auto")])),
            "loopa": pex.read(make_pex("LoopA", "LoopB")), "loopb": pex.read(make_pex("LoopB", "LoopA")),
            "orphan": pex.read(make_pex("Orphan", "Gone"))}
    check("declared walks parents", sc.declared("Child", lib_.get) == {"own", "inherited"})
    check("declared: missing script or parent is None, a cycle stops",
          sc.declared("Nope", lib_.get) is None and sc.declared("Orphan", lib_.get) is None and sc.declared("LoopA", lib_.get) == set())
    w_ = pex.read(make_pex("S", props=[("A", "auto")], states={"": ["OnInit"]}))
    l_ = pex.read(make_pex("S", props=[("A", "auto"), ("B", "auto")], states={"": ["OnInit", "OnLoad"], "Busy": ["OnLoad"]}))
    check("compare lists what the winner lacks", sc.compare(w_, l_) == sc.Lacks(["b"], ["busy"], [".onload", "busy.onload"])
          and sc.compare(l_, w_) is None)
    log_ = ["[11/22/2026 - 10:00:00AM] Papyrus log opened (PC-64)",
            "[11/22/2026 - 10:00:01AM] warning: Property Gold on script MyScript attached to (0001A2B3) cannot be initialized because the script no longer contains that property",
            "[11/22/2026 - 10:00:02AM] error: Cannot open store for class \"GoneScript\", missing file?",
            "[11/22/2026 - 10:00:03AM] error: Cannot call Foo() on a None object, aborting function call",
            "stack:", "\t[ (00012345)].SomeScript.OnUpdate() - \"SomeScript.psc\" Line 12",
            "[11/22/2026 - 10:00:04AM] Suspended stack count is over our warning threshold, dumping stacks:", "[11/22/2026 - 10:00:05AM] Dumping stack 1:",
            "garbage \udcff line"]
    entries_, stats_ = sc.read_log(log_)
    check("papyrus log entries", [(e.kind, e.category, e.script) for e in entries_] ==
          [("warning", "property_not_found", "myscript"), ("error", "missing_script", "gonescript"), ("error", "other", "somescript")])
    check("papyrus log counters (real suspended-stack wording)", stats_ == {"lines": 9, "stack_dumps": 1, "suspended_stack_warnings": 1})
    # -- animations (.hkx headers, OAR/DAR folders, Pandora output list) --
    from mo2_mcp import animations as an
    from fixtures import make_hkx
    check("hkx header kinds", [an.header(make_hkx(k)) for k in ("se", "le", "tagfile", "xml", "junk")] == ["se", "le", "tagfile", "xml", "unknown"]
          and an.header(b"") == "unknown")
    S_ = vfs.Source
    g_ = {"skyrim - animations.bsa"}
    check("hkx classify", [an.classify(p_, s_, g_) for p_, s_ in [
        ("meshes\\actors\\character\\animations\\openanimationreplacer\\m\\s\\a.hkx", [S_("mod", "M")]),
        ("meshes\\actors\\character\\animations\\dynamicanimationreplacer\\_customconditions\\100\\a.hkx", [S_("mod", "M")]),
        ("meshes\\a.hkx", [S_("bsa", "Skyrim - Animations.bsa", "x")]),
        ("meshes\\b.hkx", [S_("mod", "M"), S_("bsa", "Skyrim - Animations.bsa", "x")]),
        ("meshes\\c.hkx", [S_("mod", "M")])]] == ["oar", "dar", "game", "replaces_game", "new"])
    oar_ = "meshes\\actors\\character\\animations\\openanimationreplacer\\mod\\"
    oar2_ = oar_.replace("\\mod\\", "\\mod2\\")
    files_ = [oar_ + "config.json", oar_ + "sub1\\config.json", oar_ + "sub1\\a.hkx", oar_ + "sub2\\b.hkx", oar_ + "sub2\\user.json",
              oar_ + "sub1\\_variants_mt_idle\\c.hkx", oar_ + "sub1\\male\\d.hkx", oar2_ + "s\\config.json", oar2_ + "s\\x.hkx"]
    check("oar: config.json needed in the mod folder and each submod, not in deeper folders",
          an.oar_folders_without_config(files_) == sorted([oar_ + "sub2", oar2_.rstrip("\\")]))
    check("oar config paths", an.oar_config_paths(files_) == sorted([oar_ + "config.json", oar_ + "sub1\\config.json", oar_ + "sub2\\user.json",
                                                                     oar2_ + "s\\config.json"]))
    dar_ = "meshes\\actors\\character\\animations\\dynamicanimationreplacer\\_customconditions\\"
    check("dar folders without conditions", an.dar_folders_without_conditions(
        [dar_ + "100\\_conditions.txt", dar_ + "100\\a.hkx", dar_ + "200\\b.hkx", dar_ + "skyrim.esm\\00000007\\c.hkx"]) == [dar_ + "200"])
    paths_, odd_ = an.previous_output(["\ufeffC:\\Games\\Skyrim Special Edition\\Data\\meshes\\actors\\character\\Behaviors\\0_Master.hkx",
                                       "", "D:/SSE/data/Meshes/x.hkx", "nonsense line", "D:\\Data\\Games\\SSE\\Data\\meshes\\y.hkx"])
    check("pandora previous output paths (the last Data folder counts)",
          paths_ == ["meshes\\actors\\character\\behaviors\\0_master.hkx", "meshes\\x.hkx", "meshes\\y.hkx"] and odd_ == ["nonsense line"])
    # -- SWF --
    from mo2_mcp import swf
    from fixtures import make_swf
    for comp in ("none", "zlib", "lzma"):
        s_ = swf.read(make_swf(comp, 10, exports=["__Packages.skyui.A", "X"], imports=["skyui/itemcard.swf"], fonts=["Futura Condensed"]))
        check(f"swf {comp}: version, exports, imports, fonts",
              (s_.compression, s_.version, s_.exports, s_.imports, s_.fonts, s_.as3)
              == (comp, 10, ["__Packages.skyui.A", "X"], ["skyui/itemcard.swf"], ["Futura Condensed"], False))
    check("swf as3 flag", swf.read(make_swf(as3=True)).as3)
    check("swf refuses junk", raises(swf.SwfError, swf.read, b"not a flash file at all"))
    check("swf refuses truncated zlib", raises(swf.SwfError, swf.read, make_swf("zlib", exports=["A"] * 50)[:30]))
    check("swf refuses a tag past the end", raises(swf.SwfError, swf.read, make_swf(bad_tag=True)))
    huge = bytearray(make_swf("zlib")); huge[4:8] = struct.pack("<I", swf.MAX_SIZE + 1)
    check("swf refuses a huge claimed size", raises(swf.SwfError, swf.read, bytes(huge)))
    tiny = bytearray(make_swf("zlib")); tiny[4:8] = struct.pack("<I", 0)
    check("swf refuses a header length too small for a body (no unbounded zlib)", raises(swf.SwfError, swf.read, bytes(tiny)))
    import lzma as _lzma
    seen_dict = []
    _real_dec = _lzma.LZMADecompressor
    def _spy(*a, **k):
        seen_dict.append(k["filters"][0]["dict_size"]); return _real_dec(*a, **k)
    big_dict = bytearray(make_swf("lzma", exports=["A"])); big_dict[13:17] = struct.pack("<I", 0xFFFFFFFF)
    _lzma.LZMADecompressor = _spy
    try:
        ok_ = swf.read(bytes(big_dict)).exports == ["A"]
    finally:
        _lzma.LZMADecompressor = _real_dec
    check("swf lzma: a forged dictionary size is clamped to the file size", ok_ and seen_dict and seen_dict[0] <= max(len(big_dict) * 4, 4096))
    from mo2_mcp import interface as ui
    check("skyui base by export or import", [ui.skyui_based(swf.Swf("zlib", 15, False, e, i, [])) for e, i in
          [(["__Packages.skyui.util.Tween"], []), ([], ["skyui\\ConfigPanel.swf"]), (["__Packages.Shared.GlobalFunc"], ["gfxfontlib.swf"])]]
          == [True, True, False])
    libs, maps = ui.fontconfig('\ufefffontlib "Interface\\Fonts_EN.swf"\r\n\r\n  FONTLIB   "Interface\\x.swf"\n'
                               'map "$A" = "Dragon_script" Normal\nmap "$B"="Controller  Buttons" Normal\nvalidNameChars "abc"\n# x\n')
    check("fontconfig libs and maps", libs == ["interface\\fonts_en.swf", "interface\\x.swf"]
          and maps == [("$A", "Dragon_script"), ("$B", "Controller  Buttons")])
    check("missing fonts, case-insensitive, spaces kept",
          ui.missing_fonts(maps + [("$C", "Nope")], ["dragon_script", "Controller Buttons"]) ==
          [{"name": "$B", "font": "Controller  Buttons"}, {"name": "$C", "font": "Nope"}])
    check("utf16 bom", [ui.utf16(b) for b in (b"\xff\xfe$\x00", b"$TEXT", b"")] == [True, False, False])
    # -- patch plans --
    from mo2_mcp import patches as pt
    check("patch paths: table, single, repeating, nested, skipped type",
          [pt.paths_for("NPC_", "PKID", True), pt.paths_for("CONT", "CNTO", True), pt.paths_for("NPC_", "AIDT", False),
           pt.paths_for("SNDR", "ANAM", True), pt.paths_for("ARMO", "MOD4", False), pt.paths_for("LAND", "VHGT", False)]
          == [("Packages",), ("Items", "COCT"), ("AIDT",), None, None, None])
    recs_ = [pt.PlanRecord("skyrim.esm", 0x013292, "FacegenForKids.esp", "Kayd", "NPC_",
                           [(("AIDT",), "AI Overhaul.esp"), (("Items", "COCT"), "AI Overhaul.esp")])]
    txt_ = pt.plan_text("Test Patch.esp", recs_)
    check("plan text format", txt_.splitlines() == ["# mo2-mcp patch plan 1|Test Patch.esp",
          "skyrim.esm|013292|FacegenForKids.esp|Kayd|AIDT=AI Overhaul.esp|Items;COCT=AI Overhaul.esp"] and "\r\n" in txt_)
    name_, back_ = pt.read_plan(txt_)
    check("plan round trip", name_ == "Test Patch.esp" and [(r.master, r.object_id, r.winner, r.edid, r.parts) for r in back_]
          == [(r.master, r.object_id, r.winner, r.edid, r.parts) for r in recs_])
    check("plan refuses a file without the header", raises(ValueError, pt.read_plan, "skyrim.esm|000001|x|y|A=b"))
    # face data follows the FaceGen meshes: taken back only from the plugin whose mod provides them
    from mo2_mcp import records as rc
    from fixtures import make_plugin as _mkp
    fd_ = tempfile.mkdtemp()
    def _z(t): return t.encode() + b"\0"
    _mkp(os.path.join(fd_, "FBase.esm"), [], [("NPC_", 0x000100, [("EDID", _z("Kayd")), ("AIDT", b"\x01" * 20), ("TINI", b"\x01\x00")], 0)])
    _mkp(os.path.join(fd_, "FFix.esp"), ["FBase.esm"], [("NPC_", 0x000100, [("EDID", _z("Kayd")), ("AIDT", b"\x02" * 20), ("TINI", b"\x02\x00")], 0)])
    _mkp(os.path.join(fd_, "FWin.esp"), ["FBase.esm"], [("NPC_", 0x000100, [("EDID", _z("Kayd")), ("AIDT", b"\x01" * 20), ("TINI", b"\x01\x00")], 0)])
    srcs_ = [rc.Source(n, os.path.join(fd_, n)) for n in ("FBase.esm", "FFix.esp", "FWin.esp")]
    for s_ in srcs_: rc.probe(s_)
    loss_, _, scan_ = rc.find_losses(srcs_)
    mods_ = {"ffix.esp": "fix mod", "fwin.esp": "kids mod"}
    def parts_of(providers):
        recs, _ = pt.plan(loss_, srcs_, scan_, {"fwin.esp"}, {("fbase.esm", 0x100): providers}, mods_)
        return [(p_, s2) for r in recs for p_, s2 in r.parts], [(k.field, k.reason[:9]) for r in recs for k in r.kept]
    check("face data stays with the winner when the winner's mod provides the FaceGen",
          parts_of({"kids mod"}) == ([(("AIDT",), "FFix.esp")], [("TINI", "face kept")]))
    check("face data comes back when the source's mod provides the FaceGen",
          parts_of({"fix mod"}) == ([(("AIDT",), "FFix.esp"), (("Tint Layers",), "FFix.esp")], []))
    check("face data stays with the winner when another mod's FaceGen is used", parts_of({"other mod"})[1] == [("TINI", "face kept")])
    check("face data comes back when the NPC has no FaceGen (the game builds the face from the record)",
          parts_of(set()) == ([(("AIDT",), "FFix.esp"), (("Tint Layers",), "FFix.esp")], []))
    shutil.rmtree(fd_)
    check("placed references, cells and worlds are not patched (xEdit would copy the parent cell/world too)",
          [pt.paths_for(sg, sb, False) for sg, sb in (("REFR", "XSCL"), ("ACHR", "XLCM"), ("CELL", "XCLW"), ("WRLD", "NAM2"))] == [None] * 4)
    check("the FaceGen in use: the first copy that isn't generated output, with its mod",
          pt.facegen_in_use(["PGPatcher_Output", "Main.esp", "Skyrim - Meshes0.bsa"], {"pgpatcher_output"}, {"main.esp": "kids mod"})
          == {"main.esp", "kids mod"} and pt.facegen_in_use(["PGPatcher_Output"], {"pgpatcher_output"}, {}) == set()
          and pt.facegen_in_use([], set(), {}) == set())
    fd_ = tempfile.mkdtemp()
    _mkp(os.path.join(fd_, "DBase.esm"), [], [("MISC", 0x000300, [("EDID", _z("Coin")), ("DATA", b"\x01" * 8)], 0)])
    _mkp(os.path.join(fd_, "DDel.esp"), ["DBase.esm"], [("MISC", 0x000300, [], 0x20)])
    _mkp(os.path.join(fd_, "DWin.esp"), ["DBase.esm"], [("MISC", 0x000300, [("EDID", _z("Coin")), ("DATA", b"\x01" * 8)], 0)])
    srcs_ = [rc.Source(n, os.path.join(fd_, n)) for n in ("DBase.esm", "DDel.esp", "DWin.esp")]
    for s_ in srcs_: rc.probe(s_)
    loss_, _, scan_ = rc.find_losses(srcs_)
    recs_d, sk_d = pt.plan(loss_, srcs_, scan_, {"dwin.esp"})
    check("a record a loser deleted is skipped, never planned as 'remove every field'",
          recs_d == [] and len(sk_d) == 1 and "deleted" in sk_d[0].reason and "DDel.esp" in sk_d[0].reason)
    shutil.rmtree(fd_)
    # -- saves --
    from mo2_mcp import saves as sv
    from fixtures import make_ess
    for comp_, cname_ in ((0, "none"), (1, "zlib"), (2, "lz4")):
        raw_ = make_ess(["Skyrim.esm", "Update.esm", "Mod.esp"], ["Light.esp"], compression=comp_, player="Åsa", papyrus=5000)
        sv_ = sv.read(raw_)
        check(f"save {cname_}: header, plugins, sections, change forms",
              (sv_.header.player, sv_.header.level, sv_.header.location, sv_.header.save_number, sv_.header.compression)
              == ("Åsa", 3, "Riverwood", 7, comp_)
              and sv_.plugins == ["Skyrim.esm", "Update.esm", "Mod.esp"] and sv_.light_plugins == ["Light.esp"]
              and sv_.sections[0][0] == "Papyrus" and sum(b for _, b in sv_.sections) == sv_.body_size
              and "Other" not in dict(sv_.sections)  # every byte accounted for by a known section
              and [(t, c) for t, c, _ in sv_.change_forms] == [("ACHR", 1), ("REFR", 2)]
              and sv.read_header(raw_) == sv_.header)
    # -- the plugin list only (t28): reads the start of the file, not all of it --
    import io as io_
    class Counted_(io_.BytesIO):
        def __init__(s, b): super().__init__(b); s.got = 0
        def read(s, n=-1):
            b = super().read(n); s.got += len(b); return b
    for comp_, cname_ in ((0, "none"), (1, "zlib"), (2, "lz4")):
        big_ = make_ess(["Skyrim.esm", "Update.esm", "Mod.esp"], ["Light.esp"], compression=comp_, player="Åsa", papyrus=3_000_000)
        fh_ = Counted_(big_); spl_ = sv.read_plugins(fh_)
        check(f"save plugin list {cname_}: header and both plugin lists, reading only the start of a 3 MB save",
              spl_.plugins == ["Skyrim.esm", "Update.esm", "Mod.esp"] and spl_.light_plugins == ["Light.esp"]
              and spl_.header.player == "Åsa" and (comp_ == 1 or len(big_) > 3_000_000) and fh_.got < 1_200_000)
    check("save plugin list: not a save, a cut-off file and a damaged body are SaveErrors",
          raises(sv.SaveError, sv.read_plugins, io_.BytesIO(b"hello world"))
          and raises(sv.SaveError, sv.read_plugins, io_.BytesIO(make_ess(["Skyrim.esm"])[:60]))
          and raises(sv.SaveError, sv.read_plugins, io_.BytesIO(make_ess(["Skyrim.esm"], compression=1, damage="zlib"))))
    raw_ = make_ess(["Skyrim.esm"])
    check("save refuses a truncated file", raises(sv.SaveError, sv.read, raw_[:len(raw_) - 40]))
    check("save refuses a wrong magic", raises(sv.SaveError, sv.read, b"NOT_A_SAVEGAME" + raw_[14:]))
    check("save refuses an Oldrim (version 9) save", raises(sv.SaveError, sv.read, make_ess(["Skyrim.esm"], version=9)))
    check("save refuses a huge claimed size", raises(sv.SaveError, sv.read, make_ess(["Skyrim.esm"], ulen_override=sv.MAX_BODY + 1)))
    check("save filetime as text (UTC)", sv.filetime_text(132_000_000_000_000_000) == "2019-04-17 18:40")
    bad_ = {}
    for dmg_, comp_ in (("shot", 2), ("loc_offset", 0), ("gd_length", 0), ("cf_lensize", 0), ("overlap", 0), ("lz4_offset", 2),
                        ("zlib", 1), ("bomb", 1), ("bomb", 2)):
        try:
            sv.read(make_ess(["Skyrim.esm"], compression=comp_, damage=dmg_)); bad_[f"{dmg_}/{comp_}"] = "read"
        except sv.SaveError:
            pass
        except Exception as e:  # anything else escaping is the bug
            bad_[f"{dmg_}/{comp_}"] = repr(e)[:80]
    check("save: every damaged kind is a SaveError, never another exception", bad_ == {})
    check("save filetime past year 9999 is text, not a crash", sv.filetime_text(0xFFFFFFFFFFFFFFFF) == "invalid date"
          and sv.read(make_ess(["Skyrim.esm"], damage="filetime")).header.filetime == 0xFFFFFFFFFFFFFFFF)
    check("save header with a huge screenshot size", raises(sv.SaveError, sv.read_header, make_ess(["Skyrim.esm"], damage="shot")[:200])
          or raises(sv.SaveError, sv.read, make_ess(["Skyrim.esm"], damage="shot")))
    pap_raw_ = make_ess(["Skyrim.esm"], scripts={"MyQuestScript": 3, "ObjectReference": 2})
    pap_ = sv.papyrus(sv.read(pap_raw_).papyrus)
    check("papyrus: version, defined scripts and instances per script",
          pap_.version == 6 and sorted(pap_.scripts) == ["MyQuestScript", "ObjectReference"]
          and pap_.instances == {"MyQuestScript": 3, "ObjectReference": 2} and pap_.strings >= 2)
    check("papyrus: an index past the string table is a SaveError",
          raises(sv.SaveError, sv.papyrus, sv.read(make_ess(["Skyrim.esm"], scripts={"A": 1}, damage="pap_index")).papyrus))
    check("papyrus: more instances than the block can hold is a SaveError",
          raises(sv.SaveError, sv.papyrus, sv.read(make_ess(["Skyrim.esm"], scripts={"A": 1}, damage="pap_count")).papyrus))
    check("papyrus: a zero-filled block (no version) is a SaveError",
          raises(sv.SaveError, sv.papyrus, sv.read(make_ess(["Skyrim.esm"])).papyrus))
    und_ = sv.papyrus(sv.read(make_ess(["Skyrim.esm"], scripts={"A": 20}, damage="pap_undef")).papyrus)
    check("papyrus: an instance of a script the save doesn't define is counted and listed as undefined",
          und_.instances == {"A": 19, "self": 1} and und_.undefined == ["self"])
    check("papyrus: most instances naming undefined scripts is a misread, a SaveError",
          raises(sv.SaveError, sv.papyrus, sv.read(make_ess(["Skyrim.esm"], scripts={"A": 20}, damage="pap_misread")).papyrus))
    check("papyrus: a cut-short block is a SaveError",
          raises(sv.SaveError, sv.papyrus, sv.read(pap_raw_).papyrus[:30]) and raises(sv.SaveError, sv.papyrus, b""))
    # -- profile backups --
    from mo2_mcp import backups as bk
    bk_ = tempfile.mkdtemp(); bkp_ = os.path.join(bk_, "profile"); bki_ = os.path.join(bk_, "docs"); bkr_ = os.path.join(bkp_, "mo2mcp_backups")
    os.makedirs(bkp_); os.makedirs(bki_)
    def bkw_(path, text):
        with open(path, "w", encoding="utf-8") as f: f.write(text)
    bkw_(os.path.join(bkp_, "modlist.txt"), "# header\n+Mod C\n+Mod B\n-Mod A\n*DLC: Dawnguard\n")
    bkw_(os.path.join(bkp_, "plugins.txt"), "# header\n*Skyrim.esm\n*A.esp\nB.esp\n")
    bkw_(os.path.join(bkp_, "loadorder.txt"), "Skyrim.esm\nA.esp\nB.esp\n")
    bkw_(os.path.join(bki_, "Skyrim.ini"), "[Display]\nfGamma=1.0\n[General]\nsLanguage=ENGLISH\n")
    src_ = bk.sources(bkp_, bki_)
    check("backups.sources: existing files, profile files first, missing ones skipped",
          [os.path.basename(x) for x in src_] == ["modlist.txt", "plugins.txt", "loadorder.txt", "Skyrim.ini"])
    n1_, c1_ = bk.make(bkr_, src_, "set_mods_enabled", "Test", 1795000000.0)
    meta_ = json.load(open(os.path.join(bkr_, n1_, "backup.json"), encoding="utf-8"))
    check("backups.make: copies the files plus backup.json with sizes and hashes",
          c1_ and n1_.endswith(" set_mods_enabled") and sorted(os.listdir(os.path.join(bkr_, n1_))) == sorted(
              ["modlist.txt", "plugins.txt", "loadorder.txt", "Skyrim.ini", "backup.json"])
          and meta_["tool"] == "set_mods_enabled" and meta_["profile"] == "Test"
          and all(len(f["sha256"]) == 64 and f["bytes"] > 0 for f in meta_["files"]))
    n2_, c2_ = bk.make(bkr_, src_, "set_mod_priority", "Test", 1795000100.0)
    check("backups.make: identical files make no new folder, the newest is named", n2_ == n1_ and c2_ is False
          and len(os.listdir(bkr_)) == 1)
    bkw_(os.path.join(bkp_, "plugins.txt"), "# header\n*Skyrim.esm\nA.esp\nB.esp\n")
    n3_, c3_ = bk.make(bkr_, src_, "set_plugins_enabled", "Test", 1795000000.0)
    check("backups.make: a change makes a new folder", c3_ and n3_ != n1_)
    bkw_(os.path.join(bkp_, "plugins.txt"), "# header\n*Skyrim.esm\n*A.esp\n*B.esp\n")
    n4_, _ = bk.make(bkr_, src_, "set_mods_enabled", "Test", 1795000000.0)
    check("backups.make: the same name in the same second gets (2), never overwritten", n4_ == n1_ + " (2)"
          and os.path.isdir(os.path.join(bkr_, n1_)))
    from unittest import mock as mock_
    bkr2_ = os.path.join(bk_, "race"); os.makedirs(bkr2_)
    base2_ = time.strftime('%Y-%m-%d %H%M%S', time.localtime(1795000000.0)) + " set_mods_enabled"
    os.makedirs(os.path.join(bkr2_, base2_ + ".partial"))  # made by another call after this one looked
    with mock_.patch.object(bk, "_exists", lambda p_: False):  # only backups.py's own looks, not the whole process
        try:
            n5_, _ = bk.make(bkr2_, src_, "set_mods_enabled", "Test", 1795000000.0); race_err_ = ""
        except OSError as ex_:
            n5_, race_err_ = "", str(ex_)
    check("backups.make: a folder name taken between looking and making gets the next (n)", n5_ == base2_ + " (2)")
    bkr3_ = os.path.join(bk_, "boom")
    def boom_(*a_, **k_): raise ValueError("boom")
    with mock_.patch.object(bk, "_copy", boom_):
        try:
            bk.make(bkr3_, src_, "set_mods_enabled", "Test", 1795000000.0)
        except ValueError:
            pass
    check("backups.make: any error removes the unfinished .partial folder", os.listdir(bkr3_) == [])
    os.makedirs(os.path.join(bkr_, "2030-01-01 000000 half.partial"))
    ls_ = bk.listing(bkr_)
    check("backups.listing: newest first, .partial folders left out",
          [x["name"] for x in ls_][0] in (n4_, n3_) and len(ls_) == 3 and all(not x["name"].endswith(".partial") for x in ls_)
          and all({"name", "time", "tool", "profile", "files", "bytes"} <= set(x) for x in ls_))
    check("backups.find: an exact name wins over a longer one; a unique start of a name", bk.find(bkr_, n1_) == n1_
          and bk.find(bkr_, n3_[:-5]) == n3_)
    try:
        bk.find(bkr_, "2026"); fa_ = ""
    except ValueError as e:
        fa_ = str(e)
    try:
        bk.find(bkr_, "nothing like this"); fb_ = ""
    except ValueError as e:
        fb_ = str(e)
    check("backups.find: several or no matches is a ValueError naming the candidates",
          n1_ in fa_ and "nothing like this" in fb_ and n1_ in fb_)
    bkw_(os.path.join(bkp_, "modlist.txt"), "# header\n+Mod B\n+Mod C\n-Mod A\n+Sep_separator\n*DLC: Dawnguard\n")
    bkw_(os.path.join(bkp_, "plugins.txt"), "# header\n*Skyrim.esm\nA.esp\nB.esp\n")
    bkw_(os.path.join(bki_, "Skyrim.ini"), "[Display]\nfGamma=1.1\n[General]\nsLanguage=ENGLISH\nbNew=1\n")
    bkw_(os.path.join(bkp_, "modlist.txt"), "# header\n+Mod B\n-Mod C\n-Mod A\n+Sep_separator\n*DLC: Dawnguard\n")
    cmp_ = bk.compare(os.path.join(bkr_, n1_), src_)
    check("backups.compare: mods disabled/added/moved, a * line unchanged",
          cmp_["mods"] == {"disabled": ["Mod C"], "added": ["Sep_separator"], "moved": ["Mod B"]})
    check("backups.compare: plugins deactivated", cmp_["plugins"] == {"deactivated": ["A.esp"]})
    check("backups.compare: INI value changed and line added",
          cmp_["ini"] == {"Skyrim.ini": {"changed": ["[Display] fGamma: 1.0 -> 1.1"], "added": ["[General] bNew = 1"]}})
    same_ = bk.compare(os.path.join(bkr_, bk.make(bkr_, src_, "x", "Test", 1795000500.0)[0]), src_)
    check("backups.compare: no changes says same", same_ == {"same": True})
    os.makedirs(os.path.join(bkr_, "2031-01-01 000000 tampered"))
    with open(os.path.join(bkr_, "2031-01-01 000000 tampered", "backup.json"), "w") as f:
        json.dump({"time": "not a number", "files": [1, {"name": 5}]}, f)
    check("backups: a tampered backup.json is skipped, never blocks listing or new backups",
          not raises(Exception, bk.listing, bkr_) and all(x["name"] != "2031-01-01 000000 tampered" for x in bk.listing(bkr_))
          and not raises(Exception, bk.make, bkr_, src_, "after_tamper", "Test", 1795000600.0))
    real_copy_ = bk._copy
    def racing_copy_(a_, b_):
        if os.path.basename(a_) == "plugins.txt":
            bkw_(a_, "# saved by MO2 just now\n*Skyrim.esm\n")
        return real_copy_(a_, b_)
    with mock_.patch.object(bk, "_copy", racing_copy_):  # only backups.py's copies
        nr_, _ = bk.make(bkr_, src_, "racing", "Test", 1795000700.0)
    bkw_(os.path.join(bkp_, "plugins.txt"), "# header\n*Skyrim.esm\n*A.esp\n*Raced.esp\n")
    real_rename_ = bk._rename
    taken_once_ = []
    def taken_rename_(a_, b_):  # another call finishes the same name in the same second, just before this one
        if not taken_once_:
            taken_once_.append(b_)
            os.makedirs(b_); open(os.path.join(b_, "other.txt"), "w").close()
        return real_rename_(a_, b_)
    base6_ = time.strftime('%Y-%m-%d %H%M%S', time.localtime(1795000800.0)) + " same_second"
    with mock_.patch.object(bk, "_rename", taken_rename_):
        try:
            n6_, _ = bk.make(bkr_, src_, "same_second", "Test", 1795000800.0); err6_ = ""
        except OSError as ex_:
            n6_, err6_ = "", str(ex_)
    check("backups.make: another call finishing the same name in the same second gets that name; this backup takes the next (n), and nothing is lost",
          n6_ == base6_ + " (2)" and os.path.isfile(os.path.join(bkr_, base6_, "other.txt"))
          and os.path.isfile(os.path.join(bkr_, n6_, "plugins.txt")) and not any(x.startswith(base6_) and x.endswith(".partial") for x in os.listdir(bkr_)))
    mr_ = json.load(open(os.path.join(bkr_, nr_, "backup.json"), encoding="utf-8"))
    check("backups.make: backup.json describes the copied files, even when one changed while copying",
          all(f["sha256"] == bk._sha(os.path.join(bkr_, nr_, f["name"])) and f["bytes"] == os.path.getsize(os.path.join(bkr_, nr_, f["name"]))
              for f in mr_["files"]))
    shutil.rmtree(bk_)
    # -- Load Order Library --
    from mo2_mcp import lol
    from fixtures import FakeLol
    fl_ = FakeLol(); lol_api0_ = lol.API; lol.API = fl_.url
    ld_ = tempfile.mkdtemp()
    def lw_(n, data):
        with open(os.path.join(ld_, n), "wb") as f: f.write(data)
    lw_("modlist.txt", "+Mod Å\r\n-Other\r\n".encode()); lw_("plugins.txt", b"*A.esp\r\n"); lw_("loadorder.txt", b"A.esp\r\n")
    lw_("skyrim.ini", b"[General]\r\nsLanguage=ENGLISH\r\n"); lw_("archives.txt", b"x"); lw_("backup.json", b"{}")
    check("lol.pick: the lists and INIs, never archives.txt or backup.json",
          sorted(os.path.basename(x) for x in lol.pick(ld_, True)) == ["loadorder.txt", "modlist.txt", "plugins.txt", "skyrim.ini"]
          and sorted(os.path.basename(x) for x in lol.pick(ld_, False)) == ["loadorder.txt", "modlist.txt", "plugins.txt"])
    lw_("p1.txt", b"ok\nC:\\Users\\Tester\\Documents\nmy OneDrive folder\nmail me@example.com\njdoeX is not the user\nby jdoe here\n")
    hits_ = lol.personal_hits([os.path.join(ld_, "p1.txt")], "jdoe")
    check("lol.personal_hits: Users path, OneDrive, email, the whole-word username; not a longer word",
          hits_ == ["p1.txt line 2: \\Users\\ path", "p1.txt line 3: OneDrive", "p1.txt line 4: email address",
                    "p1.txt line 6: Windows username"] and lol.personal_hits(lol.pick(ld_, True), "jdoe") == [])
    check("lol: a generic username or computer name (User, PC, Gaming) isn't looked for: it would refuse every upload; a short real one still is",
          lol.personal_kinds("[General]\nsName=User Gaming PC skyrim", "User", "PC") == []
          and lol.personal_kinds("x by gaming here", "jdoe", "GAMING") == [] and lol.personal_kinds("by Bo here", "Bo", "") == ["Windows username"]
          and lol.personal_kinds("by DESKTOP-RI9X here", "jdoe", "DESKTOP-RI9X") == ["computer name"])
    check("lol: a version string like Mod@1.0 is no email address; real ones are",
          lol.personal_kinds("Mod@1.0 and v@2.3.4", "jdoe") == []
          and lol.personal_kinds("mail a.b+c@sub.example.co.uk", "jdoe") == ["email address"]
          and lol.personal_kinds("name@example.com", "") == ["email address"])
    check("lol: plugin and archive names with @ are no email address",
          lol.personal_kinds("*SomeMod@1.0.esp", "jdoe") == [] and lol.personal_kinds("Patch@v2.esp", "") == []
          and lol.personal_kinds("+Foo@Bar.esm", "") == [] and lol.personal_kinds("x@y.bsa z@w.7z", "") == [])
    check("lol: the computer name as a whole word, not inside another word",
          lol.personal_kinds("built on DESKTOP-AB12 today", "jdoe", "desktop-ab12") == ["computer name"]
          and lol.personal_kinds("xDESKTOP-AB12x", "jdoe", "DESKTOP-AB12") == []
          and lol.personal_kinds("DESKTOP-AB12", "jdoe", "") == [])
    body_, ctype_ = lol.multipart([("name", "Lista Å"), ("game", "4")], [os.path.join(ld_, "modlist.txt")])
    from email.parser import BytesParser as BP_
    from email.policy import default as DP_
    mp_ = list(BP_(policy=DP_).parsebytes(b"Content-Type: " + ctype_.encode() + b"\r\n\r\n" + body_).iter_parts())
    check("lol.multipart: fields and files round-trip, UTF-8 and CRLF kept",
          [p.get_param("name", header="content-disposition") for p in mp_] == ["name", "game", "files[]"]
          and mp_[0].get_payload(decode=True).decode() == "Lista Å" and mp_[2].get_filename() == "modlist.txt"
          and mp_[2].get_payload(decode=True) == "+Mod Å\r\n-Other\r\n".encode())
    fl_.reply = {"data": {"slug": "my-list", "private": True, "expires": "2026-11-23T20:00:00Z", "files": [{"clean_name": "modlist.txt"}]}}
    got_ = lol.send([("name", "L"), ("game", "4")], lol.pick(ld_, False))
    rq_ = fl_.requests[-1]
    check("lol.send: anonymous create posts to /lists with Accept, no Authorization, three files",
          got_["slug"] == "my-list" and rq_["path"] == "/v1/lists" and rq_["headers"].get("Accept") == "application/json"
          and "Authorization" not in rq_["headers"] and [p[0] for p in fl_.parts()].count("files[]") == 3)
    fl_.status = 200
    lol.send([("name", "L")], lol.pick(ld_, False), token="SECRET-TOKEN-123", slug="my-list")
    rq_ = fl_.requests[-1]
    check("lol.send: an update posts to /lists/<slug> with Bearer and _method=PATCH (the site refuses PUT)",
          rq_["path"] == "/v1/lists/my-list" and rq_["headers"].get("Authorization") == "Bearer SECRET-TOKEN-123"
          and ("_method", None, b"PATCH") in fl_.parts())
    fl_.status = 401; fl_.reply = {"message": "Unauthenticated."}
    try:
        lol.send([("name", "L")], lol.pick(ld_, False), token="SECRET-TOKEN-123"); e401_ = None
    except lol.LolError as e:
        e401_ = e
    check("lol.send: 401 names the lol_token setting and never holds the token",
          e401_ is not None and "Load Order Library token" in str(e401_) and "Tools > Moth Priest" in str(e401_) and "SECRET-TOKEN-123" not in str(e401_) + repr(e401_)
          + repr(e401_.__cause__) + repr(e401_.__context__))
    fl_.status = 422; fl_.reply = {"message": "The game field is required."}
    try:
        lol.send([("name", "L")], lol.pick(ld_, False)); e422_ = ""
    except lol.LolError as e:
        e422_ = str(e)
    check("lol.send: 422 gives the site's message", "422" in e422_ and "The game field is required." in e422_)
    thief_ = FakeLol()
    fl_.status = 302; fl_.reply = {"data": {"slug": "x"}}
    real_handler_ = fl_.server.RequestHandlerClass
    class RH_(real_handler_):
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0); self.rfile.read(n)
            fl_.requests.append({"path": self.path, "headers": dict(self.headers), "body": b""})
            self.send_response(302); self.send_header("Location", thief_.url + "/steal"); self.send_header("Content-Length", "0"); self.end_headers()
    fl_.server.RequestHandlerClass = RH_
    try:
        lol.send([("name", "L")], lol.pick(ld_, False), token="SECRET-TOKEN-123"); e302_ = ""
    except lol.LolError as e:
        e302_ = str(e)
    fl_.server.RequestHandlerClass = real_handler_
    check("lol.send: a redirect is refused and the token never goes to another host",
          "302" in e302_ and not thief_.requests)
    thief_.close()
    with open(os.path.join(ld_, "ansi.ini"), "wb") as f: f.write("[Display]\r\nsScreenShotBaseName=D:\\Bilder\\\u00c5sa\\Shot\r\n".encode("cp1252"))
    check("lol.personal_hits: a non-ASCII username in an ANSI (cp1252) INI is found",
          lol.personal_hits([os.path.join(ld_, "ansi.ini")], "\u00c5sa") == ["ansi.ini line 2: Windows username"])
    fl_.status = 201
    n_before_ = len(fl_.requests)
    check("lol.send: a bad slug is refused before any request",
          raises(lol.LolError, lol.send, [("name", "L")], lol.pick(ld_, False), "T", "../x") and len(fl_.requests) == n_before_)
    fl_.status = 201
    fl_.close()
    try:
        lol.send([("name", "L")], lol.pick(ld_, False), timeout=3); enet_ = ""
    except lol.LolError as e:
        enet_ = str(e)
    check("lol.send: an unreachable site is a LolError saying the network failed", "network" in enet_.lower())
    lol.API = lol_api0_
    shutil.rmtree(ld_)
    # -- NIF --
    from mo2_mcp import nif
    from fixtures import make_nif, nif_texture_set, nif_effect_shader
    slots = ["textures\\a_d.dds", "textures\\a_n.dds"] + [""] * 6
    n1 = make_nif([("NiNode", bytes(8)), ("BSShaderTextureSet", nif_texture_set(slots))])
    r = nif.read(n1)
    check("nif texture set", r.blocks == ["NiNode", "BSShaderTextureSet"] and r.bs_version == 100
          and [(t.block, t.kind, t.slot, t.path) for t in r.textures] == [(1, "set", "diffuse", "textures\\a_d.dds"), (1, "set", "normal", "textures\\a_n.dds")])
    r = nif.read(make_nif([("BSEffectShaderProperty", nif_effect_shader("textures\\fx\\a.dds", "textures\\fx\\g.dds"))]))
    check("nif effect shader", [(t.kind, t.slot, t.path) for t in r.textures] == [("effect", "source", "textures\\fx\\a.dds"), ("effect", "greyscale", "textures\\fx\\g.dds")])
    from fixtures import nif_lighting_shader, nif_shape
    r = nif.read(make_nif([("BSTriShape", nif_shape(0)), ("BSLightingShaderProperty", nif_lighting_shader(1, 0x81, 0x10, 2, name=0)),
                           ("BSShaderTextureSet", nif_texture_set(slots)),
                           ("BSEffectShaderProperty", nif_effect_shader("textures\\fx\\a.dds", ""))], strings=["Plate"]))
    sh = r.shaders[0] if r.shaders else None
    check("nif lighting shader", sh is not None and (sh.block, sh.kind, sh.name, sh.shader_type, sh.texture_set) == (1, "lighting", "Plate", "EnvironmentMap", 2)
          and {"specular", "environment_map", "double_sided"} <= set(sh.flags) and "parallax" not in sh.flags)
    su_ = nif.slot_use
    check("nif slot use by shader type (nif.xml + CommonLibSSE's lighting materials): what each slot is and "
          "whether the vanilla shader reads it",
          su_(0, "SkinTint", []) == ("diffuse", True) and su_(1, "HairTint", []) == ("normal", True)
          and su_(3, "FaceTint", []) == ("detail", True) and su_(6, "FaceTint", []) == ("tint", True)
          and su_(2, "FaceTint", []) == ("subsurface", True) and su_(4, "FaceTint", [])[1] is False
          and su_(2, "SkinTint", []) == ("glow", False) and su_(2, "SkinTint", ["soft_lighting"]) == ("rim/soft light", True)
          and su_(6, "SkinTint", [])[1] is False and su_(6, "HairTint", [])[1] is False and su_(3, "HairTint", [])[1] is False
          and su_(2, "Glow", []) == ("glow", True) and su_(3, "Parallax", []) == ("height", True)
          and su_(3, "ParallaxOcclusion", []) == ("height", True) and su_(3, "Default", [])[1] is False
          and su_(4, "EnvironmentMap", []) == ("cubemap", True) and su_(5, "EyeEnvironmentMap", []) == ("envmask", True)
          and su_(6, "EnvironmentMap", [])[1] is False and su_(6, "MultiLayerParallax", []) == ("inner layer", True)
          and su_(3, "MultiLayerParallax", [])[1] is False
          and su_(7, "Default", []) == ("backlight", False) and su_(7, "Default", ["back_lighting"]) == ("backlight", True)
          and su_(7, "Default", ["model_space_normals"]) == ("specular", True)
          and su_(4, "TreeAnim", []) == ("cubemap", None) and su_(6, "Snow", [])[1] is None)
    r2_ = nif.read(make_nif([("BSTriShape", nif_shape(0)), ("BSLightingShaderProperty", nif_lighting_shader(4, 0, 0, 2, name=0)),
                             ("BSShaderTextureSet", nif_texture_set(["textures\f_d.dds", "", "", "textures\f_detail.dds", "",
                                                                     "textures\f_unread.dds", "textures\f_tint.dds", ""]))], strings=["Head"]))
    check("nif: each texture-set slot knows its number, and texture_use gives the shader type, its use and whether "
          "the vanilla shader reads it",
          [(t.index, nif.texture_use(r2_, t)) for t in r2_.textures]
          == [(0, ("FaceTint", "diffuse", True)), (3, ("FaceTint", "detail", True)), (5, ("FaceTint", "envmask", False)),
              (6, ("FaceTint", "tint", True))]
          and nif.texture_use(nif.read(make_nif([("BSShaderTextureSet", nif_texture_set(slots))])),
                              nif.read(make_nif([("BSShaderTextureSet", nif_texture_set(slots))])).textures[0]) == (None, None, None))
    check("nif effect shader block", len(r.shaders) == 2 and (r.shaders[1].kind, r.shaders[1].shader_type, r.shaders[1].texture_set) == ("effect", None, None))
    check("nif shape names", r.names == {0: "Plate", 1: "Plate"})
    check("nif fallout 4 refused", raises(nif.NifError, nif.read, make_nif([("NiNode", bytes(8))], bs_version=130)))
    check("nif bs 82 (early LE)", nif.read(make_nif([("BSShaderTextureSet", nif_texture_set(slots))], bs_version=82)).bs_version == 82)
    check("asset_path cuts absolute and build paths at the folder",
          assets.asset_path(b"c:\\work\\export\\textures (sse)\\textures\\cubemaps\\a_e.dds\0", "textures") == "textures\\cubemaps\\a_e.dds"
          and assets.asset_path(b"skyrimhd\\build\\pc\\data\\textures\\dlc01\\p.dds\0", "textures") == "textures\\dlc01\\p.dds"
          and assets.asset_path(b"landscape\\textures\\x.dds\0", "textures") == "textures\\landscape\\textures\\x.dds")
    check("nif le header", nif.read(make_nif([("BSShaderTextureSet", nif_texture_set(slots))], bs_version=83)).bs_version == 83)
    check("nif truncated", raises(nif.NifError, nif.read, n1[:-10]) and raises(nif.NifError, nif.read, b"not a nif")
          and raises(ValueError, nif.read, n1[:60]))
    pbad = make_plugin(os.path.join(pd, "Bad.esp"), ["Base.esm"], [
        ("STAT", 0x01000900, [("EDID", z("Fine")), ("MODL", z("fine.nif"))], 0),
        ("STAT", 0x01000901, [("EDID", z("Damaged")), ("MODL", z("damaged.nif"))], 0x40000)])
    raw = bytearray(open(pbad, "rb").read()); raw[-6:] = b"\xff" * 6; open(pbad, "wb").write(bytes(raw))  # break the zlib stream
    asks_b, _, errors = assets.wanted_assets(srcs(pb, pbad))
    check("assets damaged record: run goes on, plugin reported", any(a.path == "meshes\\fine.nif" for a in asks_b)
          and errors == {"Bad.esp": 1})

def peinfo_pure():
    """Version information inside Windows program files (what Explorer shows under Details), read in plain Python."""
    from mo2_mcp import peinfo as PI
    from fixtures import make_versioned_pe, version_blob, version_node
    d_ = tempfile.mkdtemp(); p_ = lambda n: os.path.join(d_, n)
    ckpe_ = make_versioned_pe(p_("winhttp.dll"), file_version="0.6.233.0", strings={
        "ProductName": "Creation Kit Platform Extended Project", "FileDescription": "CKPE loader", "CompanyName": "perchik71",
        "ProductVersion": "0.6.233.0"})
    v_ = PI.version_info(ckpe_)
    check("peinfo: product name, description, company and both versions are read from the file",
          v_.get("ProductName") == "Creation Kit Platform Extended Project" and v_.get("FileDescription") == "CKPE loader"
          and v_.get("CompanyName") == "perchik71" and v_.get("ProductVersion") == "0.6.233.0"
          and v_.get("fixed_file_version") == "0.6.233.0")
    # A false start first: the name VS_VERSION_INFO in a string table, without the fixed part after it.
    fake_ = struct.pack("<HHH", 100, 52, 0) + "VS_VERSION_INFO".encode("utf-16-le") + bytes(62)  # a header, no signature
    two_ = make_versioned_pe(p_("two.dll"), prefix=fake_, file_version="1.7.104.0",
                             tables={"041d04b0": {"ProductName": "Svenska"}, "040904b0": {"ProductName": "English"}})
    v_ = PI.version_info(two_)
    check("peinfo: a name without a real header after it is skipped; of several languages the English table is used",
          v_.get("fixed_file_version") == "1.7.104.0" and v_.get("ProductName") == "English")
    one_ = make_versioned_pe(p_("one.dll"), tables={"041d04b0": {"ProductName": "Svenska"}})
    check("peinfo: without an English table the first one is used", PI.version_info(one_).get("ProductName") == "Svenska")
    open(p_("text.dll"), "wb").write(b"not a program at all")
    open(p_("empty.exe"), "wb").write(b"")
    bare_ = make_versioned_pe(p_("bare.exe"), blob=b"")
    check("peinfo: a file that isn't a program, an empty file and a program without version information give {}",
          PI.version_info(p_("text.dll")) == {} and PI.version_info(p_("empty.exe")) == {} and PI.version_info(bare_) == {}
          and PI.version_info(p_("missing.dll")) == {})
    # Hostile version blocks: none may hang, recurse for ever or raise.
    good_ = version_blob({"ProductName": "Fine"})
    zero_ = bytearray(good_); zero_[40 + 52 + 0:40 + 52 + 2] = b"\0\0"  # StringFileInfo claims length 0
    self_ = bytearray(good_); struct.pack_into("<H", self_, 40 + 52, 0xFFF0)  # a child longer than its parent
    cut_ = good_[:len(good_) // 2]
    strlen_ = version_blob(tables={"040904b0": {}})
    bad_value_ = version_node("VS_VERSION_INFO", struct.pack("<13I", 0xFEEF04BD, 0x10000, 0x10002, 0x30004, 0x10002, 0x30004, 0, 0, 0, 0, 0, 0, 0),
                              children=[version_node("StringFileInfo", text=True, children=[version_node("040904b0", children=[
                                  version_node("ProductName", "No end".encode("utf-16-le"), text=True, value_length=500)])])])
    t0_ = time.time()
    res_ = [PI.version_info(make_versioned_pe(p_(f"h{i}.dll"), blob=bytes(b))) for i, b in enumerate((zero_, self_, cut_, strlen_, bad_value_))]
    print("peinfo hostile:", res_)
    check("peinfo: damaged version blocks (zero length, a child past its parent, cut off) still give the fixed version, quickly",
          all(r.get("fixed_file_version") == "1.2.3.4" for r in res_[:2]) and isinstance(res_[2], dict)
          and res_[3].get("fixed_file_version") == "1.2.3.4" and time.time() - t0_ < 2)
    check("peinfo: a text value without its end mark stops at the end of its node", res_[4].get("ProductName") == "No end")
    huge_ = make_versioned_pe(p_("huge.dll"), resource_size=0x7FFFFFFF, strings={"ProductName": "Big claim"})
    import tracemalloc as tm_
    tm_.start(); r_ = PI.version_info(huge_); peak_ = tm_.get_traced_memory()[1]; tm_.stop()
    check("peinfo: a resource section that claims 2 GB is read only as far as the file goes",
          r_.get("ProductName") == "Big claim" and peak_ < 20 * 1024 * 1024)
    far_ = make_versioned_pe(p_("far.dll"), prefix=bytes(256), strings={"ProductName": "Far in"})
    max0_ = PI.MAX_READ; PI.MAX_READ = 128
    try:
        capped_ = PI.version_info(far_)
    finally:
        PI.MAX_READ = max0_
    check("peinfo: only the first MAX_READ bytes of the resource section are read",
          capped_ == {} and PI.version_info(far_).get("ProductName") == "Far in")
    check("peinfo: game versions compare the same with or without a trailing .0 or SKSE's underscores",
          PI.short_version("1.7.104.0") == "1.7.104" and PI.short_version("1_7_104") == "1.7.104"
          and PI.short_version("1.6.1170.0") == "1.6.1170" and PI.short_version("2.0.0.0") == "2.0" and PI.short_version("") == "")

def gamefolder_pure():
    """The game's own folder and the real Data folder: what is there besides the plain game, and what changed."""
    from mo2_mcp import gamefolder as GF
    from fixtures import make_versioned_pe
    base_ = tempfile.mkdtemp(); g_ = os.path.join(base_, "Skyrim Special Edition"); d_ = os.path.join(g_, "Data")
    def put_(rel, data=b"x"):
        full_ = os.path.join(g_, *rel.split("/")); os.makedirs(os.path.dirname(full_), exist_ok=True)
        open(full_, "wb").write(data); return full_
    def pe_(rel, **kw):
        full_ = os.path.join(g_, *rel.split("/")); os.makedirs(os.path.dirname(full_), exist_ok=True)
        return make_versioned_pe(full_, **kw)
    pe_("SkyrimSE.exe", file_version="1.7.104.0", strings={"ProductName": "Skyrim Special Edition"})
    for n_ in ("SkyrimSELauncher.exe", "Bink2w64.DLL", "steam_api64.dll", "installscript.vdf", "Skyrim.ccc", "High.ini"):
        put_(n_)
    os.makedirs(os.path.join(g_, "Skyrim"))
    put_("skse64_loader.exe"); put_("skse64_1_7_104.dll"); put_("skse64_1_6_1170.dll")
    put_("CreationKit.exe"); put_("CreationKit.ini"); put_("flowchartx64.dll"); put_("Papyrus Compiler/PapyrusCompiler.exe")
    pe_("winhttp.dll", file_version="0.6.233.0", strings={"ProductName": "Creation Kit Platform Extended Project"})
    put_("ckpe_loader.exe")
    pe_("d3d11.dll", file_version="0.5.0.3", strings={"ProductName": "ENBSeries"}); put_("enbseries.ini")
    put_("dxgi.dll"); put_("mystery.dll"); put_("helper.asi"); put_("notes.txt"); os.makedirs(os.path.join(g_, "Weird"))
    for n_ in ("Skyrim.esm", "Update.esm", "ccBGSSSE001-Fish.esm", "ccBGSSSE001-Fish.bsa", "Skyrim - Textures0.bsa",
               "_ResourcePack.esl", "_ResourcePack.bsa", "MarketplaceTextures.bsa", "Video/BGS_Logo.bik"):
        put_("Data/" + n_)
    put_("Data/MyMod.esp"); put_("Data/SKSE/Plugins/Stray.dll"); put_("Data/Scripts/foo.pex")
    put_("Data/Source/Scripts/a.psc", b"x" * 1000); put_("Data/Source/Scripts/b.psc", b"x" * 1000)
    put_("Data/Scripts.zip"); put_("Data/DialogueViews/v.xml"); put_("Data/ShaderCache/s.bin")
    r_ = GF.scan(g_, d_)
    print("gamefolder:", json.dumps({k: v for k, v in r_.items() if k != "state"})[:1500])
    names_ = lambda grp: sorted(x["name"] for x in r_["groups"].get(grp, []))
    att_ = " | ".join(r_["attention"])
    check("gamefolder: the game version is read from SkyrimSE.exe", r_["game_version"] == "1.7.104")
    check("gamefolder: the plain game's own files, in any letter case, are grouped as the game",
          {"SkyrimSE.exe", "SkyrimSELauncher.exe", "Bink2w64.DLL", "steam_api64.dll", "Skyrim.ccc", "High.ini", "Data", "Skyrim"} <= set(names_("Game")))
    check("gamefolder: SKSE, the Creation Kit, CKPE (winhttp.dll by its product name) and ENB (d3d11.dll by its product name) are grouped",
          names_("SKSE") == ["skse64_1_6_1170.dll", "skse64_1_7_104.dll", "skse64_loader.exe"]
          and {"CreationKit.exe", "CreationKit.ini", "flowchartx64.dll", "Papyrus Compiler"} <= set(names_("Creation Kit"))
          and names_("CKPE") == ["ckpe_loader.exe", "winhttp.dll"] and names_("ENB") == ["d3d11.dll", "enbseries.ini"])
    by_ = {x["name"]: x for grp in r_["groups"].values() for x in grp}
    check("gamefolder: program files show their version and product; DLLs the game loads by name say so",
          by_["winhttp.dll"].get("version") == "0.6.233.0" and by_["SkyrimSE.exe"].get("version") == "1.7.104.0" and by_["winhttp.dll"].get("product") == "Creation Kit Platform Extended Project"
          and "loaded" in by_["winhttp.dll"].get("note", "") and "loaded" in by_["d3d11.dll"].get("note", ""))
    check("gamefolder: an SKSE build for another game version is noted as not used",
          "1.6.1170" in by_["skse64_1_6_1170.dll"].get("note", "") and not any(a.startswith("SKSE") for a in r_["attention"]))
    check("gamefolder: unknown DLLs, a loaded-by-name DLL nobody claims and .asi files need attention; an unknown text file or folder doesn't",
          "dxgi.dll" in att_ and "mystery.dll" in att_ and "helper.asi" in att_ and "notes.txt" not in att_ and "Weird" not in att_
          and {"dxgi.dll", "mystery.dll", "helper.asi", "notes.txt", "Weird"} <= set(names_("Unknown")))
    out_ = {x["name"]: x for x in r_["data_outside_mo2"]}
    check("gamefolder: the real Data folder lists what isn't the base game (official plugins, their archives, Creation Club, the intro video are left out)",
          sorted(out_) == ["DialogueViews", "MyMod.esp", "SKSE", "Scripts", "Scripts.zip", "ShaderCache", "Source"])
    check("gamefolder: Data folders show file count and size, and Creation Kit material is named as such",
          out_["Source"]["files"] == 2 and out_["Source"]["size"] == 2000 and out_["Source"].get("likely") == "Creation Kit"
          and out_["Scripts.zip"].get("likely") == "Creation Kit" and out_["DialogueViews"].get("likely") == "Creation Kit")
    check("gamefolder: a plugin, an SKSE DLL and loose scripts in the real Data folder need attention; Creation Kit sources don't",
          "MyMod.esp" in att_ and "Stray.dll" in att_ and "foo.pex" in att_ and "Source" not in att_ and "Scripts.zip" not in att_)
    check("gamefolder: nothing in the folder is changed by looking", os.path.isfile(os.path.join(g_, "mystery.dll")) and sorted(os.listdir(d_))
          == sorted(["Skyrim.esm", "Update.esm", "ccBGSSSE001-Fish.esm", "ccBGSSSE001-Fish.bsa", "Skyrim - Textures0.bsa", "_ResourcePack.esl",
                     "_ResourcePack.bsa", "MarketplaceTextures.bsa", "Video", "MyMod.esp", "SKSE", "Scripts", "Source", "Scripts.zip",
                     "DialogueViews", "ShaderCache"]))
    check("gamefolder: MO2's game version differing from SkyrimSE.exe is said",
          "1.6.1170" in " | ".join(GF.scan(g_, d_, mo2_version="1.6.1170.0")["attention"])
          and not any("MO2 reports" in a for a in GF.scan(g_, d_, mo2_version="1.7.104.0")["attention"]))
    # SKSE problems
    os.remove(os.path.join(g_, "skse64_1_7_104.dll"))
    a2_ = " | ".join(GF.scan(g_, d_)["attention"])
    check("gamefolder: SKSE built only for another game version needs attention, naming both versions",
          "SKSE" in a2_ and "1.6.1170" in a2_ and "1.7.104" in a2_)
    put_("skse64_1_7_104.dll"); os.remove(os.path.join(g_, "skse64_loader.exe"))
    check("gamefolder: SKSE's DLL without its loader needs attention", "skse64_loader.exe" in " | ".join(GF.scan(g_, d_)["attention"]))
    put_("skse64_loader.exe")
    # what changed since the last check
    s1_ = GF.scan(g_, d_)["state"]
    os.remove(os.path.join(g_, "notes.txt")); put_("newfile.dll")
    pe_("winhttp.dll", file_version="0.7.0.0", strings={"ProductName": "Creation Kit Platform Extended Project"})
    put_("Data/New.esp"); put_("Data/Source/Scripts/c.psc")
    s2_ = GF.scan(g_, d_)["state"]
    ch_ = GF.changes(s1_, s2_)
    print("gamefolder changes:", ch_)
    check("gamefolder: added, removed and changed files since the last check, in the game folder and the Data folder",
          ch_["added"] == ["Data\\New.esp", "newfile.dll"] and ch_["removed"] == ["notes.txt"]
          and {"name": "winhttp.dll", "was": "0.6.233.0", "now": "0.7.0.0"} in ch_["changed"]
          and any(c["name"] == "Data\\Source" and "2 files" in c["was"] and "3 files" in c["now"] for c in ch_["changed"]))
    check("gamefolder: no changes give empty lists", GF.changes(s2_, s2_) == {"added": [], "removed": [], "changed": []})
    # where the last check is kept
    GF.FILE = os.path.join(base_, "kept", "game-folder.json")
    try:
        check("gamefolder: no remembered check at first", GF.load(g_) is None)
        GF.save(g_, s1_); GF.save(os.path.join(base_, "Other Game"), s2_)
        check("gamefolder: the last check is remembered per game folder", GF.load(g_) == s1_ and GF.load(os.path.join(base_, "Other Game")) == s2_)
        GF.save(g_, s2_)
        check("gamefolder: a new check replaces only that game folder's", GF.load(g_) == s2_ and GF.load(os.path.join(base_, "Other Game")) == s2_)
        open(GF.FILE, "w").write("{not json")
        check("gamefolder: a damaged file counts as no remembered check", GF.load(g_) is None)
        GF.save(g_, s1_)
        check("gamefolder: saving over a damaged file works", GF.load(g_) == s1_)
    finally:
        GF.FILE = None
    check("gamefolder: without LOCALAPPDATA the file would lie next to the plugin under a name git ignores",
          GF.place({}).name == "game-folder.local.json" and "game-folder.local.json" in open(os.path.join(os.path.dirname(__file__), "..", ".gitignore")).read()
          and str(GF.place({"LOCALAPPDATA": base_})) == os.path.join(base_, "Moth Priest", "game-folder.json"))

def theme_install():
    """The Moth Priest theme: shipped in the plugin's theme folder, copied into MO2's stylesheets folder at start."""
    from mo2_mcp import theme as TH
    src_ = Path(TH.SOURCE)
    files_ = [f_.as_posix() for f_ in TH.shipped()]
    sheet_ = (src_ / "Moth Priest.qss").read_text(encoding="utf-8")
    check("theme: the plugin ships Moth Priest.qss and its images, and every image the stylesheet names is shipped",
          "Moth Priest.qss" in files_ and len(files_) > 10
          and all(("Moth Priest/" + m_) in files_ for m_ in re.findall(r"url\(\./Moth Priest/([^)]+)\)", sheet_))
          and "VS15 Dark" in sheet_ and "GNU General Public License" in sheet_)
    mo2_ = Path(tempfile.mkdtemp()); ss_ = mo2_ / "stylesheets"; ss_.mkdir()
    (ss_ / "vs15 Dark.qss").write_text("other theme", encoding="utf-8")
    first_ = TH.install(ss_); again_ = TH.install(ss_)
    (ss_ / "Moth Priest.qss").write_text("an old version", encoding="utf-8")
    fixed_ = TH.install(ss_)
    check("theme: the first start copies the theme into MO2's stylesheets folder; later starts copy nothing unless a file differs (an update), "
          "and other themes are never touched",
          sorted(first_) == sorted(files_) and again_ == [] and fixed_ == ["Moth Priest.qss"]
          and (ss_ / "Moth Priest.qss").read_text(encoding="utf-8") == sheet_
          and (ss_ / "vs15 Dark.qss").read_text(encoding="utf-8") == "other theme"
          and not any(p_.name.endswith(".tmp") for p_ in ss_.rglob("*")))
    check("theme: without a stylesheets folder (an odd install) nothing is written",
          TH.install(mo2_ / "missing") == [] and not (mo2_ / "missing").exists())

def mothreport_pure():
    """The Moth Report: facts and the last report's state become a verdict, what needs you, what changed, and text."""
    from mo2_mcp import mothreport as MR
    d_ = tempfile.mkdtemp()
    t0_ = time.mktime((2026, 11, 28, 21, 10, 0, 0, 0, -1)); t1_ = t0_ + 12 * 3600
    def facts_(when, mods, plugins, items=(), **kw):
        return MR.Facts(profile="Step Guide 3.0", when=when, mods=[{"name": n, "enabled": e, "version": v} for n, e, v in mods],
                        plugins=[{"name": n, "enabled": e} for n, e in plugins], items=list(items), **kw)
    mods0_ = [("SKSE", True, "2.3.1"), ("USSEP", True, "4.3.9"), ("Old Mod", True, ""), ("Spare", False, "")]
    plugins0_ = [("Skyrim.esm", True), ("Unofficial Skyrim Special Edition Patch.esp", True), ("Old.esp", True), ("A.esp", True), ("B.esp", True)]
    f0_ = facts_(t0_, mods0_, plugins0_, game_version="1.7.104", skse_version="2.3.1",
                 crash_logs=[("crash-2026-11-01-10-00-00.log", t0_ - 86400 * 20)], last_backup=t0_ - 3600)
    r0_ = MR.build(f0_, None)
    text0_ = MR.render(r0_)
    print(text0_)
    check("mothreport: nothing found is green, the first report says so and raises no alarm for old crash logs",
          r0_.verdict == "green" and r0_.changes is None and r0_.items == []
          and "🟢 Your game is safe to play." in text0_ and "This is the first report. Next time I'll tell you what changed." in text0_)
    check("mothreport: the text has its title, the build line and the offer of the Full report",
          text0_.startswith("THE MOTH REPORT — Step Guide 3.0 — 2026-11-28 21:10") and "3 of 4 mods on" in text0_
          and "5 plugins on" in text0_ and "game 1.7.104" in text0_ and "SKSE 2.3.1" in text0_ and "last backup 2026-11-28 20:10" in text0_
          and "The Full Moth Report" in text0_ and "Nothing. The moths found no trouble." in text0_)
    amber_ = MR.build(facts_(t1_, mods0_, plugins0_, [MR.Item("amber", "12 files wait in Overwrite.")]), None)
    red_ = MR.build(facts_(t1_, mods0_, plugins0_, [MR.Item("amber", "a"), MR.Item("red", "Old.esp needs Gone.esm, which is not on.")]), None)
    check("mothreport: the worst finding decides the verdict, and red findings come first",
          amber_.verdict == "amber" and "🟡 Play, but read this first." in MR.render(amber_)
          and red_.verdict == "red" and red_.items[0].level == "red" and "🔴 Don't play yet." in MR.render(red_)
          and "🔴 Old.esp needs Gone.esm, which is not on." in MR.render(red_))
    st0_ = MR.state(f0_)
    mods1_ = [("SKSE", True, "2.3.1"), ("USSEP", True, "4.3.10"), ("Spare", True, ""), ("New One", True, "1.0"), ("New Two", False, "")]
    plugins1_ = [("Skyrim.esm", True), ("Unofficial Skyrim Special Edition Patch.esp", True), ("B.esp", True), ("A.esp", False), ("New.esp", True)]
    f1_ = facts_(t1_, mods1_, plugins1_, game_version="1.7.105", skse_version="2.3.1",
                 crash_logs=[("crash-2026-11-29-08-00-00.log", t1_ - 600), ("crash-2026-11-01-10-00-00.log", t0_ - 86400 * 20)],
                 game_folder_changes={"since": "2026-11-28 21:10", "added": ["dxgi.dll"], "removed": [], "changed": [{"name": "winhttp.dll", "was": "0.6.233.0", "now": "0.7.0.0"}]})
    r1_ = MR.build(f1_, st0_)
    ch_ = " | ".join(r1_.changes or [])
    print("mothreport changes:", ch_)
    check("mothreport: mods added, removed, switched on and updated since the last report",
          "2 mods added: New One, New Two" in ch_ and "1 mod removed: Old Mod" in ch_ and "1 mod switched on: Spare" in ch_
          and "1 mod updated: USSEP 4.3.9 → 4.3.10" in ch_)
    check("mothreport: plugins switched on/off, added, removed and moved; the game version and the game folder",
          "1 plugin switched off: A.esp" in ch_ and "1 plugin added: New.esp" in ch_ and "1 plugin removed: Old.esp" in ch_
          and "Load order: 1 plugin moved" in ch_ and "Game updated: 1.7.104 → 1.7.105" in ch_
          and "Game folder: added dxgi.dll; changed winhttp.dll 0.6.233.0 → 0.7.0.0" in ch_)
    check("mothreport: only a crash log newer than the last report needs you",
          [i.text for i in r1_.items if "crash" in i.text.lower()] == ["A new crash log since the last report: crash-2026-11-29-08-00-00.log. "
                                                                       "Ask for read_crash_log, or open it in Documents\\My Games\\Skyrim Special Edition\\SKSE."]
          and r1_.verdict == "amber" and "What has changed since your last report (2026-11-28 21:10)" in MR.render(r1_))
    many_ = MR.build(facts_(t1_, [(f"M{i:02}", True, "") for i in range(12)], []), {"when": t0_, "mods": [], "plugins": []})
    check("mothreport: long lists are cut to five names and a count", "12 mods added: M00, M01, M02, M03, M04 and 7 more" in " | ".join(many_.changes or []))
    same_ = MR.build(f0_, st0_)
    check("mothreport: no changes say so", same_.changes == ["Nothing has changed."])
    full_ = MR.render(r0_, full=["Outputs: all up to date.", "Missing files: none."])
    check("mothreport: the Full report is its own section and replaces the offer",
          "The Full Moth Report\n  • Outputs: all up to date.\n  • Missing files: none." in full_ and "Shall the moths look deeper" not in full_)
    path_ = MR.save(d_, st0_, text0_)
    check("mothreport: the state and the text are kept in the profile folder",
          MR.load(d_) == json.loads(json.dumps(st0_)) and path_ == os.path.join(d_, "Moth Report.txt")
          and open(path_, encoding="utf-8").read() == text0_)
    res_ = {"check_outputs": {"outputs": [{"mod": "Pandora_Output", "verdict": "out of date: rerun Pandora"}, {"mod": "DynDOLOD Output", "verdict": "up to date"}]},
            "missing_assets": {"missing": 3, "vanilla_missing": 10, "nif_textures": {"missing": 2, "vanilla_unread": 1}},
            "check_scripts": {"properties": {"undeclared": 4, "missing_scripts": 1}, "overrides": {"overridden": 2}, "log": {"found": True, "errors": 7}},
            "check_archives": {"summary": {"archives": 40, "problems": 0}},
            "check_animations": {"files": 900, "problems": {"le": 1, "xml": 0}},
            "check_interface": {"problems": {"as3": 0, "lost_skyui": 0}},
            "check_facegen": {"npcs": 300, "head_mismatch": 2, "old_look": 5},
            "check_textures": RuntimeError("archive locked"),
            "check_updates": {"checked": 40, "updates": [
                {"mod": "USSEP", "installed": {"version": "4.3.9b"}, "newer": {"version": "4.3.9c"}},
                {"mod": "SkyUI", "installed": {"version": "6.10"}, "newer": {"version": "6.11"}}],
                "retired": [{"mod": "Old Thing"}], "not_on_nexus": []}}
    fi_, fl_ = MR.full_lines(res_)
    print("mothreport full:", fl_, [i.text for i in fi_])
    check("mothreport: The Full Moth Report has one line per check, in a fixed order, and a check that failed says so",
          len(fl_) == 9 and fl_[0].startswith("Outputs: 1 of 2 out of date") and fl_[-2] == "Textures: could not run: archive locked"
          and fl_[3] == "Archives: 40 checked, none with problems" and fl_[1] == "Missing meshes and textures: 5 that nothing provides (1 in a mesh slot the vanilla game doesn't read)")
    check("mothreport: Nexus updates are one line: which mods have newer files (installed → newer version) and retired files",
          fl_[-1] == "Nexus updates: 2 of 40 checked mods have newer files: USSEP 4.3.9b → 4.3.9c, SkyUI 6.10 → 6.11; "
                     "1 installed file retired by its author")
    check("mothreport: Nexus updates are information only: they never need you or change the verdict",
          not any("Nexus" in i.text or "USSEP" in i.text for i in fi_))
    ci_, cl_ = MR.full_lines({"cell_overlaps": {"cells_shared": 12681, "cells": [
        {"cell": "RiftenWorld 42,-24", "count": 13}, {"cell": "Tamriel -2,16", "count": 12},
        {"cell": "WhiterunBreezehome", "count": 11}, {"cell": "Tamriel 3,-3", "count": 11}],
        "itm_copies": {"count": 2, "plugins": ["AcousticTemplateFixes_USSEP.esp"]}}})
    check("mothreport: Shared cells is one line, busiest three, no cleaning advice (ITMs are often on purpose); information only",
          cl_ == ["Shared cells: 12681 cells edited by two or more mods, busiest RiftenWorld 42,-24 (13), Tamriel -2,16 (12), "
                  "WhiterunBreezehome (11)"]
          and ci_ == [] and MR.full_lines({"cell_overlaps": {"cells_shared": 0}})[1] == ["Shared cells: no cell is edited by two or more mods"])
    up_ = lambda r_: MR.full_lines({"check_updates": r_})[1][0]
    check("mothreport: no updates, nothing to check, and a check Nexus stopped early each say so",
          up_({"checked": 12, "updates": [], "retired": [], "not_on_nexus": []}) == "Nexus updates: all 12 checked mods are up to date"
          and up_({"checked": 0, "updates": [], "retired": [], "not_on_nexus": []}) == "Nexus updates: no mods with Nexus file ids to check"
          and up_({"checked": 5, "updates": [], "retired": [], "not_on_nexus": [], "stopped": "Nexus answered HTTP 429", "unchecked": 30})
          == "Nexus updates: all 5 checked mods are up to date; stopped early (Nexus answered HTTP 429), 30 not checked")
    check("mothreport: out-of-date outputs, missing files and scripts, Oldrim animations and dark faces need you",
          {i.level for i in fi_} == {"amber"} and any("Pandora_Output" in i.text and "rerun Pandora" in i.text for i in fi_)
          and any("1 script" in i.text for i in fi_) and any("Oldrim" in i.text for i in fi_) and any("dark face" in i.text for i in fi_)
          and not any("Archives" in i.text or "Interface" in i.text for i in fi_))
    open(os.path.join(d_, MR.STATE_FILE), "w").write("[1, 2")
    check("mothreport: a damaged state file counts as no previous report", MR.load(d_) is None and MR.load(os.path.join(d_, "none")) is None)
    # -- the newest save (t28) --
    def save_facts_(save):
        return MR.Facts(profile="P", when=t0_, mods=[], plugins=[{"name": "Skyrim.esm", "enabled": True}], newest_save=save)
    ok_save_ = {"file": "Save41_Whiterun.ess", "when": t0_, "player": "Lydia", "level": 12, "location": "Whiterun", "missing": []}
    rs_ = MR.build(save_facts_(ok_save_), None)
    check("newest save: the game's long save names are shortened (Save 19, Autosave 2, Quicksave), other names cut",
          MR.short_save_name("Save19_00000000_0_507269736F6E6572_SleepingGiantInn_000012_20261201203000_3_1.ess") == "Save 19"
          and MR.short_save_name("Autosave2_A1B2C3D4_0_4C756E61_Whiterun_000301_20261201120000_10_1.ess") == "Autosave 2"
          and MR.short_save_name("Quicksave0_A1B2C3D4_0_4C756E61_Whiterun_000301_20261201120000_10_1.ess") == "Quicksave"
          and MR.short_save_name("Before the dragon.ess") == "Before the dragon"
          and MR.short_save_name("x" * 50 + ".ess") == "x" * (MR.SAVE_NAME_MAX - 1) + "…"
          and MR.short_save_name("Saved game of mine.ess") == "Saved game of mine")
    check("newest save: a save that fits the load order is one line under The build, and needs nothing",
          rs_.items == [] and "Newest save: Save 41 (Lydia, level 12, Whiterun), 2026-11-28 21:10 — fits the load order"
          in MR.render(rs_))
    bad_save_ = dict(ok_save_, missing=[{"plugin": "Gone.esp", "status": "not installed"},
                                        {"plugin": "Off.esp", "status": "disabled"},
                                        {"plugin": "InMod.esp", "status": "mod disabled: Some Mod"}])
    rb_ = MR.build(save_facts_(bad_save_), None)
    check("newest save: plugins the save needs that aren't on make it red, each with why, and what to do",
          rb_.verdict == "red" and len(rb_.items) == 1
          and "Your newest save (Save 41) needs 3 plugins that aren't on: Gone.esp (not installed), "
              "Off.esp (switched off), InMod.esp (its mod Some Mod is switched off)" in rb_.items[0].text
          and "load an older save" in rb_.items[0].text and "new game" in rb_.items[0].text
          and "— needs 3 plugins that aren't on" in MR.render(rb_))
    check("newest save: no saves, an unreadable save, and not looked at",
          "Newest save: none in this profile" in MR.render(MR.build(save_facts_({"none": True}), None))
          and MR.build(save_facts_({"file": "Bad.ess", "error": "damaged save: x"}), None).items == []
          and "Newest save: couldn't read Bad (damaged save: x)" in MR.render(MR.build(save_facts_({"file": "Bad.ess", "error": "damaged save: x"}), None))
          and "Newest save" not in MR.render(MR.build(save_facts_(None), None)))
    # -- Community Shaders (t37) --
    def cs_facts_(cs):
        return MR.Facts(profile="P", when=t0_, mods=[], plugins=[{"name": "Skyrim.esm", "enabled": True}], shaders=cs)
    cs_ok_ = {"version": "2-0-1-0", "features": 31, "off_at_boot": 1, "baseline": ["Azurite III CS"], "active": "", "problems": []}
    rc_ = MR.build(cs_facts_(cs_ok_), None)
    check("Moth Report: a Community Shaders line under The build (features, off at boot, chosen presets), needing nothing",
          rc_.items == [] and "Community Shaders 2-0-1-0: 31 features (1 off at boot) · baseline Azurite III CS" in MR.render(rc_))
    check("Moth Report: an active preset is named too; no CS means no line",
          "· active Sky Pack" in MR.render(MR.build(cs_facts_(dict(cs_ok_, active="Sky Pack", off_at_boot=0)), None))
          and "(0 off" not in MR.render(MR.build(cs_facts_(dict(cs_ok_, off_at_boot=0)), None))
          and "Community Shaders" not in MR.render(MR.build(cs_facts_(None), None)))
    rp_ = MR.build(cs_facts_(dict(cs_ok_, problems=["Zed: is an old feature version", "B", "C", "D"])), None)
    check("Moth Report: Community Shaders problems are one yellow line, the first ones named, pointing to the Shaders tab",
          rp_.verdict == "amber" and len(rp_.items) == 1 and rp_.items[0].text.startswith("Community Shaders: 4 problems:")
          and "Zed: is an old feature version" in rp_.items[0].text and "Shaders tab" in rp_.items[0].text)
    # -- plugin slots (t29) --
    from mo2_mcp import espm as ES_
    s_ = ES_.count_slots(["full", "full", "light", "medium", "full"])
    check("plugin slots: full, light and medium plugins are counted apart; Skyrim's limits are 254 full and 4096 light",
          (s_.full, s_.light, s_.medium) == (3, 1, 1) and ES_.FULL_SLOTS == 254 and ES_.LIGHT_SLOTS == 4096
          and ES_.count_slots(["full"]).full_limit == 254 and s_.full_limit == 253)
    check("plugin slots: a plugin's kind comes from its light flag or .esl ending, then its medium flag",
          ES_.plugin_kind(True, False, False) == "light" and ES_.plugin_kind(False, True, False) == "light"
          and ES_.plugin_kind(False, False, True) == "medium" and ES_.plugin_kind(False, False, False) == "full")
    def slot_facts_(full, light=0, medium=0, cands=()):
        pl_ = ([{"name": f"F{i}.esp", "enabled": True, "kind": "full"} for i in range(full)]
               + [{"name": f"L{i}.esp", "enabled": True, "kind": "light"} for i in range(light)]
               + [{"name": f"M{i}.esm", "enabled": True, "kind": "medium"} for i in range(medium)]
               + [{"name": "Off.esp", "enabled": False, "kind": "full"}])
        return MR.Facts(profile="P", when=t0_, mods=[], plugins=pl_, light_candidates=list(cands))
    sr_ = MR.build(slot_facts_(212, 161), None)
    check("plugin slots: the build line shows the full and light slots used, and plenty of room needs nothing",
          "373 plugins on (212 of 254 full slots, 161 of 4096 light)" in MR.render(sr_) and sr_.items == [] and sr_.verdict == "green")
    check("plugin slots: switched-off plugins and plugins without a kind count as nothing / full",
          MR.slots_of([{"name": "a", "enabled": True}, {"name": "b", "enabled": False, "kind": "light"}]).full == 1)
    s240_ = MR.build(slot_facts_(240), None); s241_ = MR.build(slot_facts_(241, cands=[f"C{i}.esp" for i in range(7)]), None)
    check("plugin slots: past 240 full plugins it's yellow, naming plugins that could be light as they are",
          s240_.items == [] and s241_.verdict == "amber" and len(s241_.items) == 1
          and "241 of 254 full plugin slots are used" in s241_.items[0].text
          and "C0.esp, C1.esp, C2.esp, C3.esp, C4.esp and 2 more" in s241_.items[0].text and "plugin_header" in s241_.items[0].text)
    check("plugin slots: without candidates the yellow line still points to plugin_header",
          "plugin_header" in MR.build(slot_facts_(250), None).items[0].text and "could be light" not in MR.build(slot_facts_(250), None).items[0].text)
    s254_, s255_ = MR.build(slot_facts_(254), None), MR.build(slot_facts_(255), None)
    check("plugin slots: 254 full plugins still load (yellow); 255 can't (red, don't play)",
          s254_.verdict == "amber" and s255_.verdict == "red" and "255 full plugins are on" in s255_.items[0].text
          and "254" in s255_.items[0].text)
    check("plugin slots: with medium plugins one full slot goes to them, so 254 full plugins are too many",
          MR.build(slot_facts_(254, medium=1), None).verdict == "red"
          and "254 of 253" not in MR.render(MR.build(slot_facts_(200, medium=2), None))
          and "200 of 253 full slots, 0 of 4096 light, 2 medium" in MR.render(MR.build(slot_facts_(200, medium=2), None)))
    l_ = MR.build(slot_facts_(10, 4001), None); l2_ = MR.build(slot_facts_(10, 4097), None)
    check("plugin slots: past 4000 light plugins it's yellow, past 4096 red",
          l_.verdict == "amber" and "4001 of 4096 light plugin slots" in l_.items[0].text
          and l2_.verdict == "red" and "4097 light plugins" in l2_.items[0].text)

def skseinfo_pure():
    """SKSE DLLs: which game versions they are built for."""
    from mo2_mcp import skseinfo as si
    from fixtures import make_skse_dll
    d_ = tempfile.mkdtemp(); p_ = lambda n: os.path.join(d_, n)
    pv = si.pack_version
    check("skseinfo: version packing round-trips", si.unpack_version(pv("1.7.104.0")) == "1.7.104"
          and si.unpack_version(pv("2.3.1.2")) == "2.3.1.2")
    listed = si.read(make_skse_dll(p_("listed.dll"), version_data={"compatible": [pv("1.7.104")], "plugin_version": pv("2.1.0")}))
    check("skseinfo: version data read; the game version listed fits",
          listed.kind == "version_data" and listed.compatible == ["1.7.104"] and listed.plugin_version == "2.1.0"
          and listed.name == "Test" and si.game_fit(listed, "1.7.104.0") == ["fits"])
    al = si.read(make_skse_dll(p_("al.dll"), version_data={"independence": 1 | 4, "independence_ex": 2}))
    check("skseinfo: Address Library plugins fit when the game's versionlib file is there",
          al.address_library and si.game_fit(al, "1.7.104.0", address_library_files={"versionlib-1-7-104-0.bin"}) == ["fits"]
          and any("needs Address Library" in v and "versionlib-1-7-104-0.bin" in v for v in si.game_fit(al, "1.7.104.0")))
    check("skseinfo: before 1.6 the Address Library file is version-*.bin",
          si.game_fit(al, "1.5.97.0", address_library_files={"version-1-5-97-0.bin"}) == ["fits"])
    al_old = si.read(make_skse_dll(p_("al_old.dll"), version_data={"independence": 1 | 4, "timestamp": 1700000000}))
    v104 = {"versionlib-1-7-104-0.bin"}
    check("skseinfo: an Address Library plugin built before 2025-05-26 without the v5 flag must be recompiled (game 1.7.99+)",
          any("recompiled for the new Address Library" in v for v in si.game_fit(al_old, "1.7.104", address_library_files=v104))
          and si.game_fit(al_old, "1.6.1170", address_library_files={"versionlib-1-6-1170-0.bin"}) == ["fits"])
    al_old_listed = si.read(make_skse_dll(p_("al_old2.dll"), version_data={"independence": 1 | 4, "timestamp": 1700000000,
                                                                           "compatible": [pv("1.7.104")]}))
    check("skseinfo: ...unless the game version is in its list", si.game_fit(al_old_listed, "1.7.104", address_library_files=v104) == ["fits"])
    check("skseinfo: the Address Library file is checked even when the game version is listed",
          any("needs Address Library" in v for v in si.game_fit(al_old_listed, "1.7.104")))
    nostruct = si.read(make_skse_dll(p_("nostruct.dll"), version_data={"independence": 2}))
    check("skseinfo: a version-independent plugin without the struct-layout flag is for games before 1.6.629",
          any("before 1.6.629" in v for v in si.game_fit(nostruct, "1.7.104"))
          and si.game_fit(si.read(make_skse_dll(p_("nostruct2.dll"), version_data={"independence": 2, "independence_ex": 1})), "1.7.104") == ["fits"])
    unknown = si.read(make_skse_dll(p_("unknown.dll"), version_data={"independence": 8}))
    noname = si.read(make_skse_dll(p_("noname.dll"), version_data={"name": "", "compatible": [pv("1.7.104")]}))
    check("skseinfo: unknown independence flags and a missing name are refused like SKSE does",
          any("unsupported version independence" in v for v in si.game_fit(unknown, "1.7.104"))
          and any("no name" in v for v in si.game_fit(noname, "1.7.104")))
    other = si.read(make_skse_dll(p_("other.dll"), version_data={"compatible": [pv("1.6.1170")]}))
    check("skseinfo: only other game versions listed", any("other game versions: 1.6.1170" in v for v in si.game_fit(other, "1.7.104")))
    newer = si.read(make_skse_dll(p_("newer.dll"), version_data={"compatible": [pv("1.7.104")], "min_skse": pv("2.3.2")}))
    check("skseinfo: needs a newer SKSE than the one installed",
          any("needs newer SKSE" in v and "2.3.2" in v for v in si.game_fit(newer, "1.7.104", skse="2.3.1"))
          and si.game_fit(newer, "1.7.104", skse="2.3.2") == ["fits"])
    query = si.read(make_skse_dll(p_("query.dll"), exports=("SKSEPlugin_Query", "SKSEPlugin_Load")))
    check("skseinfo: an old-style plugin won't load on AE runtimes, is unknown before",
          query.kind == "query_only" and any("won't load on this game version" in v for v in si.game_fit(query, "1.7.104"))
          and si.game_fit(query, "1.5.97") == ["unknown (old-style plugin)"])
    none = si.read(make_skse_dll(p_("helper.dll"), exports=("Something",)))
    check("skseinfo: a DLL without SKSE exports is no SKSE plugin", none.kind == "none" and si.game_fit(none, "1.7.104") == ["not an SKSE plugin"])
    open(p_("bad.dll"), "wb").write(b"MZ\0\0")
    check("skseinfo: a broken file is a ValueError", raises(ValueError, si.read, p_("bad.dll")))

def modcompare_files_pure():
    """compare_mods, file side: two mod folders, no MO2."""
    from mo2_mcp import modcompare as mc
    from fixtures import make_bsa, make_pex
    root_ = tempfile.mkdtemp(); o_ = os.path.join(root_, "old"); n_ = os.path.join(root_, "new")
    def w_(base, rel, data=b"x"):
        p = os.path.join(base, *rel.split("/")); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(data)
    w_(o_, "meshes/old/gone.nif"); w_(o_, "textures/a/same.dds", b"aaaa"); w_(o_, "textures/a/hash.dds", b"abcd")
    w_(o_, "meta.ini", b"[General]"); w_(o_, "textures/a/hidden.dds.mohidden")
    make_bsa(os.path.join(o_, "Old.bsa"), {"meshes\\b\\inbsa.nif": b"12345", "meshes\\b\\shadow.nif": b"zz"})
    w_(n_, "textures/a/same.dds", b"aaaa"); w_(n_, "textures/a/hash.dds", b"abce"); w_(n_, "textures/a/new.dds")
    w_(n_, "meshes/b/shadow.nif", b"loose wins")
    make_bsa(os.path.join(n_, "New.bsa"), {"meshes\\b\\inbsa.nif": b"1234567", "meshes\\b\\shadow.nif": b"zz"})
    w_(n_, "skse/plugins/thing.dll"); w_(n_, "meshes/actors/character/behaviors/0_master.hkx")
    w_(n_, "meshes/actors/character/animations/openanimationreplacer/x/config.json")
    w_(n_, "meshes/actors/character/animations/swing.hkx"); w_(n_, "nemesis_engine/mod/abcd/info.ini")
    w_(n_, "meshes/lod/rock_lod_0.nif"); w_(n_, "textures/stone_p.dds"); w_(n_, "textures/landscape/grass/fern.dds")
    unr_ = []
    of_, nf_ = mc.mod_files(o_, unr_), mc.mod_files(n_, unr_)
    check("modcompare: loose files and BSA entries, meta.ini and .mohidden left out; a loose file shadows its own BSA entry",
          "meshes/b/inbsa.nif" in of_ and of_["meshes/b/inbsa.nif"].bsa == "Old.bsa" and "meta.ini" not in of_
          and not any(k.endswith(".mohidden") for k in of_) and nf_["meshes/b/shadow.nif"].bsa == "" and not unr_)
    d_ = mc.compare_files(of_, nf_)
    check("modcompare: added, removed and changed (hash for same size, stored size in BSAs)",
          "textures/a/new.dds" in d_["added"] and "meshes/old/gone.nif" in d_["removed"]
          and "textures/a/hash.dds" in d_["changed"] and "textures/a/same.dds" not in d_["changed"]
          and "meshes/b/inbsa.nif" in d_["changed"] and "meshes/b/shadow.nif" not in d_["changed"])
    check("modcompare: a file that moved between a loose file and the mod's BSA is 'repacked', not changed (the BSA copy's contents aren't compared)",
          d_["repacked"] == ["meshes/b/shadow.nif"])
    ok_ = mc.content_kinds(of_); nk_ = mc.content_kinds(nf_)
    check("modcompare: content kinds count BSA contents; new kinds found",
          {"mesh", "texture", "bsa"} <= ok_ and {"skse", "animation"} <= nk_ - ok_)
    w_(root_, "mcm/scripts/my_mcm.pex", make_pex("my_MCM", parent="SKI_ConfigBase"))
    check("modcompare: only DLLs right in SKSE/Plugins count as SKSE plugins (SKSE doesn't load ones in subfolders)",
          "skse" in mc.content_kinds(["skse/plugins/a.dll"]) and "skse" not in mc.content_kinds(["skse/plugins/sub/b.dll"]))
    check("modcompare: an MCM is found by MCM Helper config or a SkyUI menu script",
          "menu" in mc.content_kinds(["mcm/config/mymod/config.json"]) and "menu" not in mc.content_kinds(["textures/x.dds"])
          and "menu" in mc.content_kinds(["scripts/my_mcm.pex"], menu_scripts=True))
    an_ = mc.animation_changes(d_)
    check("modcompare: behaviours, animations, OAR/DAR folders and engine patches sorted out",
          an_["behaviors"] == ["meshes/actors/character/behaviors/0_master.hkx"]
          and an_["animations"] == ["meshes/actors/character/animations/swing.hkx"]
          and an_["oar_dar"] == ["meshes/actors/character/animations/openanimationreplacer/x"]
          and an_["engine_patches"] == ["nemesis_engine/mod/abcd"])
    fr_ = mc.file_reruns(d_["added"] + d_["changed"] + d_["removed"])
    check("modcompare: file reruns per tool",
          "meshes/lod/rock_lod_0.nif" in fr_["dyndolod"] and "meshes/lod/rock_lod_0.nif" in fr_["texgen"]
          and "textures/stone_p.dds" in fr_["pgpatcher"] and "meshes/lod/rock_lod_0.nif" not in fr_["pgpatcher"] and "meshes/actors/character/behaviors/0_master.hkx" in fr_["pandora"]
          and fr_["grass"] == ["textures/landscape/grass/fern.dds"] and "nemesis_engine/mod/abcd/info.ini" in fr_["pandora"])

def modcompare_records_pure():
    """compare_mods, record side: plugins of two mods, renaming, renumbering, dependents."""
    from mo2_mcp import modcompare as mc, records as rc
    from fixtures import make_plugin as mp
    d_ = tempfile.mkdtemp(); P_ = lambda n: os.path.join(d_, n)
    z = lambda t: t.encode() + b"\0"
    def src(name):
        x = rc.Source(name, P_(name)); assert rc.probe(x) is None; return x
    mp(P_("Base.esm"), [], [("STAT", 0x000800, [("EDID", z("Rock")), ("DATA", b"\0")], 0)])
    mp(P_("Old.esp"), ["Base.esm"], [
        ("STAT", 0x000800, [("EDID", z("Rock")), ("DATA", b"\x10\x11")], 0),
        ("MISC", 0x01000801, [("EDID", z("OwnKeep")), ("DATA", b"k")], 0),
        ("MISC", 0x01000802, [("EDID", z("OwnGone")), ("DATA", b"g")], 0),
        ("MISC", 0x01000803, [("EDID", z("OwnMove")), ("DATA", b"m")], 0),
        ("QUST", 0x01000804, [("EDID", z("Q1")), ("DATA", b"x")], 0)])
    mp(P_("New.esp"), ["Base.esm", "Extra.esm"], [
        ("STAT", 0x000800, [("EDID", z("Rock")), ("DATA", b"\x20\x21")], 0),
        ("MISC", 0x02000801, [("EDID", z("OwnKeep")), ("DATA", b"k")], 0),
        ("MISC", 0x02000900, [("EDID", z("OwnMove")), ("DATA", b"m")], 0),
        ("MISC", 0x02000805, [("EDID", z("OwnNew")), ("DATA", b"n")], 0),
        ("QUST", 0x02000804, [("EDID", z("Q1")), ("DATA", b"y")], 0)], flags=0x200)
    mp(P_("Patch.esp"), ["Base.esm", "Old.esp"], [("MISC", 0x01000803, [("EDID", z("OwnMove")), ("DATA", b"p")], 0),
                                                  ("MISC", 0x01000801, [("EDID", z("OwnKeep")), ("DATA", b"p")], 0)])
    rd = mc.compare_records([src("Old.esp")], [src("New.esp")])
    check("records: a single old and new plugin with other names count as renamed; masters and ESL flag changes",
          rd.plugins["renamed"] == ["Old.esp → New.esp"] and rd.plugins["kept"] == []
          and rd.headers and rd.headers[0]["masters_added"] == ["extra.esm"] and rd.headers[0]["esl_added"] is True)
    check("records: an override changed, own records added/removed by EditorID, a renumbered one found",
          rd.by_type["STAT"]["changed"] == 1 and rd.by_type["MISC"]["added"] == 1 and rd.by_type["MISC"]["removed"] == 1
          and [x["editor_id"] for x in rd.own_removed] == ["OwnGone"]
          and [x["editor_id"] for x in rd.renumbered] == ["OwnMove"] and rd.matched_by_editor_id >= 3
          and rd.by_type["MISC"]["changed"] == 0 and rd.quests["changed"] == ["Q1"])
    check("records: LOD reruns only when LOD record types changed",
          set(mc.record_reruns(rd)) >= {"xlodgen", "dyndolod"} and "STAT" in mc.record_reruns(rd)["dyndolod"])
    mp(P_("QOld.esp"), ["Base.esm"], [("QUST", 0x01000804, [("EDID", z("Q1")), ("DATA", b"x")], 0)])
    mp(P_("QNew.esp"), ["Base.esm"], [("QUST", 0x01000804, [("EDID", z("Q1")), ("DATA", b"y")], 0)])
    rq = mc.compare_records([src("QOld.esp")], [src("QNew.esp")])
    check("records: a quest-only update asks for no LOD rerun", rq.changed_types == {"QUST"} and mc.record_reruns(rq) == {})
    import shutil as sh_
    sh_.copy(P_("Old.esp"), P_("Same2.esp"))
    rs = mc.compare_records([src("Old.esp")], [src("Same2.esp")])
    check("records: a renamed plugin with the same content shows no changes",
          rs.plugins["renamed"] == ["Old.esp → Same2.esp"] and not rs.renumbered and not rs.own_removed
          and all(v == {"added": 0, "removed": 0, "changed": 0} for v in rs.by_type.values()))
    lr_ = mc.RecordDiff({}, [], {}, {}, [], [], {}, {"REFR", "LAND"}, 0, exterior_refs=True)
    li_ = mc.RecordDiff({}, [], {}, {}, [], [], {}, {"REFR"}, 0)
    check("records: moved placed objects outside ask for DynDOLOD, terrain for xLODGen; placed objects only in interiors don't",
          "REFR" in mc.record_reruns(lr_).get("dyndolod", []) and "LAND" in mc.record_reruns(lr_).get("xlodgen", [])
          and "dyndolod" not in mc.record_reruns(li_))
    def g_(label, gtype, body):
        lab_ = label if isinstance(label, bytes) else struct.pack("<I", label)
        return b"GRUP" + struct.pack("<I4siHHHH", 24 + len(body), lab_, gtype, 0, 0, 0, 0) + body
    def r_(sig, fid, data=b"\x00"):
        sub_ = b"DATA" + struct.pack("<H", len(data)) + data
        return sig + struct.pack("<IIIIHH", len(sub_), 0, fid, 0, 44, 0) + sub_
    def gp_(path, top):
        hdr_ = b"HEDR" + struct.pack("<HfII", 12, 1.71, 1, 0x800) + b"MAST" + struct.pack("<H", 9) + b"Base.esm\0" + b"DATA" + struct.pack("<H", 8) + b"\0" * 8
        open(path, "wb").write(b"TES4" + struct.pack("<IIIIHH", len(hdr_), 0, 0, 0, 44, 0) + hdr_ + b"".join(top))
    def inside_(fid, data): return g_(b"CELL", 0, g_(0, 2, g_(0, 3, r_(b"CELL", 0x01000A00) + g_(0x01000A00, 6, g_(0x01000A00, 9, r_(b"REFR", fid, data))))))
    def outside_(fid, data): return g_(b"WRLD", 0, r_(b"WRLD", 0x01000B00) + g_(0x01000B00, 1, g_(0, 4, g_(0, 5, r_(b"CELL", 0x01000C00) + g_(0x01000C00, 6, g_(0x01000C00, 9, r_(b"REFR", fid, data)))))))
    gp_(P_("In1.esp"), [inside_(0x01000801, b"a")]); gp_(P_("In2.esp"), [inside_(0x01000801, b"b")])
    gp_(P_("Out1.esp"), [outside_(0x01000801, b"a")]); gp_(P_("Out2.esp"), [outside_(0x01000801, b"b")])
    rin_ = mc.compare_records([src("In1.esp")], [src("In2.esp")]); rout_ = mc.compare_records([src("Out1.esp")], [src("Out2.esp")])
    check("records: a placed object changed in an interior cell asks for no DynDOLOD rerun; the same change in a worldspace does",
          "REFR" in rin_.changed_types and "dyndolod" not in mc.record_reruns(rin_)
          and mc.record_reruns(rout_).get("dyndolod") == ["REFR"])
    fid_ = lambda master_index, obj: struct.pack("<I", master_index << 24 | obj)
    mp(P_("SA.esp"), ["Base.esm"], [("REFR", 0x01000801, [("NAME", fid_(1, 0x802))], 0), ("MISC", 0x01000802, [("EDID", z("Target")), ("DATA", b"tt")], 0)])
    mp(P_("SB.esp"), ["Base.esm"], [("REFR", 0x01000801, [("NAME", fid_(0, 0x800))], 0)])
    sh_.copy(P_("SA.esp"), P_("SA2.esp")); sh_.copy(P_("SB.esp"), P_("SB2.esp"))
    mp(P_("SBe.esp"), ["Base.esm"], [("MISC", 0x01000805, [("EDID", z("Other")), ("DATA", b"oo")], 0)])
    rm_ = mc.compare_records([src("SA.esp"), src("SB.esp")], [src("SA.esp"), src("SBe.esp")])
    check("records: own records without EditorID are matched within their own plugin (two plugins, same object IDs)",
          rm_.by_type["REFR"] == {"added": 0, "removed": 1, "changed": 0} and len(rm_.own_removed) == 1)
    mp(P_("SAr.esp"), ["Base.esm"], [("REFR", 0x01000801, [("NAME", fid_(1, 0x802))], 0), ("MISC", 0x01000802, [("EDID", z("Target")), ("DATA", b"tt")], 0)])
    rr_ = mc.compare_records([src("SA.esp")], [src("SAr.esp")])
    check("records: a renamed plugin whose records point at its own records shows nothing changed",
          rr_.plugins["renamed"] == ["SA.esp → SAr.esp"] and all(not any(v.values()) for v in rr_.by_type.values()))
    mp(P_("W1.esp"), ["Base.esm"], [("WRLD", 0x01000900, [("EDID", z("World")), ("OFST", b"\x01\x02\x03\x04")], 0)])
    mp(P_("W2.esp"), ["Base.esm"], [("WRLD", 0x01000900, [("EDID", z("World")), ("OFST", b"\x09\x08\x07\x06")], 0)])
    check("records: a rebuilt OFST table is no change", mc.compare_records([src("W1.esp")], [src("W2.esp")]).changed_types == set())
    so_, sa_ = mc.simulate_order(["Base.esm", "A.esm", "X.esp", "A - X patch.esp", "Z.esp"], ["A.esm", "A - X patch.esp"],
                                 ["A.esm", "A - X patch.esp", "A extra.esp"])
    check("swap: same-name plugins keep the old places, a new one loads last",
          so_ == ["Base.esm", "A.esm", "X.esp", "A - X patch.esp", "Z.esp", "A extra.esp"] and any("last" in a for a in sa_))
    so2_, _ = mc.simulate_order(["Base.esm", "Old.esp", "Z.esp", "New.esp"], ["Old.esp"], ["New.esp"])
    check("swap: a renamed plugin takes its predecessor's place; an already enabled new mod isn't listed twice",
          so2_ == ["Base.esm", "New.esp", "Z.esp"])
    check("scrub: full paths in error texts become relative, the home folder is hidden",
          mc.scrub("can't read C:\\Users\\jdoe\\x\\mods\\Old\\a.esp: bad", ["C:\\Users\\jdoe\\x\\mods\\Old"]) == "can't read a.esp: bad"
          and "jdoe" not in mc.scrub("C:\\Users\\jdoe\\file.txt", []))
    dep = mc.dependents(rd, [src("Patch.esp")])
    check("records: a patch that needs the old plugin: missing master, override of a renumbered record",
          dep == [{"plugin": "Patch.esp", "missing_masters": ["old.esp"], "broken_overrides": 1,
                   "examples": ["OwnMove"]}])

def modcompare_scripts_pure():
    """compare_mods: scripts and the signs that an update may need a new game."""
    from mo2_mcp import modcompare as mc
    from fixtures import make_pex
    old_ = {"a_script": make_pex("A_Script", "Quest", props=(("Count", "auto"), ("Gone", "auto")), states={"": ["OnInit"]}),
            "b_script": make_pex("B_Script", "ObjectReference"), "c_gone": make_pex("C_Gone", "Actor"),
            "d_same": make_pex("D_Same", "Actor")}
    new_ = {"a_script": make_pex("A_Script", "Quest", props=(("Count", "auto"),), states={"": ["OnInit"], "busy": ["OnUpdate"]}),
            "b_script": make_pex("B_Script", "Actor"), "d_same": make_pex("D_Same", "Actor"), "e_new": make_pex("E_New", "Quest"),
            "f_bad": b"not a script"}
    sc_ = mc.compare_scripts(old_, new_)
    ch_ = {c["script"]: c for c in sc_["changed"]}
    check("scripts: added, removed, changed with properties, states and parent; unreadable listed",
          sc_["added"] == ["e_new"] and sc_["removed"] == ["c_gone"] and set(ch_) == {"a_script", "b_script"}
          and ch_["a_script"]["properties_removed"] == ["gone"] and ch_["a_script"]["states_added"] == ["busy"]
          and ch_["b_script"]["parent_changed"] == ["objectreference", "actor"]
          and [u["script"] for u in sc_["unreadable"]] == ["f_bad"])
    from mo2_mcp import records as rc
    rd_ = mc.RecordDiff({"kept": [], "added": [], "removed": [], "renamed": []}, [{"old": "A.esp", "new": "A.esp",
           "masters_added": [], "masters_removed": ["gone.esm"], "esm_added": False, "esm_removed": False, "esl_added": True,
           "esl_removed": False, "form_version": 1.71}], {}, {"added": [], "removed": [], "changed": []},
           [{"editor_id": "OwnGone", "form_id": "a.esp:000802", "type": "MISC"}],
           [{"editor_id": "OwnMove", "old": "a.esp:000803", "new": "a.esp:000900"}],
           {"added": [], "removed": [], "changed": ["Q1"]}, {"QUST"}, 3)
    signs_ = mc.new_game_signs(rd_, sc_, [{"plugin": "Patch.esp", "missing_masters": [], "broken_overrides": 1, "examples": ["OwnMove"]}])
    names_ = [x["sign"] for x in signs_]
    check("new-game signs: removed and renumbered records, removed scripts and properties, quests, broken patches (masters "
          "removed is a compatibility fact, not a sign)",
          names_ == ["records removed", "records renumbered", "scripts removed", "script properties or states removed",
                     "quests changed", "patches broken"]
          and all(x["why"] and x["examples"] for x in signs_))
    signs2_ = mc.new_game_signs(rd_, sc_, [], still_provided={"c_gone"})
    check("new-game signs: a removed script that the game or another mod still provides is no sign",
          "scripts removed" not in [x["sign"] for x in signs2_])
    su_ = mc.save_use(["A_Script", "Other", "C_Gone"], ["a_script", "c_gone", "d_same"])
    check("save use: the old mod's scripts that the save knows", su_ == {"uses": 2, "examples": ["a_script", "c_gone"]})
    check("save use: the examples are cut to the limit, the count is not",
          mc.save_use(["A_Script", "C_Gone"], ["a_script", "c_gone"], limit=1) == {"uses": 2, "examples": ["a_script"]})

def seq_pure():
    """SEQ files: which quests a plugin's .seq names, which of them have dialogue, and comparing with the file."""
    from mo2_mcp import seq as sq, records as rc
    from fixtures import make_plugin
    d_ = tempfile.mkdtemp(); P_ = lambda n: os.path.join(d_, n)
    def q_(edid, flags): return [("EDID", edid.encode() + b"\0"), ("DNAM", struct.pack("<HBBII", flags, 50, 0, 0, 0))]
    def t_(quest): return [("EDID", b"Topic\0"), ("QNAM", struct.pack("<I", quest))]
    make_plugin(P_("Base.esm"), [], [("QUST", 0x000100, q_("BaseOn", 1), 0), ("QUST", 0x000101, q_("BaseOff", 0), 0),
                                     ("MISC", 0x000200, [("EDID", b"Coin\0")], 0)])
    make_plugin(P_("Mod.esp"), ["Base.esm"], [("QUST", 0x000100, q_("BaseOn", 1), 0),     # override, was on: not listed
                                              ("QUST", 0x000101, q_("BaseOff", 1), 0),    # override, switched on: listed
                                              ("QUST", 0x01000800, q_("NewOn", 0x111), 0),  # new and on: listed
                                              ("QUST", 0x01000801, q_("NewOff", 0x110), 0),
                                              ("DIAL", 0x01000900, t_(0x01000800), 0)])    # NewOn has dialogue
    srcs_ = [rc.Source("Base.esm", P_("Base.esm")), rc.Source("Mod.esp", P_("Mod.esp"))]
    for s_ in srcs_: rc.probe(s_)
    base_, mod_ = sq.needed(srcs_)
    check("seq: a master's own start-game-enabled quest is listed; other records are ignored",
          base_.form_ids == [0x000100] and base_.quests[0].edid == "BaseOn" and base_.quests[0].new)
    check("seq: new enabled quests and overrides that switch a quest on are listed, an already-enabled override is not",
          mod_.form_ids == [0x000101, 0x01000800] and [q.new for q in mod_.quests] == [False, True])
    check("seq: a quest that dialogue topics belong to is marked, others are not",
          [q.dialogue for q in mod_.quests] == [False, True] and not base_.quests[0].dialogue)
    check("seq: file bytes are the FormIDs, 4 bytes each, and read back",
          sq.write(mod_.form_ids) == struct.pack("<II", 0x101, 0x01000800) and sq.read(sq.write(mod_.form_ids)) == mod_.form_ids
          and raises(ValueError, sq.read, b"\x01\x02\x03"))
    check("seq: compare - ok, missing and outdated only for quests with dialogue",
          sq.compare(mod_, [0x01000800, 0x101]) == ("ok", [], [])
          and sq.compare(mod_, None) == ("missing", [0x101, 0x01000800], [])
          and sq.compare(mod_, [0x101, 0x01000999]) == ("outdated", [0x01000800], [0x000999])
          and sq.compare(mod_, [0x01000800]) == ("ok", [0x101], []))
    check("seq: compare - optional (no file, no dialogue), none, not_needed",
          sq.compare(base_, None) == ("optional", [0x100], [])
          and sq.compare(sq.Needs("x"), None) == ("none", [], [])
          and sq.compare(sq.Needs("x"), [0x01000800]) == ("not_needed", [], [0x000800]))
    check("seq: a file written when the plugin had another number of masters still counts (object IDs are compared)",
          sq.compare(mod_, [0x101, 0x06000800])[0] == "ok" and sq.compare(mod_, [0x101, 0x00000800])[0] == "ok")

def cksettings_pure():
    """Creation Kit settings files: reading, the value in use, and changing one line."""
    from mo2_mcp import cksettings as cs
    main_ = "[General]\r\nbUseVersionControl=0\r\nbCreate Maps Enable=0\r\n\r\n[Archive]\r\nsResourceArchiveList2=A.bsa, B.bsa\r\n"
    cust_ = "[General]\r\nbAllowMultipleMasterLoads=1\r\n\r\n[Archive]\r\nSResourceArchiveList2=A.bsa\r\n"
    eff_ = {(r["section"], r["key"].lower()): r for r in cs.effective(cs.read_ini(main_), cs.read_ini(cust_))}
    check("cksettings: the custom file wins, any case; 'overrides' shows the replaced value; names may hold spaces",
          eff_[("Archive", "sresourcearchivelist2")]["value"] == "A.bsa" and eff_[("Archive", "sresourcearchivelist2")]["overrides"] == "A.bsa, B.bsa"
          and eff_[("General", "bcreate maps enable")]["from"] == cs.INI_MAIN and len(eff_) == 4)
    new_, old_ = cs.set_ini(cust_, "archive", "sresourcearchivelist2", "A.bsa, C.bsa")
    check("cksettings: changing an INI setting rewrites its line only, keeping the name as written and the line ends",
          old_ == "A.bsa" and new_ == cust_.replace("SResourceArchiveList2=A.bsa", "SResourceArchiveList2=A.bsa, C.bsa"))
    new_, old_ = cs.set_ini(cust_, "General", "bNew", "1")
    check("cksettings: a new setting goes to the end of its section",
          old_ is None and new_ == cust_.replace("bAllowMultipleMasterLoads=1\r\n", "bAllowMultipleMasterLoads=1\r\nbNew=1\r\n"))
    new_, old_ = cs.set_ini(cust_, "Grass", "bAllowLoadGrass", "0")
    check("cksettings: a new section is added at the end; an empty file works",
          new_ == cust_ + "\r\n[Grass]\r\nbAllowLoadGrass=0\r\n" and cs.set_ini("", "A", "b", "1")[0] == "[A]\r\nb=1\r\n")
    check("cksettings: bad names and multi-line values are refused",
          raises(ValueError, cs.set_ini, cust_, "Gen]eral", "a", "1") and raises(ValueError, cs.set_ini, cust_, "General", "a=b", "1")
          and raises(ValueError, cs.set_ini, cust_, "General", "a", "1\n[X]"))
    toml_ = ("# SETTINGS\n[CreationKit]\nbAllowSaveESM=true\t\t\t# Allow saving master files & more.\nnCharset=1\n"
             "[Graphics]\nfMipLODBias=-1.3\t# bias\n[Log]\nsOutputFile='ckpe.log'\t# Print # to a file\n[Hotkeys]\nHKFunc_Refresh='F5'   # Refresh\n")
    rows_ = {(x.section, x.key): x for x in cs.read_ckpe(toml_)}
    check("cksettings: CKPE settings are read with their comments; comment lines are not settings",
          rows_[("CreationKit", "bAllowSaveESM")].value == "true" and rows_[("CreationKit", "bAllowSaveESM")].comment == "Allow saving master files & more."
          and rows_[("Log", "sOutputFile")].value == "'ckpe.log'" and rows_[("Log", "sOutputFile")].comment == "Print # to a file"
          and rows_[("CreationKit", "nCharset")].comment == "" and len(rows_) == 5)
    new_, old_ = cs.set_ckpe(toml_, "creationkit", "ballowsaveesm", "False")
    check("cksettings: changing a CKPE setting keeps the tabs and the comment",
          old_ == "true" and new_ == toml_.replace("bAllowSaveESM=true\t\t\t#", "bAllowSaveESM=false\t\t\t#"))
    check("cksettings: text is put in quotes, numbers stay numbers",
          "sOutputFile='none'\t# Print # to a file" in cs.set_ckpe(toml_, "Log", "sOutputFile", "none")[0]
          and "sOutputFile='x.log'\t#" in cs.set_ckpe(toml_, "Log", "sOutputFile", "'x.log'")[0]
          and "fMipLODBias=-2\t# bias" in cs.set_ckpe(toml_, "Graphics", "fMipLODBias", "-2")[0])
    check("cksettings: a value of another kind, an unknown setting and a quote in text are refused",
          raises(ValueError, cs.set_ckpe, toml_, "CreationKit", "bAllowSaveESM", "1")
          and raises(ValueError, cs.set_ckpe, toml_, "Graphics", "fMipLODBias", "low")
          and raises(ValueError, cs.set_ckpe, toml_, "CreationKit", "bNope", "true")
          and raises(ValueError, cs.set_ckpe, toml_, "Log", "sOutputFile", "it's.log"))

def papyrus_pure():
    """compile_papyrus: where sources are looked for, the command line, and reading the compiler's output."""

    from mo2_mcp import pex as px_
    from fixtures import make_pex as mk_
    raw_ = mk_("AnonTest", props=[("Gold", "auto")], states={"": ["OnInit"]}, user="Wasarion Åke", machine="DESKTOP-ABC123")
    hd_ = px_.header(raw_)
    check("pex header: the source name and the user and machine names the compiler wrote",
          (hd_.source, hd_.user, hd_.machine) == ("AnonTest.psc", "Wasarion Åke", "DESKTOP-ABC123"))
    new_, changed_ = px_.anonymize(raw_)
    h2_ = px_.header(new_)
    check("pex anonymize: user and machine become 'anonymous', the source name and the script itself stay",
          changed_ and (h2_.source, h2_.user, h2_.machine) == ("AnonTest.psc", "anonymous", "anonymous")
          and b"Wasarion" not in new_ and b"DESKTOP-ABC123" not in new_
          and px_.read(new_).name == px_.read(raw_).name and px_.read(new_).properties == px_.read(raw_).properties
          and px_.read(new_).states == px_.read(raw_).states and px_.read(new_).strings == px_.read(raw_).strings
          and new_[:16] == raw_[:16])
    check("pex anonymize: a script that is already anonymous is left as it is", px_.anonymize(new_) == (new_, False))
    check("pex anonymize: empty names are left alone", px_.anonymize(mk_("E", user="", machine="")) [1] is False)
    pth_ = mk_("PathTest", states={"": ["OnInit"]}, user="", machine="",
               source="C:\\Users\\Wasarion\\AppData\\Local\\ModOrganizer\\mods\\Mine\\Source\\Scripts\\PathTest.psc")
    pn_, pc_ = px_.anonymize(pth_)
    check("pex anonymize: a full source path is cut to the file name, even when the names are already empty",
          pc_ and px_.header(pn_).source == "PathTest.psc" and b"Wasarion" not in pn_ and b"AppData" not in pn_
          and px_.read(pn_).name == px_.read(pth_).name and px_.read(pn_).strings == px_.read(pth_).strings
          and px_.anonymize(pn_) == (pn_, False))
    check("pex anonymize: a forward-slash path is cut too",
          px_.header(px_.anonymize(mk_("Fw", source="D:/mods/x/Fw.psc"))[0]).source == "Fw.psc")
    def perr_(fn_):
        try:
            fn_(); return ""
        except px_.PexError as e_:
            return str(e_)
    check("pex anonymize: a file that isn't a script, or is cut short, is refused",
          "not a compiled Papyrus script" in perr_(lambda: px_.anonymize(b"hello world, not pex")) and perr_(lambda: px_.anonymize(raw_[:20])) != "")

    from mo2_mcp import papyrus as pp
    dc_ = pp.decompile_command("C:\\T\\papyrus_analyzer.exe", "C:\\tmp\\in", "C:\\tmp\\out")
    check("decompiler: the command line", dc_ == ["C:\\T\\papyrus_analyzer.exe", "decompile", "-o", "C:\\tmp\\out", "C:\\tmp\\in"])
    dout_ = ("C:\\tmp\\in\\Broken.pex: invalid magic number 0x6E6F7420 at offset 0\n"
             "decompiled 3 of 4 files of C:\\tmp\\in into C:\\tmp\\out\n\n")
    check("decompiler: failures are read by script, with the decompiler's own words",
          pp.read_decompile_output(dout_) == {"broken": "invalid magic number 0x6E6F7420 at offset 0"}
          and pp.read_decompile_output("decompiled 2 of 2 files of x into y\n") == {}
          and pp.read_decompile_output("C:\\in\\A.pex: bad import of b.pex: missing\n") == {"a": "bad import of b.pex: missing"})
    man_ = pp.lint_manifest(["C:\\Mods\\powerofthree's Tweaks\\Source\\Scripts"], ["C:\\Mods\\A \"quoted\" one\\Scripts\\Source", "D:\\Data\\Source\\Scripts"],
                            "D:\\Data\\Source\\Scripts\\TESV_Papyrus_Flags.flg")
    import tomllib as tl_
    mt_ = tl_.loads(man_)
    check("linter: the papyrus.toml is valid TOML with sources, imports and the flags file, also with quotes in a path",
          mt_["build"]["sources"] == ["C:/Mods/powerofthree's Tweaks/Source/Scripts"]
          and mt_["build"]["imports"] == ['C:/Mods/A "quoted" one/Scripts/Source', "D:/Data/Source/Scripts"]
          and mt_["build"]["flags"] == "D:/Data/Source/Scripts/TESV_Papyrus_Flags.flg" and mt_["package"]["name"])
    check("linter: without a flags file the papyrus.toml has none", "flags" not in tl_.loads(pp.lint_manifest(["a"], [], None))["build"])
    many_ = [f"C:\\Mods\\A long mod name\\Source\\Scripts\\Script_{i_:04d}.psc" for i_ in range(900)]
    cmds_ = pp.lint_commands("pa.exe", many_, False)
    check("linter: several hundred named scripts are split over several command lines, each short enough for Windows, none left out",
          len(cmds_) > 1 and all(sum(len(a_) + 3 for a_ in c_) <= pp.MAX_COMMAND and c_[:2] == ["pa.exe", "lint"] for c_ in cmds_)
          and [a_ for c_ in cmds_ for a_ in c_[2:]] == many_ and pp.lint_commands("pa.exe", ["a"], True) == [["pa.exe", "lint", "-W", "pedantic", "a"]])
    check("linter: the command line never asks for fixes; pedantic is a warning group",
          pp.lint_commands("C:\\T\\pa.exe", ["C:\\M\\Source\\Scripts"], False) == [["C:\\T\\pa.exe", "lint", "C:\\M\\Source\\Scripts"]]
          and pp.lint_commands("pa.exe", ["a", "b"], True) == [["pa.exe", "lint", "-W", "pedantic", "a", "b"]])
    lout_ = ("C:\\M\\Source\\Scripts\\My Quest(2).psc(7,6): warning[unused-local]: `unused` is never read\n"
             "C:\\M\\Source\\Scripts\\Other.psc(11,12): error[index-out-of-bounds]: index 5 of an array of 3 (see x(1,2): y)\n"
             "C:\\tmp\\papyrus.toml: unknown key `bild`\n\n0 errors, 2 warnings in 7 scripts\n")
    lf_, ln_, lsum_ = pp.read_lint_output(lout_)
    check("linter: findings are read with file, line, column, level, lint and message; other lines are notes; the summary is read",
          [(f.file, f.line, f.column, f.level, f.lint, f.message) for f in lf_] == [
              ("C:\\M\\Source\\Scripts\\My Quest(2).psc", 7, 6, "warning", "unused-local", "`unused` is never read"),
              ("C:\\M\\Source\\Scripts\\Other.psc", 11, 12, "error", "index-out-of-bounds", "index 5 of an array of 3 (see x(1,2): y)")]
          and ln_ == ["C:\\tmp\\papyrus.toml: unknown key `bild`"] and lsum_ == 7)
    check("linter: output without a summary gives no script count", pp.read_lint_output("error: boom\n") == ([], ["error: boom"], None))
    odd_ = tl_.loads(pp.lint_manifest(["C:\\M\\a\x7fb\tc\\Å"], [], None))["build"]["sources"]
    check("linter: control characters and non-ASCII in a path still give valid TOML with the same path", odd_ == ["C:/M/a\x7fb\tc/Å"])
    import mo2_mcp.tools_base as tdec_
    check("program output: UTF-8 is read as UTF-8 (Rust programs), anything else in the PC's own encoding, never an error",
          tdec_._decode_output("C:\\mods\\Översättning\\x.psc(1,2): warning[a]: b".encode("utf-8")) == "C:\\mods\\Översättning\\x.psc(1,2): warning[a]: b"
          and "vers" in tdec_._decode_output(b"C:\\mods\\\xd6vers\\x.psc") and "\ufffd" not in tdec_._decode_output("Ö".encode("cp1252")).replace("Ö", "")
          and tdec_._decode_output(b"") == "")
    sd_ = tempfile.mkdtemp()
    os.makedirs(os.path.join(sd_, "a")); os.makedirs(os.path.join(sd_, "b"))
    for f_ in ("a/Actor.psc", "a/notes.txt", "b/MCM_ConfigBase.PSC"):
        open(os.path.join(sd_, *f_.split("/")), "w").close()
    check("decompiler: which scripts already have a source, by lower-case name, first folder wins",
          pp.script_sources([os.path.join(sd_, "a"), os.path.join(sd_, "b"), os.path.join(sd_, "missing")])
          == {"actor": os.path.join(sd_, "a"), "mcm_configbase": os.path.join(sd_, "b")})
    shutil.rmtree(sd_, ignore_errors=True)
    from mo2_mcp import papyrus as pp
    d_ = tempfile.mkdtemp(); P_ = lambda *n: os.path.join(d_, *n)
    def mk_(*parts, files=()):
        os.makedirs(P_(*parts), exist_ok=True)
        for f_ in files: open(P_(*parts, f_), "w").close()
    mk_("Low", "Source", "Scripts", files=("Actor.psc",)); mk_("High", "Scripts", "Source", files=("Actor.psc", "Mine.PSC"))
    mk_("Both", "Source", "Scripts", files=("a.psc",)); mk_("Both", "Scripts", "Source", files=("A.psc", "b.psc"))
    mk_("None"); mk_("ow", "Source", "Scripts"); mk_("data", "Source", "Scripts")
    mods_ = [("Low", P_("Low")), ("None", P_("None")), ("High", P_("High"))]  # lowest priority first, as MO2 lists them
    imp_ = pp.import_folders([P_("High", "Scripts", "Source")], mods_, P_("ow"), P_("data"))
    check("compiler: sources are searched in the compiled mod first, then Overwrite, mods from high to low, then Data; no folder twice",
          imp_ == [P_("High", "Scripts", "Source"), P_("ow", "Source", "Scripts"), P_("Low", "Source", "Scripts"), P_("data", "Source", "Scripts")])
    check("compiler: a script's source is found in either layout, any case, with or without .psc",
          pp.find_source(P_("High"), "mine") == P_("High", "Scripts", "Source", "Mine.PSC")
          and pp.find_source(P_("High"), "ACTOR.psc") == P_("High", "Scripts", "Source", "Actor.psc")
          and pp.find_source(P_("High"), "Nope") is None and pp.find_source(P_("None"), "Actor") is None)
    check("compiler: all sources of a mod, the Source\\Scripts copy first when both layouts have one",
          pp.all_sources(P_("Both")) == [P_("Both", "Source", "Scripts", "a.psc"), P_("Both", "Scripts", "Source", "b.psc")])
    cmd_ = pp.command("C:\\G\\PapyrusCompiler.exe", "C:\\M\\X.psc", ["C:\\M", "C:\\D"], "C:\\M\\Scripts", optimize=True)
    check("compiler: the command line", cmd_ == ["C:\\G\\PapyrusCompiler.exe", "C:\\M\\X.psc", "-f=TESV_Papyrus_Flags.flg",
                                                 "-i=C:\\M;C:\\D", "-o=C:\\M\\Scripts", "-op"])
    check("compiler: too many source folders for one command line is a ValueError",
          raises(ValueError, pp.command, "c.exe", "x.psc", ["C:\\" + "f" * 100] * 400, "out"))
    bad_ = ('Starting 1 compile threads for 1 files...\nCompiling "ClaudeBad"...\n'
            'C:\\Users\\me\\ClaudeBad.psc(3,6): type mismatch while assigning to a int (cast missing or types unrelated)\n'
            'C:\\Users\\me\\ClaudeBad.psc(4,2): Foo is not a function or does not exist\n'
            'No output generated for C:\\Users\\me\\ClaudeBad.psc, compilation failed.\n\n'
            'Batch compile of 1 files finished. 0 succeeded, 1 failed.\nFailed on C:\\Users\\me\\ClaudeBad.psc\n')
    is_, ok_ = pp.read_output(bad_)
    check("compiler: errors are read with file, line and column, without the folder; a failed batch is not ok",
          not ok_ and [(i.file, i.line, i.column) for i in is_] == [("ClaudeBad.psc", 3, 6), ("ClaudeBad.psc", 4, 2)]
          and is_[1].message == "Foo is not a function or does not exist" and not is_[0].warning)
    good_ = ('Starting 1 compile threads for 1 files...\nCompiling "X"...\nStarting assembly of X\n0 error(s), 0 warning(s)\n'
             'Assembly succeeded\n\nCompilation succeeded.\n\nBatch compile of 1 files finished. 1 succeeded, 0 failed.\n')
    check("compiler: a clean run is ok with no issues; no batch line at all is not ok",
          pp.read_output(good_) == ([], True) and pp.read_output("Unable to find flags file")[1] is False)
    check("compiler: a line starting with 'warning' counts as a warning",
          pp.read_output("C:\\x\\Y.psc(1,0): warning: something\nBatch compile of 1 files finished. 1 succeeded, 0 failed.")[0][0].warning)

def cksession_pure():
    """ck_changes: kinds of files, when the Creation Kit started, and a saved plugin read against its masters."""
    from mo2_mcp import cksession as ck, records as rc
    from fixtures import make_plugin
    check("cksession: kinds of files the Creation Kit writes",
          [ck.kind(x) for x in ("My.esp", "meshes/actors/character/FaceGenData/FaceGeom/My.esp/00000801.nif",
                                "Textures\\Actors\\Character\\FaceGenData\\FaceTint\\My.esp\\00000801.dds",
                                "Sound/Voice/My.esp/MaleNord/x.lip", "Scripts/QF_x.pex", "Source/Scripts/QF_x.psc",
                                "Seq/My.seq", "DialogueViews/0001.xml", "Backup/My.esp.0.bak", "meshes/My.esp")]
          == ["plugin", "facegen mesh", "facegen tint", "voice and lip", "compiled script", "script source", "seq",
              "dialogue view", "plugin backup", "other"])
    st_ = ck.started(["### Create time: Wednesday 25 Nov 2026 06:05:54 AM Västeuropa, normaltid", "", "CKPE Runtime:"])
    check("cksession: the Creation Kit's start time is read from CKPE's start-up log (AM/PM and 24 h)",
          time.localtime(st_)[:6] == (2026, 11, 25, 6, 5, 54)
          and time.localtime(ck.started(["### Create time: Sunday 22 Nov 2026 12:36:13 PM x"]))[3] == 12
          and time.localtime(ck.started(["### Create time: Sunday 22 Nov 2026 12:36:13 AM x"]))[3] == 0
          and time.localtime(ck.started(["### Create time: Sunday 22 Nov 2026 21:36:13"]))[3] == 21
          and ck.started(["no date here"]) is None and ck.started([]) is None)
    d_ = tempfile.mkdtemp(); P_ = lambda *n: os.path.join(d_, *n)
    os.makedirs(P_("out", "meshes")); os.makedirs(P_("out", "old.mohidden"))
    for rel_, age_ in (("New.esp", 0), ("meshes/a.nif", 0), ("Old.esp", 5000), ("meta.ini", 0), ("old.mohidden/x.nif", 0), ("y.esp.mohidden", 0)):
        open(P_("out", *rel_.split("/")), "w").close(); tt_ = time.time() - age_; os.utime(P_("out", *rel_.split("/")), (tt_, tt_))
    check("cksession: only files written since then are listed; meta.ini and hidden files are left out",
          [x[0] for x in ck.written_since(P_("out"), time.time() - 100)] == ["New.esp", os.path.join("meshes", "a.nif")])
    z_ = lambda t: t.encode() + b"\0"
    make_plugin(P_("Base.esm"), [], [("MISC", 0x100, [("EDID", z_("Coin")), ("DATA", b"\x01\0\0\0")], 0),
                                     ("MISC", 0x101, [("EDID", z_("Key")), ("DATA", b"\x02\0\0\0")], 0),
                                     ("REFR", 0x102, [("NAME", b"\0\x01\0\0")], 0),
                                     ("WRLD", 0x103, [("EDID", z_("World")), ("OFST", b"\x01\x02")], 0)])
    make_plugin(P_("Mid.esp"), ["Base.esm"], [("MISC", 0x101, [("EDID", z_("Key")), ("DATA", b"\x09\0\0\0")], 0)])
    make_plugin(P_("Saved.esp"), ["Base.esm", "Mid.esp", "Gone.esm"], [
        ("MISC", 0x100, [("EDID", z_("Coin")), ("DATA", b"\x01\0\0\0")], 0),            # identical to Base.esm
        ("MISC", 0x01000101 - 0x01000000, [("EDID", z_("Key")), ("DATA", b"\x02\0\0\0")], 0),  # differs from Mid.esp (same as Base)
        ("REFR", 0x102, [], 0x20),                                                          # deleted
        ("WRLD", 0x103, [("EDID", z_("World")), ("OFST", b"\x07\x08\x09")], 0),          # only the offset table differs
        ("MISC", 0x02000999, [("EDID", z_("FromGone"))], 0),                                # overrides a master that isn't there
        ("MISC", 0x03000800, [("EDID", z_("Mine"))], 0), ("QUST", 0x03000801, [("EDID", z_("MyQuest"))], 0)])
    srcs_ = [rc.Source("Base.esm", P_("Base.esm")), rc.Source("Other.esp", P_("Mid.esp")), rc.Source("Mid.esp", P_("Mid.esp"))]
    for s_ in srcs_: rc.probe(s_)
    rep_ = ck.read_plugin(P_("Saved.esp"), srcs_)
    check("cksession: new records are counted by type",
          rep_.new == {"MISC": 1, "QUST": 1} and rep_.masters == ["base.esm", "mid.esp", "gone.esm"] and rep_.missing_masters == ["gone.esm"])
    check("cksession: a record equal to the one it overrides is identical to master; an offset table alone doesn't count as a change",
          rep_.identical == ["MISC Coin [base.esm:000100]", "WRLD World [base.esm:000103]"])
    check("cksession: an override is compared with the last master that has the record, and the differing fields are named",
          rep_.changed == {"MISC": 1} and rep_.changed_examples == [("MISC Key [base.esm:000101]", ["DATA"])])
    check("cksession: deleted records are listed; overrides of a master that isn't there are counted as unchecked",
          rep_.deleted == ["REFR [base.esm:000102]"] and rep_.unchecked == 1)
    make_plugin(P_("Loc.esm"), [], [("MISC", 0x100, [("EDID", z_("Coin")), ("FULL", b"\x2a\0\0\0"), ("DATA", b"\x01\0\0\0")], 0),
                                    ("MISC", 0x101, [("EDID", z_("Key")), ("DATA", b"\x01\0\0\0")], 0x400),
                                    ("CELL", 0x200, [("EDID", z_("Room"))], 0), ("CELL", 0x201, [("EDID", z_("Hall"))], 0)], flags=0x80)
    make_plugin(P_("Ren.esp"), ["Loc.esm"], [("MISC", 0x100, [("EDID", z_("Coin")), ("FULL", z_("Shiny coin")), ("DATA", b"\x01\0\0\0")], 0),
                                             ("MISC", 0x101, [("EDID", z_("Key")), ("DATA", b"\x01\0\0\0")], 0),
                                             ("CELL", 0x200, [("EDID", z_("Room"))], 0), ("CELL", 0x201, [("EDID", z_("Hall"))], 0)])
    raw_ = open(P_("Ren.esp"), "rb").read()  # give cell 0x200 a group of children (group type 6, label = the cell's FormID)
    open(P_("Ren.esp"), "wb").write(raw_ + b"GRUP" + struct.pack("<IIiHHHH", 24, 0x200, 6, 0, 0, 0, 0))
    loc_ = [rc.Source("Loc.esm", P_("Loc.esm"))]; rc.probe(loc_[0])
    ren_ = ck.read_plugin(P_("Ren.esp"), loc_)
    check("cksession: a name that may differ from a localized master's is 'text not compared', never identical",
          ren_.text_unchecked == 1 and "MISC Coin [loc.esm:000100]" not in ren_.identical)
    check("cksession: a record that differs only in its record flags is changed",
          ren_.changed_examples == [("MISC Key [loc.esm:000101]", ["record flags"])])
    check("cksession: an unchanged cell with children in this plugin is a needed parent; one without is identical",
          ren_.parents == 1 and ren_.identical == ["CELL Hall [loc.esm:000201]"])
    open(P_("Text.esp"), "w").write("not a plugin at all, just some text")
    check("cksession: a file that isn't a plugin is a ValueError", raises(ValueError, ck.read_plugin, P_("Text.esp"), srcs_))

def fg_plugins_(folder):
    """Plugins for the FaceGen tests: a base with races and NPCs, a looks mod and a later plugin."""
    from fixtures import make_plugin
    z_ = lambda t: t.encode() + b"\0"
    def race_(edid, flags): return [("EDID", z_(edid)), ("DATA", b"\0" * 32 + struct.pack("<I", flags))]
    def npc_(edid, race=0x10, flags=0, template=0, **look):
        f_ = [("EDID", z_(edid)), ("ACBS", struct.pack("<IHHHHHHHHHH", flags, 0, 0, 1, 1, 1, 100, 0, template, 0, 0)),
              ("RNAM", struct.pack("<I", race))]
        if template: f_.append(("TPLT", struct.pack("<I", 0x100)))
        return f_ + [(k, v) for k, v in look.items()]
    P_ = lambda n: os.path.join(folder, n)
    make_plugin(P_("FgBase.esm"), [], [
        ("RACE", 0x10, race_("NordRace", 0x3), 0), ("RACE", 0x11, race_("WolfRace", 0x0), 0),
        ("NPC_", 0x100, npc_("Alice", PNAM=b"\x50\0\0\0"), 0), ("NPC_", 0x101, npc_("Wolf", race=0x11), 0),
        ("NPC_", 0x102, npc_("Preset", flags=0x4), 0), ("NPC_", 0x103, npc_("Templated", template=1), 0),
        ("NPC_", 0x104, npc_("Bob", PNAM=b"\x50\0\0\0", QNAM=b"\x01" * 12), 0), ("NPC_", 0x105, npc_("Carl"), 0),
        ("NPC_", 0x106, npc_("Dana"), 0), ("NPC_", 0x107, npc_("Erik", PNAM=b"\x50\0\0\0"), 0)])
    make_plugin(P_("FgLooks.esp"), ["FgBase.esm"], [
        ("NPC_", 0x100, npc_("Alice", PNAM=b"\x51\0\0\0"), 0), ("NPC_", 0x104, npc_("Bob", PNAM=b"\x50\0\0\0", QNAM=b"\x02" * 12), 0),
        ("NPC_", 0x107, npc_("Erik", PNAM=b"\x51\0\0\0"), 0)])
    make_plugin(P_("FgLate.esp"), ["FgBase.esm"], [
        ("NPC_", 0x100, npc_("Alice", PNAM=b"\x52\0\0\0"), 0), ("NPC_", 0x104, npc_("Bob", PNAM=b"\x50\0\0\0", QNAM=b"\x03" * 12), 0),
        ("NPC_", 0x107, npc_("Erik", PNAM=b"\x51\0\0\0", flags=0x10), 0),   # another change, the look is kept
        ("NPC_", 0x01000800, npc_("Newcomer"), 0)])
    return [P_("FgBase.esm"), P_("FgLooks.esp"), P_("FgLate.esp")]

def facegen_pure():
    """check_facegen: who needs a head, who last changed the look, and judging a head against the winner."""
    from mo2_mcp import facegen as fg, records as rc
    d_ = tempfile.mkdtemp()
    srcs_ = [rc.Source(os.path.basename(p_), p_) for p_ in fg_plugins_(d_)]
    for s_ in srcs_: rc.probe(s_)
    npcs_, _ = fg.read(srcs_)
    by_ = {n.edid: n for n in npcs_}
    check("facegen: file names come from the defining plugin and the object ID, lower case",
          fg.paths("FgBase.esm", 0x100) == ("meshes\\actors\\character\\facegendata\\facegeom\\fgbase.esm\\00000100.nif",
                                            "textures\\actors\\character\\facegendata\\facetint\\fgbase.esm\\00000100.dds")
          and by_["Newcomer"].master == "fglate.esp" and by_["Newcomer"].object_id == 0x800)
    check("facegen: creatures, character-creation presets and NPCs that take their looks from a template need no head",
          by_["Alice"].needs and by_["Carl"].needs and by_["Newcomer"].needs
          and not by_["Wolf"].needs and not by_["Preset"].needs and not by_["Templated"].needs)
    check("facegen: the last plugin that changed the look is found; a later plugin that keeps the look doesn't count",
          srcs_[by_["Alice"].looks_by].name == "FgLate.esp" and srcs_[by_["Erik"].looks_by].name == "FgLooks.esp"
          and srcs_[by_["Carl"].looks_by].name == "FgBase.esm" and by_["Alice"].chain == [0, 1, 2])
    org_ = {"FgBase.esm": "data", "FgLooks.esp": "Looks Mod", "FgLate.esp": "Late Mod"}
    check("facegen: the plugin a head was built from - a mod's loose file, a plugin's archive, the game's archives, a head-only mod",
          fg.provider_plugin(by_["Alice"], "mod", "Looks Mod", srcs_, org_) == 1
          and fg.provider_plugin(by_["Alice"], "bsa", "FgLate.esp", srcs_, org_) == 2
          and fg.provider_plugin(by_["Alice"], "mod", "Heads Only", srcs_, org_) is None
          and fg.provider_plugin(by_["Alice"], "overwrite", "Overwrite", srcs_, org_) is None
          and fg.provider_plugin(by_["Alice"], "bsa", "Skyrim - Meshes0.bsa", srcs_, org_) is None)
    org2_ = dict(org_, **{"Default Faces.esp": "Looks Mod", "Heads Only.esp": "Heads Only"})
    check("facegen: a mod's archive loaded by a plugin without the NPC counts the mod's other plugins, not Bethesda's",
          fg.provider_plugin(by_["Alice"], "bsa", "Default Faces.esp", srcs_, org2_) == 1
          and fg.provider_plugin(by_["Alice"], "bsa", "Heads Only.esp", srcs_, org2_) is None)
    off_ = [rc.Source(s_.name, s_.path, s_.name == "FgBase.esm") for s_ in srcs_]
    for s_ in off_: rc.probe(s_)
    check("facegen: a mod's archive with heads for NPCs none of its plugins hold (USSEP's) still counts Bethesda's plugin",
          fg.provider_plugin(by_["Alice"], "bsa", "Heads Only.esp", off_, org2_) == 0)
    check("facegen: other head parts than the winner's is a head mismatch; other tints only an old look; the same look a match",
          fg.judge(by_["Alice"], 1, srcs_) == ("head", ["PNAM"]) and fg.judge(by_["Bob"], 1, srcs_) == ("look", ["QNAM"])
          and fg.judge(by_["Erik"], 1, srcs_) == ("match", []) and fg.judge(by_["Alice"], 2, srcs_) == ("match", []))

def archives_pure():
    """check_archives: one BSA at a time, and which plugin loads it."""
    from mo2_mcp import archives as ar, bsa as bs
    from fixtures import make_bsa
    d_ = tempfile.mkdtemp(); P_ = lambda n: os.path.join(d_, n)
    files_ = {"textures\\a\\one.dds": b"A" * 300, "meshes\\b\\two.nif": b"B" * 200}
    good_ = ar.check(make_bsa(P_("Good.bsa"), files_, compress=True) or P_("Good.bsa"))
    check("archives: a good SE archive has no problems; counts right", good_["problems"] == [] and good_["files"] == 2
          and good_["version"] == 105 and good_["bytes"] > 0)
    make_bsa(P_("Old.bsa"), files_, version=104)
    check("archives: an LE archive (version 104) is a problem", any("LE archive" in x for x in ar.check(P_("Old.bsa"))["problems"]))
    raw_ = open(P_("Good.bsa"), "rb").read(); open(P_("Cut.bsa"), "wb").write(raw_[:len(raw_) // 2])
    check("archives: a truncated archive is unreadable", any(x.startswith("unreadable") for x in ar.check(P_("Cut.bsa"))["problems"]))
    e_ = next(x for x in bs.read_index(P_("Good.bsa")) if x.path.endswith("one.dds"))
    bad_ = bytearray(raw_); bad_[e_.offset + 8:e_.offset + 16] = b"\xff" * 8; open(P_("Bad.bsa"), "wb").write(bytes(bad_))
    quick_, deep_ = ar.check(P_("Bad.bsa")), ar.check(P_("Bad.bsa"), deep=True)
    check("archives: a damaged compressed file is found only by the deep check",
          quick_["problems"] == [] and deep_["damaged"] == ["textures\\a\\one.dds"] and any("1 damaged" in x for x in deep_["problems"]))
    import struct as st_
    emb_ = bytearray(open(make_bsa(P_("Emb.bsa"), {"textures\\a\\one.dds": b"Z" * 50}) or P_("Emb.bsa"), "rb").read())
    fl_ = st_.unpack_from("<I", emb_, 12)[0]; st_.pack_into("<I", emb_, 12, fl_ | 0x100)  # embedded names
    ee_ = bs.read_index(P_("Emb.bsa"))[0]
    rec_ = emb_.find(st_.pack("<II", ee_.size, ee_.offset)); st_.pack_into("<I", emb_, rec_, 0)  # a record of size 0
    open(P_("Emb.bsa"), "wb").write(bytes(emb_))
    try:
        emb_res_ = ar.check(P_("Emb.bsa"), deep=True); emb_err_ = ""
    except Exception as ex_:
        emb_res_, emb_err_ = {}, repr(ex_)
    check("archives: a damaged entry that makes the reader raise is counted as damaged, not a crash",
          not emb_err_ and emb_res_.get("damaged_count") == 1)
    check("archives: an unreadable archive's error names no folder",
          ar.check(P_("Missing.bsa"))["problems"] == ["unreadable: No such file or directory"])
    check("archives: a plugin whose own name ends in ' - Textures' loads its archives",
          ar.loaded_by("Foo - Textures.bsa", ["Foo - Textures.esp"], []) == "Foo - Textures.esp"
          and ar.loaded_by("Foo - Textures - Textures.bsa", ["Foo - Textures.esp"], []) == "Foo - Textures.esp")
    act_ = ["Skyrim.esm", "Mod.esp", "Other.esm"]
    check("archives: which plugin or the INI loads an archive",
          ar.loaded_by("mod.bsa", act_, []) == "Mod.esp" and ar.loaded_by("Mod - Textures.bsa", act_, []) == "Mod.esp"
          and ar.loaded_by("Skyrim - Misc.bsa", act_, ["Skyrim - Misc.bsa"]) == "game INI" and ar.loaded_by("Lost.bsa", act_, []) == "")
    check("archives: MarketplaceTextures.bsa is loaded by the game engine itself (no plugin, not in the INI)",
          ar.loaded_by("MarketplaceTextures.bsa", act_, []) == "game engine")
    check("archives: why an archive isn't loaded",
          ar.unloaded_reason("Off - Textures.bsa", {"Off.esp": False}) == "its plugin Off.esp is disabled"
          and ar.unloaded_reason("Lost.bsa", {}) == "no plugin named Lost.esp/.esm/.esl")

def activity_pure():
    """The record behind the status light: no Qt, no MO2."""
    from mo2_mcp.activity import Activity, summarize_args, summarize_result
    a = Activity()
    check("light: grey before any call", a.light() == ("grey", "Moth Priest: no AI connected yet"))
    i = a.start("set_mods_enabled", {"names": ["A", "B", "C"], "enabled": True})
    col, txt = a.light(now=a.recent()[0].started + 2.5)  # 2.5, not 2: (started + 2) - started can round to 1.999...
    check("light: blue while a call runs, with its tool and seconds",
          col == "blue" and "working – set_mods_enabled (2 s)" in txt)
    a.finish(i, True, {"changed": 3, "_backup": "2026-11-24 183000 set_mods_enabled"})
    c = a.recent()[0]
    check("light: green after it; backup and result summary kept",
          a.light()[0] == "green" and c.backup == "2026-11-24 183000 set_mods_enabled" and "changed: 3" in c.result
          and c.ok is True and c.finished is not None and "_backup" not in c.result)
    a.finish(a.start("fomod", {}), False, "Unknown option 'X'")
    check("light: red after a failed call, naming the tool", a.light() == ("red", "Moth Priest: last call failed – fomod"))
    an_ = Activity(); an_.finish(an_.start("install_mod", {"archive": "a.7z"}), False, "The user said no in MO2. Nothing was done.", declined=True)
    check("light: after the user said no it is green again and says so: a No is the user's choice, not a failure",
          an_.light() == ("green", "Moth Priest: idle – you said no to install_mod") and an_.recent()[0].declined is True and an_.recent()[0].ok is False)
    an_.finish(an_.start("fomod", {}), False, "boom")
    check("light: a real error after that is red as before", an_.light() == ("red", "Moth Priest: last call failed – fomod") and an_.recent()[1].declined is False)
    check("light: amber while an install waits, over a failed call",
          a.light(installing="FOMOD installer") == ("amber", "Moth Priest: waiting for you – FOMOD installer"))
    j = a.start("install_mod", {"archive": "x.7z"})
    check("light: amber beats a running call (the install question opens inside install_mod)",
          a.light(installing="install question")[0] == "amber")
    a.finish(j, False, "No")
    check("light: blue while a program the AI started runs", a.light(running="xEdit") == ("blue", "Moth Priest: running xEdit"))
    a.finish(a.start("get_status", {}), True, {"profile": "Step"})
    check("light: green again after a call that works", a.light()[0] == "green")
    a.server_error = "port 52525 in use"
    check("light: server off beats everything", a.light(installing="x") == ("red", "Moth Priest: server off – port 52525 in use"))
    sa = summarize_args({"lol_token": "abc", "api_key": "x", "names": ["A", "B", "C", "D"]})
    check("args: token and key values hidden, lists cut", "abc" not in sa and "=x" not in sa and sa.count("***") == 2
          and "A" in sa and "+2" in sa)
    sl = summarize_args({"archive": "y" * 300})
    check("args: long strings cut, one short line", len(sl) <= 80 and sl.endswith("…"))
    check("result: first line of a string", summarize_result("line1\nline2") == "line1")
    check("result: list counted, long dict short", summarize_result([1, 2, 3]) == "3 items"
          and len(summarize_result({"a": "z" * 200, "b": 1, "c": 2, "d": 3})) <= 80)
    check("result: an empty value (None) is shown as none, not as {…}",
          summarize_result({"error": None, "mods": [1]}) == "error: none, mods: 1 items" and summarize_result({"x": None}) == "x: none"
          and summarize_result({"ok": True, "error": None}) == "ok: True")
    check("result: a dict of only lists and dicts still says something",
          summarize_result({"mods": [1, 2], "x": {}}) == "mods: 2 items, x: {…}")
    import errno as _errno
    check("server error: port in use, port blocked, anything else",
          P._server_error(OSError(10048, "x"), 52525) == "port 52525 in use"
          and P._server_error(OSError(_errno.EADDRINUSE, "x"), 52525) == "port 52525 in use"
          and P._server_error(OSError(10013, "x"), 52525) == "port 52525 blocked"
          and P._server_error(OSError(_errno.EACCES, "x"), 52525) == "port 52525 blocked"
          and "weird" in P._server_error(OSError(5, "weird"), 52525))
    b = Activity()
    for _ in range(250): b.finish(b.start("ping", {}), True, "ok")
    r = b.recent()
    check("keeps the last 200 calls", len(r) == 200 and r[0].id == 51)
    r[0].tool = "changed"
    check("recent() gives copies", b.recent()[0].tool == "ping")

def status_ui_tests():
    """The light and the Moth Priest tab, on MO2's thread (call through plug._invoker.invoke)."""
    from PyQt6.QtWidgets import QMainWindow, QStatusBar, QDockWidget, QLabel
    from PyQt6.QtCore import Qt
    from mo2_mcp.activity import Activity
    from mo2_mcp.statusui import StatusUi
    w = QMainWindow(); w.setCentralWidget(QLabel("mods")); w.setStatusBar(QStatusBar())
    logdock = QDockWidget("Log", w); logdock.setObjectName("logDock"); logdock.setWidget(QLabel("log"))
    w.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, logdock)
    w.resize(800, 600); w.show(); app.processEvents()
    a = Activity()
    ui = StatusUi(w, a, lambda: ("", ""), "0.30.0", 52525)
    app.processEvents()  # Qt reports tabbed docks only after its event loop has run
    check("status ui: a light in the status bar, grey at first",
          ui.light is not None and ui.light.objectName() == "mo2mcpStatusLight" and ui.light.text() == "Moth Priest: no AI connected yet"
          and w.statusBar().findChild(type(ui.light), "mo2mcpStatusLight") is ui.light)
    check("status ui: the Moth Priest tab sits with MO2's Log tab",
          ui.dock.objectName() == "mo2mcpActivityDock" and ui.dock.windowTitle() == "Moth Priest"
          and ui.dock in w.tabifiedDockWidgets(logdock))
    a.finish(a.start("fomod", {"select": ["X"]}), False, "boom")
    ui.update()
    row = ui.tree.topLevelItem(0)
    texts = [row.text(c) for c in range(ui.tree.columnCount())] if row else []
    check("status ui: a failed call is a row with ✗ and the error; the light says so",
          ui.tree.topLevelItemCount() == 1 and any("✗" in x and "boom" in x for x in texts) and "fomod" in texts
          and "last call failed" in ui.light.text())
    i = a.start("get_status", {})
    ui.update()
    check("status ui: a call in progress shows …", ui.tree.topLevelItemCount() == 2
          and any("…" in ui.tree.topLevelItem(1).text(c) for c in range(ui.tree.columnCount())) and "working" in ui.light.text())
    a.finish(i, True, {"profile": "Step"}); ui.update()
    r2 = ui.tree.topLevelItem(1)
    check("status ui: ...and is filled in when it finishes, still one row",
          ui.tree.topLevelItemCount() == 2 and any("✓" in r2.text(c) and "profile: Step" in r2.text(c) for c in range(ui.tree.columnCount()))
          and ui.light.text() == "Moth Priest: idle")
    a.finish(a.start("download_mod", {"mod_id": 1}), False, "The user said no in MO2. Nothing was done.", declined=True)
    ui.update()
    rown_ = ui.tree.topLevelItem(2)
    from mo2_mcp import statusui as su_
    check("status ui: a No from the user is a grey row with a dash, not a red one with ✗, and the light is green",
          rown_ is not None and rown_.text(3).startswith("– ") and "✗" not in rown_.text(3)
          and rown_.foreground(3).color().name() == su_.DECLINED and row.foreground(3).color().name() == su_.FAILED
          and ui.light.text() == "Moth Priest: idle – you said no to download_mod")
    for _ in range(210): a.finish(a.start("ping", {}), True, "ok")
    ui.update()
    check("status ui: at most 200 rows", ui.tree.topLevelItemCount() == 200)
    ui2 = StatusUi(w, Activity(), lambda: ("FOMOD installer", ""), "0.30.0", 52525)
    ui2.update()
    check("status ui: waiting for an install is amber", "waiting for you – FOMOD installer" in (ui2.light.text() if ui2.light else ""))
    ui2.dock.close(); w.removeDockWidget(ui2.dock); w.statusBar().removeWidget(ui2.light)
    ui.light.click(); app.processEvents()
    check("status ui: a click shows the Moth Priest tab in front", not ui.dock.isHidden() and not ui.dock.visibleRegion().isEmpty())
    ui.light.click(); app.processEvents()
    check("status ui: a second click hides it", ui.dock.isHidden())
    a.server_error = "x" * 120; ui.update(); long_w_ = ui.light.minimumWidth()
    check("status ui: a long text is cut in the light, whole in the tooltip",
          len(ui.light.text()) <= 60 and ui.light.text().endswith("…") and ("x" * 120) in ui.light.toolTip())
    a.server_error = ""; ui.update()
    check("status ui: the light gets narrower again when its state changes", 0 < ui.light.minimumWidth() < long_w_)
    from mo2_mcp.statusui import _state as state_
    check("status ui: only the seconds changing keeps the same width (no jumping)",
          state_("blue", "Moth Priest: working – fomod (3 s)") == state_("blue", "Moth Priest: working – fomod (12 s)")
          and state_("blue", "Moth Priest: working – fomod (3 s)") != state_("blue", "Moth Priest: working – refresh (3 s)"))
    opened_ = []
    uf_ = StatusUi(w, Activity(), lambda: ("", ""), "0.55.0", 52525, lambda: opened_.append(1))
    af_ = uf_.activity
    af_.finish(af_.start("fomod", {"select": ["X"]}), False, "boom")
    af_.finish(af_.start("download_mod", {"mod_id": 1}), False, "The user said no in MO2.", declined=True)
    af_.finish(af_.start("get_status", {}), True, {"profile": "Step"})
    uf_.update()
    shown_ = lambda: [uf_.tree.topLevelItem(i_).text(1) for i_ in range(uf_.tree.topLevelItemCount()) if not uf_.tree.topLevelItem(i_).isHidden()]
    all_ = shown_(); uf_.filter.setText("STATUS"); by_text_ = shown_(); uf_.filter.setText("step"); by_result_ = shown_(); uf_.filter.setText("")
    uf_.only_problems.setChecked(True); probs_ = shown_()
    af_.finish(af_.start("list_mods", {}), True, "ok"); uf_.update(); probs2_ = shown_(); uf_.only_problems.setChecked(False)
    check("the tab's filter: any text narrows the rows (tool, what was asked, the result; letter case ignored); 'Only problems' keeps real failures, not a No from the user, and holds for rows that come later",
          all_ == ["fomod", "download_mod", "get_status"] and by_text_ == ["get_status"] and by_result_ == ["get_status"]
          and probs_ == ["fomod"] and probs2_ == ["fomod"] and shown_() == ["fomod", "download_mod", "get_status", "list_mods"])
    acts_ = [a_.text() for a_ in uf_.menu().actions()]; uf_.panel_button.click()
    check("the tab and the light lead to the panel: a 'Settings and connect…' button above the rows, the same entry in the light's right-click menu, and the moth on the tab",
          opened_ == [1] and acts_ == ["Show or hide the Moth Priest tab", "Settings and connect…"] and not uf_.dock.windowIcon().isNull()
          and [a_.text() for a_ in ui.menu().actions()] == ["Show or hide the Moth Priest tab"] and "right-click" in uf_.light.toolTip())
    uf_.timer.stop()
    ui.timer.stop(); ui2.timer.stop(); w.close()
    w3 = QMainWindow(); w3.setStatusBar(QStatusBar())
    ld3 = QDockWidget("Log", w3); ld3.setObjectName("logDock"); w3.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, ld3)
    ld3.hide()
    u3 = StatusUi(w3, Activity(), lambda: ("", ""), "0.30.2", 52525)
    check("status ui: with MO2's Log tab hidden, the Moth Priest tab starts hidden too", u3.dock.isHidden())
    u3.timer.stop()
    bare = QMainWindow()
    ub = StatusUi(bare, Activity(), lambda: ("", ""), "0.30.0", 52525)
    check("status ui: a window without status bar or Log tab: no light, the tab at the bottom",
          ub.light is None and bare.dockWidgetArea(ub.dock) == Qt.DockWidgetArea.BottomDockWidgetArea
          and bare.findChild(QStatusBar) is None)
    ub.timer.stop()

def dumps_pure():
    """read_crash_dump: reading Windows minidumps."""
    from mo2_mcp import dumps as dm
    from fixtures import make_minidump
    d_ = tempfile.mkdtemp()
    mods_ = [("C:\\Games\\SkyrimSE.exe", 0x140000000, 0x4000000), ("C:\\Windows\\System32\\ucrtbase.dll", 0x7FFD53A60000, 0x100000),
             ("H:\\x\\CrashLogger.dll", 0x7FF900000000, 0x600000), ("H:\\x\\SomeMod.dll", 0x7FF800000000, 0x10000)]
    stack_ = [0x7FF800000123, 0x7FF900000010, 0x12345, 0x140001000, 0x0]
    p_ = os.path.join(d_, "SkyrimSE.exe.1.dmp")
    make_minidump(p_, mods_, (0xC0000409, 0x7FFD53A60000 + 0xA527E, [7]), stack_)
    r_ = dm.read(p_)
    check("dumps: a fail-fast dump: name, module and offset of the crash",
          r_.code == 0xC0000409 and r_.name == "STATUS_STACK_BUFFER_OVERRUN (fail-fast)" and r_.module == "ucrtbase.dll"
          and r_.offset == 0xA527E and r_.time == 1795271759 and r_.access is None)
    check("dumps: module names without folders, and the stack scan keeps only values inside modules, in order",
          r_.modules == ["SkyrimSE.exe", "ucrtbase.dll", "CrashLogger.dll", "SomeMod.dll"]
          and r_.stack == [("SomeMod.dll", 0x123), ("CrashLogger.dll", 0x10), ("SkyrimSE.exe", 0x1000)])
    acc_ = {}
    for kind_, word_ in ((0, "read"), (1, "write"), (8, "execute")):
        make_minidump(p_, mods_, (0xC0000005, 0x140000500, [kind_, 0x10]), stack_)
        acc_[word_] = dm.read(p_).access
    check("dumps: an access violation says what it tried to do and where",
          acc_ == {"read": "tried to read 0x0000000000000010", "write": "tried to write 0x0000000000000010",
                   "execute": "tried to execute 0x0000000000000010"}
          and dm.read(p_).name == "EXCEPTION_ACCESS_VIOLATION" and dm.read(p_).module == "SkyrimSE.exe")
    make_minidump(p_, mods_, (0xC0000005, 0x140000500, [0, 0x10]), stack_, full=True)
    check("dumps: a full dump's stack comes from the Memory64 list",
          dm.read(p_).stack == [("SomeMod.dll", 0x123), ("CrashLogger.dll", 0x10), ("SkyrimSE.exe", 0x1000)])
    make_minidump(p_, mods_, (0xC0000005, 0x99, [0, 0]), stack_)
    check("dumps: a crash address in no module gives no module", dm.read(p_).module is None and dm.read(p_).offset is None)
    make_minidump(p_, mods_, (0xC0000005, 0x140000500, [0, 0x10]), stack_, rsp=0x71B7FFB160 + 16)
    check("dumps: the stack scan starts at the crashing thread's stack pointer from the exception context",
          dm.read(p_).stack == [("SkyrimSE.exe", 0x1000)] and dm.read(p_).stack_found)
    make_minidump(p_, mods_, (0xC0000005, 0x140000500, [0, 0x10]), stack_, rsp=0x10)
    check("dumps: a stack pointer outside the stack copy scans the whole copy", len(dm.read(p_).stack) == 3)
    make_minidump(p_, mods_, (0xC0000005, 0x140000500, [0, 0x10]), [])
    check("dumps: a dump without the thread's stack says so", dm.read(p_).stack == [] and not dm.read(p_).stack_found)
    make_minidump(p_, mods_, (0xC0000409, 0x7FFD53A60000, [7]), stack_)
    ff_ = dm.read(p_).fail_fast
    make_minidump(p_, mods_, (0xC0000409, 0x7FFD53A60000, [5]), stack_)
    check("dumps: a fail-fast names its reason from its first parameter",
          ff_ is not None and "abort()" in ff_ and "invalid argument" in (dm.read(p_).fail_fast or ""))
    def derr_(path_):
        try:
            dm.read(path_); return ""
        except dm.DumpError as e:
            return str(e)
    with open(p_, "wb") as f_: f_.write(b"PK\x03\x04 not a dump" + bytes(100))
    check("dumps: a file that isn't a dump is refused", "not a Windows crash dump" in derr_(p_))
    make_minidump(p_, mods_, (0xC0000409, 0x7FFD53A60000, [7]), stack_)
    with open(p_, "rb") as f_: raw_ = f_.read()
    with open(p_, "wb") as f_: f_.write(raw_[:len(raw_) // 2])
    check("dumps: a dump cut short is refused, not a crash", "cut short" in derr_(p_))
    with open(p_, "wb") as f_: f_.write(raw_)
    import struct as st_
    nst_ = st_.unpack_from("<I", raw_, 8)[0]
    b_ = bytearray(raw_)
    for i_ in range(nst_):
        if st_.unpack_from("<I", b_, 32 + 12 * i_)[0] == 6:
            st_.pack_into("<I", b_, 32 + 12 * i_, 0)  # an unused stream instead of the exception
    with open(p_, "wb") as f_: f_.write(bytes(b_))
    check("dumps: a dump without an exception is refused", "no exception" in derr_(p_))
    for base_ in (2**63 + 5, 2**63 - 9, 10**12):
        make_minidump(p_, mods_, (0xC0000005, 0x140000500, [0, 0x10]), stack_, full=True, m64_base=base_)
        check(f"dumps: a damaged Memory64 offset ({base_:#x}) is refused as damaged, not a raw error", "cut short" in derr_(p_))
    shutil.rmtree(d_, ignore_errors=True)


def nexus_pure():
    """nexus_files: Nexus's public GraphQL API, shaping its answer, and its errors."""
    from mo2_mcp import nexus as nx
    from fixtures import FakeNexus, NEXUS_MOD_196070, NEXUS_FILES_196070
    extra_ = NEXUS_FILES_196070 + [
        {"fileId": 900001, "name": "Patch", "version": None, "category": "OPTIONAL", "sizeInBytes": None,
         "date": 1795000000, "description": None},
        {"fileId": 900002, "name": "Hotfix", "version": "1.0.5", "category": "UPDATE", "sizeInBytes": "2097152",
         "date": 1795100000, "description": "x" * 250},
        {"fileId": 900003, "name": "Odd", "version": "1", "category": "SOMETHING_NEW", "sizeInBytes": "1",
         "date": 1795100001, "description": ""},
        {"fileId": 900004, "name": "Main older", "version": "1.0.4a", "category": "MAIN", "sizeInBytes": "1",
         "date": 1795000001, "description": ""},
    ]
    sh_ = nx.shape("skyrimspecialedition", 196070, NEXUS_MOD_196070, extra_, [], False)
    ids_ = [f["file_id"] for f in sh_["files"]]
    check("nexus: files ordered main, update, optional, then unknown categories; newest first within a category",
          ids_ == [841491, 900004, 900002, 900001, 900003])
    check("nexus: old and archived files are hidden and counted unless all",
          sh_["hidden_old"] == 2 and nx.shape("skyrimspecialedition", 196070, NEXUS_MOD_196070, extra_, [], True)["hidden_old"] == 0
          and len(nx.shape("skyrimspecialedition", 196070, NEXUS_MOD_196070, extra_, [], True)["files"]) == 7)
    f0_ = sh_["files"][0]; upd_ = next(f for f in sh_["files"] if f["file_id"] == 900002)
    opt_ = next(f for f in sh_["files"] if f["file_id"] == 900001)
    check("nexus: a file shows id, name, version, category, size in MB, upload date and a cut description",
          set(f0_) == {"file_id", "name", "version", "category", "size_mb", "uploaded", "description"}
          and f0_["category"] == "MAIN" and f0_["uploaded"] == "2026-11-19" and upd_["size_mb"] == 2.0
          and len(upd_["description"]) == 200 and upd_["description"].endswith("…")
          and opt_["version"] is None and opt_["description"] is None and opt_["size_mb"] is None)
    check("nexus: the mod's details and page link",
          sh_["mod"]["name"] == "Faster Objects" and sh_["mod"]["version"] == "1.0.4" and sh_["mod"]["author"] == "Asciim0v"
          and sh_["mod"]["url"] == "https://www.nexusmods.com/skyrimspecialedition/mods/196070" and sh_["installed"] == [])
    try:
        nx.shape("skyrimspecialedition", 999, None, [], [], False); unknown_ = ""
    except nx.NexusError as e:
        unknown_ = str(e)
    check("nexus: a mod that doesn't exist is an error", "No Nexus mod 999 for skyrimspecialedition" in unknown_)
    fk_ = FakeNexus(); api0_ = nx.API; nx.API = fk_.url
    try:
        fk_.reply = fk_.standard
        gid_ = nx.game_id("skyrimspecialedition", "0.39.0")
        h_ = {k.lower(): v for k, v in fk_.requests[-1]["headers"].items()}
        check("nexus: the game id is looked up, sent with our user agent and no key",
              gid_ == 1704 and h_.get("user-agent") == "mo2-mcp/0.39.0" and "apikey" not in h_ and "authorization" not in h_
              and fk_.requests[-1]["body"]["variables"] == {"domain": "skyrimspecialedition"})
        node_, files_ = nx.lookup(1704, 196070, "0.39.0")
        check("nexus: one lookup gives the mod and its files",
              node_ is not None and node_["name"] == "Faster Objects" and [f["fileId"] for f in files_] == [823751, 825451, 841491]
              and fk_.requests[-1]["body"]["variables"] == {"game": 1704, "mod": 196070, "gameId": "1704", "modId": "196070"})
        q_ = fk_.requests[-1]["body"]["query"]
        check("nexus: the lookup uses the API's live types (legacyMods takes Int, modFiles takes ID)",
              "$game: Int!" in q_ and "$mod: Int!" in q_ and "$gameId: ID!" in q_ and "$modId: ID!" in q_
              and "modFiles(modId: $modId, gameId: $gameId)" in q_ and "{modId: $mod, gameId: $game}" in q_)
        fk_.reply = {"data": {"game": {"id": "1704"}}}
        check("nexus: a game id sent as text (GraphQL ID) still works", nx.game_id("skyrimspecialedition", "v") == 1704)
        fk_.reply = fk_.standard
        check("nexus: an unknown mod gives no node and no files", nx.lookup(1704, 999, "0.39.0") == (None, []))
        def err_(msg):
            try:
                msg(); return ""
            except nx.NexusError as e:
                return str(e)
        fk_.reply = {"data": {"game": None}}
        check("nexus: an unknown game is an error", "skyrimspecialedition" in err_(lambda: nx.game_id("skyrimspecialedition", "v")))
        fk_.reply = {"errors": [{"message": "bad id"}], "data": None}
        check("nexus: GraphQL errors in a 200 answer become the error text", "bad id" in err_(lambda: nx.lookup(1, 2, "v")))
        fk_.status = 500; fk_.reply = {"message": "oops"}
        check("nexus: an HTTP error names its code", "HTTP 500" in err_(lambda: nx.lookup(1, 2, "v")))
        fk_.status = 200; fk_.reply = {"data": {"legacyMods": None, "modFiles": None}}
        check("nexus: null parts of the answer count as nothing found", nx.lookup(1, 2, "v") == (None, []))
        fk_.reply = {"data": {"game": {"id": 1704}}}; fk_.truncate = True
        check("nexus: a cut-off answer is a network error, not a crash", "network" in err_(lambda: nx.game_id("x", "v")).lower())
        fk_.truncate = False
        fk_.trickle = 0.25; t0_ = time.monotonic()
        slow_ = err_(lambda: nx.post("query { x }", {}, "v", timeout=1.0)); took_ = time.monotonic() - t0_
        fk_.trickle = 0.0
        check("nexus: a server that keeps sending slowly is cut off at the time limit for the whole answer",
              "didn't answer within" in slow_ and took_ < 3)
        fk_.status = 400; fk_.reply = {"errors": [{"message": "Field 'foo' doesn't exist"}]}
        e400_ = err_(lambda: nx.lookup(1, 2, "v"))
        check("nexus: an HTTP error shows Nexus's own message when it sends one", "HTTP 400" in e400_ and "Field 'foo'" in e400_)
        fk_.status = 200; fk_.reply = {"errors": [{"code": "boom", "path": ["x"]}]}
        check("nexus: an error entry without a message shows the entry itself, not None",
              "None" not in err_(lambda: nx.lookup(1, 2, "v")) and "boom" in err_(lambda: nx.lookup(1, 2, "v")))
        odd_ = [{"fileId": 1, "name": "x", "version": "1", "category": ["MAIN"], "sizeInBytes": "1", "date": 1, "description": ""}]
        check("nexus: a category that isn't text doesn't crash shaping",
              nx.shape("d", 1, {"name": "m"}, odd_, [], False)["files"][0]["file_id"] == 1)
        nx.API = "http://127.0.0.1:9/v2/graphql"
        down_ = err_(lambda: nx.lookup(1, 2, "v"))
        check("nexus: no network is an error that says so, with the reason", "network" in down_.lower()
              and not down_.rstrip().endswith("URLError"))
    finally:
        nx.API = api0_; fk_.server.shutdown()


def updates_pure():
    """check_updates: which installed Nexus files have newer files on Nexus (no key), and asking Nexus in batches."""
    from mo2_mcp import nexus as nx
    from fixtures import FakeNexus
    F = lambda fid, cat, group, date, ver="1", name="File": {"fileId": fid, "name": name, "version": ver, "category": cat,
                                                            "groupId": group, "date": date}
    files_ = {1: [F(10, "OLD_VERSION", 7, 100, "1.0"), F(11, "MAIN", 7, 200, "1.1", "Main"), F(12, "OPTIONAL", 8, 300, "1.2"),
                  F(13, "ARCHIVED", 7, 400, "1.3")],
              2: [F(20, "MAIN", 5, 100, "2.0")],
              3: [F(30, "OLD_VERSION", 3, 100, "3.0"), F(31, "MAIN", 4, 200, "3.1", "New main")],
              4: [F(40, "MAIN", 9, 100)],
              5: [F(50, "MISCELLANEOUS", 2, 900, "beta"), F(51, "MAIN", 6, 100, "5.0")],
              7: [F(70, "MAIN", 1, 100, "5.7.3"), F(71, "MISCELLANEOUS", 1, 200, "5.6.1")],
              8: [F(80, "OLD_VERSION", 2, 100, "6.12-beta3"), F(81, "MISCELLANEOUS", 2, 200, "6.12-beta4")]}
    mods_ = [{"name": "Has update", "version": "1.0", "mod_id": 1, "file_ids": [10]},
             {"name": "Up to date", "version": "2.0", "mod_id": 2, "file_ids": [20]},
             {"name": "Retired", "version": "3.0", "mod_id": 3, "file_ids": [30]},
             {"name": "Gone", "version": "4.0", "mod_id": 4, "file_ids": [41]},
             {"name": "Beta elsewhere", "version": "5.0", "mod_id": 5, "file_ids": [51]},
             {"name": "Not asked", "version": "6.0", "mod_id": 6, "file_ids": [60]},
             {"name": "Legacy upload", "version": "5.7.3", "mod_id": 7, "file_ids": [70]},
             {"name": "Beta", "version": "6.12-beta3", "mod_id": 8, "file_ids": [80]}]
    c_ = nx.compare(mods_, files_)
    up_ = c_["updates"]
    check("updates: a current file only counts a newer file of its own category (a later Misc upload of an older version is not an update)",
          "Legacy upload" not in [u["mod"] for u in up_])
    check("updates: a retired file counts a newer file of any current category in its group (a newer beta)",
          [u["newer"]["file_id"] for u in up_ if u["mod"] == "Beta"] == [81])
    up_ = [u for u in up_ if u["mod"] != "Beta"]
    check("updates: a newer file in the same file group (not old or archived) is an update, newest first",
          len(up_) == 1 and up_[0]["mod"] == "Has update" and up_[0]["mod_id"] == 1
          and up_[0]["installed"] == {"file_id": 10, "name": "File", "version": "1.0"}
          and up_[0]["newer"]["file_id"] == 11 and up_[0]["newer"]["version"] == "1.1" and up_[0]["newer"]["category"] == "MAIN"
          and up_[0]["newer"]["uploaded"] == "1970-01-01")
    check("updates: an installed file its author retired, with no newer file in its group, points to the newest main file",
          [r["mod"] for r in c_["retired"]] == ["Retired"] and c_["retired"][0]["newest_main"]["file_id"] == 31
          and c_["retired"][0]["installed"]["file_id"] == 30)
    check("updates: an installed file Nexus no longer lists is reported apart",
          c_["not_on_nexus"] == [{"mod": "Gone", "mod_id": 4, "file_id": 41}])
    check("updates: up-to-date files, newer files of another group (a beta) and mods Nexus wasn't asked about are not updates",
          not any(r["mod"] in ("Up to date", "Beta elsewhere", "Not asked") for k in ("updates", "retired", "not_on_nexus") for r in c_[k])
          and c_["checked"] == 7)
    odd_ = nx.compare([{"name": "Odd", "version": "1", "mod_id": 1, "file_ids": [10]}],
                      {1: [{"fileId": 10, "category": None, "groupId": None, "date": None}, {"fileId": "x"}, "junk"]})
    check("updates: odd entries in Nexus's answer don't crash the comparison", odd_["updates"] == [] and odd_["checked"] == 1)
    fk_ = FakeNexus(); api0_ = nx.API; nx.API = fk_.url
    try:
        def reply_(body):
            q = body["query"]
            import re as re_
            ids = [int(i) for i in re_.findall(r'modId: "(\d+)"', q)]
            return {"data": {f"m{i}": [F(i * 10, "MAIN", 1, 1)] for i in ids}}
        fk_.reply = reply_
        got_, errs_ = nx.files_for(1704, [3, 4, 5], "1.1.0")
        q_ = fk_.requests[-1]["body"]["query"]
        check("updates: one request asks for several mods' files, each under its own name, with the API's ID types",
              got_ == {3: [F(30, "MAIN", 1, 1)], 4: [F(40, "MAIN", 1, 1)], 5: [F(50, "MAIN", 1, 1)]} and errs_ == []
              and 'm3: modFiles(modId: "3", gameId: "1704")' in q_ and "groupId" in q_ and len(fk_.requests) == 1
              and {k.lower(): v for k, v in fk_.requests[-1]["headers"].items()}.get("user-agent") == "mo2-mcp/1.1.0")
        check("updates: at most FILES_PER_QUERY mods are asked for in one request", nx.FILES_PER_QUERY == 25
              and len(nx.batches(list(range(1, 61)))) == 3 and nx.batches(list(range(1, 61)))[2] == list(range(51, 61)))
        fk_.reply = {"data": {"m3": [F(30, "MAIN", 1, 1)], "m4": None}, "errors": [{"message": "mod 4 is hidden"}]}
        got_, errs_ = nx.files_for(1704, [3, 4], "v")
        check("updates: an error for one mod keeps the others' answers, and the error is passed on",
              got_ == {3: [F(30, "MAIN", 1, 1)]} and errs_ == ["mod 4 is hidden"])
        fk_.status = 429; fk_.reply = {"message": "Too Many Requests"}
        try:
            nx.files_for(1704, [3], "v"); limited_ = ""
        except nx.NexusError as e:
            limited_ = str(e)
        check("updates: Nexus saying too many requests is an error that says so", "HTTP 429" in limited_)
    finally:
        nx.API = api0_; fk_.server.shutdown()


def repeats_pure():
    """Retry protection: a change call sent again while the first one still runs is not run twice."""
    from mo2_mcp import repeats as RP
    from mo2_mcp.mcp import ToolError as TE_
    import threading as th_
    rp_ = RP.Repeats()
    runs_ = []
    def fn_(tag, result=None, fail=False):
        def go():
            runs_.append(tag)
            if fail:
                raise TE_("broke " + tag)
            return result if result is not None else {"done": tag}
        return go
    a_ = rp_.run("set_mods_enabled", {"names": ["A"], "enabled": True}, fn_("a1"), 5)
    b_ = rp_.run("set_mods_enabled", {"enabled": True, "names": ["A"]}, fn_("a2"), 5)
    check("repeats: the same change call after the first has finished runs again (nothing is remembered)",
          runs_ == ["a1", "a2"] and a_ == {"done": "a1"} and b_ == {"done": "a2"})
    def pair_(name, args1, args2, first_fn, second_fn):
        gate_, started_, got_ = th_.Event(), th_.Event(), {}
        def slow_():
            started_.set(); gate_.wait(5); return first_fn()
        def keep_(k, f):
            try:
                got_[k] = f()
            except TE_ as e:
                got_[k] = e
        t1_ = th_.Thread(target=keep_, args=("first", lambda: rp_.run(name, args1, slow_, 5))); t1_.start(); started_.wait(5)
        t2_ = th_.Thread(target=keep_, args=("second", lambda: rp_.run(name, args2, second_fn, 5))); t2_.start()
        time.sleep(0.2); gate_.set(); t1_.join(5); t2_.join(5)
        return got_
    runs_.clear()
    got_ = pair_("install_mod", {"archive": "a.7z"}, {"archive": "a.7z"}, fn_("slow"), fn_("dup"))
    check("repeats: the same call while the first still runs waits, gets its answer marked as a repeat, and runs nothing",
          runs_ == ["slow"] and got_["first"] == {"done": "slow"} and got_["second"]["done"] == "slow"
          and got_["second"]["repeat"] is True and got_["second"]["repeat_note"] == RP.NOTE)
    runs_.clear()
    got_ = pair_("download_mod", {"file_id": 1}, {"file_id": 1}, fn_("no", fail=True), fn_("dup"))
    check("repeats: when the first call fails, the waiting repeat gets the same error and nothing runs again",
          runs_ == ["no"] and isinstance(got_["first"], TE_) and got_["second"] is got_["first"])
    runs_.clear()
    got_ = pair_("set_mods_enabled", {"names": ["A"]}, {"names": ["B"]}, fn_("A"), fn_("B"))
    check("repeats: a different call while another runs is not held up or answered for it",
          sorted(runs_) == ["A", "B"] and got_["second"] == {"done": "B"})
    runs_.clear()
    got_ = pair_("run_executable", {"executable": "LOOT"}, {"executable": "LOOT"}, fn_("loot", result=["x"]), fn_("dup"))
    check("repeats: an answer that isn't a dict is kept under 'result' in the repeat",
          got_["first"] == ["x"] and got_["second"]["result"] == ["x"] and got_["second"]["repeat"] is True)
    gate2_, started2_ = th_.Event(), th_.Event()
    def stuck_():
        started2_.set(); gate2_.wait(5); return {"done": "stuck"}
    t3_ = th_.Thread(target=lambda: rp_.run("download_mod", {"file_id": 2}, stuck_, 5)); t3_.start(); started2_.wait(5)
    try:
        rp_.run("download_mod", {"file_id": 2}, fn_("dup2"), 0.2); waited_ = ""
    except TE_ as e:
        waited_ = str(e)
    gate2_.set(); t3_.join(5)
    check("repeats: a repeat that waits too long for the first call says so and does nothing",
          "still running" in waited_ and "dup2" not in runs_)
    check("repeats: nothing is kept once calls have finished", rp_._running == {})
    # A job that started on MO2's thread and ran past its time limit (the invoker's StillRunning) may still make its
    # change: the call is kept as running until the job really ends, and a repeat in that time does nothing.
    from mo2_mcp.invoker import StillRunning as SR_
    end_ = th_.Event()
    def late_():
        runs_.append("late"); raise SR_("still running in MO2", end_)
    try:
        rp_.run("create_separator", {"name": "X"}, late_, 5); first_err_ = None
    except SR_ as e:
        first_err_ = e
    kept_ = list(rp_._running)
    try:
        rp_.run("create_separator", {"name": "X"}, fn_("dup3"), 0.2); during_ = ""
    except TE_ as e:
        during_ = str(e)
    got3_ = {}
    def after_():
        try:
            rp_.run("create_separator", {"name": "X"}, fn_("dup4"), 5)
        except TE_ as e:
            got3_["e"] = str(e)
    t4_ = th_.Thread(target=after_); t4_.start(); time.sleep(0.2); end_.set(); t4_.join(5)
    for _ in range(50):
        if rp_._running == {}: break
        time.sleep(0.02)
    check("repeats: a call still running in MO2 past its time limit stays 'running': a repeat meanwhile does nothing, "
          "a repeat that sees it end is told to check what it did, and afterwards it is forgotten",
          isinstance(first_err_, TE_) and len(kept_) == 1 and "still running" in during_
          and "has now finished" in got3_.get("e", "") and "dup3" not in runs_ and "dup4" not in runs_
          and rp_._running == {})


def invoker_live():
    """Time limits on MO2's GUI thread: a job that never started did nothing; one that started may still finish."""
    from mo2_mcp.invoker import StillRunning as SR_
    from mo2_mcp.mcp import ToolError as TE_
    import threading as th_
    inv_ = plug._invoker
    hold_, held_, ran_ = th_.Event(), th_.Event(), []
    inv_.post(lambda: (held_.set(), hold_.wait(5)))  # MO2's thread busy with something else
    held_.wait(5)
    try:
        inv_.invoke(lambda: ran_.append("queued"), 0.2); err_ = None
    except TimeoutError as e:
        err_ = e
    hold_.set(); time.sleep(0.2)
    check("invoker: a job MO2's thread never started in time is dropped: 'busy', nothing was done, and it never runs later",
          err_ is not None and not isinstance(err_, SR_) and "Nothing was done" in str(err_) and ran_ == [])
    try:
        inv_.invoke(lambda: (time.sleep(0.5), ran_.append("slow")), 0.2); err2_ = None
    except TimeoutError as e:
        err2_ = e
    still_ = ran_ == []
    finished_ = isinstance(err2_, SR_) and err2_.done.wait(5)
    check("invoker: a job that started and runs past the limit says it is still running in MO2 and may still finish "
          "(a ToolError the AI reads, and still a TimeoutError), then finishes",
          isinstance(err2_, SR_) and isinstance(err2_, TE_) and "still running" in str(err2_)
          and "check" in str(err2_).lower() and still_ and finished_ and ran_ == ["slow"])


def open_programs_pure():
    """Which running programs hold back changes (openprograms.py)."""
    from mo2_mcp import openprograms as OP
    now = {"t": 100.0}; running = {"names": []}
    op = OP.OpenPrograms(lambda: running["names"], clock=lambda: now["t"])
    running["names"] = ["explorer.exe", "SkyrimSE.exe", "chrome.exe", "SSEEdit64.exe", "CreationKit.exe", "DynDOLODx64.exe"]
    check("open programs: the game, xEdit, the CK and DynDOLOD are seen whoever started them; other programs are not",
          op.found() == ["CreationKit.exe", "DynDOLODx64.exe", "SkyrimSE.exe", "SSEEdit64.exe"])
    running["names"] = ["skse64_loader.exe"]; op.started("H:/Game/skse64_loader.exe")
    running["names"] = ["SkyrimSE.exe"]; now["t"] += 60
    check("open programs: the SKSE loader has quit, the game it started is still seen", op.found() == ["SkyrimSE.exe"])
    running["names"] = []; op.started("H:\\Tools\\BodySlide\\OutfitStudio.exe")
    check("open programs: a program MO2 is starting does not count before it runs", op.found() == [])
    running["names"] = ["OutfitStudio.exe"]
    check("open programs: a program from MO2 that isn't on the list counts while it runs", op.found() == ["OutfitStudio.exe"])
    running["names"] = []; now["t"] += OP.GRACE + 1; op.found(); running["names"] = ["OutfitStudio.exe"]
    check("open programs: once it is gone it is forgotten (a later one started elsewhere doesn't count)", op.found() == [])
    op.started("C:/Windows/explorer.exe"); running["names"] = ["explorer.exe"]
    check("open programs: programs Windows always runs never count, even when MO2 started one", op.found() == [])
    running["names"] = None
    check("open programs: a failed process list blocks nothing", op.found() == [])
    check("open programs: with no way to list processes (not Windows) nothing is found", OP.OpenPrograms(None).found() == [])


def fileerrors_pure():
    """Plain words for a file another program holds or changes during a read, without the file's full path."""
    from mo2_mcp import fileerrors as FE, vfs as V, bsa as B
    from fixtures import make_bsa as mk_
    held_ = PermissionError(13, "Permission denied", "C:\\Users\\Bob\\Mods\\X.esp"); held_.winerror = 32
    check("fileerrors: a file another program holds says so, says what to do, and never shows the path",
          "another program has it open" in FE.describe(held_) and "run the check again" in FE.describe(held_)
          and "Bob" not in FE.describe(held_))
    check("fileerrors: gone, refused and changed each get their own sentence",
          "removed or renamed" in FE.describe(FileNotFoundError(2, "No such file", "C:\\Users\\Bob\\x.nif"))
          and "refused access" in FE.describe(PermissionError(13, "Permission denied"))
          and "changed on disk" in FE.describe(FE.ChangedDuringRead("x")) and FE.describe(ValueError("damaged NIF")) == "damaged NIF")
    d_ = tempfile.mkdtemp()
    os.makedirs(os.path.join(d_, "M", "meshes"))
    open(os.path.join(d_, "M", "meshes", "a.nif"), "wb").write(b"abc")
    mk_(os.path.join(d_, "A.bsa"), {"meshes\\b.nif": b"bsa-b"})
    inp_ = V.VfsInput(mods=[("M", os.path.join(d_, "M"))], overwrite=d_, data_dir=d_, plugins=[], game_ini=None)
    entry_ = B.read_index(os.path.join(d_, "A.bsa"))[0]
    real_ = FE.snapshot
    try:
        seq_ = iter([(3, 1), (3, 2)])
        FE.snapshot = lambda f: next(seq_)
        try:
            V.read(inp_, "meshes\\a.nif", V.Source("mod", "M", size=3)); loose_ = ""
        except FE.ChangedDuringRead as e:
            loose_ = str(e)
        seq_ = iter([(9, 1), (10, 1)])
        try:
            B.read_file(os.path.join(d_, "A.bsa"), entry_); arch_ = ""
        except FE.ChangedDuringRead as e:
            arch_ = str(e)
    finally:
        FE.snapshot = real_
    check("fileerrors: a loose file or an archive whose size or time changes during the read is ChangedDuringRead, "
          "not damaged data", "a.nif" in loose_ and "A.bsa" in arch_
          and V.read(inp_, "meshes\\a.nif", V.Source("mod", "M", size=3)) == b"abc"
          and B.read_file(os.path.join(d_, "A.bsa"), entry_) == b"bsa-b")
    shutil.rmtree(d_)
    # Plugins are read with a handle that lets other programs rename or replace the file meanwhile (xEdit saves by
    # replacing the plugin), and never mapped into memory: Windows refuses to replace a mapped file.
    from mo2_mcp import records as R_, espm as E_, seq as S_, cksession as C_
    d2_ = tempfile.mkdtemp(); f2_ = os.path.join(d2_, "x.bin"); open(f2_, "wb").write(b"plugin bytes")
    with FE.open_shared(f2_) as fh_:
        first_ = fh_.read(6)
    check("fileerrors: open_shared and read_shared read the file (a plain open off Windows); a missing file is FileNotFoundError",
          first_ == b"plugin" and FE.read_shared(f2_) == b"plugin bytes"
          and raises(FileNotFoundError, FE.read_shared, os.path.join(d2_, "gone.bin")))
    shutil.rmtree(d2_)
    check("plugins are never mapped into memory (records, espm, seq, cksession), so xEdit can save over them during a check",
          not any(hasattr(m_, "mmap") for m_ in (R_, E_, S_, C_)))
    from mo2_mcp import mcp as M_
    def held_tool_(args):
        e_ = PermissionError(13, "Permission denied", "C:\\Users\\Bob\\mods\\X\\Big.bsa"); e_.winerror = 32; raise e_
    srv_ = M_.McpServer("t", "1", [M_.Tool("held", "d", {}, held_tool_)])
    rep_ = json.loads(srv_.handle_payload(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                      "params": {"name": "held", "arguments": {}}}).encode()))
    txt_ = rep_["result"]["content"][0]["text"]
    eb_ = json.loads(srv_.handle_payload(b"[]"))
    check("mcp: an empty batch gets an Invalid request error, as JSON-RPC asks", eb_.get("error", {}).get("code") == -32600 and eb_.get("id") is None)
    check("mcp: a file error no tool caught names the file, says another program holds it and what to do, "
          "and shows no folder path", rep_["result"]["isError"] and "Big.bsa" in txt_
          and "another program has it open" in txt_ and "Bob" not in txt_ and "PermissionError" not in txt_)


def cshaders_pure():
    """Community Shaders' settings, presets and weather files, read without MO2 (t37)."""
    from mo2_mcp import cshaders as CS_
    st_ = CS_.parse_settings(json.dumps({"Version": "2-0-1-0", "Disable at Boot": {"B": True, "A": True, "C": False},
                                         "Presets": {"activePackId": "X", "baselinePackIds": ["Y", 3]},
                                         "General": {"Enable Shaders": True, "Nested": {"a": 1}, "Language": "sv"}}))
    check("cshaders: settings: off-at-boot features sorted, chosen presets, only simple general switches",
          st_ == {"version": "2-0-1-0", "off_at_boot": ["A", "B"], "baseline": ["Y"], "active": "X",
                  "general": {"Enable Shaders": True, "Language": "sv"}})
    check("cshaders: settings that aren't a JSON object raise ValueError", raises(ValueError, CS_.parse_settings, "[1, 2]")
          and raises(ValueError, CS_.parse_settings, "{bad"))
    check("cshaders: an empty or odd settings file gives empty values", CS_.parse_settings("{}") ==
          {"version": "", "off_at_boot": [], "baseline": [], "active": "", "general": {}})
    pr_ = CS_.parse_preset(json.dumps({"name": "N", "type": "CS", "author": "Au", "version": "1", "csVersion": "2.0.0",
                                       "requiredFeatures": ["F", 5], "disableAtBoot": {"G": True, "H": False}}))
    check("cshaders: preset: name, type, author, version, CS version, what it needs and turns off",
          pr_ == {"name": "N", "type": "CS", "author": "Au", "version": "1", "cs_version": "2.0.0", "requires": ["F"], "turns_off": ["G"]})
    check("cshaders: weather file names give the plugin", CS_.weather_plugin("0xB8F~A Clear Map of Skyrim.esp.json") == "A Clear Map of Skyrim.esp"
          and CS_.weather_plugin("notes.json") is None and CS_.weather_plugin("0x1~Mod.esm.JSON") == "Mod.esm")
    check("cshaders: versions compare across the two spellings (2-0-1-0 and 2.1.0)",
          CS_.newer("2.1.0", "2-0-1-0") and not CS_.newer("2.0.0", "2-0-0-0") and not CS_.newer("2.0.1", "2-0-1-0")
          and not CS_.newer("x", "2-0-0") and not CS_.newer("2.0.0", None))


def menus_pure():
    """check_menus: finding menus and reading their settings, without MO2."""
    from mo2_mcp import menus as M, pex as PX
    from fixtures import make_pex as mp_
    lib = {n.lower(): PX.read(mp_(n, p)) for n, p in [
        ("SKI_ConfigBase", ""), ("MCM_ConfigBase", "SKI_ConfigBase"), ("MyMCM", "SKI_ConfigBase"),
        ("HelperMCM", "MCM_ConfigBase"), ("Deep", "MyMCM"), ("Quest_Only", "Quest"), ("Loop_A", "Loop_B"), ("Loop_B", "Loop_A")]}
    ld = lib.get
    coded_ = PX.read(mp_("CodeMCM", "SKI_ConfigBase", text_sets=(("ModName", "$Coded"), ("Other", "x"), ("::ModName_var", "Var"),
                                                                 ("::temp9", "not a property"))))
    check("pex: `Property = \"text\"` in the code is read, as a propset or an assign to ::Property_var (what menus set ModName with)",
          coded_.text_sets == [("ModName", "$Coded"), ("Other", "x"), ("ModName", "Var")] and PX.read(mp_("Plain", "")).text_sets == [])
    check("menus: a SkyUI menu, an MCM Helper menu, one through a parent of its own",
          M.base_of("MyMCM", ld) == "skyui" and M.base_of("helpermcm", ld) == "mcm_helper" and M.base_of("deep", ld) == "skyui")
    check("menus: not a menu, a missing parent, a parent loop and the two base scripts themselves",
          M.base_of("quest_only", ld) is None and M.base_of("ghost", ld) is None and M.base_of("loop_a", ld) is None
          and M.base_of("SKI_ConfigBase", ld) is None and M.base_of("mcm_configbase", ld) is None)
    check("menus: own save/load needs a framework and a save/load word; a missing framework DLL is told",
          M.saving(["JsonUtil", "SavePreset"], {"papyrusutil.dll"}) == ("presets", "PapyrusUtil")
          and M.saving(["FISSFactory", "LoadPreset"], {"papyrusutil.dll"}) == ("presets_need", "FISS")
          and M.saving(["JsonUtil", "GetIntValue"], {"papyrusutil.dll"}) == ("save_only", None)
          and M.saving(["Preset page"], set()) == ("save_only", None))
    ini = M.read_ini(b"bLoose=1\n[Main]\nbEnabled = 1 ; on\nfScale=0.50\n; note\nsName = \"a;b\"\n[Main]\nfScale=0.75\n")
    check("menus: INI read by section and key, comments cut, a later line wins, keys outside a section skipped",
          ini.get(("main", "benabled")) == ("Main", "bEnabled", "1") and ini[("main", "fscale")][2] == "0.75"
          and ini[("main", "sname")][2] == '"a;b"' and ("", "bloose") not in ini)
    tr = M.read_translations(b"\xff\xfe" + "$MyMenu\tMy Menu\r\n$Enable\tEnable it\r\nnot a key\r\n".encode("utf-16-le"))
    check("menus: a UTF-16 translation file, keys looked up without case; plain text stays",
          tr == {"$mymenu": "My Menu", "$enable": "Enable it"} and M.translate("$MYMENU", tr) == "My Menu"
          and M.translate("Plain", tr) == "Plain" and M.translate("$Unknown", tr) == "$Unknown")
    cfg = M.read_config(b'{"displayName": "Helper", "pages": [{"content": [{"id": "bEnabled:Main", "text": "$Enable"}, '
                        b'{"id": "fScale:Main", "text": "Scale"}, {"type": "header", "text": "Looks"}]}]}')
    names = M.labels(cfg)
    check("menus: option labels by setting from config.json", names == {("main", "benabled"): "$Enable", ("main", "fscale"): "Scale"}
          and M.read_config(b"not json") == {} and M.read_config(b"[1]") == {})
    ch = M.changed_settings(M.read_ini(b"[Main]\nbEnabled=1\nfScale=0.5\n"),
                            M.read_ini(b"[Main]\nbEnabled=0\nfScale=0.500000\niNew=3\n"), names, tr)
    check("menus: changed values against the defaults, 0.5 = 0.500000, a value without default",
          ch == [{"setting": "bEnabled:Main", "label": "Enable it", "value": "0", "default": "1"},
                 {"setting": "iNew:Main", "label": None, "value": "3", "default": None}])
    paths = ["skse\\plugins\\communityshaders\\features\\x.json", "skse\\plugins\\communityshaders\\settingsuser.json",
             "skse\\plugins\\communityshaders.dll", "skse\\plugins\\ied\\settings.json", "skse\\plugins\\other.ini",
             "meshes\\communityshaders.json"]
    check("menus: an overlay's settings files, user settings first, DLLs and other folders left out",
          M.settings_files(("communityshaders",), paths) == ["skse\\plugins\\communityshaders\\settingsuser.json",
                                                              "skse\\plugins\\communityshaders\\features\\x.json"])
    st, new, gone = M.remember(None, {"a": "A", "b": "B"}, "t1")
    check("menus: the first check calls nothing new", new == [] and gone == [] and st["menus"]["a"] == {"name": "A", "first_seen": ""})
    st, new, gone = M.remember(st, {"a": "A", "c": "C"}, "t2")
    check("menus: a new menu and a gone one", new == ["c"] and gone == ["b"] and st["menus"]["c"]["first_seen"] == "t2"
          and st["gone"] == {"b": {"name": "B", "gone": "t2"}})
    st, new, gone = M.remember(st, {"a": "A", "b": "B", "c": "C"}, "t3")
    check("menus: a menu that comes back leaves the gone list", new == ["b"] and gone == [] and st["gone"] == {})
    st2, _, _ = M.remember(st, {}, "t4", keep_gone=2)
    check("menus: the gone list is capped", len(st2["gone"]) == 2)

def hotkeys_pure():
    """check_hotkeys: key names, the control map, MCM Helper keymaps, known SKSE settings, conflicts."""
    from mo2_mcp import hotkeys as H, menus as M
    check("hotkeys: DirectInput and Windows key codes become the same names; no key and gamepad buttons are none",
          H.dik_name(0xCF) == "End" == H.vk_name(0x23) and H.dik_name(0x18) == "O" == H.vk_name(0x4F)
          and H.dik_name(0x101) == "Right Mouse" and H.dik_name(0) is None and H.dik_name(0xFF) is None
          and H.dik_name(-1) is None and H.dik_name(0x10F) is None and H.vk_name(0x82) == "F19")
    cm = ("// comment\tline\n\nForward\t\t0x11\t\t0xff\t0xff\t1\t1\t0\t0x801\n"
          "Hotkey1\t\t0x02,0x4f\t0xff\t0x0004\t0\t0\t0\t0x908\n"
          "Multi-Screenshot\t0x1d+0xb7,0x9d+0xb7\t0xff\t0xff\t0\t0\t0\n"
          "Move\t\t0xff\t\t0xff\t0x000b\t0\t0\t0\t0x801\n"
          "Accept\t\t!0,Activate\t\t!0,Activate\t0x1000\t0\t0\t0\t0x8\n\nMenu Only\t0x30\t0xff\t0xff\t0\t0\t0\n")
    got = [(b.combo(), b.action) for b in H.control_map(cm, "controlmap.txt")]
    check("hotkeys: the control map's Gameplay block: alternatives, combos (once for Left and Right Ctrl), unbound "
          "and !references skipped, later blocks left out",
          got == [("W", "Forward"), ("1", "Hotkey1"), ("Num 1", "Hotkey1"), ("Ctrl+Print Screen", "Multi-Screenshot")])
    cfg = {"pages": [{"content": [{"id": "iKey:Main", "type": "keymap", "text": "$Open"},
                                  {"id": "bOn:Main", "type": "toggle", "text": "On"},
                                  {"id": "iPad:Main", "type": "keymap", "text": "Pad"}]}]}
    hb = H.helper_bindings("MyMod", "My Mod", "My Mod", cfg, M.read_ini(b"[Main]\niKey=35\niPad=271\n"),
                           M.read_ini(b"[Main]\niKey=0x24\n"), {"$open": "Open it"})
    check("hotkeys: an MCM Helper keymap valued from the user's settings, a gamepad button left out",
          [(b.key, b.action, b.context, b.source, b.file) for b in hb] ==
          [("J", "My Mod: Open it", "game", "MCM\\Settings\\MyMod.ini [Main] iKey", "MCM\\Config\\MyMod")])
    sk = H.helper_bindings("SkyUI_SE", "SkyUI", "MCM Helper", cfg, M.read_ini(b"[Main]\niKey=57\n"), {})
    check("hotkeys: SkyUI's own keys work in its menus; defaults when the user has none",
          [(b.key, b.context, b.source) for b in sk] == [("Space", "menu", "MCM\\Config\\SkyUI_SE\\settings.ini [Main] iKey")])
    check("hotkeys: labels with SkyUI's templates read as shown",
          H.label_text("$Group {1}", {}) == "Group 1" and H.label_text("{$Group}/{$Ungroup}", {"$group": "Grp"}) == "Grp/Ungroup"
          and H.label_text("$Open", {"$open": "Open it"}) == "Open it" and H.label_text("Plain", {}) == "Plain")
    kb = H.helper_keybinds(b'{"keybinds": [{"keycode": 48, "modName": "Mod A", "id": "toggle"}, {"keycode": 0}, "x"]}', "Out")
    check("hotkeys: MCM Helper's keybinds.json; damaged JSON reads as nothing",
          [(b.key, b.action) for b in kb] == [("B", "Mod A: toggle")] and H.helper_keybinds(b"{nope", "x") == [])
    cs = H.KNOWN[0]
    csb = H.known_bindings(cs, cs.files[0], b'{"Menu": {"ToggleKey": 35, "CSEditorToggleKey": [16, 35], "EffectToggleKey": 130, '
                                            b'"ScreenshotKey": 0}}', "CS")
    check("hotkeys: Community Shaders' Windows key codes, a combo as a list, F19 kept but marked off-keyboard by name",
          [(b.combo(), b.action) for b in csb] == [("End", "Community Shaders: open the menu"),
                                                    ("F19", "Community Shaders: effects on/off"),
                                                    ("Shift+End", "Community Shaders: editor")])
    oar = next(k for k in H.KNOWN if k.name == "Open Animation Replacer")
    sdt = next(k for k in H.KNOWN if k.name == "SSE Display Tweaks")
    cl = next(k for k in H.KNOWN if k.name == "Crash Logger")
    check("hotkeys: modifier flags (OAR), SSE Display Tweaks' ComboKey, Crash Logger's VK combo and its on/off switch",
          [b.combo() for b in H.known_bindings(oar, oar.files[0], b"[UI]\nuToggleUIKey = 24\nuToggleUIKeyShift = 1\n", "OAR")] == ["Shift+O"]
          and [b.combo() for b in H.known_bindings(sdt, sdt.files[0], b"[Limiter]\nComboKey=1\nToggleKey=0xD2\n", "SDT")] == ["Shift+Insert"]
          and [b.combo() for b in H.known_bindings(cl, cl.files[0], b"[Debug]\nEnable Thread Dump Hotkey = true\nThread Dump Hotkey = 17, 16, 123\n", "CL")] == ["Ctrl+Shift+F12"]
          and H.known_bindings(cl, cl.files[0], b"[Debug]\nEnable Thread Dump Hotkey = false\nThread Dump Hotkey = 17, 16, 123\n", "CL") == [])
    check("hotkeys: a combination with a held key that is not Shift, Ctrl or Alt keeps that key's name",
          [b.combo() for b in H.known_bindings(cl, cl.files[0], b"[Debug]\nThread Dump Hotkey = 16, 65, 83\n", "CL")] == ["Shift+A+S"])
    ied = next(k for k in H.KNOWN if k.name == "Immersive Equipment Displays")
    check("hotkeys: Immersive Equipment Displays' open key, a combination written with +, an empty setting",
          [(b.combo(), b.action) for b in H.known_bindings(ied, ied.files[0], b"[GUI]\nToggleKeys = 0x2A+0x0E\nTogglePlayerDisplayKeys=\n", "IED")]
          == [("Shift+Backspace", "Immersive Equipment Displays: open the menu")])
    gs_ = H.guessed_bindings("skse\\plugins\\some.ini", b"[Main]\niHotkey = 34\nfKeyboardPanSpeed = 50\nbEnableHotkey = 1\nsKeyword = 30\n"
                             b"ToggleKey=0\nuShortcut = 0x3C\nKeyCode = 300\nMenuKey = 42+59\nfHotkeyDelay = 2.5\niSomething = 34\nOddKey = 0x67\n", "Some Mod")
    check("hotkeys: in an unknown plugin's INI, settings named like a hotkey with a key code are guesses; other names, "
          "0, 1, decimals, gamepad codes and codes without a key name are not",
          [(b.combo(), b.action, b.source) for b in gs_] == [("G", "iHotkey", "skse\\plugins\\some.ini [Main] iHotkey"),
                                                             ("F2", "uShortcut", "skse\\plugins\\some.ini [Main] uShortcut"),
                                                             ("Shift+F1", "MenuKey", "skse\\plugins\\some.ini [Main] MenuKey")]
          and all(b.mod == "Some Mod" and b.file == "skse\\plugins\\some.ini" for b in gs_))
    check("hotkeys: guesses in JSON and TOML files, at any depth; a damaged file reads as nothing",
          [(b.combo(), b.action) for b in H.guessed_bindings("skse\\plugins\\a.json",
              b'{"Controls": {"ToggleKey": 35, "names": ["key"], "apiKey": "x", "open": {"key": 47}, "keyboardLayout": 3, "enableHotkey": true}}', "A")]
          == [("H", "ToggleKey"), ("V", "key")]
          and [(b.combo(), b.action) for b in H.guessed_bindings("skse\\plugins\\b.toml", b"[input]\ntoggle_key = 68\nspeed = 3\n", "B")] == [("F10", "toggle_key")]
          and H.guessed_bindings("skse\\plugins\\a.json", b"{nope", "A") == [] and H.guessed_bindings("skse\\plugins\\b.toml", b"= = =", "B") == [])
    def gk_(text): return [(b.combo(), b.action) for b in H.guessed_bindings("skse\\plugins\\x.ini", b"[A]\n" + text.encode(), "M")]
    check("hotkeys guesses: numbers written oddly never raise (leading zeros, far too many digits, other digit scripts)",
          gk_("iHotkey = 034\nToggleKeys = 0x2A+034\nuKey = " + "9" * 5000 + "\nMenuKey = \u0663\u0664\nOtherKey = 0x\nThirdKey = 0x22") == [("G", "iHotkey"), ("Shift+G", "ToggleKeys"), ("G", "ThirdKey")])
    check("hotkeys guesses: names that only contain 'key' by accident or name a setting about a key are not hotkeys; keyboard keys are",
          gk_("iMonkey = 5\niTurkey = 5\niHotkeyModifier = 42\niHotkeyCooldown = 5\niMaxKeys = 10\niGamepadHotkey = 4\nsHotkeyName = 34\n"
              "iKeyboardHotkey = 34\nuKeyboardKey = 35\nuToggleUIKey = 24\ntoggle_key = 59\nkey = 47\n")
          == [("G", "iKeyboardHotkey"), ("H", "uKeyboardKey"), ("O", "uToggleUIKey"), ("F1", "toggle_key"), ("V", "key")])
    deep_ = b"[" * 100000 + b"]" * 100000
    check("hotkeys guesses: a list of codes in JSON is a combination; a file nested absurdly deep reads as nothing; UTF-16 files are read",
          [(b.combo(), b.action) for b in H.guessed_bindings("skse\\plugins\\a.json", b'{"hotkey": [42, 34], "other": [1, "x"]}', "A")] == [("Shift+G", "hotkey")]
          and H.guessed_bindings("skse\\plugins\\a.json", deep_, "A") == []
          and H.guessed_bindings("skse\\plugins\\a.toml", b"a = " + deep_, "A") == []
          and [(b.combo(), b.action) for b in H.guessed_bindings("skse\\plugins\\a.json", '{"ToggleKey": 35}'.encode("utf-16"), "A")] == [("H", "ToggleKey")])
    check("hotkeys: F13-F15 have names too, so the no-such-key rule covers them",
          [H.dik_name(c) for c in (0x64, 0x65, 0x66)] == ["F13", "F14", "F15"] and H.dik_name(0x67) == "key 0x67")
    mem_ = [("_x", "Int"), ("::ModName_var", "String"), ("dodgekey", "Int"), ("::SneakKey_var", "Int"), ("iHotkeyOID", "Int"),
            ("fKeyDelay", "Float"), ("unbound_key", "Int"), ("count", "Int"), ("bUseKey", "Bool"), ("names", "String[]"),
            ("iHotkeyModifier", "Int"), ("minus_key", "Int"), ("odd_key", "Int")]
    val_ = [1, "TK Dodge", 56, 42, 5, 0.5, 0, 34, True, ("array", "String", 3), 42, -1, 0x67]
    sb_ = H.save_bindings("TKDodgeMCM", "TK Dodge", mem_, val_, 1, "TK Dodge SE", "Save1.ess")
    check("hotkeys from a save: a SkyUI menu script's whole-number variables named like a hotkey, with a key code; not "
          "SkyUI's own variables, option IDs, unbound keys (0, -1), decimals, switches, lists or codes without a key name",
          [(b.combo(), b.action, b.source) for b in sb_]
          == [("Left Alt", "TK Dodge: dodgekey", "save Save1.ess: TKDodgeMCM dodgekey"),
              ("Left Shift", "TK Dodge: SneakKey", "save Save1.ess: TKDodgeMCM ::SneakKey_var")]
          and all(b.context == "guess" and b.mod == "TK Dodge SE" and b.file == "save:TKDodgeMCM" for b in sb_)
          and H.save_bindings("X", "X", mem_[:3], val_[:2], 1, "M", "s.ess") == [])
    def sv_(*names): return [b.action for b in H.save_bindings("S", "M", [("_x", "Int")] + [(n_, "Int") for n_ in names], [1] + [3] * len(names), 1, "Mod", "s.ess")]
    check("hotkeys from a save: variables about a hotkey are not hotkeys - a menu line's ID (iHotkeyOption), a state, a mode, "
          "a slot, a count, the last or pressed key; names that say key binding are",
          sv_("iHotkeyOption", "iHotkeyState", "iHotkeyMode", "iHotkeyAction", "iHotkeyLevel", "iShortcutSlot",
              "iNumKeys", "iLastKey", "iPressedKey", "iSelectedKey", "_hotkeyOpt", "iHotkeyPage") == []
          and sv_("::QLIE_KeybindingTake_var", "QLIE_KeybindingTakeAll", "dodgekey", "::MenuKey_var", "OpenMenuHotkey", "iToggleKeyCode", "ActionShortcut", "HotkeyOpenMenu", "iNumpadKey")
              == ["M: QLIE_KeybindingTake", "M: QLIE_KeybindingTakeAll", "M: dodgekey", "M: MenuKey", "M: OpenMenuHotkey", "M: iToggleKeyCode", "M: ActionShortcut",
                  "M: HotkeyOpenMenu", "M: iNumpadKey"])
    check("hotkeys guesses in files: the same holds there (a mode or option of a hotkey is not a hotkey)",
          gk_("iHotkeyMode = 3\niHotkeyOption = 4\niShortcutSlot = 5\niLastKey = 6\nPressedKey = 7\niMenuHotkey = 34\nKeybindingUse = 35\n") == [("G", "iMenuHotkey"), ("H", "KeybindingUse")])
    check("hotkeys: which settings files are searched for guesses: SKSE plugin settings, not the known plugins' own folders or files",
          [H.guess_here(p_) for p_ in ("skse\\plugins\\some.ini", "skse\\plugins\\sub\\cfg.toml", "skse\\plugins\\x.json",
                                       "skse\\plugins\\openanimationreplacer.ini", "skse\\plugins\\communityshaders\\features\\x.json",
                                       "skse\\plugins\\risaallinonemenu\\defaults\\other.ini", "skse\\plugins\\some.dll",
                                       "skse\\some.ini", "mcm\\settings\\a.ini", "skse\\plugins\\devbench\\recordings\\r.json")]
          == [True, True, True, False, False, False, False, False, False, True])
    B = H.Binding
    found = H.conflicts([B("E", "Activate", "Skyrim", "cm", "game", file="cm"), B("E", "Open", "Mod A", "a.ini k", "game", file="a.ini"),
                         B("E", "Look", "Mod B", "b.ini k", "menu", file="b.ini"),
                         B("Space", "Search", "SkyUI", "s1", "menu", file="s"), B("Space", "Focus", "SkyUI", "s2", "menu", file="s"),
                         B("Page Up", "Launcher", "Risa", "r", "global", file="r"), B("Page Up", "Shop", "Mod C", "c", "menu", file="c"),
                         B("F19", "x", "CS", "c1", "global", file="c1"), B("F19", "y", "Other", "o", "global", file="o"),
                         B("O", "Menu", "OAR", "o", "global", ["Shift"], file="o"), B("O", "Other", "Mod D", "d", "game", file="d")])
    check("hotkeys: conflicts need another place and overlapping contexts; one file's keys, F13-F24 and other modifiers don't count",
          [(c["key"], sorted(b.mod for b in c["bindings"])) for c in found] ==
          [("E", ["Mod A", "Skyrim"]), ("Page Up", ["Mod C", "Risa"])])

def save_values_pure():
    """check_menus: values menus keep in a save (saves.script_data, menus.saved_changes)."""
    from mo2_mcp import saves as S, menus as M
    from fixtures import make_papyrus_data as mpd
    defs = [("SKI_ConfigBase", "Quest", [("_x", "Int")]),
            ("MyMCM", "SKI_ConfigBase", [("bOn", "Bool"), ("fScale", "Float"), ("sName", "String"), ("iKeyOID", "Int"),
                                         ("::Count_var", "Int"), ("gRef", "GlobalVariable"), ("arr", "Int[]"), ("nothing", "Form")])]
    vals = [(3, 5), (5, True), (4, 0.5), (2, "Hi"), (3, 42), (3, 9), (1, ("GlobalVariable", 0x1234)), (13, 0x8003), (0, None)]
    block = mpd(defs, [(0x501, "MyMCM", "busy", 0x04, vals), (0x502, "SKI_ConfigBase", "", 0, [(3, 1)])])
    d = S.script_data(block)
    check("save values: script data read past references, arrays and active scripts; members parents first",
          d.instances == {0x501: "MyMCM", 0x502: "SKI_ConfigBase"} and d.values[0x501][0] == "busy"
          and d.values[0x501][1][:5] == [5, True, 0.5, "Hi", 42] and d.values[0x501][1][6] == ("object", "GlobalVariable", 0x1234)
          and d.values[0x501][1][7] == ("array", 13, 0x8003) and d.values[0x501][1][8] is None
          and [m for m, _ in d.members("mymcm")] == ["_x", "bOn", "fScale", "sName", "iKeyOID", "::Count_var", "gRef", "arr", "nothing"])
    check("save values: an unknown value type or data for an unlisted instance is a SaveError",
          raises(S.SaveError, S.script_data, mpd(defs, [(0x501, "MyMCM", "", 0, vals)], damage="unknown_type"))
          and raises(S.SaveError, S.script_data, mpd(defs, [(0x501, "MyMCM", "", 0, vals)], damage="stray_id"))
          and raises(S.SaveError, S.script_data, block[:200]))
    ch = M.saved_changes(d.members("MyMCM"), d.values[0x501][1], 1,
                         {"bon": None, "fscale": 0.5, "sname": "Hi", "ikeyoid": 0, "::count_var": 7, "grefs": None})
    check("save values: changes against the starting values; no starting value means false/0/\"\"; option IDs, "
          "objects, arrays and undeclared variables left out; ::Name_var shown as Name",
          ch == [{"setting": "bOn", "type": "Bool", "value": True, "default": False},
                 {"setting": "Count", "type": "Int", "value": 9, "default": 7}])
    check("save values: option-ID names", M.is_option_id("_active_B", 256) and M.is_option_id("bid_bAllow", 3)
          and M.is_option_id("keyID", 4) and not M.is_option_id("dodgekey", 56) and not M.is_option_id("_active_B", True))

def crash_patterns_pure():
    """read_crash_log's known crash patterns (crashpatterns.py and the shipped crash_patterns.json)."""
    from mo2_mcp import crashpatterns as C
    log = ('CRASH TIME: x\nUnhandled exception "EXCEPTION_ACCESS_VIOLATION" at 0x1 SkyrimSE.exe+1\tmov\n'
           'ACCESS VIOLATION ANALYSIS:\n\tBase Register: rbx = 0x0\n\n'
           'POSSIBLE RELEVANT OBJECTS:\n\tRSP+90: (BSTriShape*) "Rock" ("rocks\\\\rock01.nif")\n\n'
           'SYSTEM SPECS:\n\tPHYSICAL MEMORY: 30.00 GB/31.94 GB\n\tGPU MEMORY: 4.15/10.02 GB\n\n'
           'CALL STACK ([P]robable / [S]tack scan):\n'
           '\t[ 0][P] 0x1   SkyrimSE.exe+155757A -> 107527+0x4EA\tmulss\n'
           '\t[ 1][P] 0x2   Foo.dll+12\tnop\n\t[ 2][P] 0x3   Bar.dll+1\n\t[ 3][P] 0x4   Late.dll+1\n'
           '\t[ 4][S] 0x5   Scanned.dll+1\n\n'
           'GAME STATE:\n\tOpen menus: Loading Menu, HUD Menu\n\n'
           'MODULES:\n\tnvwgf2umx.dll 0x1\nPLUGINS:\n\t[ 0] Skyrim.esm\n')
    p = C.parts(log)
    check("crash patterns: the log's parts - exception (with its analysis), [P] frames only, the top frames, objects, game state, "
          "Address Library IDs and memory use; module and plugin lists left out",
          "exception_access_violation" in p.exception and "base register" in p.exception and "scanned.dll" not in p.probable
          and "late.dll" in p.probable and "late.dll" not in p.top and "bar.dll" in p.top and "rock01.nif" in p.objects
          and "loading menu" in p.state and p.ids == ["107527"] and p.memory == {"ram": 93.9, "vram": 41.4}
          and "nvwgf2umx" not in (p.exception + p.probable + p.objects + p.state))
    pats = [{"id": "a", "title": "In the top frames", "signs": ["bar.dll"], "where": ["probable"]},
            {"id": "b", "title": "Lower frame only", "signs": ["late.dll"], "where": ["probable"]},
            {"id": "c", "title": "Driver in modules (never)", "signs": ["nvwgf2umx.dll"]},
            {"id": "d", "title": "Needs two", "signs": [".nif", "bstrishape", "ninode"], "min": 2, "strong": 3},
            {"id": "e", "title": "By ID", "ids": [107527, "999"]},
            {"id": "f", "title": "Memory", "memory": {"ram": 90, "vram": 90}},
            {"id": "g", "title": "Exception", "signs": ["exception_access_violation"], "where": ["exception"]},
            {"id": "h", "title": "Wrong place", "signs": ["rock01.nif"], "where": ["state"]}]
    got = {m["id"]: (m["strength"], m["found"]) for m in C.match(p, pats)}
    check("crash patterns: a sign in the top frames or the exception is strong, lower frames a hint; module lists, "
          "too few signs and other parts don't match; IDs and memory count",
          got == {"a": ("strong", ["probable (top frames): bar.dll"]), "b": ("hint", ["probable: late.dll"]),
                  "d": ("hint", ["objects: .nif", "objects: bstrishape"]), "e": ("hint", ["probable: Address Library ID 107527"]),
                  "f": ("hint", ["memory: RAM 93.9 % used"]), "g": ("strong", ["exception: exception_access_violation"])})
    check("crash patterns: a pattern file that isn't a list of patterns is a ValueError",
          raises(ValueError, C.load, b'{"patterns": [{"title": "no id"}]}') and raises(ValueError, C.load, b"nope")
          and len(C.load(b'[{"id": "x", "title": "X"}]')) == 1)
    with open(os.path.join(os.path.dirname(C.__file__), C.FILE), "rb") as f:
        shipped = C.load(f.read())
    check("crash patterns: the shipped list loads, ids are unique, every pattern has signs, IDs or a memory rule, "
          "and only known places",
          len(shipped) >= 10 and len({x["id"] for x in shipped}) == len(shipped)
          and all(x.get("signs") or x.get("ids") or x.get("memory") for x in shipped)
          and all(set(x.get("where", C.WHERE)) <= set(C.WHERE) for x in shipped)
          and all(x.get("explain") and x.get("try") for x in shipped))

def client():
    try:
        pure_tests()
        activity_pure()
        skseinfo_pure()
        peinfo_pure()
        gamefolder_pure()
        mothreport_pure()
        theme_install()
        modcompare_files_pure()
        modcompare_records_pure()
        modcompare_scripts_pure()
        archives_pure()
        seq_pure()
        cksettings_pure()
        papyrus_pure()
        cksession_pure()
        facegen_pure()
        nexus_pure()
        updates_pure()
        repeats_pure()
        invoker_live()
        cshaders_pure()
        fileerrors_pure()
        open_programs_pure()
        dumps_pure()
        menus_pure()
        hotkeys_pure()
        save_values_pure()
        crash_patterns_pure()
        st,r = rpc("initialize", {"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"t","version":"1"}})
        check("initialize", st==200 and r["result"]["protocolVersion"]=="2025-06-18")
        check("the plugin calls itself Moth Priest: in MO2's plugin list, to the AI app, and in its description; no AI product is named as the only one",
              plug.name() == "Moth Priest" and r["result"]["serverInfo"]["name"] == "moth-priest"
              and "Claude" not in plug.description().replace("the Claude desktop app, for one", "") and "MCP" in plug.description()
              and P.CONFIRM_TITLE == "Moth Priest – install mod?")
        import glob as glob_
        named_ = []
        for f_ in sorted(glob_.glob(os.path.join(os.path.dirname(P.__file__), "*.py"))) + [os.path.join(os.path.dirname(P.__file__), "bridge.ps1")]:
            for n_, line_ in enumerate(open(f_, encoding="utf-8").read().splitlines(), 1):
                # The Claude desktop app may be named (as one example, and by the button that connects that one app);
                # Claude as "the AI" may not.
                rest_ = re.sub(r"Claude (desktop )?app|claude_desktop_config|Claude-Data|claude_[*<]|claude_\w+|\\\\+Claude\b|\"Claude\"|[Cc]onnect_?[Cc]laude", "", line_)
                if "claude" in rest_.lower():
                    named_.append(f"{os.path.basename(f_)}:{n_}")
        print("lines naming Claude:", named_[:12])
        check("no text in the plugin speaks of Claude as the AI (it may be named as one example of an AI app)", named_ == [])
        check("extra instructions appended", r["result"]["instructions"].endswith("Follow the Step guide."))
        check("instructions explain the automatic backups", "_backup" in r["result"]["instructions"]
              and "backups" in r["result"]["instructions"] and "MO2 closed" in r["result"]["instructions"])
        check("instructions tell the AI to ask before share_load_order",
              "Never call share_load_order unless the user approved" in r["result"]["instructions"])
        check("notification -> 202", rpc("notifications/initialized", id_=None)[0]==202)
        check("bad token -> 401", rpc("ping", token="x"*40)[0]==401)
        check("bad host -> 404", rpc("ping", host="evil.com")[0]==404)
        req = urllib.request.Request(f"http://127.0.0.1:{conn['port']}/mcp", data=b'{"jsonrpc":"2.0","id":9,"method":"ping"}', method="POST",
            headers={"X-MO2-Token": conn["token"], "Origin": "https://evil.example"})
        try: urllib.request.urlopen(req, timeout=5); code = 200
        except urllib.error.HTTPError as e: code = e.code
        check("browser Origin -> 403", code==403)
        # -- the local server, hardened --
        import hashlib as hl_, hmac as hm_, socket as sk_
        url_ = f"http://127.0.0.1:{conn['port']}/mcp"
        def raw_(headers, body=b'{"jsonrpc":"2.0","id":9,"method":"ping"}'):
            rq_ = urllib.request.Request(url_, data=body, method="POST", headers=headers)
            try:
                with urllib.request.urlopen(rq_, timeout=20) as r_: return r_.status, dict(r_.headers), r_.read()
            except urllib.error.HTTPError as ex_: return ex_.code, dict(ex_.headers), b""
        ptr_ = json.loads(P.CONNECTION_FILE.read_text())
        check("connection.json next to the plugin holds no token any more: the port, the version and where the token file is",
              "token" not in ptr_ and ptr_["port"] == conn["port"] and ptr_["version"] == P.VERSION
              and json.loads(open(ptr_["token_file"]).read())["token"] == conn["token"] and len(conn["token"]) >= 40)
        st_, hd_, _b = raw_({"X-MO2-Token": conn["token"], "X-MO2-Nonce": "abc123"})
        check("the server proves it knows the token (a keyed hash of the caller's nonce), and closes each connection after its answer",
              st_ == 200 and hd_.get("X-MO2-Proof") == hm_.new(conn["token"].encode(), b"abc123", hl_.sha256).hexdigest()
              and hd_.get("Connection") == "close")
        st2_, hd2_, _b = raw_({"X-MO2-Token": "x" * 43, "X-MO2-Nonce": "abc123"}); st3_, hd3_, _b = raw_({"X-MO2-Token": conn["token"]})
        st4_, hd4_, _b = raw_({"X-MO2-Token": conn["token"], "X-MO2-Nonce": "n" * 500})
        check("no proof without the right token, none without a nonce, none for an absurdly long nonce",
              st2_ == 401 and "X-MO2-Proof" not in hd2_ and st3_ == 200 and "X-MO2-Proof" not in hd3_ and st4_ == 200 and "X-MO2-Proof" not in hd4_)
        check("a token header with other than plain characters is just a wrong token", raw_({"X-MO2-Token": "t\u00f6k\u00e9n" * 8})[0] == 401)
        def sock_(data, wait=3.0):
            c_ = sk_.create_connection(("127.0.0.1", conn["port"]), timeout=wait)
            try:
                c_.sendall(data)
                try: return c_.recv(4096)
                except (sk_.timeout, TimeoutError): return None
            finally: c_.close()
        head_ = f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{conn['port']}\r\nX-MO2-Token: {conn['token']}\r\n".encode()
        check("a Content-Length that is no number is answered with 400", b" 400 " in (sock_(head_ + b"Content-Length: abc\r\n\r\n") or b""))
        rt0_ = P.REQUEST_TIMEOUT; P.REQUEST_TIMEOUT = 0.5
        try:
            slow1_ = sock_(head_ + b"Content-Length: 100\r\n\r\n{}", wait=3.0)   # says 100 bytes, sends 2
            slow2_ = sock_(b"POST /mcp HTT", wait=3.0)                                # stops in the middle of the first line
        finally:
            P.REQUEST_TIMEOUT = rt0_
        check("a caller that sends half a request is dropped after the time limit instead of holding a thread for ever",
              slow1_ is not None and b" 200 " not in slow1_ and slow2_ is not None)
        def until_(cond_, wait=3.0):
            t_ = time.time()
            while time.time() - t_ < wait:
                if cond_(): return True
                time.sleep(0.02)
            return cond_()
        until_(lambda: plug._httpd._open == 0)
        mc0_ = P.MAX_CONNECTIONS; P.MAX_CONNECTIONS = 2
        idle_ = [sk_.create_connection(("127.0.0.1", conn["port"]), timeout=5) for _ in range(2)]
        try:
            until_(lambda: plug._httpd._open == 2)
            try: over_ = rpc("ping")[0]
            except Exception as ex_: over_ = type(ex_).__name__
        finally:
            for c_ in idle_: c_.close()
            P.MAX_CONNECTIONS = mc0_
        until_(lambda: plug._httpd._open == 0)
        check("more connections at once than the limit are turned away, and service returns when they are gone", over_ != 200 and rpc("ping")[0] == 200)
        tok0_, tf0_ = conn["token"], ptr_["token_file"]
        plug.stop()
        gone_ = not P.CONNECTION_FILE.exists() and not os.path.exists(tf0_)
        plug.start(); conn.update(P.connection())
        check("the token is new at every start, and stopping removes both connection files",
              gone_ and conn["token"] != tok0_ and rpc("ping", token=tok0_)[0] == 401 and rpc("ping")[0] == 200)
        la0_ = os.environ.get("LOCALAPPDATA"); os.environ["LOCALAPPDATA"] = os.path.join(tmp, "localappdata")
        try:
            sf_ = str(P.secret_file()); other_cf_ = P.CONNECTION_FILE; P.CONNECTION_FILE = P.Path(tmp) / "elsewhere" / "connection.json"
            sf2_ = str(P.secret_file()); P.CONNECTION_FILE = other_cf_
        finally:
            if la0_ is None: del os.environ["LOCALAPPDATA"]
            else: os.environ["LOCALAPPDATA"] = la0_
        check("on Windows the token file lies in the user's own LOCALAPPDATA (folder Moth Priest), one per MO2 install; without that folder, next to the plugin",
              sf_.startswith(os.path.join(tmp, "localappdata", "Moth Priest")) and sf_ != sf2_ and sf_.endswith(".json")
              and str(P.secret_file()).startswith(str(P.CONNECTION_FILE.parent)))
        import socketserver as ss_
        check("the server class asks for no address reuse on Windows (only a look at the setting: that the port really can't be shared is tried on Windows by tests/bridge_trial.py)",
              P.McpHttpServer.allow_reuse_address is (os.name != "nt") and issubclass(P.McpHttpServer, ss_.ThreadingMixIn))
        # -- after the review of this change --
        def hello_(headers, method="POST"):
            rq_ = urllib.request.Request(f"http://127.0.0.1:{conn['port']}/hello", data=b"" if method == "POST" else None, method=method, headers=headers)
            try:
                with urllib.request.urlopen(rq_, timeout=10) as r_: return r_.status, dict(r_.headers)
            except urllib.error.HTTPError as ex_: return ex_.code, dict(ex_.headers)
        h1_ = hello_({"X-MO2-Nonce": "n0nce"})
        check("hello: without any token the server proves that it is the plugin, so the bridge can check who is on the port before it sends anything",
              h1_[0] == 204 and h1_[1].get("X-MO2-Proof") == hm_.new(conn["token"].encode(), b"n0nce", hl_.sha256).hexdigest())
        check("hello: no nonce or an absurdly long one gets 400 and no proof; a browser Origin 403; a foreign Host 404; GET 405",
              hello_({})[0] == 400 and "X-MO2-Proof" not in hello_({})[1] and hello_({"X-MO2-Nonce": "n" * 500})[0] == 400
              and hello_({"X-MO2-Nonce": "a", "Origin": "http://evil.example"})[0] == 403
              and hello_({"X-MO2-Nonce": "a", "Host": "evil.example"})[0] == 404 and hello_({"X-MO2-Nonce": "a"}, method="GET")[0] == 405)
        sec_ = json.loads(open(json.loads(P.CONNECTION_FILE.read_text())["token_file"]).read())
        check("the token file names the port too, so the bridge need not believe connection.json about it", sec_ == {"port": conn["port"], "token": conn["token"]})
        rt0_ = P.REQUEST_TIMEOUT; P.REQUEST_TIMEOUT = 0.6
        try:
            c_ = sk_.create_connection(("127.0.0.1", conn["port"]), timeout=3); c_.sendall(b"POST /mcp HTTP/1.1\r\nX-Slow: "); c_.settimeout(0.02)
            t0_ = time.time(); dropped_ = None
            while time.time() - t0_ < 3.0 and dropped_ is None:
                try:
                    c_.sendall(b"a")                      # a byte every quarter second: each single read is in time
                    if c_.recv(16) == b"": dropped_ = time.time() - t0_
                except (sk_.timeout, TimeoutError): pass
                except OSError: dropped_ = time.time() - t0_
                time.sleep(0.25)
            c_.close()
        finally:
            P.REQUEST_TIMEOUT = rt0_
        check("a caller that sends a byte now and then is dropped too: the time limit is for the whole request, not for each read",
              dropped_ is not None and dropped_ < 2.0)
        until_(lambda: plug._httpd._open == 0)
        pr0_ = ss_.ThreadingMixIn.process_request; a_, b_ = sk_.socketpair()
        def boom_(self, request, client_address): raise RuntimeError("can't start new thread")
        ss_.ThreadingMixIn.process_request = boom_
        try:
            try: plug._httpd.process_request(a_, ("127.0.0.1", 1)); raised_ = False
            except RuntimeError: raised_ = True
        finally:
            ss_.ThreadingMixIn.process_request = pr0_; a_.close(); b_.close()
        check("a caller whose thread can't be started does not count as connected for ever", raised_ and plug._httpd._open == 0)
        sd0_ = plug._httpd.shutdown; at_stop_ = []
        def sd_(): at_stop_.append(P.CONNECTION_FILE.exists() or P.secret_file().exists()); sd0_()
        plug._httpd.shutdown = sd_
        plug.stop()
        check("stop(): both connection files are removed before the port is given up", at_stop_ == [False])
        P.CONNECTION_FILE.write_text(json.dumps({"port": 1, "version": "old", "token_file": "x"}))   # as left behind by a crash
        wj0_ = P._write_json; order_ = []
        def wj_(path, data): order_.append((P.Path(path).name, P.CONNECTION_FILE.exists())); return wj0_(path, data)
        P._write_json = wj_
        try: plug.start()
        finally: P._write_json = wj0_
        conn.update(P.connection())
        check("start(): a connection.json left by an earlier run is gone before the new token is written",
              order_[0] == (P.secret_file().name, False) and rpc("ping")[0] == 200)
        plug.stop()
        def wjfail_(path, data): raise PermissionError(13, "held open")
        P._write_json = wjfail_
        try:
            try: plug.start(); err_ = None
            except OSError as ex_: err_ = ex_
        finally: P._write_json = wj0_
        try: sk_.create_connection(("127.0.0.1", conn["port"]), timeout=2).close(); listening_ = True
        except OSError: listening_ = False
        check("start(): when the connection files can't be written, the server is stopped again and not left running where no bridge finds it",
              isinstance(err_, PermissionError) and not listening_ and plug._httpd is None and not P.CONNECTION_FILE.exists())
        plug.start(); conn.update(P.connection())
        check("...and the next start works", rpc("ping")[0] == 200)
        c_ = sk_.create_connection(("127.0.0.1", conn["port"]), timeout=5)
        try:
            c_.sendall(f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{conn['port']}\r\nX-MO2-Token: wrong\r\nContent-Length: 10\r\n\r\n".encode())
            c_.settimeout(0.5)
            try: early_ = c_.recv(100)
            except (sk_.timeout, TimeoutError): early_ = None
            c_.settimeout(5); c_.sendall(b"0123456789"); late_ = c_.recv(100)
        finally: c_.close()
        check("a refusal (here: wrong token) is sent only after the caller's body is taken in, so that closing the connection can't cut the answer off (Windows resets a connection closed with unread data)",
              early_ is None and b" 401 " in late_)
        import struct as st_
        he0_ = plug._httpd.handle_error; errs_ = []
        plug._httpd.handle_error = lambda request, client_address: errs_.append(client_address)
        try:
            c_ = sk_.create_connection(("127.0.0.1", conn["port"]), timeout=5); c_.sendall(b"POST /mcp HTTP/1.1\r\nX-Half: ")
            until_(lambda: plug._httpd._open == 1)
            c_.setsockopt(sk_.SOL_SOCKET, sk_.SO_LINGER, st_.pack("ii", 1, 0)); c_.close()   # the caller vanishes: a reset
            until_(lambda: plug._httpd._open == 0)
        finally:
            plug._httpd.handle_error = he0_
        check("a caller that vanishes in the middle of a request (or is dropped for being slow) leaves no error with a traceback in MO2's log", errs_ == [])
        rp0_ = os.replace; tries_ = []
        def rp_(a, b):
            tries_.append(1)
            if len(tries_) < 3: raise PermissionError(13, "held open")
            return rp0_(a, b)
        os.replace = rp_
        try: P._write_json(P.Path(tmp) / "retry.json", {"a": 1}); wrote_ = json.loads((P.Path(tmp) / "retry.json").read_text())
        except OSError as ex_: wrote_ = repr(ex_)
        finally: os.replace = rp0_
        check("a file that another program holds open for a moment (the bridge reading it) is written at the next try", wrote_ == {"a": 1} and len(tries_) == 3)
        st,r = rpc("tools/list"); names=[t["name"] for t in r["result"]["tools"]]
        nxt_ = next((t_ for t_ in r["result"]["tools"] if t_["name"] == "nexus_files"), {}).get("annotations", {})
        check("nexus_files reaches a website: open world, not read-only", nxt_.get("openWorldHint") is True and nxt_.get("readOnlyHint") is False)
        cut_ = next((t_ for t_ in r["result"]["tools"] if t_["name"] == "check_updates"), {}).get("annotations", {})
        check("check_updates reaches a website: open world, not read-only", cut_.get("openWorldHint") is True and cut_.get("readOnlyHint") is False)
        lt_ = next((t_ for t_ in r["result"]["tools"] if t_["name"] == "lint_papyrus"), {}).get("annotations", {})
        check("lint_papyrus is read-only", lt_.get("readOnlyHint") is True)
        check("tools/list has 68 tools", len(names)==68 and "check_large_refs" in names and "cell_overlaps" in names and "check_updates" in names and "moth_report" in names and "check_game_folder" in names and "vanilla_assets" in names and "lint_papyrus" in names and "decompile_papyrus" in names and "check_hotkeys" in names and "check_menus" in names and "read_crash_dump" in names and "nexus_files" in names and "check_facegen" in names and "ck_changes" in names and "compile_papyrus" in names and "ck_settings" in names and "set_ck_setting" in names and "check_seq" in names and "make_seq" in names and "check_archives" in names and "compare_mods" in names and "fomod" in names and "wait_for_install" in names)
        sh_ = [t for t in r["result"]["tools"] if t["name"] == "share_load_order"][0]["annotations"]
        check("share_load_order is marked open-world and not read-only", sh_["openWorldHint"] is True and sh_["readOnlyHint"] is False)
        e,t = call("get_status"); s=json.loads(t)
        la_ = plug._activity.recent()[-1]
        check("activity: a call is recorded", la_.tool == "get_status" and la_.ok is True)
        e,t = call("get_mod", {})
        la_ = plug._activity.recent()[-1]
        check("activity: bad arguments are recorded as failed, light red",
              e and la_.tool == "get_mod" and la_.ok is False and "missing required" in la_.result
              and plug._activity.light()[0] == "red")
        e,t = call("get_status")
        check("get_status counts", not e and s["mods"]=={"total":4,"enabled":3,"separators":2} and s["plugins"]["enabled"]==3)
        # the plugin has only ever run on one game version and one MO2 version: get_status says so elsewhere
        check("get_status: a game version this plugin never ran on is named in 'untested'; the MO2 version (tested) is not",
              "game version 1.6.1170" in s.get("untested", "") and "1.7.104" in s["untested"] and "Mod Organizer 2.5.2" in s["untested"]
              and "here: Mod Organizer" not in s["untested"])
        gv0_, av0_, gn0_ = Game.gameVersion, Org.appVersion, Game.gameName
        try:
            Game.gameVersion = lambda s: "1.7.104.0"
            e,t = call("get_status"); s1_ = json.loads(t)
            Org.appVersion = lambda s: mobase.VersionInfo("2.6.0")
            e,t = call("get_status"); s2_ = json.loads(t)
            Game.gameName = lambda s: "Fallout 4"
            e,t = call("get_status"); s3_ = json.loads(t)
        finally:
            Game.gameVersion, Org.appVersion, Game.gameName = gv0_, av0_, gn0_
        check("get_status: on the tested game and MO2 versions there is no 'untested' note", "untested" not in s1_)
        check("get_status: another MO2 version is named; the game version (now the tested one) is not",
              "Mod Organizer 2.6.0" in s2_.get("untested", "") and "game version" not in s2_["untested"])
        check("get_status: another game is named, with its version", "Fallout 4" in s3_.get("untested", "") and "Mod Organizer 2.6.0" in s3_["untested"])
        e,t = call("list_mods", {"separator":"Fixes"}); print(t)
        check("list_mods separator filter", "SSE Engine Fixes" in t and "SKSE" not in t and "- Unused" in t)
        e,t = call("list_plugins"); print(t)
        check("list_plugins", "[M]" in t and "EngineFixes.esp <- SSE Engine Fixes" in t)
        e,t = call("get_mod", {"name":"sse engine fixes","list_files":True})
        m = json.loads(t)
        check("get_mod case-insensitive + plugins", not e and m["plugins"]==["EngineFixes.esp"])
        check("get_mod leaves out files MO2 hides", m["file_count"]==2 and m["hidden_by_mo2"]==2
              and m["hidden_files"]==["Textures.mohidden/", "old.esp.mohidden"] and not any("mohidden" in f for f in m["files"]))
        check("get_mod links the mod on Modmapper (Nexus id 42)", m.get("modmapper")=="https://modmapper.com/?game=skyrimspecialedition&mod=42")
        Mod.gameName = lambda s_: "Fallout4"; Game.gameShortName = lambda s_: "SkyrimSE"
        try:
            e,t = call("get_mod", {"name":"sse engine fixes"}); check("get_mod: no Modmapper link for a mod of another game", "modmapper" not in json.loads(t))
        finally:
            del Mod.gameName, Game.gameShortName
        nid0_ = Mod.nexusId; Mod.nexusId = lambda s_: 0
        try:
            e,t = call("get_mod", {"name":"sse engine fixes"}); check("get_mod: no Modmapper link without a Nexus id", "modmapper" not in json.loads(t))
        finally:
            Mod.nexusId = nid0_
        e,t = call("get_mod", {"name":"nope"}); check("get_mod unknown -> isError", e)
        e,t = call("get_mod_conflicts", {"name":"SSE Engine Fixes"}); c=json.loads(t)
        check("conflicts: Engine Fixes overrides SKSE", not e and c["overrides"][0]["mod"]=="SKSE" and c["overrides"][0]["examples"]==["engine.ini"])
        check("conflicts: a file whose two copies are byte for byte the same is counted as identical (both engine.ini are empty)",
              not e and c["overrides"][0].get("identical")==1 and "identical" in c["note"])
        for n_, body_ in (("SKSE", "a"), ("SSE Engine Fixes", "bb")):
            open(os.path.join(org.ml.mods[n_].absolutePath(), "diff.ini"), "w").write(body_)
        e,t = call("get_mod_conflicts", {"name":"SSE Engine Fixes"}); c=json.loads(t)
        check("conflicts: a file whose copies differ is not identical",
              not e and c["overrides"][0]["files"]==2 and c["overrides"][0].get("identical")==1)
        for n_ in ("SKSE", "SSE Engine Fixes"):
            os.remove(os.path.join(org.ml.mods[n_].absolutePath(), "diff.ini"))
        e,t = call("get_mod_conflicts", {"name":"SKSE"}); c=json.loads(t)
        check("conflicts: SKSE overridden by Engine Fixes, 1 unique file", c["overridden_by"][0]["mod"]=="SSE Engine Fixes" and c["files_without_conflict"]==1)
        e,t = call("get_mod_conflicts", {"name":"Unused"}); check("conflicts of disabled mod refused", e and "disabled" in t)
        e,t = call("read_log", {"lines":3}); check("read_log tail", not e and t.splitlines()[-1]=="[W] plugin warning here" and "last 3 of 11" in t)
        e,t = call("read_log", {"contains":"warning"}); check("read_log filter", "last 1 of 1" in t)
        e,t = call("read_log", {"log":"usvfs"}); check("read_log no usvfs -> isError", e)
        before=org.refreshed
        e,t = call("refresh"); check("refresh waits for completion", not e and t=="MO2 refreshed." and org.refreshed==before+1)
        e,t = call("create_separator", {"name":"Testing Area","after":"Address Library"}); r=json.loads(t)
        check("create separator placed after mod", not e and org.ml.order[3]=="Testing Area_separator" and org.ml.mods["Testing Area_separator"].isSeparator())
        e,t = call("create_separator", {"name":"Testing Area"}); check("duplicate separator refused", e and "already exists" in t)
        e,t = call("create_separator", {"name":"bad/name"}); check("bad separator name refused", e and "Invalid name" in t)
        res_ = [call("create_separator", {"name": n_}) for n_ in ("CON", "nul", "Com1", "LPT9.txt")]
        from mo2_mcp import tools_change as TCN_
        check("names Windows keeps for devices (CON, NUL, COM1, LPT9, also with an extension) are refused; a name that only starts like one is fine",
              all(e_ and "Windows" in t_ for e_, t_ in res_) and TCN_._check_name("Console Tweaks") == "Console Tweaks"
              and TCN_._check_name("COM10") == "COM10")
        e,t = call("rename_mod", {"name":"Testing Area","new_name":"Test Zone"}); r=json.loads(t)
        check("rename separator keeps suffix", not e and r["new"]=="Test Zone_separator" and org.ml.order[3]=="Test Zone_separator")
        e,t = call("rename_mod", {"name":"Unused","new_name":"SKSE"}); check("rename onto existing name refused", e and "already exists" in t)
        e,t = call("set_mod_priority", {"name":"Test Zone","priority":6}); check("move separator to end", org.ml.order[-1]=="Test Zone_separator")
        # -- profiles --
        e,t = call("list_profiles"); r=json.loads(t)
        check("list_profiles", not e and r["active"]=="Step" and [x["name"] for x in r["profiles"]]==["Mod Dev","Step"])
        e,t = call("switch_profile", {"name":"Mod Dev"}); check("switch before MO2's window is up refused", e and "not ready" in t)
        plug._invoker.invoke(lambda: status_ui_tests(), 30)
        import mo2_mcp.statusui as SU_
        real_ = SU_.StatusUi
        def broken_(*a, **k): raise RuntimeError("no window today")
        SU_.StatusUi = broken_
        try:
            plug._invoker.invoke(lambda: plug._on_ui(win))
        finally:
            SU_.StatusUi = real_
        e,t = call("get_status")
        check("a failing status light never stops the plugin", plug._main_window is win and not e)
        def show_confirm_():
            from PyQt6.QtWidgets import QDialog as QD_
            d = QD_(); d.setWindowTitle(P.CONFIRM_TITLE); d.setModal(True); d.show(); return d
        cq_ = plug._invoker.invoke(show_confirm_)
        try:
            wq_ = plug._invoker.invoke(plug._waits)
        finally:
            plug._invoker.invoke(lambda: (cq_.close(), cq_.deleteLater()))
        check("status light: amber 'install question' while MO2 asks the user to confirm an install",
              wq_ == ("install question", ""))
        def show_question_():
            from PyQt6.QtWidgets import QDialog as QD_
            d = QD_(); d.setWindowTitle("Moth Priest – start a program?"); d.setModal(True); d.show(); return d
        cq2_ = plug._invoker.invoke(show_question_)
        try:
            wq2_ = plug._invoker.invoke(plug._waits)
        finally:
            plug._invoker.invoke(lambda: (cq2_.close(), cq2_.deleteLater()))
        check("status light: amber too while one of the plugin's other questions is open (a download, an upload, a program)",
              wq2_ == ("your answer in MO2", ""))
        from PyQt6.QtWidgets import QApplication as QApp_, QLabel as QL_
        from PyQt6.QtCore import Qt as Qtq_
        from PyQt6.QtTest import QTest as QT_
        from mo2_mcp import questionui as QU_
        find_q_ = lambda: [w for w in QApp_.topLevelWidgets() if isinstance(w, QU_.QuestionDialog) and w.isVisible()]
        raw_ = "<b>bold</b> <a href='x'>link</a>"
        ask_ = lambda again="Don't ask again for this": P.Ask("Moth Priest – test?", "Start X?", "The AI asks to start X.",
                                                             [("Program", "X"), ("File", raw_)], "A note.", again=again)
        def look_(w):
            ls_ = {l.objectName(): l for l in w.findChildren(QL_)}
            plain_ = lambda n_: ls_[n_].text().replace("\u200b", "") if n_ in ls_ else ""
            return {"title": w.windowTitle(), "headline": plain_("mothHeadline"), "intro": plain_("mothIntro"), "note": plain_("mothNote"),
                    "rows": [(plain_(f"mothRowName{i_}"), plain_(f"mothRowValue{i_}")) for i_ in range(len([n_ for n_ in ls_ if n_.startswith("mothRowName")]))],
                    "formats": {l.textFormat() for n_, l in ls_.items() if n_ != "mothPicture"}, "bold": ls_["mothHeadline"].font().bold(),
                    "no_default": w.no.isDefault() and not w.yes.isDefault() and not w.yes.autoDefault(),
                    "again": w.again.text() if w.again is not None else None,
                    "picture": "mothPicture" in ls_ and not ls_["mothPicture"].pixmap().isNull() and not w.windowIcon().isNull()}
        def answer_box_(label, again="Don't ask again for this"):
            def press():
                for w in find_q_():
                    seen_box_.append(look_(w))
                    if label == "close": w.reject()
                    elif label == "enter": QT_.keyClick(w, Qtq_.Key.Key_Return)
                    elif label == "again": w.again.setChecked(True); w.yes.click()
                    elif label == "ticked, then no": w.again.setChecked(True); w.no.click()
                    else: {"Yes": w.yes, "No": w.no}[label].click()
            QTimer.singleShot(50, press)
            return P.McpPlugin._question(plug, ask_(again))
        seen_box_ = []
        ans_ = [plug._invoker.invoke(lambda l=l: answer_box_(l), 20) for l in ("Yes", "again", "No", "close", "enter", "ticked, then no")]
        check("the question window: Yes, Yes with 'don't ask again' ticked, and No give yes, again and no; closing the window, pressing Enter, and No with the box ticked are all a no",
              ans_ == ["yes", "again", "no", "no", "no", "no"] and len(seen_box_) == 6 and seen_box_[0]["no_default"])
        check("the question window: the moth, a bold headline that says what is asked, one line of who asks, the details as a list, a closing note, and a tick box instead of a third button",
              seen_box_[0]["title"] == "Moth Priest – test?" and seen_box_[0]["headline"] == "Start X?" and seen_box_[0]["bold"]
              and seen_box_[0]["intro"] == "The AI asks to start X." and seen_box_[0]["rows"] == [("Program", "X"), ("File", raw_)]
              and seen_box_[0]["note"] == "A note." and seen_box_[0]["again"] == "Don't ask again for this" and seen_box_[0]["picture"])
        plug._invoker.invoke(lambda: answer_box_("close", ""), 20)
        check("the question window: a question that must be asked every time has no 'don't ask again' box", seen_box_[-1]["again"] is None)
        check("the question window: every text in it is plain text, never rendered as rich text", seen_box_[0]["formats"] == {Qtq_.TextFormat.PlainText})
        long_ = "C:\\Users\\someone\\" + "x" * 130
        check("the question window: a long path or a long word gets invisible break points, so it wraps instead of making the window as wide as the screen; nothing visible is added",
              QU_.soft_breaks(long_).replace("\u200b", "") == long_ and QU_.soft_breaks(long_).count("\u200b") >= 5
              and max(len(part_) for part_ in QU_.soft_breaks(long_).split("\u200b")) <= QU_.RUN and QU_.soft_breaks("a b c") == "a b c")
        check("a question as plain text: the headline, the intro, each detail as 'name: value', the note",
              ask_().text == "Start X?\nThe AI asks to start X.\n\nProgram: X\nFile: " + raw_ + "\n\nA note.")
        q0_, w0_ = plug._question, P.QUESTION_WAIT
        remembered_ = []
        try:
            plug._question = P.McpPlugin._question.__get__(plug); P.QUESTION_WAIT = 0.5
            try:
                plug._put_question(P.Ask("Moth Priest – slow?", "Nobody answers?", again="again", remember=lambda: remembered_.append(1))); late_ = ""
            except P.ToolError as ex_:
                late_ = str(ex_)
            time.sleep(0.5)
            open_ = plug._invoker.invoke(lambda: [w.windowTitle() for w in find_q_()], 20)
        finally:
            plug._question, P.QUESTION_WAIT = q0_, w0_
        check("a question nobody answers in time fails the call, closes its window, remembers nothing, and leaves MO2 free again",
              "no answer" in late_ and "Nothing was done" in late_ and open_ == [] and remembered_ == [])
        from mo2_mcp import mcp as M_
        check("text from the AI shown in a question: control characters and line breaks become visible marks, long text is cut with a count",
              M_.shown("a\nb\tc\u202ed") == "a⏎b␣c�d" and len(M_.shown("x" * 1000)) < 260 and "800 more" in M_.shown("x" * 1000)
              and M_.shown("plain text") == "plain text")
        plug._invoker.invoke(lambda: plug._on_ui(win))
        check("plugin: the status light is built, nothing waits when idle",
              plug._status is not None and plug._status.light is None and plug._invoker.invoke(plug._waits) == ("", ""))
        e,t = call("switch_profile", {"name":"Nope"}); check("unknown profile refused", e and "Profiles: Mod Dev, Step" in t)
        e,t = call("switch_profile", {"name":"<Manage...>"}); check("<Manage...> is never picked", e and not org.manage_opened)
        e,t = call("switch_profile", {"name":"step"}); check("already active profile is a no-op", not e and "already active" in t)
        box.setEnabled(False)
        e,t = call("switch_profile", {"name":"Mod Dev"}); check("locked profile box refused", e and "locked" in t and org.profile_name=="Step")
        box.setEnabled(True)
        before=org.refreshed
        e,t = call("switch_profile", {"name":"mod dev"}); r=json.loads(t)
        check("switch profile (case-insensitive) and wait for refresh",
              not e and r=={"previous":"Step","profile":"Mod Dev","refreshed":True} and org.refreshed>=before+2 and not org.manage_opened)
        e,t = call("switch_profile", {"name":"Step"}); check("switch back", not e and org.profile_name=="Step")
        # -- notifications --
        e,t = call("list_notifications"); check("no notifications when MO2's button is off", not e and json.loads(t)=={"count":0,"notifications":[]} and problems_seen["opened"]==0)
        notif.setEnabled(True)
        e,t = call("list_notifications"); r=json.loads(t)
        check("notifications read from MO2's window, which is closed again",
              not e and r["count"]==2 and r["notifications"][0]=={"problem":"Files in Overwrite","details":"There are 3 files in Overwrite.","guided_fix_in_mo2":False}
              and r["notifications"][1]["guided_fix_in_mo2"] and problems_seen["opened"]==1 and not problems_seen["left_open"])
        # -- create_mod_from_overwrite --
        ow = org.overwritePath()
        e,t = call("create_mod_from_overwrite", {"name":"LOD Output"}); check("empty Overwrite refused", e and "empty" in t)
        def put(rel, text="x"):
            path = os.path.join(ow, *rel.split("/")); os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f: f.write(text)
        for rel in ("meshes/lod/a.nif", "textures/lod/b.dds", "DynDOLOD.esp", "SKSE/Plugins/x.ini"): put(rel)
        e,t = call("create_mod_from_overwrite", {"name":"LOD Output","dry_run":True}); r=json.loads(t)
        check("dry run lists 4 files and moves nothing", not e and r["dry_run"] and r["file_count"]==4
              and os.path.exists(os.path.join(ow,"DynDOLOD.esp")) and "LOD Output" not in org.ml.order)
        e,t = call("create_mod_from_overwrite", {"name":"TexGen Output","only":["Textures"],"after":"Address Library"}); r=json.loads(t)
        tex = os.path.join(org.modsPath(),"TexGen Output","textures","lod","b.dds")
        check("only= moves one folder into a new, enabled, placed mod",
              not e and r["moved"]==1 and os.path.isfile(tex) and not os.path.exists(os.path.join(ow,"textures"))
              and r["enabled"] and org.ml.order.index("TexGen Output")==org.ml.order.index("Address Library")+1)
        e,t = call("create_mod_from_overwrite", {"name":"X","only":["nope"]}); check("unknown only= entry refused", e and "Not in Overwrite" in t and "meshes" in t)
        e,t = call("create_mod_from_overwrite", {"name":"SKSE"}); check("new mod over existing name refused", e and "already exists" in t)
        e,t = call("create_mod_from_overwrite", {"name":"Extenders","into_existing":True}); check("moving into a separator refused", e and "cannot receive" in t)
        put("engine.ini", "new")
        e,t = call("create_mod_from_overwrite", {"name":"SKSE","into_existing":True,"only":["engine.ini"]})
        check("clash in existing mod refused, file kept", e and "already exist" in t and os.path.exists(os.path.join(ow,"engine.ini")))
        was_active = "SKSE" in org.ml.active
        asked_q.clear(); answer_q["next"] = "no"
        e,t = call("create_mod_from_overwrite", {"name":"SKSE","into_existing":True,"replace_files":True})
        with open(os.path.join(org.modsPath(),"SKSE","engine.ini")) as f: kept_text = f.read()
        e2,t2 = call("create_mod_from_overwrite", {"name":"SKSE","into_existing":True,"replace_files":True,"dry_run":True})
        check("create_mod_from_overwrite: replace_files is asked about in MO2, naming the mod and saying the old files are lost; "
              "a No moves and replaces nothing; a dry run asks nothing",
              e and "said no in MO2" in t and kept_text != "new" and os.path.exists(os.path.join(ow,"engine.ini")) and len(asked_q) == 1
              and "SKSE" in asked_q[0][1] and "lost" in asked_q[0][1] and asked_q[0][2] == "" and not e2
              and "1 file" in asked_q[0][1] and "engine.ini" in asked_q[0][1])
        answer_q["next"] = "yes"
        e,t = call("create_mod_from_overwrite", {"name":"SKSE","into_existing":True,"replace_files":True}); r=json.loads(t)
        with open(os.path.join(org.modsPath(),"SKSE","engine.ini")) as f: replaced_text = f.read()
        check("into_existing moves the rest and replaces with replace_files",
              not e and r["moved"]==4 and r["replaced"]==1 and replaced_text=="new" and os.listdir(ow)==[]
              and os.path.isfile(os.path.join(org.modsPath(),"SKSE","meshes","lod","a.nif"))
              and ("SKSE" in org.ml.active)==was_active and "enabled" not in r)
        rw0_ = plug._tools._refresh_and_wait
        plug._tools._refresh_and_wait = lambda *a_, **k_: False  # MO2 still busy refreshing
        try:
            put("late1.ini"); e,t = call("create_mod_from_overwrite", {"name":"SKSE","into_existing":True}); r1_ = json.loads(t) if not e else {}
            put("late2.ini"); e2,t2 = call("create_mod_from_overwrite", {"name":"Late Output","after":"Address Library"}); r2_ = json.loads(t2) if not e2 else {}
            put("late3.ini"); e3,t3 = call("create_mod_from_overwrite", {"name":"Late Off","enable":False}); r3_ = json.loads(t3) if not e3 else {}
        finally:
            plug._tools._refresh_and_wait = rw0_
        check("create_mod_from_overwrite while MO2 is still refreshing names only the steps still owed: none for an "
              "existing mod, placing and enabling for a new placed one, nothing to enable when enable=false",
              not e and "enable" not in r1_.get("note", "") and "place" not in r1_.get("note", "") and "SKSE" in r1_.get("note", "")
              and not e2 and "enable it" in r2_.get("note", "") and "after 'Address Library'" in r2_.get("note", "")
              and not e3 and "enable" not in r3_.get("note", "") and "place" not in r3_.get("note", ""))
        for n_ in ("Late Output", "Late Off"):
            if n_ in org.ml.order: org.ml.order.remove(n_)
            org.ml.mods.pop(n_, None); org.ml.active.discard(n_)
            shutil.rmtree(os.path.join(org.modsPath(), n_), ignore_errors=True)
        for f_ in ("late1.ini",):
            if os.path.exists(os.path.join(org.modsPath(),"SKSE",f_)): os.remove(os.path.join(org.modsPath(),"SKSE",f_))
        e,t = call("file_origins", {"path":"Data/engine.ini"}); check("file_origins", json.loads(t)["winner"]=="SSE Engine Fixes")
        e,t = call("list_executables"); check("list_executables", [x["title"] for x in json.loads(t)]==["SSEEdit","LOOT"])
        bkroot_ = os.path.join(org.profilePath(), "mo2mcp_backups")
        os.makedirs(org.profilePath(), exist_ok=True)
        with open(os.path.join(org.profilePath(), "modlist.txt"), "w") as f: f.write("+SKSE\n-Unused\n")
        with open(os.path.join(org.profilePath(), "plugins.txt"), "w") as f: f.write("*Big.esp\n")
        if os.path.isdir(bkroot_): os.rename(bkroot_, bkroot_ + ".aside")
        with open(bkroot_, "w") as f: f.write("in the way")
        e,t = call("set_mods_enabled", {"names":["Unused"],"enabled":True})
        check("a backup that can't be written refuses the change and leaves the mod alone",
              e and "nothing was changed" in t and "Unused" not in org.ml.active)
        os.remove(bkroot_)
        if os.path.isdir(bkroot_ + ".aside"): os.rename(bkroot_ + ".aside", bkroot_)
        nb0_ = len(os.listdir(bkroot_)) if os.path.isdir(bkroot_) else 0
        e,t = call("set_mods_enabled", {"names":["Unused"],"enabled":True}); r_ = json.loads(t)
        bkname_ = r_.get("_backup", "")
        check("enable mod", r_.get("Unused") is True and set(r_) == {"Unused", "_backup"})
        check("set_mods_enabled backs up the profile first and names the backup",
              bkname_.endswith(" set_mods_enabled") and {"modlist.txt", "plugins.txt", "backup.json"}
              <= set(os.listdir(os.path.join(bkroot_, bkname_))))
        e,t = call("set_mods_enabled", {"names":["Unused"],"enabled":True}); rep_ = json.loads(t)
        check("an unchanged profile makes no second backup", rep_.get("_backup") == bkname_
              and len(os.listdir(bkroot_)) == nb0_ + 1)
        check("retry protection: the same change call after the first has finished runs normally", "repeat" not in rep_)
        e,t = call("backups"); r_ = json.loads(t) if not e else {}
        check("backups lists the backup", not e and r_["count"] == nb0_ + 1 and r_["backups"][0]["name"] == bkname_
              and r_["backups"][0]["tool"] == "set_mods_enabled" and r_["folder"] == bkroot_)
        with open(os.path.join(org.profilePath(), "modlist.txt"), "w") as f: f.write("+SKSE\n+Unused\n")
        e,t = call("backups", {"compare": bkname_[:-3]}); cmpe_ = e
        e,t = call("backups", {"compare": bkname_}); r_ = json.loads(t) if not e else {}
        check("backups compare: a change since the backup; a unique start of the name works too",
              not e and not cmpe_ and r_["backup"] == bkname_ and r_["changes"] == {"mods": {"enabled": ["Unused"]}})
        e,t = call("backups", {"compare": "no such backup"})
        check("backups compare: an unknown name is an error naming the candidates", e and bkname_ in t)
        from PyQt6.QtWidgets import QDialog
        def show_modal_(title):
            d = QDialog(); d.setWindowTitle(title); d.setModal(True); d.show(); return d
        dlg_ = plug._invoker.invoke(lambda: show_modal_("Test window"))
        nbk0_ = len(os.listdir(bkroot_)); was_ = "Unused" in org.ml.active
        try:
            e,td_ = call("set_mods_enabled", {"names":["Unused"],"enabled": not was_})
            la_ = plug._activity.recent()[-1]
            check("activity: a refusal is recorded as failed", la_.ok is False and "A window is open" in la_.result)
            check("a change is refused while a modal MO2 window is open, naming it; nothing changed, no backup",
                  e and "Test window" in td_ and "Nothing was changed" in td_ and ("Unused" in org.ml.active) == was_
                  and len(os.listdir(bkroot_)) == nbk0_)
            e,t = call("get_status")
            check("a reading tool still answers while a modal window is open", not e and "profile" in json.loads(t))
            e,tdl_ = call("download_mod", {"mod_id": 199063, "file_id": 1, "wait_seconds": 1})
            e2,tlo_ = call("loot_sort", {"dry_run": True})
            check("worker-thread change tools are refused too (download_mod, loot_sort)",
                  e and "Test window" in tdl_ and e2 and "Test window" in tlo_)
        finally:
            plug._invoker.invoke(lambda: (dlg_.close(), dlg_.deleteLater()))
        hidden_ = plug._invoker.invoke(lambda: (lambda d: (d.hide(), d)[1])(show_modal_("Hidden window")))
        e,t = call("set_mods_enabled", {"names":["Unused"],"enabled": was_})
        check("after the window is closed (and with a shown-then-hidden modal dialog alive) the change works",
              not e and json.loads(t).get("Unused") == was_)
        plug._invoker.invoke(lambda: hidden_.deleteLater())
        from mo2_mcp import dialogs as dlgm_
        real_open_ = dlgm_.open_dialog; real_budget_ = P.DIALOG_CHECK_TIMEOUT
        P.DIALOG_CHECK_TIMEOUT = 1
        dlgm_.open_dialog = lambda: (time.sleep(2), "")[1]
        nbk1_ = len(os.listdir(bkroot_))
        try:
            e,tb_ = call("set_mods_enabled", {"names":["Unused"],"enabled": not was_})
        finally:
            dlgm_.open_dialog = real_open_; P.DIALOG_CHECK_TIMEOUT = real_budget_
        time.sleep(1.5)
        check("a busy MO2 gives a clear refusal saying nothing was changed, no backup",
              e and "busy" in tb_ and "Nothing was changed" in tb_ and "TimeoutError" not in tb_
              and ("Unused" in org.ml.active) == was_ and len(os.listdir(bkroot_)) == nbk1_)
        from mo2_mcp import fomod as fm_
        from fixtures import make_fomod_dialog
        FPAGES_ = [
            {"title": "Main", "groups": [
                {"name": "Version", "kind": "one", "options": [("Option A", "The first one.", True), ("Option B", "x" * 400, True)]},
                {"name": "Extras", "kind": "any", "options": [("Same", "extra one", True), ("Locked", "can't", False)]},
                {"name": "Core", "kind": "all", "options": [("Core files", "always", True)]}]},
            {"title": "skip:Hidden", "groups": [{"name": "H", "kind": "any", "options": [("Hidden opt", "", True)]}]},
            {"title": "Patches", "groups": [
                {"name": "Group 1", "kind": "one_or_none", "options": [("Same", "patch one", True)]},
                {"name": "Group 2", "kind": "any", "options": [("Same", "patch two", True)]}]}]
        def fstart_():
            d = make_fomod_dialog(FPAGES_); d.setModal(True); d.show(); return d
        fd_ = plug._invoker.invoke(fstart_)
        try:
            inv_ = plug._invoker.invoke
            d1_ = inv_(lambda: fm_.describe(fm_.find()))
            g1_ = d1_["groups"]
            check("fomod.describe: page, groups, kinds, options, Next disabled with its reason, no Back",
                  d1_["mod_name"] == "Test Mod" and d1_["page"] == {"number": 1, "title": "Main"}
                  and [(g["name"], g["kind"]) for g in g1_] == [("Version", "pick one"), ("Extras", "pick any"), ("Core", "all required")]
                  and [o["name"] for o in g1_[0]["options"]] == ["Option A", "Option B"] and len(g1_[0]["options"][1]["description"]) <= 300
                  and g1_[1]["options"][1]["enabled"] is False and g1_[2]["options"][0]["checked"] is True
                  and d1_["next"] == "Disabled" and "Version" in d1_["next_blocked_by"] and d1_["can_back"] is False)
            def ferr_(sel=(), unsel=(), act=""):
                try:
                    inv_(lambda: fm_.apply(fm_.find(), list(sel), list(unsel), act)); return ""
                except ValueError as e:
                    return str(e)
            check("fomod.apply: next while disabled is refused with the reason", "Version" in ferr_(act="next"))
            e_unk_ = ferr_(sel=["Nope"])
            check("fomod.apply: an unknown name lists the options and clicks nothing",
                  "Option A" in e_unk_ and "Nope" in e_unk_ and not any(o["checked"] for o in inv_(lambda: fm_.describe(fm_.find()))["groups"][0]["options"]))
            check("fomod.apply: a disabled option is refused", "Locked" in ferr_(sel=["Locked"]))
            check("fomod.apply: unselecting a radio option is refused", ferr_(unsel=["Option A"]) != "")
            check("fomod.apply: an unknown action is refused", ferr_(act="jump") != "")
            ferr_(sel=["Option A"]); ferr_(sel=["option b", "Same"])
            d2_ = inv_(lambda: fm_.describe(fm_.find()))
            check("fomod.apply: select is case-insensitive; a pick-one group keeps only the new option",
                  [o["checked"] for o in d2_["groups"][0]["options"]] == [False, True] and d2_["groups"][1]["options"][0]["checked"]
                  and d2_["next"] == "Next")
            ferr_(unsel=["Same"])
            check("fomod.apply: unselect unticks a checkbox", not inv_(lambda: fm_.describe(fm_.find()))["groups"][1]["options"][0]["checked"])
            check("fomod.apply: install before the last page is refused", ferr_(act="install") != "")
            ferr_(act="next")
            d3_ = inv_(lambda: fm_.describe(fm_.find()))
            check("fomod: next skips a conditional page; the page after it is shown, with None and Back",
                  d3_["page"]["title"] == "Patches" and d3_["can_back"] is True and d3_["next"] == "Install"
                  and [o["name"] for o in d3_["groups"][0]["options"]] == ["Same", "None"])
            e_amb_ = ferr_(sel=["Same"])
            check("fomod.apply: a name in two groups needs Group/Option", "Group 1" in e_amb_ and "Group 2" in e_amb_)
            check("fomod.apply: next on the last page is refused (use install)", ferr_(act="next") != "")
            check("fomod.apply: Group/Option picks the right one", ferr_(sel=["Group 2/Same"]) == ""
                  and inv_(lambda: fm_.describe(fm_.find()))["groups"][1]["options"][0]["checked"])
            ferr_(act="install")
            check("fomod.apply: install on the last page accepts the dialog",
                  inv_(lambda: fd_.result()) == 1 and inv_(lambda: fm_.find()) is None
                  and fd_.chosen == ["Option B", "Core files", "Same"])
        finally:
            plug._invoker.invoke(lambda: (fd_.close(), fd_.deleteLater()))
        def fopen_(pages_):
            return plug._invoker.invoke(lambda: (lambda d: (d.setModal(True), d.show(), d)[2])(make_fomod_dialog(pages_)))
        def fclose_(d_):
            plug._invoker.invoke(lambda: (d_.close(), d_.deleteLater()))
        def ferr2_(sel=(), unsel=(), act=""):
            try:
                plug._invoker.invoke(lambda: fm_.apply(fm_.find(), list(sel), list(unsel), act)); return ""
            except ValueError as e:
                return str(e)
        sd_ = fopen_([])
        try:
            ds_ = plug._invoker.invoke(lambda: fm_.describe(fm_.find()))
            check("fomod: a FOMOD with no options (small install) is described as such, ready to install",
                  ds_.get("small_install") is True and ds_["groups"] == [] and ds_["next"] == "Install")
            check("fomod: on a small install, next is refused (it would install) and install works",
                  ferr2_(act="next") != "" and ferr2_(act="install") == "" and plug._invoker.invoke(lambda: sd_.result()) == 1)
        finally:
            fclose_(sd_)
        nd_ = fopen_([{"title": "Main", "groups": [
            {"name": "Textures", "kind": "one", "options": [("1K/2K", "", True), ("4K", "", True)]},
            {"name": "CBBE/3BA patches", "kind": "any", "options": [("Patch", "", True)]},
            {"name": "Extras", "kind": "any", "options": [("Bells & Whistles", "", True)]}]}])
        try:
            dn_ = plug._invoker.invoke(lambda: fm_.describe(fm_.find()))
            check("fomod: option names keep their '&' as written", "Bells & Whistles" in [o["name"] for o in dn_["groups"][2]["options"]])
            check("fomod: names with '/' match whole, or as Group/Option with a '/' in the group",
                  ferr2_(sel=["1K/2K"]) == "" and ferr2_(sel=["CBBE/3BA patches/Patch"]) == "" and ferr2_(sel=["Bells & Whistles"]) == "")
            check("fomod: two options of the same pick-one group in one call are refused", "Textures" in ferr2_(sel=["1K/2K", "4K"]))
        finally:
            fclose_(nd_)
        from PyQt6.QtCore import QTranslator, QCoreApplication as QCA_
        class SvTr_(QTranslator):
            def translate(self, ctx, src, dis=None, n=-1):
                return {"Install": "Installera", "Next": "Nästa", "Disabled": "Avaktiverad"}.get(src, "") if ctx == "FomodInstallerDialog" else ""
        trn_ = SvTr_(); plug._invoker.invoke(lambda: QCA_.installTranslator(trn_))
        td2_ = fopen_([{"title": "Only", "groups": [{"name": "G", "kind": "any", "options": [("X", "", True)]}]}])
        try:
            dt_ = plug._invoker.invoke(lambda: fm_.describe(fm_.find()))
            check("fomod: a translated MO2 (Install = Installera) is still read as the last page",
                  dt_["next"] == "Install" and ferr2_(act="next") != "" and ferr2_(act="install") == "")
        finally:
            fclose_(td2_); plug._invoker.invoke(lambda: QCA_.removeTranslator(trn_))
        from mo2_mcp import lol as lolm_
        from fixtures import FakeLol
        fk_ = FakeLol(); api0_ = lolm_.API; lolm_.API = fk_.url
        logged_ = []
        class LH_(logging.Handler):
            def emit(self, rec): logged_.append(rec.getMessage())
        lh_ = LH_(); logging.getLogger().addHandler(lh_)
        try:
            org.lol_token = "TOKEN-XYZ-987"
            fk_.reply = {"data": {"slug": "step-test", "private": True, "expires": None, "files": [{"clean_name": "modlist.txt"}]}}
            asked_q.clear(); answer_q["next"] = "no"
            e,t = call("share_load_order", {"name": "Step test", "private": False, "expires": "3h"})
            check("share_load_order asks in MO2 before anything leaves the PC: the website, the profile, the list's name, public or private, "
                  "the files, how long it stays; a No uploads nothing, and the question can't be switched off or remembered",
                  e and "said no in MO2" in t and fk_.requests == [] and len(asked_q) == 1 and "loadorderlibrary.com" in asked_q[0][1]
                  and "Step test" in asked_q[0][1] and "public" in asked_q[0][1] and org.profileName() in asked_q[0][1]
                  and "INI" in asked_q[0][1] and "3 hours" in asked_q[0][1] and asked_q[0][2] == "" and "TOKEN" not in asked_q[0][1])
            e,t = call("share_load_order", {"name": "Step test\nWho can see it: only people with the link (private)", "private": False,
                                            "description": "see http://x.example", "backup": ""})
            ut_ = asked_q[-1][1]
            check("share_load_order: text from the AI can't fake a line of the question (a line break in the name), and the description that gets "
                  "published and the backup that gets sent are shown too",
                  e and "\nWho can see it: only people with the link (private)" not in ut_ and "everyone (public)" in ut_
                  and "see http://x.example" in ut_ and "Backup:" in ut_ and fk_.requests == [])
            org.lol_token = ""; n9_ = len(asked_q)
            e,t = call("share_load_order", {"expires": "perm"}); e2,t2 = call("share_load_order", {"update": "step-test"})
            org.lol_token = "TOKEN-XYZ-987"
            check("share_load_order: a call that is refused anyway (anonymous and permanent, an update without a token) asks the user nothing",
                  e and e2 and len(asked_q) == n9_)
            from PyQt6.QtWidgets import QDialog as QDs_
            ws_ = plug._invoker.invoke(lambda: (lambda d: (d.setWindowTitle("Other window"), d.setModal(True), d.show(), d)[3])(QDs_()))
            e,t = call("share_load_order", {"name": "Step test"})
            plug._invoker.invoke(lambda: (ws_.close(), ws_.deleteLater()))
            check("share_load_order: while another window is open in MO2 the question is not asked and nothing is uploaded; the error names the window",
                  e and "Other window" in t and len(asked_q) == n9_ and fk_.requests == [])
            answer_q["next"] = "yes"
            e,t = call("share_load_order", {"name": "Step test"}); r_ = json.loads(t) if not e else {}
            check("share_load_order creates a list from a fresh (or reused) backup",
                  not e and r_["slug"] == "step-test" and r_["page"] == lolm_.SITE + "step-test" and r_["created"] is True
                  and r_["anonymous"] is False and r_["private"] is True and r_["backup"]
                  and "modlist.txt" in r_["files_sent"] and fk_.requests[-1]["path"] == "/v1/lists"
                  and ("game", None, b"4") in fk_.parts() and ("private", None, b"1") in fk_.parts()
                  and ("expires", None, b"perm") in fk_.parts() and ("name", None, b"Step test") in fk_.parts())
            fk_.status = 200
            e,t = call("share_load_order", {"update": "step-test", "expires": "3h"}); r_ = json.loads(t) if not e else {}
            check("share_load_order update replaces the list with Bearer and _method=PATCH",
                  not e and r_["updated"] is True and fk_.requests[-1]["path"] == "/v1/lists/step-test"
                  and fk_.requests[-1]["headers"].get("Authorization") == "Bearer TOKEN-XYZ-987"
                  and ("_method", None, b"PATCH") in fk_.parts() and ("expires", None, b"3h") in fk_.parts())
            fk_.status = 401; fk_.reply = {"message": "Unauthenticated."}
            e,t401_ = call("share_load_order", {"update": "step-test"})
            check("a refused token gives an error naming lol_token, never the token", e and "Load Order Library token" in t401_ and "TOKEN-XYZ-987" not in t401_)
            fk_.status = 201; fk_.reply = {"data": {"slug": "anon", "private": True, "expires": "x", "files": []}}
            org.lol_token = ""
            e,tu_ = call("share_load_order", {"update": "step-test"})
            check("update without a token is refused, and says where the user can put one", e and "Load Order Library token" in tu_ and "Tools > Moth Priest > Settings" in tu_)
            nreq_ = len(fk_.requests)
            e,t = call("share_load_order", {}); r_ = json.loads(t) if not e else {}
            check("without a token the upload is anonymous and expires in 24h",
                  not e and r_["anonymous"] is True and ("expires", None, b"24h") in fk_.parts()
                  and "Authorization" not in fk_.requests[-1]["headers"] and len(fk_.requests) == nreq_ + 1)
            nreq_ = len(fk_.requests)
            e,tperm_ = call("share_load_order", {"expires": "perm"})
            check("an anonymous permanent list is refused (it could never be deleted), nothing sent",
                  e and "can't be deleted" in tperm_ and len(fk_.requests) == nreq_)
            nreq_ = len(fk_.requests); nbk_ = len(os.listdir(os.path.join(org.profilePath(), "mo2mcp_backups")))
            user0_ = os.environ.get("USERNAME"); os.environ["USERNAME"] = org.profile_name
            try:
                e,tpn_ = call("share_load_order", {})
            finally:
                if user0_ is None: os.environ.pop("USERNAME", None)
                else: os.environ["USERNAME"] = user0_
            check("the list name made from the profile name is checked too; refused before any backup, nothing sent",
                  e and "name" in tpn_ and "Windows username" in tpn_ and len(fk_.requests) == nreq_
                  and len(os.listdir(os.path.join(org.profilePath(), "mo2mcp_backups"))) == nbk_)
            nreq_ = len(fk_.requests)
            e,tpd_ = call("share_load_order", {"name": "My list", "description": "made in C:\\Users\\Tester\\Desktop"})
            check("a personal path in the list's description refuses the upload, nothing sent",
                  e and "description" in tpd_ and "Users" in tpd_ and "Nothing was sent" in tpd_ and len(fk_.requests) == nreq_)
            with open(os.path.join(org.profilePath(), "modlist.txt"), "a") as f: f.write("+Mod from C:\\Users\\Tester\\stuff\n")
            nreq_ = len(fk_.requests)
            e,tp_ = call("share_load_order", {})
            check("a personal path refuses the upload with file and line, nothing sent",
                  e and "modlist.txt line" in tp_ and "Users" in tp_ and len(fk_.requests) == nreq_)
            with open(os.path.join(org.profilePath(), "modlist.txt"), "w") as f: f.write("+SKSE\n+Unused\n")
            Game.gameName = lambda s_: "Fallout 4"
            e,tg_ = call("share_load_order", {})
            Game.gameName = lambda s_: "Skyrim Special Edition"
            check("another game is refused", e and "Skyrim Special Edition" in tg_)
            check("the token is never in an answer or the log",
                  all("TOKEN-XYZ-987" not in x for x in [t401_, tu_, tp_, tg_] + logged_))
        finally:
            logging.getLogger().removeHandler(lh_); lolm_.API = api0_; fk_.close(); org.lol_token = ""
        os.makedirs(os.path.join(org.root, "docs"), exist_ok=True)
        with open(os.path.join(org.root, "docs", "Skyrim.ini"), "w") as f: f.write("[Display]\nfGamma=1.0\n")
        with open(os.path.join(org.profilePath(), "skyrim.ini"), "w") as f: f.write("[Display]\nfGamma=9.9\n")
        Profile.localSettingsEnabled = lambda s_: False
        try:
            e,t = call("set_mods_enabled", {"names":["Unused"],"enabled":False}); docbk_ = json.loads(t).get("_backup", "")
            with open(os.path.join(org.root, "docs", "Skyrim.ini"), "w") as f: f.write("[Display]\nfGamma=1.2\n")
            e,t = call("backups", {"compare": docbk_}); r_ = json.loads(t) if not e else {}
            docini_ = open(os.path.join(bkroot_, docbk_, "Skyrim.ini")).read() if docbk_ else ""
        finally:
            Profile.localSettingsEnabled = lambda s_: True
            os.remove(os.path.join(org.profilePath(), "skyrim.ini"))
        check("without local settings the INIs come from Documents, for the backup and for compare",
              "fGamma=1.0" in docini_ and r_.get("changes", {}).get("ini") == {"Skyrim.ini": {"changed": ["[Display] fGamma: 1.0 -> 1.2"]}})
        call("set_mods_enabled", {"names":["Unused"],"enabled":True})
        e,t = call("set_mod_priority", {"name":"Unused","after":"Extenders"}); check("move after separator", org.ml.order[1]=="Unused")
        e,t = call("set_mod_priority", {"name":"Unused","after":"SSE Engine Fixes"}); check("move after mod (downwards)", org.ml.order.index("Unused")==org.ml.order.index("SSE Engine Fixes")+1)
        e,t = call("file_origins", {"path":"engine.ini"}); before_winner = json.loads(t)["winner"]
        skse_at = org.ml.order.index("SKSE"); refreshes = org.refreshed
        e,t = call("set_mod_priority", {"name":"SKSE","after":"SSE Engine Fixes"}); r = json.loads(t)
        e2,t2 = call("file_origins", {"path":"engine.ini"})
        check("set_mod_priority refreshes, so file winners are right at once (#34)",
              not e and r["refreshed"] is True and org.refreshed == refreshes + 1
              and before_winner == "SSE Engine Fixes" and json.loads(t2)["winner"] == "SKSE")
        e,t = call("set_mod_priority", {"name":"SKSE","priority":skse_at})
        e,t = call("set_plugins_enabled", {"names":["enginefixes.esp"],"enabled":False}); check("disable plugin (with its backup)", {k: v for k, v in json.loads(t).items() if k != "_backup"}=={"EngineFixes.esp":False}
              and "_backup" in json.loads(t))
        txt_ = os.path.join(org.profilePath(), "plugins.txt")
        saved_ = lambda: open(txt_, encoding="cp1252").read().split()
        check("a plugin switched off is saved to plugins.txt, not only changed in MO2's memory", "EngineFixes.esp" in saved_() and "*EngineFixes.esp" not in saved_())
        e,t = call("set_plugins_enabled", {"names":["EngineFixes.esp"],"enabled":True}); check("...and switched on again", not e and "*EngineFixes.esp" in saved_() and "not_saved" not in json.loads(t))
        from mo2_mcp import tools_change as TC_
        wait_ = TC_.SAVE_WAIT; TC_.SAVE_WAIT = 0.3; org.pl.save = None
        e,t = call("set_plugins_enabled", {"names":["EngineFixes.esp"],"enabled":False}); r_ = json.loads(t)
        check("MO2 didn't save it: the answer says which plugin and what to do", not e and r_.get("not_saved") == ["EngineFixes.esp"] and "refresh" in r_.get("note", ""))
        TC_.SAVE_WAIT = wait_; org.pl.save = org.save_plugins
        # -- switching off must not silently leave a plugin without its master --
        states_ = dict(org.pl.st); order_ = list(org.pl.order); active_ = set(org.ml.active)
        org.pl.order.append("Patch.esp"); org.pl.st["Patch.esp"] = mobase.PluginState.ACTIVE; org.pl.mast["Patch.esp"] = ["enginefixes.ESP"]
        call("set_plugins_enabled", {"names":["EngineFixes.esp"],"enabled":True})
        on_ = lambda: org.pl.st["EngineFixes.esp"] == mobase.PluginState.ACTIVE
        e,t = call("set_plugins_enabled", {"names":["EngineFixes.esp"],"enabled":False})
        check("switching a master off is refused, naming who needs it; nothing changed", e and "Patch.esp" in t and "break_masters" in t and on_())
        e,t = call("set_plugins_enabled", {"names":["EngineFixes.esp","Patch.esp"],"enabled":False}); check("master and dependent together is fine", not e and not on_())
        call("set_plugins_enabled", {"names":["EngineFixes.esp","Patch.esp"],"enabled":True})
        e,t = call("set_plugins_enabled", {"names":["EngineFixes.esp"],"enabled":False,"break_masters":True}); check("break_masters switches it off anyway", not e and not on_())
        call("set_plugins_enabled", {"names":["EngineFixes.esp"],"enabled":True})
        org.pl.mast["Patch.esp"] = ["NotThere.esm"]
        e,t = call("set_plugins_enabled", {"names":["EngineFixes.esp"],"enabled":False}); check("a master that was missing already blocks nothing", not e and not on_())
        call("set_plugins_enabled", {"names":["EngineFixes.esp"],"enabled":True}); org.pl.mast["Patch.esp"] = ["enginefixes.ESP"]
        mod_ = "SSE Engine Fixes"; org.ml.active.add(mod_)
        e,t = call("set_mods_enabled", {"names":[mod_],"enabled":False})
        check("switching off the mod that holds a master is refused too", e and "Patch.esp" in t and "EngineFixes.esp" in t and mod_ in org.ml.active)
        other_ = os.path.join(org.ml.mods["SKSE"].absolutePath(), "EngineFixes.esp"); open(other_, "w").close()
        e,t = call("set_mods_enabled", {"names":[mod_],"enabled":False}); check("...unless another enabled mod has the file too", not e and mod_ not in org.ml.active)
        os.remove(other_); org.ml.active.add(mod_)
        real_ = org.getFileOrigins; org.getFileOrigins = lambda p: [mod_, "data"] if p == "EngineFixes.esp" else real_(p)
        e,t = call("set_mods_enabled", {"names":[mod_],"enabled":False}); check("...or the game's Data folder has it too", not e and mod_ not in org.ml.active)
        org.getFileOrigins = real_; org.ml.active.add(mod_)
        e,t = call("set_mods_enabled", {"names":[mod_],"enabled":False,"break_masters":True}); check("break_masters works for mods too", not e and mod_ not in org.ml.active)
        org.pl.st.clear(); org.pl.st.update(states_); org.pl.order[:] = order_; del org.pl.mast["Patch.esp"]; org.ml.active.clear(); org.ml.active.update(active_); org.save_plugins()
        st,r = rpc("tools/call", {"name":"set_mods_enabled","arguments":{"names":"x","enabled":True}})
        check("bad argument type -> isError tool result", r["result"]["isError"] and "must be array" in r["result"]["content"][0]["text"])
        st,r = rpc("tools/call", {"name":"get_mod","arguments":{}})
        check("missing argument -> isError tool result", r["result"]["isError"] and "missing required argument 'name'" in r["result"]["content"][0]["text"])
        st,r = rpc("tools/call", {"name":"get_mod","arguments":{"name":"SKSE","bogus":1}})
        check("unknown argument -> isError tool result", r["result"]["isError"] and "unknown argument 'bogus'" in r["result"]["content"][0]["text"])
        st,r = rpc("tools/call", {"name":"no_such_tool","arguments":{}})
        check("unknown tool stays a protocol error", r.get("error",{}).get("code")==-32602)
        e,t = call("run_executable", {"executable":"notepad"}); check("unknown exe refused", e)
        e,t = call("run_executable", {"executable":"sseedit","args":["-qac"]}); run=json.loads(t)
        check("run SSEEdit by title", not e and org.started==["SSEEdit"] and run["status"]=="running")
        e,t = call("set_mods_enabled", {"names":["Unused"],"enabled":False}); check("writes blocked while running", e and "still running" in t)
        e,t = call("get_status"); check("reads allowed while running", not e)
        e,t = call("wait_for_run", {"run_id":run["run_id"],"timeout_seconds":1}); check("wait timeout keeps running", json.loads(t)["status"]=="running")
        backend.alive=False
        before=org.refreshed
        e,t = call("wait_for_run", {"run_id":run["run_id"],"timeout_seconds":5}); r2=json.loads(t)
        check("wait finished + refresh", r2["status"]=="finished" and r2["exit_code"]==0 and org.refreshed==before+1)
        # -- a program the user started (no run id) holds back changes too --
        open_ = {"names": []}; plug._open_programs.processes = lambda: open_["names"]
        open_["names"] = ["SkyrimSE.exe"]; unused_ = "Unused" in org.ml.active
        e,t = call("set_mods_enabled", {"names":["Unused"],"enabled":not unused_})
        check("a game the user started blocks a change, naming it, without asking to wait_for_run",
              e and "SkyrimSE.exe" in t and "Nothing was changed" in t and "wait_for_run" not in t and ("Unused" in org.ml.active) == unused_)
        e,t = call("get_status"); check("get_status names the open program", not e and json.loads(t)["open_programs"] == ["SkyrimSE.exe"])
        e,t = call("snapshot", {"name":"while-open"}); check("a snapshot still works while the game is open", not e)
        os.remove(json.loads(t)["file"])  # so the snapshot tests below see only their own
        started_before_ = len(org.started)
        e,t = call("run_executable", {"executable":"sseedit"})
        check("nothing else is started while the game is open", e and "SkyrimSE.exe" in t and len(org.started) == started_before_)
        open_["names"] = []
        ask0_ = plug._question
        plug._question = lambda q: (open_.update(names=["SSEEdit64.exe"]), "yes")[1]
        e,t = call("run_executable", {"executable":"sseedit","args":["-x"]})
        check("a program opened while MO2's question waited: the answer does not start a second one",
              e and "SSEEdit64.exe" in t and len(org.started) == started_before_)
        plug._question = ask0_; open_["names"] = []
        for cb_ in org.about_to_run: cb_("H:/Tools/Other/Other.exe")
        open_["names"] = ["Other.exe"]
        e,t = call("set_mods_enabled", {"names":["Unused"],"enabled":False}); check("a program started from MO2's own window blocks too", e and "Other.exe" in t)
        open_["names"] = []
        e,t = call("set_mods_enabled", {"names":["Unused"],"enabled":False}); check("closed again: changes work", not e)
        plug._open_programs.processes = None
        e,t = call("run_executable", {"executable":"LOOT"})
        check("run by exact-case title", not e and org.started==["SSEEdit","LOOT"])
        loot_run_ = json.loads(t)["run_id"]
        from PyQt6.QtWidgets import QDialog as QD_
        wd_ = plug._invoker.invoke(lambda: (lambda d: (d.setWindowTitle("Busy window"), d.setModal(True), d.show(), d)[3])(QD_()))
        before=org.refreshed
        e,t = call("wait_for_run", {"run_id": loot_run_, "timeout_seconds": 5}); rw_ = json.loads(t) if not e else {}
        plug._invoker.invoke(lambda: (wd_.close(), wd_.deleteLater()))
        check("wait_for_run doesn't refresh MO2 while a window is open, and says so",
              not e and rw_.get("refreshed") is False and org.refreshed == before and "Busy window" in rw_.get("note", ""))
        os.makedirs(org.downloadsPath(),exist_ok=True); open(os.path.join(org.downloadsPath(),"a.7z"),"w").close()
        e,t = call("install_mod", {"archive":"a.7z"}); check("install declined in dialog -> isError", e and "declined" in t)
        check("install declined: the AI is told, and in MO2 it counts as the user's choice (light green, not red)",
              plug._activity.light() == ("green", "Moth Priest: idle – you said no to install_mod") and plug._activity.recent()[-1].declined)
        e,t = call("install_mod", {"archive":"missing.7z"}); check("install missing archive", e and "not found" in t)
        from PyQt6.QtWidgets import QDialog as QDq_
        asked_ = []; cf0_ = plug._tools.confirm_install
        plug._tools.confirm_install = lambda a_, n_: (asked_.append(a_), False)[1]
        dq_ = plug._invoker.invoke(lambda: (lambda d: (d.setWindowTitle("Late window"), d.setModal(True), d.show(), d)[3])(QDq_()))
        try:
            plug._tools.install_mod({"archive": "a.7z"}); im_err_ = ""
        except P.ToolError as ex_:
            im_err_ = str(ex_)
        finally:
            plug._tools.confirm_install = cf0_
            plug._invoker.invoke(lambda: (dq_.close(), dq_.deleteLater()))
        check("install_mod checks for an open window right before its question; no question shown",
              "Late window" in im_err_ and "Nothing was changed" in im_err_ and asked_ == [])
        from fixtures import make_fomod_dialog as mkf_
        from mo2_mcp import fomod as fomod_
        def kinds_():
            d = mkf_([{"title": "P", "groups": [
                {"name": "Need", "kind": "atleast", "options": [("A", "", True), ("B", "", True)]},
                {"name": "Free", "kind": "any", "options": [("C", "", True)]}]}])
            before = [(g["name"], g["kind"]) for g in fomod_.describe(d)["groups"]]
            from PyQt6.QtWidgets import QCheckBox as QCb_
            next(b for b in d.findChildren(QCb_) if b.text() == "A").click()
            after = [(g["name"], g["kind"]) for g in fomod_.describe(d)["groups"]]
            d.deleteLater(); return before, after
        def overlap_():
            d = mkf_([{"title": "P", "groups": [
                {"name": "Textures HD", "kind": "atleast", "options": [("A", "", True)]},
                {"name": "Textures", "kind": "any", "options": [("C", "", True)]}]}])
            k_ = [(g["name"], g["kind"]) for g in fomod_.describe(d)["groups"]]; d.deleteLater(); return k_
        ko_ = plug._invoker.invoke(overlap_)
        check("FOMOD: a pick-any group whose name is part of an at-least-one group's name stays pick-any",
              ko_ == [("Textures HD", "pick at least one"), ("Textures", "pick any")])
        tip_ = "This button is disabled because the following group(s) need a selection: Textures HD, Extra"
        check("FOMOD: the Next tooltip's groups are read whole", fomod_._needs_selection(tip_) == ["Textures HD", "Extra"]
              and fomod_._needs_selection("") == [])
        kb_, ka_ = plug._invoker.invoke(kinds_)
        check("FOMOD: an at-least-one group is reported as such before and after ticking; a pick-any group stays pick-any",
              kb_ == [("Need", "pick at least one"), ("Free", "pick any")] and ka_ == kb_)
        for f_ in ("plain.7z", "fomod_a.7z", "fomod_b.7z", "boom.7z"):
            open(os.path.join(org.downloadsPath(), f_), "w").close()
        plug._tools.confirm_install = lambda a_, n_: True
        org.fomod_pages = [
            {"title": "Main", "groups": [{"name": "Version", "kind": "one", "options": [("Option A", "a", True), ("Option B", "b", True)]}]},
            {"title": "Patches", "groups": [{"name": "Patches", "kind": "any", "options": [("USSEP patch", "p", True)]}]}]
        try:
            e,t = call("install_mod", {"archive": "plain.7z", "name": "Plain Mod"}); r_ = json.loads(t) if not e else {}
            check("install_mod without a FOMOD answers as before, with install_id",
                  not e and r_.get("installed") == "Plain Mod" and r_.get("enabled") is False and isinstance(r_.get("install_id"), int))
            e,t = call("install_mod", {"archive": "fomod_a.7z", "name": "Fomod Mod"}); r_ = json.loads(t) if not e else {}
            iid_ = r_.get("install_id")
            check("install_mod comes back at the FOMOD window with page 1",
                  not e and r_.get("status") == "fomod" and r_["fomod"]["page"]["title"] == "Main"
                  and [o["name"] for o in r_["fomod"]["groups"][0]["options"]] == ["Option A", "Option B"])
            wf_ = plug._invoker.invoke(plug._waits)
            check("status light: amber 'FOMOD installer' while the FOMOD window waits",
                  wf_ == ("FOMOD installer", "") and plug._activity.light(*wf_)[0] == "amber")
            from PyQt6.QtWidgets import QProgressDialog
            def show_progress_():
                pd = QProgressDialog("Extracting files", "Cancel", 0, 0); pd.setWindowTitle("Extracting files")
                pd.setModal(True); pd.show(); return pd
            pg_ = plug._invoker.invoke(show_progress_)
            try:
                wp_ = plug._invoker.invoke(plug._waits)
            finally:
                plug._invoker.invoke(lambda: (pg_.close(), pg_.deleteLater()))
            check("status light: blue 'install of …' while MO2 only extracts (nothing waits for the user)",
                  wp_ == ("", "install of fomod_a.7z"))
            e,t = call("set_mods_enabled", {"names": ["Unused"], "enabled": True})
            check("other changes are refused during the install, naming it", e and "install" in t.lower() and "Nothing was changed" in t)
            e,t = call("install_mod", {"archive": "plain.7z", "name": "Second"})
            check("a second install_mod during an install is refused", e and "in progress" in t)
            pt0_ = plug._tools.pump_ticks; time.sleep(0.4); pt1_ = plug._tools.pump_ticks
            check("while an install runs, the lock pump ticks (MO2 holds Python's lock during installMod)", pt1_ > pt0_)
            e,t = call("fomod", {"install_id": iid_}); r_ = json.loads(t) if not e else {}
            check("fomod without arguments reads the page", not e and r_.get("status") == "fomod" and r_["fomod"]["next"] == "Disabled")
            e,t = call("fomod", {"install_id": iid_, "select": ["Option B"], "action": "next"}); r_ = json.loads(t) if not e else {}
            check("fomod select + next shows page 2", not e and r_.get("status") == "fomod" and r_["fomod"]["page"]["title"] == "Patches"
                  and r_["fomod"]["next"] == "Install")
            e,t = call("fomod", {"install_id": iid_, "select": ["Nope"]})
            check("fomod with an unknown option is refused, listing the options", e and "USSEP patch" in t)
            e,t = call("fomod", {"install_id": 999})
            check("fomod with an unknown install_id is refused", e and "Not an install started by the AI" in t)
            e,t = call("fomod", {"install_id": iid_, "select": ["USSEP patch"], "action": "install"}); r_ = json.loads(t) if not e else {}
            check("fomod install finishes the install; MO2 saw exactly the chosen options",
                  not e and r_.get("installed") == "Fomod Mod" and r_.get("install_id") == iid_ and org.fomod_chosen == ["Option B", "USSEP patch"])
            e,t = call("wait_for_install", {"install_id": iid_}); r_ = json.loads(t) if not e else {}
            check("wait_for_install reports the finished install", not e and r_.get("installed") == "Fomod Mod")
            pt2_ = plug._tools.pump_ticks; time.sleep(0.3)
            check("after the install the lock pump has stopped", plug._tools.pump_ticks == pt2_)
            e,t = call("set_mods_enabled", {"names": ["Unused"], "enabled": True})
            check("changes work again after the install", not e)
            e,t = call("install_mod", {"archive": "fomod_b.7z", "name": "Fomod B"}); iid2_ = json.loads(t)["install_id"] if not e else 0
            from PyQt6.QtWidgets import QProgressDialog as QPD_
            pd_ = plug._invoker.invoke(lambda: (lambda d: (d.setWindowTitle("Extracting files"), d.setModal(True), d.show(), d)[3])(QPD_()))
            e,tpd_ = call("fomod", {"install_id": iid2_, "action": "next"})
            check("fomod while MO2's progress window is up says MO2 is still working, not 'answer it'",
                  e and "still working" in tpd_ and "answer" not in tpd_.lower())
            e,t = call("wait_for_install", {"install_id": iid2_, "timeout_seconds": 5}); r_ = json.loads(t) if not e else {}
            check("wait_for_install treats MO2's progress window as still installing, not as a window to answer",
                  not e and r_.get("status") == "installing")
            plug._invoker.invoke(lambda: (pd_.close(), pd_.deleteLater()))
            from PyQt6.QtWidgets import QMessageBox as QMB_
            box_ = plug._invoker.invoke(lambda: (lambda b: (b.setWindowTitle("Install anyway?"), b.setModal(True), b.show(), b)[3])(QMB_()))
            e,tbx_ = call("fomod", {"install_id": iid2_, "action": "next"})
            plug._invoker.invoke(lambda: (box_.close(), box_.deleteLater()))
            check("fomod is refused while another window (here a message box) is on top of the FOMOD window, naming it", e and "Install anyway?" in tbx_)
            e,t = call("fomod", {"install_id": iid2_, "action": "cancel"})
            check("fomod cancel ends the install as cancelled", e and "cancelled or failed" in t)
            e,t = call("wait_for_install", {"install_id": iid2_})
            check("wait_for_install reports the cancelled install", e and "cancelled" in t)
            e,t = call("install_mod", {"archive": "boom.7z"})
            check("installMod raising ends as failed with the error text", e and "archive is broken" in t)
            e,t = call("set_mods_enabled", {"names": ["Unused"], "enabled": True})
            check("after a failed install changes work again", not e)
        finally:
            plug._tools.confirm_install = lambda a_, n_: False
        dl=org.downloadsPath()
        old=os.path.join(dl,"Old copy.7z"); open(old,"w").close()  # an earlier download of the same file
        with open(old+".meta","w") as f: f.write("[General]\nmodID=199063\nfileID=1\n")
        os.utime(old,(1,1))
        e,t = call("download_mod", {"mod_id":199063,"file_id":1,"wait_seconds":10}); d=json.loads(t)
        check("download found by .meta, not by MO2's id", not e and d["status"]=="complete" and d["archive"]=="Mod 199063-1.7z"
              and org.dm.started==[(199063,1)])
        e,t = call("download_mod", {"mod_id":196070,"file_id":3,"wait_seconds":1}); d=json.loads(t)
        check("slow download keeps going", not e and d["status"]=="not finished" and "wait_for_download" in d["note"])
        wres_ = {}
        wt_ = threading.Thread(target=lambda: wres_.update(r=call("wait_for_download", {"download_id": d["download_id"], "timeout_seconds": 2})))
        wt_.start(); time.sleep(0.5); lw_ = plug._activity.light()
        wt_.join()
        check("activity: light blue while a call runs", lw_[0] == "blue" and "working – wait_for_download" in lw_[1]
              and plug._activity.light()[0] != "blue")
        e,t = call("wait_for_download", {"download_id":d["download_id"],"timeout_seconds":1})
        check("wait_for_download still not finished", not e and json.loads(t)["status"]=="not finished")
        e,t = call("wait_for_download", {"download_id":99}); check("wait for unknown download refused", e and "Unknown" in t)
        e,t = call("download_mod", {"mod_id":0,"file_id":5}); check("bad mod id refused", e and "positive" in t)
        # -- the install question says where the archive is and where it came from --
        from mo2_mcp import tools_install as TI_
        install_text_ = lambda a_, n_, d_: TI_.install_ask("T", a_, n_, d_).text
        dl_ = org.downloadsPath(); arc_ = os.path.join(dl_, "Some Mod-123-1-0.7z"); open(arc_, "w").close()
        with open(arc_ + ".meta", "w") as f: f.write("[General]\nmodID=123\nfileID=456\nmodName=Some Mod\nversion=1.0\n")
        other_ = os.path.join(tmp, "elsewhere"); os.makedirs(other_, exist_ok=True); arc2_ = os.path.join(other_, "SkyUI_5_2_SE.7z"); open(arc2_, "w").close()
        it1_ = install_text_(arc_, "Some Mod", dl_); it2_ = install_text_(arc2_, "", dl_)
        it3_ = install_text_(os.path.join(dl_, "sub", "..", "..", "elsewhere", "SkyUI_5_2_SE.7z"), "", dl_)
        check("install question: an archive in MO2's downloads folder is shown with what its .meta says of Nexus, and the name it gets",
              "Some Mod-123-1-0.7z" in it1_ and "in MO2's downloads folder" in it1_ and "mod 123" in it1_ and "file 456" in it1_
              and "Some Mod" in it1_ and 'as "Some Mod"' in it1_)
        check("install question: an archive from anywhere else is shown with its whole folder and a warning, also when the path climbs out with ..",
              "NOT in MO2's downloads folder" in it2_ and other_ in it2_ and "No Nexus information" in it2_
              and "NOT in MO2's downloads folder" in it3_ and other_ in it3_)
        with open(arc2_ + ".meta", "w") as f: f.write("[General]\nmodID=3863\nmodName=SkyUI\n")
        arc3_ = os.path.join(dl_, "Big-9-1.7z"); open(arc3_, "w").close()
        with open(arc3_ + ".meta", "w") as f: f.write("[General]\n" + "junk=" + "x" * 200_000 + "\nmodID=9\n")
        arc4_ = os.path.join(dl_, "Odd-5-1.7z"); open(arc4_, "w").close()
        with open(arc4_ + ".meta", "w") as f: f.write("[General]\nmodID=5\nmodName=Nice\\nNOT a real line\n")
        it4_ = install_text_(arc2_, "", dl_); it5_ = install_text_(arc3_, "", dl_); it6_ = install_text_(arc4_, "evil\nin MO2's downloads folder", dl_)
        check("install question: a .meta beside a file outside the downloads folder is not believed; only the start of a .meta is read; "
              "a mod name from the AI can't fake a line",
              "3863" not in it4_ and "No Nexus information" in it4_ and "mod 9" not in it5_
              and "\nin MO2's downloads folder" not in it6_.split("as ", 1)[1])
        seen_i_ = []
        def real_confirm_():
            def press():
                for w in find_q_():
                    seen_i_.append(look_(w)); w.reject()
            QTimer.singleShot(50, press)
            return P.McpPlugin._confirm_install(plug, arc_, "Some Mod")
        qi0_ = plug._question; plug._question = P.McpPlugin._question.__get__(plug)   # the real window, not the tests' stand-in
        try: ci_ = plug._invoker.invoke(real_confirm_, 20)
        finally: plug._question = qi0_
        check("install question: the real window is the same question window, with those details as plain text, No as the default, and closing it is a no",
              ci_ is False and seen_i_ and seen_i_[0]["title"] == P.CONFIRM_TITLE and seen_i_[0]["headline"] == "Install this mod?"
              and ("Where it lies", "in MO2's downloads folder") in seen_i_[0]["rows"] and any(n_ == "From Nexus" and "mod 123" in v_ for n_, v_ in seen_i_[0]["rows"])
              and ("Installed", 'as "Some Mod"') in seen_i_[0]["rows"] and seen_i_[0]["formats"] == {Qtq_.TextFormat.PlainText}
              and seen_i_[0]["no_default"] and seen_i_[0]["again"] is None)
        # -- MO2 asks the user before a download --
        asked_q.clear(); dm_ = org.downloadManager(); d0_ = len(dm_.started)
        e,t = call("download_mod", {"mod_id":0,"file_id":5})
        check("download_mod: wrong ids are refused before the user is asked anything", e and "positive" in t and asked_q == [])
        answer_q["next"] = "no"
        e,t = call("download_mod", {"mod_id":199063,"file_id":7,"wait_seconds":1})
        check("download_mod asks in MO2 first, naming the Nexus mod, the file and its page; a No stops it before anything is downloaded",
              e and "said no in MO2" in t and len(dm_.started) == d0_ and len(asked_q) == 1 and "199063" in asked_q[0][1]
              and "file 7" in asked_q[0][1] and "nexusmods.com/skyrimspecialedition/mods/199063" in asked_q[0][1]
              and asked_q[0][2] != "" and "Moth Priest" in asked_q[0][0])
        check("download question: it names the mod and the file as Nexus itself calls them (with version and size), beside the numbers; the names are plain text",
              "Mod: Fake Mod <b>bold</b> (mod 199063)" in asked_q[0][1] and "File: Main File, version 1.2, 3.0 MB (file 7)" in asked_q[0][1]
              and "Nothing is installed by this." in asked_q[0][1] and "could not be asked" not in asked_q[0][1])
        asked_q.clear(); nexus_names_["ok"] = False
        e,t = call("download_mod", {"mod_id":199063,"file_id":7,"wait_seconds":1}); nexus_names_["ok"] = True
        check("download question: when Nexus can't be asked for the names, the question is still asked, with the numbers alone and a line that says so",
              e and "said no in MO2" in t and len(asked_q) == 1 and "Mod: mod 199063" in asked_q[0][1] and "File: file 7" in asked_q[0][1]
              and "only the numbers are shown" in asked_q[0][1] and len(dm_.started) == d0_)
        from mo2_mcp import nexus as NXq_
        gi0_, lk0_ = NXq_.game_id, NXq_.lookup; tools_q_ = plug._tools; nx_calls_ = []
        NXq_.game_id = lambda domain, version, timeout=20: (nx_calls_.append(("game", domain, timeout)), 1704)[1]
        NXq_.lookup = lambda game, mod_id, version, timeout=20: (nx_calls_.append(("lookup", game, mod_id, timeout)),
            ({"name": "SkyUI"}, [{"fileId": "35407", "name": "SkyUI_5_2_SE", "version": "5.2SE", "sizeInBytes": "2726297"}, {"fileId": 1, "name": "Old"}]))[1]
        try:
            tools_q_._nexus_games.pop("skyrimspecialedition", None)
            nn1_ = real_nexus_names_(tools_q_, "skyrimspecialedition", 12604, 35407); nn2_ = real_nexus_names_(tools_q_, "skyrimspecialedition", 12604, 999)
            def nx_boom_(*a_, **k_): raise NXq_.NexusError("HTTP 500")
            NXq_.lookup = nx_boom_; nn3_ = real_nexus_names_(tools_q_, "skyrimspecialedition", 12604, 35407)
        finally:
            NXq_.game_id, NXq_.lookup = gi0_, lk0_; tools_q_._nexus_games.pop("skyrimspecialedition", None)
        check("download question: the names come from Nexus's public data with a short time limit; a file Nexus doesn't list gets no name; an error gives no names at all",
              nn1_ == ("SkyUI", "SkyUI_5_2_SE, version 5.2SE, 2.6 MB") and nn2_ == ("SkyUI", "") and nn3_ == ("", "")
              and nx_calls_[0] == ("game", "skyrimspecialedition", TIQ_.NAMES_TIMEOUT) and nx_calls_[1] == ("lookup", 1704, 12604, TIQ_.NAMES_TIMEOUT))
        answer_q["next"] = "yes"
        e,t = call("download_mod", {"mod_id":199063,"file_id":1,"wait_seconds":1}); e2,t2 = call("download_mod", {"mod_id":199063,"file_id":1,"wait_seconds":1})
        check("download_mod: a Yes lets that one download through, and the next one is asked about again",
              not e and not e2 and len(asked_q) == 3 and len(dm_.started) == d0_ + 2)
        answer_q["next"] = "again"
        e,t = call("download_mod", {"mod_id":199063,"file_id":1,"wait_seconds":1}); answer_q["next"] = "no"
        e2,t2 = call("download_mod", {"mod_id":199063,"file_id":1,"wait_seconds":1})
        check("download_mod: 'don't ask again' holds until MO2 restarts", not e and not e2 and len(asked_q) == 4)
        plug._tools._downloads_trusted = False; org.ask_downloads = False
        e,t = call("download_mod", {"mod_id":199063,"file_id":1,"wait_seconds":1})
        check("download_mod: with ask_before_downloads off nothing is asked", not e and len(asked_q) == 4)
        org.ask_downloads = True; answer_q["next"] = "yes"
        # retry protection: the same download sent again while MO2's question for the first is still open
        import threading as thq_
        q_gate_, q_open_, q_seen_ = thq_.Event(), thq_.Event(), []
        q0_ = plug._question
        def slow_question_(q):
            q_seen_.append(q.title); q_open_.set(); q_gate_.wait(10); return "no"
        plug._question = slow_question_
        got_q_ = {}
        try:
            tq1_ = thq_.Thread(target=lambda: got_q_.setdefault("first", call("download_mod", {"mod_id": 199063, "file_id": 1, "wait_seconds": 1})))
            tq1_.start(); q_open_.wait(10)
            tq2_ = thq_.Thread(target=lambda: got_q_.setdefault("second", call("download_mod", {"mod_id": 199063, "file_id": 1, "wait_seconds": 1})))
            tq2_.start(); time.sleep(0.5); q_gate_.set(); tq1_.join(20); tq2_.join(20)
        finally:
            plug._question = q0_; q_gate_.set()
        check("retry protection: the same download sent again while MO2's question is open opens no second question, and both get the No",
              len(q_seen_) == 1 and got_q_["first"][0] and got_q_["second"][0] and "said no" in got_q_["first"][1]
              and "said no" in got_q_["second"][1])
        e,t = call("list_mods"); e2,t2 = call("list_mods")
        check("retry protection: reading tools never go through it", "repeat_note" not in t and "repeat_note" not in t2)
        # -- nexus_files --
        from mo2_mcp import nexus as nx_
        from fixtures import FakeNexus
        fkn_ = FakeNexus(); fkn_.reply = fkn_.standard; nxapi0_ = nx_.API; nx_.API = fkn_.url
        with open(os.path.join(org.ml.mods["SKSE"].absolutePath(), "meta.ini"), "w") as f_:
            f_.write("[General]\nmodid=42\nversion=1.0\n\n[installedFiles]\n1\\modid=42\n1\\fileid=777\n2\\modid=42\n2\\fileid=778\n3\\modid=42\n3\\fileid=0\nsize=3\n")
        with open(os.path.join(org.ml.mods["SSE Engine Fixes"].absolutePath(), "meta.ini"), "w") as f_:
            f_.write("[General]\nmodid=42\nversion=1.0\n")
        try:
            e,t = call("nexus_files", {"mod_id": 196070}); d_ = json.loads(t) if not e else {}
            check("nexus_files: the mod and its files, main file first with the id download_mod needs",
                  not e and d_["mod"]["name"] == "Faster Objects" and d_["files"][0]["file_id"] == 841491
                  and d_["files"][0]["category"] == "MAIN" and d_["hidden_old"] > 0 and d_["installed"] == [])
            fkn_.reply = lambda b_: ({"data": {"game": {"id": 1704}}} if "game(" in b_["query"] else
                                     {"data": {"legacyMods": {"nodes": [{"modId": 42, "name": "Forty-two", "version": "2.0"}]}, "modFiles": []}})
            e,t = call("nexus_files", {"mod_id": 42}); d_ = json.loads(t) if not e else {}
            inst_ = {m_["name"]: m_ for m_ in d_.get("installed", [])}
            check("nexus_files: installed mods from this Nexus page, with version, enabled and every installed file id from meta.ini (0 ignored)",
                  not e and set(inst_) == {n_ for n_ in org.ml.order if not n_.endswith("_separator")}
                  and inst_["SKSE"] == {"name": "SKSE", "version": "1.0", "enabled": True, "file_ids": [777, 778]}
                  and any(m_["enabled"] is False for m_ in inst_.values()) and inst_["Address Library"]["file_ids"] == []
                  and inst_["SSE Engine Fixes"]["file_ids"] == [])
            check("nexus_files: the game id is asked for once per session", fkn_.queries("game(") == 1)
            e,t = call("nexus_files", {"mod_id": 0}); check("nexus_files: a bad mod id is refused", e and "positive" in t)
            fkn_.reply = {"errors": [{"message": "Something broke"}]}
            e,t = call("nexus_files", {"mod_id": 196070}); check("nexus_files: a Nexus error is a tool error with its text", e and "Something broke" in t)
            fkn_.reply = {"data": {"legacyMods": {"nodes": []}, "modFiles": []}}
            e,t = call("nexus_files", {"mod_id": 5}); check("nexus_files: an unknown mod is a tool error", e and "No Nexus mod 5" in t)
            # -- check_updates (SKSE: Nexus mod 42, file 777 installed; 778 too) --
            n_before_ = len(fkn_.requests)
            def upd_reply_(b_):
                if "game(" in b_["query"]:
                    return {"data": {"game": {"id": 1704}}}
                return {"data": {"m42": [
                    {"fileId": 777, "name": "SKSE main", "version": "1.0", "category": "OLD_VERSION", "groupId": 1, "date": 100},
                    {"fileId": 779, "name": "SKSE main", "version": "1.1", "category": "MAIN", "groupId": 1, "date": 200},
                    {"fileId": 778, "name": "Extras", "version": "1.0", "category": "OPTIONAL", "groupId": 2, "date": 100}]}}
            fkn_.reply = upd_reply_
            e,t = call("check_updates"); d_ = json.loads(t) if not e else {}
            print("check_updates:", t[:600])
            check("check_updates: an enabled mod's installed file with a newer file in its group on Nexus is an update",
                  not e and [u_["mod"] for u_ in d_["updates"]] == ["SKSE"] and d_["updates"][0]["newer"]["file_id"] == 779
                  and d_["updates"][0]["installed"]["file_id"] == 777 and d_["checked"] == 1 and d_["retired"] == []
                  and d_["updates"][0]["url"] == "https://www.nexusmods.com/skyrimspecialedition/mods/42?tab=files")
            check("check_updates: mods without Nexus file ids and switched-off mods are counted, not asked about",
                  d_["skipped"]["no_file_id"] >= 1 and d_["skipped"]["disabled"] >= 1 and "stopped" not in d_)
            check("check_updates: all mods go in one request", len(fkn_.requests) - n_before_ == 1 and fkn_.queries("m42: modFiles") == 1)
            e,t = call("check_updates"); d2_ = json.loads(t) if not e else {}
            check("check_updates: a second check within a day uses the answers already fetched",
                  not e and len(fkn_.requests) - n_before_ == 1 and d2_["updates"] == d_["updates"] and d2_["from_cache"] == 1)
            e,t = call("check_updates", {"refresh": True})
            check("check_updates: refresh=true asks Nexus again", not e and len(fkn_.requests) - n_before_ == 2)
            fkn_.status = 429; fkn_.reply = {"message": "Too Many Requests"}
            e,t = call("check_updates", {"refresh": True})
            check("check_updates: when Nexus refuses and nothing could be checked, the tool says why", e and "HTTP 429" in t)
            fkn_.status = 200
            # one mod per request: the first answer is kept when Nexus refuses the second
            with open(os.path.join(org.ml.mods["SSE Engine Fixes"].absolutePath(), "meta.ini"), "w") as f_:
                f_.write("[General]\nmodid=43\nversion=1.0\n\n[installedFiles]\n1\\modid=43\n1\\fileid=430\nsize=1\n")
            per0_ = nx_.FILES_PER_QUERY; nx_.FILES_PER_QUERY = 1
            ef_ = org.ml.mods["SSE Engine Fixes"]; ef_.nexusId = lambda: 43
            def part_reply_(b_):
                if "m43:" in b_["query"]:
                    fkn_.status = 429; return {"message": "Too Many Requests"}
                fkn_.status = 200; return upd_reply_(b_)
            fkn_.reply = part_reply_
            try:
                e,t = call("check_updates", {"refresh": True}); d3_ = json.loads(t) if not e else {}
            finally:
                nx_.FILES_PER_QUERY = per0_; fkn_.status = 200; del ef_.nexusId
            check("check_updates: when Nexus stops answering partway, what was checked is kept and the rest is counted",
                  not e and d3_["checked"] == 1 and [u_["mod"] for u_ in d3_["updates"]] == ["SKSE"]
                  and "HTTP 429" in d3_["stopped"] and d3_["unchecked"] == 1)
        finally:
            nx_.API = nxapi0_; fkn_.server.shutdown()
            for mn_ in ("SKSE", "SSE Engine Fixes"):
                mp_ = os.path.join(org.ml.mods[mn_].absolutePath(), "meta.ini")
                if os.path.exists(mp_): os.remove(mp_)
        # -- SKSE plugins --
        from mo2_mcp.skse import parse_skse_log
        sample = parse_skse_log("SKSE64 runtime: initialize (version = 2.3.1 01070680 01DD, os = 6.2 (9200))\n"
            "plugin DP_Extender.dll (00000001 DP_Extender - Dynamic Potions Extender (by egocarib) 00000002) loaded correctly (handle 10)\n"
            "plugin msdia140.dll (00000000  00000000) no version data 0 (handle 0)\n"
            "couldn't load plugin Bad.dll (Error 126)")
        dp, ms, bad = sample.entries["dp_extender.dll"], sample.entries["msdia140.dll"], sample.entries["bad.dll"]
        check("SKSE log parser: names with brackets, failures, version",
              sample.skse_version=="2.3.1" and dp.loaded and dp.name=="DP_Extender - Dynamic Potions Extender (by egocarib)" and dp.version=="2 (0x00000002)"
              and not ms.loaded and ms.result=="no version data 0" and ms.helper and not dp.helper and not bad.loaded and "Error 126" in bad.result)
        def dll(folder, *rel):
            path = os.path.join(folder, *rel); os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "w").close()
        mods = org.modsPath()
        dll(mods, "SSE Engine Fixes", "SKSE", "Plugins", "EngineFixes.dll")
        dll(mods, "SSE Engine Fixes", "SKSE", "Plugins", "New.dll")
        dll(mods, "SKSE", "SKSE", "Plugins", "EngineFixes.dll")
        dll(mods, "Address Library", "SKSE", "Plugins", "Broken.dll")
        dll(mods, "Unused", "skse", "plugins", "Old.dll")
        org.ml.active.discard("Unused")
        dll(os.path.join(tmp, "gamedata"), "SKSE", "Plugins", "Base.dll")
        os.makedirs(os.path.join(tmp, "docs", "SKSE"), exist_ok=True)
        e,t = call("list_skse_plugins"); check("no SKSE log yet is reported", not e and json.loads(t)["skse_log"].startswith("not found"))
        with open(os.path.join(tmp, "docs", "SKSE", "skse64.log"), "w") as f:
            f.write("SKSE64 runtime: initialize (version = 2.3.1 01070680 01DD79A2B00F2F7D, os = 6.2 (9200))\n"
                    "checking plugin Base.dll\nchecking plugin Broken.dll\nchecking plugin EngineFixes.dll\nchecking plugin Gone.dll\n"
                    "plugin Base.dll (00000001 Base 01000000) loaded correctly (handle 1)\n"
                    "plugin Broken.dll (00000001 Broken Thing 01000000) reported as incompatible during query (handle 2)\n"
                    "plugin EngineFixes.dll (00000001 EngineFixes 07000000) loaded correctly (handle 3)\n")
        e,t = call("list_skse_plugins"); r=json.loads(t)
        by = {(x["dll"], x["mod"]): x for x in r["plugins"]}
        check("SKSE overview: loaded, overridden, failed, missing from log, disabled, game folder",
              not e and r["skse_version"]=="2.3.1" and r["summary"]=={"dlls":6,"in_enabled_mods":4,"loaded":2,"problems":2,"in_disabled_mods":1}
              and by[("EngineFixes.dll","SSE Engine Fixes")]["status"]=="loaded" and by[("EngineFixes.dll","SSE Engine Fixes")]["version"]=="7.0.0 (0x07000000)"
              and by[("EngineFixes.dll","SKSE")]["status"]=="overridden by SSE Engine Fixes"
              and by[("Broken.dll","Address Library")]["status"]=="not loaded: reported as incompatible during query"
              and by[("New.dll","SSE Engine Fixes")]["status"].startswith("not in the SKSE log")
              and by[("Old.dll","Unused")]["status"]=="mod disabled"
              and by[("Base.dll","(game Data folder)")]["status"]=="loaded"
              and r["in_log_but_not_found"]==["Gone.dll"])
        e,t = call("list_skse_plugins", {"problems_only":True}); check("SKSE problems_only", sorted(x["dll"] for x in json.loads(t)["plugins"])==["Broken.dll","New.dll"])
        e,t = call("list_skse_plugins", {"enabled_only":True,"filter":"engine"}); check("SKSE filters (text matches DLL or mod name)", len(json.loads(t)["plugins"])==3)
        from fixtures import make_skse_dll as mksd_
        from mo2_mcp import skseinfo as si_
        fitp_ = os.path.join(mods, "SSE Engine Fixes", "SKSE", "Plugins")
        mksd_(os.path.join(fitp_, "Fits.dll"), version_data={"compatible": [si_.pack_version("1.6.1170")]})
        mksd_(os.path.join(fitp_, "OldStyle.dll"), exports=("SKSEPlugin_Query", "SKSEPlugin_Load"))
        skl_ = os.path.join(tmp, "docs", "SKSE", "skse64.log"); skl_keep_ = open(skl_).read()
        with open(skl_, "a") as f:
            f.write("plugin Fits.dll (00000001 Fits 01000000) loaded correctly (handle 4)\n"
                    "plugin OldStyle.dll (00000001 Old 01000000) loaded correctly (handle 5)\n")
        e,t = call("list_skse_plugins"); r=json.loads(t) if not e else {}
        with open(skl_, "w") as f: f.write(skl_keep_)
        by = {x["dll"]: x for x in r.get("plugins", [])}
        check("SKSE game fit: a DLL built for the game version fits; an old-style one won't load and is a problem",
              not e and by.get("Fits.dll", {}).get("game_fit") == ["fits"] and not by["Fits.dll"].get("problem")
              and "won't load on this game version" in by.get("OldStyle.dll", {}).get("game_fit", [""])[0]
              and by["OldStyle.dll"].get("problem") is True)
        os.remove(os.path.join(fitp_, "Fits.dll")); os.remove(os.path.join(fitp_, "OldStyle.dll"))
        # -- plugin headers / light candidates --
        import struct
        def plugin_bytes(masters, records, flags=0, version=1.71):
            subs = b"HEDR" + struct.pack("<HfII", 12, version, len(records), 0x800)
            for m in masters:
                z = m.encode() + b"\0"
                subs += b"MAST" + struct.pack("<H", len(z)) + z + b"DATA" + struct.pack("<H", 8) + b"\0" * 8
            data = b"TES4" + struct.pack("<IIIIHH", len(subs), flags, 0, 0, 44, 0) + subs
            groups = {}
            for kind, fid in records: groups.setdefault(kind, []).append(fid)
            for kind, fids in groups.items():
                body = b"".join(kind + struct.pack("<IIIIHH", 4, 0, fid, 0, 44, 0) + b"\0" * 4 for fid in fids)
                data += b"GRUP" + struct.pack("<I4sIHHHH", 24 + len(body), kind, 0, 0, 0, 0, 0) + body
            return data
        pdir = os.path.join(tmp, "plugin_files"); os.makedirs(pdir, exist_ok=True)
        def add_plugin(name, content, masters=(), light=False):
            path = os.path.join(pdir, name)
            with open(path, "wb") as f: f.write(content)
            org.pl.order.append(name); org.pl.st[name] = mobase.PluginState.ACTIVE; org.pl.mast[name] = list(masters)
            org.plugin_files[name] = path
            if light: org.pl.light.add(name)
        sky = ["Skyrim.esm"]
        add_plugin("AsIs.esp", plugin_bytes(sky, [(b"WEAP", 0x01000800), (b"WEAP", 0x01000801), (b"NPC_", 0x00012345)]), sky)
        add_plugin("Overrides.esp", plugin_bytes(sky + ["Update.esm"], [(b"NPC_", 0x00012345), (b"NPC_", 0x01000F00)]), sky + ["Update.esm"])
        add_plugin("Old170.esp", plugin_bytes(sky, [(b"MISC", 0x01000010), (b"MISC", 0x01000020)], version=1.70), sky)
        add_plugin("Big.esp", plugin_bytes(sky, [(b"MISC", 0x01000900), (b"MISC", 0x01001234)]), sky)
        add_plugin("Dependent.esp", plugin_bytes(sky + ["Big.esp"], [(b"MISC", 0x01001234)]), sky + ["Big.esp"])
        add_plugin("Cells.esp", plugin_bytes(sky, [(b"CELL", 0x01000900)]), sky)
        add_plugin("TooMany.esp", plugin_bytes(sky, [(b"MISC", 0x01000000 + i) for i in range(0x800, 0x800 + 4097)]), sky)
        add_plugin("Light.esp", plugin_bytes(sky, [(b"MISC", 0x01000800)], flags=0x200), sky, light=True)
        add_plugin("Broken.esp", b"not a plugin at all, just text", sky)
        e,t = call("plugin_header", {"names":["asis.esp","Light.esp","Broken.esp","Big.esp"]}); r=json.loads(t)
        by = {x["plugin"]: x for x in r["plugins"]}
        a = by["AsIs.esp"]
        check("plugin_header reads header, masters and counts",
              not e and a["header_version"]==1.71 and a["masters"]==["Skyrim.esm"] and a["records"]==3 and a["new_records"]==2
              and a["new_id_range"]=="0x000800-0x000801" and a["light"]=="flag_as_is" and a["flags"]=="")
        check("plugin_header: already light, broken file, compacting with dependents",
              by["Light.esp"]["light"]=="already_light" and "TES4" in by["Broken.esp"]["error"]
              and by["Big.esp"]["light"]=="needs_compacting" and by["Big.esp"]["used_as_master_by"]==["Dependent.esp"]
              and "summary" not in r)
        e,t = call("plugin_header"); r=json.loads(t)
        by = {x["plugin"]: x for x in r["plugins"]}
        check("plugin_header without names skips official, disabled and light plugins",
              not e and set(by)=={"AsIs.esp","Overrides.esp","Old170.esp","Big.esp","Dependent.esp","Cells.esp","TooMany.esp","Broken.esp"})
        check("light verdicts: overrides only, header 1.70, too many, new cells",
              by["Overrides.esp"]["light"]=="flag_as_is" and by["Overrides.esp"]["new_records"]==0
              and by["Old170.esp"]["light"]=="needs_header_171" and by["TooMany.esp"]["light"]=="too_many"
              and by["Cells.esp"]["light"]=="flag_as_is" and "1 new cell" in by["Cells.esp"]["why"]
              and by["Dependent.esp"]["light"]=="flag_as_is")
        check("light summary counts full plugin slots",
              r["summary"]=={"enabled_full_plugins":10,"enabled_light_plugins":1,"full_plugin_limit":254,
                             "could_be_flagged_light_as_is":4,"full_plugins_if_flagged":6})
        e,t = call("plugin_header", {"candidates_only":True})
        check("candidates_only", sorted(x["plugin"] for x in json.loads(t)["plugins"])==["AsIs.esp","Cells.esp","Dependent.esp","Old170.esp","Overrides.esp"])
        e,t = call("moth_report", {"remember": False}); mr_ = json.loads(t) if not e else {}
        check("moth_report: the build line shows the plugin slots used",
              not e and "(10 of 254 full slots, 1 of 4096 light)" in mr_["text"] and "full plugin slots are used" not in mr_["text"])
        from mo2_mcp import espm as ESw_
        warn0_ = ESw_.FULL_WARN; ESw_.FULL_WARN = 5
        try:
            e,t = call("moth_report", {"remember": False}); mr_ = json.loads(t) if not e else {}
        finally:
            ESw_.FULL_WARN = warn0_
        check("moth_report: close to the full-plugin limit it names the plugins that could be light as they are, in load order",
              not e and "10 of 254 full plugin slots are used" in mr_["text"]
              and "AsIs.esp, Overrides.esp, Dependent.esp, Cells.esp" in mr_["text"] and "Old170.esp" not in mr_["text"])
        # -- record conflicts (lost changes) --
        def sub(t, v): return t + struct.pack("<H", len(v)) + v
        def z(text): return text.encode() + b"\0"
        def fid(x): return struct.pack("<I", x)
        def rec_plugin(masters, recs):
            hdr = b"HEDR" + struct.pack("<HfII", 12, 1.71, len(recs), 0x800)
            for m in masters: hdr += sub(b"MAST", z(m)) + sub(b"DATA", b"\0" * 8)
            data = b"TES4" + struct.pack("<IIIIHH", len(hdr), 0, 0, 0, 44, 0) + hdr
            groups = {}
            for kind, form_id, fields in recs:
                body = b"".join(sub(t, v) for t, v in fields)
                groups.setdefault(kind, b"")
                groups[kind] += kind + struct.pack("<IIIIHH", len(body), 0, form_id, 0, 44, 0) + body
            for kind, body in groups.items():
                data += b"GRUP" + struct.pack("<I4sIHHHH", 24 + len(body), kind, 0, 0, 0, 0, 0) + body
            return data
        base = ["Base.esm"]
        add_plugin("Base.esm", rec_plugin([], [
            (b"NPC_", 0x00000100, [(b"EDID", z("Guard")), (b"DESC", z("old")), (b"PKID", fid(0x00000900))]),
            (b"SPEL", 0x00000200, [(b"EDID", z("Fire")), (b"DESC", z("a")), (b"EFID", fid(0x00000901))]),
            (b"NPC_", 0x00000300, [(b"EDID", z("Smith")), (b"KWDA", fid(0x00000910) + fid(0x00000911))]),
            (b"CELL", 0x00000400, [(b"XCLC", struct.pack("<iiB", 7, 7, 0) + b"\xfd\x53\x00"),
                                   (b"XCLR", fid(0x00000920) + fid(0x00000921)), (b"XCLW", struct.pack("<f", 0.0))]),
            (b"REFR", 0x00000500, [(b"XSCL", struct.pack("<f", 1.0)), (b"DATA", struct.pack("<6f", 100, 200, 300, 0, 0, 1.5))])]))
        add_plugin("Fix.esp", rec_plugin(base, [
            (b"NPC_", 0x00000100, [(b"EDID", z("Guard")), (b"DESC", z("fixed")), (b"PKID", fid(0x00000900))]),
            (b"SPEL", 0x00000200, [(b"EDID", z("Fire")), (b"DESC", z("a")), (b"EFID", fid(0x00000902))]),
            (b"NPC_", 0x00000300, [(b"EDID", z("Smith")), (b"KWDA", fid(0x00000910) + fid(0x01000800)),
                                   (b"CNTO", fid(0x01000801) + struct.pack("<i", 1))]),
            (b"CELL", 0x00000400, [(b"XCLC", struct.pack("<iiB", 7, 7, 0) + b"\x11\xb5\xa7"),
                                   (b"XCLR", fid(0x00000921) + fid(0x00000920)), (b"XCLW", struct.pack("<f", -50.0))]),
            (b"REFR", 0x00000500, [(b"XSCL", struct.pack("<f", 1.2)), (b"DATA", struct.pack("<6f", 100.001, 200, 300, 0, 0, 1.5))])]), base)
        add_plugin("Old.esp", rec_plugin(base, [
            (b"NPC_", 0x00000100, [(b"EDID", z("Guard2")), (b"DESC", z("old")), (b"PKID", fid(0x00000900)), (b"PKID", fid(0x00000999))]),
            (b"SPEL", 0x00000200, [(b"EDID", z("Fire")), (b"DESC", z("b")), (b"EFID", fid(0x00000903))]),
            (b"CELL", 0x00000400, [(b"XCLC", struct.pack("<iiB", 7, 7, 0) + b"\xc3\x91\x71"),
                                   (b"XCLR", fid(0x00000920) + fid(0x00000921)), (b"XCLW", struct.pack("<f", 0.0))]),
            (b"REFR", 0x00000500, [(b"XSCL", struct.pack("<f", 1.0)), (b"DATA", struct.pack("<6f", 100, 200, 300.004, 0, 0, 1.5))])]), base)
        add_plugin("Other.esm", rec_plugin(base, []), base)
        add_plugin("Win.esp", rec_plugin(base + ["Other.esm", "Fix.esp"], [
            (b"NPC_", 0x00000300, [(b"EDID", z("Smith")), (b"KWDA", fid(0x02000800) + fid(0x00000910)),
                                   (b"CNTO", fid(0x02000801) + struct.pack("<i", 1))])]), base + ["Other.esm", "Fix.esp"])
        e,t = call("record_conflicts"); r=json.loads(t)
        pairs = {(g["loser"], g["winner"]): g for g in r["groups"]}
        g = pairs.get(("Fix.esp", "Old.esp"), {})
        check("record_conflicts: reverted and overwritten changes of the loser",
              not e and g.get("records")==4 and g.get("reverted")==3 and g.get("overwritten_only")==1
              and g.get("types")=={"NPC_":1,"SPEL":1,"CELL":1,"REFR":1}
              and g["examples"][:2]==[{"record":"CELL [base.esm:000400]","reverted":["XCLW"],"overwritten":[]},
                                      {"record":"NPC_ Guard [base.esm:000100]","reverted":["DESC"],"overwritten":[]}])
        e,t = call("record_conflicts", {"examples":5}); g = {(x["loser"], x["winner"]): x for x in json.loads(t)["groups"]}[("Fix.esp","Old.esp")]
        check("record_conflicts ignores unused bytes, reordered regions and rounding; reports the real change",
              {"record":"REFR [base.esm:000500]","reverted":["XSCL"],"overwritten":[]} in g["examples"]
              and {"record":"SPEL Fire [base.esm:000200]","reverted":[],"overwritten":["EFID"]} in g["examples"])
        check("record_conflicts: FormIDs through another master index and reordered lists are not losses",
              ("Fix.esp", "Win.esp") not in pairs and r["records_compared"]>=5)
        check("record_conflicts: unreadable plugins listed", any(x["plugin"]=="Broken.esp" for x in r.get("unreadable", [])))
        e,t = call("record_conflicts", {"reverted_only":True}); g = {(x["loser"], x["winner"]): x for x in json.loads(t)["groups"]}[("Fix.esp","Old.esp")]
        check("record_conflicts reverted_only", g["records"]==3 and "SPEL" not in g["types"])
        e,t = call("record_conflicts", {"signatures":["SPEL"]}); r=json.loads(t)
        check("record_conflicts signatures filter", [x["types"] for x in r["groups"]]==[{"SPEL":1}])
        e,t = call("record_conflicts", {"plugins":["win.esp"]}); r=json.loads(t)
        check("record_conflicts plugins filter", r["groups"]==[] and r["records_compared"]==1)
        e,t = call("record_conflicts", {"ignore":["Old.esp"]}); r=json.loads(t)
        check("record_conflicts ignore leaves a plugin out", r["groups"]==[])
        # -- cell overlaps (t45) --
        def crec(kind, form_id, fields=()):
            body = b"".join(sub(t, v) for t, v in fields)
            return kind + struct.pack("<IIIIHH", len(body), 0, form_id, 0, 44, 0) + body
        def grp(label, gtype, body):
            lab = label if isinstance(label, bytes) else struct.pack("<I", label)
            return b"GRUP" + struct.pack("<I4siHHHH", 24 + len(body), lab, gtype, 0, 0, 0, 0) + body
        def cplugin(masters, top):
            hdr = b"HEDR" + struct.pack("<HfII", 12, 1.71, 1, 0x800)
            for m in masters: hdr += sub(b"MAST", z(m)) + sub(b"DATA", b"\0" * 8)
            return b"TES4" + struct.pack("<IIIIHH", len(hdr), 0, 0, 0, 44, 0) + hdr + b"".join(top)
        def xclc(x, y): return (b"XCLC", struct.pack("<iiB", x, y, 0) + b"\0\0\0")
        def water(h): return (b"XCLW", struct.pack("<f", h))
        def world(wid, persistent, cells_):  # cells_: [(cell record, children)]
            blocks = b"".join(c + grp(int.from_bytes(c[12:16], "little"), 6, ch) for c, ch in cells_)
            pers = persistent[0] + grp(int.from_bytes(persistent[0][12:16], "little"), 6, persistent[1]) if persistent else b""
            return grp(b"WRLD", 0, crec(b"WRLD", wid, [(b"EDID", z("Tamriel"))])
                       + grp(wid, 1, pers + grp(0, 4, grp(0, 5, blocks))))
        def interior(cells_):
            return grp(b"CELL", 0, grp(0, 2, grp(0, 3, b"".join(c + grp(int.from_bytes(c[12:16], "little"), 6, ch) for c, ch in cells_))))
        cb = ["ccCellBase.esm"]
        add_plugin("ccCellBase.esm", cplugin([], [
            world(0xD00, (crec(b"CELL", 0x3C), grp(0x3C, 8, crec(b"REFR", 0x3D))), [
                (crec(b"CELL", 0xE00, [xclc(-6, 0), water(0.0)]),
                 grp(0xE00, 9, crec(b"LAND", 0xE01) + crec(b"REFR", 0xE02, [(b"DATA", struct.pack("<6f", 1, 2, 3, 0, 0, 0))]))),
                (crec(b"CELL", 0xF00, [xclc(3, 4)]), b"")]),
            interior([(crec(b"CELL", 0xA00, [(b"EDID", z("MothHall")), water(0.0)]), b"")])]))
        add_plugin("ModA.esp", cplugin(cb, [
            world(0xD00, (crec(b"CELL", 0x3C), grp(0x3C, 8, crec(b"REFR", 0x01000900))), [
                (crec(b"CELL", 0xE00, [xclc(-6, 0), water(0.0)]),
                 grp(0xE00, 9, crec(b"REFR", 0x01000800) + crec(b"REFR", 0xE02, [(b"DATA", struct.pack("<6f", 5, 2, 3, 0, 0, 0))])))]),
            interior([(crec(b"CELL", 0xA00, [(b"EDID", z("MothHall")), water(-20.0)]), grp(0xA00, 9, crec(b"REFR", 0x01000801)))])]), cb)
        add_plugin("ModB.esp", cplugin(cb, [
            world(0xD00, (crec(b"CELL", 0x3C), grp(0x3C, 8, crec(b"REFR", 0x01000900))), [
                (crec(b"CELL", 0xE00, [xclc(-6, 0), water(-50.0)]),
                 grp(0xE00, 9, crec(b"LAND", 0xE01, [(b"DATA", b"\x01\0\0\0")]) + crec(b"NAVM", 0x01000800)))]),
            interior([(crec(b"CELL", 0xA00, [(b"EDID", z("MothHall")), water(0.0)]), grp(0xA00, 9, crec(b"REFR", 0x01000802)))])]), cb)
        add_plugin("ModC.esp", cplugin(cb, [world(0xD00, None, [(crec(b"CELL", 0xF00, [xclc(3, 4)]), grp(0xF00, 9, crec(b"REFR", 0x01000800)))])]), cb)
        add_plugin("Occlusion.esp", cplugin(cb, [world(0xD00, None, [
            (crec(b"CELL", 0xE00, [xclc(-6, 0), water(0.0)]), b""), (crec(b"CELL", 0xF00, [xclc(3, 4)]), b"")])]), cb)
        e,t = call("cell_overlaps", {"plugins":["moda.esp","ModB.esp","ModC.esp"]}); r = json.loads(t) if not e else {}
        rows_ = {x["cell"]: x for x in r.get("cells", [])}
        ext_ = {p_["plugin"]: p_ for p_ in rows_.get("Tamriel -6,0", {}).get("plugins", [])}
        check("cell_overlaps: an exterior cell two mods edit, with refs, landscape, navmesh and what changed",
              not e and ext_.get("ModA.esp", {}).get("cell_record")=="identical copy"
              and ext_["ModA.esp"]["refs_new"]==1 and ext_["ModA.esp"]["refs_changed"]==1 and "landscape" not in ext_["ModA.esp"]
              and ext_.get("ModB.esp", {}).get("cell_record")=="changed: XCLW" and ext_["ModB.esp"].get("landscape") is True
              and ext_["ModB.esp"].get("navmeshes")==1 and ext_["ModB.esp"]["refs_new"]==0
              and rows_["Tamriel -6,0"]["modmapper"]=="https://modmapper.com/?cell=-6%2C0" and rows_["Tamriel -6,0"]["count"]==2)
        int_ = {p_["plugin"]: p_["cell_record"] for p_ in rows_.get("MothHall", {}).get("plugins", [])}
        check("cell_overlaps: an interior cell by editor ID, no Modmapper link",
              int_=={"ModA.esp":"changed: XCLW","ModB.esp":"reverts earlier changes: XCLW"} and rows_["MothHall"].get("interior") is True
              and "modmapper" not in rows_["MothHall"])
        check("cell_overlaps: one mod alone, the persistent cell and Bethesda's plugins are no overlap",
              "Tamriel 3,4" not in rows_ and not any("00003C" in c for c in rows_) and r.get("shared_by_worldspace")=={"Tamriel":1,"interiors":1}
              and r.get("cells_shared")==2 and r.get("cells_edited", 0)>=3)
        check("cell_overlaps leaves LOD-generated plugins out, and says so",
              r.get("left_out", {}).get("plugins")==["Occlusion.esp"]
              and not any(p_["plugin"]=="Occlusion.esp" for x in r.get("cells", []) for p_ in x["plugins"]))
        add_plugin("ccCellFix.esm", cplugin(cb, [world(0xD00, None, [(crec(b"CELL", 0xF00, [xclc(3, 4), water(-5.0)]), b"")])]), cb)
        org.pl.order.remove("ccCellFix.esm"); org.pl.order.insert(org.pl.order.index("ccCellBase.esm") + 1, "ccCellFix.esm")
        e,t = call("cell_overlaps", {"plugins":["ModC.esp"], "include_generated":True}); r = json.loads(t)
        c34g_ = {p_["plugin"]: p_["cell_record"] for p_ in r["cells"][0]["plugins"]} if r["cells"] else {}
        check("cell_overlaps include_generated counts them",
              set(c34g_)=={"ModC.esp","Occlusion.esp"} and "left_out" not in r)
        check("cell_overlaps compares with Bethesda's own later versions (Update.esm, DLCs, cc)",
              c34g_.get("ModC.esp")=="reverts earlier changes: XCLW")
        add_plugin("ModD.esp", cplugin(cb, [interior([(crec(b"CELL", 0xA00, [(b"EDID", z("MothHall")), water(0.0)]), b"")])]), cb)
        e,t = call("cell_overlaps", {"plugins":["ModD.esp"]}); r = json.loads(t)
        md_ = {p_["plugin"]: p_["cell_record"] for p_ in r["cells"][0]["plugins"]} if r["cells"] else {}
        check("cell_overlaps: a copy with nothing in it is named an ITM edit",
              md_.get("ModD.esp")=="same as its masters' copy, nothing else (an ITM by xEdit's rules; clean only if LOOT or the mod's author says so)"
              and md_.get("ModB.esp")=="reverts earlier changes: XCLW"
              and r.get("itm_copies", {}).get("plugins")==["ModD.esp"])
        add_plugin("ModE.esp", cplugin(cb, [interior([(crec(b"CELL", 0xA00, [(b"EDID", z("MothHall")), water(-20.0)]),
                                                        grp(0xA00, 9, crec(b"REFR", 0x01000800)))])]), cb)
        e,t = call("cell_overlaps", {"plugins":["ModE.esp"], "ignore":["ModB.esp","ModD.esp"]}); r = json.loads(t)
        me_ = {p_["plugin"]: p_["cell_record"] for p_ in r["cells"][0]["plugins"]} if r["cells"] else {}
        check("cell_overlaps: a copy that carries an earlier plugin's change keeps it, it isn't its own",
              me_=={"ModA.esp":"changed: XCLW","ModE.esp":"keeps earlier changes: XCLW"})
        ia_ = ["ccCellBase.esm", "ModA.esp"]
        add_plugin("ModG.esp", cplugin(ia_, [interior([(crec(b"CELL", 0xA00, [(b"EDID", z("MothHall")), water(-20.0)]), b"")])]), ia_)
        add_plugin("ModH.esp", cplugin(ia_, [interior([(crec(b"CELL", 0xA00, [(b"EDID", z("MothHall")), water(0.0)]), b"")])]), ia_)
        e,t = call("cell_overlaps", {"plugins":["ModA.esp"], "worldspace":"interior", "ignore":["ModB.esp","ModD.esp","ModE.esp"]}); r = json.loads(t)
        mg_ = {p_["plugin"]: p_["cell_record"] for p_ in r["cells"][0]["plugins"]} if r["cells"] else {}
        check("cell_overlaps ITM is judged by the plugin's own masters, as Quick Auto Clean does",
              mg_.get("ModG.esp")=="same as its masters' copy, nothing else (an ITM by xEdit's rules; clean only if LOOT or the mod's author says so); in game it keeps earlier changes: XCLW"
              and mg_.get("ModH.esp")=="reverts earlier changes: XCLW"
              and r.get("itm_copies", {}).get("plugins")==["ModG.esp"])
        e,t = call("cell_overlaps", {"plugins":["ModA.esp"], "worldspace":"interior"}); r = json.loads(t)
        check("cell_overlaps worldspace filter: interior", [x["cell"] for x in r["cells"]]==["MothHall"])
        e,t = call("cell_overlaps", {"plugins":["ModA.esp"], "interiors":False, "worldspace":"tamriel"}); r = json.loads(t)
        check("cell_overlaps: interiors off, worldspace by editor ID", [x["cell"] for x in r["cells"]]==["Tamriel -6,0"])
        e,t = call("cell_overlaps", {"plugins":["ModC.esp"], "include_official":True}); r = json.loads(t)
        c34_ = {p_["plugin"]: p_["cell_record"] for p_ in r["cells"][0]["plugins"]} if r["cells"] else {}
        check("cell_overlaps include_official: the master adds the cell",
              c34_=={"ccCellBase.esm":"new","ccCellFix.esm":"changed: XCLW","ModC.esp":"reverts earlier changes: XCLW"})
        e,t = call("cell_overlaps", {"plugins":["ModA.esp"], "max_cells":1}); r = json.loads(t)
        check("cell_overlaps max_cells", len(r["cells"])==1 and r["more_cells"]==1)
        from mo2_mcp import cells as CL_
        check("modmapper links", CL_.modmapper_cell(12, -3)=="https://modmapper.com/?cell=12%2C-3"
              and CL_.modmapper_mod(201596)=="https://modmapper.com/?game=skyrimspecialedition&mod=201596")
        # -- large references (t46) --
        def lplugin(masters, top, esm=False):
            hdr = b"HEDR" + struct.pack("<HfII", 12, 1.71, 1, 0x800)
            for m in masters: hdr += sub(b"MAST", z(m)) + sub(b"DATA", b"\0" * 8)
            return b"TES4" + struct.pack("<IIIIHH", len(hdr), 1 if esm else 0, 0, 0, 44, 0) + hdr + b"".join(top)
        def rnam(x, y, ids): return (b"RNAM", struct.pack("<hhI", y, x, len(ids)) + b"".join(struct.pack("<Ihh", r_, y, x) for r_ in ids))
        def ref(fid, base, flags=0, parent=None):
            f_ = [(b"NAME", struct.pack("<I", base)), (b"DATA", struct.pack("<6f", 0, 0, 0, 0, 0, 0))]
            if parent is not None: f_.append((b"XESP", struct.pack("<IB", parent, 0) + b"\0\0\0"))
            body = b"".join(sub(t_, v_) for t_, v_ in f_)
            return b"REFR" + struct.pack("<IIIIHH", len(body), flags, fid, 0, 44, 0) + body
        def lworld(wid, fields, cells_):
            blocks = b"".join(c + grp(int.from_bytes(c[12:16], "little"), 6, grp(int.from_bytes(c[12:16], "little"), 9, ch)) for c, ch in cells_)
            return grp(b"WRLD", 0, crec(b"WRLD", wid, [(b"EDID", z("Tamriel"))] + fields) + grp(wid, 1, grp(0, 4, grp(0, 5, blocks))))
        large_ = [0xA01, 0xA02, 0xA03, 0xA04, 0xA05, 0xA06]
        lb_ = ["LRBase.esm"]
        add_plugin("LRBase.esm", lplugin([], [
            grp(b"STAT", 0, crec(b"STAT", 0x900, [(b"EDID", z("Rock"))])),
            grp(b"MSTT", 0, crec(b"MSTT", 0x902, [(b"EDID", z("Waterfall")), (b"DATA", b"\x00")])),
            grp(b"ACTI", 0, crec(b"ACTI", 0x901, [(b"EDID", z("Lever"))])),
            lworld(0xD10, [rnam(-6, 0, large_)], [
                (crec(b"CELL", 0xE10, [xclc(-6, 0)]), ref(0xA01, 0x900) + ref(0xA02, 0x900) + ref(0xA03, 0x900, parent=0xA07)
                 + ref(0xA04, 0x901) + ref(0xA05, 0x902) + ref(0xA06, 0x900) + ref(0xA07, 0x900, flags=0x800)),
                (crec(b"CELL", 0xE11, [xclc(-5, 0)]), b"")])], esm=True))
        add_plugin("LRMod.esp", lplugin(lb_, [lworld(0xD10, [], [
            (crec(b"CELL", 0xE10, [xclc(-6, 0)]), ref(0xA01, 0x900) + ref(0xA02, 0x900, flags=0x800)),
            (crec(b"CELL", 0xE11, [xclc(-5, 0)]), ref(0xA06, 0x900))])]), lb_)
        add_plugin("LRMaster.esp", lplugin(lb_, [lworld(0xD10, [], [(crec(b"CELL", 0xE10, [xclc(-6, 0)]), ref(0xA01, 0x900))])], esm=True), lb_)
        add_plugin("LRList.esp", lplugin(lb_, [lworld(0xD10, [rnam(-6, 0, [0x01000800, 0x01000801])], [])]), lb_)
        add_plugin("LRCopy.esm", lplugin(lb_, [lworld(0xD10, [rnam(-6, 0, [0xA01])], [])]), lb_)
        custom_ = os.path.join(org.profilePath(), "SkyrimCustom.ini")
        open(custom_, "w").write("[General]\nuGridsToLoad=5\n[Display]\nuLargeRefLODGridSize=9 ; Step's value\n")
        e,t = call("check_large_refs"); r = json.loads(t) if not e else {}
        lr_ = {x["plugin"]: x for x in r.get("plugins", [])}
        check("check_large_refs: the system is on (uLargeRefLODGridSize 9 > uGridsToLoad 5), six large references",
              not e and r["system"] == {"uLargeRefLODGridSize": "9", "uGridsToLoad": "5", "on": True} and r["large_references"] == 6)
        m_ = lr_.get("LRMod.esp", {})
        check("check_large_refs: a plugin that isn't a master overrides, disables and moves large references",
              m_.get("problems") == {"overrides": 3, "initially_disabled": 1, "moved": 1} and m_.get("master") is False
              and m_.get("references_it_adds") == 0 and m_["fix"].startswith("Flag it as a master")
              and m_["worst_cells"][0] == {"cell": "Tamriel -6,0", "large_references": 5, "modmapper": "https://modmapper.com/?cell=-6%2C0"})
        b_ = lr_.get("LRBase.esm", {})
        check("check_large_refs: an enable parent that leaves it disabled, a base that isn't a static, an MSTT without flag 0x4",
              b_.get("problems") == {"enable_parent": 1, "base_not_static": 1, "mstt_flag": 1}
              and b_["fix"].startswith("Only its author or a patch"))
        check("check_large_refs: a master's override is fine; lists that do nothing are notes, not problems",
              "LRMaster.esp" not in lr_ and "LRList.esp" not in lr_ and "LRCopy.esm" not in lr_
              and any(n_.startswith("LRList.esp lists 2 large references but isn't a master") for n_ in r.get("notes", []))
              and any(n_.startswith("LRCopy.esm lists 1 references it doesn't add") for n_ in r.get("notes", []))
              and r["plugins_breaking"] == 2 and r["verdict"].startswith("2 plugins break large references: expect flicker"))
        # DynDOLOD's workarounds: its DLL in an enabled mod and its log's line
        dd_ = os.path.join(tmp, "DynDOLOD"); os.makedirs(os.path.join(dd_, "Logs"), exist_ok=True)
        open(os.path.join(dd_, "Logs", "DynDOLOD_SSE_log.txt"), "w").write(
            "[00:00] Large reference bugs workarounds: disabled (DynDOLOD.DLL: NG, Scripts: NG, Deleted references: yes)\n"
            "Large reference bugs workarounds: enabled (DynDOLOD.DLL: NG, Scripts: NG, Deleted references: no)\n")
        mo_ini_ = os.path.join(org.root, "ModOrganizer.ini"); mo_old_ = open(mo_ini_).read()
        open(mo_ini_, "w").write(mo_old_.replace("size=2", "size=3") + f"3\\title=DynDOLOD\n3\\binary={dd_}/DynDOLODx64.exe\n3\\arguments=\n3\\workingDirectory=\n")
        dll_root_ = os.path.join(org.modsPath(), "DynDOLOD DLL NG"); os.makedirs(os.path.join(dll_root_, "SKSE", "Plugins"), exist_ok=True)
        open(os.path.join(dll_root_, "SKSE", "Plugins", "DynDOLOD.dll"), "wb").write(b"d")
        org.ml.order.append("DynDOLOD DLL NG"); org.ml.mods["DynDOLOD DLL NG"] = Mod("DynDOLOD DLL NG", dll_root_); org.ml.active.add("DynDOLOD DLL NG")
        try:
            r = json.loads(call("check_large_refs", {"plugins": ["LRMod.esp"]})[1])
        finally:
            open(mo_ini_, "w").write(mo_old_)
        check("check_large_refs: DynDOLOD's DLL and the log's last workarounds line: likely handled in game",
              r["dyndolod_workarounds"]["dll"] == "DynDOLOD DLL NG" and r["dyndolod_workarounds"]["likely_active"] is True
              and r["dyndolod_workarounds"]["last_log_line"].startswith("Large reference bugs workarounds: enabled")
              and "most likely handled in game" in r["verdict"] and [x["plugin"] for x in r["plugins"]] == ["LRMod.esp"])
        org.ml.order.remove("DynDOLOD DLL NG"); del org.ml.mods["DynDOLOD DLL NG"]; org.ml.active.discard("DynDOLOD DLL NG"); shutil.rmtree(dll_root_)
        open(custom_, "w").write("[General]\nuGridsToLoad=5\nuLargeRefLODGridSize=5\n")
        r = json.loads(call("check_large_refs")[1])
        check("check_large_refs: uLargeRefLODGridSize = uGridsToLoad turns the system off, and the verdict says so",
              r["system"]["on"] is False and r["verdict"].startswith("the large reference system is off"))
        os.remove(custom_)
        from mo2_mcp import mothreport as MRL_
        il_, ll_ = MRL_.full_lines({"check_large_refs": {"system": {"on": True}, "plugins_breaking": 2,
                                    "plugins": [{"plugin": "A.esp", "problems": {"overrides": 3}}, {"plugin": "B.esp", "problems": {"moved": 1}}],
                                    "dyndolod_workarounds": {"likely_active": False}}})
        check("mothreport: Large references line, amber when nothing hides the bugs",
              ll_ == ["Large references: 2 plugins break them, worst A.esp (3), B.esp (1)"] and [i.level for i in il_] == ["amber"])
        il_, ll_ = MRL_.full_lines({"check_large_refs": {"system": {"on": True}, "plugins_breaking": 1, "plugins": [{"plugin": "A.esp", "problems": {"overrides": 3}}],
                                    "dyndolod_workarounds": {"likely_active": True}}})
        check("mothreport: with DynDOLOD's workarounds active, information only",
              il_ == [] and ll_ == ["Large references: 1 plugin breaks them, worst A.esp (3); DynDOLOD's workarounds look active"])
        for pn in ("LRBase.esm", "LRMod.esp", "LRMaster.esp", "LRList.esp", "LRCopy.esm"):
            org.pl.order.remove(pn); del org.pl.st[pn]; os.remove(org.plugin_files.pop(pn))
        # -- build_patch --
        pbase = ["PBase.esm"]
        add_plugin("PBase.esm", rec_plugin([], [
            (b"NPC_", 0x00000100, [(b"EDID", z("Kayd")), (b"AIDT", b"\x01" * 20), (b"PKID", fid(0x00000900)), (b"PKID", fid(0x00000901)), (b"TINI", b"\x01\x00")]),
            (b"SNDR", 0x00000200, [(b"EDID", z("Sfx")), (b"ANAM", z("a.wav")), (b"ANAM", z("b.wav"))])]))
        add_plugin("PFix.esp", rec_plugin(pbase, [
            (b"NPC_", 0x00000100, [(b"EDID", z("Kayd")), (b"AIDT", b"\x02" * 20), (b"PKID", fid(0x00000902)), (b"PKID", fid(0x00000903)), (b"TINI", b"\x02\x00")]),
            (b"SNDR", 0x00000200, [(b"EDID", z("Sfx")), (b"ANAM", z("c.wav")), (b"ANAM", z("d.wav"))])]), pbase)
        add_plugin("PWin.esp", rec_plugin(pbase, [
            (b"NPC_", 0x00000100, [(b"EDID", z("Kayd")), (b"DESC", z("win")), (b"AIDT", b"\x01" * 20), (b"PKID", fid(0x00000900)), (b"PKID", fid(0x00000901)), (b"TINI", b"\x01\x00")]),
            (b"SNDR", 0x00000200, [(b"EDID", z("Sfx")), (b"ANAM", z("a.wav")), (b"ANAM", z("b.wav"))])]), pbase)
        ini = os.path.join(tmp, "ModOrganizer.ini"); ini_saved = open(ini).read()
        xe = os.path.join(tmp, "xedit"); es = os.path.join(xe, "Edit Scripts")
        with open(ini, "w") as f: f.write("[customExecutables]\nsize=0\n")
        e,t = call("build_patch", {"name": "Test Patch", "winners": ["PWin.esp"]})
        check("build_patch: no xEdit executable configured is an error", e and "No xEdit executable" in t)
        with open(ini, "w") as f: f.write(ini_saved)
        e,t = call("build_patch", {"name": "Test Patch", "winners": ["PWin.esp"]})
        check("build_patch: no xEdit folder is an error, nothing written", e and "xEdit" in t and not os.path.exists(es))
        os.makedirs(es)
        with open(ini, "w") as f:
            f.write(ini_saved.replace("H:/Tools/SSEEdit/SSEEdit.exe", xe.replace("\\", "/") + "/SSEEdit.exe"))
        e,t = call("build_patch", {"name": "Test Patch"})
        check("build_patch needs winners", e and "winners" in t)
        e,t = call("build_patch", {"name": "..\\evil", "winners": ["PWin.esp"]})
        check("build_patch refuses a name with path characters", e and not os.listdir(es))
        bad_names = []
        for nm in ("a/b", "c:d", "", "last", "NUL", "X.esm"):
            e,t = call("build_patch", {"name": nm, "winners": ["PWin.esp"]})
            if not e: bad_names.append(nm)
        check("build_patch refuses slashes, colons, empty, reserved and non-.esp names", bad_names == [] and not os.listdir(es))
        e,t = call("build_patch", {"name": "Test Patch.esp", "winners": ["PWin.esp"]}); r = json.loads(t) if not e else {}
        plan_f = os.path.join(es, "mo2-mcp", "Test Patch.txt")
        check("build_patch: one record planned, the list with no path skipped",
              not e and r["patch"] == "Test Patch.esp" and r["records"] == 1 and r["by_winner"] == {"PWin.esp": 1}
              and [(x["field"], x["winner"]) for x in r["skipped"]] == [("ANAM", "PWin.esp")]
              and r["examples"] == ["pbase.esm|000100|PWin.esp|Kayd|AIDT=PFix.esp|Packages=PFix.esp|Tint Layers=PFix.esp"])
        check("build_patch: face data of an NPC without FaceGen comes back", "kept" not in r)
        script_f = os.path.join(es, "Step - Apply Patch Plan.pas")
        check("build_patch writes the plan, last.txt and the script",
              os.path.isfile(plan_f) and open(plan_f, encoding="utf-8-sig").read().startswith("# mo2-mcp patch plan 1|Test Patch.esp")
              and open(os.path.join(es, "mo2-mcp", "last.txt"), "rb").read() == b"\xef\xbb\xbfTest Patch\r\n"
              and open(plan_f, "rb").read(3) == b"\xef\xbb\xbf"  # xEdit reads text without a BOM as ANSI/UTF-16
              and open(script_f).readline().startswith("{ mo2-mcp: Step - Apply Patch Plan"))
        e,t = call("build_patch", {"name": "Test Patch", "winners": ["PWin.esp"]})
        check("build_patch won't replace a plan without overwrite", e and "overwrite" in t)
        open(script_f, "w").write("{ someone else's script }\n")
        e,t = call("build_patch", {"name": "Other", "winners": ["PWin.esp"]})
        check("build_patch won't replace a script it didn't write", e and not os.path.exists(os.path.join(es, "mo2-mcp", "Other.txt")))
        os.remove(script_f)
        e,t = call("build_patch", {"name": "Test Patch", "winners": ["PWin.esp"], "overwrite": True})
        check("build_patch overwrite replaces the plan and writes the script again", not e and os.path.isfile(script_f))
        e,t = call("build_patch", {"name": "Test Patch", "verify": True}); r = json.loads(t) if not e else {}
        check("build_patch verify: patch not active", not e and r["ok"] is False and r["problems"][0]["problem"] == "patch not active")
        check("build_patch verify: a patch MO2 doesn't list yet: the next step is saving it where MO2 sees it, not switching it on",
              "isn't in MO2's plugin list" in " ".join(r.get("next_steps", [])) and "Switch on" not in " ".join(r.get("next_steps", [])))
        def patch_rec(aidt):
            return rec_plugin(pbase, [(b"NPC_", 0x00000100, [(b"EDID", z("Kayd")), (b"DESC", z("win")), (b"AIDT", aidt),
                                                             (b"PKID", fid(0x00000902)), (b"PKID", fid(0x00000903)), (b"TINI", b"\x02\x00")])])
        add_plugin("Test Patch.esp", patch_rec(b"\x02" * 20), pbase)
        e,t = call("build_patch", {"name": "Test Patch", "verify": True}); r = json.loads(t) if not e else {}
        check("build_patch verify: a correct patch", not e and r["ok"] is True and r["records_checked"] == 1 and r["problems"] == []
              and "next_steps" not in r)
        org.pl.st["Test Patch.esp"] = mobase.PluginState.INACTIVE
        e,t = call("build_patch", {"name": "Test Patch", "verify": True}); r = json.loads(t) if not e else {}
        check("build_patch verify: a listed patch that is switched off: the one step owed is switching it on",
              not e and r.get("next_steps") == ["Switch on 'Test Patch.esp' in the plugin list (set_plugins_enabled), then verify again."])
        org.pl.st["Test Patch.esp"] = mobase.PluginState.ACTIVE
        org.pl.order.remove("Test Patch.esp"); org.pl.order.insert(org.pl.order.index("PWin.esp"), "Test Patch.esp")
        e,t = call("build_patch", {"name": "Test Patch", "verify": True}); r = json.loads(t) if not e else {}
        check("build_patch verify: a patch that loads before a winner it fixes: the step owed is moving it below that plugin",
              not e and any("below 'PWin.esp'" in x for x in r.get("next_steps", []))
              and not any("Switch on" in x for x in r.get("next_steps", [])))
        org.pl.order.remove("Test Patch.esp"); org.pl.order.append("Test Patch.esp")
        add_plugin("PNew.esp", rec_plugin(pbase, [(b"NPC_", 0x00000100, [(b"EDID", z("Kayd")), (b"DESC", z("new"))]),
                                                  (b"MISC", 0x00000300, [(b"EDID", z("Extra"))])]), pbase)
        org.pl.order.remove("Test Patch.esp"); org.pl.order.append("Test Patch.esp")
        e,t = call("build_patch", {"name": "Test Patch", "verify": True}); r = json.loads(t) if not e else {}
        check("build_patch verify: a plugin between the winner and the patch is reported",
              not e and r["ok"] is False and {"record": "NPC_ Kayd [pbase.esm:000100]", "problem": "also changed after the winner by PNew.esp"} in r["problems"])
        org.pl.order.remove("PNew.esp"); del org.pl.st["PNew.esp"]; os.remove(org.plugin_files.pop("PNew.esp"))
        with open(org.plugin_files["Test Patch.esp"], "wb") as f:
            f.write(rec_plugin(pbase, [(b"MISC", 0x00000300, [(b"EDID", z("Extra"))])]))
        e,t = call("build_patch", {"name": "Test Patch", "verify": True}); r = json.loads(t) if not e else {}
        check("build_patch verify: a record missing in the patch and an extra one",
              not e and {"record": "NPC_ Kayd [pbase.esm:000100]", "problem": "missing in patch"} in r["problems"]
              and {"record": "[pbase.esm:000300]", "problem": "extra record"} in r["problems"])
        with open(org.plugin_files["Test Patch.esp"], "wb") as f: f.write(patch_rec(b"\x03" * 20))
        e,t = call("build_patch", {"name": "Test Patch", "verify": True}); r = json.loads(t) if not e else {}
        check("build_patch verify: a field that differs from the plan",
              not e and r["ok"] is False and r["problems"] == [{"record": "NPC_ Kayd [pbase.esm:000100]", "problem": "differs",
                                                                "field": "AIDT", "expected_from": "PFix.esp"}])
        with open(ini, "w") as f: f.write(ini_saved)
        shutil.rmtree(xe)
        for pn in ("PBase.esm", "PFix.esp", "PWin.esp", "Test Patch.esp"):
            org.pl.order.remove(pn); del org.pl.st[pn]; os.remove(org.plugin_files.pop(pn))
        # -- generated output out of date? --
        T0 = time.time() + 100000  # in the future, so files from earlier tests are older
        def add_mod(name, files, active=True):
            root = os.path.join(org.modsPath(), name)
            for rel, (content, age) in files.items():
                path = os.path.join(root, *rel.split("/")); os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f: f.write(content if isinstance(content, bytes) else content.encode())
                os.utime(path, (T0 + age, T0 + age))
            org.ml.order.append(name); org.ml.mods[name] = Mod(name, root)
            if active: org.ml.active.add(name)
        add_mod("Pandora_Output", {"meshes/animationdatasinglefile.txt": ("x", 0), "Engine.log": ("ok", 1),
                                   "Pandora_Engine/ActiveMods.json": ('[{"code":"isffr","active":true,"priority":1},'
                                                                      '{"code":"oldp","active":true,"priority":2}]', 0)})
        add_mod("Ice Skating", {"Nemesis_Engine/mod/isffr/info.ini": ("name=Ice skating fixed\nauthor=x\n", -500)})
        add_mod("New Behavior", {"meshes/actors/character/behaviors/0_master.hkx": ("b", 1000),
                                 "Nemesis_Engine/mod/newp/info.ini": ("name=New Patch\n", 1000)})
        add_mod("OAR Anims", {"meshes/actors/character/animations/OpenAnimationReplacer/a/x.hkx": ("a", 1000)})
        add_mod("Step - TexGen_Output", {"textures/lod/rock.dds": ("t", 500)})
        add_mod("Step - DynDOLOD_Output", {"DynDOLOD.esp": (plugin_bytes(["Skyrim.esm", "Gone.esp"], []), 0),
                                           "meshes/lod/x.nif": ("m", 0)})
        add_mod("Tex Mod", {"textures/rocks/rock.dds": ("r", 1100), "textures/rocks/old.dds.mohidden": ("h", 9000),
                            "textures/effects/fx.dds": ("e", 1100)})
        add_mod("Late Plugin", {"Late.esp": (plugin_bytes(["Skyrim.esm"], [(b"WRLD", 0x01000800)]), 2000)})
        add_mod("Quest Plugin", {"Quest.esp": (plugin_bytes(["Skyrim.esm"], [(b"QUST", 0x01000800)]), 2000),
                                 "Occlusion.esp": (plugin_bytes(["Skyrim.esm"], [(b"WRLD", 0x01000801)]), 2000)})
        add_mod("Disabled Tex", {"textures/lod/z.dds": ("z", 3000)}, active=False)
        add_mod("xEdit_Output", {"SSEEdit Cache/x.refcache": ("c", 4000)})
        for pname in ("DynDOLOD.esp", "Late.esp"):
            org.pl.order.append(pname); org.pl.st[pname] = mobase.PluginState.ACTIVE
        org.pl.origins = {"DynDOLOD.esp": "Step - DynDOLOD_Output"}
        with open(os.path.join(org.profilePath(), "modlist.txt"), "w") as f: f.write("+x\n")
        os.utime(os.path.join(org.profilePath(), "modlist.txt"), (T0 + 3000, T0 + 3000))
        e,t = call("check_outputs"); r=json.loads(t)
        by = {x["mod"]: x for x in r.get("outputs", [])}
        check("check_outputs finds and orders outputs, skips unknown ones",
              not e and [x["mod"] for x in r["outputs"] if x["mod"]!="TexGen Output"]==["Step - TexGen_Output","Step - DynDOLOD_Output","Pandora_Output"]
              and {"mod":"xEdit_Output","why":"not recognized as Pandora, PGPatcher, xLODGen, TexGen, DynDOLOD, lodlite, PenguLOD or AnvilLOD output"} in r["not_checked"])
        pa = by["Pandora_Output"]
        check("Pandora: behavior files and patches, not plain animations",
              pa["made_by"]=="Pandora" and pa["verdict"]=="out of date: rerun Pandora"
              and [c["mod"] for c in pa["changed_mods"]]==["New Behavior"] and pa["changed_mods"][0]["files"]==2
              and pa["patches_in_last_run"]==["Ice skating fixed","oldp"] and pa["patches_gone"]==["oldp"]
              and pa["patches_not_in_last_run"]==[{"patch":"New Patch","mod":"New Behavior"}]
              and pa["profile_saved_after"]==["modlist.txt"])
        dy = by["Step - DynDOLOD_Output"]
        check("DynDOLOD: newer TexGen output and plugin, missing master, plugins after it",
              dy["verdict"]=="out of date: rerun DynDOLOD"
              and sorted(c["mod"] for c in dy["changed_mods"])==["Late Plugin","Step - TexGen_Output"]
              and dy["reasons"][1]=="DynDOLOD.esp needs master(s) that are not enabled: Gone.esp"
              and dy["plugins"]==[{"plugin":"DynDOLOD.esp","missing_masters":["Gone.esp"],"plugins_loading_after":["Late.esp"]}])
        tg = by["Step - TexGen_Output"]
        check("TexGen: texture mod newer, hidden files and disabled mods ignored, DynDOLOD output not counted",
              [c["mod"] for c in tg["changed_mods"]]==["Tex Mod"] and tg["changed_mods"][0]["examples"]==["textures/rocks/rock.dds"])
        e,t = call("check_outputs", {"names":["step - texgen_output"]}); r=json.loads(t)
        check("plugin top-level groups are read", __import__("mo2_mcp.espm", fromlist=["x"]).read_plugin(
              os.path.join(org.modsPath(), "Quest Plugin", "Quest.esp")).top_groups == {"QUST"})
        check("check_outputs with a name checks just that mod", [x["mod"] for x in r["outputs"]]==["Step - TexGen_Output"])
        os.utime(os.path.join(org.modsPath(), "Tex Mod", "textures", "rocks", "rock.dds"), (T0 - 10, T0 - 10))
        os.utime(os.path.join(org.profilePath(), "modlist.txt"), (T0 - 10, T0 - 10))
        e,t = call("check_outputs", {"names":["Step - TexGen_Output"]}); r=json.loads(t)
        check("check_outputs: up to date", r["outputs"][0]["verdict"]=="up to date" and "changed_mods" not in r["outputs"][0])
        # -- how the LOD outputs fit together (t46) --
        dyn_ = os.path.join(org.modsPath(), "Step - DynDOLOD_Output")
        def put_(root_, rel_, age_=0):
            path_ = os.path.join(root_, *rel_.split("/")); os.makedirs(os.path.dirname(path_), exist_ok=True)
            open(path_, "wb").write(b"x"); os.utime(path_, (T0 + age_, T0 + age_))
        put_(dyn_, "textures/lod/rock.dds"); put_(dyn_, "meshes/terrain/tamriel/objects/tamriel.4.0.0.bto")
        r = json.loads(call("check_outputs")[1])
        check("check_outputs lod_setup: TexGen below DynDOLOD sharing a file is fine", "lod_setup" not in r)
        org.ml.order.remove("Step - TexGen_Output"); org.ml.order.append("Step - TexGen_Output")
        r = json.loads(call("check_outputs")[1])
        check("check_outputs lod_setup: TexGen output winning over DynDOLOD output, with the file they share",
              r.get("lod_setup") == [{"problem": "Step - TexGen_Output (TexGen) wins over Step - DynDOLOD_Output (DynDOLOD)",
                                      "mods": ["Step - TexGen_Output", "Step - DynDOLOD_Output"],
                                      "fix": "Move Step - TexGen_Output above Step - DynDOLOD_Output in the mod list: DynDOLOD "
                                             "is made from TexGen's files and should win them.",
                                      "shared_lod_files": 1, "wins_them": "Step - TexGen_Output", "examples": ["textures/lod/rock.dds"]}])
        org.ml.order.remove("Step - TexGen_Output"); org.ml.order.insert(org.ml.order.index("Step - DynDOLOD_Output"), "Step - TexGen_Output")
        add_mod("ck_output", {"Scripts/QF_Test_01000D62.pex": ("p", 0), "DialogueViews/01000D67.xml": ("<x/>", 0)})
        os.makedirs(os.path.join(org.modsPath(), "ck_output", "textures", "terrain", "Tamriel", "Trees"))  # the CK leaves these empty
        r = json.loads(call("check_outputs")[1])
        check("check_outputs: empty LOD folders (the Creation Kit leaves textures/terrain/Tamriel/Trees behind) don't make a mod a TexGen output",
              "ck_output" not in [x["mod"] for x in r["outputs"]] and {"mod": "ck_output", "why": "not recognized as Pandora, PGPatcher, xLODGen, "
              "TexGen, DynDOLOD, lodlite, PenguLOD or AnvilLOD output"} in r["not_checked"])
        org.ml.order.remove("ck_output"); org.ml.active.discard("ck_output")
        add_mod("lodlite - Output", {"lodlite/Tamriel.ring": ("r", 0), "meshes/terrain/tamriel/objects/tamriel.4.0.0.bto": ("o", 0)})
        add_mod("PenguLOD - Terrain", {"meshes/terrain/tamriel/tamriel.4.0.0.btr": ("t", 0)}, active=False)
        r = json.loads(call("check_outputs")[1]); by = {x["mod"]: x for x in r["outputs"]}
        ls_ = r.get("lod_setup", [{}])[0]
        check("check_outputs: lodlite is recognized, rebuilds itself, and isn't out of date",
              by["lodlite - Output"]["made_by"] == "lodlite (EasyLod)" and by["lodlite - Output"]["verdict"] == "rebuilds itself before each game start"
              and "changed_mods" not in by["lodlite - Output"] and by["PenguLOD - Terrain"]["made_by"] == "PenguLOD")
        check("check_outputs lod_setup: lodlite with DynDOLOD's system enabled, who wins the shared file, and the fix",
              ls_.get("problem") == "two LOD systems are enabled: TexGen/DynDOLOD/xLODGen and lodlite"
              and ls_.get("overlaps") == [{"mods": ["Step - DynDOLOD_Output", "lodlite - Output"], "shared_lod_files": 1,
                                           "wins_them": "lodlite - Output", "examples": ["meshes/terrain/tamriel/objects/tamriel.4.0.0.bto"]}]
              and "Step - TexGen_Output, Step - DynDOLOD_Output off (and DynDOLOD.esm" in ls_.get("fix", "") and len(r["lod_setup"]) == 1)
        org.ml.active.discard("lodlite - Output"); org.pl.origins = {"DynDOLOD.esp": "Old DynDOLOD Output"}
        dy = {x["mod"]: x for x in json.loads(call("check_outputs")[1])["outputs"]}["Step - DynDOLOD_Output"]
        check("check_outputs: DynDOLOD.esp in use from another (older) output",
              any("the game uses DynDOLOD.esp from Old DynDOLOD Output" in x for x in dy["reasons"])
              and dy["plugins"][0]["copy_in_use_from"] == "Old DynDOLOD Output")
        org.pl.origins = {}; org.pl.st["DynDOLOD.esp"] = mobase.PluginState.INACTIVE
        dy = {x["mod"]: x for x in json.loads(call("check_outputs")[1])["outputs"]}["Step - DynDOLOD_Output"]
        check("check_outputs: DynDOLOD.esp switched off while its output is on",
              any(x == "DynDOLOD.esp is switched off in the plugin list, but this output's LOD needs it" for x in dy["reasons"]))
        org.pl.st["DynDOLOD.esp"] = mobase.PluginState.ACTIVE; org.pl.origins = {"DynDOLOD.esp": "Step - DynDOLOD_Output"}
        for n_ in ("lodlite - Output", "PenguLOD - Terrain"):
            org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_); shutil.rmtree(os.path.join(org.modsPath(), n_))
        for rel_ in ("textures/lod/rock.dds", "meshes/terrain/tamriel/objects/tamriel.4.0.0.bto"):
            os.remove(os.path.join(dyn_, *rel_.split("/")))
        shutil.rmtree(os.path.join(dyn_, "meshes", "terrain"))
        ri_, rl_ = __import__("mo2_mcp.mothreport", fromlist=["x"]).full_lines({"check_outputs": {"outputs": [{"mod": "A", "verdict": "up to date"}],
                                                      "lod_setup": [{"problem": "two LOD systems are enabled: X and Y", "fix": "Keep one."}]}})
        check("mothreport: a LOD setup problem is an amber item and counted in the Outputs line",
              rl_ == ["Outputs: all 1 up to date; 1 LOD setup problem"]
              and [(i.level, i.text) for i in ri_] == [("amber", "LOD: two LOD systems are enabled: X and Y. Keep one.")])
        # -- the game's own folder --
        from mo2_mcp import gamefolder as GF_
        from fixtures import make_versioned_pe as mvp_
        GF_.FILE = os.path.join(tmp, "gf", "game-folder.json")
        gd_ = os.path.join(tmp, "game"); dd_ = os.path.join(tmp, "gamedata")
        os.makedirs(gd_, exist_ok=True); os.makedirs(dd_, exist_ok=True)
        made_ = [mvp_(os.path.join(gd_, "SkyrimSE.exe"), file_version="1.6.1170.0")]
        for n_ in ("skse64_loader.exe", "skse64_1_6_1170.dll", "mystery.dll"):
            made_.append(os.path.join(gd_, n_)); open(made_[-1], "wb").write(b"x")
        made_.append(os.path.join(dd_, "Stray.esp")); open(made_[-1], "wb").write(b"x")
        try:
            e,t = call("check_game_folder"); r=json.loads(t)
            print("check_game_folder:", t[:600])
            check("check_game_folder: the game folder, its version, groups, attention and the real Data folder",
                  not e and os.path.samefile(r["game_folder"], gd_) and r["game_version"] == "1.6.1170"
                  and any(x["name"] == "skse64_1_6_1170.dll" for x in r["groups"]["SKSE"])
                  and any("mystery.dll" in a for a in r["attention"]) and any("Stray.esp" in a for a in r["attention"])
                  and not any(a.startswith("SKSE") for a in r["attention"])
                  and any(x["name"] == "Stray.esp" for x in r["data_folder"]["outside_mo2"]))
            check("check_game_folder: the first check says so, and is remembered",
                  r["changes_since"] == {"first_check": True} and GF_.load(gd_) is not None and "reads only" in r["note"].lower())
            made_.append(os.path.join(gd_, "dxgi.dll")); open(made_[-1], "wb").write(b"x")
            r = json.loads(call("check_game_folder", {"remember": False})[1])
            check("check_game_folder: what was added since the last check; remember=false keeps the old check",
                  r["changes_since"]["added"] == ["dxgi.dll"] and "since" in r["changes_since"]
                  and json.loads(call("check_game_folder")[1])["changes_since"]["added"] == ["dxgi.dll"])
            mvp_(os.path.join(gd_, "SkyrimSE.exe"), file_version="1.6.1179.0")
            r = json.loads(call("check_game_folder")[1])
            check("check_game_folder: a game update since the last check needs attention, and so does SKSE no longer fitting",
                  any("1.6.1170" in a and "1.6.1179" in a and "since the last check" in a for a in r["attention"])
                  and any(a.startswith("SKSE") for a in r["attention"]))
        finally:
            for f_ in made_:
                if os.path.exists(f_): os.remove(f_)
            GF_.FILE = None
        # -- the Moth Report --
        from mo2_mcp import mothreport as MR_
        GF_.FILE = os.path.join(tmp, "gf-report", "game-folder.json")
        st_file_ = os.path.join(org.profilePath(), MR_.STATE_FILE)
        ow_file_ = os.path.join(org.overwritePath(), "left-behind.txt")
        mast0_ = dict(org.pl.mast)
        try:
            if os.path.exists(st_file_): os.remove(st_file_)
            ap_ = next(p_ for p_ in org.pl.order if org.pl.st[p_] == mobase.PluginState.ACTIVE and p_.endswith(".esp"))
            org.pl.mast[ap_] = ["Gone.esm"]
            open(ow_file_, "w").write("x")
            e,t = call("moth_report"); r=json.loads(t)
            print(r["text"])
            check("moth_report: a missing master makes it red, files in Overwrite need you, and it is the first report",
                  not e and r["verdict"] == "red" and r["text"].startswith("THE MOTH REPORT — Step — ")
                  and "🔴 Don't play yet." in r["text"] and f"{ap_} needs Gone.esm, which is missing" in r["text"]
                  and "1 file waits in Overwrite" in r["text"] and MR_.FIRST in r["text"] and r["first_report"] is True)
            check("moth_report: MO2's own notices about Overwrite and missing masters aren't said twice",
                  "MO2 says: Files in Overwrite" not in r["text"] and "MO2 says: Missing master" not in r["text"])
            check("moth_report: the state and the text are saved in the profile folder",
                  os.path.isfile(st_file_) and r["saved"] == os.path.join(org.profilePath(), MR_.TEXT_FILE)
                  and open(r["saved"], encoding="utf-8").read() == r["text"])
            org.ml.active.discard("Address Library"); org.pl.mast = dict(mast0_); os.remove(ow_file_)
            before_ = open(st_file_, encoding="utf-8").read()
            r = json.loads(call("moth_report", {"remember": False})[1])
            check("moth_report: what changed since the last report; remember=false saves nothing",
                  "1 mod switched off: Address Library" in r["text"] and "Gone.esm" not in r["text"] and "saved" not in r
                  and open(st_file_, encoding="utf-8").read() == before_)
            org.read_only = True
            r = json.loads(call("moth_report")[1])
            check("moth_report: with read_only on it answers but saves nothing", "saved" not in r and open(st_file_, encoding="utf-8").read() == before_
                  and "1 mod switched off: Address Library" in r["text"])
            gf_before_ = GF_.load(os.path.join(tmp, "game"))
            json.loads(call("check_game_folder")[1])
            check("check_game_folder: with read_only on it doesn't remember the check either", GF_.load(os.path.join(tmp, "game")) == gf_before_)
            org.read_only = False
            r = json.loads(call("moth_report")[1])
            r2 = json.loads(call("moth_report")[1])
            r3 = json.loads(call("moth_report", {"full": True, "remember": False})[1])
            print(r3["text"])
            check("moth_report: full=true adds The Full Moth Report, one line per check, and keeps the changes since the last saved report",
                  "\nThe Full Moth Report\n" in r3["text"] and r3["text"].count("\n  • ") >= 10 and "Shall the moths" not in r3["text"]
                  and "  • Shared cells: " in r3["text"]
                  and "Nothing has changed." in r3["text"] and r3["full"] is True)
            check("moth_report: after a saved report, the next one says nothing has changed",
                  "1 mod switched off: Address Library" in r["text"] and "Nothing has changed." in r2["text"] and r2["first_report"] is False)
            # the window
            from mo2_mcp import reportui as RU_
            from PyQt6.QtWidgets import QToolBar, QPushButton as QPB_
            QPT_ = RU_.ReportView
            sample_ = ("THE MOTH REPORT — Step <Guide> — 2026-12-05 13:04\n\n🟡 Play, but read this first.\n\nWhat needs you\n"
                       "  🟡 A & B\n\nWhat has changed since your last report (2026-12-03 17:59)\n  • 1 mod moved\n\n"
                       "The build\n  4 of 6 mods on · game 1.7.104\n\nShall the moths look deeper? Ask for The Full Moth Report (it takes a few minutes).\n")
            dark_, light_ = RU_.report_html(sample_, dark=True), RU_.report_html(sample_, dark=False)
            check("Moth Report window: the report is drawn with a coloured verdict band, gold headings, the time apart and "
                  "the offer muted; text is escaped; a light theme gets its own colours; other text is shown as it is",
                  "Step &lt;Guide&gt; · 2026-12-05 13:04" in dark_ and RU_.COLOURS["amber"][0] in dark_
                  and RU_.COLOURS["heading"][0] in dark_ and ">What needs you<" in dark_ and ">What has changed since your last report " in dark_
                  and "(2026-12-03 17:59)</span>" in dark_ and "A &amp; B" in dark_ and "<li" in dark_ and "font-style:italic" in dark_
                  and RU_.COLOURS["amber"][1] in light_ and RU_.COLOURS["amber"][0] not in light_
                  and "THE MOTH REPORT" not in dark_ and "The moths are reading" in RU_.report_html(RU_.READING))
            def wait_text_(want, secs=120):
                end_ = time.time() + secs
                while time.time() < end_:
                    txt_ = plug._invoker.invoke(lambda: plug._report_window.findChild(QPT_, "reportText").toPlainText()
                                                if plug._report_window is not None else "")
                    if want in txt_: return txt_
                    time.sleep(0.2)
                return txt_
            plug._invoker.invoke(plug.show_report)
            first_ = plug._invoker.invoke(lambda: plug._report_window.findChild(QPT_, "reportText").toPlainText())
            got_ = wait_text_("THE MOTH REPORT")
            buttons_ = plug._invoker.invoke(lambda: {b.objectName(): (b.text(), b.isEnabled()) for b in plug._report_window.findChildren(QPB_)})
            check("Moth Report window: opens at once with a waiting line, then shows the report; Full can be asked for",
                  "The moths are reading your build" in first_ and got_.startswith("THE MOTH REPORT — Step")
                  and buttons_.get("fullButton") == ("The Full Moth Report", True) and "copyButton" in buttons_ and "closeButton" in buttons_
                  and plug._invoker.invoke(lambda: plug._report_window.windowTitle()) == "The Moth Report")
            opened_ = []; ou0_ = RU_.open_url; RU_.open_url = lambda u_: opened_.append(u_.toString()) or True
            try:
                plug._invoker.invoke(lambda: plug._report_window.findChild(QPB_, "modmapperButton").click())
            finally:
                RU_.open_url = ou0_
            check("Moth Report window: Open Modmapper opens modmapper.com, the mods folder and this profile's folder, with the steps",
                  len(opened_) == 3 and opened_[0] == "https://modmapper.com/" and opened_[1].rstrip("/").endswith("/mods")
                  and opened_[2].startswith("file://") and opened_[2].rstrip("/").endswith("profiles/" + org.profile_name)
                  and "1. drag the mods folder" in plug._invoker.invoke(lambda: plug._report_window.findChild(QPB_, "modmapperButton").toolTip()))
            plug._invoker.invoke(lambda: plug._report_window.findChild(QPB_, "copyButton").click())
            check("Moth Report window: Copy puts the report on the clipboard",
                  plug._invoker.invoke(lambda: QApplication.clipboard().text()) == got_)
            plug._invoker.invoke(lambda: plug._report_window.findChild(QPB_, "fullButton").click())
            mid_ = plug._invoker.invoke(lambda: plug._report_window.findChild(QPT_, "reportText").toPlainText())
            done_ = wait_text_("\nThe Full Moth Report\n", 600)
            check("Moth Report window: The Full Moth Report says the moths look deeper, then replaces the offer with its section",
                  "The moths are looking deeper" in mid_ and "\nThe Full Moth Report\n" in done_ and "Shall the moths" not in done_
                  and plug._invoker.invoke(lambda: plug._report_window.findChild(QPB_, "fullButton").isEnabled()) is False)
            w1_ = plug._report_window
            plug._invoker.invoke(plug.show_report)
            check("Moth Report window: asking again while it is open brings the same window forward with a new report",
                  plug._report_window is w1_ and wait_text_("Shall the moths").startswith("THE MOTH REPORT"))
            def late_():
                w_ = plug._report_window; before_ = w_.text.toPlainText()
                w_._done(w_._made - 1, None, "AN OLD REPORT", "", False); return w_.text.toPlainText() == before_
            check("Moth Report window: a late answer for a report that was replaced is dropped", plug._invoker.invoke(late_))
            plug._invoker.invoke(lambda: plug._report_window.close())
            def toolbar_():
                mw_ = QMainWindow(); tb_ = QToolBar(mw_); tb_.setObjectName("toolBar"); mw_.addToolBar(tb_)
                hits_ = []
                a1_ = RU_.install_toolbar_button(mw_, lambda: hits_.append(1)); a2_ = RU_.install_toolbar_button(mw_, lambda: hits_.append(2))
                a1_.trigger()
                res_ = (a1_ is a2_, [a.objectName() for a in tb_.actions()].count("mothReportAction"), a1_.text(), hits_,
                        RU_.install_toolbar_button(QMainWindow(), lambda: None))
                mw_.deleteLater(); return res_
            same_, n_, txt_, hits_, none_ = plug._invoker.invoke(toolbar_)
            check("Moth Report: one moth button in MO2's toolbar (added once), it opens the report; no toolbar, no button",
                  same_ and n_ == 1 and txt_ == "Moth Report" and hits_ == [1] and none_ is None)
            from mo2_mcp import ReportTool as RT_
            rt_ = RT_(plug)
            check("Moth Report: its own entry in MO2's Tools menu, belonging to Moth Priest",
                  rt_.displayName() == "Moth Report" and rt_.master() == "Moth Priest" and rt_.name() == "Moth Priest report")
        finally:
            org.ml.active.add("Address Library"); org.pl.mast = mast0_; org.read_only = False
            if os.path.exists(ow_file_): os.remove(ow_file_)
            GF_.FILE = None
        # -- Community Shaders --
        e,t = call("check_community_shaders"); r=json.loads(t)
        check("CS check without CS installed", not e and r["core"]["mod"] is None and r["features"]==[]
              and r["core"]["log"].startswith("not found"))
        add_mod("CS Old", {"SKSE/Plugins/CommunityShaders.dll": ("old", 0)}, active=False)
        add_mod("CS Core", {"SKSE/Plugins/CommunityShaders.dll": ("dll", 0),
                            "Shaders/Features/Alpha.ini": ("[Info]\nVersion = 1-2-0\n", 0),
                            "Shaders/Features/Beta.ini": ("[Info]\nVersion = 2-0-0\n", 0),
                            "Shaders/Features/Zed.ini": ("[Info]\nVersion = 0-1-0\n", 0)})
        add_mod("Beta Old", {"Shaders/Features/Beta.ini": ("[Info]\nVersion = 1-0-0\n", 0)})
        add_mod("Gamma", {"Shaders/Features/Gamma.ini": ("[Info]\nVersion = 1-0-0\n", 0)})
        os.makedirs(os.path.join(org.overwritePath(), "ShaderCache", "Lighting"), exist_ok=True)
        open(os.path.join(org.overwritePath(), "ShaderCache", "Lighting", "x.bin"), "w").close()
        with open(os.path.join(tmp, "docs", "SKSE", "CommunityShaders.log"), "w") as f:
            f.write("[12:51:51.197] [6896 ] [I] CommunityShaders v2-0-0-0\n"
                    "[12:51:51.197] [6896 ] [I] Community Shaders 2.0.0 | branch: dev\n"
                    "[12:51:51.263] [6896 ] [W] 5 old-format override file(s) in CommunityShaders/Overrides are not compatible anymore.\n"
                    "[12:51:51.282] [6896 ] [I] Alpha.ini 1-2-0 successfully loaded\n"
                    "[12:51:51.282] [6896 ] [I] Beta.ini 1-0-0 successfully loaded\n"
                    "[12:51:51.282] [6896 ] [I] Delta.ini failed to load, feature disabled\n"
                    "[12:51:51.300] [6896 ] [I] Feature 'Epsilon' is disabled at boot.\n"
                    "[12:51:51.300] [6896 ] [W] Zed 0-1-0 is an old feature version, required: 1-0-0\n")
        e,t = call("check_community_shaders"); r=json.loads(t)
        by = {x["feature"]: x for x in r["features"]}
        check("CS core DLL: winner and other copies",
              not e and r["core"]["mod"]=="CS Core" and r["core"]["log_version"]=="2-0-0-0"
              and [(c["mod"], c["mod_enabled"], c.get("wins", False)) for c in r["core"]["dll_copies"]]==[("CS Old",False,False),("CS Core",True,True)])
        check("CS features: versions, winners, override of the core's version",
              by["Alpha"]=={"feature":"Alpha","mod":"CS Core","version":"1-2-0","last_start":"loaded"}
              and by["Beta"]["mod"]=="Beta Old" and by["Beta"]["version"]=="1-0-0"
              and by["Beta"]["other_copies"]==[{"mod":"CS Core","version":"2-0-0"}] and "overrides the version" in by["Beta"]["problem"]
              and by["Gamma"]["last_start"].startswith("not in the log"))
        check("CS log statuses: not installed, disabled at boot, old version",
              by["Delta"]=={"feature":"Delta","last_start":"not installed"} and by["Epsilon"]["last_start"]=="disabled at boot"
              and by["Zed"]["last_start"]=="not loaded" and "old feature version" in by["Zed"]["problem"]
              and r["summary"]=={"features":6,"loaded_last_start":2,"problems":2}
              and r["log_warnings"][0].startswith("[W] 5 old-format override"))
        check("CS shader cache found in Overwrite", r["shader_cache"][0]["mod"]=="(Overwrite)" and r["shader_cache"][0]["files"]==1)
        keys_ = list(r)
        check("CS shader cache: counted off MO2's GUI thread, kept before the settings, no internal key left in the answer",
              "_cache_todo" not in r and keys_.index("shader_cache") < keys_.index("settings")
              and {t_.name: t_ for t_ in plug._tools.tools()}["check_community_shaders"].main_thread is False)
        e,t = call("check_community_shaders", {"problems_only":True})
        check("CS problems_only", sorted(x["feature"] for x in json.loads(t)["features"])==["Beta","Zed"])
        # -- CS settings, presets and per-weather files (t37) --
        e,t = call("check_community_shaders"); r=json.loads(t)
        check("CS without a settings file: says CS writes it when something is changed in its menu",
              not e and "not found" in r["settings"]["note"] and r["presets"]==[] and r["weathers"]==[])
        cs_set_ = lambda base, active="": json.dumps({"Version": "2-0-0-0", "Disable at Boot": {"Epsilon": True, "Gamma": True, "Alpha": False},
                                                       "Presets": {"activePackId": active, "baselinePackIds": base},
                                                       "General": {"Enable Shaders": True, "Enable Disk Cache": False, "Language": "en"}})
        add_mod("SKSE Out", {"SKSE/Plugins/CommunityShaders/SettingsUser.json": (cs_set_(["GoneBase"]), 0),
                             "SKSE/Plugins/CommunityShaders/Weathers/0xB8F~Skyrim.esm.json": ("{}", 0),
                             "SKSE/Plugins/CommunityShaders/Weathers/0xB90~Skyrim.esm.json": ("{}", 0),
                             "SKSE/Plugins/CommunityShaders/Weathers/0x1~Gone.esp.json": ("{}", 0)})
        add_mod("Preset Pack", {"SKSE/Plugins/CommunityShaders/Presets/SkyPack/Sky Pack.json": (json.dumps(
            {"name": "Sky Pack", "type": "CS", "author": "A. Uthor", "version": "1.0.0", "csVersion": "2.1.0",
             "requiredFeatures": ["Alpha", "Omega"], "disableAtBoot": {"Alpha": False, "Beta": True}}), 0),
            "SKSE/Plugins/CommunityShaders/Presets/Base/Base.json": (json.dumps(
                {"name": "Base", "type": "Baseline", "author": "B", "version": "1.0.0", "csVersion": "2.0.0",
                 "requiredFeatures": ["Gamma"]}), 0)})
        e,t = call("check_community_shaders"); r=json.loads(t)
        pre_ = {x["id"]: x for x in r.get("presets", [])}
        check("CS settings: features off at boot, chosen presets, general switches and which mod holds the file",
              not e and r["settings"]["mod"]=="SKSE Out" and r["settings"]["off_at_boot"]==["Epsilon", "Gamma"]
              and r["settings"]["baseline"]==["GoneBase"] and r["settings"]["active"]==""
              and r["settings"]["general"]=={"Enable Shaders": True, "Enable Disk Cache": False, "Language": "en"}
              and r["settings"]["version"]=="2-0-0-0")
        check("CS presets: every installed preset with name, type, author, version, CS version, needs and winning mod",
              sorted(pre_)==["Base","SkyPack"] and pre_["SkyPack"]["name"]=="Sky Pack" and pre_["SkyPack"]["type"]=="CS"
              and pre_["SkyPack"]["author"]=="A. Uthor" and pre_["SkyPack"]["cs_version"]=="2.1.0"
              and pre_["SkyPack"]["requires"]==["Alpha","Omega"] and pre_["SkyPack"]["turns_off"]==["Beta"]
              and pre_["SkyPack"]["mod"]=="Preset Pack" and pre_["SkyPack"].get("chosen") is None)
        check("CS presets not chosen: their trouble is a note on the preset, not a problem",
              "Omega" in pre_["SkyPack"]["note"] and "2.1.0" in pre_["SkyPack"]["note"]
              and not any("Sky Pack" in p_ for p_ in r["problems"]))
        check("CS settings: a chosen baseline preset that isn't installed is a problem",
              any("GoneBase" in p_ and "isn't installed" in p_ for p_ in r["problems"]))
        check("CS per-weather files: counted by plugin, with whether the plugin is in the load order",
              r["weathers"]==[{"plugin": "Gone.esp", "files": 1, "in_load_order": False},
                              {"plugin": "Skyrim.esm", "files": 2, "in_load_order": True}])
        with open(os.path.join(org.ml.mods["SKSE Out"].absolutePath(), "SKSE", "Plugins", "CommunityShaders", "SettingsUser.json"), "w") as f_:
            f_.write(cs_set_(["Base"], "SkyPack"))
        e,t = call("check_community_shaders"); r=json.loads(t); pre_ = {x["id"]: x for x in r.get("presets", [])}
        check("CS chosen presets: marked; a missing feature, a feature off at boot and a newer CS than installed are problems",
              not e and pre_["SkyPack"]["chosen"]=="active" and pre_["Base"]["chosen"]=="baseline"
              and any("Sky Pack" in p_ and "Omega" in p_ and "isn't installed" in p_ for p_ in r["problems"])
              and any("Sky Pack" in p_ and "2.1.0" in p_ for p_ in r["problems"])
              and any("Base" in p_ and "Gamma" in p_ and "switched off" in p_ for p_ in r["problems"])
              and not any("GoneBase" in p_ for p_ in r["problems"]))
        with open(os.path.join(org.ml.mods["SKSE Out"].absolutePath(), "SKSE", "Plugins", "CommunityShaders", "SettingsUser.json"), "w") as f_:
            f_.write("{not json")
        e,t = call("check_community_shaders"); r=json.loads(t)
        check("CS settings file that can't be read: said, and the rest of the check still runs", not e and "error" in r["settings"]
              and len(r["presets"])==2)
        e,t = call("moth_report", {"remember": False}); mr_ = json.loads(t) if not e else {}
        check("Moth Report: a Community Shaders line under The build, and yellow for CS problems",
              not e and "Community Shaders 2-0-0-0:" in mr_["text"] and "features" in mr_["text"]
              and "Community Shaders:" in mr_["text"] and mr_["verdict"] in ("amber", "red"))
        with open(os.path.join(org.ml.mods["SKSE Out"].absolutePath(), "SKSE", "Plugins", "CommunityShaders", "SettingsUser.json"), "w") as f_:
            f_.write(cs_set_(["GoneBase"]))
        org.ml.active.discard("CS Core")
        e,t = call("check_community_shaders"); r=json.loads(t)
        check("CS half installed (feature files enabled, the DLL's mod switched off): still a problem",
              not e and "CommunityShaders.dll is not in any enabled mod." in r.get("problems", []))
        for n_ in ("Beta Old", "Gamma"): org.ml.active.discard(n_)
        e,t = call("check_community_shaders"); r=json.loads(t)
        check("CS switched off in this profile (its DLL only in switched-off mods): said once, no problems, "
              "and no features, presets or settings from other profiles",
              not e and "problems" not in r and r["summary"]=={"features":0,"loaded_last_start":0,"problems":0}
              and r["core"]["note"]=="Community Shaders isn't enabled in this profile (its DLL is only in switched-off mods)."
              and r["features"]==[] and r["presets"]==[] and r["weathers"]==[] and "settings" not in r
              and [c["mod"] for c in r["core"]["dll_copies"]]==["CS Old", "CS Core"])
        for n_ in ("CS Core", "Beta Old", "Gamma"): org.ml.active.add(n_)
        org.ml.active.discard("SKSE Out"); org.ml.active.discard("Preset Pack")  # later checks expect CS's files as before
        # -- tool logs --
        tools_dir = os.path.join(tmp, "tools")
        def put(rel, text, age=0):
            path = os.path.join(tools_dir, *rel.split("/")); os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f: f.write(text)
            t = time.time() - 1000 + age; os.utime(path, (t, t))
        put("DynDOLOD/DynDOLODx64.exe", "")
        put("DynDOLOD/Logs/DynDOLOD_SSE_log.txt", "DynDOLOD 3.0 starting session 2026-11-16 10:00:00\nold run line\n<Warning: old>\n"
            "DynDOLOD 3.0 starting session 2026-11-17 13:46:17\n[00:00] Using Data Path\n<Warning: Worldspace bounds larger>\n"
            "[27:55] Created a summary\n", 10)
        put("DynDOLOD/Logs/DynDOLOD_SSE_Debug_log.txt", "debug", 20)
        put("DynDOLOD/Summary/DynDOLOD_Summary_Index.html", "<html>")
        put("DynDOLOD/Summary/DynDOLOD_Summary_RootBlock.html", "<html>")
        put("DynDOLOD/bugreport.txt", "boom")
        put("xEdit/SSEEdit.exe", "")
        put("xEdit/SSEEditQuickAutoClean.exe", "")
        put("xEdit/SSEEdit_log.txt", "SSEEdit 4.1.5f (Quick Auto Clean) starting session 2026-11-15 11:15:11\n"
            "[Removing \"Identical to Master\" records done]  Processed Records: 4131, Removed Records: 15, Elapsed Time: 00:00\n"
            "[00:01] Saving: Some.esp.save.2026_11_15\n        itm: 15\nother line\n")
        with open(os.path.join(tmp, "ModOrganizer.ini"), "a") as f: pass
        cfg = open(os.path.join(tmp, "ModOrganizer.ini")).read()
        cfg = cfg.replace("size=2", "size=4") + (f"3\\title=DynDOLOD\n3\\binary={tools_dir}/DynDOLOD/DynDOLODx64.exe\n"
                                                 f"4\\title=QAC\n4\\binary={tools_dir}/xEdit/SSEEditQuickAutoClean.exe\n")
        with open(os.path.join(tmp, "ModOrganizer.ini"), "w") as f: f.write(cfg)
        e,t = call("read_log", {"log":"dyndolod"})
        check("read_log dyndolod: newest non-debug log, last session, summary and bugreport",
              not e and "DynDOLOD_SSE_log.txt" in t and "old run line" not in t and "Worldspace bounds" in t
              and "last of 2 sessions" in t and "Topics: RootBlock" in t and "bugreport.txt found" in t)
        e,t = call("read_log", {"log":"dyndolod", "session":False, "problems_only":True})
        check("read_log problems_only and all sessions", "<Warning: old>" in t and "Worldspace bounds" in t and "Using Data Path" not in t)
        e,t = call("read_log", {"log":"xedit"})
        check("read_log xedit: Quick Auto Clean highlights",
              not e and "What was cleaned and saved" in t and "Removed Records: 15" in t and "Saving: Some.esp" in t and "itm: 15" in t)
        e,t = call("read_log", {"log":"texgen"}); check("read_log texgen without executable", e and "No texgen executable" in t)
        e,t = call("read_log", {"log":"creationkit"}); check("read_log creationkit without executable", e and "No creationkit executable" in t)
        put("CK/CreationKit.exe", "")
        cfg = open(os.path.join(tmp, "ModOrganizer.ini")).read()
        cfg = cfg.replace("size=4", "size=5") + f"5\\title=Creation Kit\n5\\binary={tools_dir}/CK/CreationKit.exe\n"
        with open(os.path.join(tmp, "ModOrganizer.ini"), "w") as f: f.write(cfg)
        e,t = call("read_log", {"log":"creationkit"}); check("read_log creationkit: no CKPE, no log", e and "CKPE" in t)
        ck_start_ = ("CKPE Runtime:\n\t0.6 build 267\n\nLoad game library: \"CKPE.SkyrimSE.dll\"\n\tLaunch: Skyrim Special Edition [v1.7.99.0]\n"
                     "[SSE]\tThe \"Allow Save ESM\" patch has been initialized\n"
                     "[WARNING] [SSE]\tThe \"LipGen\" patch can't be installed for this version of the editor\n"
                     "[WARNING] [SSE]\tThe \"New Format 1.71\" patch can't be installed for this version of the editor\n"
                     "[SSE]\tThe \"Unicode\" patch can't be installed, it is disabled by the option\n"
                     "[ERROR] FindFirstFileW returned failed: \"X:\\CKPEPlugins\\\" \n\tThe path was not found.\n")
        put("CK/Logs/CKPE/CreationKitPlatformExtended.log", ck_start_)
        e,t = call("read_log", {"log":"creationkit"})
        check("read_log creationkit: only the start-up log - version, fixes missing for this version, errors",
              not e and "# Creation Kit 1.7.99.0, CKPE 0.6 build 267" in t and "not available for this Creation Kit version (2): LipGen, New Format 1.71" in t
              and "start-up errors (1)" in t and "(The path was not found.)" in t and "Unicode" not in t.split("\n# ")[2]
              and "writes no log-window file" in t and "CreationKitPlatformExtended.log" in t)
        put("CK/ckpe.log", "Hi, I'm CKPE!\nCKPE Runtime: 0.6 build 267 rev:0\nCreation Kit Skyrim Special Edition [v1.7.99.0]\n"
            "DEFAULT: Setting key 'a' already used in list.\nDEFAULT: Setting key 'b' already used in list.\n"
            "Load an archive file \"Skyrim - Misc.bsa\" (16.841 MByte)...\nLoad an archive file \"_ResourcePack.bsa\" (874 MByte)...\n"
            "[MASTERFILE] ===========================================================\n"
            "MASTERFILE: NavMesh 0x1 in cell X has an error\nMODEL: Could not find model 'x.nif'\n")
        e,t = call("read_log", {"log":"creationkit"})
        check("read_log creationkit: the log window's file - archives, messages by kind (dividers not counted)",
              not e and "# Archives loaded: 2 (last: _ResourcePack.bsa)" in t and "# Messages by kind: DEFAULT 2, MASTERFILE 1, MODEL 1" in t
              and "# Creation Kit 1.7.99.0, CKPE 0.6 build 267 rev:0" in t and "ckpe.log (written" in t
              and t.rstrip().endswith("Could not find model 'x.nif'") and "LipGen" in t)
        e,t = call("read_log", {"log":"creationkit", "contains":"masterfile:"})
        check("read_log creationkit: contains filter", not e and "last 1 of 1" in t)
        put("CK/CreationKitPlatformExtended.toml", "[Log]\nsOutputFile='none'\t\t# off\n")
        e,t = call("read_log", {"log":"creationkit"})
        check("read_log creationkit: sOutputFile='none' falls back to the start-up log", not e and "writes no log-window file" in t)
        put("CK/CreationKitPlatformExtended.toml", "[Log]\nsOutputFile='my.log'\n"); put("CK/my.log", "FORMS: one\n")
        e,t = call("read_log", {"log":"creationkit"})
        check("read_log creationkit: the file name comes from CKPE's settings", not e and "my.log (written" in t and "FORMS 1" in t)
        # -- ck_settings / set_ck_setting --
        ck_dir_ = os.path.join(tools_dir, "CK")
        def ck_put_(name, text):
            with open(os.path.join(ck_dir_, name), "w", newline="") as f: f.write(text)
        def ck_get_(name): return open(os.path.join(ck_dir_, name), newline="").read()
        ck_put_("CreationKit.ini", "[General]\r\nbUseVersionControl=0\r\nuGridsToLoad=5\r\n[Archive]\r\nsResourceArchiveList2=A.bsa, B.bsa\r\n")
        ck_put_("CreationKitCustom.ini", "[General]\r\nbAllowMultipleMasterLoads=1\r\n[Archive]\r\nsResourceArchiveList2=A.bsa\r\n")
        ck_toml_ = ("[CreationKit]\nbAllowSaveESM=true\t\t# Allow saving master files.\n[Log]\nsOutputFile='ckpe.log'\t# file\n"
                    "[Hotkeys]\nHKFunc_Refresh='F5'   # Refresh\n")
        ck_put_("CreationKitPlatformExtended.toml", ck_toml_)
        e,t = call("ck_settings"); r = json.loads(t) if not e else {}
        check("ck_settings: lists what the custom INI sets (with the value it overrides) and CKPE's settings without hotkeys",
              not e and sorted(x["key"] for x in r["ini"]["settings"]) == ["bAllowMultipleMasterLoads", "sResourceArchiveList2"]
              and [x.get("overrides") for x in r["ini"]["settings"] if x["key"] == "sResourceArchiveList2"] == ["A.bsa, B.bsa"]
              and r["ini"]["settings_in_use"] == 4
              and [x["key"] for x in r["ckpe"]["settings"]] == ["bAllowSaveESM", "sOutputFile"]
              and r["ckpe"]["settings"][0]["about"] == "Allow saving master files.")
        e,t = call("ck_settings", {"find": "grids", "file": "ini"}); r = json.loads(t) if not e else {}
        check("ck_settings: find also shows settings only in CreationKit.ini; file=ini leaves CKPE out",
              not e and r["ini"]["settings"] == [{"section": "General", "key": "uGridsToLoad", "value": "5", "from": "CreationKit.ini"}]
              and "ckpe" not in r)
        e,t = call("ck_settings", {"section": "hotkeys"}); r = json.loads(t) if not e else {}
        check("ck_settings: section=Hotkeys shows the hotkeys", not e and r["ckpe"]["settings"][0]["value"] == "'F5'" and r["ini"]["settings"] == [])
        e,t = call("set_ck_setting", {"file": "ckpe", "section": "CreationKit", "key": "bAllowSaveESM", "value": "false", "dry_run": True})
        check("set_ck_setting: dry run changes nothing", not e and json.loads(t)["new"] == "false" and ck_get_("CreationKitPlatformExtended.toml") == ck_toml_)
        e,t = call("set_ck_setting", {"file": "ckpe", "section": "CreationKit", "key": "bAllowSaveESM", "value": "false"}); r = json.loads(t) if not e else {}
        check("set_ck_setting: a CKPE setting is changed in place, comment kept, the old file backed up in the profile",
              not e and r["old"] == "true" and r["new"] == "false"
              and ck_get_("CreationKitPlatformExtended.toml") == ck_toml_.replace("=true", "=false")
              and open(r["backup"], newline="").read() == ck_toml_ and os.path.join("mo2mcp_backups", "creation kit") in r["backup"]
              and r["backup"].startswith(org.profilePath()))
        e,t = call("set_ck_setting", {"file": "ckpe", "section": "CreationKit", "key": "bAllowSaveESM", "value": "false"})
        check("set_ck_setting: the same value again changes nothing and makes no backup", not e and "already" in json.loads(t)["note"] and "backup" not in json.loads(t))
        e,t = call("set_ck_setting", {"file": "ckpe", "section": "CreationKit", "key": "bNope", "value": "true"})
        check("set_ck_setting: an unknown CKPE setting is refused", e and "only existing settings" in t)
        e,t = call("set_ck_setting", {"file": "ini", "section": "General", "key": "uGridsToLoad", "value": "3"}); r = json.loads(t) if not e else {}
        check("set_ck_setting: an INI setting goes to CreationKitCustom.ini; CreationKit.ini is never written",
              not e and r["old"] is None and r["overrides"] == "5" and "warning" not in r
              and "bAllowMultipleMasterLoads=1\r\nuGridsToLoad=3\r\n" in ck_get_("CreationKitCustom.ini")
              and "uGridsToLoad=5" in ck_get_("CreationKit.ini") and r["file"].endswith("CreationKitCustom.ini"))
        e,t = call("set_ck_setting", {"file": "ini", "section": "General", "key": "bTypo", "value": "1", "dry_run": True})
        check("set_ck_setting: a setting CreationKit.ini doesn't have gets a spelling warning", not e and "check the spelling" in json.loads(t)["warning"])
        e,t = call("set_ck_setting", {"file": "ini", "section": "Gen]", "key": "a", "value": "1"})
        check("set_ck_setting: a bad section name is refused", e and "Nothing was changed" in t)
        e,t = call("read_log", {"log":"pandora"}); check("read_log pandora Engine.log from the output mod", not e and "Engine.log" in t and t.rstrip().endswith("ok"))
        e,t = call("read_log", {"log":"skse"}); r=json.loads(t)
        check("read_log skse lists logs", "CommunityShaders" in r["skse_logs"] and "skse64" in r["skse_logs"])
        e,t = call("read_log", {"log":"skse", "name":"communityshaders", "problems_only":True})
        check("read_log skse by name, problems only", not e and "old-format override" in t and "Zed 0-1-0" in t and "Alpha.ini" not in t)
        os.environ["LOCALAPPDATA"] = tmp; put("../LOOT/LOOTDebugLog.txt", "[info]: LOOT version: 0.29.2\n")
        e,t = call("read_log", {"log":"loot"}); check("read_log loot", not e and "LOOT version" in t)
        # -- LOOT --
        ldir = os.path.join(tmp, "LOOT", "games", "Skyrim Special Edition")
        os.makedirs(os.path.join(ldir, "backups"), exist_ok=True)
        with open(os.path.join(ldir, "old_messages.json"), "w") as f:
            json.dump({"messages": [{"text": "Your **SKSE** is up-to-date."},
                                    {"pluginName": "AsIs.esp", "text": "Read the [Compatibility Notes](https://x/y)."},
                                    {"pluginName": "NotInstalled.esp", "text": "ignored"}]}, f)
        with open(os.path.join(ldir, "backups", "loadorder.1.json"), "w") as f:
            json.dump({"loadOrder": ["Skyrim.esm", "Update.esm", "Big.esp", "EngineFixes.esp"]}, f)
        nbk_ = len(os.listdir(os.path.join(org.profilePath(), "mo2mcp_backups")))
        with open(os.path.join(org.profilePath(), "plugins.txt"), "a") as f: f.write("*Other.esp\n")
        e,t = call("loot_sort", {"dry_run": True}); r=json.loads(t)
        check("loot_sort dry run makes no backup", "_backup" not in r
              and len(os.listdir(os.path.join(org.profilePath(), "mo2mcp_backups"))) == nbk_)
        check("loot_sort dry run: messages, last sort, nothing started",
              not e and r["executable"]=="LOOT" and r["would_run"]=="--auto-sort" and org.started[-1]!="LOOT2"
              and r["general_messages"]==["Your SKSE is up-to-date."]
              and r["plugin_messages"]=={"AsIs.esp":["Read the Compatibility Notes (https://x/y)."]}
              and r["last_sort"]["moved_since_then"]==[{"plugin":"EngineFixes.esp","from":3,"to":2}])
        started_before = len(org.started); seen_args = []
        real_start = org.startApplication
        def loot_start(exe, args=[], cwd=""):
            seen_args.append(list(args))
            order = org.pl.order; order.remove("Big.esp"); order.insert(3, "Big.esp")  # LOOT moves one plugin
            return real_start(exe, args, cwd)
        org.startApplication = loot_start
        e,t = call("loot_sort"); r=json.loads(t)
        check("loot_sort runs standalone LOOT with --auto-sort and lists what moved",
              not e and org.started[started_before:]==["LOOT"] and seen_args==[["--auto-sort"]]
              and r["run"]["status"]=="finished" and r["refreshed"] is True
              and r["moved"]==[{"plugin":"Big.esp","from":6,"to":3}]
              and r["summary"]=="1 plugin(s) moved" and "messages_note" in r)
        # LOOT set to show its "no changes" dialog: it sorts, then waits instead of quitting.
        with open(os.path.join(tmp, "LOOT", "settings.toml"), "w") as f: f.write("useNoSortingChangesDialog = true\n")
        def loot_waits(exe, args=[], cwd=""):
            with open(os.path.join(tmp, "LOOT", "LOOTDebugLog.txt"), "w") as f:
                f.write("[info]: Beginning sorting operation.\n[info]: Sorting operation complete.\n")
            return real_start(exe, args, cwd)
        org.startApplication = loot_waits; backend.alive = True
        t0 = time.time(); e,t = call("loot_sort"); r=json.loads(t)
        check("loot_sort notices LOOT waiting at its no-changes dialog",
              not e and r["run"]["status"]=="running" and "Sorting made no" in r["note"] and r["moved"]==[]
              and time.time() - t0 < 30)
        backend.alive = False
        e,t = call("wait_for_run", {"run_id": r["run"]["run_id"], "timeout_seconds": 5, "refresh": False})
        org.startApplication = real_start
        # -- crash logs --
        e,t = call("read_crash_log"); r=json.loads(t)
        check("read_crash_log without crash logs", not e and r["crash_logs"]==[])
        add_mod("Clutter Mod", {"meshes/clutter/x.nif": ("n", 0)})
        sk = os.path.join(tmp, "docs", "SKSE")
        with open(os.path.join(sk, "crash-2026-11-20-10-00-00.log"), "w") as f:
            f.write('CRASH TIME: 2026-11-20 10:00:00\nUnhandled exception "EXCEPTION_STACK_OVERFLOW" at 0x1 SkyrimSE.exe+12\n\n'
                    'PROBABLE CALL STACK:\n\t[0] 0x1 SkyrimSE.exe+12\n')
        os.utime(os.path.join(sk, "crash-2026-11-20-10-00-00.log"), (time.time() - 500, time.time() - 500))
        with open(os.path.join(sk, "crash-2026-11-21-06-53-26.log"), "w") as f:
            f.write('CRASH TIME: 2026-11-21 06:53:26\nSkyrim SSE v1.7.104\nCrashLoggerSSE v1-27-0-0\n\n'
                    'Unhandled exception "EXCEPTION_ACCESS_VIOLATION" at 0x7FF72F28757A SkyrimSE.exe+155757A\tmulss\n\n'
                    'POSSIBLE RELEVANT OBJECTS:\n'
                    '\tRSP+90: (BSTriShape*) "RWT_DirtFlecks" ("clutter\\x.nif")\n'
                    '\tRDX: (TESObjectREFR*) -> (File: "Skyrim.esm", Modified by: "AsIs.esp")\n\n'
                    'THREAD CONTEXT (HEURISTIC):\n\tLikely Role: Rendering\n\n'
                    'CALL STACK ([P]robable / [S]tack scan):\n'
                    '\t[ 0][P] 0x7FF72F28757A   SkyrimSE.exe+155757A -> 107527+0x4EA\tmulss\n'
                    '\t[ 1][P] 0x7FFCADF92467   CommunityShaders.dll+0BB2467\tnop |  E:\\src\\LinearLighting.cpp:396 void x\n'
                    '\t[ 2][P] 0x7FFCADF92467   CommunityShaders.dll+0BB2400\tnop\n'
                    '\t[ 3][P] 0x7FFD5599DDA7   KERNEL32.DLL+002DDA7\n'
                    "\t[ 4][S] 0x7FFCAE2DB642   Fuz Ro D'oh.dll+0EFB642\tmov\n\nREGISTERS:\n\tRAX 0x0\n")
        e,t = call("read_crash_log"); r=json.loads(t)
        check("read_crash_log: newest log, exception, role, stack mapped to mods",
              not e and r["crash_time"]=="2026-11-21 06:53:26" and r["exception"]=="EXCEPTION_ACCESS_VIOLATION"
              and r["in_module"]=="SkyrimSE.exe" and r["thread_role"]=="Rendering"
              and [(x["module"], x["kind"], x.get("mod")) for x in r["probable_call_stack"]]==[
                  ("SkyrimSE.exe","game",None),("CommunityShaders.dll","mod","CS Core"),("KERNEL32.DLL","Windows, runtime or driver",None)]
              and r["probable_call_stack"][1]["source"]=="LinearLighting.cpp:396")
        check("read_crash_log: objects mapped, suspects ranked",
              r["files_in_objects"]==[{"file":"meshes/clutter/x.nif","mod":"Clutter Mod"}]
              and {"plugin":"AsIs.esp","mod":"SSE Engine Fixes"} in r["plugins_in_objects"]
              and [(x["mod"], x["score"]) for x in r["suspects"]]==[("CS Core",4),("Clutter Mod",2),("SSE Engine Fixes",1)]
              and r["suspects"][0]["why"]==["first mod DLL in the probable call stack: CommunityShaders.dll (frame 1, LinearLighting.cpp:396)",
                                            "CommunityShaders.dll appears 2 times in the probable call stack"]
              and r["other_crash_logs"]==[{"file":"crash-2026-11-20-10-00-00.log","exception":"EXCEPTION_STACK_OVERFLOW",
                                           "in_module":"SkyrimSE.exe","first_mod_dll":None}])
        kp_ = {k["id"]: k["strength"] for k in r.get("known_patterns", [])}
        check("read_crash_log: known crash patterns - Community Shaders in the top frames (strong), a mesh (hint)",
              kp_ == {"community-shaders": "strong", "mesh": "hint"} and r["known_patterns"][0]["id"] == "community-shaders"
              and r["known_patterns"][0]["tools"] == ["check_community_shaders"])
        e,t = call("read_crash_log", {"file":"crash-2026-11-20-10-00-00.log"}); r=json.loads(t)
        check("read_crash_log by file name", not e and r["exception"]=="EXCEPTION_STACK_OVERFLOW" and r["suspects"]==[]
              and [k["id"] for k in r.get("known_patterns", [])] == ["stack-overflow"])
        import mo2_mcp.crashpatterns as CPM_
        real_file_ = CPM_.FILE; CPM_.FILE = "no_such_patterns.json"
        try:
            e,t = call("read_crash_log"); r=json.loads(t)
        finally:
            CPM_.FILE = real_file_
        check("read_crash_log: a missing pattern file is reported, the rest still answers",
              not e and "no_such_patterns.json" in r.get("known_patterns_error", "") and r.get("suspects"))
        # -- crash dumps --
        from fixtures import make_minidump
        cd_ = os.path.join(tmp, "CrashDumps")
        e,t = call("read_crash_dump"); r=json.loads(t)
        check("read_crash_dump without dumps", not e and r["dumps"]==[] and "CrashDumps" in r["note"])
        check("read_crash_log has no newer_dump without dumps", "newer_dump" not in json.loads(call("read_crash_log")[1]))
        os.makedirs(cd_, exist_ok=True)
        add_mod("Some Mod", {"SKSE/Plugins/SomeMod.dll": ("dll", 0)})
        add_mod("Crash Logger SSE", {"SKSE/Plugins/CrashLogger.dll": ("dll", 0)})
        dmods_ = [("C:\\Games\\SkyrimSE.exe", 0x140000000, 0x4000000), ("C:\\Windows\\System32\\ucrtbase.dll", 0x7FFD53A60000, 0x100000),
                  ("H:\\x\\CrashLogger.dll", 0x7FF900000000, 0x600000), ("H:\\x\\SomeMod.dll", 0x7FF800000000, 0x10000)]
        now_ = time.time()
        newest_ = os.path.join(cd_, "SkyrimSE.exe.22224.dmp")
        make_minidump(newest_, dmods_, (0xC0000409, 0x7FFD53A60000 + 0xA527E, [7]),
                      [0x7FF800000123, 0x7FF800000124, 0x7FF900000010, 0x140001000, 0x7FF800000200])
        os.utime(newest_, (now_ + 120, now_ + 120))
        older_ = os.path.join(cd_, "SkyrimSE.exe.111.dmp")
        make_minidump(older_, dmods_, (0xC0000005, 0x140000500, [0, 0x10]), [0x140001000])
        os.utime(older_, (now_ - 4000, now_ - 4000))
        pax_ = os.path.join(cd_, "PaxDeiClient-Win64-Shipping.exe.1.dmp")
        make_minidump(pax_, dmods_, (0xC0000005, 0x99, [0, 0]), [])
        os.utime(pax_, (now_ + 200, now_ + 200))
        e,t = call("read_crash_dump"); r=json.loads(t) if not e else {}
        ex_ = r.get("exception", {})
        check("read_crash_dump: the newest game dump, its exception in plain words and the module it crashed in",
              not e and r["file"] == "SkyrimSE.exe.22224.dmp" and r["program"] == "Skyrim Special Edition"
              and r["folder"] == "Windows CrashDumps" and ex_["name"] == "STATUS_STACK_BUFFER_OVERRUN (fail-fast)"
              and ex_["module"] == "ucrtbase.dll" and ex_["offset"] == "0xa527e" and ex_["kind"] == "Windows, runtime or driver"
              and ex_["code"] == "0xc0000409")
        check("read_crash_dump: stack leads in order with mods, repeats collapsed, mod DLLs by first appearance",
              not e and [(x["module"], x["kind"], x.get("mod")) for x in r["stack_leads"]] == [
                  ("SomeMod.dll", "mod", "Some Mod"), ("CrashLogger.dll", "mod", "Crash Logger SSE"),
                  ("SkyrimSE.exe", "game", None), ("SomeMod.dll", "mod", "Some Mod")]
              and r["stack_leads"][0]["offset"] == "0x123"
              and r["mod_dlls"] == [{"module": "SomeMod.dll", "mod": "Some Mod", "count": 3},
                                    {"module": "CrashLogger.dll", "mod": "Crash Logger SSE", "count": 1}]
              and r["modules_on_stack"][0] == {"module": "SomeMod.dll", "count": 3, "kind": "mod", "mod": "Some Mod"})
        check("read_crash_dump: the Crash Logger log written near the dump; other dumps of the game only",
              not e and r["crash_logger_log"] == "crash-2026-11-21-06-53-26.log"
              and [d["file"] for d in r["other_dumps"]] == ["SkyrimSE.exe.111.dmp"] and "stopped itself" in r["note"]
              and "abort()" in r["exception"]["reason"])
        e,t = call("read_crash_dump", {"file": "skyrimse.exe.111.dmp"}); r=json.loads(t) if not e else {}
        check("read_crash_dump by file name: an access violation says what it tried; no log near it",
              not e and r["file"] == "SkyrimSE.exe.111.dmp" and r["exception"]["access"] == "tried to read 0x0000000000000010"
              and r["exception"]["module"] == "SkyrimSE.exe" and r["crash_logger_log"] is None)
        e,t = call("read_crash_dump", {"file": "nope.dmp"})
        check("read_crash_dump: an unknown file is refused, naming the newest", e and "SkyrimSE.exe.22224.dmp" in t)
        e,t = call("read_crash_dump", {"file": "PaxDeiClient-Win64-Shipping.exe.1.dmp"})
        check("read_crash_dump: another program's dump can't be picked", e)
        bad_ = os.path.join(cd_, "SkyrimSE.exe.9.dmp")
        with open(bad_, "wb") as f: f.write(b"MDMP" + bytes(10))
        os.utime(bad_, (now_ - 9000, now_ - 9000))
        e,t = call("read_crash_dump", {"file": "SkyrimSE.exe.9.dmp"})
        check("read_crash_dump: a damaged dump is a tool error that names it", e and "SkyrimSE.exe.9.dmp" in t)
        e,t = call("read_crash_log"); r=json.loads(t)
        check("read_crash_log doesn't point to the dump of the crash it logged (written 2 minutes after the log)",
              "newer_dump" not in r)
        later_ = os.path.join(cd_, "SkyrimSE.exe.333.dmp")
        make_minidump(later_, dmods_, (0xC0000005, 0x99, [0, 0]), [0x7FF800000123])
        os.utime(later_, (now_ + 3600, now_ + 3600))
        ck_ = os.path.join(cd_, "CreationKit.exe.5.dmp")
        make_minidump(ck_, [("H:\\g\\CreationKit.exe", 0x140000000, 0x5000000)] + dmods_[1:],
                      (0xC0000005, 0x140000500, [1, 0x20]), [0x140000600, 0x7FF800000123])
        os.utime(ck_, (now_ + 7200, now_ + 7200))
        os.makedirs(os.path.join(tmp, "game"), exist_ok=True); open(os.path.join(tmp, "game", "CreationKit.exe"), "wb").close()
        e,t = call("read_crash_log"); r=json.loads(t)
        check("read_crash_log points to a game dump with no log near it, not to a Creation Kit dump",
              r.get("newer_dump") == "SkyrimSE.exe.333.dmp")
        e,t = call("read_crash_dump", {"file": "SkyrimSE.exe.333.dmp"}); r=json.loads(t) if not e else {}
        check("read_crash_dump: a crash address in no module still gives a result",
              not e and r["exception"]["module"] is None and r["exception"]["kind"] == "not in any loaded module")
        e,t = call("read_crash_dump"); r=json.loads(t) if not e else {}
        check("read_crash_dump: a Creation Kit dump labels CreationKit.exe as the Creation Kit, not as a mod",
              not e and r["program"] == "Creation Kit" and r["exception"]["module"] == "CreationKit.exe"
              and r["exception"]["kind"] == "Creation Kit" and [m["module"] for m in r["mod_dlls"]] == ["SomeMod.dll"]
              and "abort" not in r["note"])
        os.remove(os.path.join(tmp, "game", "CreationKit.exe"))
        uv_ = os.path.join(cd_, "SkyrimSE.exe.555.dmp")
        make_minidump(uv_, dmods_ + [("H:\\mo2\\usvfs_x64.dll", 0x7FF700000000, 0x100000)], (0xC0000005, 0x99, [0, 0]),
                      [0x7FF700000050])
        os.utime(uv_, (now_ - 30000, now_ - 30000))
        e,t = call("read_crash_dump", {"file": "SkyrimSE.exe.555.dmp"}); r=json.loads(t) if not e else {}
        check("read_crash_dump: MO2's own virtual-file DLL is labelled Mod Organizer 2",
              not e and r["modules_on_stack"][0]["module"] == "usvfs_x64.dll" and r["modules_on_stack"][0]["kind"] == "Mod Organizer 2")
        make_minidump(os.path.join(cd_, "SkyrimSE.exe.444.dmp"), dmods_, (0xC0000409, 0x7FFD53A60000, [7]), [])
        os.utime(os.path.join(cd_, "SkyrimSE.exe.444.dmp"), (now_ - 20000, now_ - 20000))
        e,t = call("read_crash_dump", {"file": "SkyrimSE.exe.444.dmp"}); r=json.loads(t) if not e else {}
        check("read_crash_dump: a fail-fast names its reason; a dump without the stack says so",
              not e and "abort()" in r["exception"]["reason"] and r["stack_leads"] == [] and "no copy of the crashing thread's stack" in r["note"])
        # -- file_winner (virtual Data folder with BSAs) --
        from fixtures import make_bsa as _mk
        mods_root = os.path.join(tmp, "mods")
        _mk(os.path.join(mods_root, "SKSE", "Bwin.bsa"), {"meshes\\test\\x.nif": b"bsa-x", "meshes\\test\\y.nif": b"bsa-y",
                                                          "meshes\\test\\z.nif": b"same bytes"}, compress=True)
        os.makedirs(os.path.join(mods_root, "SSE Engine Fixes", "meshes", "test"), exist_ok=True)
        open(os.path.join(mods_root, "SSE Engine Fixes", "meshes", "test", "x.nif"), "wb").write(b"loose")
        open(os.path.join(mods_root, "SSE Engine Fixes", "meshes", "test", "z.nif"), "wb").write(b"same bytes")
        org.pl.order.append("Bwin.esp"); org.pl.st["Bwin.esp"] = mobase.PluginState.ACTIVE
        e,t = call("file_winner", {"path": "Meshes/Test/X.NIF"}); r=json.loads(t); m = r["matches"][0] if r.get("matches") else {}
        check("file_winner loose over bsa", not e and m.get("path")=="meshes\\test\\x.nif"
              and m["winner"]=={"kind":"mod","owner":"SSE Engine Fixes","size":5}
              and [{k: v for k, v in x.items() if k != "size"} for x in m["overridden"]]
                  ==[{"kind":"bsa","owner":"Bwin.esp","archive":"Bwin.bsa","archive_in":"SKSE","same_as_winner":False}])
        e,t = call("file_winner", {"path": "meshes/test/z.nif"}); r=json.loads(t); m = r["matches"][0] if r.get("matches") else {}
        check("file_winner: a losing copy in a compressed BSA that is byte for byte the winner is marked same_as_winner",
              not e and m["winner"]["owner"]=="SSE Engine Fixes" and m["overridden"][0].get("same_as_winner") is True
              and "same_as_winner" in r.get("note", ""))
        e,t = call("file_winner", {"path": "meshes\\test\\*.nif"}); r=json.loads(t)
        check("file_winner glob", not e and [x["path"] for x in r["matches"]]==["meshes\\test\\x.nif","meshes\\test\\y.nif","meshes\\test\\z.nif"]
              and r["matches"][1]["winner"]["owner"]=="Bwin.esp")
        e,t = call("file_winner", {"path": "meshes/none.nif"}); r=json.loads(t)
        check("file_winner missing", not e and r["matches"]==[])
        # -- names that fit more than one thing --
        fx_ = os.path.join(mods_root, "Fixes"); os.makedirs(fx_, exist_ok=True)
        org.ml.order.insert(5, "Fixes"); org.ml.mods["Fixes"] = Mod("Fixes", fx_)
        try:
            e,t = call("get_mod", {"name": "Fixes"})
            e2,t2 = call("get_mod", {"name": "Fixes_separator"})
            check("names: the exact name picks the mod, the full name the separator",
                  not e and not e2 and json.loads(t)["name"] == "Fixes" and json.loads(t2)["name"] == "Fixes_separator")
            act_ = set(org.ml.active)
            e,t = call("set_mods_enabled", {"names": ["fixes"], "enabled": True})
            check("names: a name that fits a mod and a separator is refused, nothing changed",
                  e and "both a mod and a separator" in t and "'Fixes_separator'" in t and "Nothing was changed" in t
                  and set(org.ml.active) == act_)
            e,t = call("create_separator", {"name": "Zed", "after": "fixes"})
            check("names: create_separator with an 'after' that fits two things is refused before anything is made",
                  e and "both a mod and a separator" in t and not os.path.exists(os.path.join(org.modsPath(), "Zed_separator")))
            owf_ = os.path.join(org.overwritePath(), "amb_test.txt"); os.makedirs(org.overwritePath(), exist_ok=True)
            open(owf_, "w").close()
            try:
                e,t = call("create_mod_from_overwrite", {"name": "Amb Test", "after": "fixes"})
                check("names: create_mod_from_overwrite with an 'after' that fits two things moves nothing",
                      e and "both a mod and a separator" in t and os.path.exists(owf_)
                      and not os.path.exists(os.path.join(org.modsPath(), "Amb Test")))
            finally:
                if os.path.exists(owf_): os.remove(owf_)
            e,t = call("list_mods")
            check("names: list_mods shows which name the separator needs", not e and "== Fixes == (use 'Fixes_separator')" in t)
        finally:
            org.ml.order.remove("Fixes"); del org.ml.mods["Fixes"]
        e,t = call("list_mods"); check("names: no hint without a clash", "(use '" not in t)
        gm_ = os.path.join(mods_root, "Gear"); gs_ = os.path.join(mods_root, "gear_separator")
        os.makedirs(gm_, exist_ok=True); os.makedirs(gs_, exist_ok=True)
        org.ml.order += ["Gear", "gear_separator"]; org.ml.mods["Gear"] = Mod("Gear", gm_); org.ml.mods["gear_separator"] = Mod("gear_separator", gs_, True)
        try:
            e,t = call("get_mod", {"name": "Gear"}); e2,t2 = call("get_mod", {"name": "gear"})
            check("names: a separator differing only in case from a mod: exact name is the mod, the other case is refused",
                  not e and json.loads(t)["name"] == "Gear" and e2 and "both a mod and a separator" in t2)
        finally:
            org.ml.order.remove("Gear"); org.ml.order.remove("gear_separator"); del org.ml.mods["Gear"]; del org.ml.mods["gear_separator"]
        e,t = call("get_mod", {"name": "fixes"})
        check("names: without a clash a separator is still found by its shown name", not e and json.loads(t)["name"] == "Fixes_separator")
        ini_ = os.path.join(tmp, "ModOrganizer.ini"); ini_keep_ = open(ini_).read()
        exe_ = lambda i, title, binary: f"{i}\\title={title}\n{i}\\binary={binary}\n{i}\\arguments=\n{i}\\workingDirectory=\n"
        with open(ini_, "w") as f:
            f.write("[customExecutables]\nsize=5\n" + exe_(1, "xEdit", "H:/T/SSEEdit.exe") + exe_(2, "XEdit", "H:/T2/SSEEdit.exe")
                    + exe_(3, "LOOT", "H:/L/LOOT.exe") + exe_(4, "LOOT beta", "H:/L2/LOOT.exe")
                    + "5\\title=Wrye\n5\\binary=H:/W/Wrye.exe\n5\\arguments=--game=Skyrim\n5\\workingDirectory=\n")
        try:
            n0_ = len(org.started)
            e,t = call("run_executable", {"executable": "xedit"})
            check("names: a title that fits two programs is refused, both named", e and "'xEdit'" in t and "'XEdit'" in t
                  and len(org.started) == n0_)
            e,t = call("run_executable", {"executable": "XEdit"})
            check("names: the exact title still runs", not e and org.started[-1] == "XEdit")
            e,t = call("loot_sort", {"dry_run": True})
            check("names: loot_sort with two LOOTs is refused, both named", e and "'LOOT'" in t and "'LOOT beta'" in t)
            e,t = call("loot_sort", {"dry_run": True, "executable": "xedit"})
            check("names: loot_sort with an 'executable' that fits two programs is refused", e and "'xEdit'" in t and "'XEdit'" in t)
            absx_ = os.path.join(tmp, "tools", "tool.exe")
            e,t = call("run_executable", {"executable": absx_})
            check("run_executable: a program that is not in MO2's list of executables is refused, even by its full path; nothing starts",
                  e and "MO2's list of executables" in t and absx_ not in org.started)
            e,t = call("loot_sort", {"dry_run": True, "executable": "LOOT beta"})
            check("names: loot_sort with a chosen LOOT works", not e and json.loads(t)["executable"] == "LOOT beta")
            # -- MO2 asks the user before a program starts --
            plug._tools._trusted_programs.clear(); asked_q.clear(); answer_q["next"] = "no"; n1_ = len(org.started)
            e,t = call("run_executable", {"executable": "XEdit", "args": ["-qac", "X.esp"]})
            check("run_executable asks in MO2 first, with the program and its arguments; a No starts nothing",
                  e and "said no in MO2" in t and len(org.started) == n1_ and len(asked_q) == 1
                  and "XEdit" in asked_q[0][1] and '"-qac"' in asked_q[0][1] and '"X.esp"' in asked_q[0][1] and "H:/T2/SSEEdit.exe" in asked_q[0][1]
                  and asked_q[0][2] != "")
            check("a No to a question: the AI gets an error, MO2 shows it as the user's choice (light green, the call marked declined)",
                  plug._activity.light() == ("green", "Moth Priest: idle – you said no to run_executable") and plug._activity.recent()[-1].declined)
            answer_q["next"] = "again"
            e,t = call("run_executable", {"executable": "XEdit"}); answer_q["next"] = "no"
            e2,t2 = call("run_executable", {"executable": "XEdit", "args": ["-other"]})
            e2b,t2b = call("run_executable", {"executable": "XEdit"})
            e2c,t2c = call("run_executable", {"executable": "XEdit", "cwd": "C:\\Elsewhere"})
            e3,t3 = call("run_executable", {"executable": "LOOT"})
            check("run_executable: 'don't ask again' covers that exact command until MO2 restarts: other arguments, another working folder "
                  "and other programs are asked about",
                  not e and e2 and "said no in MO2" in t2 and not e2b and e2c and e3 and len(asked_q) == 5 and "-other" in asked_q[2][1]
                  and "C:\\Elsewhere" in asked_q[3][1] and "LOOT" in asked_q[4][1] and len(org.started) == n1_ + 2)
            e,t = call("run_executable", {"executable": absx_})
            check("run_executable: a program outside MO2's list is refused before anything is asked", e and len(asked_q) == 5)
            e,t = call("run_executable", {"executable": "xEdit"})
            check("run_executable: 'don't ask again' for one program does not cover another whose title differs only in case",
                  e and "said no in MO2" in t and len(asked_q) == 6)
            e,t = call("run_executable", {"executable": "LOOT", "args": ["a b", "x\nArguments: (none)", "c" * 500] + [f"n{i}" for i in range(40)]})
            qt_ = asked_q[-1][1]
            check("run_executable: the question shows each argument on its own line in quotes; a line break inside an argument can't fake a line of the "
                  "question, a very long argument and a very long list are cut, and the question stays short enough to fit a screen",
                  e and '"a b"' in qt_ and "\nArguments: (none)" not in qt_ and "c" * 300 not in qt_ and "more" in qt_
                  and qt_.count("\n") < 30 and "chosen by the AI" in qt_)
            org.ask_programs = False; n2_ = len(asked_q)
            e,t = call("run_executable", {"executable": "LOOT"}); e2,t2 = call("run_executable", {"executable": "LOOT", "args": ["--anything"]})
            e3,t3 = call("run_executable", {"executable": "LOOT", "cwd": "C:\\Elsewhere"})
            check("run_executable: with ask_before_programs off, a program from MO2's list starts unasked with the arguments set in MO2; "
                  "with arguments or a working folder from the AI it is still asked about",
                  not e and e2 and e3 and len(asked_q) == n2_ + 2)
            org.ask_programs = True
            e,t = call("loot_sort", {"executable": "LOOT beta"})
            check("loot_sort asks before it starts LOOT, like run_executable", e and "said no in MO2" in t and "LOOT beta" in asked_q[-1][1])
            e,t = call("loot_sort", {"executable": "Wrye"})
            check("loot_sort: the question shows the whole command it will run: the arguments set in MO2 and its own",
                  e and '"--game=Skyrim"' in asked_q[-1][1] and '"--auto-sort"' in asked_q[-1][1])
            n3_ = len(asked_q); e,t = call("loot_sort", {"dry_run": True, "executable": "LOOT beta"})
            check("loot_sort: a dry run starts nothing, so nothing is asked", not e and len(asked_q) == n3_)
            answer_q["next"] = "yes"; plug._tools._trusted_programs.clear()
            # -- read-only --
            org.read_only = True; n4_ = len(asked_q); n5_ = len(org.started)
            e,t = call("set_mods_enabled", {"names": ["Unused"], "enabled": False}); e2,t2 = call("run_executable", {"executable": "LOOT"})
            e3,t3 = call("share_load_order", {"name": "x"}); e4,t4 = call("get_status")
            e5,t5 = call("loot_sort", {"dry_run": True, "executable": "LOOT beta"}); e6,t6 = call("download_mod", {"mod_id": 199063, "file_id": 1})
            check("read_only: every tool that changes, starts, downloads or uploads something is refused, naming the setting; nothing is asked or started; "
                  "reading and dry runs still work, and get_status says so",
                  e and "read-only" in t and "read_only" in t and e2 and "read-only" in t2 and e3 and "read-only" in t3 and e6 and "read-only" in t6
                  and not e4 and json.loads(t4)["safety"]["read_only"] is True and not e5 and len(asked_q) == n4_ and len(org.started) == n5_)
            def dummy_(tool_):
                out_ = {}
                for k_ in tool_.required:
                    ty_ = tool_.properties[k_].get("type")
                    out_[k_] = 1 if ty_ == "integer" else True if ty_ == "boolean" else ["x"] if ty_ == "array" else {} if ty_ == "object" else "x"
                return out_
            changing_ = [t_ for t_ in plug._tools.tools() if t_.writes or t_.sends]
            still_ = [t_.name for t_ in changing_ if not (lambda r_: r_[0] and "read-only" in r_[1])(call(t_.name, dummy_(t_)))]
            check("read_only: refused for every single tool that is marked as changing or sending something", len(changing_) >= 20 and still_ == [])
            ms_ = os.path.join(org.profilePath(), "mo2mcp_menus.json")
            if os.path.exists(ms_): os.remove(ms_)
            e,t = call("check_menus", {"settings": False})
            check("read_only: check_menus still answers, but does not write its note of the menus it saw", not e and not os.path.exists(ms_))
            org.read_only = False
            e,t = call("get_status")
            check("get_status tells the AI what MO2 asks the user about",
                  not e and json.loads(t)["safety"] == {"read_only": False, "asks_in_mo2": [
                      "installing a mod", "uploading the load order", "replacing files in a mod, or compiling into a downloaded mod",
                      "downloading from Nexus", "starting a program"]})
            org.ask_programs = False; org.ask_downloads = False
            e,t = call("get_status")
            check("...and leaves out what the user switched off", not e and json.loads(t)["safety"]["asks_in_mo2"] == ["installing a mod", "uploading the load order",
                                                                                                                 "replacing files in a mod, or compiling into a downloaded mod"])
            org.ask_programs = True; org.ask_downloads = True
        finally:
            with open(ini_, "w") as f: f.write(ini_keep_)
        # -- inspect_nif --
        from fixtures import make_nif as _nif, nif_texture_set as _ts, nif_lighting_shader as _ls, nif_shape as _sh
        def mesh(diffuse, bs=100):
            return _nif([("BSFadeNode", _sh(0)), ("BSTriShape", _sh(1)), ("BSLightingShaderProperty", _ls(1, 0x81, 0, 3)),
                         ("BSShaderTextureSet", _ts([diffuse, "textures\\test\\gone_n.dds", "", "", "", "textures\\test\\present_m.dds", "", ""]))],
                        bs_version=bs, strings=["Root", "Plate01"])
        sse = os.path.join(mods_root, "SSE Engine Fixes")
        os.makedirs(os.path.join(sse, "meshes", "test"), exist_ok=True); os.makedirs(os.path.join(sse, "textures", "test"), exist_ok=True)
        open(os.path.join(sse, "meshes", "test", "n.nif"), "wb").write(mesh("textures\\test\\present_d.dds"))
        open(os.path.join(sse, "meshes", "test", "le.nif"), "wb").write(mesh("textures\\test\\present_d.dds", bs=83))
        for t in ("present_d.dds", "present_m.dds"): open(os.path.join(sse, "textures", "test", t), "wb").write(b"DDS ")
        _mk(os.path.join(mods_root, "SKSE", "Nwin.bsa"), {"meshes\\test\\n.nif": mesh("textures\\test\\bsa_d.dds"),
                                                          "meshes\\test\\onlybsa.nif": mesh("textures\\test\\present_d.dds")}, compress=True)
        org.pl.order.append("Nwin.esp"); org.pl.st["Nwin.esp"] = mobase.PluginState.ACTIVE
        e,t = call("inspect_nif", {"path": "Meshes/Test/N.NIF"}); r = json.loads(t) if not e else {}
        sh = r.get("shaders", [{}])[0]
        check("inspect_nif loose winner, shader and texture status", not e and r["from"]["owner"]=="SSE Engine Fixes"
              and r["format"].startswith("Skyrim SE") and r["shapes"]==["Plate01"] and sh.get("type")=="EnvironmentMap"
              and [(x["slot"], x["status"]) for x in sh["textures"]]==[("diffuse","SSE Engine Fixes"),("normal","missing"),("envmask","SSE Engine Fixes")]
              and [(x["use"], x["vanilla_reads"]) for x in sh["textures"]]==[("diffuse",True),("normal",True),("envmask",True)]
              and any("environment map" in m for m in r["markers"]))
        e,t = call("inspect_nif", {"path": "test\\n.nif", "source": "Nwin.esp"}); r = json.loads(t) if not e else {}
        check("inspect_nif reads a chosen source inside a compressed BSA", not e and r["from"]["archive"]=="Nwin.bsa"
              and r["shaders"][0]["textures"][0]["path"]=="textures\\test\\bsa_d.dds")
        _mk(os.path.join(mods_root, "SKSE", "Nwin - Textures.bsa"), {"meshes\\test\\n.nif": mesh("textures\\test\\tex_d.dds")})
        e,t = call("inspect_nif", {"path": "meshes/test/n.nif", "source": "Nwin.esp"})
        check("inspect_nif: a plugin whose two BSAs hold the mesh is refused, archives named",
              e and "Nwin.bsa" in t and "Nwin - Textures.bsa" in t)
        e,t = call("inspect_nif", {"path": "meshes/test/n.nif", "source": "Nwin - Textures.bsa"}); r = json.loads(t) if not e else {}
        check("inspect_nif: an archive's file name picks that BSA", not e and r["from"]["archive"] == "Nwin - Textures.bsa")
        e,t = call("inspect_nif", {"path": "meshes/test/n.nif", "source": "SSE Engine Fixes"}); r = json.loads(t) if not e else {}
        check("inspect_nif: a mod name picks its loose file", not e and r["from"]["owner"] == "SSE Engine Fixes" and r["from"]["kind"] == "mod")
        os.remove(os.path.join(mods_root, "SKSE", "Nwin - Textures.bsa"))
        e,t = call("inspect_nif", {"path": "meshes/test/onlybsa.nif"}); r = json.loads(t) if not e else {}
        check("inspect_nif mesh only in a BSA", not e and r["from"]["kind"]=="bsa")
        from mo2_mcp import vfs as vfs_held_
        real_read_ = vfs_held_.read
        def held_read_(*a, **k):
            e_ = PermissionError(13, "Permission denied", "C:\\Users\\Bob\\mods\\n.nif"); e_.winerror = 32; raise e_
        vfs_held_.read = held_read_
        try:
            e,t = call("inspect_nif", {"path": "meshes/test/n.nif"})
        finally:
            vfs_held_.read = real_read_
        check("inspect_nif: a mesh another program holds says so, what to do, and not the user's path",
              e and "another program has it open" in t and "Bob" not in t)
        e,t = call("inspect_nif", {"path": "meshes/test/le.nif"})
        check("inspect_nif says LE format", not e and json.loads(t)["format"].startswith("Skyrim LE"))
        e,t = call("inspect_nif", {"path": "meshes/test/none.nif"})
        check("inspect_nif missing mesh is an error", e)
        org.pl.order.remove("Nwin.esp"); del org.pl.st["Nwin.esp"]
        # -- check_textures --
        from fixtures import make_dds as _dds
        al = os.path.join(mods_root, "Address Library")
        def tex(rel, data):
            fp = os.path.join(al, *rel.split("/")); os.makedirs(os.path.dirname(fp), exist_ok=True); open(fp, "wb").write(data)
        tex("textures/ct/clean.dds", _dds(2048, 2048, b"DX10", mips=12, dx10=98))
        tex("textures/ct/big.dds", _dds(4096, 4096, None, mips=13, bits=32))
        tex("textures/ct/rock_n.dds", _dds(2048, 2048, b"ATI2", mips=12))
        tex("textures/ct/odd.dds", _dds(1000, 1000, b"DX10", mips=10, dx10=98))
        tex("textures/ct/nomip.dds", _dds(1024, 1024, b"DX10", mips=1, dx10=98))
        tex("textures/ct/junk.dds", b"not a texture at all")
        tex("textures/interface/ct/menu.dds", _dds(1000, 600, b"DX10", mips=1, dx10=87))
        _mk(os.path.join(al, "CtTex.bsa"), {"textures\\ct\\inbsa.dds": _dds(512, 512, b"DXT5", mips=10) + bytes(4000)}, compress=True)
        _mk(os.path.join(tmp, "gamedata", "Skyrim - Textures0.bsa"), {"textures\\ct\\vanilla.dds": _dds(1024, 1024, b"DXT5", mips=1)})
        org.pl.order.append("CtTex.esp"); org.pl.st["CtTex.esp"] = mobase.PluginState.ACTIVE
        e,t = call("check_textures", {"path": "textures/ct/*", "examples": 10}); r = json.loads(t) if not e else {}
        gs = {g["mod"]: g for g in r.get("groups", [])}
        al_g = gs.get("Address Library", {})
        flagged = {x["path"].split("\\")[-1]: x["flag"] for x in al_g.get("examples", [])}
        check("check_textures flags each problem once on the right texture", not e and r["textures"]==7
              and al_g.get("flags")=={"uncompressed_large":1, "normal_map_format":1, "not_power_of_two":1, "no_mipmaps":1}
              and flagged=={"big.dds":"uncompressed_large", "rock_n.dds":"normal_map_format", "odd.dds":"not_power_of_two", "nomip.dds":"no_mipmaps"})
        check("check_textures: base-game textures counted, not flagged", gs.get("Skyrim - Textures0.bsa", {}).get("textures")==1
              and gs["Skyrim - Textures0.bsa"]["flags"]=={})
        check("check_textures reads a texture inside a compressed BSA", gs.get("CtTex.esp", {}).get("textures")==1
              and r["formats"].get("BC3")==2 and r["vram_bytes"] > 0)  # inbsa + vanilla
        check("check_textures lists unreadable files", [x["path"] for x in r.get("unreadable", [])]==["textures\\ct\\junk.dds"])
        e,t = call("check_textures", {"path": "textures/interface/ct/*"}); r = json.loads(t) if not e else {}
        check("check_textures: interface textures need no mipmaps", not e and r["textures"]==1 and r["groups"][0]["flags"]=={})
        e,t = call("check_textures", {"path": "textures/ct/*", "mod": "cttex.esp"}); r = json.loads(t) if not e else {}
        check("check_textures mod filter", not e and [g["mod"] for g in r["groups"]]==["CtTex.esp"])
        org.pl.order.remove("CtTex.esp"); del org.pl.st["CtTex.esp"]
        # -- vanilla_assets --
        va1_ = os.path.join(tmp, "gamedata", "Skyrim - Textures1.bsa"); va2_ = os.path.join(tmp, "gamedata", "Skyrim - Meshes1.bsa")
        _mk(va1_, {"textures\\va\\walls\\w1.dds": _dds(512, 512, b"DXT5", mips=10), "textures\\va\\walls\\w2.dds": _dds(2048, 1024, b"DXT5", mips=12),
                   "textures\\va\\walls\\w3.dds": _dds(1024, 1024, b"DXT5", mips=11), "textures\\va\\walls\\deep\\w4.dds": _dds(128, 128, b"DXT1", mips=8),
                   "textures\\va\\floor\\f1.dds": _dds(4096, 4096, b"DXT5", mips=13), "textures\\va\\floor\\f2.dds": _dds(512, 512, b"DXT5", mips=10),
                   "textures\\va\\roof\\r1.dds": _dds(512, 512, b"DXT5", mips=10)}, compress=True)
        _mk(va2_, {"meshes\\va\\walls\\w.nif": b"n", "meshes\\va\\walls\\v.nif": b"n"})
        tex("textures/va/walls/w3.dds", _dds(2048, 2048, b"DX10", mips=12, dx10=98))      # Address Library replaces one wall,
        tex("textures/va/roof/r1.dds", _dds(2048, 2048, b"DX10", mips=12, dx10=98))       # the only roof,
        tex("textures/va/walls/extra.dds", _dds(2048, 2048, b"DX10", mips=12, dx10=98))   # and adds a file the game doesn't have
        tex("meshes/va/walls/w.nif", b"n2")
        _mk(os.path.join(al, "CtTex.bsa"), {"textures\\va\\floor\\f2.dds": _dds(1024, 1024, b"DXT5", mips=11)}, compress=True)
        org.pl.order.append("CtTex.esp"); org.pl.st["CtTex.esp"] = mobase.PluginState.ACTIVE
        e,t = call("vanilla_assets", {"path": "textures/va"}); r = json.loads(t) if not e else {}
        vg = {g["folder"]: g for g in r.get("groups", [])}
        check("vanilla_assets counts the base game's textures per folder: still vanilla, replaced, and by which mod",
              not e and r["summary"] == {"base_game_files": 7, "replaced": 3, "vanilla": 4, "replaced_percent": 43}
              and [g["folder"] for g in r["groups"]] == ["textures\\va\\walls", "textures\\va\\floor", "textures\\va\\roof"]
              and (vg["textures\\va\\walls"]["files"], vg["textures\\va\\walls"]["vanilla"], vg["textures\\va\\walls"]["replaced"]) == (4, 3, 1)
              and vg["textures\\va\\walls"]["replaced_by"] == {"Address Library": 1} and vg["textures\\va\\floor"]["replaced_by"] == {"CtTex.esp": 1}
              and vg["textures\\va\\roof"]["replaced_percent"] == 100 and "vanilla_sizes" not in vg["textures\\va\\roof"])
        check("vanilla_assets: sizes of the textures still vanilla, and examples with their size and archive",
              vg["textures\\va\\walls"]["vanilla_sizes"] == {"256 or less": 1, "512": 1, "2K": 1} and vg["textures\\va\\floor"]["vanilla_sizes"] == {"4K+": 1}
              and {x["path"]: x["size"] for x in vg["textures\\va\\walls"]["examples"]}
                  == {"textures\\va\\walls\\deep\\w4.dds": "128x128", "textures\\va\\walls\\w1.dds": "512x512", "textures\\va\\walls\\w2.dds": "2048x1024"}
              and all(x["archive"] == "Skyrim - Textures1.bsa" for x in vg["textures\\va\\walls"]["examples"]))
        e,t = call("vanilla_assets", {"path": "textures/va", "depth": 2, "examples": 1}); r = json.loads(t) if not e else {}
        check("vanilla_assets: depth sets the folder level, examples how many files are named",
              not e and [(g["folder"], g["files"], g["vanilla"]) for g in r["groups"]] == [("textures\\va", 7, 4)] and len(r["groups"][0]["examples"]) == 1
              and r["groups"][0]["replaced_by"] == {"Address Library": 2, "CtTex.esp": 1})
        e,t = call("vanilla_assets", {"path": "textures/va", "max_groups": 1}); r = json.loads(t) if not e else {}
        check("vanilla_assets: max_groups cuts the list and says how many more", not e and len(r["groups"]) == 1 and r["more_groups"] == 2
              and r["summary"]["base_game_files"] == 7)
        e,t = call("vanilla_assets", {"kind": "meshes", "path": "meshes/va/*"}); r = json.loads(t) if not e else {}
        check("vanilla_assets kind=meshes counts .nif files, without sizes",
              not e and r["summary"] == {"base_game_files": 2, "replaced": 1, "vanilla": 1, "replaced_percent": 50}
              and r["groups"][0]["folder"] == "meshes\\va\\walls" and "vanilla_sizes" not in r["groups"][0]
              and r["groups"][0]["examples"] == [{"path": "meshes\\va\\walls\\v.nif", "archive": "Skyrim - Meshes1.bsa"}])
        e,t = call("vanilla_assets", {"kind": "both", "path": "*\\va\\*"}); r = json.loads(t) if not e else {}
        check("vanilla_assets kind=both", not e and r["summary"]["base_game_files"] == 9 and r["summary"]["vanilla"] == 5)
        _mk(va2_, {"meshes\\va\\walls\\w.nif": b"n", "meshes\\va\\walls\\v.nif": b"n",
                   "textures\\terrain\\va\\t1.dds": _dds(256, 256, b"DXT1", mips=9), "textures\\lod\\va1.dds": _dds(256, 256, b"DXT1", mips=9),
                   "textures\\actors\\character\\facegendata\\facetint\\va.esm\\0001.dds": _dds(512, 512, b"DXT1", mips=10),
                   "textures\\test\\va.dds": _dds(64, 64, b"DXT1", mips=7)})
        e,t = call("vanilla_assets", {"depth": 1}); r = json.loads(t) if not e else {}
        check("vanilla_assets leaves facegen, LOD and terrain, and test textures out, and says how many",
              not e and r["summary"]["left_out"] == {"lod": 2, "facegen": 1, "test": 1}
              and r["summary"]["base_game_files"] == 7 + 1 and "include_generated" in r["note"])   # + check_textures' vanilla.dds
        e,t = call("vanilla_assets", {"depth": 1, "include_generated": True}); r = json.loads(t) if not e else {}
        check("vanilla_assets include_generated=true counts them", not e and "left_out" not in r["summary"] and r["summary"]["base_game_files"] == 7 + 1 + 4)
        _mk(os.path.join(tmp, "gamedata", "ccVaTest001-Thing.bsa"), {"textures\\va\\walls\\w1.dds": _dds(1024, 1024, b"DXT5", mips=11),
                                                                      "textures\\va\\cc\\only.dds": _dds(1024, 1024, b"DXT5", mips=11)})
        org.pl.order.append("ccVaTest001-Thing.esl"); org.pl.st["ccVaTest001-Thing.esl"] = mobase.PluginState.ACTIVE
        tex("textures/va/walls/w2.dds", b"not a texture")   # w2 is no longer vanilla; w1 now comes from the Creation Club archive
        e,t = call("vanilla_assets", {"path": "textures/va", "examples": 0}); r = json.loads(t) if not e else {}
        vg = {g["folder"]: g for g in r.get("groups", [])}
        check("vanilla_assets: a Creation Club archive winning a base-game texture is not a mod replacing it; examples=0 names no files",
              not e and "textures\\va\\cc" not in vg and vg["textures\\va\\walls"]["replaced_by"] == {"Address Library": 2}
              and vg["textures\\va\\walls"]["vanilla"] == 2 and vg["textures\\va\\walls"]["vanilla_sizes"] == {"256 or less": 1, "1K": 1}
              and all("examples" not in g for g in r["groups"]))
        e,t = call("vanilla_assets", {"path": "textures/va", "creation_club": True}); r = json.loads(t) if not e else {}
        vg = {g["folder"]: g for g in r.get("groups", [])}
        check("vanilla_assets creation_club=true counts the files only Creation Club has too",
              not e and vg.get("textures\\va\\cc", {}).get("vanilla") == 1 and r["summary"]["base_game_files"] == 8)
        e,t = call("vanilla_assets", {"path": "textures/va/walls/w1.dds"}); r = json.loads(t) if not e else {}
        check("vanilla_assets: path can be one file", not e and r["summary"]["base_game_files"] == 1 and r["groups"][0]["examples"][0]["archive"] == "ccVaTest001-Thing.bsa")
        org.pl.order.remove("ccVaTest001-Thing.esl"); del org.pl.st["ccVaTest001-Thing.esl"]
        os.remove(os.path.join(tmp, "gamedata", "ccVaTest001-Thing.bsa")); os.remove(os.path.join(al, "textures", "va", "walls", "w2.dds"))
        _mk(va1_, {f"textures\\va\\bad\\b{i_}.dds": b"junk" for i_ in range(25)} | {"textures\\va\\bad\\ok.dds": _dds(512, 512, b"DXT5", mips=10)})
        e,t = call("vanilla_assets", {"path": "textures/va/bad"}); r = json.loads(t) if not e else {}
        check("vanilla_assets: textures whose header can't be read are counted, named up to 20, and the group says how many have no size",
              not e and r["groups"][0]["vanilla"] == 26 and r["groups"][0]["vanilla_sizes"] == {"512": 1} and r["groups"][0]["size_unknown"] == 25
              and len(r["unreadable"]) == 20 and r["more_unreadable"] == 5)
        e,t = call("vanilla_assets", {"kind": "sounds"})
        check("vanilla_assets: an unknown kind is refused", e and "textures" in t and "meshes" in t)
        e,t = call("vanilla_assets", {"path": "textures/nothing-here"}); r = json.loads(t) if not e else {}
        check("vanilla_assets: nothing matched is said, not an empty table", not e and r["summary"]["base_game_files"] == 0 and r["groups"] == [] and "No base-game" in r["note"])
        org.pl.order.remove("CtTex.esp"); del org.pl.st["CtTex.esp"]
        os.remove(va1_); os.remove(va2_); os.remove(os.path.join(al, "CtTex.bsa"))
        for rel_ in ("textures/va/walls/w3.dds", "textures/va/roof/r1.dds", "textures/va/walls/extra.dds", "meshes/va/walls/w.nif"):
            os.remove(os.path.join(al, *rel_.split("/")))
        # -- check_scripts --
        from fixtures import make_pex as _pexf, make_vmad as _vm, make_plugin as _mp0
        def zs0(s): return s.encode() + b"\0"
        scr = os.path.join(al, "scripts"); os.makedirs(scr, exist_ok=True)
        open(os.path.join(scr, "shared.pex"), "wb").write(_pexf("Shared", "", [("Own", "auto")]))
        open(os.path.join(scr, "child.pex"), "wb").write(_pexf("Child", "Base", [("Mine", "auto")]))
        open(os.path.join(scr, "vanilla.pex"), "wb").write(_pexf("Vanilla", "", []))
        _mk(os.path.join(al, "ScriptBase.bsa"), {
            "scripts\\shared.pex": _pexf("Shared", "", [("Own", "auto"), ("Extra", "auto")], {"": ["OnInit"], "Busy": ["OnInit"]}),
            "scripts\\base.pex": _pexf("Base", "", [("Inherited", "auto")])}, compress=True)
        misc = os.path.join(tmp, "gamedata", "Skyrim - Misc.bsa")
        _mk(misc, {"scripts\\vanilla.pex": _pexf("Vanilla", "", [("Old", "auto")])})
        i4 = struct.pack("<i", 1)
        org.plugin_files["ScriptBase.esp"] = _mp0(os.path.join(pdir, "ScriptBase.esp"), ["Skyrim.esm"], [])
        org.plugin_files["ScriptUser.esp"] = _mp0(os.path.join(pdir, "ScriptUser.esp"), ["Skyrim.esm"], [
            ("ACTI", 0x01000900, [("EDID", zs0("Lever")), ("VMAD", _vm([("Shared", [("Own", 3, i4), ("Extra", 3, i4)]),
                                                                       ("Child", [("Inherited", 3, i4), ("Mine", 3, i4)]),
                                                                       ("Ghost", [("Any", 3, i4)])]))], 0)])
        for pn in ("ScriptBase.esp", "ScriptUser.esp"):
            org.pl.order.append(pn); org.pl.st[pn] = mobase.PluginState.ACTIVE
        logdir = os.path.join(tmp, "docs", "Logs", "Script"); os.makedirs(logdir, exist_ok=True)
        plog = os.path.join(logdir, "Papyrus.0.log")
        with open(plog, "w", encoding="cp1252", newline="\r\n") as f:
            f.write("[11/22/2026 - 10:00:00AM] Papyrus log opened (PC-64)\n"
                    "[11/22/2026 - 10:00:01AM] warning: Property Gold on script Shared attached to (0001A2B3) cannot be initialized because the script no longer contains that property\n"
                    "[11/22/2026 - 10:00:02AM] error: Cannot open store for class \"GoneScript\", missing file?\n"
                    "[11/22/2026 - 10:00:03AM] error: Cannot call Foo() on a None object, aborting function call\n"
                    "stack:\n\t[ (00012345)].Child.OnUpdate() - \"Child.psc\" Line 12\n")
        e,t = call("check_scripts"); r = json.loads(t) if not e else {}
        ov, pr, lg = r.get("overrides", {}), r.get("properties", {}), r.get("log", {})
        g0 = (ov.get("groups") or [{}])[0]
        check("check_scripts: an override that lacks what the other copy has, marked when records set it",
              not e and len(ov.get("groups", [])) == 1 and (g0.get("winner"), g0.get("loser")) == ("Address Library", "ScriptBase.esp")
              and g0["examples"][0]["properties"] == ["extra"] and g0["examples"][0]["states"] == ["busy"]
              and g0["examples"][0]["set_by_records"] == ["extra"])
        check("check_scripts: overrides of the base game only counted", ov.get("official_losers") == 1)
        pg = {g["plugin"]: g for g in pr.get("groups", [])}.get("ScriptUser.esp", {})
        check("check_scripts: undeclared property and missing script, inherited property fine",
              pr.get("undeclared") == 1 and pr.get("missing_scripts") == 1 and pg.get("undeclared") == 1 and pg.get("missing_scripts") == 1
              and {(x["script"], x["property"]) for x in pg.get("examples", [])} == {("Shared", "Extra"), ("Ghost", None)})
        lgs = {g["script"]: g for g in lg.get("groups", [])}
        check("check_scripts: Papyrus log by script and the mod that wins it",
              lg.get("found") is True and lg.get("errors") == 2 and lg.get("warnings") == 1
              and lgs.get("shared", {}).get("mod") == "Address Library" and lgs.get("gonescript", {}).get("mod") == "missing"
              and lgs.get("child", {}).get("categories") == {"other": 1})
        e,t = call("check_scripts", {"parts": ["log"], "examples": 0}); r = json.loads(t) if not e else {}
        check("check_scripts parts and examples 0", not e and set(r) - {"note"} == {"log"} and all(g["examples"] == [] for g in r["log"]["groups"]))
        os.rename(plog, plog + ".off")
        e,t = call("check_scripts", {"parts": ["log"]}); r = json.loads(t) if not e else {}
        check("check_scripts: no log says how to turn logging on", not e and r["log"]["found"] is False and "bEnableLogging" in r["log"]["note"])
        e,t = call("check_scripts", {"parts": ["nope"]})
        check("check_scripts refuses an unknown part", e)
        for pn in ("ScriptBase.esp", "ScriptUser.esp"):
            org.pl.order.remove(pn); del org.pl.st[pn]
        os.remove(misc); os.remove(plog + ".off"); shutil.rmtree(scr); os.remove(os.path.join(al, "ScriptBase.bsa"))
        # -- check_animations --
        from fixtures import make_hkx as _hkx
        def put(root, rel, data):
            fp = os.path.join(root, *rel.split("/")); os.makedirs(os.path.dirname(fp), exist_ok=True)
            open(fp, "wb").write(data if isinstance(data, bytes) else data.encode())
            return fp
        made = []
        for rel, kind in (("meshes/an/se.hkx", "se"), ("meshes/an/le.hkx", "le"), ("meshes/an/x.hkx", "xml"), ("meshes/an/junk.hkx", "junk")):
            made.append(put(al, rel, _hkx(kind)))
        oarm = "meshes/actors/character/animations/openanimationreplacer/antest/"  # lower case: Linux test file system
        made += [put(al, oarm + "config.json", '{"name": "AnTest"}'), put(al, oarm + "sub1/config.json", '\ufeff{"priority": 1}'),
                 put(al, oarm + "sub1/a.hkx", _hkx("se")), put(al, oarm + "sub2/b.hkx", _hkx("se")),
                 put(al, oarm + "sub3/config.json", "{bad"), put(al, oarm + "sub3/c.hkx", _hkx("se"))]
        darm = "meshes/actors/character/animations/dynamicanimationreplacer/_customconditions/"
        made += [put(al, darm + "100/_conditions.txt", "IsFemale()"), put(al, darm + "100/a.hkx", _hkx("se")),
                 put(al, darm + "200/b.hkx", _hkx("se"))]
        beh = "meshes/actors/character/behaviors/"
        po = os.path.join(org.modsPath(), "Pandora_Output")
        made += [put(po, beh + "1hm_behavior.hkx", _hkx("se")),
                 put(po, "Pandora_Engine/PreviousOutput.txt",
                     "\ufeffC:\\Games\\Skyrim Special Edition\\Data\\meshes\\actors\\character\\Behaviors\\0_master.hkx\r\n"
                     "C:\\Games\\Skyrim Special Edition\\Data\\meshes\\actors\\character\\Behaviors\\1hm_behavior.hkx\r\n"
                     "C:\\Games\\Skyrim Special Edition\\Data\\meshes\\actors\\character\\Behaviors\\gone.hkx\r\n")]
        anim_bsa = os.path.join(tmp, "gamedata", "Skyrim - Animations.bsa")
        _mk(anim_bsa, {"meshes\\an\\se.hkx": _hkx("se"), "meshes\\actors\\character\\behaviors\\1hm_behavior.hkx": _hkx("se")})
        ussep_bsa = os.path.join(al, "Unofficial Skyrim Special Edition Patch.bsa")
        _mk(ussep_bsa, {"meshes\\actors\\character\\behaviors\\1hm_behavior.hkx": _hkx("se")})
        made += [anim_bsa, ussep_bsa]
        org.pl.order.append("Unofficial Skyrim Special Edition Patch.esp"); org.pl.st["Unofficial Skyrim Special Edition Patch.esp"] = mobase.PluginState.ACTIVE
        e,t = call("check_animations", {"path": "meshes/an/*"}); r = json.loads(t) if not e else {}
        ga = {g["mod"]: g for g in r.get("groups", [])}.get("Address Library", {})
        check("check_animations: formats and classes of the winners",
              not e and r["files"] == 4 and r["formats"] == {"se": 1, "le": 1, "tagfile": 0, "xml": 1, "unknown": 1}
              and r["classes"]["replaces_game"] == 1 and r["classes"]["new"] == 3 and r["problems"] == {"le": 1, "xml": 1}
              and [x["path"] for x in r.get("unreadable", [])] == ["meshes\\an\\junk.hkx"])
        check("check_animations: problem files come first in the examples",
              [x["format"] for x in ga.get("examples", [])][:2] in (["le", "xml"], ["xml", "le"]))
        e,t = call("check_animations"); r = json.loads(t) if not e else {}
        oarp = oarm.lower().replace("/", "\\")
        check("check_animations: OAR folder without config and a bad config",
              not e and {"path": oarp + "sub2", "owner": "Address Library"} in r["oar"]["folders_without_config"]
              and [x["path"] for x in r["oar"]["bad_configs"]] == [oarp + "sub1\\config.json", oarp + "sub3\\config.json"]  # BOM, invalid
              and r["oar"]["configs"] >= 3)
        check("check_animations: DAR folder without _conditions.txt",
              [x["path"] for x in r["dar"]["folders_without_conditions"]] == [darm.lower().replace("/", "\\") + "200"])
        pd = r.get("pandora", {})
        behp = beh.replace("/", "\\")
        check("check_animations: Pandora files another mod wins, missing ones, and lost USSEP fixes",
              pd.get("found") is True and pd["output_mod"] == "Pandora_Output" and pd["files_last_run"] == 3
              and pd["not_won"] == [{"path": behp + "0_master.hkx", "winner": "New Behavior"}]
              and pd["missing"] == [behp + "gone.hkx"]
              and pd["overrides_mod_files"] == [{"path": behp + "1hm_behavior.hkx", "mods": ["Unofficial Skyrim Special Edition Patch.esp"]}]
              and pd["ussep_patch_not_in_last_run"] is True)
        e,t = call("check_animations", {"mod": "pandora_output", "examples": 0}); r = json.loads(t) if not e else {}
        check("check_animations mod filter and examples 0", not e and [g["mod"] for g in r["groups"]] == ["Pandora_Output"]
              and r["groups"][0]["examples"] == [])
        os.rename(os.path.join(po, "Pandora_Engine", "PreviousOutput.txt"), os.path.join(po, "Pandora_Engine", "PreviousOutput.off"))
        e,t = call("check_animations", {"path": "meshes/an/*"}); r = json.loads(t) if not e else {}
        check("check_animations: no Pandora list is not an error", not e and r["pandora"]["found"] is False)
        os.makedirs(os.path.join(po, "Pandora_Engine", "PreviousOutput.txt"))  # a folder where the list should be: can't be read
        e,t = call("check_animations", {"path": "meshes/an/*"}); r = json.loads(t) if not e else {}
        check("check_animations: an unreadable Pandora list is not an error", not e and r["pandora"]["found"] is False
              and "PreviousOutput.txt" in r["pandora"]["note"])
        os.rmdir(os.path.join(po, "Pandora_Engine", "PreviousOutput.txt"))
        made.append(os.path.join(po, "Pandora_Engine", "PreviousOutput.off")); made.remove(os.path.join(po, "Pandora_Engine", "PreviousOutput.txt"))
        for fp in made: os.remove(fp)
        for top in (os.path.join(al, "meshes"), os.path.join(po, "meshes")):  # prune the folders the test made, if now empty
            for dp in sorted((d for d, _, _ in os.walk(top)), reverse=True):
                if not os.listdir(dp): os.rmdir(dp)
        org.pl.order.remove("Unofficial Skyrim Special Edition Patch.esp"); del org.pl.st["Unofficial Skyrim Special Edition Patch.esp"]
        # -- check_interface --
        from fixtures import make_swf as _swf
        nb = os.path.join(org.modsPath(), "New Behavior")
        ui_bsa = os.path.join(tmp, "gamedata", "Skyrim - Interface.bsa")
        _mk(ui_bsa, {"interface\\bookmenu.swf": _swf("zlib", exports=["__Packages.Shared.GlobalFunc"]),
                     "interface\\fonts_en.swf": _swf("zlib", fonts=["Dragon_script", "Controller  Buttons"]),
                     "interface\\fontconfig.txt": b'fontlib "Interface\\fonts_en.swf"\r\n'})
        made = [ui_bsa,
                put(al, "interface/bookmenu.swf", _swf("zlib", imports=["skyui/itemcard.swf"])),
                put(al, "interface/as3.swf", _swf("zlib", as3=True)), put(al, "interface/z.swf", _swf("lzma", 17)),
                put(al, "interface/junk.swf", b"no flash here"),
                put(al, "interface/fontconfig.txt", '\ufefffontlib "Interface\\Fonts_EN.swf"\r\nfontlib "Interface\\gone.swf"\r\n'
                    'map "$A" = "dragon_script" Normal\r\nmap "$B" = "NoSuchFont" Normal\r\n'),
                put(al, "interface/translations/x_english.txt", "\ufeff$X\tx".encode("utf-16-le")),
                put(al, "interface/translations/y_english.txt", "$Y\ty"),
                put(nb, "interface/bookmenu.swf", _swf("none", 10, exports=["__Packages.Shared.GlobalFunc"])),
                put(nb, "interface/translations/x_english.txt", "\ufeff$X\tx2".encode("utf-16-le"))]
        e,t = call("check_interface"); r = json.loads(t) if not e else {}
        gi = {g["mod"]: g for g in r.get("groups", [])}
        check("check_interface: classes, compression and problems",
              not e and r["files"] == 4 and r["classes"] == {"game": 1, "replaces_game": 1, "new": 2}
              and r["compression"] == {"none": 1, "zlib": 2, "lzma": 1} and r["problems"] == {"as3": 1, "lost_skyui": 1}
              and [x["path"] for x in r.get("unreadable", [])] == ["interface\\junk.swf"])
        check("check_interface: a SkyUI-based menu lost to another mod's copy",
              r.get("lost_skyui") == [{"path": "interface\\bookmenu.swf", "winner": "New Behavior", "skyui_copies": ["Address Library"]}]
              and r.get("as3") == [{"path": "interface\\as3.swf", "owner": "Address Library"}])
        check("check_interface: problem files come first in the examples",
              gi.get("Address Library", {}).get("examples", [{}])[0].get("path") == "interface\\as3.swf"
              and gi.get("New Behavior", {}).get("examples", [{}])[0].get("also") == ["Address Library", "Skyrim - Interface.bsa"])
        fo = r.get("fonts", {})
        check("check_interface: fontconfig libraries and fonts",
              fo.get("found") is True and fo["owner"] == "Address Library" and fo["missing_fontlibs"] == ["interface\\gone.swf"]
              and fo["fontlibs"] == [{"path": "interface\\fonts_en.swf", "owner": "Skyrim - Interface.bsa", "fonts": 2}]
              and fo["missing_fonts"] == [{"name": "$B", "font": "NoSuchFont"}])
        tr = r.get("translations", {})
        check("check_interface: translation encoding and files two mods provide",
              tr.get("files") == 2 and tr["not_utf16"] == [{"path": "interface\\translations\\y_english.txt", "owner": "Address Library",
                                                            "start": "24590979"}]  # "$Y\ty"
              and tr["same_name"] == [{"path": "interface\\translations\\x_english.txt", "winner": "New Behavior", "also": ["Address Library"]}])
        oar_swf = put(al, "meshes/actors/character/animations/openanimationreplacer/m/x.swf", _swf("zlib"))
        e,t = call("check_interface", {"path": "meshes/*"}); r = json.loads(t) if not e else {}
        check("check_interface: a .swf in an OAR folder is counted, not an error", not e and r["files"] == 1 and r["classes"]["new"] == 1)
        os.remove(oar_swf)
        for dp in sorted((d for d, _, _ in os.walk(os.path.join(al, "meshes"))), reverse=True):
            if not os.listdir(dp): os.rmdir(dp)
        e,t = call("check_interface", {"mod": "new behavior", "examples": 0}); r = json.loads(t) if not e else {}
        check("check_interface mod filter and examples 0", not e and [g["mod"] for g in r["groups"]] == ["New Behavior"]
              and r["groups"][0]["examples"] == [] and r["fonts"]["found"] is True)
        os.remove(os.path.join(al, "interface", "fontconfig.txt"))
        _mk(ui_bsa, {"interface\\bookmenu.swf": _swf("zlib")})
        e,t = call("check_interface", {"path": "interface/z.swf"}); r = json.loads(t) if not e else {}
        check("check_interface: no fontconfig is not an error", not e and r["fonts"] == {"found": False} and r["files"] == 1
              and r["compression"] == {"none": 0, "zlib": 0, "lzma": 1} and r["versions"] == {"17": 1})
        made.remove(os.path.join(al, "interface", "fontconfig.txt"))
        for fp in made: os.remove(fp)
        for top in (os.path.join(al, "interface"), os.path.join(nb, "interface")):
            for dp in sorted((d for d, _, _ in os.walk(top)), reverse=True):
                if not os.listdir(dp): os.rmdir(dp)
        # -- snapshot / diff_since --
        snap_dir = os.path.join(org.profilePath(), "mo2mcp_snapshots")
        order_saved, active_saved = list(org.ml.order), set(org.ml.active)
        e,t = call("snapshot", {"name": "Before"}); r = json.loads(t) if not e else {}
        check("snapshot writes its file into the profile", not e and os.path.isfile(r.get("file", "")) and r["name"] == "Before"
              and os.path.dirname(r["file"]) == snap_dir and r["files"] > 0 and r["mods"] > 0)
        e,t = call("snapshot", {"name": "before"})
        check("snapshot refuses a name that is taken", e and "already" in t)
        tex = org.ml.mods["Tex Mod"].p
        added_f = os.path.join(tex, "textures", "rocks", "new.dds"); open(added_f, "wb").write(b"new")
        fx = os.path.join(tex, "textures", "effects", "fx.dds"); fx_t = os.path.getmtime(fx); os.utime(fx, (fx_t + 500, fx_t + 500))
        org.ml.active.discard("Ice Skating")
        org.ml.order.remove("Step - TexGen_Output"); org.ml.order.append("Step - TexGen_Output")
        add_mod("Snap New", {"meshes/snapnew.nif": ("n", 0)})
        e,t = call("diff_since", {"name": "before"}); r = json.loads(t) if not e else {}
        fa = {g["owner"]: g["examples"] for g in r.get("files", {}).get("added", [])}
        check("diff_since: mods added, switched off and moved",
              not e and r["mods"]["added"] == [{"name": "Snap New", "separator": False}] and r["mods"]["disabled"] == ["Ice Skating"]
              and r["mods"]["moved"] == ["Step - TexGen_Output"] and r["since"][:10] == time.strftime("%Y-%m-%d"))
        want_totals = {k: 0 for k in r.get("totals", {})} | {"mods_added": 1, "mods_disabled": 1, "mods_moved": 1,
                                                             "files_added": 2, "files_removed": 1, "files_content_changed": 1}
        check("diff_since: nothing else changed", not e and r["totals"] == want_totals)
        co = json.loads(call("check_outputs")[1])["outputs"]
        check("diff_since keeps check_outputs' verdict, reasons and hints",
              r["outputs"] == [{k: row[k] for k in ("mod", "verdict", "reasons", "hints") if k in row}
                               for row in co if row.get("verdict") != "up to date"]
              and any("hints" in o for o in r["outputs"]))
        check("diff_since: files added, changed and gone with the switched-off mod",
              fa.get("Snap New") == ["meshes\\snapnew.nif"] and fa.get("Tex Mod") == ["textures\\rocks\\new.dds"]
              and {"owner": "Tex Mod", "files": 1, "examples": ["textures\\effects\\fx.dds"]} in r["files"]["content_changed"]
              and any(g["owner"] == "Ice Skating" for g in r["files"]["removed"]) and isinstance(r.get("outputs"), list))
        e,t = call("diff_since"); r = json.loads(t) if not e else {}
        check("diff_since without a name lists the snapshots", not e and [x["name"] for x in r["snapshots"]] == ["Before"])
        open(os.path.join(snap_dir, "2026-01-01 0000 Junk.json.gz"), "w").write("not a snapshot")
        e,t = call("diff_since", {"name": "junk"})
        check("diff_since names a damaged snapshot", e and "Junk.json.gz" in t)
        e,t = call("diff_since", {"name": "nope"})
        check("diff_since: unknown snapshot", e and "Before" in t)
        shutil.rmtree(snap_dir); os.remove(added_f); os.utime(fx, (fx_t, fx_t))
        org.ml.order[:] = order_saved; org.ml.active.clear(); org.ml.active.update(active_saved)
        shutil.rmtree(org.ml.mods.pop("Snap New").p)
        # -- inspect_save --
        from fixtures import make_ess as _ess
        sdir = os.path.join(org.profilePath(), "saves"); os.makedirs(sdir, exist_ok=True)
        e,t = call("inspect_save")
        check("inspect_save: no saves names the folder", e and sdir in t)
        old_s = os.path.join(sdir, "Save1_Older.ess"); open(old_s, "wb").write(_ess(["Skyrim.esm"], player="Old"))
        os.utime(old_s, (time.time() - 3600, time.time() - 3600))
        new_s = os.path.join(sdir, "Save2_Newer.ess")
        open(new_s, "wb").write(_ess(["Skyrim.esm", "AsIs.esp", "Gone.esp", "Overrides.ESP", "Dependent.esp"], ["Light.esp"], papyrus=50000))
        open(new_s[:-4] + ".skse", "wb").write(b"x" * 123)
        org.pl.st["Dependent.esp"] = mobase.PluginState.INACTIVE
        add_mod("Switched Off Mod", {"OffPlugin.esp": ("p", 0)}, active=False)
        open(new_s, "wb").write(_ess(["Skyrim.esm", "AsIs.esp", "Gone.esp", "Overrides.ESP", "Dependent.esp", "OffPlugin.esp"], ["Light.esp"], papyrus=50000))
        e,t = call("inspect_save"); r = json.loads(t) if not e else {}
        check("inspect_save: the newest save, missing and new plugins (case doesn't count)",
              not e and r["file"].endswith("Save2_Newer.ess") and r["save"]["player"] == "Tester" and r["save"]["compression"] == "lz4"
              and r["plugins"]["missing"] == [{"plugin": "Gone.esp", "status": "not installed"}, {"plugin": "Dependent.esp", "status": "disabled"},
                                              {"plugin": "OffPlugin.esp", "status": "mod disabled: Switched Off Mod"}]
              and "Big.esp" in r["plugins"]["new"] and "Overrides.esp" not in r["plugins"]["new"] and "Light.esp" not in r["plugins"]["new"]
              and r["plugins"]["in_save"] == 6 and r["plugins"]["light_in_save"] == 1)
        check("inspect_save: sections, change forms, co-save and recent saves",
              r["sections"][0]["name"] == "Papyrus" and r["change_forms"]["by_type"][0]["type"] == "ACHR"
              and r["skse_cosave_bytes"] == 123 and [x["file"] for x in r["recent"]] == ["Save2_Newer.ess", "Save1_Older.ess"])
        e,t = call("moth_report", {"remember": False}); r = json.loads(t) if not e else {}
        check("moth_report: the newest save needs plugins that aren't on: red, each named with why (as inspect_save)",
              not e and r["verdict"] == "red" and "Your newest save (Save 2) needs 3 plugins that aren't on: Gone.esp (not installed), "
              "Dependent.esp (switched off), OffPlugin.esp (its mod Switched Off Mod is switched off)" in r["text"]
              and "Newest save: Save 2 (Tester, level 3, Riverwood)" in r["text"])
        e,t = call("inspect_save", {"save": "older"}); r = json.loads(t) if not e else {}
        check("inspect_save picks a save by part of its name", not e and r["save"]["player"] == "Old" and "skse_cosave_bytes" not in r)
        open(old_s, "wb").write(_ess(["Skyrim.esm"])[:200])
        e,t = call("inspect_save", {"save": "older"})
        check("inspect_save names a damaged save", e and "Save1_Older.ess" in t)
        open(new_s, "wb").write(_ess(["Skyrim.esm"], damage="filetime"))
        e,t = call("inspect_save", {"save": "newer"}); r = json.loads(t) if not e else {}
        check("inspect_save: an impossible save date is shown, not a crash, also in recent",
              not e and r["save"]["saved"].startswith("invalid date") and r["recent"][0]["saved"].startswith("invalid date"))
        add_mod("Script Mod", {"scripts/MyQuestScript.pex": ("p", 0)})
        open(os.path.join(sdir, "Save3_Pap.ess"), "wb").write(_ess(["Skyrim.esm"], scripts={"GoneScript": 2, "MyQuestScript": 5}))
        e,t = call("inspect_save", {"save": "save3"}); r = json.loads(t) if not e else {}
        pp_ = r.get("papyrus", {})
        check("inspect_save papyrus: counts, top scripts with their mod, orphans (case-insensitive .pex lookup)",
              not e and pp_.get("found") is True and pp_.get("version") == 6 and pp_.get("scripts_defined") == 2
              and pp_.get("instances") == 7
              and pp_.get("top_scripts", [None])[0] == {"script": "MyQuestScript", "instances": 5, "mod": "Script Mod"}
              and pp_.get("orphaned") == [{"script": "GoneScript", "instances": 2}] and "ReSaver" in r.get("note", ""))
        e,t = call("inspect_save", {"save": "save3", "max_scripts": 1}); r = json.loads(t) if not e else {}
        check("inspect_save papyrus: max_scripts limits top_scripts", not e and len(r["papyrus"]["top_scripts"]) == 1)
        open(os.path.join(sdir, "Save4_BadPap.ess"), "wb").write(_ess(["Skyrim.esm"], scripts={"A": 1}, damage="pap_index"))
        e,t = call("inspect_save", {"save": "save4"}); r = json.loads(t) if not e else {}
        check("inspect_save papyrus: a damaged Papyrus block is an error entry, the rest still answers",
              not e and r["papyrus"]["found"] is True and "string table" in r["papyrus"]["error"]
              and r["save"]["player"] == "Tester" and "missing" in r["plugins"])
        open(os.path.join(sdir, "Save5_NoPap.ess"), "wb").write(_ess(["Skyrim.esm"], papyrus=0))
        e,t = call("inspect_save", {"save": "save5"}); r = json.loads(t) if not e else {}
        check("inspect_save papyrus: an empty Papyrus block is found: false", not e and r["papyrus"] == {"found": False})
        open(os.path.join(sdir, "Save6_Undef.ess"), "wb").write(_ess(["Skyrim.esm"], scripts={"MyQuestScript": 20}, damage="pap_undef"))
        e,t = call("inspect_save", {"save": "save6"}); r = json.loads(t) if not e else {}
        check("inspect_save papyrus: instances of an undefined script are orphans marked undefined",
              not e and r["papyrus"].get("orphaned") == [{"script": "self", "instances": 1, "undefined": True}])
        open(os.path.join(sdir, "Save7_Base.ess"), "wb").write(_ess(["Skyrim.esm"], scripts={f"Gone{n:03}": 1 for n in range(60)} | {"ObjectReference": 1}))
        add_mod("Bad Archive", {"Big.bsa": ("garbage", 0)})
        e,t = call("inspect_save", {"save": "save7"}); r = json.loads(t) if not e else {}
        pp_ = r.get("papyrus", {})
        check("inspect_save papyrus: unreadable archives listed, a warning when built-in scripts look orphaned, orphans capped",
              not e and any(u["archive"] == "Big.bsa" for u in pp_.get("archives_unreadable", []))
              and "ObjectReference" in pp_.get("warning", "") and len(pp_["orphaned"]) == 50 and pp_.get("orphaned_more") == 11)
        org.ml.order.remove("Bad Archive"); org.ml.active.discard("Bad Archive"); shutil.rmtree(org.ml.mods.pop("Bad Archive").p)
        org.ml.order.remove("Script Mod"); org.ml.active.discard("Script Mod"); shutil.rmtree(org.ml.mods.pop("Script Mod").p)
        org.pl.st["Dependent.esp"] = mobase.PluginState.ACTIVE
        shutil.rmtree(sdir); org.ml.order.remove("Switched Off Mod"); shutil.rmtree(org.ml.mods.pop("Switched Off Mod").p)
        # -- missing_assets (records asking for files nothing provides) --
        from fixtures import make_plugin as _mp
        def zs(s): return s.encode() + b"\0"
        org.plugin_files["Skyrim.esm"] = _mp(os.path.join(pdir, "Skyrim.esm"), [], [
            ("STAT", 0x000900, [("EDID", zs("VanillaRock")), ("MODL", zs("vanillamissing.nif"))], 0)], flags=1)
        src = _mp(os.path.join(tmp, "Assets_src.esp"), ["Skyrim.esm"], [
            ("STAT", 0x01000800, [("EDID", zs("Loose")), ("MODL", zs("test\\x.nif"))], 0),
            ("STAT", 0x01000801, [("EDID", zs("InBsa")), ("MODL", zs("Meshes/Test/Y.nif"))], 0),
            ("STAT", 0x01000802, [("EDID", zs("Nobody")), ("MODL", zs("nobody.nif"))], 0),
            ("STAT", 0x01000803, [("EDID", zs("Vanilla")), ("MODL", zs("vanillamissing.nif"))], 0),
            ("STAT", 0x01000804, [("EDID", zs("Lod")), ("MODL", zs("lod\\x.nif"))], 0),
            ("STAT", 0x01000805, [("EDID", zs("Tex")), ("MODL", zs("test\\tex.nif"))], 0),
            ("STAT", 0x01000806, [("EDID", zs("Broken")), ("MODL", zs("test\\broken.nif"))], 0),
            ("STAT", 0x01000807, [("EDID", zs("Van")), ("MODL", zs("test\\van.nif"))], 0),
            ("STAT", 0x01000808, [("EDID", zs("Cc")), ("MODL", zs("test\\cc.nif"))], 0),
            ("STAT", 0x01000809, [("EDID", zs("Inh")), ("MODL", zs("test\\inh.nif"))], 0),
            ("STAT", 0x0100080A, [("EDID", zs("Skin")), ("MODL", zs("test\\skin.nif"))], 0),
            ("STAT", 0x0100080B, [("EDID", zs("Unread")), ("MODL", zs("test\\unread.nif"))], 0)])
        open(os.path.join(sse, "meshes", "test", "unread.nif"), "wb").write(_nif([("BSTriShape", _sh(-1)),
            ("BSLightingShaderProperty", _ls(0, 0, 0, 2)), ("BSShaderTextureSet", _ts(
                ["textures\\test\\present_d.dds", "", "", "", "", "", "textures\\unread_gone.dds", ""]))]))
        open(os.path.join(sse, "meshes", "test", "skin.nif"), "wb").write(_nif([("BSTriShape", _sh(-1)),
            ("BSLightingShaderProperty", _ls(5, 0x2, 0, 2)), ("BSShaderTextureSet", _ts(["textures\\actors\\skin_gone.dds"]))]))
        open(os.path.join(sse, "meshes", "test", "tex.nif"), "wb").write(_nif([("BSShaderTextureSet", _ts(
            ["textures\\test\\present_d.dds", "textures\\nope_n.dds", "", "", "", "Data/Textures/Test/Present_M.dds", "textures\\lod\\x.dds", ""]))]))
        open(os.path.join(sse, "meshes", "test", "broken.nif"), "wb").write(b"Gamebryo File Format, Version 20.2.0.7\n" + bytes(9))
        gd = os.path.join(tmp, "gamedata"); os.makedirs(gd, exist_ok=True)
        inh = _nif([("BSShaderTextureSet", _ts(["textures\\inherited_gone.dds"]))])
        _mk(os.path.join(gd, "Skyrim - Meshes0.bsa"), {"meshes\\test\\van.nif": _nif([("BSShaderTextureSet", _ts(["textures\\vanilla_gone.dds"]))]),
                                                       "meshes\\test\\inh.nif": inh})
        open(os.path.join(sse, "meshes", "test", "inh.nif"), "wb").write(inh)
        _mk(os.path.join(gd, "ccTest.bsa"), {"meshes\\test\\cc.nif": _nif([("BSShaderTextureSet", _ts(["textures\\cc_gone.dds"]))])})
        org.pl.order.append("ccTest.esl"); org.pl.st["ccTest.esl"] = mobase.PluginState.ACTIVE
        add_plugin("Assets.esp", open(src, "rb").read(), ["Skyrim.esm"])
        e,t = call("missing_assets"); r=json.loads(t)
        g = r["groups"][0] if r.get("groups") else {}
        check("missing_assets reports only the path nothing provides", not e and r["missing"]==1 and len(r["groups"])==1
              and g.get("plugin")=="Assets.esp" and g.get("types")=={"STAT":1} and g.get("files")==1
              and g.get("examples")==[{"path":"meshes\\nobody.nif","field":"MODL","record":"STAT Nobody [Assets.esp:000802]"}])
        check("missing_assets: vanilla paths counted, not listed", r.get("vanilla_missing")==1)
        check("missing_assets: unreadable plugins listed", any(x["plugin"]=="Broken.esp" for x in r.get("unreadable", [])))
        e,t = call("missing_assets", {"include_official":True}); r=json.loads(t)
        check("missing_assets include_official lists Bethesda's own missing paths",
              not e and any(g["plugin"]=="Skyrim.esm" and g["examples"][0]["path"]=="meshes\\vanillamissing.nif" for g in r["groups"]))
        org.pl.offthread = 0
        e,t = call("missing_assets", {"plugins":["Fix.esp"]}); r=json.loads(t)
        check("missing_assets plugins filter", not e and r["groups"]==[] and r["missing"]==0)
        e,t = call("missing_assets"); nt = json.loads(t).get("nif_textures", {}) if not e else {}
        g = nt.get("groups", [{}])[0] if nt.get("groups") else {}
        check("missing_assets: missing textures inside meshes, by the mod that ships the mesh",
              not e and nt.get("missing")==2 and len(nt["groups"])==1 and g.get("mod")=="SSE Engine Fixes" and g.get("nifs")==2
              and {"nif":"meshes\\test\\tex.nif","slot":"normal","path":"textures\\nope_n.dds"} in g.get("examples", []))
        check("missing_assets: a missing texture in a slot the vanilla shader doesn't read stays counted, labelled, "
              "with the shader type and the slot's use, and counted on its own line",
              {"nif":"meshes\\test\\unread.nif","slot":"multilayer","path":"textures\\unread_gone.dds","shader":"Default",
               "use":"multilayer","vanilla_reads":False} in g.get("examples", [])
              and nt.get("vanilla_unread")==1 and g.get("vanilla_unread")==1 and "Community Shaders may read" in json.loads(t).get("note", ""))
        check("missing_assets: unreadable meshes listed, base-game meshes skipped",
              "meshes\\test\\broken.nif" in [x["nif"] for x in nt.get("unreadable_nifs", [])]
              and "meshes\\test\\van.nif" not in [x["nif"] for x in nt.get("unreadable_nifs", [])] and nt.get("nifs_read")==4)  # tex.nif, inh.nif, skin.nif, unread.nif
        check("missing_assets: Creation Club archives skipped like the base game", "cc_gone" not in json.dumps(nt))
        check("missing_assets: a missing texture the base-game copy also names is only counted",
              "inherited_gone" not in json.dumps(nt.get("groups", [])) and nt.get("vanilla_missing")==1)
        check("missing_assets: skin-tint textures (replaced by the race's skin at runtime) not reported", "skin_gone" not in json.dumps(nt))
        check("missing_assets: generated LOD meshes not read", "meshes\\lod\\x.nif" not in [x["nif"] for x in nt.get("unreadable_nifs", [])])
        e,t = call("missing_assets", {"nif_textures": False})
        check("missing_assets nif_textures off", not e and "nif_textures" not in json.loads(t))
        e,t = call("record_conflicts", {"plugins":["Fix.esp"], "ignore":["Old.esp"]})
        check("plugin names resolved on MO2's GUI thread", not e and org.pl.offthread==0)
        e,t = call("missing_assets", {"plugins":["NoSuch.esp"]})
        check("missing_assets unknown plugin name is an error", e and "NoSuch.esp" in t)
        org.pl.order.remove("ccTest.esl"); del org.pl.st["ccTest.esl"]
        org.pl.order.remove("Assets.esp"); del org.pl.st["Assets.esp"]; del org.plugin_files["Skyrim.esm"]
        org.pl.order.remove("Bwin.esp"); del org.pl.st["Bwin.esp"]
        # -- check_archives --
        from fixtures import make_bsa as ab_
        from mo2_mcp import bsa as abs_
        aroot_ = os.path.join(tmp, "mods"); afiles_ = {"textures\\arc\\one.dds": b"A" * 300}
        def amod_(mod, archive, version=105, compress=True):
            os.makedirs(os.path.join(aroot_, mod), exist_ok=True)
            return ab_(os.path.join(aroot_, mod, archive), afiles_, compress=compress, version=version) or os.path.join(aroot_, mod, archive)
        amod_("Arc A", "ArcA.bsa"); amod_("Arc LE", "ArcLE.bsa", version=104, compress=False); amod_("Arc Lost", "Lost.bsa")
        amod_("Arc Off", "ArcOff - Textures.bsa"); amod_("Arc Dup1", "Dup.bsa"); amod_("Arc Dup2", "Dup.bsa")
        araw_ = open(os.path.join(aroot_, "Arc A", "ArcA.bsa"), "rb").read(); ae_ = abs_.read_index(os.path.join(aroot_, "Arc A", "ArcA.bsa"))[0]
        abad_ = bytearray(araw_); abad_[ae_.offset + 8:ae_.offset + 16] = b"\xff" * 8
        open(os.path.join(aroot_, "Arc A", "ArcA.bsa"), "wb").write(bytes(abad_))
        amods_ = ["Arc A", "Arc LE", "Arc Lost", "Arc Off", "Arc Dup1", "Arc Dup2"]
        for n_ in amods_:
            org.ml.order.append(n_); org.ml.mods[n_] = Mod(n_, os.path.join(aroot_, n_)); org.ml.active.add(n_)
        for pn_, on_ in (("ArcA.esp", True), ("ArcLE.esp", True), ("ArcOff.esp", False), ("Dup.esp", True)):
            org.pl.order.append(pn_); org.pl.st[pn_] = mobase.PluginState.ACTIVE if on_ else mobase.PluginState.INACTIVE
        try:
            e,t = call("check_archives"); r = json.loads(t) if not e else {}
            if e: print("check_archives error:", t)
            pr_ = {(x["archive"], x["mod"]): x["problem"] for x in r.get("problems", [])}
            check("check_archives: an LE archive, an archive nothing loads, one whose plugin is off, an overridden copy",
                  not e and "LE archive" in pr_.get(("ArcLE.bsa", "Arc LE"), "")
                  and "no plugin named Lost.esp" in pr_.get(("Lost.bsa", "Arc Lost"), "")
                  and "ArcOff.esp is disabled" in pr_.get(("ArcOff - Textures.bsa", "Arc Off"), "")
                  and "overridden by Arc Dup2" in pr_.get(("Dup.bsa", "Arc Dup1"), "")
                  and ("Dup.bsa", "Arc Dup2") not in pr_ and ("ArcA.bsa", "Arc A") not in pr_
                  and r["summary"]["archives"] >= 6)
            e,t = call("check_archives", {"deep": True, "mod": "Arc A"}); rd_ = json.loads(t) if not e else {}
            check("check_archives: the deep check finds a damaged file the quick one doesn't; mod filter",
                  not e and rd_["summary"]["archives"] == 1 and "1 damaged" in rd_["problems"][0]["problem"]
                  and rd_["problems"][0]["damaged"] == ["textures\\arc\\one.dds"])
            e,t = call("check_archives", {"deep": True})
            check("check_archives: a deep run needs one mod", e and "mod" in t)
            org.ml.active.discard("Arc LE")
            e,t = call("check_archives", {"mod": "Arc LE"}); rl_ = json.loads(t) if not e else {}
            check("check_archives: a named disabled mod is still checked, and the answer says it's disabled",
                  not e and rl_["summary"]["archives"] == 1 and "LE archive" in rl_["problems"][0]["problem"])
            org.ml.active.add("Arc LE")
            e,t = call("check_archives", {"mod": "Arc A", "full": True}); rf_ = json.loads(t) if not e else {}
            check("check_archives: full lists every archive with its loader",
                  not e and rf_["archives"][0]["archive"] == "ArcA.bsa" and rf_["archives"][0]["loaded_by"] == "ArcA.esp"
                  and rf_["archives"][0]["files"] == 1)
        finally:
            for n_ in amods_:
                org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
            for pn_ in ("ArcA.esp", "ArcLE.esp", "ArcOff.esp", "Dup.esp"):
                org.pl.order.remove(pn_); del org.pl.st[pn_]
        # -- check_seq / make_seq --
        from fixtures import make_plugin as sq_mp, make_bsa as sq_bsa
        sroot_ = os.path.join(tmp, "mods")
        def sq_q(edid, flags): return [("EDID", edid.encode() + b"\0"), ("DNAM", struct.pack("<HBBII", flags, 50, 0, 0, 0))]
        smods_ = ["Seq Good", "Seq None", "Seq Old", "Seq Bsa", "Seq Off"]
        for n_ in smods_:
            os.makedirs(os.path.join(sroot_, n_), exist_ok=True)
            org.ml.order.append(n_); org.ml.mods[n_] = Mod(n_, os.path.join(sroot_, n_))
            if n_ != "Seq Off": org.ml.active.add(n_)
        splugs_ = {"seqgood.esp": "Seq Good", "seqnone.esp": "Seq None", "seqold.esp": "Seq Old", "seqbsa.esp": "Seq Bsa",
                   "seqplain.esp": "Seq Good", "seqquiet.esp": "Seq Good"}
        for pn_, m_ in splugs_.items():
            recs_ = [("MISC", 0x00000800, [("EDID", b"Thing\0")], 0)] if pn_ == "seqplain.esp" else \
                    [("QUST", 0x00000800, sq_q(pn_[:-4] + "quest", 1), 0), ("QUST", 0x00000801, sq_q("Second", 1), 0)] + \
                    ([] if pn_ == "seqquiet.esp" else [("DIAL", 0x00000900, [("QNAM", struct.pack("<I", 0x801))], 0)])
            org.plugin_files[pn_] = sq_mp(os.path.join(sroot_, m_, pn_), [], recs_)
            org.pl.order.append(pn_); org.pl.st[pn_] = mobase.PluginState.ACTIVE
        sq_origin_ = org.pl.origin
        org.pl.origin = lambda n: splugs_.get(n) or sq_origin_(n)
        os.makedirs(os.path.join(sroot_, "Seq Good", "seq")); os.makedirs(os.path.join(sroot_, "Seq Old", "seq"))
        open(os.path.join(sroot_, "Seq Good", "seq", "seqgood.seq"), "wb").write(struct.pack("<II", 0x800, 0x801))
        open(os.path.join(sroot_, "Seq Old", "seq", "seqold.seq"), "wb").write(struct.pack("<I", 0x800))
        sq_bsa(os.path.join(sroot_, "Seq Bsa", "seqbsa.bsa"), {"seq\\seqbsa.seq": struct.pack("<II", 0x801, 0x800)})
        try:
            e,t = call("check_seq"); r = json.loads(t) if not e else {}
            if e: print("check_seq error:", t)
            by_ = {x["plugin"]: x for x in r.get("plugins", [])}
            check("check_seq: a missing and an outdated .seq are listed; good ones (loose, in a BSA) and plugins without such quests are not",
                  not e and set(by_) == {"seqnone.esp", "seqold.esp"} and by_["seqnone.esp"]["verdict"] == "missing"
                  and by_["seqnone.esp"]["not_in_file"] == ["00000801 Second", "00000800 seqnonequest (no dialogue)"]
                  and by_["seqnone.esp"]["with_dialogue"] == 1
                  and by_["seqold.esp"]["verdict"] == "outdated" and by_["seqold.esp"]["not_in_file"] == ["00000801 Second"]
                  and by_["seqold.esp"]["seq_from"] == "Seq Old" and r["verdicts"]["ok"] == 2 and r["verdicts"]["optional"] == 1)
            e,t = call("check_seq", {"full": True, "plugins": ["SeqBsa.esp"]}); rf_ = json.loads(t) if not e else {}
            check("check_seq: full shows good files and where they come from; plugins filter",
                  not e and [x["plugin"] for x in rf_["plugins"]] == ["seqbsa.esp"] and rf_["plugins"][0]["verdict"] == "ok"
                  and rf_["plugins"][0]["seq_from"] == "seqbsa.bsa")
            e,t = call("make_seq", {"plugin": "seqplain.esp"})
            check("make_seq: a plugin without start-game-enabled quests is refused", e and "needs no .seq" in t)
            e,t = call("make_seq", {"plugin": "seqquiet.esp"})
            check("make_seq: a plugin whose quests have no dialogue is refused without force=true",
                  e and "no" in t.lower() and "dialogue" in t and "force=true" in t)
            e,t = call("make_seq", {"plugin": "seqquiet.esp", "force": True, "dry_run": True})
            check("make_seq: force=true allows it", not e and json.loads(t)["quests"] == ["00000800 seqquietquest", "00000801 Second"])
            e,t = call("make_seq", {"plugin": "seqnone.esp", "dry_run": True})
            snone_ = os.path.join(sroot_, "Seq None", "seq", "seqnone.seq")
            check("make_seq: dry run writes nothing", not e and json.loads(t)["dry_run"] and not os.path.exists(snone_))
            before_ = org.refreshed
            e,t = call("make_seq", {"plugin": "SEQNONE.esp"}); rm_ = json.loads(t) if not e else {}
            check("make_seq: writes the file into the plugin's own mod and refreshes MO2",
                  not e and open(snone_, "rb").read() == struct.pack("<II", 0x800, 0x801) and rm_["mod"] == "Seq None"
                  and rm_["refreshed"] and org.refreshed == before_ + 1)
            e,t = call("make_seq", {"plugin": "seqold.esp"})
            sold_ = os.path.join(sroot_, "Seq Old", "seq", "seqold.seq")
            check("make_seq: an existing file is not replaced without replace=true",
                  e and "already exists" in t and open(sold_, "rb").read() == struct.pack("<I", 0x800))
            e,t = call("make_seq", {"plugin": "seqold.esp", "replace": True})
            check("make_seq: replace=true rewrites it and keeps the old file as .bak",
                  not e and open(sold_, "rb").read() == struct.pack("<II", 0x800, 0x801)
                  and open(sold_ + ".bak", "rb").read() == struct.pack("<I", 0x800))
            e,t = call("make_seq", {"plugin": "seqnone.esp", "mod": "Seq Off"})
            check("make_seq: a disabled target mod is refused", e and "disabled" in t)
            e,t = call("check_seq"); r = json.loads(t) if not e else {}
            check("check_seq: nothing left to fix after make_seq", not e and r["plugins"] == [] and r["verdicts"]["ok"] == 4)
            e,t = call("check_seq", {"full": True}); rf_ = json.loads(t) if not e else {}
            check("check_seq: full also lists plugins whose file is optional, not those without such quests",
                  not e and {"seqquiet.esp", "seqgood.esp"} <= {x["plugin"] for x in rf_["plugins"]}
                  and "seqplain.esp" not in {x["plugin"] for x in rf_["plugins"]})
        finally:
            org.pl.origin = sq_origin_
            for n_ in smods_:
                org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
            for pn_ in splugs_:
                org.pl.order.remove(pn_); del org.pl.st[pn_]; del org.plugin_files[pn_]
        # -- compile_papyrus --
        class OwnMod(Mod):
            def nexusId(s): return 0
            def installationFile(s): return ""
        proot_ = os.path.join(tmp, "mods")
        def pw_(mod, rel, text=""):
            p_ = os.path.join(proot_, mod, *rel.split("/")); os.makedirs(os.path.dirname(p_), exist_ok=True)
            with open(p_, "w") as f: f.write(text)
        pw_("WIP Mine", "Source/Scripts/MineGood.psc"); pw_("WIP Mine", "Source/Scripts/MineBad.psc")
        pw_("Pap Base", "Source/Scripts/TESV_Papyrus_Flags.flg"); pw_("Pap Downloaded", "Scripts/Source/Theirs.psc")
        pw_("Pap Empty", "readme.txt")
        for n_, cls_ in (("WIP Mine", OwnMod), ("Pap Base", Mod), ("Pap Downloaded", Mod), ("Pap Empty", OwnMod)):
            org.ml.order.append(n_); org.ml.mods[n_] = cls_(n_, os.path.join(proot_, n_)); org.ml.active.add(n_)
        pcalls_ = []
        from fixtures import make_pex
        def fake_compiler_(cmd, cwd, timeout):
            pcalls_.append(cmd)
            name_ = os.path.basename(cmd[1])[:-4]; out_ = cmd[4][3:]
            if name_ == "MineBad":
                return 255, f'Compiling "{name_}"...\n{cmd[1]}(3,6): type mismatch\nNo output generated for {cmd[1]}, compilation failed.\n\nBatch compile of 1 files finished. 0 succeeded, 1 failed.\n'
            with open(os.path.join(out_, name_ + ".pex"), "wb") as f:
                f.write(make_pex(name_, extra_strings=[str(time.time())], user="RealUser", machine="REAL-PC", source=cmd[1]))
            os.utime(os.path.join(out_, name_ + ".pex"), (time.time() + len(pcalls_), time.time() + len(pcalls_)))
            return 0, f'Compiling "{name_}"...\nCompilation succeeded.\n\nBatch compile of 1 files finished. 1 succeeded, 0 failed.\n'
        real_run_ = plug._tools.run_process; plug._tools.run_process = fake_compiler_
        try:
            e,t = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["MineGood"]})
            check("compile_papyrus: without the Creation Kit's compiler it says where it should be", e and "PapyrusCompiler.exe" in t and "Creation Kit" in t)
            os.makedirs(os.path.join(tmp, "game", "Papyrus Compiler"), exist_ok=True)
            open(os.path.join(tmp, "game", "Papyrus Compiler", "PapyrusCompiler.exe"), "w").close()
            org.ml.active.discard("Pap Base")
            e,t = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["MineGood"]})
            check("compile_papyrus: without the base game's sources (the flags file) nothing is compiled", e and "TESV_Papyrus_Flags.flg" in t and not pcalls_)
            org.ml.active.add("Pap Base")
            e,t = call("compile_papyrus", {"mod": "Pap Downloaded", "scripts": ["Theirs"]})
            check("compile_papyrus: a mod installed from a download is refused", e and "someone else's mod" in t and not pcalls_)
            asked_q.clear(); answer_q["next"] = "no"
            e,t = call("compile_papyrus", {"mod": "Pap Downloaded", "scripts": ["Theirs"], "allow_downloaded": True})
            e2,t2 = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["Nope"], "allow_downloaded": True})
            check("compile_papyrus: allow_downloaded is asked about in MO2, naming the mod; a No compiles nothing; "
                  "for a mod of the user's own nothing is asked",
                  e and "said no in MO2" in t and not pcalls_ and len(asked_q) == 1 and "Pap Downloaded" in asked_q[0][1]
                  and asked_q[0][2] == "" and "said no" not in t2)
            answer_q["next"] = "yes"
            e,t = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["Nope"]})
            check("compile_papyrus: an unknown script is refused and the mod's sources are named", e and "MineBad, MineGood" in t)
            e,t = call("compile_papyrus", {"mod": "WIP Mine"}); check("compile_papyrus: scripts or all is needed", e and "all=true" in t)
            e,t = call("compile_papyrus", {"mod": "Pap Empty", "all": True}); check("compile_papyrus: a mod without sources is refused", e and "no script sources" in t)
            before_ = org.refreshed
            e,t = call("compile_papyrus", {"mod": "wip mine", "scripts": ["minegood.psc", "MineBad"]}); r = json.loads(t) if not e else {}
            if e: print("compile_papyrus error:", t)
            pex_ = os.path.join(proot_, "WIP Mine", "Scripts", "MineGood.pex")
            by_ = {x["script"]: x for x in r.get("scripts", [])}
            check("compile_papyrus: one script compiles into the mod's Scripts folder, the other reports its error by line",
                  not e and r["compiled"] == 1 and r["failed"] == 1 and by_["MineGood"]["compiled"] and by_["MineGood"]["pex"] == pex_
                  and os.path.isfile(pex_) and by_["MineBad"] == {"script": "MineBad", "compiled": False, "errors": ["MineBad.psc(3,6): type mismatch"]}
                  and r["refreshed"] and org.refreshed == before_ + 1)
            with open(pex_, "rb") as f: praw_ = f.read()
            from mo2_mcp import pex as pxe_
            check("compile_papyrus: the user and machine names are replaced in the compiled script by default, and it says so",
                  not e and by_["MineGood"].get("anonymized") is True and b"RealUser" not in praw_ and b"REAL-PC" not in praw_
                  and pxe_.header(praw_).user == "anonymous" and pxe_.read(praw_).name == "MineGood"
                  and pxe_.header(praw_).source == "MineGood.psc" and proot_.encode("cp1252", "replace") not in praw_
                  and "anonymous" in r["note"] and "RealUser" not in t and "REAL-PC" not in t and "anonymized" not in by_["MineBad"])
            e2_,t2_ = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["MineGood"], "anonymize": False}); r2_ = json.loads(t2_) if not e2_ else {}
            with open(pex_, "rb") as f: praw2_ = f.read()
            check("compile_papyrus: anonymize=false keeps the names the compiler wrote",
                  not e2_ and b"RealUser" in praw2_ and "anonymized" not in r2_["scripts"][0] and "RealUser" not in t2_)
            pcalls_.pop()
            def junk_compiler_(cmd, cwd, timeout):
                with open(os.path.join(cmd[4][3:], "MineGood.pex"), "w") as f: f.write("not a pex " + str(time.time()))
                return 0, 'Compiling "MineGood"...\nCompilation succeeded.\n\nBatch compile of 1 files finished. 1 succeeded, 0 failed.\n'
            plug._tools.run_process = junk_compiler_
            e3_,t3_ = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["MineGood"]}); r3_ = json.loads(t3_) if not e3_ else {}
            plug._tools.run_process = fake_compiler_
            check("compile_papyrus: a compiled file whose names and path can't be removed still counts, with a warning",
                  not e3_ and r3_["compiled"] == 1 and r3_["scripts"][0]["anonymized"] is False
                  and "could not be removed" in r3_["scripts"][0]["warnings"][0])
            imp_ = pcalls_[0][3][3:].split(";")
            check("compile_papyrus: the compiler gets the mod's own sources first and the other mods' source folders",
                  len(pcalls_) == 2 and imp_[0] == os.path.join(proot_, "WIP Mine", "Source", "Scripts")
                  and os.path.join(proot_, "Pap Base", "Source", "Scripts") in imp_
                  and os.path.join(proot_, "Pap Downloaded", "Scripts", "Source") in imp_
                  and pcalls_[0][2] == "-f=TESV_Papyrus_Flags.flg" and pcalls_[0][4] == "-o=" + os.path.join(proot_, "WIP Mine", "Scripts"))
            e,t = call("compile_papyrus", {"mod": "WIP Mine", "all": True}); r = json.loads(t) if not e else {}
            check("compile_papyrus: all=true compiles every source of the mod", not e and [x["script"] for x in r["scripts"]] == ["MineBad", "MineGood"]
                  and "decompiled_left_out" not in r)
            # decompiled sources (made by decompile_papyrus) are there to compile against: 'all' must not turn them into
            # loose .pex files that would override the real mod's scripts
            dec_ = "; DECOMPILED from SKI_Dec.pex by papyrus_analyzer: not the original source.\nScriptName SKI_Dec\n"
            pw_("WIP Mine", "Source/Scripts/SKI_Dec.psc", dec_)
            dec_pex_ = os.path.join(proot_, "WIP Mine", "Scripts", "SKI_Dec.pex")
            n_before_ = len(pcalls_)
            e,t = call("compile_papyrus", {"mod": "WIP Mine", "all": True}); r = json.loads(t) if not e else {}
            check("compile_papyrus: all=true leaves decompiled sources out, counts them and says how to compile them anyway",
                  not e and [x["script"] for x in r["scripts"]] == ["MineBad", "MineGood"] and r["decompiled_left_out"] == 1
                  and not os.path.exists(dec_pex_) and len(pcalls_) == n_before_ + 2
                  and "decompiled" in r["note"] and "scripts" in r["note"])
            e,t = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["SKI_Dec", "MineGood"]}); r = json.loads(t) if not e else {}
            by_ = {x["script"]: x for x in r.get("scripts", [])}
            check("compile_papyrus: a decompiled source that is named is compiled, with a warning that its .pex can override the original",
                  not e and r["compiled"] == 2 and os.path.isfile(dec_pex_) and "decompiled_left_out" not in r
                  and any("decompiled" in w and "override" in w for w in by_["SKI_Dec"].get("warnings", []))
                  and "warnings" not in by_["MineGood"])
            os.remove(dec_pex_); os.remove(os.path.join(proot_, "WIP Mine", "Source", "Scripts", "SKI_Dec.psc"))
            pw_("Pap OnlyDec", "Source/Scripts/SKI_Dec.psc", dec_)
            org.ml.order.append("Pap OnlyDec"); org.ml.mods["Pap OnlyDec"] = OwnMod("Pap OnlyDec", os.path.join(proot_, "Pap OnlyDec")); org.ml.active.add("Pap OnlyDec")
            n_before_ = len(pcalls_); before_ = org.refreshed
            e,t = call("compile_papyrus", {"mod": "Pap OnlyDec", "all": True}); r = json.loads(t) if not e else {}
            check("compile_papyrus: all=true in a mod with only decompiled sources compiles nothing and says why",
                  not e and r["compiled"] == 0 and r["failed"] == 0 and r["scripts"] == [] and r["decompiled_left_out"] == 1
                  and len(pcalls_) == n_before_ and org.refreshed == before_ and "decompiled" in r["note"]
                  and not os.path.exists(os.path.join(proot_, "Pap OnlyDec", "Scripts")))
            def silent_(cmd, cwd, timeout): return 1, "Unable to find flags file: x\n"
            plug._tools.run_process = silent_
            e,t = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["MineGood"]}); r = json.loads(t) if not e else {}
            check("compile_papyrus: a failure without a readable error line shows the compiler's own words",
                  not e and r["compiled"] == 0 and r["scripts"][0]["output"] == ["Unable to find flags file: x"] and "refreshed" not in r)
            import subprocess as sp_
            def slow_(cmd, cwd, timeout): raise sp_.TimeoutExpired(cmd, timeout)
            plug._tools.run_process = slow_
            e,t = call("compile_papyrus", {"mod": "WIP Mine", "scripts": ["MineGood"]}); r = json.loads(t) if not e else {}
            check("compile_papyrus: a compiler that hangs is reported, not waited for", not e and "did not finish" in r["scripts"][0]["error"])
        finally:
            plug._tools.run_process = real_run_
            for n_ in ("WIP Mine", "Pap Base", "Pap Downloaded", "Pap Empty", "Pap OnlyDec"):
                if n_ in org.ml.mods:
                    org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
        # -- decompile_papyrus --
        from fixtures import make_bsa as dc_bsa, make_pex as dc_pex
        droot_ = os.path.join(tmp, "mods")
        def dw_(mod, rel, data=b""):
            p_ = os.path.join(droot_, mod, *rel.split("/")); os.makedirs(os.path.dirname(p_), exist_ok=True)
            with open(p_, "wb") as f: f.write(data)
        dw_("Dc Menus", "DcMenus.esp")
        dc_bsa(os.path.join(droot_, "Dc Menus", "DcMenus.bsa"), {
            "scripts\\dc_configbase.pex": dc_pex("DC_ConfigBase", "DC_QuestBase", extra_strings=["DC_Helper", "Debug", "DC_Broken", "OnInit"]),
            "scripts\\dc_questbase.pex": dc_pex("DC_QuestBase", "Quest"),
            "scripts\\dc_unrelated.pex": dc_pex("DC_Unrelated", "Quest")}, compress=True)
        dw_("Dc Loose", "scripts/dc_helper.pex", dc_pex("DC_Helper", "Form"))
        dw_("Dc Loose", "scripts/dc_broken.pex", b"not a pex at all")
        dw_("Dc Loose", "scripts/debug.pex", dc_pex("Debug"))
        dw_("Dc Loose", "scripts/quest.pex", dc_pex("Quest", "Form")); dw_("Dc Loose", "scripts/form.pex", dc_pex("Form"))
        dw_("Dc Base", "Source/Scripts/Debug.psc"); dw_("Dc Base", "Source/Scripts/Quest.psc"); dw_("Dc Base", "Source/Scripts/Form.psc")
        dw_("Dc Base", "Source/Scripts/TESV_Papyrus_Flags.flg")
        dw_("Dc Loose", "scripts/dc_child.pex", dc_pex("DC_Child", "DC_LowParent"))
        hidden_ = dc_pex("Zz", "Form").replace(b"\x00\x06Zz.psc", b"\x00\x06Qq.psc")   # a header name that isn't the script's
        dw_("Dc Loose", "scripts/dc_lowparent.pex", hidden_)
        dw_("Dc Foreign", "readme.txt")
        class ForeignMod(OwnMod):
            def isForeign(s): return True
        class BackupMod(OwnMod):
            def isBackup(s): return True
        dw_("Dc Backup", "readme.txt")
        for n_, cls_ in (("Dc Foreign", ForeignMod), ("Dc Backup", BackupMod)):
            org.ml.order.append(n_); org.ml.mods[n_] = cls_(n_, os.path.join(droot_, n_)); org.ml.active.add(n_)
        dw_("Dc Mine", "readme.txt"); dw_("Dc Theirs", "readme.txt")
        for n_, cls_ in (("Dc Menus", Mod), ("Dc Loose", Mod), ("Dc Base", Mod), ("Dc Mine", OwnMod), ("Dc Theirs", Mod)):
            org.ml.order.append(n_); org.ml.mods[n_] = cls_(n_, os.path.join(droot_, n_)); org.ml.active.add(n_)
        org.pl.order.append("DcMenus.esp"); org.pl.st["DcMenus.esp"] = mobase.PluginState.ACTIVE
        dcalls_ = []
        def fake_decompiler_(cmd, cwd, timeout):
            dcalls_.append(cmd)
            in_, out_ = cmd[4], cmd[3]; lines_ = []; ok_ = 0; files_ = sorted(os.listdir(in_))
            for f_ in files_:
                with open(os.path.join(in_, f_), "rb") as fh_: raw_ = fh_.read()
                if not raw_.startswith(b"\xfa\x57\xc0\xde"):
                    lines_.append(f"{os.path.join(in_, f_)}: invalid magic number 0x6E6F7420 at offset 0"); continue
                with open(os.path.join(out_, f_[:-4] + ".psc"), "w") as fh_:
                    fh_.write(f"; DECOMPILED from {f_} by papyrus_analyzer: not the original source.\nScriptName {f_[:-4]}\n")
                ok_ += 1
            lines_.append(f"decompiled {ok_} of {len(files_)} files of {in_} into {out_}")
            return (0 if ok_ == len(files_) else 1), "\n".join(lines_) + "\n"
        real_run_ = plug._tools.run_process; plug._tools.run_process = fake_decompiler_
        try:
            e,t = call("decompile_papyrus", {"scripts": ["DC_Unrelated", "dc_unrelated.pex"], "into": "Dc Mine", "dry_run": True}); r = json.loads(t) if not e else {}
            check("decompile_papyrus: a dry run works before Papyrus Analyzer is installed; a script named twice is listed once",
                  not e and [x["script"] for x in r["would_decompile"]] == ["DC_Unrelated"])
            e,t = call("decompile_papyrus", {"scripts": ["DC_ConfigBase"], "into": "Dc Mine"})
            check("decompile_papyrus: without Papyrus Analyzer it says where to put it and where to get it",
                  e and "papyrus_analyzer.exe" in t and "Papyrus Analyzer" in t and "nexusmods.com" in t and not dcalls_)
            pa_ = os.path.join(tmp, "tools", "papyrus_analyzer.exe"); os.makedirs(os.path.dirname(pa_), exist_ok=True); open(pa_, "w").close()
            org.papyrus_analyzer = pa_
            e,t = call("decompile_papyrus", {"scripts": ["DC_ConfigBase"], "into": "Dc Theirs"})
            check("decompile_papyrus: a mod installed from a download is refused as the target", e and "someone else's mod" in t and not dcalls_)
            for bad_ in ("Dc Foreign", "Dc Backup"):
                e,t = call("decompile_papyrus", {"scripts": ["DC_ConfigBase"], "into": bad_, "replace": True})
                check(f"decompile_papyrus: {bad_} (not a normal mod of MO2's) is refused as the target", e and "not a mod of your own" in t and not dcalls_)
            org.ml.active.discard("Dc Base")
            e,t = call("decompile_papyrus", {"scripts": ["DC_ConfigBase"], "into": "Dc Mine"})
            check("decompile_papyrus: without the base game's sources nothing is decompiled (every vanilla script would look needed)",
                  e and "TESV_Papyrus_Flags.flg" in t and "with_needed" in t and not dcalls_)
            org.ml.active.add("Dc Base")
            e,t = call("decompile_papyrus", {"scripts": ["DC_Child"], "into": "Dc Mine", "dry_run": True}); r = json.loads(t) if not e else {}
            check("decompile_papyrus: a needed script keeps the spelling its user wrote when its own header gives no name",
                  not e and [x["script"] for x in r["would_decompile"]] == ["DC_Child", "DC_LowParent"])
            import mo2_mcp.tools_creationkit as tm_
            max0_ = tm_.DECOMPILE_MAX; tm_.DECOMPILE_MAX = 2
            e,t = call("decompile_papyrus", {"scripts": ["DC_ConfigBase"], "into": "Dc Mine", "dry_run": True}); r = json.loads(t) if not e else {}
            tm_.DECOMPILE_MAX = max0_
            check("decompile_papyrus: stopping at the limit is said, not silent", not e and len(r["would_decompile"]) == 2 and "limit" in r.get("truncated", ""))
            import mo2_mcp.vfs as vm_
            vread0_ = vm_.read
            def vbad_(inp, rel, src, cache=None, limit=None):
                if rel.endswith("dc_helper.pex"): raise ValueError("bad LZ4 block")
                return vread0_(inp, rel, src, cache, limit)
            vm_.read = vbad_
            e,t = call("decompile_papyrus", {"scripts": ["DC_ConfigBase"], "into": "Dc Mine", "dry_run": True}); r = json.loads(t) if not e else {}
            vm_.read = vread0_
            check("decompile_papyrus: a needed script that can't be read is reported and the rest goes on",
                  not e and "DC_Helper" not in [x["script"] for x in r["would_decompile"]] and "DC_QuestBase" in [x["script"] for x in r["would_decompile"]]
                  and r["failed"] == [{"script": "DC_Helper", "from": "Dc Loose", "needed_by": "DC_ConfigBase", "error": "could not be read: bad LZ4 block"}])
            e,t = call("decompile_papyrus", {"into": "Dc Mine"}); check("decompile_papyrus: scripts are needed", e and "scripts" in t)
            e,t = call("decompile_papyrus", {"scripts": ["dc_configbase.pex", "Debug", "DC_Nowhere"], "into": "Dc Mine", "dry_run": True}); r = json.loads(t) if not e else {}
            if e: print("decompile_papyrus error:", t)
            check("decompile_papyrus dry run: the script, what it needs, what has a source, what isn't found; nothing run or written",
                  not e and [x["script"] for x in r["would_decompile"]] == ["DC_ConfigBase", "DC_Broken", "DC_Helper", "DC_QuestBase"]
                  and r["already_have_source"] == [{"script": "Debug", "source_in": "Dc Base"}] and r["not_found"] == ["DC_Nowhere"]
                  and not dcalls_ and not os.path.isdir(os.path.join(droot_, "Dc Mine", "Source")))
            by_ = {x["script"]: x for x in r.get("would_decompile", [])}
            check("decompile_papyrus: where each script comes from and what needed it",
                  by_["DC_ConfigBase"]["from"] == "DcMenus.bsa (Dc Menus)" and "needed_by" not in by_["DC_ConfigBase"]
                  and by_["DC_Helper"] == {"script": "DC_Helper", "from": "Dc Loose", "needed_by": "DC_ConfigBase"}
                  and by_["DC_QuestBase"]["needed_by"] == "DC_ConfigBase")
            before_ = org.refreshed
            e,t = call("decompile_papyrus", {"scripts": ["DC_ConfigBase"], "into": "Dc Mine"}); r = json.loads(t) if not e else {}
            if e: print("decompile_papyrus error:", t)
            out_dir_ = os.path.join(droot_, "Dc Mine", "Source", "Scripts")
            check("decompile_papyrus: sources are written into the mod's Source\\Scripts with their proper names; a damaged script is reported",
                  not e and sorted(os.listdir(out_dir_)) == ["DC_ConfigBase.psc", "DC_Helper.psc", "DC_QuestBase.psc"]
                  and [x["script"] for x in r["decompiled"]] == ["DC_ConfigBase", "DC_Helper", "DC_QuestBase"]
                  and r["failed"] == [{"script": "DC_Broken", "from": "Dc Loose", "needed_by": "DC_ConfigBase", "error": "invalid magic number 0x6E6F7420 at offset 0"}]
                  and r["output_folder"] == out_dir_ and r["refreshed"] and org.refreshed == before_ + 1
                  and "not the original" in r["note"] and len(dcalls_) == 1 and dcalls_[0][0] == pa_ and dcalls_[0][1] == "decompile")
            with open(os.path.join(out_dir_, "DC_ConfigBase.psc")) as f: check("decompile_papyrus: the file keeps the decompiler's header", "DECOMPILED" in f.read())
            e,t = call("decompile_papyrus", {"scripts": ["DC_ConfigBase", "DC_Unrelated"], "into": "Dc Mine", "with_needed": False}); r = json.loads(t) if not e else {}
            check("decompile_papyrus: a script that now has a source is skipped; with_needed=false adds nothing",
                  not e and [x["script"] for x in r["decompiled"]] == ["DC_Unrelated"]
                  and r["already_have_source"] == [{"script": "DC_ConfigBase", "source_in": "Dc Mine"}] and "failed" not in r)
            org.ml.active.discard("Dc Mine")
            with open(os.path.join(out_dir_, "DC_Helper.psc"), "w") as f: f.write("my own edit")
            e,t = call("decompile_papyrus", {"scripts": ["DC_Helper"], "into": "Dc Mine", "with_needed": False}); r = json.loads(t) if not e else {}
            with open(os.path.join(out_dir_, "DC_Helper.psc")) as f: kept_ = f.read()
            check("decompile_papyrus: a source already in the target mod is kept unless replace",
                  not e and r["already_have_source"] == [{"script": "DC_Helper", "source_in": "Dc Mine"}] and kept_ == "my own edit" and "decompiled" not in r)
            e,t = call("decompile_papyrus", {"scripts": ["DC_Helper"], "into": "Dc Mine", "with_needed": False, "replace": True}); r = json.loads(t) if not e else {}
            with open(os.path.join(out_dir_, "DC_Helper.psc")) as f: kept_ = f.read()
            check("decompile_papyrus: replace=true never replaces a source that isn't a decompiled file",
                  not e and kept_ == "my own edit" and "decompiled" not in r and r["already_have_source"][0]["script"] == "DC_Helper"
                  and "not a decompiled file" in r["already_have_source"][0]["kept"] and len(dcalls_) == 2)
            with open(os.path.join(out_dir_, "DC_Helper.psc"), "w") as f: f.write("; DECOMPILED from DC_Helper.pex by papyrus_analyzer: not the original source.\nold text\n")
            e,t = call("decompile_papyrus", {"scripts": ["DC_Helper"], "into": "Dc Mine", "with_needed": False, "replace": True}); r = json.loads(t) if not e else {}
            with open(os.path.join(out_dir_, "DC_Helper.psc")) as f: new_ = f.read()
            check("decompile_papyrus: replace=true writes a decompiled file anew; a disabled target mod is pointed out",
                  not e and [x["script"] for x in r["decompiled"]] == ["DC_Helper"] and "old text" not in new_ and "DECOMPILED" in new_
                  and "disabled" in r["note"])
            old_dir_ = os.path.join(droot_, "Dc Mine", "Scripts", "Source"); os.makedirs(old_dir_)
            os.replace(os.path.join(out_dir_, "DC_Helper.psc"), os.path.join(old_dir_, "DC_Helper.psc"))
            with open(os.path.join(old_dir_, "DC_Helper.psc"), "w") as f: f.write("; DECOMPILED from DC_Helper.pex by papyrus_analyzer\nold layout\n")
            e,t = call("decompile_papyrus", {"scripts": ["DC_Helper"], "into": "Dc Mine", "with_needed": False, "replace": True}); r = json.loads(t) if not e else {}
            with open(os.path.join(old_dir_, "DC_Helper.psc")) as f: new2_ = f.read()
            check("decompile_papyrus: a replaced source is rewritten where it lies, not copied to a second folder",
                  not e and "old layout" not in new2_ and not os.path.exists(os.path.join(out_dir_, "DC_Helper.psc")))
            os.replace(os.path.join(old_dir_, "DC_Helper.psc"), os.path.join(out_dir_, "DC_Helper.psc")); os.rmdir(old_dir_); os.rmdir(os.path.dirname(old_dir_))
            org.ml.active.add("Dc Mine")
            for f_ in ("DC_Unrelated.psc", "DC_QuestBase.psc"):
                with open(os.path.join(out_dir_, f_), "w") as f: f.write("; DECOMPILED from x by papyrus_analyzer\n")
            import shutil as sh2_
            cp0_ = sh2_.copyfile
            def bad_cp_(a, b, *x, **k):
                if str(b).endswith("DC_QuestBase.psc"): raise PermissionError(13, "Permission denied")
                return cp0_(a, b, *x, **k)
            sh2_.copyfile = bad_cp_; before_ = org.refreshed
            e,t = call("decompile_papyrus", {"scripts": ["DC_Unrelated", "DC_QuestBase"], "into": "Dc Mine", "with_needed": False, "replace": True}); r = json.loads(t) if not e else {}
            sh2_.copyfile = cp0_
            check("decompile_papyrus: a file that can't be written is reported; the others are written and MO2 is refreshed",
                  not e and [x["script"] for x in r["decompiled"]] == ["DC_Unrelated"] and r["failed"][0]["script"] == "DC_QuestBase"
                  and "Permission denied" in r["failed"][0]["error"] and org.refreshed == before_ + 1)
            def refuse_(cmd, cwd, timeout): return 2, "error: unexpected argument '-o' found\n\nUsage: papyrus_analyzer decompile\n"
            plug._tools.run_process = refuse_
            e,t = call("decompile_papyrus", {"scripts": ["DC_Unrelated"], "into": "Dc Mine", "with_needed": False, "replace": True}); r = json.loads(t) if not e else {}
            plug._tools.run_process = fake_decompiler_
            check("decompile_papyrus: when the program writes nothing at all, its own words are shown",
                  not e and "decompiled" not in r and r["output"][0] == "error: unexpected argument '-o' found" and "refreshed" not in r)
            import subprocess as sp2_
            def dslow_(cmd, cwd, timeout): raise sp2_.TimeoutExpired(cmd, timeout)
            plug._tools.run_process = dslow_
            e,t = call("decompile_papyrus", {"scripts": ["DC_Unrelated"], "into": "Dc Mine", "replace": True})
            check("decompile_papyrus: a decompiler that hangs is a clear error", e and "did not finish" in t)
        finally:
            plug._tools.run_process = real_run_; org.papyrus_analyzer = ""
            org.pl.order.remove("DcMenus.esp"); del org.pl.st["DcMenus.esp"]
            for n_ in ("Dc Menus", "Dc Loose", "Dc Base", "Dc Mine", "Dc Theirs", "Dc Foreign", "Dc Backup"):
                org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
        # -- lint_papyrus --
        lroot_ = os.path.join(tmp, "mods")
        def lw_(mod, rel, text=""):
            p_ = os.path.join(lroot_, mod, *rel.split("/")); os.makedirs(os.path.dirname(p_), exist_ok=True)
            with open(p_, "w") as f: f.write(text)
        lw_("Lint Mine", "Source/Scripts/LintGood.psc", "Scriptname LintGood\n"); lw_("Lint Mine", "Source/Scripts/LintBad.psc", "Scriptname LintBad\n")
        lw_("Lint Mine", "Source/Scripts/SKI_Base.psc", "; DECOMPILED from SKI_Base.pex by papyrus_analyzer: not the original source.\nScriptName SKI_Base\n")
        lw_("Lint Base", "Source/Scripts/TESV_Papyrus_Flags.flg"); lw_("Lint Empty", "readme.txt")
        for n_, cls_ in (("Lint Mine", Mod), ("Lint Base", Mod), ("Lint Empty", Mod)):
            org.ml.order.append(n_); org.ml.mods[n_] = cls_(n_, os.path.join(lroot_, n_)); org.ml.active.add(n_)
        lsrc_ = os.path.join(lroot_, "Lint Mine", "Source", "Scripts")
        lcalls_ = []
        def fake_linter_(cmd, cwd, timeout):
            with open(os.path.join(cwd, "papyrus.toml"), encoding="utf-8") as fh_: lcalls_.append((cmd, fh_.read()))
            return 0, (f"{os.path.join(lsrc_, 'LintBad.psc')}(7,6): warning[unused-local]: `unused` is never read\n"
                       f"{os.path.join(lsrc_, 'LintBad.psc')}(11,12): error[index-out-of-bounds]: index 5 of an array of 3\n"
                       f"{os.path.join(lsrc_, 'LintBad.psc')}(12,1): warning[unused-local]: `x` is never read\n"
                       f"{os.path.join(lsrc_, 'SKI_Base.psc')}(10,6): warning[unused-script-variable]: `_locked` is never read\n"
                       "\nsome note from the linter\n1 errors, 3 warnings in 3 scripts\n")
        real_run_ = plug._tools.run_process; plug._tools.run_process = fake_linter_
        try:
            e,t = call("lint_papyrus", {"mod": "Lint Mine"})
            check("lint_papyrus: without Papyrus Analyzer it says where to put it", e and "papyrus_analyzer.exe" in t and "nexusmods.com" in t and not lcalls_)
            org.papyrus_analyzer = pa_
            e,t = call("lint_papyrus", {"mod": "Lint Empty"}); check("lint_papyrus: a mod without sources is refused", e and "no script sources" in t)
            e,t = call("lint_papyrus", {"mod": "Lint Mine", "scripts": ["Nope"]}); check("lint_papyrus: an unknown script is refused, naming the mod's sources", e and "LintBad, LintGood" in t)
            e,t = call("lint_papyrus", {"mod": "Lint Mine"}); r = json.loads(t) if not e else {}
            if e: print("lint_papyrus error:", t)
            import tomllib as tl2_
            mt_ = tl2_.loads(lcalls_[0][1]) if lcalls_ else {}
            check("lint_papyrus: the findings of the mod's own scripts, by script, line and lint; decompiled files are left out",
                  not e and r["scripts_checked"] == 2 and r["errors"] == 1 and r["warnings"] == 2 and r["decompiled_left_out"] == 1
                  and r["findings"] == [
                      {"script": "LintBad", "line": 7, "column": 6, "level": "warning", "lint": "unused-local", "message": "`unused` is never read"},
                      {"script": "LintBad", "line": 11, "column": 12, "level": "error", "lint": "index-out-of-bounds", "message": "index 5 of an array of 3"},
                      {"script": "LintBad", "line": 12, "column": 1, "level": "warning", "lint": "unused-local", "message": "`x` is never read"}]
                  and r["by_lint"] == {"unused-local": 2, "index-out-of-bounds": 1} and r["notes"] == ["some note from the linter"])
            check("lint_papyrus: the linter gets the mod's source folder, never --fix, and a papyrus.toml with the other mods' sources",
                  lcalls_[0][0] == [pa_, "lint", lsrc_] and mt_["build"]["sources"] == [lsrc_.replace("\\", "/")]
                  and os.path.join(lroot_, "Lint Base", "Source", "Scripts").replace("\\", "/") in mt_["build"]["imports"]
                  and mt_["build"]["flags"].endswith("TESV_Papyrus_Flags.flg") and "--fix" not in lcalls_[0][0])
            e,t = call("lint_papyrus", {"mod": "Lint Mine", "include_decompiled": True, "pedantic": True, "max_findings": 2}); r = json.loads(t) if not e else {}
            check("lint_papyrus: decompiled files on request, pedantic on, and the list cut at max_findings with the full counts kept",
                  not e and r["scripts_checked"] == 3 and r["warnings"] == 3 and len(r["findings"]) == 2 and r["findings_not_shown"] == 2
                  and "decompiled_left_out" not in r and lcalls_[-1][0][:4] == [pa_, "lint", "-W", "pedantic"])
            e,t = call("lint_papyrus", {"mod": "Lint Mine", "scripts": ["lintgood.psc"]}); r = json.loads(t) if not e else {}
            check("lint_papyrus: only the named script's findings are kept",
                  not e and r["scripts_checked"] == 1 and r["errors"] == 0 and r["warnings"] == 0 and r["findings"] == [])
            def odd_linter_(cmd, cwd, timeout):
                return 0, ("\\\\?\\" + os.path.join(lsrc_, "LINTBAD.PSC") + "(7,6): warning[unused-local]: `unused` is never read\n"
                           + os.path.join(lroot_, "Somewhere Else", "Elsewhere.psc") + "(1,1): warning[unused-local]: `y` is never read\n"
                           + os.path.join(lsrc_, "SKI_Base.psc") + "(10,6): warning[unused-script-variable]: `_locked` is never read\n"
                           + "".join(f"note number {i_}\n" for i_ in range(14)) + "0 errors, 3 warnings in 1 scripts\n")
            plug._tools.run_process = odd_linter_
            org.ml.active.discard("Lint Base")
            e,t = call("lint_papyrus", {"mod": "Lint Mine"}); r = json.loads(t) if not e else {}
            org.ml.active.add("Lint Base"); plug._tools.run_process = fake_linter_
            check("lint_papyrus: a finding is matched by its script's name, however the linter spells the path",
                  not e and r["warnings"] == 1 and r["findings"][0]["script"] == "LintBad")
            check("lint_papyrus: findings in files that weren't asked for are counted, not silently dropped; decompiled ones are expected",
                  not e and r["findings_in_other_files"] == 1)
            check("lint_papyrus: it says when the linter checked fewer scripts than asked, when the flags file is missing, and how many notes are cut",
                  not e and "fewer" in r["note"] and "TESV_Papyrus_Flags.flg" in r["note"] and len(r["notes"]) == 10 and r["notes_not_shown"] == 4)
            def nothing_mine_(cmd, cwd, timeout):
                return 0, os.path.join(lroot_, "Somewhere Else", "Elsewhere.psc") + "(1,1): warning[unused-local]: `y` is never read\n0 errors, 1 warnings in 2 scripts\n"
            plug._tools.run_process = nothing_mine_
            e,t = call("lint_papyrus", {"mod": "Lint Mine"}); r = json.loads(t) if not e else {}
            plug._tools.run_process = fake_linter_
            check("lint_papyrus: findings only in other files are never reported as 'No findings'",
                  not e and r["findings"] == [] and r["findings_in_other_files"] == 1 and "No findings" not in r.get("note", ""))
            import subprocess as sp3_
            def lslow_(cmd, cwd, timeout): raise sp3_.TimeoutExpired(cmd, timeout)
            plug._tools.run_process = lslow_
            e,t = call("lint_papyrus", {"mod": "Lint Mine"}); check("lint_papyrus: a linter that hangs is a clear error", e and "did not finish" in t)
        finally:
            plug._tools.run_process = real_run_; org.papyrus_analyzer = ""
            for n_ in ("Lint Mine", "Lint Base", "Lint Empty"):
                org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
        # -- ck_changes --
        from fixtures import make_plugin as ck_mp
        ckz_ = lambda t: t.encode() + b"\0"
        ckroot_ = os.path.join(tmp, "mods")
        os.makedirs(os.path.join(ckroot_, "CK Out", "meshes", "actors", "character", "facegendata", "facegeom", "ckmine.esp"))
        org.ml.order.append("CK Out"); org.ml.mods["CK Out"] = Mod("CK Out", os.path.join(ckroot_, "CK Out")); org.ml.active.add("CK Out")
        org.plugin_files["CkBase.esm"] = ck_mp(os.path.join(ckroot_, "CK Out", "CkBase.esm"), [], [
            ("MISC", 0x100, [("EDID", ckz_("Coin")), ("DATA", b"\x01\0\0\0")], 0), ("REFR", 0x102, [("NAME", b"\0\x01\0\0")], 0)])
        org.pl.order.append("CkBase.esm"); org.pl.st["CkBase.esm"] = mobase.PluginState.ACTIVE
        old_ = time.time() - 7200; os.utime(org.plugin_files["CkBase.esm"], (old_, old_))
        ck_mp(os.path.join(ckroot_, "CK Out", "ckmine.esp"), ["CkBase.esm"], [
            ("MISC", 0x100, [("EDID", ckz_("Coin")), ("DATA", b"\x01\0\0\0")], 0), ("REFR", 0x102, [], 0x20),
            ("NPC_", 0x01000800, [("EDID", ckz_("MyNpc"))], 0)])
        open(os.path.join(ckroot_, "CK Out", "meshes", "actors", "character", "facegendata", "facegeom", "ckmine.esp", "00000800.nif"), "w").close()
        os.makedirs(os.path.join(org.overwritePath(), "scripts"), exist_ok=True)
        open(os.path.join(org.overwritePath(), "scripts", "qf_ckmine.pex"), "w").close()
        with open(os.path.join(org.profilePath(), "settings.ini"), "w") as f: f.write("[custom_overwrites]\nCreation%20Kit=CK Out\nSSEEdit=Nope\n")
        def cklog_(text):
            with open(os.path.join(tmp, "tools", "CK", "Logs", "CKPE", "CreationKitPlatformExtended.log"), "w") as f: f.write(text)
        try:
            cklog_("no date in this one\n")
            e,t = call("ck_changes")
            check("ck_changes: without a start time from CKPE's log it asks for minutes", e and "minutes" in t)
            cklog_("### Create time: " + time.strftime("%A %d %b %Y %I:%M:%S %p", time.localtime(time.time() - 3600)) + " zone\n")
            e,t = call("ck_changes"); r = json.loads(t) if not e else {}
            if e: print("ck_changes error:", t)
            pl_ = {x["place"]: x for x in r.get("places", [])}
            check("ck_changes: files written since the Creation Kit started, in its output mod and in Overwrite, by kind",
                  not e and list(pl_) == ["CK Out", "Overwrite"] and pl_["CK Out"]["by_kind"] == {"facegen mesh": 1, "plugin": 1}
                  and pl_["Overwrite"]["by_kind"].get("compiled script") == 1 and "CkBase.esm" not in json.dumps(pl_["CK Out"]["examples"])
                  and "Creation Kit's last start" in r["since_from"])
            cp_ = r["plugins"][0] if r.get("plugins") else {}
            check("ck_changes: the saved plugin is read against its masters - new, identical to master, deleted - with a verdict",
                  len(r.get("plugins", [])) == 1 and cp_["plugin"] == "ckmine.esp" and cp_["place"] == "CK Out" and cp_["new_records"] == {"NPC_": 1}
                  and cp_["identical_to_master"] == {"count": 1, "records": ["MISC Coin [ckbase.esm:000100]"]}
                  and cp_["deleted"]["records"] == ["REFR [ckbase.esm:000102]"] and "Quick Auto Clean" in cp_["verdict"]
                  and cp_["changed_records"] == {})
            e,t = call("ck_changes", {"minutes": 180}); r = json.loads(t) if not e else {}
            check("ck_changes: minutes looks further back", not e and {x["plugin"] for x in r["plugins"]} == {"CkBase.esm", "ckmine.esp"}
                  and "180 minutes" in r["since_from"]
                  and [x["verdict"] for x in r["plugins"] if x["plugin"] == "CkBase.esm"] == ["only new records: nothing was overridden"])
            cklog_("### Create time: " + time.strftime("%A %d %b %Y %I:%M:%S %p", time.localtime(time.time() + 3600)) + " zone\n")
            e,t = call("ck_changes"); r = json.loads(t) if not e else {}
            check("ck_changes: nothing written since then", not e and r["summary"] == "Nothing was written since then." and r["plugins"] == [])
            os.remove(os.path.join(org.profilePath(), "settings.ini"))
            e,t = call("ck_changes", {"minutes": 30}); r = json.loads(t) if not e else {}
            check("ck_changes: without an output mod set for the Creation Kit only Overwrite is looked at",
                  not e and [x["place"] for x in r["places"]] == ["Overwrite"])
        finally:
            org.ml.order.remove("CK Out"); del org.ml.mods["CK Out"]; org.ml.active.discard("CK Out")
            org.pl.order.remove("CkBase.esm"); del org.pl.st["CkBase.esm"]; del org.plugin_files["CkBase.esm"]
            if os.path.exists(os.path.join(org.profilePath(), "settings.ini")): os.remove(os.path.join(org.profilePath(), "settings.ini"))
            os.remove(os.path.join(org.overwritePath(), "scripts", "qf_ckmine.pex"))
        # -- check_facegen --
        fgroot_ = os.path.join(tmp, "mods")
        fgmods_ = ["FG Base", "FG Looks", "FG Late", "FG Heads"]
        for n_ in fgmods_:
            os.makedirs(os.path.join(fgroot_, n_), exist_ok=True)
            org.ml.order.append(n_); org.ml.mods[n_] = Mod(n_, os.path.join(fgroot_, n_)); org.ml.active.add(n_)
        fgtmp_ = tempfile.mkdtemp(); fgwhere_ = {"FgBase.esm": "FG Base", "FgLooks.esp": "FG Looks", "FgLate.esp": "FG Late"}
        for p_ in fg_plugins_(fgtmp_):
            pn_ = os.path.basename(p_); dst_ = os.path.join(fgroot_, fgwhere_[pn_], pn_); shutil.move(p_, dst_)
            org.plugin_files[pn_] = dst_; org.pl.order.append(pn_); org.pl.st[pn_] = mobase.PluginState.ACTIVE
        fg_origin_ = org.pl.origin
        org.pl.origin = lambda n: fgwhere_.get(n) or fg_origin_(n)
        def fgfile_(mod, obj, tint=True):
            for top_, sub_, ext_ in (("meshes", "facegeom", "nif"), ("textures", "facetint", "dds")):
                if ext_ == "dds" and not tint: continue
                d2_ = os.path.join(fgroot_, mod, top_, "actors", "character", "facegendata", sub_, "fgbase.esm"); os.makedirs(d2_, exist_ok=True)
                open(os.path.join(d2_, f"{obj:08x}.{ext_}"), "w").close()
        fgfile_("FG Looks", 0x100); fgfile_("FG Looks", 0x104, tint=False); fgfile_("FG Looks", 0x107); fgfile_("FG Heads", 0x106)
        try:
            e,t = call("check_facegen"); r = json.loads(t) if not e else {}
            if e: print("check_facegen error:", t)
            check("check_facegen: counts - who needs a head, matches, mismatches, missing heads and tints",
                  not e and r["npcs"] >= 9 and r["need_facegen"] == 6 and r["match"] == 1 and r["head_mismatch"] == 1
                  and r["old_look"] == 1 and r["no_facegen"] == 2 and r["tint_missing"] == 1 and r["facegen_without_plugin"] == 1)
            check("check_facegen: a head built for other head parts than the winning plugin's is a head mismatch, with the provider and both plugins",
                  r.get("head_mismatches") == [{"facegen_from": "FG Looks", "built_for": "FgLooks.esp", "look_changed_by": "FgLate.esp",
                                                "npcs": 1, "examples": [{"npc": "Alice [fgbase.esm:000100]", "differs": ["PNAM"]}]}])
            check("check_facegen: other tints only are an old look; a head-only mod can't be judged; NPCs without a head are listed by winning plugin",
                  r["old_looks"][0]["examples"] == [{"npc": "Bob [fgbase.esm:000104]", "differs": ["QNAM"]}]
                  and r["facegen_without_plugin_by_provider"] == {"FG Heads": 1}
                  and {x["plugin"]: x["examples"] for x in r["no_facegen_by_winning_plugin"]}
                  == {"FgBase.esm": ["Carl [fgbase.esm:000105]"], "FgLate.esp": ["Newcomer [fglate.esp:000800]"]})
            e,t = call("check_facegen", {"plugins": ["fglate.esp"]}); r = json.loads(t) if not e else {}
            check("check_facegen: plugins= keeps only the NPCs those plugins hold",
                  not e and r["npcs"] == 4 and r["head_mismatch"] == 1 and r["no_facegen"] == 1
                  and r["no_facegen_by_winning_plugin"][0]["examples"] == ["Newcomer [fglate.esp:000800]"])
            org.ml.active.discard("FG Late"); org.pl.st["FgLate.esp"] = mobase.PluginState.INACTIVE
            e,t = call("check_facegen"); r = json.loads(t) if not e else {}
            check("check_facegen: with the later plugin off, the heads match again", not e and r["head_mismatch"] == 0 and r["old_look"] == 0 and r["match"] == 3)
        finally:
            org.pl.origin = fg_origin_
            for n_ in fgmods_:
                org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
            for pn_ in fgwhere_:
                org.pl.order.remove(pn_); del org.pl.st[pn_]; del org.plugin_files[pn_]
        # -- compare_mods --
        from fixtures import make_plugin as cmp_mp, make_pex as cmp_pex, make_bsa as cmp_bsa, make_skse_dll as cmp_dll, make_hkx as cmp_hkx
        from mo2_mcp import skseinfo as cmp_si
        cz_ = lambda t: t.encode() + b"\0"
        croot_ = os.path.join(tmp, "mods")
        def cw_(mod, rel, data=b"x"):
            p_ = os.path.join(croot_, mod, *rel.split("/")); os.makedirs(os.path.dirname(p_), exist_ok=True)
            with open(p_, "wb") as f: f.write(data)
            return p_
        cmp_mp(cw_("Cmp Third", "CmpBase.esm"), [], [("STAT", 0x000800, [("EDID", cz_("Rock")), ("DATA", b"\x00\x00")], 0)])
        cmp_mp(cw_("Cmp Old", "CmpOld.esp"), ["CmpBase.esm"], [
            ("STAT", 0x000800, [("EDID", cz_("Rock")), ("DATA", b"\x10\x11")], 0),
            ("MISC", 0x01000803, [("EDID", cz_("OwnMove")), ("DATA", b"mm")], 0)])
        cmp_bsa(os.path.join(croot_, "Cmp Old", "CmpOld.bsa"), {"textures\\cmp\\inbsa.dds": b"12345", "meshes\\lod\\cmpbsa_lod_0.nif": b"bsa"})
        cw_("Cmp Old", "scripts/cmp_a.pex", cmp_pex("Cmp_A", "Quest", props=(("Count", "auto"), ("Gone", "auto"))))
        cmp_dll(cw_("Cmp Old", "skse/plugins/CmpThing.dll"), version_data={"compatible": [cmp_si.pack_version("1.6.1170")]})
        cmp_mp(cw_("Cmp New", "CmpNew.esp"), ["CmpBase.esm"], [
            ("STAT", 0x000800, [("EDID", cz_("Rock")), ("DATA", b"\x20\x21")], 0),
            ("MISC", 0x01000900, [("EDID", cz_("OwnMove")), ("DATA", b"mm")], 0)])
        cw_("Cmp New", "scripts/cmp_a.pex", cmp_pex("Cmp_A", "Quest", props=(("Count", "auto"),)))
        cw_("Cmp New", "meshes/actors/character/behaviors/cmp_master.hkx", cmp_hkx("se"))
        cw_("Cmp New", "meshes/lod/cmprock_lod_0.nif"); cw_("Cmp New", "textures/cmp/shared.dds", b"new")
        cmp_dll(cw_("Cmp New", "skse/plugins/CmpOld.dll"), exports=("SKSEPlugin_Query", "SKSEPlugin_Load"))
        cw_("Cmp Third", "textures/cmp/shared.dds", b"third")
        cw_("Cmp Old", "meshes/lod/cmpwon_lod_0.nif", b"old"); cw_("Cmp Third", "meshes/lod/cmpwon_lod_0.nif", b"third")
        cw_("Cmp Old", "meshes/lod/cmpgone_lod_0.nif", b"old")
        cmp_dll(cw_("Cmp New", "skse/plugins/sub/CmpInner.dll"))
        cw_("Cmp New", "textures/cmp/vanilla.dds", b"replacer")
        gv_ = os.path.join(tmp, "gamedata", "textures", "cmp"); os.makedirs(gv_, exist_ok=True)
        with open(os.path.join(gv_, "vanilla.dds"), "wb") as f: f.write(b"vanilla")
        os.makedirs(os.path.join(tmp, "gamedata", "meshes", "lod"), exist_ok=True)
        with open(os.path.join(tmp, "gamedata", "meshes", "lod", "cmpbsa_lod_0.nif"), "wb") as f: f.write(b"loose in Data")
        cmp_mp(cw_("Cmp Third", "CmpPatch.esp"), ["CmpBase.esm", "CmpOld.esp"],
               [("MISC", 0x01000803, [("EDID", cz_("OwnMove")), ("DATA", b"pp")], 0)])
        for n_ in ("Cmp Old", "Cmp New", "Cmp Third"):
            org.ml.order.append(n_); org.ml.mods[n_] = Mod(n_, os.path.join(croot_, n_))
        org.ml.active |= {"Cmp Old", "Cmp Third"}
        for pn_, mod_ in (("CmpBase.esm", "Cmp Third"), ("CmpOld.esp", "Cmp Old"), ("CmpPatch.esp", "Cmp Third")):
            org.pl.order.append(pn_); org.pl.st[pn_] = mobase.PluginState.ACTIVE; org.plugin_files[pn_] = os.path.join(croot_, mod_, pn_)
        try:
            e,t = call("compare_mods", {"old": "Cmp Old", "new": "Cmp New"}); r = json.loads(t) if not e else {}
            if e: print("compare_mods error:", t)
            check("compare_mods: new content kinds first; animation and pandora rerun",
                  not e and "animation" in r["content"]["new_kinds_only"] and r["reruns"]["pandora"]["rerun"] is True
                  and r["reruns"]["dyndolod"]["rerun"] is True and r["reruns"]["texgen"]["rerun"] is True)
            conf_ = {c["path"]: c for c in r.get("files", {}).get("conflicts", [])}
            check("compare_mods: a file another mod wins is a conflict the new mod loses, and no rerun reason",
                  conf_.get("textures/cmp/shared.dds", {}).get("result") == "loses"
                  and all("textures/cmp/shared.dds" not in " ".join(v["why"]) for v in r["reruns"].values()))
            skse_ = {x["dll"]: x for x in r.get("skse", {}).get("new", [])}
            check("compare_mods: the new side's old-style DLL won't load on this game version",
                  "won't load on this game version" in " ".join(skse_.get("CmpOld.dll", {}).get("game_fit", []))
                  and r["skse"]["removed"] == ["CmpThing.dll"])
            signs_ = {x["sign"] for x in r.get("new_game_signs", [])}
            check("compare_mods: renumbered record and removed property are new-game signs; the patch is named",
                  {"records renumbered", "script properties or states removed", "patches broken"} <= signs_
                  and r["dependents"][0]["plugin"] == "CmpPatch.esp" and r["dependents"][0]["missing_masters"] == ["cmpold.esp"]
                  and r["plugins"]["plugins"]["renamed"] == ["CmpOld.esp → CmpNew.esp"])
            why_all_ = " ".join(w for v in r["reruns"].values() for w in v["why"])
            check("compare_mods: a removed file the old mod's copy gave is a rerun reason; one a higher mod still gives, or a loose copy beat the old mod's BSA for, is not",
                  "file: meshes/lod/cmpgone_lod_0.nif" in why_all_ and "cmpwon_lod_0.nif" not in why_all_ and "cmpbsa_lod_0.nif" not in why_all_
                  and "meshes/lod/cmpwon_lod_0.nif" in r["files"]["removed"] and "meshes/lod/cmpbsa_lod_0.nif" in r["files"]["removed"])
            check("compare_mods: a DLL in a subfolder of SKSE/Plugins isn't listed as an SKSE plugin (SKSE doesn't load it)",
                  "CmpInner.dll" not in r["skse"]["added"] and all(x["dll"] != "CmpInner.dll" for x in r["skse"]["new"]))
            check("compare_mods: plugin files are no rerun reason themselves (their record types decide)",
                  not any("file: cmpnew.esp" in w or "file: cmpold.esp" in w for v in r["reruns"].values() for w in v["why"])
                  and "records: STAT" in r["reruns"]["dyndolod"]["why"])
            check("compare_mods: the master a record comes from is no record conflict",
                  all("CmpBase.esm" not in c["also_in"] for c in r["plugins"]["conflicts"]["examples"]))
            check("compare_mods: the new mod's plugins are placed where the old ones load; the answer says so",
                  any("load-order place of CmpOld.esp" in a for a in r.get("assumptions", [])) and "note" in r and "newest_save" in r)
            check("compare_mods: the game's own files are no conflicts, only counted; losses come first and are counted",
                  "textures/cmp/vanilla.dds" not in conf_ and r["files"]["counts"]["overrides_game_files"] == 1
                  and r["files"]["counts"]["loses"] == 1 and r["files"]["conflicts"][0]["result"] == "loses")
            e,t = call("compare_mods", {"old": "Cmp Old", "new": "Cmp New", "limit": 1}); r1 = json.loads(t) if not e else {}
            check("compare_mods: limit cuts lists, not counts",
                  not e and len(r1["files"]["added"]) == 1 and r1["files"]["counts"]["added"] > 1
                  and r1["plugins"]["counts"]["renumbered"] == 1 and r1["scripts"]["counts"]["changed"] == 1
                  and r1["animations"]["counts"]["behaviors"] == 1 and all("count" in x for x in r1["new_game_signs"]))
            org.ml.active.discard("Cmp Old"); org.pl.st["CmpOld.esp"] = mobase.PluginState.INACTIVE
            e,t = call("compare_mods", {"old": "Cmp Old", "new": "Cmp New"}); rd_ = json.loads(t) if not e else {}
            check("compare_mods: a disabled old mod still answers, and says the new plugins load last",
                  not e and any("disabled" in a and "last" in a for a in rd_["assumptions"]))
            org.ml.active.add("Cmp Old"); org.pl.st["CmpOld.esp"] = mobase.PluginState.ACTIVE
            e,t = call("compare_mods", {"old": "Cmp Old", "new": "cmp old"})
            e2,t2 = call("compare_mods", {"old": "Fixes", "new": "Cmp New"})
            check("compare_mods: the same mod twice, and a separator, are refused", e and "same mod" in t and e2 and "separator" in t2)
        finally:
            for n_ in ("Cmp Old", "Cmp New", "Cmp Third"):
                org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
            for pn_ in ("CmpBase.esm", "CmpOld.esp", "CmpPatch.esp"):
                org.pl.order.remove(pn_); del org.pl.st[pn_]; del org.plugin_files[pn_]
        # -- check_menus --
        from fixtures import make_plugin as mn_mp, make_pex as mn_pex, make_vmad as mn_vm, make_bsa as mn_bsa
        mroot_ = os.path.join(tmp, "mods")
        # loose paths below Data in lower case: vfs.read opens the index's lower-case path, which only Windows finds in any case
        def mw_(mod, rel, data=b"x"):
            p_ = os.path.join(mroot_, mod, *rel.split("/")); os.makedirs(os.path.dirname(p_), exist_ok=True)
            with open(p_, "wb") as f: f.write(data)
            return p_
        def mstr_(t): b_ = t.encode("cp1252"); return struct.pack("<H", len(b_)) + b_
        def quest_(fid, edid, script, mod_name):
            return ("QUST", fid, [("EDID", edid.encode() + b"\0"), ("VMAD", mn_vm([(script, [("ModName", 2, mstr_(mod_name))])]))], 0)
        mw_("Menu Base", "scripts/ski_configbase.pex", mn_pex("SKI_ConfigBase", "Quest"))
        mw_("Menu Base", "scripts/mcm_configbase.pex", mn_pex("MCM_ConfigBase", "SKI_ConfigBase"))
        mw_("Menu Base", "skse/plugins/PapyrusUtil.dll")
        mn_mp(mw_("Menu Mod", "MenuMod.esp"), ["Skyrim.esm"], [quest_(0x01000800, "MyMenuQuest", "MyMCM", "$MyMenu"),
                                                               ("QUST", 0x01000801, [("EDID", b"PlainQuest\0")], 0)])
        mw_("Menu Mod", "scripts/mymcm.pex", mn_pex("MyMCM", "SKI_ConfigBase", extra_strings=("JsonUtil", "SavePreset")))
        mw_("Menu Mod", "interface/translations/menumod_english.txt", b"\xff\xfe" + "$MyMenu\tMy Menu\r\n$CodeTitle\tNamed In Code\r\n".encode("utf-16-le"))
        mn_mp(mw_("Helper Mod", "HelperMod.esp"), ["Skyrim.esm"], [quest_(0x01000800, "HelperQuest", "HelperMCM", "Helper Display")])
        mw_("Helper Mod", "scripts/helpermcm.pex", mn_pex("HelperMCM", "MCM_ConfigBase"))
        mw_("Helper Mod", "mcm/config/helpermod/config.json",
            b'{"modName": "HelperMod", "displayName": "Helper Menu", "pages": [{"content": [{"id": "bEnabled:Main", "text": "Enable"}]}]}')
        mw_("Helper Mod", "mcm/config/helpermod/settings.ini", b"[Main]\nbEnabled=1\nfScale=0.5\n")
        mw_("Menu Output", "mcm/settings/helpermod.ini", b"[Main]\nbEnabled=0\nfScale=0.5\n")
        mn_mp(mw_("Menu Mod", "CodeName.esp"), ["Skyrim.esm"], [
            ("QUST", 0x01000800, [("EDID", b"CodeQuest\0"), ("VMAD", mn_vm([("CodeMCM", [("ModName", 2, mstr_("Short"))])]))], 0)])
        mw_("Menu Mod", "scripts/codemcm.pex", mn_pex("CodeMCM", "SKI_ConfigBase", text_sets=(("::ModName_var", "$CodeTitle"),)))
        mn_mp(mw_("Off Mod", "OffMod.esp"), ["Skyrim.esm"], [quest_(0x01000800, "OffQuest", "OffMCM", "Off Menu")])
        mn_bsa(os.path.join(mroot_, "Off Mod", "OffMod.bsa"), {"scripts\\offmcm.pex": mn_pex("OffMCM", "SKI_ConfigBase")})
        mw_("Lone Menu", "mcm/config/lonemenu/config.json", b'{"modName": "LoneMenu", "displayName": "Lone"}')
        mw_("Shader Mod", "skse/plugins/CommunityShaders.dll")
        mw_("Shader Mod", "skse/plugins/CommunityShaders/SettingsUser.json", b"{}")
        mn_mods_ = ("Menu Base", "Menu Mod", "Helper Mod", "Menu Output", "Off Mod", "Lone Menu", "Shader Mod")
        for n_ in mn_mods_:
            org.ml.order.append(n_); org.ml.mods[n_] = Mod(n_, os.path.join(mroot_, n_)); org.ml.active.add(n_)
        mn_plugins_ = {"MenuMod.esp": "Menu Mod", "CodeName.esp": "Menu Mod", "HelperMod.esp": "Helper Mod", "OffMod.esp": "Off Mod"}
        for pn_, mod_ in mn_plugins_.items():
            org.pl.order.append(pn_); org.pl.st[pn_] = mobase.PluginState.INACTIVE if pn_ == "OffMod.esp" else mobase.PluginState.ACTIVE
            org.plugin_files[pn_] = os.path.join(mroot_, mod_, pn_)
        mn_origin_ = org.pl.origin
        org.pl.origin = lambda n: {k.lower(): v for k, v in mn_plugins_.items()}.get(n.lower()) or mn_origin_(n)
        mstate_ = os.path.join(org.profilePath(), "mo2mcp_menus.json")
        from fixtures import make_ess as mn_ess, make_papyrus_data as mn_pap
        msave_dir_ = os.path.join(org.profilePath(), "saves"); os.makedirs(msave_dir_, exist_ok=True)
        msave_ = os.path.join(msave_dir_, "zz_menu_values.ess")
        with open(msave_, "wb") as f:
            f.write(mn_ess(["Skyrim.esm"], papyrus_block=mn_pap(
                [("SKI_ConfigBase", "Quest", [("_x", "Int")]), ("MyMCM", "SKI_ConfigBase", [("::count_var", "Int")])],
                [(0x501, "MyMCM", "", 0, [(3, 1), (3, 9)])])))
        os.utime(msave_, (time.time() + 3600, time.time() + 3600))
        try:
            e,t = call("check_menus"); r = json.loads(t) if not e else {}
            if e: print(t)
            by_ = {m["name"]: m for m in r.get("menus", [])}
            my_, hp_, off_, lone_ = by_.get("My Menu", {}), by_.get("Helper Menu", {}), by_.get("Off Menu", {}), by_.get("Lone", {})
            check("check_menus: a SkyUI menu by its name in game, with its own presets (PapyrusUtil installed)",
                  not e and my_.get("type") == "skyui" and my_.get("saves") == "presets" and my_.get("framework") == "PapyrusUtil"
                  and my_.get("mod") == "Menu Mod" and my_.get("plugin") == "MenuMod.esp" and my_.get("quest") == "MyMenuQuest")
            check("check_menus: a SkyUI menu's value in the newest save that differs from the script's starting value; "
                  "a menu not yet in the save says so",
                  my_.get("save_changed") == [{"setting": "count", "type": "Int", "value": 9, "default": 7}]
                  and "not in the save" in by_.get("Named In Code", {}).get("save_note", "")
                  and r.get("save", {}).get("save") == "zz_menu_values.ess" and r["save"].get("player") == "Tester"
                  and "save_changed" not in hp_)
            check("check_menus: a SkyUI menu named in its script's code (wins over the quest's ModName, as in game; key "
                  "from another mod's translation file); an MCM Helper menu found by its plugin's name, once",
                  by_.get("Named In Code", {}).get("quest") == "CodeQuest" and "Short" not in by_ and "Helper Display" not in by_
                  and [m["name"] for m in r.get("menus", [])].count("Helper Menu") == 1)
            check("check_menus: an MCM Helper menu, saved automatically, with the value changed from its default",
                  hp_.get("type") == "mcm_helper" and hp_.get("saves") == "automatic" and hp_.get("in") == "Menu Output"
                  and hp_.get("settings_file") == "MCM\\Settings\\HelperMod.ini"
                  and hp_.get("changed") == [{"setting": "bEnabled:Main", "label": "Enable", "value": "0", "default": "1"}])
            check("check_menus: a menu whose plugin is switched off won't show (script read from the plugin's own BSA)",
                  off_.get("status") == "plugin_off" and off_.get("type") == "skyui" and r.get("summary", {}).get("wont_show") == 1)
            check("check_menus: an MCM Helper config no quest names is still listed, with a note",
                  lone_.get("type") == "mcm_helper" and lone_.get("quest") is None and "another way" in lone_.get("note", ""))
            cs_ = (r.get("other_menus") or [{}])[0]
            check("check_menus: Community Shaders as an overlay menu with its settings file and the mod holding it",
                  cs_.get("name") == "Community Shaders" and cs_.get("mod") == "Shader Mod"
                  and cs_.get("settings_files") == [{"file": "skse\\plugins\\communityshaders\\settingsuser.json", "in": "Shader Mod"}])
            s_ = r.get("summary", {})
            check("check_menus: summary counts; a quest without menu script ignored",
                  s_ == {"menus": 4, "saved_automatically": 2, "own_presets": 1, "presets_framework_missing": 0,
                         "save_only": 1, "other_menus": 1, "wont_show": 1})
            check("check_menus: the first check calls nothing new and is remembered in the profile",
                  r.get("since_last_check", {}).get("new") == [] and os.path.isfile(mstate_))
            org.ml.active.discard("Lone Menu"); org.ml.active.discard("Shader Mod")
            e,t = call("check_menus", {"settings": False}); r2 = json.loads(t) if not e else {}
            by2_ = {m["name"]: m for m in r2.get("menus", [])}
            check("check_menus: a menu whose mod is switched off is gone; settings=false leaves out the values; "
                  "another mod's copy of a DLL takes over its overlay",
                  not e and r2["since_last_check"]["gone"] == ["Lone"] and "Lone" not in by2_
                  and "changed" not in by2_.get("Helper Menu", {}) and r2["other_menus"][0]["mod"] == "CS Core")
            org.ml.active.add("Lone Menu"); org.ml.active.add("Shader Mod")
            e,t = call("check_menus", {"remember": False}); r3 = json.loads(t) if not e else {}
            check("check_menus: remember=false neither compares nor updates the record",
                  not e and "since_last_check" not in r3 and not any(m.get("new") for m in r3["menus"]))
            e,t = call("check_menus"); r4 = json.loads(t) if not e else {}
            news_ = {m["name"] for m in r4.get("menus", []) + r4.get("other_menus", []) if m.get("new")}
            check("check_menus: a menu that came back is marked new", not e and news_ == {"Lone"}
                  and r4["since_last_check"]["new"] == ["Lone"] and r4["since_last_check"]["gone"] == [])
            # the Menus tab: built by the plugin, hooked to MO2's change signals
            check("menus tab: built with the Hotkeys tab (as panels: the test window has no Downloads tab) and hooked to mod, plugin and profile changes",
                  plug._menus is not None and plug._hotkeys is not None and {k for k, _ in org.ml.hooks} == {"state", "installed", "removed"}
                  and {k for k, _ in org.pl.hooks} == {"state", "refreshed"} and len(org.profile_hooks) >= 1)
            import inspect as insp_
            def one_arg_(cb_):
                ps_ = list(insp_.signature(cb_).parameters.values())
                return len(ps_) == 1 and ps_[0].kind in (ps_[0].POSITIONAL_ONLY, ps_[0].POSITIONAL_OR_KEYWORD)
            state_hooks_ = [cb_ for k_, cb_ in org.ml.hooks + org.pl.hooks if k_ == "state"]
            def marks_(cb_, *args_):
                plug._menus.stale = False; plug._invoker.invoke(lambda: cb_(*args_), 10); return plug._menus.stale
            check("the hooks for a changed mod or plugin state take one argument, all changes at once: the form MO2 2.5 asks for (the other form puts a 'deprecated' warning in MO2's log at every start)",
                  len(state_hooks_) >= 2 and all(one_arg_(cb_) for cb_ in state_hooks_)
                  and marks_([cb_ for k_, cb_ in org.ml.hooks if k_ == "state"][-1], {"Some Mod": 1})
                  and marks_([cb_ for k_, cb_ in org.pl.hooks if k_ == "state"][-1], {"Some.esp": 1}))
            def ui_setup_():
                from PyQt6.QtWidgets import QMainWindow as QMW_
                from mo2_mcp.menusui import MenusUi as MU_
                w_ = QMW_(); w_.resize(800, 600); w_.show(); app.processEvents()
                u_ = MU_(w_, lambda: plug._tools.check_menus({"remember": False}), plug._invoker.post)
                app.processEvents(); u_.check(); return w_, u_
            mw2_, mu_ = plug._invoker.invoke(ui_setup_, 30)
            for _ in range(200):
                if not plug._invoker.invoke(lambda: mu_.running): break
                time.sleep(0.05)
            def ui_read_():
                tops_ = [mu_.tree.topLevelItem(i) for i in range(mu_.tree.topLevelItemCount())]
                return ([x.text(0) for x in tops_], mu_.label.text(),
                        [(tops_[1].child(i).text(0), tops_[1].child(i).text(3), tops_[1].child(i).childCount()) for i in range(tops_[1].childCount())] if len(tops_) > 1 else [])
            titles_, label_, helpers_ = plug._invoker.invoke(ui_read_, 30)
            check("menus tab: grouped by how menus keep their settings, problems first",
                  titles_ == ["Won't show (1)", "Saved automatically (MCM Helper) (2)", "Own save/load (1)",
                              "Set by hand for each new character (1)", "Other menus (SKSE plugins) (1)"]
                  and label_.startswith("Checked") and "4 MCMs" in label_ and "1 won't show" in label_)
            check("menus tab: an MCM Helper row says where its settings are and lists the changed value under it",
                  ("Helper Menu", "saved for every new character · 1 changed · in Menu Output", 1) in helpers_
                  and "values from the newest save (Tester, level 3)" in label_)
            def stale_():
                mu_.dock.hide(); app.processEvents(); mu_.mark_stale({"x": 1}); return mu_.stale, mu_.running, mu_.timer.isActive(), mu_.label.text()
            st_ = plug._invoker.invoke(stale_, 30)
            check("menus tab: a change while the tab is hidden marks it out of date without checking",
                  st_[0] is True and st_[1] is False and st_[2] is False and "out of date" in st_[3])
            def broken_ui_():
                from mo2_mcp.menusui import MenusUi as MU_
                def boom_(): raise RuntimeError("no build")
                u2_ = MU_(mw2_, boom_, plug._invoker.post); u2_.check(); return u2_
            mu2_ = plug._invoker.invoke(broken_ui_, 30)
            for _ in range(200):
                if not plug._invoker.invoke(lambda: mu2_.running): break
                time.sleep(0.05)
            check("menus tab: a failing check is shown in the tab", "Check failed: no build" in plug._invoker.invoke(lambda: mu2_.label.text()))
            def tab_ui_():
                from PyQt6.QtWidgets import QMainWindow as QMW_, QTabWidget as QTW_, QWidget as QW_
                from mo2_mcp.menusui import MenusUi as MU_
                w_ = QMW_(); tabs_ = QTW_(w_); w_.setCentralWidget(tabs_)
                for name_, obj_ in (("Plugins", "espTab"), ("Downloads", "downloadTab")):
                    pg_ = QW_(); pg_.setObjectName(obj_); tabs_.addTab(pg_, name_)
                w_.resize(800, 600); w_.show(); app.processEvents()
                scans_ = []
                u_ = MU_(w_, lambda: scans_.append(1) or {"summary": {}, "menus": [], "other_menus": []}, plug._invoker.post)
                app.processEvents()
                before_ = (u_.dock, [tabs_.tabText(i) for i in range(tabs_.count())], u_.visible())
                tabs_.setCurrentIndex(2); app.processEvents()
                return w_, u_, scans_, before_
            tw_, tu_, tscans_, tbefore_ = plug._invoker.invoke(tab_ui_, 30)
            for _ in range(100):
                if tscans_ and not plug._invoker.invoke(lambda: tu_.running): break
                time.sleep(0.05)
            check("menus tab: placed after MO2's Downloads tab (no panel), not checked while another tab is in front",
                  tbefore_ == (None, ["Plugins", "Downloads", "Menus"], False))
            check("menus tab: opening the tab checks the menus; the list scrolls pixel by pixel",
                  len(tscans_) == 1 and plug._invoker.invoke(lambda: (tu_.visible(), tu_.tree.verticalScrollMode().name)) == (True, "ScrollPerPixel"))
            plug._invoker.invoke(lambda: tw_.close())
            plug._invoker.invoke(lambda: mw2_.close())
        finally:
            for n_ in mn_mods_:
                org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
            if os.path.exists(msave_): os.remove(msave_)
            for pn_ in mn_plugins_:
                org.pl.order.remove(pn_); del org.pl.st[pn_]; del org.plugin_files[pn_]
            org.pl.origin = mn_origin_
        # -- check_hotkeys --
        hroot_ = os.path.join(tmp, "mods")
        def hw_(mod, rel, data):
            p_ = os.path.join(hroot_, mod, *rel.split("/")); os.makedirs(os.path.dirname(p_), exist_ok=True)
            with open(p_, "wb") as f: f.write(data)
        hw_("Key Game", "interface/controls/pc/controlmap.txt",
            b"// header\n\nActivate\t\t0x12\t\t0xff\t0x1000\t1\t1\t1\t0x804\nJournal\t\t0x24\t\t0xff\t0x0010\t1\t1\t1\t0x808\n\nMenu\t0x30\t0xff\t0xff\t0\t0\t0\n")
        hw_("Key Mod", "mcm/config/keymod/config.json",
            b'{"displayName": "Key Mod", "pages": [{"content": [{"id": "iUse:Main", "type": "keymap", "text": "Use"}]}]}')
        hw_("Key Mod", "mcm/config/keymod/settings.ini", b"[Main]\niUse=18\n")
        hw_("Key Shaders", "skse/plugins/communityshaders/settingsuser.json", b'{"Menu": {"ToggleKey": 36, "EffectToggleKey": 131}}')
        hw_("Key Risa", "skse/plugins/risaallinonemenu/settings/risaallinonemenu.ini", b"[General]\nHotkeyDIK = 199\nHotkeyCtrl = 0\n")
        hk_mods_ = ("Key Game", "Key Mod", "Key Shaders", "Key Risa")
        for n_ in hk_mods_:
            org.ml.order.append(n_); org.ml.mods[n_] = Mod(n_, os.path.join(hroot_, n_)); org.ml.active.add(n_)
        custom_ = os.path.join(tmp, "docs", "ControlMap_Custom.txt")
        try:
            e,t = call("check_hotkeys"); r = json.loads(t) if not e else {}
            if e: print(t)
            cf_ = {c["key"]: sorted(b["mod"] for b in c["bindings"]) for c in r.get("conflicts", [])}
            check("check_hotkeys: a mod's MCM Helper key on the game's Activate key, and two overlay keys on Home",
                  not e and cf_ == {"E": ["Key Mod", "Skyrim"], "Home": ["Key Risa", "Key Shaders"]}
                  and r["summary"] == {"conflicts": 2, "mod_hotkeys": 4, "guessed": 0, "game_controls": 2} and "game_controls" not in r
                  and r["guessed_hotkeys"] == [])
            hw_("Key Guess", "skse/plugins/guessmod.ini", b"[Keys]\niMenuHotkey = 199\nfKeyboardSpeed = 50.0\niOtherHotkey = 60\n")
            hw_("Key Guess", "skse/plugins/guessmod/big.json", b'{"ToggleKey": 35, "pad": "' + b"x" * 300_000 + b'"}')
            _mk(os.path.join(hroot_, "Key Guess", "KeyGuess.bsa"), {"skse\\plugins\\inbsa.ini": b"[A]\niHotkey = 34\n"})   # plugins read loose files only
            hw_("Key Guess", "skse/plugins/immersiveequipmentdisplays.ini", b"[GUI]\nToggleKeys = 0x67\n")
            org.pl.order.append("KeyGuess.esp"); org.pl.st["KeyGuess.esp"] = mobase.PluginState.ACTIVE
            org.ml.order.append("Key Guess"); org.ml.mods["Key Guess"] = Mod("Key Guess", os.path.join(hroot_, "Key Guess")); org.ml.active.add("Key Guess")
            e,t = call("check_hotkeys"); rg = json.loads(t) if not e else {}
            check("check_hotkeys: hotkeys guessed from an unknown SKSE plugin's settings are listed apart, with the uses of the same key; "
                  "they are never counted as conflicts, and very large files are not searched",
                  not e and rg["summary"] == {"conflicts": 2, "mod_hotkeys": 5, "guessed": 2, "game_controls": 2}
                  and [(g["key"], g["setting"], g["mod"], g["from"]) for g in rg["guessed_hotkeys"]]
                      == [("F2", "iOtherHotkey", "Key Guess", "skse\\plugins\\guessmod.ini [Keys] iOtherHotkey"),
                          ("Home", "iMenuHotkey", "Key Guess", "skse\\plugins\\guessmod.ini [Keys] iMenuHotkey")]
                  and "same_key_as" not in rg["guessed_hotkeys"][0]
                  and sorted(x["mod"] for x in rg["guessed_hotkeys"][1]["same_key_as"]) == ["Key Risa", "Key Shaders"]
                  and "guess" in rg["note"])
            ied_ = [b for b in rg["mod_hotkeys"] if b["action"].startswith("Immersive Equipment Displays")]
            check("check_hotkeys: a settings file inside a BSA is not searched; a key code without a key name says so",
                  all("inbsa" not in g["from"] for g in rg["guessed_hotkeys"]) and len(ied_) == 1 and ied_[0]["key"] == "key 0x67"
                  and "normal keyboard" in ied_[0].get("note", ""))
            org.pl.order.remove("KeyGuess.esp"); del org.pl.st["KeyGuess.esp"]
            # hotkeys of plain SkyUI menus live in the save: the newest save's menu scripts are searched
            from fixtures import make_ess as hk_ess, make_papyrus_data as hk_pap
            hsave_dir_ = os.path.join(org.profilePath(), "saves"); os.makedirs(hsave_dir_, exist_ok=True)
            hsave_ = os.path.join(hsave_dir_, "zz_hotkeys.ess")
            with open(hsave_, "wb") as f:
                f.write(hk_ess(["Skyrim.esm"], papyrus_block=hk_pap(
                    [("SKI_ConfigBase", "Quest", [("::ModName_var", "String")]), ("MCM_ConfigBase", "SKI_ConfigBase", []),
                     ("DodgeMCM", "SKI_ConfigBase", [("dodgekey", "Int"), ("count", "Int")]),
                     ("NamelessMCM", "SKI_ConfigBase", [("::MenuKey_var", "Int")]),
                     ("HelperMCM", "MCM_ConfigBase", [("togglekey", "Int")]), ("OtherScript", "Quest", [("somekey", "Int")])],
                    [(0x601, "DodgeMCM", "", 0, [(2, "Dodge Menu"), (3, 199), (3, 5)]),
                     (0x602, "HelperMCM", "", 0, [(2, "Helper"), (3, 34)]), (0x603, "OtherScript", "", 0, [(3, 35)]),
                     (0x604, "NamelessMCM", "", 0, [(2, "$NAMELESS_TITLE"), (3, 60)])])))
            os.utime(hsave_, (time.time() + 7200, time.time() + 7200))
            hw_("Key Guess", "scripts/dodgemcm.pex", b"x")
            hw_("Key Guess", "interface/translations/keyguess_english.txt", "$NAMELESS_TITLE\tNameless Menu\n".encode("utf-16"))
            e,t = call("check_hotkeys"); rs = json.loads(t) if not e else {}
            sg_ = {g["setting"]: g for g in rs.get("guessed_hotkeys", [])}
            check("check_hotkeys: a plain SkyUI menu's hotkey from the newest save, with the menu's name, its mod and the uses "
                  "of the same key; MCM Helper menus (kept in files) and other scripts are not searched",
                  not e and sorted(sg_) == ["Dodge Menu: dodgekey", "Nameless Menu: MenuKey", "iMenuHotkey", "iOtherHotkey"]
                  and "are guessed" in rs["not_read"]
                  and sg_["Dodge Menu: dodgekey"]["key"] == "Home" and sg_["Dodge Menu: dodgekey"]["mod"] == "Key Guess"
                  and sg_["Dodge Menu: dodgekey"]["from"] == "save zz_hotkeys.ess: DodgeMCM dodgekey"
                  and sorted(x["mod"] for x in sg_["Dodge Menu: dodgekey"]["same_key_as"]) == ["Key Risa", "Key Shaders"]
                  and sg_["Nameless Menu: MenuKey"]["key"] == "F2" and sg_["Nameless Menu: MenuKey"]["mod"] == "?"
                  and rs["save"] == {"save": "zz_hotkeys.ess", "player": "Tester", "level": rs["save"]["level"]}
                  and rs["summary"]["guessed"] == 4 and rs["summary"]["conflicts"] == 2)
            e,t = call("check_hotkeys", {"save": False}); rs = json.loads(t) if not e else {}
            check("check_hotkeys save=false does not read the save, and says the SkyUI menus' hotkeys were not read",
                  not e and rs["summary"]["guessed"] == 2 and "save" not in rs and "not read" in rs["not_read"])
            with open(hsave_, "wb") as f: f.write(b"not a save")
            os.utime(hsave_, (time.time() + 7200, time.time() + 7200))
            e,t = call("check_hotkeys"); rs = json.loads(t) if not e else {}
            check("check_hotkeys: a save that can't be read is said, and the rest still answers",
                  not e and "zz_hotkeys.ess" in rs.get("save", {}).get("not_read", "") and rs["summary"]["guessed"] == 2
                  and "not read" in rs["not_read"])
            newest0_ = plug._tools._newest_save
            plug._tools._newest_save = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
            try:
                e,t = call("check_hotkeys"); rs = json.loads(t) if not e else {}
            finally:
                plug._tools._newest_save = newest0_
            check("check_hotkeys: an error nobody expected while reading the save does not take the answer down",
                  not e and "boom" in rs.get("save", {}).get("not_read", "") and rs["summary"]["conflicts"] == 2)
            os.remove(hsave_)
            org.ml.order.remove("Key Guess"); del org.ml.mods["Key Guess"]; org.ml.active.discard("Key Guess")
            f20_ = [b for b in r.get("mod_hotkeys", []) if b["key"] == "F20"]
            check("check_hotkeys: a key with no key on the keyboard is listed with a note, never a conflict",
                  len(f20_) == 1 and "normal keyboard" in f20_[0].get("note", "") and "F20" not in cf_)
            os.makedirs(os.path.dirname(custom_), exist_ok=True)
            with open(custom_, "w") as f: f.write("Activate\t\t0x21\t\t0xff\t0x1000\t1\t1\t1\t0x804\n")
            e,t = call("check_hotkeys", {"game_controls": True}); r2 = json.loads(t) if not e else {}
            check("check_hotkeys: keys remapped in game (ControlMap_Custom.txt) win over the control map; game_controls lists them",
                  not e and "remapped" in r2.get("game_controls_from", "") and [g["key"] for g in r2.get("game_controls", [])] == ["F"]
                  and "E" not in {c["key"] for c in r2["conflicts"]})
            def hk_tab_():
                from PyQt6.QtWidgets import QMainWindow as QMW_, QTabWidget as QTW_, QWidget as QW_
                from mo2_mcp.menusui import HotkeysUi as HU_, MenusUi as MU_
                w_ = QMW_(); tabs_ = QTW_(w_); w_.setCentralWidget(tabs_)
                pg_ = QW_(); pg_.setObjectName("downloadTab"); tabs_.addTab(pg_, "Downloads")
                w_.resize(800, 600); w_.show(); app.processEvents()
                mu2_ = MU_(w_, lambda: {"summary": {}, "menus": [], "other_menus": []}, plug._invoker.post)
                hu_ = HU_(w_, lambda: plug._tools.check_hotkeys({"game_controls": True}), plug._invoker.post)
                tabs_.setCurrentIndex(2); app.processEvents()
                return w_, hu_, [tabs_.tabText(i) for i in range(tabs_.count())]
            hw2_, hu_, htabs_ = plug._invoker.invoke(hk_tab_, 30)
            for _ in range(200):
                if hu_.result is not None and not plug._invoker.invoke(lambda: hu_.running): break
                time.sleep(0.05)
            def hk_read_():
                tops_ = [hu_.tree.topLevelItem(i) for i in range(hu_.tree.topLevelItemCount())]
                first_ = tops_[0] if tops_ else None
                kids_ = [(first_.child(i).text(0), first_.child(i).childCount()) for i in range(first_.childCount())] if first_ else []
                return [x.text(0) for x in tops_], hu_.label.text(), kids_, hu_.tree.objectName()
            htitles_, hlabel_, hkids_, hname_ = plug._invoker.invoke(hk_read_, 30)
            check("hotkeys tab: after Menus; conflicts first, each key with its uses under it; then mod hotkeys and game controls",
                  htabs_ == ["Downloads", "Menus", "Hotkeys"] and hname_ == "mo2mcpHotkeysTree"
                  and htitles_[:3] == ["Conflicts (1)", "Mod hotkeys (4)", "Game controls (1)"] and hkids_ == [("Home", 2)]
                  and hlabel_.startswith("Checked") and "1 conflict," in hlabel_)
            def hk_guess_():
                hu_.result = {"summary": {"conflicts": 0, "mod_hotkeys": 0, "guessed": 1, "game_controls": 0}, "conflicts": [], "mod_hotkeys": [],
                              "guessed_hotkeys": [{"key": "Home", "setting": "Dodge Menu: dodgekey", "mod": "Key Guess", "from": "save x.ess: DodgeMCM dodgekey",
                                                   "same_key_as": [{"key": "Home", "action": "Risa: open", "mod": "Key Risa", "context": "global", "from": "r"}]}],
                              "save": {"save": "x.ess", "player": "Tester", "level": 3}}
                hu_._draw()
                tops_ = [hu_.tree.topLevelItem(i) for i in range(hu_.tree.topLevelItemCount())]
                g_ = next((x for x in tops_ if x.text(0).startswith("Guessed")), None)
                rows_ = [(g_.child(i).text(0), g_.child(i).text(1), g_.child(i).text(2), g_.child(i).childCount()) for i in range(g_.childCount())] if g_ else None
                titles_ = [x.text(0) for x in tops_]
                hu_.result["save"] = {"not_read": "no saves in the profile"}
                hu_._draw()
                return (titles_, rows_, hu_._summary(hu_.result),
                        [hu_.tree.topLevelItem(i).text(0) for i in range(hu_.tree.topLevelItemCount())][-1])
            gtitles_, grows_, gsum_, gnot_ = plug._invoker.invoke(hk_guess_, 30)
            check("hotkeys tab: guessed hotkeys are a group of their own, each with the known uses of the same key under it",
                  gtitles_ == ["Mod hotkeys (0)", "Guessed hotkeys (1)", "Save read: x (Tester, level 3)"]
                  and grows_ == [("Home", "Dodge Menu: dodgekey", "Key Guess", 1)] and "1 guessed" in gsum_
                  and gnot_ == "Save not read: no saves in the profile")
            plug._invoker.invoke(lambda: hw2_.close())
            # -- the Shaders tab (t37), drawn from a check_community_shaders answer --
            cs_res_ = {"core": {"mod": "CS Core", "log_version": "2-0-1-0", "log_written": "2026-12-05 10:00",
                                "dll_copies": [{"mod": "CS Core", "mod_enabled": True, "wins": True}]},
                       "summary": {"features": 3, "loaded_last_start": 2, "problems": 1},
                       "problems": ["Zed: Zed 0-1-0 is an old feature version"],
                       "features": [{"feature": "Alpha", "mod": "CS Core", "version": "1-2-0", "last_start": "loaded"},
                                    {"feature": "Epsilon", "mod": "CS Core", "version": "1-0-0", "last_start": "disabled at boot"},
                                    {"feature": "Zed", "mod": "CS Core", "version": "0-1-0", "last_start": "not loaded",
                                     "problem": "Zed 0-1-0 is an old feature version"}],
                       "settings": {"mod": "SKSE Out", "written": "2026-12-05 09:00", "version": "2-0-1-0", "off_at_boot": ["Epsilon"],
                                    "baseline": ["Base"], "active": "", "general": {"Enable Shaders": True, "Enable Disk Cache": False}},
                       "presets": [{"id": "Base", "name": "Base", "type": "Baseline", "author": "B", "version": "1.0.0", "mod": "Pack",
                                    "cs_version": "2.0.0", "requires": [], "turns_off": [], "chosen": "baseline"},
                                   {"id": "Sky", "name": "Sky Pack", "type": "CS", "author": "A", "version": "1.0.0", "mod": "Pack",
                                    "cs_version": "2.1.0", "requires": ["Omega"], "turns_off": [], "note": "needs Omega, which isn't installed"}],
                       "weathers": [{"plugin": "Gone.esp", "files": 1, "in_load_order": False}],
                       "shader_cache": [{"mod": "(Overwrite)", "files": 12, "newest": "2026-12-05 10:01"}]}
            def sh_tab_():
                from PyQt6.QtWidgets import QMainWindow as QMW_, QTabWidget as QTW_, QWidget as QW_
                from mo2_mcp.menusui import ShadersUi as SU_
                w_ = QMW_(); tabs_ = QTW_(w_); w_.setCentralWidget(tabs_)
                pg_ = QW_(); pg_.setObjectName("downloadTab"); tabs_.addTab(pg_, "Downloads")
                w_.resize(800, 600); w_.show(); app.processEvents()
                su_ = SU_(w_, lambda: cs_res_, plug._invoker.post)
                tabs_.setCurrentIndex(1); app.processEvents()
                return w_, su_, [tabs_.tabText(i) for i in range(tabs_.count())]
            sw_, su_, stabs_ = plug._invoker.invoke(sh_tab_, 30)
            for _ in range(200):
                if su_.result is not None and not plug._invoker.invoke(lambda: su_.running): break
                time.sleep(0.05)
            def sh_read_():
                tops_ = [su_.tree.topLevelItem(i) for i in range(su_.tree.topLevelItemCount())]
                rows_ = {t.text(0): [tuple(t.child(i).text(c) for c in range(4)) for i in range(t.childCount())] for t in tops_}
                return [t.text(0) for t in tops_], rows_, su_.label.text(), su_.tree.objectName()
            stitles_, srows_, slabel_, sname_ = plug._invoker.invoke(sh_read_, 30)
            check("Shaders tab: problems first, then Community Shaders, features, presets, your settings, weathers and the cache",
                  stabs_ == ["Downloads", "Shaders"] and sname_ == "mo2mcpShadersTree"
                  and stitles_ == ["Problems (1)", "Community Shaders", "Features (3)", "Presets (2)", "Your settings",
                                   "Per-weather settings (1)", "Shader cache"]
                  and slabel_.startswith("Checked") and "3 features" in slabel_ and "1 problem" in slabel_)
            check("Shaders tab: features with version, mod and status (off at boot shown), presets with the chosen one marked",
                  ("Epsilon", "1-0-0", "CS Core", "disabled at boot · off at boot in your settings") in srows_["Features (3)"]
                  and srows_["Presets (2)"][0] == ("Base", "1.0.0", "Pack", "Baseline by B · chosen as baseline")
                  and srows_["Presets (2)"][1][3].startswith("CS by A · needs Omega")
                  and ("Enable Disk Cache", "off", "", "") in srows_["Your settings"]
                  and ("Off at boot", "Epsilon", "", "") in srows_["Your settings"]
                  and srows_["Per-weather settings (1)"] == [("Gone.esp", "1 file", "", "plugin not in the load order")])
            off_note_ = "Community Shaders isn't enabled in this profile (its DLL is only in switched-off mods)."
            check("Shaders tab: CS switched off in this profile says just that; not installed at all says so",
                  su_._summary({"core": {"mod": None, "note": off_note_, "dll_copies": []}}) == off_note_
                  and su_._summary({"core": {"mod": None, "dll_copies": []}}).startswith("Community Shaders isn't installed"))
            plug._invoker.invoke(lambda: sw_.close())
        finally:
            for n_ in hk_mods_:
                org.ml.order.remove(n_); del org.ml.mods[n_]; org.ml.active.discard(n_)
            if os.path.exists(custom_): os.remove(custom_)
        cache=json.loads(P.TOOLS_CACHE.read_text()); check("tools cache written", len(cache)==68)
        # -- the token's new home, the panel, the entry in MO2's Tools menu --
        from mo2_mcp import keep as K_, panelui as PU_
        K_.put("lol_token", "")
        check("the user's own store: nothing kept reads as empty; a broken file reads as empty too",
              K_.get("lol_token") == "" and (K_.place().write_text("{not json"), K_.get("lol_token"))[1] == "")
        K_.put("lol_token", "A"); K_.put("other", "B"); K_.put("lol_token", "")
        check("the user's own store: a value is kept in a small file of its own; an empty value removes just that entry",
              K_.get("other") == "B" and K_.get("lol_token") == "" and json.loads(K_.place().read_text()) == {"other": "B"})
        K_.put("other", "")
        logs_m_ = []; hm_ = logging.Handler(); hm_.emit = lambda r_: logs_m_.append(r_.getMessage()); logging.getLogger().addHandler(hm_)
        try:
            org.lol_token = "OLD-TOKEN-1"; plug._invoker.invoke(plug._move_token, 10); moved_ = (K_.get("lol_token"), org.lol_token)
            org.lol_token = "TYPED-LATER"; plug._invoker.invoke(plug._move_token, 10); kept_ = (K_.get("lol_token"), org.lol_token)
            kf0_ = K_.FILE; K_.put("lol_token", ""); K_.FILE = P.Path(tmp) / "kept.json" / "cannot" / "kept.json"   # its folder can't be made: a file is in the way
            org.lol_token = "STAYS-HERE"; plug._invoker.invoke(plug._move_token, 10)
            stuck_ = (org.lol_token, plug._invoker.invoke(plug._panel_values, 10).has_token); K_.FILE = kf0_; org.lol_token = ""
        finally:
            logging.getLogger().removeHandler(hm_)
        check("a Load Order Library token in MO2's settings is moved to the user's own store and taken out of MO2's settings; one already in the store wins",
              moved_ == ("OLD-TOKEN-1", "") and kept_ == ("OLD-TOKEN-1", ""))
        check("if the store can't be written, the token stays in MO2's settings and is still used; no log line ever holds a token",
              stuck_ == ("STAYS-HERE", True) and not any(t_ in m_ for m_ in logs_m_ for t_ in ("OLD-TOKEN-1", "TYPED-LATER", "STAYS-HERE")) and any("could not be moved" in m_ for m_ in logs_m_))
        K_.put("lol_token", "OLD-TOKEN-1")
        ct_ = PU_.connect_text("H:\\Mod Organizer\\plugins\\mo2_mcp\\bridge.ps1"); cj_ = json.loads("{" + ct_ + "}")
        check("the Connect text: valid lines for an AI app's list of MCP servers, with this PC's path to the bridge",
              cj_ == {"moth-priest": {"command": "powershell.exe", "args": ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "H:\\Mod Organizer\\plugins\\mo2_mcp\\bridge.ps1"]}})
        def panel_():
            plug.show_panel(); p_ = plug._panel
            first_ = {"title": p_.windowTitle(), "modal": p_.isModal(), "pages": [p_.pages.tabText(i_) for i_ in range(p_.pages.count())],
                      "connect": p_.connect.toPlainText(), "token": p_.token.text(), "echo": p_.token.echoMode(), "hint": p_.token.placeholderText(),
                      "remove": p_.remove_token.isEnabled(), "ro": p_.read_only.isChecked(), "dl": p_.ask_downloads.isChecked(), "pr": p_.let_loose.isChecked(),
                      "port": p_.port.value(), "extra": p_.extra.toPlainText(), "state": p_.state.text(), "none": p_.changes()}
            p_.read_only.setChecked(True); p_.ask_downloads.setChecked(False); p_.token.setText("NEW-TOKEN-2"); p_.extra.setPlainText("My rules"); ch_ = p_.changes(); p_.save()
            after_ = {"saved": p_.saved.text(), "token": p_.token.text(), "ro": org.read_only, "dl": org.ask_downloads, "pr": org.ask_programs, "extra": org.extra,
                      "kept": K_.get("lol_token"), "changes": ch_, "mo2": org.lol_token}
            p_.remove_token.click(); gone_ = (K_.get("lol_token"), p_.remove_token.isEnabled(), p_.token.placeholderText(), p_.saved.text())
            p_.read_only.setChecked(False); p_.ask_downloads.setChecked(True); p_.extra.setPlainText("Follow the Step guide."); p_.port.setValue(52600); p_.save(); port_ = (org.port_setting, p_.saved.text())
            p_.port.setValue(52599); p_.save(); p_.save(); nothing_ = p_.saved.text()
            p_.let_loose.setChecked(True); loose_ch_ = p_.changes(); p_.save(); loose_ = (loose_ch_, org.ask_programs)
            p_.refresh(); loose_shown_ = p_.let_loose.isChecked(); p_.let_loose.setChecked(False); p_.save(); loose_back_ = org.ask_programs
            lc_first_ = p_.launch_check.isChecked(); p_.launch_check.setChecked(False); lc_ch_ = p_.changes(); p_.save(); lc_off_ = org.ask_launch
            p_.refresh(); lc_shown_ = p_.launch_check.isChecked(); p_.launch_check.setChecked(True); p_.save(); lc_back_ = org.ask_launch
            launch_box_ = (lc_first_, lc_ch_, lc_off_, lc_shown_, lc_back_)
            p_.copy.click(); clip_ = QApp_.clipboard().text(); plug.show_panel(); same_ = plug._panel is p_ and p_.isVisible()
            p_.close(); return first_, after_, gone_, port_, nothing_, clip_, same_, (loose_, loose_shown_, loose_back_), launch_box_
        pf_, pa_, pg_, pp_, pn_, pc_, ps_, pl_, launch_box_ = plug._invoker.invoke(panel_, 30)
        check("the panel: the launch check is on at first; unticking it saves launch_check off (shown unticked after a refresh), ticking turns it back on",
              launch_box_ == (True, {"launch_check": False}, False, False, True))
        check("the panel: ticking Let the Moth loose turns ask_before_programs off (shown ticked again after a refresh); unticking turns asking back on",
              pl_[0] == ({"ask_before_programs": False}, False) and pl_[1] is True and pl_[2] is True)
        check("the panel: a window of its own that is not modal (the AI can work while it is open), with a Connect page and a Settings page, and the server's state at the top",
              pf_["title"] == "Moth Priest" and pf_["modal"] is False and pf_["pages"] == ["Connect", "Settings"]
              and "The server is running on 127.0.0.1:52599" in pf_["state"] and "tool call" in pf_["state"] and ps_)
        check("the panel's Connect page: the lines for the AI app with this install's real path to bridge.ps1, and Copy puts them on the clipboard",
              json.loads("{" + pf_["connect"] + "}")["moth-priest"]["args"][-1] == str(P.HERE / "bridge.ps1") and pc_ == pf_["connect"])
        check("the panel's Settings page shows the settings as they are, in plain words; nothing counts as changed until something is",
              (pf_["ro"], pf_["dl"], pf_["pr"], pf_["port"], pf_["extra"], pf_["none"]) == (False, True, False, 52599, "Follow the Step guide.", {}))
        check("the panel never shows a saved token: the field is empty and masked, and only says that one is saved",
              pf_["token"] == "" and pf_["echo"] == PU_.QLineEdit.EchoMode.Password and "A token is saved" in pf_["hint"] and pf_["remove"]
              and "OLD-TOKEN-1" not in json.dumps({k_: str(v_) for k_, v_ in pf_.items()}))
        check("the panel: Save writes only what was changed; a new token goes to the user's own store, never into MO2's settings, and the field is empty again",
              pa_["changes"] == {"read_only": True, "ask_before_downloads": False, "extra_instructions": "My rules", "lol_token": "NEW-TOKEN-2"}
              and (pa_["ro"], pa_["dl"], pa_["pr"], pa_["extra"], pa_["kept"], pa_["mo2"], pa_["token"]) == (True, False, True, "My rules", "NEW-TOKEN-2", "", "")
              and pa_["saved"] == "Saved.")
        check("the panel: 'Remove the saved token' removes it; a changed port is saved with a note that it needs a restart; saving nothing says so",
              pg_[0] == "" and pg_[1] is False and "None saved" in pg_[2] and pg_[3] == "Saved." and pp_[0] == 52600 and "restarted" in pp_[1]
              and pn_ == "Nothing was changed." and (org.read_only, org.ask_downloads, org.extra, org.port_setting) == (False, True, "Follow the Step guide.", 52599))
        import mo2_mcp as PKG_
        made_ = PKG_.createPlugins(); tool_ = P.PanelTool(plug)
        def tool_opens_():
            tool_.display(); v_ = plug._panel is not None and plug._panel.isVisible(); plug._panel.close(); return v_
        check("MO2 is handed three plugins: Moth Priest itself, the entry 'Moth Priest' in its Tools menu, which belongs to it, has the moth as its icon and opens the panel, and the entry 'Moth Report'",
              len(made_) == 3 and isinstance(made_[0], P.McpPlugin) and isinstance(made_[1], P.PanelTool) and not hasattr(PKG_, "createPlugin")
              and isinstance(made_[2], P.ReportTool) and made_[2].master() == made_[0].name() and not made_[2].icon().isNull()
              and made_[1].master() == made_[0].name() and made_[1].name() != made_[0].name() and made_[1].displayName() == "Moth Priest"
              and made_[1].settings() == [] and not made_[1].icon().isNull() and plug._invoker.invoke(tool_opens_, 20))
        # -- "Connect the Claude app for me" (clientconfig.py and the panel's button) --
        from mo2_mcp import clientconfig as CC_
        cc_root_ = os.path.join(tmp, "claudecfg"); os.makedirs(cc_root_, exist_ok=True)
        cc_app_ = os.path.join(cc_root_, "Roaming"); cc_local_ = os.path.join(cc_root_, "Local")
        store_ = os.path.join(cc_local_, "Claude-Data", "claude_pzs8sxrjxfjjc"); os.makedirs(os.path.join(store_, "rpm"), exist_ok=True)
        normal_ = os.path.join(cc_app_, "Claude"); os.makedirs(normal_, exist_ok=True)
        env_ = {"APPDATA": cc_app_, "LOCALAPPDATA": cc_local_}
        open(os.path.join(store_, "rpm", "claude_desktop_config.json"), "w").write("{}")
        check("Claude app's settings file: none yet, but the app's folders exist: the normal app's folder is offered (a new file is made there)",
              CC_.find(env_) == os.path.join(normal_, "claude_desktop_config.json"))
        open(os.path.join(store_, "claude_desktop_config.json"), "w").write("{}"); os.utime(os.path.join(store_, "claude_desktop_config.json"), (2e9, 2e9))
        open(os.path.join(normal_, "claude_desktop_config.json"), "w").write("{}"); os.utime(os.path.join(normal_, "claude_desktop_config.json"), (1e9, 1e9))
        check("Claude app's settings file: the Microsoft Store version (LOCALAPPDATA\\Claude-Data\\claude_…) is found too, never a copy deeper down; of two, the one written last",
              CC_.find(env_) == os.path.join(store_, "claude_desktop_config.json"))
        check("Claude app's settings file: no Claude app on the PC at all gives None", CC_.find({"APPDATA": os.path.join(tmp, "nothing1"), "LOCALAPPDATA": os.path.join(tmp, "nothing2")}) is None)
        bridge_ = "C:\\Modding\\MO2_Test\\plugins\\mo2_mcp\\bridge.ps1"
        other_ = {"mcpServers": {"devbench-se": {"command": "x.exe", "args": ["--install", "y"]}}, "coworkUserFilesPath": "C:\\Users\\u\\Claude",
                  "preferences": {"menuBarEnabled": True, "list": [1, 2, {"ü": "ö"}]}}
        cfg_ = os.path.join(store_, "claude_desktop_config.json"); raw_ = json.dumps(other_, indent=2, ensure_ascii=False)
        open(cfg_, "w", encoding="utf-8").write(raw_)
        pl_ = CC_.plan(cfg_, bridge_)
        check("connect plan: the entry is added as 'moth-priest' with the exact bridge command, and nothing else in the file changes (other servers, preferences, key order, letters like ü)",
              pl_.state == "add" and pl_.name == "moth-priest" and json.loads(pl_.text)["mcpServers"]["moth-priest"] == {"command": "powershell.exe", "args": ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", bridge_]}
              and {k_: v_ for k_, v_ in json.loads(pl_.text).items() if k_ != "mcpServers"} == {k_: v_ for k_, v_ in other_.items() if k_ != "mcpServers"}
              and list(json.loads(pl_.text)) == list(other_) and list(json.loads(pl_.text)["mcpServers"]) == ["devbench-se", "moth-priest"] and "ü" in pl_.text)
        made_bk_ = CC_.write(pl_)
        check("connect write: a backup of the file as it was is made next to it first, then the new file is written and reads back as valid JSON",
              open(made_bk_, encoding="utf-8").read() == raw_ and os.path.dirname(made_bk_) == store_ and "backup" in os.path.basename(made_bk_)
              and json.loads(open(cfg_, encoding="utf-8").read()) == json.loads(pl_.text))
        again_ = CC_.plan(cfg_, bridge_)
        check("connect plan: done twice, the second time says it is already connected (and names the entry), and changes nothing", again_.state == "already" and again_.name == "moth-priest" and again_.text == "")
        mine_ = json.loads(open(cfg_, encoding="utf-8").read()); mine_["mcpServers"] = {"mo2": {"command": "powershell.exe", "args": ["-File", bridge_.upper()]}}
        open(cfg_, "w", encoding="utf-8").write(json.dumps(mine_)); old_ = CC_.plan(cfg_, bridge_)
        check("connect plan: an entry under another name that already starts this same bridge (letter case aside) counts as connected", old_.state == "already" and old_.name == "mo2")
        other_mo2_ = os.path.join(tmp, "Other MO2", "plugins", "mo2_mcp", "bridge.ps1"); os.makedirs(os.path.dirname(other_mo2_), exist_ok=True)
        open(other_mo2_, "w").write("# another MO2's bridge")
        mine_["mcpServers"] = {"moth-priest": {"command": "powershell.exe", "args": ["-File", other_mo2_]}}
        open(cfg_, "w", encoding="utf-8").write(json.dumps(mine_)); two_ = CC_.plan(cfg_, bridge_)
        check("connect plan: 'moth-priest' already used by another MO2's bridge that still exists: the new entry gets a name of its own, and the other is left alone",
              two_.state == "add" and two_.name == "moth-priest-2" and json.loads(two_.text)["mcpServers"]["moth-priest"]["args"][-1] == other_mo2_ and two_.stale == [])
        gone_ = "C:\\Modding\\Deleted MO2\\plugins\\mo2_mcp\\bridge.ps1"
        mine_["mcpServers"] = {"devbench-se": {"command": "x.exe", "args": ["--install", "y"]}, "moth-priest": {"command": "powershell.exe", "args": ["-File", gone_]},
                               "notes": {"command": "node", "args": ["C:\\gone\\bridge.ps1"]}}
        open(cfg_, "w", encoding="utf-8").write(json.dumps(mine_)); st_ = CC_.plan(cfg_, bridge_)
        check("connect plan: an old entry whose Moth Priest bridge file no longer exists (a deleted or moved MO2) is listed and removed in the same change, and its name is free again",
              st_.state == "add" and st_.name == "moth-priest" and st_.stale == [("moth-priest", gone_)]
              and list(json.loads(st_.text)["mcpServers"]) == ["devbench-se", "notes", "moth-priest"]
              and json.loads(st_.text)["mcpServers"]["moth-priest"]["args"][-1] == bridge_)
        check("connect plan: only entries that start a Moth Priest bridge (…\\mo2_mcp\\bridge.ps1) count as old; other servers are never touched",
              json.loads(st_.text)["mcpServers"]["devbench-se"] == mine_["mcpServers"]["devbench-se"] and json.loads(st_.text)["mcpServers"]["notes"] == mine_["mcpServers"]["notes"])
        mine_["mcpServers"] = {"mo2": {"command": "powershell.exe", "args": ["-File", bridge_]}, "moth-priest": {"command": "powershell.exe", "args": ["-File", gone_]}}
        open(cfg_, "w", encoding="utf-8").write(json.dumps(mine_)); td_ = CC_.plan(cfg_, bridge_)
        check("connect plan: already connected, but an old entry points to a bridge that is gone: the plan is to tidy, removing only that entry",
              td_.state == "tidy" and td_.name == "mo2" and td_.stale == [("moth-priest", gone_)] and list(json.loads(td_.text)["mcpServers"]) == ["mo2"])
        tbk_ = CC_.write(td_)
        check("connect write: a tidy is written like an add, with a backup first", os.path.isfile(tbk_) and list(json.load(open(cfg_, encoding="utf-8"))["mcpServers"]) == ["mo2"]
              and CC_.plan(cfg_, bridge_).state == "already")
        broken_ = '{\n  "mcpServers": {\n    "a": {}\n  },\n}\n'
        open(cfg_, "w", encoding="utf-8").write(broken_); bad_ = CC_.plan(cfg_, bridge_)
        check("connect plan: a file that is already broken is never changed: it says so, with the line, and that the app may have stopped reading it",
              bad_.state == "broken" and re.search(r"at line [45], column \d+", bad_.problem) is not None and "ignoring it" in bad_.problem and open(cfg_, encoding="utf-8").read() == broken_)
        for odd_ in ('{"mcpServers": []}', '[1, 2]'):
            open(cfg_, "w", encoding="utf-8").write(odd_)
            check(f"connect plan: an unexpected shape ({odd_}) is refused, nothing written", CC_.plan(cfg_, bridge_).state == "broken" and open(cfg_, encoding="utf-8").read() == odd_)
        os.remove(cfg_); os.remove(os.path.join(normal_, "claude_desktop_config.json"))
        new_ = CC_.plan(os.path.join(normal_, "claude_desktop_config.json"), bridge_); nb_ = CC_.write(new_)
        check("connect: no settings file yet: a new one is made with only this entry, and there is nothing to back up",
              new_.state == "add" and nb_ == "" and json.load(open(os.path.join(normal_, "claude_desktop_config.json"))) == {"mcpServers": {"moth-priest": {"command": "powershell.exe", "args": ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", bridge_]}}})
        bom_ = os.path.join(normal_, "claude_desktop_config.json"); open(bom_, "wb").write(b"\xef\xbb\xbf" + json.dumps(other_).encode("utf-8"))
        check("connect plan: a file saved with a BOM (Notepad does that) is read all the same", CC_.plan(bom_, bridge_).state == "add")
        # the button in the panel
        asked_c_ = []; env0_ = dict(os.environ); os.environ.update(env_)
        try:
            open(bom_, "w", encoding="utf-8").write(json.dumps(other_))
            def connect_(answer_):
                p_ = plug._panel or (plug.show_panel(), plug._panel)[1]
                p_._ask = lambda q_: (asked_c_.append(q_), answer_)[1]
                p_.connect_button.click(); return p_.connect_state.text()
            said_no_ = plug._invoker.invoke(lambda: connect_("no"), 20); after_no_ = open(bom_, encoding="utf-8").read()
            said_yes_ = plug._invoker.invoke(lambda: connect_("yes"), 20); after_yes_ = json.load(open(bom_, encoding="utf-8"))
            said_again_ = plug._invoker.invoke(lambda: connect_("yes"), 20)
            plug._invoker.invoke(lambda: plug._panel.close(), 10)
        finally:
            os.environ.clear(); os.environ.update(env0_)
        check("the panel's 'Connect the Claude app for me': it asks first in MO2 (with the file, the entry and the backup); a No changes nothing",
              asked_c_ and asked_c_[0].headline == "Add Moth Priest to the Claude app?" and any(n_ == "Settings file" and bom_ in v_ for n_, v_ in asked_c_[0].rows)
              and any(n_ == "Backup" for n_, _ in asked_c_[0].rows) and "Nothing was changed" in said_no_ and after_no_ == json.dumps(other_))
        check("the panel's button: a Yes adds the entry and tells the user to quit and restart the Claude app; a second click says it is already connected, without asking again",
              "moth-priest" in after_yes_["mcpServers"] and "quit the Claude app" in said_yes_ and "already connected" in said_again_ and len(asked_c_) == 2)
        asked_t_ = []; os.environ.update(env_)
        try:
            plug_bridge_ = plug._invoker.invoke(lambda: (plug.show_panel(), plug._panel._bridge)[1], 20)
            stale_cfg_ = dict(other_); stale_cfg_["mcpServers"] = {"mo2": {"command": "powershell.exe", "args": ["-File", plug_bridge_]},
                                                                 "moth-priest": {"command": "powershell.exe", "args": ["-File", gone_]}}
            open(bom_, "w", encoding="utf-8").write(json.dumps(stale_cfg_))
            def tidy_(answer_):
                p_ = plug._panel or (plug.show_panel(), plug._panel)[1]
                p_._ask = lambda q_: (asked_t_.append(q_), answer_)[1]
                p_.connect_button.click(); return p_.connect_state.text()
            tidy_no_ = plug._invoker.invoke(lambda: tidy_("no"), 20); kept_t_ = json.load(open(bom_, encoding="utf-8"))
            tidy_yes_ = plug._invoker.invoke(lambda: tidy_("yes"), 20); after_t_ = json.load(open(bom_, encoding="utf-8"))
            plug._invoker.invoke(lambda: plug._panel.close(), 10)
        finally:
            os.environ.clear(); os.environ.update(env0_)
        check("the panel's button when already connected but an old entry's bridge is gone: it asks to remove that entry (naming it and its path); No keeps it, Yes removes only it",
              asked_t_ and asked_t_[0].headline == "Remove old Moth Priest entries from the Claude app?" and any(gone_ in v_ for _, v_ in asked_t_[0].rows)
              and "moth-priest" in kept_t_["mcpServers"] and "Nothing was changed" in tidy_no_
              and list(after_t_["mcpServers"]) == ["mo2"] and "quit the Claude app" in tidy_yes_)
        # -- the launch check: before the game or a LOD tool starts from MO2 --
        from mo2_mcp import launchcheck as LC_, launchui as LU_
        from mo2_mcp.mothreport import Item as LI_
        check("launch check: knows the game and the LOD tools by their program file, and leaves every other program alone",
              [LC_.program_kind(p_) for p_ in ("H:\\Steam\\Skyrim Special Edition\\skse64_loader.exe", "C:/Game/SkyrimSE.exe",
                                               "H:/Tools/DynDOLOD/TexGenx64.exe", "H:/Tools/DynDOLOD/DynDOLODx64.exe",
                                               "H:/Tools/SSEEdit/SSEEdit.exe", "H:/Tools/LOOT/LOOT.exe", "")]
              == ["game", "game", "texgen", "dyndolod", None, None, None])
        check("launch check: before the game only what stops a good start counts (red), not what is only worth a look",
              [i_.text for i_ in LC_.game_findings([LI_("amber", "a"), LI_("red", "b"), LI_("green", "c")])] == ["b"])
        tf_ = LC_.texgen_findings([("TexGen Output", "texgen", True), ("Old TexGen", "texgen", False), ("DynDOLOD Output", "dyndolod", True)])
        check("launch check: before TexGen, an earlier TexGen output that is still on is named (TexGen would find its own old textures)",
              len(tf_) == 1 and tf_[0].level == "amber" and tf_[0].text.startswith("TexGen Output (an earlier TexGen output) is on"))
        df_ = LC_.dyndolod_findings({"outputs": [{"mod": "TexGen Output", "made_by": "TexGen", "verdict": "out of date: rerun TexGen",
                                                  "reasons": ["2 enabled mod(s) have relevant files newer than the output"]},
                                                 {"mod": "DynDOLOD Output", "made_by": "DynDOLOD", "verdict": "out of date: rerun DynDOLOD"},
                                                 {"mod": "T2", "made_by": "TexGen", "verdict": "up to date"},
                                                 {"mod": "Old TexGen", "made_by": "TexGen", "mod_enabled": False, "verdict": "out of date: rerun TexGen",
                                                  "reasons": ["old"]}],
                                     "lod_setup": [{"problem": "two LOD systems are on", "fix": "switch one off"}]})
        check("launch check: before DynDOLOD, an out-of-date TexGen output (with its reasons) and LOD outputs that don't fit together; DynDOLOD's own old output and a switched-off TexGen output don't count",
              [i_.text for i_ in df_] == ["TexGen Output is out of date (2 enabled mod(s) have relevant files newer than the output). DynDOLOD would build "
                                          "LOD from old TexGen textures: run TexGen first.", "LOD: two LOD systems are on. switch one off"])
        # The waiting: the checks run off MO2's thread, MO2 stays usable, and the program is never kept back by the check itself.
        ran_ = plug._invoker.invoke(lambda: LU_.run_checks(None, "game", lambda: plug._invoker.invoke(lambda: [LI_("red", "x")])), 20)
        check("launch check: the checks may ask MO2 for its lists while the start waits (no lock-up), and their findings come back",
              [i_.text for i_ in ran_] == ["x"])
        def boom_(): raise RuntimeError("broken")
        t0_ = time.monotonic()
        slow_ = plug._invoker.invoke(lambda: LU_.run_checks(None, "game", lambda: (time.sleep(3), [LI_("red", "late")])[1], budget=0.5), 20)
        slow_t_ = time.monotonic() - t0_
        broke_ = plug._invoker.invoke(lambda: LU_.run_checks(None, "game", boom_), 20)
        check("launch check: a check that fails, or takes longer than its time, lets the program start (nothing found, no question)",
              slow_ is None and slow_t_ < 2.5 and broke_ is None)
        def skip_():
            QTimer.singleShot(700, lambda: [w_.cancel() for w_ in QApplication.topLevelWidgets() if w_.objectName() == "mothLaunchWait" and w_.isVisible()])
            seen_ = []
            QTimer.singleShot(600, lambda: seen_.extend((w_.labelText(), w_.windowModality() == Qt.WindowModality.ApplicationModal, plug._waits()[0])
                                                        for w_ in QApplication.topLevelWidgets() if w_.objectName() == "mothLaunchWait" and w_.isVisible()))
            return LU_.run_checks(None, "dyndolod", lambda: (time.sleep(3), [LI_("red", "late")])[1]), seen_
        sk_, seen_w_ = plug._invoker.invoke(skip_, 20)
        check("launch check: a check that takes a moment shows a small window saying what it waits for (MO2 can't be used meanwhile; the status light doesn't call it a question), and Skip lets the program start at once",
              sk_ is None and seen_w_ and "before DynDOLOD starts" in seen_w_[0][0] and seen_w_[0][1] is True and seen_w_[0][2] == "")
        # The hook in MO2: onAboutToRun.
        check("launch check: the plugin asks MO2 to tell it before each program starts", plug._about_to_run in org.about_to_run)
        found_ = {"items": [LI_("red", "Skyrim.esm is missing")], "calls": []}
        real_lf_ = plug._tools.launch_findings
        plug._tools.launch_findings = lambda kind_: (found_["calls"].append(kind_), found_["items"])[1]
        try:
            def run_(path_, answer_):
                asked_q.clear(); answer_q["next"] = answer_
                return plug._invoker.invoke(lambda: plug._about_to_run(path_, None, ""), 20), list(asked_q)
            game_ = "H:/Steam/Skyrim Special Edition/skse64_loader.exe"
            other_, q_other_ = run_("H:/Tools/LOOT/LOOT.exe", "no")
            no_, q_no_ = run_(game_, "no")
            yes_, q_yes_ = run_(game_, "yes")
            check("launch check: another program starts without a check; the game with a problem asks 'Start the game anyway?' (naming the problem), and No stops it, Yes starts it",
                  other_ is True and not q_other_ and no_ is False and yes_ is True and q_no_ and q_no_[0][0] == "Moth Priest – before it starts"
                  and "Start the game anyway?" in q_no_[0][1] and "Skyrim.esm is missing" in q_no_[0][1] and found_["calls"] == ["game", "game"])
            found_["items"] = []
            clean_, q_clean_ = run_(game_, "no")
            check("launch check: nothing found, nothing asked, and the game starts", clean_ is True and not q_clean_)
            found_["items"] = [LI_("amber", "TexGen Output is on")]
            org.ask_launch = False
            off_, q_off_ = run_("H:/Tools/DynDOLOD/TexGenx64.exe", "no"); calls_off_ = list(found_["calls"])
            org.ask_launch = True
            check("launch check: switched off in the settings (launch_check), nothing is checked or asked",
                  off_ is True and not q_off_ and calls_off_ == ["game", "game", "game"])
            again_, q_again_ = run_("H:/Tools/DynDOLOD/TexGenx64.exe", "again")
            then_, q_then_ = run_("H:/Tools/DynDOLOD/TexGenx64.exe", "no")
            game_still_, q_game_still_ = run_(game_, "no")
            check("launch check: 'don't check again' (ticked with Yes) starts it and skips that program's check until MO2 restarts, but not the others'",
                  again_ is True and q_again_ and q_again_[0][2] == "Don't check before TexGen again until MO2 restarts"
                  and then_ is True and not q_then_ and game_still_ is False and q_game_still_)
            def slow_lf_(kind_): time.sleep(1.5); return []
            plug._tools.launch_findings = slow_lf_
            second_ = []
            def twice_():
                QTimer.singleShot(200, lambda: second_.append(plug._about_to_run(game_, None, "")))
                return plug._about_to_run(game_, None, "")
            first_run_ = plug._invoker.invoke(twice_, 20)
            check("launch check: a second start while a check runs is held back (nothing starts twice); the first one goes on",
                  second_ == [False] and first_run_ is True and not plug._launch_running)
            plug._tools.launch_findings = lambda kind_: boom_()
            err_, q_err_ = run_(game_, "no")
            check("launch check: any error in the check lets the program start", err_ is True and not q_err_)
            plug._tools.launch_findings = lambda kind_: (found_["calls"].append(kind_), [LI_("red", "x")])[1]
            found_["calls"].clear(); asked_q.clear(); answer_q["next"] = "yes"
            org.launch_binary = game_
            try:
                e_ai_, t_ai_ = call("run_executable", {"executable": "SSEEdit"})
            finally:
                org.launch_binary = None
            check("launch check: a program the AI starts (it was asked about already) is not checked again",
                  not e_ai_ and found_["calls"] == [] and len(asked_q) == 1 and not plug._tools.starting_from_ai)
        finally:
            plug._tools.launch_findings = real_lf_
        # The real checks, on the test build.
        opened0_ = problems_seen["opened"]; asked_q.clear(); answer_q["next"] = "yes"
        real_run_ = plug._invoker.invoke(lambda: plug._about_to_run("H:/Steam/Skyrim Special Edition/skse64_loader.exe", None, ""), 60)
        check("launch check: the real check before the game lets it start on a yes and never opens MO2's notifications window (only what can stop a start is looked at)",
              real_run_ is True and problems_seen["opened"] == opened0_)
        g_ = real_lf_("game"); tx_ = real_lf_("texgen"); dd_ = real_lf_("dyndolod")
        check("launch check: on a build, before the game only red items come back, before TexGen the TexGen output that is on, and before DynDOLOD a list",
              all(i_.level == "red" for i_ in g_) and any(i_.text.startswith("TexGen Output (an earlier TexGen output) is on") for i_ in tx_)
              and isinstance(dd_, list))
        # -- the release zip (tools/build_release.py) --
        import hashlib as rh_, importlib.util as iu_, subprocess as sp_, zipfile as zf_
        repo_ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec_ = iu_.spec_from_file_location("build_release", os.path.join(repo_, "tools", "build_release.py"))
        br_ = iu_.module_from_spec(spec_); spec_.loader.exec_module(br_)
        out_ = os.path.join(tmp, "dist"); zp_ = br_.build(out_)
        names_ = zf_.ZipFile(zp_).namelist()
        tracked_ = sp_.run(["git", "ls-files", "-z", "mo2_mcp"], cwd=repo_, capture_output=True, text=True).stdout.split("\0")
        tracked_ = [t_ for t_ in tracked_ if t_]  # -z: names with spaces (the theme) stay whole
        check("release zip: named after the plugin and its version, and everything in it lies in one folder mo2_mcp (to unpack into MO2's plugins folder)",
              os.path.basename(zp_) == f"Moth-Priest-{P.VERSION}.zip" and names_ and all(n_.startswith("mo2_mcp/") for n_ in names_))
        check("release zip: every file of the plugin is in it (the Python files, the bridge, the xEdit script, the crash patterns), plus the licence and a short how-to-install",
              (not tracked_ or set(tracked_) <= set(names_)) and {"mo2_mcp/__init__.py", "mo2_mcp/plugin.py", "mo2_mcp/bridge.ps1", "mo2_mcp/apply_patch_plan.pas",
              "mo2_mcp/crash_patterns.json", "mo2_mcp/LICENSE.txt", "mo2_mcp/INSTALL.txt"} <= set(names_))
        junk_ = os.path.join(tmp, "plugsrc"); shutil.copytree(os.path.join(repo_, "mo2_mcp"), junk_, ignore=shutil.ignore_patterns("__pycache__"))
        os.makedirs(os.path.join(junk_, "__pycache__"))
        for jn_ in ("connection.json", "connection.secret.json", "tools.json", "kept.local.json", "plugin.tmp", "notes.pyc", os.path.join("__pycache__", "plugin.cpython-312.pyc")):
            open(os.path.join(junk_, jn_), "w").write('{"token":"secret"}')
        zj_ = br_.build(os.path.join(tmp, "dist2"), source=junk_); nj_ = zf_.ZipFile(zj_).namelist()
        check("release zip: files the plugin writes on a PC (connection files with the token, the tool list) and Python's cache never get in, even when they lie in the folder",
              not any(("connection" in n_ and n_.endswith(".json")) or n_.endswith(("tools.json", "kept.local.json", ".tmp", ".pyc")) or "__pycache__" in n_ for n_ in nj_)
              and sorted(nj_) == sorted(names_))
        sha_ = lambda f_: rh_.sha256(open(f_, "rb").read()).hexdigest()
        check("release zip: building twice gives the same file, byte for byte (so anyone can check a download against the source)", sha_(zp_) == sha_(zj_))
        inst_ = zf_.ZipFile(zp_).read("mo2_mcp/INSTALL.txt").decode("utf-8")
        check("release zip: the how-to-install names the version, the plugins folder and the bridge, and has no line endings Notepad can't show",
              P.VERSION in inst_ and "plugins" in inst_ and "bridge.ps1" in inst_ and "\r\n" in inst_ and "\n" not in inst_.replace("\r\n", ""))
        def tag_(t_):
            try: br_.check_tag(t_); return "ok"
            except SystemExit as ex_: return str(ex_)
        check("release zip: a release tag must be v + the plugin's version, or nothing is built",
              tag_("v" + P.VERSION) == "ok" and "does not match" in tag_("v9.9.9") and "does not match" in tag_(P.VERSION) and "does not match" in tag_(""))
        check("release zip: the version being released has its section in the changelog", br_.changelog_has(P.VERSION) and not br_.changelog_has("9.9.9"))
        check("every MO2 call from the plugin ran on MO2's GUI thread" + (f" (off it: {dict(OFF_THREAD)})" if OFF_THREAD else ""),
              not OFF_THREAD)
    except Exception as ex:
        import traceback; traceback.print_exc(); failures.append(repr(ex))
    finally:
        QTimer.singleShot(0, app.quit)

threading.Thread(target=client, daemon=True).start()
app.exec()
plug.stop()
print("FAILURES:", failures); sys.exit(1 if failures else 0)
