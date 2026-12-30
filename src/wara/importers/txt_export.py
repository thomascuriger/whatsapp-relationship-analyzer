"""Importer for WhatsApp's built-in "Export chat" text files (.txt or the iOS .zip).

Supported header formats (German and English locales, iOS and Android)::

    [30.12.25, 21:14:03] Anna: Hallo            iOS, de
    [12/30/25, 9:14:03 PM] Anna: Hi             iOS, en-US
    30.12.25, 21:14 - Anna: Hallo               Android, de
    12/30/25, 9:14 PM - Anna: Hi                Android, en-US
    2025-12-30, 21:14 - Anna: Hallo             ISO-ish

Lines without a header are continuations of the previous message. Lines with a header
but without "Name:" are system messages and skipped.

TXT exports contain local wall-clock times without seconds (Android) and without time
zone, so they are converted to UTC with the configured time zone. Who is "me" is not
encoded in the file: pass ``me_names``; otherwise the sender appearing in *all* given
files is assumed to be the owner.
"""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

from ..store import ME, RawMessage

INVISIBLE = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202c\u202f\ufeff"), None)
INVISIBLE[0x202F] = " "  # narrow no-break space before AM/PM on newer iOS

HEADER = re.compile(
    r"^\[?(?P<date>\d{1,4}[./\-]\d{1,2}[./\-]\d{1,4}),?\s+"
    r"(?P<time>\d{1,2}[:.]\d{2}(?:[:.]\d{2})?)(?:\s?(?P<ampm>[AaPp]\.?\s?[Mm]\.?))?"
    r"(?:\]\s*|\s+[-–]\s+)(?P<rest>.*)$"
)
SENDER = re.compile(r"^(?P<name>[^:]{1,80}?):\s(?P<text>.*)$", re.S)

MEDIA_PATTERNS = [
    (re.compile(r"(bild|image|photo|foto).*(weggelassen|omitted)|-PHOTO-|\.(jpe?g|png|webp|heic)\b", re.I), "image"),
    (re.compile(r"(video).*(weggelassen|omitted)|-VIDEO-|\.(mp4|mov)\b", re.I), "video"),
    (re.compile(r"(audio|sprachnachricht).*(weggelassen|omitted)|-AUDIO-|\.(opus|m4a|ogg)\b", re.I), "audio"),
    (re.compile(r"sticker.*(weggelassen|omitted)|-STICKER-", re.I), "sticker"),
    (re.compile(r"(dokument|document).*(weggelassen|omitted)|\.pdf\b", re.I), "document"),
    (re.compile(r"<(medien ausgeschlossen|media omitted)>|^<(anhang|attached):", re.I), "media"),
]
SYSTEM_HINTS = re.compile(
    r"^(Diese Nachricht wurde gelöscht|Du hast diese Nachricht gelöscht|This message was deleted|"
    r"You deleted this message|Nachrichten und Anrufe sind Ende-zu-Ende-verschlüsselt|"
    r"Messages and calls are end-to-end encrypted)",
    re.I,
)
CHAT_NAME = re.compile(r"WhatsApp[- ]Chat (?:mit|with|-)\s*(?P<name>.+?)(?:\s*\(\d+\))?$", re.I)


def _read_text(path: Path) -> list[tuple[str, str]]:
    """Returns [(chat_name_hint, text)] for a .txt, a .zip or a directory."""
    if path.is_dir():
        out = []
        for p in sorted(path.iterdir()):
            if p.suffix.lower() in (".txt", ".zip"):
                out += _read_text(p)
        return out
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".txt")]
            return [(path.stem, z.read(n).decode("utf-8", "replace")) for n in names]
    return [(path.stem, path.read_text(encoding="utf-8", errors="replace"))]


def _chat_name(hint: str) -> str:
    m = CHAT_NAME.search(hint.strip())
    return m.group("name").strip() if m else hint.strip()


