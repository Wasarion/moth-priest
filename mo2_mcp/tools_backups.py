"""Snapshots and backups: remember the build's state and say what changed since, back up the profile's lists before
a change, and share the load order on Load Order Library.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any

import mobase

from . import backups, keep, lol, snapshots, vfs
from .mcp import Ask, ToolError, shown
from .tools_base import BACKUP_FOLDER, PLUGIN_NAME, _flag, _plugin_flags, log
from .tools_checks import ChecksTools

MAX_BACKUPS_LISTED = 50


class BackupTools(ChecksTools):
    """Snapshots, profile backups and sharing. It builds on ChecksTools because a snapshot remembers which tool
    outputs were out of date (check_outputs)."""

    def _snapshot_now(self, name: str) -> tuple[dict[str, Any], str]:
        """A snapshot of the build as it is now, and the profile's snapshot folder."""
        def collect() -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, str]:
            ml, pl = self.org.modList(), self.org.pluginList()
            mods = []
            for n in ml.allModsByProfilePriority():
                mod = ml.getMod(n)
                if mod is None or mod.isOverwrite() or mod.isBackup():
                    continue
                mods.append({"name": n, "enabled": _flag(ml.state(n), mobase.ModState.ACTIVE),
                             "version": mod.version().displayString(), "nexus_id": mod.nexusId(),
                             "separator": mod.isSeparator()})
            plugins = []
            for p in sorted(pl.pluginNames(), key=pl.priority):
                path = self.org.resolvePath(p)
                try:
                    st = os.stat(path) if path else None
                except OSError:
                    st = None
                plugins.append({"name": p, "enabled": pl.state(p) == mobase.PluginState.ACTIVE,
                                "flags": "".join(_plugin_flags(pl, p)), "size": st.st_size if st else -1,
                                "mtime": int(st.st_mtime) if st else 0})
            return mods, plugins, self.org.profileName(), self.org.profilePath()

        mods, plugins, profile, profile_dir = self.invoke(collect, 60)
        index = vfs.build(self.invoke(self._vfs_input, 60))
        created = time.strftime("%Y-%m-%d %H:%M:%S")
        return snapshots.make(name, profile, mods, plugins, index, created), os.path.join(profile_dir, "mo2mcp_snapshots")

    def _backup_places(self) -> tuple[str, str, str]:
        """(profile folder, folder of the game INIs, profile name), read on MO2's thread."""
        def where() -> tuple[str, str, str]:
            pdir = self.org.profilePath()
            local = self.org.profile().localSettingsEnabled()
            idir = pdir if local else self.org.managedGame().documentsDirectory().absolutePath()
            return pdir, idir, self.org.profileName()
        return self.invoke(where, 30)

    def backup_now(self, tool: str) -> str:
        """Back up the profile's lists and INIs before `tool` changes anything. Returns the backup's name."""
        pdir, idir, pname = self._backup_places()
        root = os.path.join(pdir, BACKUP_FOLDER)
        try:
            name, created = backups.make(root, backups.sources(pdir, idir), tool, pname, time.time())
        except OSError as e:
            raise ToolError(f"Could not back up the profile before {tool}, so nothing was changed: {e}") from e
        if created:
            log.info(f"Moth Priest: backed up profile {pname} before {tool} -> {name}")
        return name

    def backups(self, args: dict[str, Any]) -> Any:
        pdir, idir, pname = self._backup_places()
        root = os.path.join(pdir, BACKUP_FOLDER)
        note = ("Made automatically before a tool changes the mod list, plugins or INIs (unless nothing changed since the "
                "newest one). Each folder holds modlist.txt, plugins.txt, loadorder.txt, archives.txt and the game INIs as "
                "they were saved on disk, plus backup.json; it can be uploaded to Load Order Library as it is. To restore: "
                "close MO2, then copy the files back into the profile folder (INIs: into the profile when it uses local "
                "settings, otherwise into the game's Documents folder). Backups are never deleted by the plugin.")
        compare = args.get("compare")
        if compare:
            try:
                name = backups.find(root, str(compare))
            except ValueError as e:
                raise ToolError(str(e)) from e
            return {"profile": pname, "backup": name,
                    "changes": backups.compare(os.path.join(root, name), backups.sources(pdir, idir)), "note": note}
        items = backups.listing(root)
        out: dict[str, Any] = {"profile": pname, "folder": root, "count": len(items),
                               "bytes": sum(x["bytes"] for x in items), "backups": items[:MAX_BACKUPS_LISTED]}
        if len(items) > MAX_BACKUPS_LISTED:
            out["backups_more"] = len(items) - MAX_BACKUPS_LISTED
        out["note"] = note
        return out

    def share_load_order(self, args: dict[str, Any]) -> Any:
        """Upload a profile backup to Load Order Library (lol.py). The token is read from the user's own store
        (keep.py; from MO2's old setting if it is still there) and never leaves this function except as the
        request's Authorization header."""
        def facts() -> tuple[str, str, str]:
            token = keep.get("lol_token").strip() or str(self.org.pluginSetting(PLUGIN_NAME, "lol_token") or "").strip()
            return token, self.org.managedGame().gameName(), self.org.profileName()
        token, game, pname = self.invoke(facts, 30)
        if game != "Skyrim Special Edition":
            raise ToolError(f"share_load_order only knows Load Order Library's game number for Skyrim Special Edition, "
                            f"not {game}.")
        slug = str(args.get("update") or "").strip()
        if slug and not token:
            raise ToolError("Updating a list needs your Load Order Library token: the user can put it in MO2 under Tools > Moth Priest > Settings. "
                            "Without a token only new anonymous lists can be made.")
        expires = str(args.get("expires") or ("perm" if token else "24h"))
        if expires not in lol.EXPIRES:
            raise ToolError(f"expires must be one of {', '.join(lol.EXPIRES)}")
        if expires == "perm" and not token:
            raise ToolError("An anonymous list can't be deleted or changed later, so it can't be permanent. Use 3h, 24h, 3d "
                            "or 1w, or the user puts their Load Order Library token in MO2 under Tools > Moth Priest > Settings to own "
                            "the list.")
        # The list's name and description are checked as they will be sent, before any backup is made.
        user, computer = os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", "")
        list_name = str(args.get("name") or "").strip() or f"{pname} (mo2-mcp)"
        description = str(args.get("description") or "")
        hits = [f"{field}: {k}" for field, value in (("name", list_name), ("description", description))
                for k in lol.personal_kinds(value, user, computer)]
        if hits:
            raise ToolError("Not shared: the list's name or description would publish something personal. Nothing was "
                            "sent. " + "; ".join(hits))
        pdir, _, _ = self._backup_places()
        root = os.path.join(pdir, BACKUP_FOLDER)
        name = ""
        if args.get("backup"):
            try:
                name = backups.find(root, str(args["backup"]))
            except ValueError as e:
                raise ToolError(str(e)) from e
        # Everything that can be checked without the files is checked: now the user decides, in MO2, with the values
        # that will really be sent. Asked every time; the AI can't answer it.
        private = args.get("private", True) is not False
        kept = {"3h": "3 hours", "24h": "24 hours", "3d": "3 days", "1w": "1 week", "perm": "until you delete it"}[expires]
        rows = [("Profile", shown(pname)),
                ("List", shown(list_name) + (f"  (replaces your list '{shown(slug)}')" if slug else "")),
                ("Who can see it", "only people with the link (private)" if private else "everyone (public)"),
                ("Files", "the mod list, the plugin list and the load order"
                 + ("" if args.get("include_ini", True) is False else ", and the game's INI files")),
                ("Backup", shown(name) if name else "a new backup made now"),
                ("Kept", kept),
                ("As", "your Load Order Library account" if token else "anonymous (can't be deleted before it expires)")]
        if description:
            rows.append(("Description", shown(description, 300)))
        self.ask_user(Ask(f"{PLUGIN_NAME} – upload your load order?", "Upload your load order?",
                          "The AI asks to publish it on the website Load Order Library (loadorderlibrary.com).", rows))
        if not name:
            name = self.backup_now("share_load_order")
        files = lol.pick(os.path.join(root, name), args.get("include_ini", True) is not False)
        if not files:
            raise ToolError(f"Backup {name} holds none of {', '.join(lol.SHARED)}")
        hits = lol.personal_hits(files, user, computer)
        if hits:
            raise ToolError("Not shared: these lines would publish something personal. Nothing was sent. "
                            + "; ".join(hits[:20]) + (f" (and {len(hits) - 20} more)" if len(hits) > 20 else ""))
        private = args.get("private", True) is not False
        fields = [("name", list_name), ("game", str(lol.SKYRIM_SE)),
                  ("description", str(args.get("description") or f"Shared from MO2 with mo2-mcp, backup {name}.")),
                  ("private", "1" if private else "0"), ("expires", expires)]
        try:
            data = lol.send(fields, files, token=token, slug=slug)
        except lol.LolError as e:
            raise ToolError(str(e)) from None
        log.info(f"Moth Priest: shared backup {name} on Load Order Library as {data['slug']}"
                 f" ({'updated' if slug else 'created'}, {'anonymous' if not token else 'with token'})")
        out: dict[str, Any] = {"page": lol.SITE + data["slug"], "slug": data["slug"], "api": f"{lol.API}/lists/{data['slug']}",
                               "private": data.get("private", private), "expires": data.get("expires"),
                               "files_sent": [os.path.basename(f) for f in files], "backup": name,
                               "anonymous": not token, "created": not slug, "updated": bool(slug)}
        if not token:
            out["note"] = ("Anonymous list: it can't be changed or deleted, only expires. With a Load Order Library token in "
                           "MO2 under Tools > Moth Priest > Settings the user owns their lists.")
        return out

    def snapshot(self, args: dict[str, Any]) -> Any:
        name = str(args.get("name") or "").strip()
        if (not re.fullmatch(r"[A-Za-z0-9 _.&()'-]{1,60}", name) or ".." in name or not name.strip(". ")
                or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", name)):
            raise ToolError("Give 'name': letters, digits, spaces and _ . & ( ) ' - (e.g. 'Before grass').")
        t0 = time.time()
        if snapshots.find(os.path.join(self.invoke(self.org.profilePath, 30), "mo2mcp_snapshots"), name):
            raise ToolError(f"A snapshot named '{name}' already exists. Use another name (old ones are kept until you delete them).")
        snap, folder = self._snapshot_now(name)
        if args.get("note"):
            snap["note"] = str(args["note"])
        path = os.path.join(folder, snapshots.file_name(snap["created"], name))
        snapshots.write(path, snap)
        log.info(f"snapshot '{name}' written to {path}")
        return {"name": name, "file": path, "created": snap["created"], "mods": len(snap["mods"]),
                "plugins": len(snap["plugins"]), "files": len(snap["files"]),
                "size_kb": round(os.path.getsize(path) / 1024), "seconds": round(time.time() - t0, 1)}

    def diff_since(self, args: dict[str, Any]) -> Any:
        name = str(args.get("name") or "").strip()
        folder = os.path.join(self.invoke(self.org.profilePath, 30), "mo2mcp_snapshots")
        if not name:
            return {"snapshots": snapshots.listing(folder), "folder": folder}
        path = snapshots.find(folder, name)
        if path is None:
            names = ", ".join(r["name"] for r in snapshots.listing(folder)) or "none yet"
            raise ToolError(f"No snapshot named '{name}'. Snapshots: {names}.")
        try:
            old = snapshots.load(path)
        except ValueError as e:
            raise ToolError(str(e)) from e
        new, _ = self._snapshot_now("")
        out: dict[str, Any] = {"since": old["created"], "snapshot": old["name"]}
        if old.get("note"):
            out["snapshot_note"] = old["note"]
        out |= snapshots.diff(old, new, max(1, int(args.get("max_groups") or 30)),
                              max(0, int(args["examples"])) if args.get("examples") is not None else 3)
        out["outputs"] = [{k: row[k] for k in ("mod", "verdict", "reasons", "hints") if k in row}
                          for row in self.check_outputs({}).get("outputs", []) if row.get("verdict") != "up to date"]
        out["note"] = ("Mods and plugins 'moved' means their order changed relative to the others, not just the number. "
                       "A mod renamed in MO2 shows as removed + added, and its files as winner_changed. Files are grouped "
                       "by owner; content_changed means the same mod wins with another size or time. outputs: generated "
                       "outputs check_outputs finds out of date now. Reads only.")
        return out
