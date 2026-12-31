"""Normalized SQLite store that all importers write into and the analysis reads from.

Identity model
--------------
* The device owner is always ``sender_id = "me"``.
* Persons with a known phone number get their digits as id (``"41791234567"``).
* Persons only known by display name (TXT exports, some group senders) get
  ``"name:<Display Name>"``. On import, names are resolved against persons that
  are already known (case-insensitive), so importing the Whatsapp-Chat-Exporter
  JSON first and TXT exports afterwards merges them automatically.
* ``data/aliases.json`` can force merges/renames: ``{"aliases": {"name:Anna": "41791234567"},
  "names": {"41791234567": "Anna Muster"}}``.

Deduplication
-------------
Every message gets a ``dedupe`` key built from chat, sender, timestamp rounded to the
minute (TXT exports have no seconds), a text/media class and a hash of the text. The same
message imported from Android and iOS (or JSON and TXT) is therefore stored only once.

JSON exports also carry WhatsApp's own message id (``ext_id``), which is identical on every
phone. It takes precedence: exports of the same message can differ in text details and in how
group senders are identified (phone number on Android, display name on iOS).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from itertools import chain, groupby, islice
from pathlib import Path

ME = "me"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS chats(
  id TEXT PRIMARY KEY, name TEXT, is_group INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS persons(
  id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY,
  chat_id TEXT NOT NULL,
  sender_id TEXT NOT NULL,
  ts INTEGER NOT NULL,          -- unix seconds, UTC
  kind TEXT NOT NULL,           -- text|image|video|audio|sticker|document|media|other
  text TEXT,
  source TEXT,                  -- which import produced it (android/ios/txt/demo...)
  dedupe TEXT NOT NULL UNIQUE,
  ext_id TEXT);                 -- WhatsApp's message id, if the source has one
CREATE INDEX IF NOT EXISTS idx_msg_chat_ts ON messages(chat_id, ts);
CREATE INDEX IF NOT EXISTS idx_msg_sender ON messages(sender_id);
"""

PHONE_RE = re.compile(r"^\+?[\d\s\-()]{7,}$")


@dataclass
class RawMessage:
    """What an importer yields. ``sender`` is ME or a raw name/phone/jid string."""

    chat_key: str          # jid / phone / name of the chat as the source knows it
    chat_name: str | None
    is_group: bool
    sender: str            # ME, jid, phone or display name
    sender_name: str | None
    ts: int                # unix seconds UTC
    kind: str
    text: str | None
    source: str
    ext_id: str | None = None  # WhatsApp's message id (same on all devices)


def br_to_newline(text: str) -> str:
    """WCE writes line breaks as "<br>" (iOS) or " <br>" (Android)."""
    return re.sub(r" *<br>", "\n", text)


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def phone_digits(s: str) -> str | None:
    """'41791234567@s.whatsapp.net' / '+41 79 123 45 67' -> '41791234567'."""
    if not s:
        return None
    s = s.split("@", 1)[0] if "@" in s else s
    if not PHONE_RE.match(s.strip()):
        return None
    digits = re.sub(r"\D", "", s)
    if digits.startswith("00"):
        digits = digits[2:]
    return digits if len(digits) >= 7 else None


