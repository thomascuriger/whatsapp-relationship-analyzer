"""Generate realistic, entirely fictional demo data.

Output (in ``out_dir``):

* ``android/result.json`` – Whatsapp-Chat-Exporter JSON as produced from an Android
  msgstore.db (1:1 chats + groups)
* ``ios/WhatsApp Chat - <Name>.zip`` – iOS "Export chat" files (German locale). One of
  them overlaps with the Android data (tests deduplication), one exists only on iOS.

Each persona has an intensity curve over time (keyframes), so the visualisation shows
typical patterns: a growing partner relationship, a colleague who fades after a job
change, seasonal climbing buddies, a parent who initiates most conversations, ...
"""

from __future__ import annotations

import json
import math
import random
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .sentiment import lexicon_score

TZ = ZoneInfo("Europe/Zurich")
START = date(2021, 1, 1)
END = date(2026, 12, 28)
ME_NAME = "Thomas"

# --------------------------------------------------------------------------- text pools
GENERIC = [
    "Hoi! Wie gohts?", "Guet und dir?", "Alles klar 👍", "Merci!", "Haha 😂", "Ja genau",
    "Nei, leider nöd", "Okay", "Ok 👌", "Bin grad unterwegs, schriib dir spöter",
    "Sorry, ha's erst jetzt gseh", "Klingt guet!", "Was machsch hüt?", "Super 😊",
    "Weisch scho, wänn?", "Ich lueg mal", "Perfekt", "Easy", "Hahaha", "Oh nei 🙈",
    "Gueti Nacht 😴", "Guete Morge ☀️", "Wie isch es gsi?", "Mega cool!", "Danke vielmal 🙏",
    "Bis spöter", "Jap", "Nope", "Gern gscheh", "Isch guet so", "Uf jede Fall!",
    "Hesch kurz Zyt zum telefoniere?", "Chan ich dich spöter alüte?", "Läck, isch das lang her",
    "Freu mi! 🎉", "Bin in 10 Minute det", "Bin echli spot, sorry", "Wo bisch?", "Ich bi da",
]
TOPICS = {
    "partner": [
        "Vermiss di ❤️", "Was wämmer hüt z'Nacht ässe?", "Ich chaufe no schnell ii 🛒",
        "Ha dich gern 😘", "Chunsch hüt spot hei?", "Bin scho dihei", "Film hüt am Abig? 🍿",
        "Sollemer s'Wuchenend id Berge?", "Denk a dich 💕", "Hesch d'Schlüssel?",
        "Gnüss din Tag ☀️", "Ich hol dich am Bahnhof ab", "Wänn landisch?",
    ],
    "family": [
        "Chömed ihr am Sunntig zum Zmittag?", "Hesch dis Paket übercho?", "Grüess vo dä Mama ❤️",
        "Wie gaht's bi dä Arbet?", "S'Wetter isch so schön hüt", "Häsch scho gässe?",
        "Lueg mal, de Garte blüeht 🌷", "Mir sind am Wuchenend weg", "Bis bald, häb's guet",
        "Vergiss nöd, s'Grosi het nächscht Wuche Geburi 🎂",
    ],
    "friend": [
        "Bier hüt am Abig? 🍻", "Hesch de Match gseh?", "Wämmer am Fritig öppis mache?",
        "Lueg das mal 😂", "Kennsch du das Restaurant?", "Ich bi dabei!", "Wer chunt alles?",
        "Das isch so geil gsi geschter 😂", "Chasch du mir das schicke?",
    ],
    "work": [
        "Hesch d'Präsentation scho agluegt?", "Meeting isch verschobe uf 14:00",
        "Chasch mir de Link schicke?", "Bin hüt im Homeoffice", "Kaffi? ☕",
        "De Kunde het zrugggschribe", "Ich mach's bis morn fertig", "Danke für d'Hilf hüt!",
        "Sind ihr scho im Sitzigszimmer?", "Release isch dure 🚀",
    ],
    "sport": [
        "Klettere am Mittwuch? 🧗", "Wetter am Samstig gseht guet us ⛰️", "Wo treffemer üs?",
        "Ich nimm s'Seil mit", "Bouldere hüt?", "Was für e Tour! 💪", "Han Muskelkater 😅",
        "Chunsch au mit uf d'Hochtour?",
    ],
    "english": [
        "Hey! How are you?", "Miss you guys!", "When are you coming to Barcelona?",
        "Haha that's amazing 😂", "Call this weekend?", "Sounds great!", "Sorry, crazy week",
        "Happy birthday!! 🎉🎂", "Let's catch up soon", "Love this ❤️",
    ],
}
GROUP_TOPICS = {
    "family": TOPICS["family"] + ["Fotos vom Wuchenend 📸", "Wer bringt was mit a Wienacht? 🎄", "Schöni Grüess us de Ferie!"],
    "hiking": TOPICS["sport"] + ["Wer isch am Sunntig debi?", "Treffpunkt 7:30 HB", "Ich bi debi 🙋", "Leider nöd"],
    "work": TOPICS["work"] + ["Wer isch hüt im Büro?", "Mittag um 12?", "Happy Friday 🎉"],
    "uni": TOPICS["friend"] + TOPICS["english"][:4] + ["Reunion dä Summer?", "Mann, isch das lang her 😅"],
}
POSITIVE_LINES = [
    "Hahaha du bisch en Tubel 😂", "Merci viel mal, bisch en Schatz 🙏", "Ha di gern ❤️",
    "Mega schön gsi geschter ❤️", "Freu mi riesig! 🥰", "Du bisch di Beschti 😘", "Danke vielmal, das isch so lieb 🙏",
    "Super gmacht! 💪", "Das isch genial 😂", "So schön, di z'gseh 🤗", "Ha mi mega gfreut", "Perfekt, merci! 😊",
    "Wunderbar 🎉", "Bin so happy", "Love it ❤️", "Toll, gratuliere! 🥳", "Hammer Abig gsi 😍",
]
NEGATIVE_LINES = [
    "Ehrlich, das nervt mi grad", "Bin echt enttüscht 😞", "Wieso machsch das immer?", "Das isch nöd fair",
    "Lass mi grad in Rueh", "Ich bi hässig 😡", "Scheiss Tag 😢", "Mir müend rede. So gaht's nöd wiiter",
    "Du hesch es scho wieder vergässe 🙄", "Das isch mir jetzt echt z'blöd", "Sorry, aber das gaht gar nöd",
    "Bin müed vo dem Stress", "Leider wieder es Problem", "Ich ha kei Bock meh 😤", "Schad, dass du nie Zyt hesch",
]
WORRY_LINES = [
    "Ha grad mega Stress im Gschäft 😰", "Bin chli nervös wäge morn", "Hoffentlich gaht's em Grosi besser",
    "Mir isch es nöd so wohl, bin chrank 🤒", "Ha voll Schiss vor dä Prüefig", "Bin total gstresst",
    "Mached mer Sorge, er meldet sich nöd", "Bin so müed, cha nüm",
]
SURPRISE_LINES = ["Wow, ernsthaft?!", "Krass!! 😮", "Nöd möglich 😳", "Was?? Würkli??", "Oha, das hät ich nöd denkt",
                  "Chrass, das isch ja verruckt 🤯"]
