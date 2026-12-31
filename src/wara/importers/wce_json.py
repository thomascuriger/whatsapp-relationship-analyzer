"""Importer for the JSON output of Whatsapp-Chat-Exporter (``wtsexporter ... -j result.json``).

Structure (as of WCE 0.12.x; parsing is deliberately tolerant)::

    {
      "41791234567@s.whatsapp.net": {
        "name": "Anna Muster", "type": "android", ...,
        "messages": {
          "123": {"from_me": false, "timestamp": 1700000000.0, "data": "Hallo",
                  "media": false, "mime": null, "meta": false, "sticker": false,
                  "caption": null, "sender": null, ...},
          ...
        }
      },
      "120363000000000000@g.us": {... group, "sender" holds the member's name or number ...}
    }

``--json-per-chat`` output (one file per chat) is also accepted: a directory of JSON files,
each either in the format above or a single chat object (chat key = file stem).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

from ..store import ME, RawMessage, br_to_newline


def _kind(msg: dict) -> str:
    if msg.get("sticker"):
        return "sticker"
    mime = (msg.get("mime") or "").lower()
    if msg.get("media") or mime:
        for prefix, kind in (("image/", "image"), ("video/", "video"), ("audio/", "audio")):
            if mime.startswith(prefix):
                return kind
        return "document" if mime else "media"
    return "text"


def _ts(value) -> int | None:
    try:
        t = float(value)
    except (TypeError, ValueError):
        return None
    if t > 1e11:  # milliseconds
        t /= 1000
    return int(t)


def _is_chat(obj) -> bool:
    return isinstance(obj, dict) and isinstance(obj.get("messages"), (dict, list))


def _iter_chats(data, stem: str):
    if _is_chat(data):
        yield stem, data
    elif isinstance(data, dict):
        for key, chat in data.items():
            if _is_chat(chat):
                yield key, chat


def read(path: str | Path, source: str | None = None) -> Iterator[RawMessage]:
    path = Path(path)
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        # direct chats first: they link names to phone numbers, which group senders are resolved with
        for chat_key, chat in sorted(_iter_chats(data, f.stem), key=lambda c: c[0].endswith("@g.us")):
            is_group = chat_key.endswith("@g.us")
            if chat_key.endswith("@broadcast") or chat_key.startswith("status"):
                continue  # status updates / broadcast lists are not conversations
            src = source or chat.get("type") or "wce"
            msgs = chat["messages"]
            items = msgs.values() if isinstance(msgs, dict) else msgs
            for m in items:
                if not isinstance(m, dict) or m.get("meta"):
                    continue  # system messages (joined, changed number, ...)
                ts = _ts(m.get("timestamp"))
                if ts is None:
                    continue
                kind = _kind(m)
                text = m.get("data") if kind == "text" else (m.get("caption") or None)
                if kind == "text" and not text:
                    continue
                if m.get("from_me"):
                    sender, sender_name = ME, None
                elif is_group:
                    sender = m.get("sender") or "unknown"
                    sender_name = None
                else:
                    sender, sender_name = chat_key, chat.get("name")
                yield RawMessage(
                    chat_key=chat_key,
                    chat_name=chat.get("name"),
                    is_group=is_group,
                    sender=str(sender),
                    sender_name=sender_name,
                    ts=ts,
                    kind=kind,
                    text=br_to_newline(text) if isinstance(text, str) else None,
                    source=src,
                    ext_id=str(m["key_id"]) if m.get("key_id") else None,
                )
