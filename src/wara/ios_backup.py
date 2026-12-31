"""``wara update-ios``: import the newest local iPhone backup in one step.

Finds the backup made by Apple Devices / iTunes / Finder, lets Whatsapp-Chat-Exporter convert it
in a temporary folder and imports the result. The temporary folder is always deleted: it contains
all chats and media unencrypted, and WCE silently reuses old chats if it finds an earlier export.
"""

from __future__ import annotations

import importlib.util
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ENCRYPTED_PACKAGE = ("git+https://github.com/KnugiHK/iphone_backup_decrypt"
                     "@190d61c849045aded1863aa4bd1466e4d265f53d")


class BackupError(Exception):
    """Something the user can fix; the message says how."""


@dataclass
class Backup:
    path: Path
    device: str
    date: datetime  # local time
    encrypted: bool
    finished: bool


def backup_roots() -> list[Path]:
    home = Path.home()
    roots = [home / "Apple/MobileSync/Backup",                           # Windows: Apple Devices
             home / "Library/Application Support/MobileSync/Backup"]     # macOS
    if os.environ.get("APPDATA"):
        roots.append(Path(os.environ["APPDATA"]) / "Apple Computer/MobileSync/Backup")  # Windows: iTunes
    return roots


def _plist(path: Path) -> dict:
    with open(path, "rb") as f:
        return plistlib.load(f)


def read_backup(path: Path) -> Backup:
    info, manifest = _plist(path / "Info.plist"), _plist(path / "Manifest.plist")
    status = _plist(path / "Status.plist") if (path / "Status.plist").exists() else {}
    date = info.get("Last Backup Date") or manifest["Date"]
    return Backup(path=path, device=info.get("Device Name") or path.name,
                  date=date.replace(tzinfo=timezone.utc).astimezone(),
                  encrypted=bool(manifest.get("IsEncrypted")),
                  finished=status.get("SnapshotState", "finished") == "finished")


def find_newest(roots: list[Path] | None = None) -> Backup:
    found = []
    for root in backup_roots() if roots is None else roots:
        try:
            folders = list(root.iterdir()) if root.is_dir() else []
        except PermissionError:
            raise BackupError(f"No permission to read {root}. On macOS, give your terminal Full Disk Access.")
        found += [read_backup(p) for p in folders if (p / "Manifest.db").exists() and (p / "Info.plist").exists()]
    if not found:
        raise BackupError("No local iPhone backup found. Create one with Apple Devices, iTunes or Finder first.")
    return max(found, key=lambda b: b.date)


def _remove(folder: Path) -> None:
    # WhatsApp has file names beyond the classic Windows path limit
    target = "\\\\?\\" + str(folder.resolve()) if os.name == "nt" else str(folder)
    shutil.rmtree(target, ignore_errors=True)
    if folder.exists():
        print(f"WARNING: could not delete {folder}. It contains unencrypted chats - please delete it yourself.")


def convert(backup: Backup, work: Path) -> Path:
    """Run WCE on the backup inside ``work``; it asks for the password itself. Returns result.json."""
    if not importlib.util.find_spec("Whatsapp_Chat_Exporter"):
        raise BackupError('Whatsapp-Chat-Exporter is missing. Install it with: pip install -e ".[export]"')
    if backup.encrypted and not importlib.util.find_spec("iphone_backup_decrypt"):
        raise BackupError(f'This backup is encrypted. Install once: pip install "{ENCRYPTED_PACKAGE}"')
    if not backup.finished:
        raise BackupError("The newest backup is not complete. Let it finish or create it again.")
    done = subprocess.run([sys.executable, "-m", "Whatsapp_Chat_Exporter", "-i", "-b", str(backup.path.resolve()),
                           "-o", ".", "-j", "result.json", "--no-html", "--no-banner"],
                          cwd=work, env={**os.environ, "PYTHONUTF8": "1"})
    result = work / "result.json"
    if done.returncode or not result.exists():
        raise BackupError("Converting the backup failed, see the message above. Nothing was imported.")
    return result


def update(db_path: str | Path, backup_path: str | Path | None = None) -> tuple[int, int]:
    from .importers import wce_json
    from .store import Store

    backup = read_backup(Path(backup_path)) if backup_path else find_newest()
    print(f"Backup: {backup.device}, {backup.date:%d.%m.%Y %H:%M}, {'encrypted' if backup.encrypted else 'not encrypted'}",
          flush=True)
    parent = Path(db_path).resolve().parent
    parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="ios-update-", dir=parent))
    try:
        result = convert(backup, work)
        print("Importing ...")
        store = Store(db_path)
        try:
            # fixed source name: WCE's own value could change and "ios" is what earlier imports used
            return store.add_messages(wce_json.read(result, source="ios"))
        finally:
            store.close()
    finally:
        _remove(work)