NEGATIVE_LINES_EN = ["Honestly, that's annoying", "I'm really disappointed 😞", "This sucks", "Not fair", "Ugh 🙄"]
POSITIVE_LINES_EN = ["Love you guys ❤️", "That's amazing! 🥳", "So happy for you", "Best day ever 😍", "Thank you so much 🙏"]
NEG_EMOJI = ["🙄", "😞", "😢", "😤", "😡", "💔"]
EMOJI_REPLIES = ["😂", "👍", "❤️", "😍", "🙈", "🎉", "😅", "🙏", "😘", "💪"]


@dataclass
class Persona:
    name: str
    phone: str
    topic: str
    keyframes: list[tuple[str, float]]  # (date, sessions per day)
    init_me: float = 0.5                 # share of conversations I start
    reply_me: float = 0.85               # probability that a session gets my reply at all
    resp_me_min: float = 8.0             # median response time of me (minutes)
    resp_them_min: float = 8.0
    session_len: float = 6.0             # mean messages per session
    hours: tuple[int, int] = (8, 23)
    weekday_only: bool = False
    seasonal: bool = False
    media: float = 0.06
    sticker: float = 0.02
    emoji: float = 0.12
    ios_only: bool = False
    groups: list[str] = field(default_factory=list)
    mood: list[tuple[str, float]] = field(default_factory=lambda: [("2021-01-01", 0.25)])  # [-1, 1]