def _date_order(dates: list[str]) -> str:
    """Decide between day-first and month-first for numeric dates."""
    firsts, seconds, sep = [], [], "."
    for d in dates[:2000]:
        parts = re.split(r"[./\-]", d)
        if len(parts[0]) == 4:
            return "ymd"
        sep = "/" if "/" in d else sep
        firsts.append(int(parts[0]))
        seconds.append(int(parts[1]))
    if firsts and max(firsts) > 12:
        return "dmy"
    if seconds and max(seconds) > 12:
        return "mdy"
    return "mdy" if sep == "/" else "dmy"


def _parse_dt(date: str, time: str, ampm: str | None, order: str) -> datetime:
    parts = [int(x) for x in re.split(r"[./\-]", date)]
    if order == "ymd":
        y, mo, d = parts
    elif order == "dmy":
        d, mo, y = parts
    else:
        mo, d, y = parts
    if y < 100:
        y += 2000
    t = [int(x) for x in re.split(r"[:.]", time)]
    h, mi, s = t[0], t[1], (t[2] if len(t) > 2 else 0)
    if ampm:
        pm = ampm.lower().startswith("p")
        h = (h % 12) + (12 if pm else 0)
    return datetime(y, mo, d, h, mi, s)


def _kind(text: str) -> tuple[str, str | None]:
    for rx, kind in MEDIA_PATTERNS:
        if rx.search(text) and len(text) < 160:
            return kind, None
    return "text", text


def parse(text: str) -> list[tuple[datetime, str | None, str]]:
    """Returns [(local_datetime, sender_or_None_for_system, text)]."""
    lines = text.translate(INVISIBLE).splitlines()
    heads = [HEADER.match(l) for l in lines]
    order = _date_order([m.group("date") for m in heads if m])
    out: list[list] = []
    for line, m in zip(lines, heads):
        if m:
            dt = _parse_dt(m.group("date"), m.group("time"), m.group("ampm"), order)
            sm = SENDER.match(m.group("rest"))
            if sm:
                out.append([dt, sm.group("name").strip(), sm.group("text")])
            else:
                out.append([dt, None, m.group("rest")])
        elif out:
            out[-1][2] += "\n" + line
    return [tuple(x) for x in out]


def read(paths, me_names: list[str] | None = None, tz: str = "Europe/Zurich",
         source: str = "txt") -> Iterator[RawMessage]:
    zone = ZoneInfo(tz)
    chats = []
    for p in paths if isinstance(paths, (list, tuple)) else [paths]:
        for hint, text in _read_text(Path(p)):
            chats.append((_chat_name(hint), parse(text)))

    me = {n.casefold() for n in (me_names or [])}
    if not me:
        senders_per_chat = [{s for _, s, _ in c if s} for _, c in chats]
        common = set.intersection(*senders_per_chat) if len(senders_per_chat) > 1 else set()
        if len(common) == 1:
            me = {common.pop().casefold()}
        else:
            raise ValueError(
                "Cannot determine which sender is you in the TXT export(s). "
                "Pass --me 'Your Name' (as it appears in the export)."
            )

    for chat_name, msgs in chats:
        senders = Counter(s for _, s, _ in msgs if s)
        others = [s for s in senders if s.casefold() not in me]
        # one counterpart -> 1:1 chat (a group where only one other person ever wrote
        # would be misclassified; fix such cases via aliases.json)
        is_group = len(others) != 1
        if not is_group:
            chat_name = others[0]
        chat_key = chat_name
        for dt, sender, text in msgs:
            if sender is None or SYSTEM_HINTS.search(text.strip()):
                continue
            kind, body = _kind(text.strip())
            ts = int(dt.replace(tzinfo=zone).timestamp())
            is_me = sender.casefold() in me
            yield RawMessage(
                chat_key=chat_key,
                chat_name=chat_name,
                is_group=is_group,
                sender=ME if is_me else sender,
                sender_name=None if is_me else sender,
                ts=ts,
                kind=kind,
                text=body,
                source=source,
            )
