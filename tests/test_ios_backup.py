import json
import plistlib
import subprocess
from datetime import datetime

import pytest

from wara import ios_backup
from wara.store import RawMessage, Store


def _backup(root, name, day, state="finished"):
    p = root / name
    p.mkdir(parents=True)
    (p / "Manifest.db").touch()
    for file, data in (("Info.plist", {"Device Name": name, "Last Backup Date": datetime(2026, 1, day)}),
                       ("Manifest.plist", {"IsEncrypted": False}), ("Status.plist", {"SnapshotState": state})):
        (p / file).write_bytes(plistlib.dumps(data))
    return p


def _direct(chat, text, ext_id, ts):
    return RawMessage(chat_key=chat, chat_name="Anna", is_group=False, sender=chat, sender_name="Anna",
                      ts=ts, kind="text", text=text, source="ios", ext_id=ext_id)


@pytest.fixture
def fake_wce(monkeypatch):
    """Stands in for Whatsapp-Chat-Exporter; returns the folder it ran in."""
    calls = {"code": 0}

    def run(cmd, cwd, env):
        calls["cwd"] = cwd
        msg = {"from_me": True, "timestamp": 1700000000, "data": "Hoi", "key_id": "A1"}
        (cwd / "result.json").write_text(json.dumps(
            {"41791234567@s.whatsapp.net": {"name": "Anna", "type": "ios", "messages": {"1": msg}}}), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, calls["code"])

    monkeypatch.setattr(ios_backup.importlib.util, "find_spec", lambda name: True)
    monkeypatch.setattr(ios_backup.subprocess, "run", run)
    return calls


def test_newest_backup_is_found(tmp_path):
    _backup(tmp_path, "old", 1)
    _backup(tmp_path, "new", 5)
    (tmp_path / "not-a-backup").mkdir()
    assert ios_backup.find_newest([tmp_path, tmp_path / "missing"]).device == "new"
    with pytest.raises(ios_backup.BackupError):
        ios_backup.find_newest([tmp_path / "missing"])


def test_update_imports_and_cleans_up(tmp_path, fake_wce):
    backup, db = _backup(tmp_path / "b", "phone", 1), tmp_path / "data" / "wara.db"
    assert ios_backup.update(db, backup) == (1, 0)
    assert ios_backup.update(db, backup) == (0, 1)
    assert [p.name for p in db.parent.iterdir()] == ["wara.db"]


def test_failed_conversion_imports_nothing(tmp_path, fake_wce):
    fake_wce["code"] = 7
    db = tmp_path / "wara.db"
    with pytest.raises(ios_backup.BackupError):
        ios_backup.update(db, _backup(tmp_path / "b", "phone", 1))
    assert not db.exists() and not fake_wce["cwd"].exists()
    with pytest.raises(ios_backup.BackupError, match="not complete"):
        ios_backup.update(db, _backup(tmp_path / "b", "partial", 2, state="uploading"))


def test_newer_backup_with_edited_message_and_moved_chat(tmp_path):
    store = Store(tmp_path / "t.db")
    texts = ["eis", "zwei", "drü"]
    old = [_direct("41791234567@s.whatsapp.net", t, f"A{i}", 1700000000 + i * 100) for i, t in enumerate(texts)]
    assert store.add_messages(old) == (3, 0)
    # the chat now has an anonymous id, one message was edited, one is new
    texts = ["eis", "zwei (korrigiert)", "drü", "vier"]
    new = [_direct("123456789012345@lid", t, f"A{i}", 1700000000 + i * 100) for i, t in enumerate(texts)]
    assert store.add_messages(new) == (1, 3)
    assert store.db.execute("SELECT DISTINCT chat_id, sender_id FROM messages").fetchall() == [("41791234567",) * 2]
    assert store.stats()["persons"] == 1