PERSONAS = [
    Persona("Lena Brunner", "41791110001", "partner",
            [("2022-04-20", 0), ("2022-05-01", 0.6), ("2022-09-01", 1.8), ("2023-06-01", 2.4), ("2026-12-28", 2.1)],
            init_me=0.5, resp_me_min=3, resp_them_min=3, session_len=9, hours=(7, 24), emoji=0.25, media=0.08,
            mood=[("2022-05-01", 0.7), ("2024-01-15", 0.5), ("2024-02-15", -0.6), ("2024-05-01", -0.5),
                  ("2024-06-15", 0.6), ("2025-10-15", 0.6), ("2025-11-15", -0.3), ("2025-12-15", 0.6)]),
    Persona("Mama", "41791110002", "family",
            [("2021-01-01", 0.5), ("2026-12-28", 0.55)], init_me=0.25, resp_me_min=45, resp_them_min=10,
            session_len=4, hours=(8, 21), media=0.15, groups=["family"]),
    Persona("Papa", "41791110003", "family",
            [("2021-01-01", 0.12), ("2026-12-28", 0.15)], init_me=0.4, resp_me_min=30, resp_them_min=90,
            session_len=3, hours=(9, 20), emoji=0.02, groups=["family"],
            mood=[("2021-01-01", 0.1), ("2022-05-15", 0.1), ("2022-06-15", -0.6), ("2022-09-01", -0.5),
                  ("2022-10-15", 0.2)]),
    Persona("Mia Gerber", "41791110004", "family",
            [("2021-01-01", 0.4), ("2024-01-01", 0.6), ("2026-12-28", 0.5)], init_me=0.45, resp_me_min=20,
            resp_them_min=15, session_len=6, sticker=0.12, emoji=0.2, groups=["family"]),
    Persona("Marco Keller", "41791110005", "friend",
            [("2021-01-01", 1.4), ("2023-01-01", 1.1), ("2023-09-15", 1.0), ("2023-10-01", 0.03), ("2024-01-20", 0.03),
             ("2024-02-10", 0.8), ("2026-12-28", 0.7)], init_me=0.55, resp_me_min=10,
            resp_them_min=12, session_len=7, hours=(10, 24), groups=["hiking", "uni"],
            mood=[("2021-01-01", 0.5), ("2023-08-01", 0.4), ("2023-09-01", -0.7), ("2024-01-31", -0.2),
                  ("2024-03-01", 0.5)]),
    Persona("Sarah Widmer", "41791110006", "work",
            [("2021-01-01", 1.0), ("2023-05-31", 1.2), ("2023-07-01", 0.15), ("2024-06-01", 0.03), ("2026-12-28", 0.01)],
            init_me=0.5, resp_me_min=15, resp_them_min=15, session_len=5, hours=(8, 19), weekday_only=True,
            groups=["work"], mood=[("2021-01-01", 0.5), ("2023-06-01", 0.6), ("2023-08-01", 0.1)]),
    Persona("Jonas Frei", "41791110007", "work",
            [("2023-08-01", 0), ("2023-08-15", 0.8), ("2026-12-28", 0.9)], init_me=0.45, resp_me_min=12,
            resp_them_min=8, session_len=4, hours=(8, 18), weekday_only=True, groups=["work"],
            mood=[("2023-08-01", 0.15), ("2025-02-15", 0.1), ("2025-03-15", -0.5), ("2025-05-15", -0.4),
                  ("2025-06-15", 0.2)]),
    Persona("Nina Baumann", "41791110008", "friend",
            [("2025-09-01", 0), ("2025-09-10", 0.3), ("2026-03-01", 1.0), ("2026-12-28", 1.6)],
            init_me=0.6, resp_me_min=5, resp_them_min=9, session_len=8, emoji=0.2, groups=["hiking"],
            mood=[("2025-09-01", 0.3), ("2026-12-28", 0.8)]),
    Persona("Tim Huber", "41791110009", "friend",
            [("2021-01-01", 0.08), ("2026-12-28", 0.06)], init_me=0.35, resp_me_min=60, resp_them_min=60,
            session_len=5, groups=["hiking", "uni"]),
    Persona("David Schmid", "41791110010", "sport",
            [("2021-03-01", 0.5), ("2026-12-28", 0.5)], seasonal=True, init_me=0.5, resp_me_min=10,
            resp_them_min=10, session_len=5, media=0.12, groups=["hiking"]),
    Persona("Elena García", "34611220011", "english",
            [("2021-09-01", 0), ("2021-09-15", 0.9), ("2023-01-01", 0.6), ("2024-06-01", 0.2), ("2026-12-28", 0.1)],
            init_me=0.4, resp_me_min=40, resp_them_min=25, session_len=6, emoji=0.25, groups=["uni"],
            mood=[("2021-09-01", 0.7), ("2026-12-28", 0.4)]),
    Persona("Reto Vermieter", "41791110012", "generic",
            [("2021-01-01", 0.02), ("2026-12-28", 0.02)], init_me=0.3, resp_me_min=120, resp_them_min=240,
            session_len=2, hours=(8, 19), emoji=0.0,
            mood=[("2021-01-01", 0.0), ("2023-12-01", 0.0), ("2024-01-01", -0.8), ("2024-08-01", -0.6),
                  ("2024-09-01", 0.0)]),
    Persona("Chiara Rossi", "41791110013", "friend",
            [("2022-01-01", 0), ("2022-02-01", 0.4), ("2026-12-28", 0.35)], init_me=0.15, reply_me=0.6,
            resp_me_min=300, resp_them_min=5, session_len=4, emoji=0.2,
            mood=[("2022-02-01", 0.3), ("2023-06-01", -0.1), ("2026-12-28", -0.4)]),
    Persona("Simon Graf", "41791110014", "sport",
            [("2024-04-01", 0), ("2024-04-10", 0.4), ("2026-12-28", 0.4)], seasonal=True,
            init_me=0.55, ios_only=True),
]

