import json
import zipfile

from wara import training
from wara.importers import txt_export, wce_json
from wara.sentiment import lexicon_score
from wara.store import ME, RawMessage, Store

IOS_DE = """[30.12.25, 21:14:03] Anna Muster: \u200eNachrichten und Anrufe sind Ende-zu-Ende-verschlüsselt.
[30.12.25, 21:14:03] Anna Muster: Hoi!
Zweite Zeile
[30.12.25, 21:15:10] Thomas: Hallo 😊
[30.12.25, 21:16:00] Anna Muster: \u200eBild weggelassen
"""
ANDROID_EN = """12/30/25, 9:14\u202fPM - Anna Muster: Hi
12/30/25, 9:15 PM - Thomas: Hey
12/31/25, 10:01 AM - Anna Muster: <Media omitted>
"""


def test_txt_ios_de():
    msgs = txt_export.parse(IOS_DE)
    assert len(msgs) == 4
    assert msgs[1][2] == "Hoi!\nZweite Zeile"
    assert msgs[1][0].hour == 21 and msgs[1][0].day == 30


def test_txt_android_en_ampm():
    msgs = txt_export.parse(ANDROID_EN.translate(txt_export.INVISIBLE))
    assert msgs[0][0].hour == 21 and msgs[0][0].month == 12
    assert msgs[2][0].hour == 10


def test_txt_read_me_and_media(tmp_path):
    p = tmp_path / "WhatsApp Chat - Anna Muster.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("_chat.txt", IOS_DE)
    out = list(txt_export.read([p], me_names=["Thomas"]))
    assert [m.sender for m in out] == ["Anna Muster", ME, "Anna Muster"]
    assert out[2].kind == "image"
    assert not out[0].is_group


def test_json_then_txt_dedupe(tmp_path):
    ts = 1767125643  # 2025-12-30 21:14:03 Europe/Zurich
    data = {
        "41791234567@s.whatsapp.net": {"name": "Anna Muster", "messages": {
            "1": {"from_me": False, "timestamp": ts * 1000, "data": "Hoi!\nZweite Zeile"},
            "2": {"from_me": True, "timestamp": ts + 67, "data": "Hallo 😊"},
            "3": {"from_me": False, "timestamp": ts + 117, "media": True, "mime": "image/jpeg"},
            "4": {"from_me": False, "timestamp": ts, "meta": True, "data": "system"},
        }},
        "120363000000000001@g.us": {"name": "Gruppe", "messages": {
            "1": {"from_me": False, "timestamp": ts, "data": "Hoi zäme", "sender": "Anna Muster"},
            "2": {"from_me": False, "timestamp": ts, "data": "Hey", "sender": "+41 78 555 12 34"},
        }},
    }
    jp = tmp_path / "result.json"
    jp.write_text(json.dumps(data), encoding="utf-8")
    store = Store(tmp_path / "t.db")
    assert store.add_messages(wce_json.read(jp)) == (5, 0)
    # group sender resolved by name to the phone-number person, phone sender to digits
    senders = {r[0] for r in store.db.execute("SELECT sender_id FROM messages WHERE chat_id LIKE 'group:%'")}
    assert senders == {"41791234567", "41785551234"}
    tp = tmp_path / "WhatsApp Chat - Anna Muster.txt"
    tp.write_text(IOS_DE, encoding="utf-8")
    ins, dup = store.add_messages(txt_export.read([tp], me_names=["Thomas"]))
    assert (ins, dup) == (0, 3)


def test_lexicon():
    assert lexicon_score("Mega schön gsi ❤️") > 0.2
    assert lexicon_score("Das isch nöd guet") < 0
    assert lexicon_score("Bin hässig 😡") < -0.2
    assert lexicon_score("Wo bisch?") == 0
    assert lexicon_score(None) == 0


def _group_msg(source, sender, text, ext_id, ts=1700000000):
    return RawMessage(chat_key="123@g.us", chat_name="Team", is_group=True, sender=sender, sender_name=None,
                      ts=ts, kind="text", text=text, source=source, ext_id=ext_id)