class Store:
    def __init__(self, path: str | Path, aliases_path: str | Path | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)
        if "ext_id" not in {r[1] for r in self.db.execute("PRAGMA table_info(messages)")}:
            # older database: rows get their id when an import matches them by dedupe key
            self.db.execute("ALTER TABLE messages ADD COLUMN ext_id TEXT")
        self.db.execute("DROP INDEX IF EXISTS idx_msg_ext")  # 1.0.x: (chat_id, ext_id)
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_msg_ext_id ON messages(ext_id)")
        if self.db.execute("PRAGMA user_version").fetchone()[0] < 1:
            self._migrate_line_breaks()
        self.aliases: dict[str, str] = {}
        self.name_overrides: dict[str, str] = {}
        ap = Path(aliases_path) if aliases_path else self.path.parent / "aliases.json"
        if ap.exists():
            cfg = json.loads(ap.read_text(encoding="utf-8"))
            self.aliases = cfg.get("aliases", {})
            self.name_overrides = cfg.get("names", {})
        self._name_index: dict[str, str] | None = None

    def _migrate_line_breaks(self) -> None:
        """Up to 1.0.0 "<br>" stayed in the text. The text is part of the dedupe key, which labels refer to."""
        has_labels = self.db.execute("SELECT 1 FROM sqlite_master WHERE name='labels'").fetchone()
        with self.db:  # all or nothing
            rows = self.db.execute("SELECT id, text, dedupe FROM messages WHERE text LIKE '%<br>%'").fetchall()
            for mid, text, old in rows:
                text = br_to_newline(text).strip()
                base, n = old.rsplit("#", 1)
                base, n = f"{base.rsplit('|', 1)[0]}|{text_hash(text)}", int(n)
                while self.db.execute("SELECT 1 FROM messages WHERE dedupe=?", (f"{base}#{n}",)).fetchone():
                    n += 1
                self.db.execute("UPDATE messages SET text=?, dedupe=? WHERE id=?", (text or None, f"{base}#{n}", mid))
                if has_labels:
                    self.db.execute("UPDATE labels SET dedupe=? WHERE dedupe=?", (f"{base}#{n}", old))
            self.db.execute("PRAGMA user_version=1")

    # ------------------------------------------------------------------ meta
    def get_meta(self, key: str, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_meta(self, key: str, value) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value)))
        self.db.commit()

    # -------------------------------------------------------------- persons
    def _names(self) -> dict[str, str]:
        if self._name_index is None:
            self._name_index = {}
            for pid, name in self.db.execute("SELECT id, name FROM persons"):
                if name and not pid.startswith("name:"):
                    self._name_index.setdefault(name.casefold(), pid)
        return self._name_index

    def resolve_person(self, raw: str, name: str | None = None) -> str:
        """Map a jid/phone/name to a canonical person id and upsert the person."""
        if raw == ME:
            return ME
        pid = phone_digits(raw)
        display = name
        if pid is None:
            display = display or raw
            pid = self._names().get(raw.casefold()) or f"name:{raw}"
        pid = self.aliases.get(pid, pid)
        display = self.name_overrides.get(pid) or display
        cur = self.db.execute("SELECT name FROM persons WHERE id=?", (pid,)).fetchone()
        if cur is None:
            self.db.execute("INSERT INTO persons VALUES(?,?)", (pid, display or pid))
        elif display and (not cur[0] or cur[0] == pid or phone_digits(cur[0])):
            # replace placeholder names (raw id / phone number) by a real one
            self.db.execute("UPDATE persons SET name=? WHERE id=?", (display, pid))
        if display and not pid.startswith("name:") and not phone_digits(display):
            self._names().setdefault(display.casefold(), pid)
        return pid

    # --------------------------------------------------------------- import
    def _known_as(self, head: list[RawMessage]) -> str | None:
        """Id of the direct chat that already holds these messages.

        WhatsApp moves chats from phone numbers to anonymous ids ("@lid"), so in a newer backup
        a known chat can have another key. Three messages, because broadcasts share ids.
        """
        if len(head) < 3 or head[0].is_group or not all(m.ext_id for m in head):
            return None
        chats = [{r[0] for r in self.db.execute(
            "SELECT chat_id FROM messages WHERE ext_id=? AND ts=? AND chat_id NOT LIKE 'group:%'",
            (m.ext_id, int(m.ts)))} for m in head]
        common = set.intersection(*chats)
        return common.pop() if len(common) == 1 else None

    def _with_known_chats(self, msgs, chat_cache: dict):
        for (key, is_group), chat in groupby(msgs, key=lambda m: (m.chat_key, m.is_group)):
            head = list(islice(chat, 3))
            if (known := self._known_as(head)) is not None:
                chat_cache.setdefault((key, is_group), known)
            yield from chain(head, chat)

    def add_messages(self, msgs) -> tuple[int, int]:
        """Insert RawMessages; returns (inserted, skipped_as_duplicate)."""
        inserted = skipped = 0
        occurrences: Counter[str] = Counter()
        chat_cache: dict[tuple[str, bool], str] = {}
        for m in self._with_known_chats(msgs, chat_cache):
            ck = (m.chat_key, m.is_group)
            chat_id = chat_cache.get(ck)
            if chat_id is None:
                if m.is_group:
                    chat_id = "group:" + (m.chat_key.split("@")[0] if "@" in m.chat_key else m.chat_key)
                    chat_id = self.aliases.get(chat_id, chat_id)
                    name = self.name_overrides.get(chat_id) or m.chat_name or chat_id
                else:
                    chat_id = self.resolve_person(m.chat_key, m.chat_name)
                    name = self.db.execute("SELECT name FROM persons WHERE id=?", (chat_id,)).fetchone()[0]
                self.db.execute(
                    "INSERT INTO chats VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name "
                    "WHERE chats.name IS NULL OR chats.name = chats.id",
                    (chat_id, name, int(m.is_group)),
                )
                chat_cache[ck] = chat_id
            # Same message from another phone or an earlier backup, even if it was edited or the sender
            # was renamed since. Checked before resolving the sender, so that duplicates don't create
            # persons without messages. Same source: also compare the time, a phone can reuse an id.
            if m.ext_id and self.db.execute(
                    "SELECT 1 FROM messages WHERE chat_id=? AND ext_id=? AND (source!=? OR ts=?)",
                    (chat_id, m.ext_id, m.source, int(m.ts))).fetchone():
                skipped += 1
                continue
            if m.sender == ME:
                sender_id = ME
            elif not m.is_group:
                sender_id = chat_id  # in a 1:1 chat the other side is the chat itself
            else:
                sender_id = self.resolve_person(m.sender, m.sender_name)
            text = (m.text or "").strip()
            cls = "t" if m.kind == "text" else "m"
            base = f"{chat_id}|{sender_id}|{m.ts // 60}|{cls}|{text_hash(text)}"
            while True:
                occurrences[base] += 1
                key = f"{base}#{occurrences[base]}"
                cur = self.db.execute(
                    "INSERT OR IGNORE INTO messages(chat_id,sender_id,ts,kind,text,source,dedupe,ext_id) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (chat_id, sender_id, int(m.ts), m.kind, text or None, m.source, key, m.ext_id),
                )
                if cur.rowcount:
                    inserted += 1
                    break
                known = self.db.execute("SELECT ext_id FROM messages WHERE dedupe=?", (key,)).fetchone()[0]
                if m.ext_id and known and known != m.ext_id:
                    continue  # same text in the same minute, but another message: next occurrence
                if m.ext_id:
                    self.db.execute("UPDATE messages SET ext_id=? WHERE dedupe=?", (m.ext_id, key))
                skipped += 1
                break
        self.db.commit()
        return inserted, skipped

    def stats(self) -> dict:
        q = lambda sql: self.db.execute(sql).fetchone()[0]  # noqa: E731
        return {
            "messages": q("SELECT COUNT(*) FROM messages"),
            "chats": q("SELECT COUNT(*) FROM chats"),
            "groups": q("SELECT COUNT(*) FROM chats WHERE is_group=1"),
            "persons": q("SELECT COUNT(*) FROM persons"),
        }

    def close(self) -> None:
        self.db.close()