GROUPS = {
    "family": dict(name="Familie ❤️", jid="120363000000000001@g.us", rate=0.8, extra=[]),
    "hiking": dict(name="Wandergruppe 🏔️", jid="120363000000000002@g.us", rate=0.7,
                   extra=["Fabian Roth", "+41 78 555 12 34"]),
    "work": dict(name="Team Alpha", jid="120363000000000003@g.us", rate=1.5,
                 extra=["Beat Müller", "Claudia Steiner"]),
    "uni": dict(name="Uni Fründe 🎓", jid="120363000000000004@g.us", rate=0.25, extra=["Patrick Zürcher"]),
}


# --------------------------------------------------------------------------- helpers
def _d(s: str) -> date:
    return date.fromisoformat(s)


def _intensity(p: Persona, day: date) -> float:
    kf = [(_d(a), b) for a, b in p.keyframes]
    if day < kf[0][0]:
        return 0.0
    val = kf[-1][1]
    for (d0, v0), (d1, v1) in zip(kf, kf[1:]):
        if d0 <= day <= d1:
            f = (day - d0).days / max(1, (d1 - d0).days)
            val = v0 + f * (v1 - v0)
            break
    if p.seasonal:
        val *= 0.25 + 1.5 * max(0.0, math.sin((day.timetuple().tm_yday - 80) / 365 * 2 * math.pi))
    if p.weekday_only:
        val *= 1.4 if day.weekday() < 5 else 0.1
    return max(0.0, val)


def _mood(p: Persona, day: date) -> float:
    kf = [(_d(a), b) for a, b in p.mood]
    if day <= kf[0][0]:
        return kf[0][1]
    for (d0, v0), (d1, v1) in zip(kf, kf[1:]):
        if d0 <= day <= d1:
            return v0 + (day - d0).days / max(1, (d1 - d0).days) * (v1 - v0)
    return kf[-1][1]


def _poisson(rng: random.Random, lam: float) -> int:
    l, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= l:
            return k
        k += 1


def _delay(rng: random.Random, median_min: float) -> float:
    return max(5.0, rng.lognormvariate(math.log(median_min * 60), 1.0))