def test_message_id_dedupes_across_phones(tmp_path):
    store = Store(tmp_path / "t.db")
    assert store.add_messages([_group_msg("ios", "Anna", "Hoi<br>zäme", "A1"), _group_msg("ios", "Anna", "ok", "A2")]) == (2, 0)
    # Android knows the sender by number and formats the text differently; "ok" from B1 is a second message
    android = [_group_msg("android", "41791234567", "Hoi zäme", "A1"), _group_msg("android", "Anna", "ok", "B1")]
    assert store.add_messages(android) == (1, 1)
    assert store.add_messages(android) == (0, 2)
    # one phone reusing an id for another message: keep both
    assert store.add_messages([_group_msg("ios", "Anna", "anders", "A1", ts=1700009999)]) == (1, 0)
    assert not store.db.execute("SELECT 1 FROM persons WHERE id='41791234567'").fetchone()


def test_message_ids_are_added_to_older_database(tmp_path):
    store = Store(tmp_path / "t.db")
    store.add_messages([_group_msg("ios", "Anna", "Hoi", None)])
    store.db.execute("DROP INDEX idx_msg_ext_id")
    store.db.execute("ALTER TABLE messages DROP COLUMN ext_id")
    store.db.commit()
    store.close()
    store = Store(tmp_path / "t.db")
    assert store.add_messages([_group_msg("ios", "Anna", "Hoi", "A1")]) == (0, 1)
    assert store.add_messages([_group_msg("android", "41791234567", "Hoi", "A1")]) == (0, 1)


def test_group_before_direct_chat_resolves_sender_and_is_idempotent(tmp_path):
    msg = {"from_me": False, "timestamp": 1700000000, "data": "Hoi"}
    data = {
        "123@g.us": {"name": "Team", "type": "ios", "messages": {"1": {**msg, "sender": "Anna Muster", "key_id": "G1"}}},
        "41791234567@s.whatsapp.net": {"name": "Anna Muster", "type": "ios", "messages": {"2": {**msg, "key_id": "D1"}}},
    }
    jp = tmp_path / "result.json"
    jp.write_text(json.dumps(data), encoding="utf-8")
    store = Store(tmp_path / "t.db")
    assert store.add_messages(wce_json.read(jp)) == (2, 0)
    assert {r[0] for r in store.db.execute("SELECT sender_id FROM messages")} == {"41791234567"}
    assert store.add_messages(wce_json.read(jp)) == (0, 2)


def test_line_breaks_are_converted(tmp_path):
    def export(kind, text):
        msg = {"from_me": True, "timestamp": 1700000000, "data": text}
        jp = tmp_path / f"{kind}.json"
        jp.write_text(json.dumps({"41791234567@s.whatsapp.net": {"name": "Anna", "type": kind, "messages": {"1": msg}}}),
                      encoding="utf-8")
        return wce_json.read(jp)

    store = Store(tmp_path / "t.db")
    assert store.add_messages(export("ios", "Hoi<br><br>zäme")) == (1, 0)
    assert store.add_messages(export("android", "Hoi <br> <br>zäme")) == (0, 1)
    assert store.db.execute("SELECT text FROM messages").fetchall() == [("Hoi\n\nzäme",)]


def test_line_break_migration_keeps_labels(tmp_path):
    db = tmp_path / "t.db"
    store = Store(db)
    old = [_group_msg("ios", "Anna|#1", "Hoi<br>zäme", "A1"), _group_msg("ios", "Anna|#1", "Hoi<br>zäme", "A2")]
    store.add_messages(old)
    store.db.execute("PRAGMA user_version=0")        # database written by 1.0.0
    store.close()
    training.save_label(db, 2, ["freude"], 1)
    store = Store(db)
    assert {t for (t,) in store.db.execute("SELECT text FROM messages")} == {"Hoi\nzäme"}
    assert list(training.labelled_frame(db)["id"]) == [2]
    new = [_group_msg("ios", "Anna|#1", "Hoi\nzäme", "A1"), _group_msg("ios", "Anna|#1", "Hoi\nzäme", "A2")]
    assert store.add_messages(new) == (0, 2)