def _text(rng: random.Random, topic: str, emoji: float, mood: float = 0.25) -> str:
    """Pick a line; mood in [-1, 1] shifts the odds towards positive/negative lines."""
    en = topic == "english"
    p_pos = 0.06 + 0.3 * max(mood, 0.0)
    p_neg = 0.02 + 0.5 * max(-mood, 0.0)
    r = rng.random()
    if r < p_neg:
        if rng.random() < emoji:
            return rng.choice(NEG_EMOJI)
        if en:
            return rng.choice(NEGATIVE_LINES_EN)
        worry = 0.7 if topic == "work" else 0.25
        return rng.choice(WORRY_LINES if rng.random() < worry else NEGATIVE_LINES)
    if r > 0.985 and not en:
        return rng.choice(SURPRISE_LINES)
    if r < p_neg + p_pos:
        return rng.choice(POSITIVE_LINES_EN if en else POSITIVE_LINES)
    pool = TOPICS.get(topic, []) + GENERIC if not en else TOPICS["english"]
    if mood < 0 and rng.random() < min(1.0, -mood * 1.5):
        pool = [t for t in pool if lexicon_score(t) <= 0] or pool  # bad phase: no cheerful small talk
    if rng.random() < emoji * max(0.2, 0.5 + mood):
        return rng.choice(EMOJI_REPLIES)
    return rng.choice(pool)


def _kind(rng: random.Random, media: float, sticker: float) -> str:
    r = rng.random()
    if r < sticker:
        return "sticker"
    if r < sticker + media:
        return rng.choices(["image", "video", "audio"], [0.7, 0.1, 0.2])[0]
    return "text"


MIME = {"image": "image/jpeg", "video": "video/mp4", "audio": "audio/ogg", "sticker": "image/webp"}


def _msg(ts: float, from_me: bool, kind: str, text: str | None, sender: str | None = None) -> dict:
    return {
        "from_me": from_me, "timestamp": round(ts, 3),
        "time": datetime.fromtimestamp(ts, TZ).strftime("%H:%M"),
        "media": kind not in ("text",), "key_id": None, "meta": False,
        "data": text if kind == "text" else None, "sender": sender,
        "mime": MIME.get(kind), "sticker": kind == "sticker", "caption": None,
        "reply": None, "quoted_data": None,
    }


# --------------------------------------------------------------------------- generators
def _session_start(rng: random.Random, day: date, hours: tuple[int, int]) -> float:
    h0, h1 = hours
    hour = rng.triangular(h0, min(h1, 24), (h0 + h1 * 2) / 3)
    dt = datetime(day.year, day.month, day.day, tzinfo=TZ) + timedelta(hours=hour)
    return dt.timestamp()


def _one_to_one(rng: random.Random, p: Persona) -> list[tuple[float, bool, str, str | None]]:
    out = []
    day = START
    while day <= END:
        lam = _intensity(p, day)
        mood = _mood(p, day)
        for _ in range(_poisson(rng, lam)):
            t = _session_start(rng, day, p.hours)
            speaker_me = rng.random() < p.init_me
            n = max(1, int(rng.expovariate(1 / p.session_len)) + 1)
            for i in range(n):
                kind = _kind(rng, p.media, p.sticker)
                text = _text(rng, p.topic, p.emoji, mood) if kind == "text" else None
                out.append((float(int(t)), speaker_me, kind, text))
                if rng.random() < 0.3:  # burst: same person writes again
                    t += rng.uniform(4, 60)
                    continue
                if i == 0 and not speaker_me and rng.random() > p.reply_me:
                    break  # left unanswered
                speaker_me = not speaker_me
                t += _delay(rng, p.resp_me_min if speaker_me else p.resp_them_min)
        day += timedelta(days=1)
    return out


def _group(rng: random.Random, key: str, members: list[tuple[str, float]]) -> list[tuple[float, str | None, str, str | None]]:
    """members: (name or None for me, activity weight). Returns (ts, sender_or_None, kind, text)."""
    g = GROUPS[key]
    out = []
    day = START
    pool = GROUP_TOPICS[key]
    while day <= END:
        active = [(n, w) for n, w in members if w(day) > 0]
        if len(active) >= 2:
            lam = g["rate"] * (1.8 if key == "hiking" and 5 <= day.month <= 9 else 1.0)
            if key == "work" and day.weekday() >= 5:
                lam *= 0.05
            for _ in range(_poisson(rng, lam)):
                t = _session_start(rng, day, (8, 22))
                n = max(2, int(rng.expovariate(1 / 7)) + 2)
                last = None
                for _ in range(n):
                    names = [a for a, _ in active if a != last]
                    weights = [w(day) for a, w in active if a != last]
                    sender = rng.choices(names, weights)[0]
                    kind = _kind(rng, 0.1, 0.04)
                    text = rng.choice(pool) if kind == "text" else None
                    if kind == "text" and rng.random() < 0.15:
                        text = rng.choice(EMOJI_REPLIES)
                    out.append((float(int(t)), sender, kind, text))
                    last = sender
                    t += _delay(rng, 6)
        day += timedelta(days=1)
    return out


def _ios_txt(name: str, msgs: list[tuple[float, bool, str, str | None]]) -> str:
    lines = [f"[{datetime.fromtimestamp(msgs[0][0], TZ):%d.%m.%y, %H:%M:%S}] {name}: "
             "\u200eNachrichten und Anrufe sind Ende-zu-Ende-verschlüsselt."]
    media_txt = {"image": "Bild weggelassen", "video": "Video weggelassen", "audio": "Audio weggelassen",
                 "sticker": "Sticker weggelassen"}
    for ts, me, kind, text in msgs:
        who = ME_NAME if me else name
        body = text if kind == "text" else "\u200e" + media_txt[kind]
        lines.append(f"[{datetime.fromtimestamp(ts, TZ):%d.%m.%y, %H:%M:%S}] {who}: {body}")
    return "\n".join(lines) + "\n"


def generate(out_dir: str | Path, seed: int = 42) -> dict:
    rng = random.Random(seed)
    out = Path(out_dir)
    (out / "android").mkdir(parents=True, exist_ok=True)
    (out / "ios").mkdir(parents=True, exist_ok=True)
    result: dict[str, dict] = {}
    ios_files = []

    for p in PERSONAS:
        msgs = sorted(_one_to_one(rng, p))
        if not msgs:
            continue
        if not p.ios_only:
            jid = f"{p.phone}@s.whatsapp.net"
            result[jid] = {
                "name": p.name, "type": "android", "my_avatar": None, "their_avatar": None,
                "messages": {str(i): _msg(ts, me, k, t) for i, (ts, me, k, t) in enumerate(msgs)},
            }
        # iOS: the iOS-only chat, plus Nina (overlapping with Android -> dedupe test)
        if p.ios_only or p.name.startswith("Nina"):
            fname = out / "ios" / f"WhatsApp Chat - {p.name}.zip"
            with zipfile.ZipFile(fname, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("_chat.txt", _ios_txt(p.name, msgs))
            ios_files.append(fname.name)

    # group activity curves: members active while their 1:1 relationship exists
    by_name = {p.name: p for p in PERSONAS}
    for key, g in GROUPS.items():
        members: list[tuple[str | None, object]] = [(None, lambda d: 1.0)]
        for p in PERSONAS:
            if key in p.groups:
                members.append((p.name, (lambda pp: lambda d: 1.0 if _intensity(pp, d) > 0 or pp.seasonal else 0.0)(by_name[p.name])))
        for i, extra in enumerate(g["extra"]):
            members.append((extra, (lambda w: lambda d: w)(0.5 + 0.4 * i)))
        if key == "work":  # Sarah leaves the company mid 2023
            members = [(n, (lambda d: 1.0 if d < date(2023, 7, 1) else 0.0) if n == "Sarah Widmer" else w)
                       for n, w in members]
        gm = sorted(_group(rng, key, members), key=lambda x: x[0])
        result[g["jid"]] = {
            "name": g["name"], "type": "android", "messages": {
                str(i): _msg(ts, s is None, k, t, sender=s) for i, (ts, s, k, t) in enumerate(gm)
            },
        }

    (out / "android" / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    total = sum(len(c["messages"]) for c in result.values())
    return {"android_chats": len(result), "android_messages": total, "ios_files": ios_files, "me": ME_NAME}
