"""Offline emotion + valence lexicon for Swiss German, German and English chat messages.

Swiss German has no standard spelling ("guet", "guät", "gut"; "nöd", "nid", "ned"), so both
the lexicon and the message are *normalized* before matching:

    lowercase · ä→ae, ö→oe, ü→ue (so "schön" and "schoen" match, but "scho" doesn't) ·
    é/è/à → e/e/a · repeated letters collapsed (truurig → trurig, suuuper → super)

Entries ending in ``*`` match as prefix (``vermis*`` → vermiss, vermisse, vermissi).
Negations within the two preceding words ("nöd guet", "gar nid schön") flip the valence and
drop positive emotions (they become a mild negative instead).

Emotions (stable keys, German UI labels live in the frontend):

    freude, liebe, dankbarkeit, humor            → positive
    wut (Ärger/Frust), trauer, sorge (Angst/Stress) → negative
    ueberraschung                                 → neutral valence

Tuning: add words to EMOTION_WORDS below. Keep entries in natural spelling – they are
normalized automatically. The tests in tests/test_lexicon.py document expected behaviour.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

EMOTIONS = ["freude", "liebe", "dankbarkeit", "humor", "ueberraschung", "sorge", "trauer", "wut"]
VALENCE = {"freude": 1.0, "liebe": 1.0, "dankbarkeit": 0.8, "humor": 0.6, "ueberraschung": 0.0,
           "sorge": -0.7, "trauer": -1.0, "wut": -1.0}

EMOTION_WORDS: dict[str, str] = {
    "freude": """
        freu* gfreu* fröid* fröi* freud* froh happy glücklich glückli* zfriede* zufriede*
        super suuper cool geil genial toll schön schöön schoen herrlich wunderbar wunderschön
        perfekt top hammer lässig läss* nice prima klasse spitze bravo yeah yay juhu juhui jupi
        hurra endlich gnüss* geniess* genies* yes great awesome amazing wonderful fantastic
        excited glad enjoy fun gratulier* gratulation congrats congratulations stolz proud
        guet guät gut good easy fein feini ok okay spannend gnial gail chillig chill* entspannt beste bescht best
        """,
    "liebe": """
        liebi lieb liebe liebs* liebling schatz schätz* schatzi herzli* härzli* härzig herzig
        vermis* miss_you miss_u kuss küss* müntschi muntschi umarm* knuddel* kuschel* love lovely
        luv xoxo hdl hdgdl ilu ily dich_gern di_gern di_so_gern sweet süess* süss* darling baby
        """,
    "dankbarkeit": """
        danke dank* merci mersi merçi thx thanks thank tnx dankbar dankschön vergelts*
        lieb_vo_dir nett_vo_dir gschätzt geschätzt appreciate
        """,
    "humor": """
        haha* hehe* hihi* lol lmao rofl xd witzig lustig luschtig gspässig spassig spass*
        schpass* gaggi* zum_brüele zum_schreie zum_lache lach* funny hilarious
        """,
    "ueberraschung": """
        wow woah krass chrass würkli* wirkli* ernsthaft omg oh_mein_gott oha uii* uiii
        unglaub* unglaublich nöd_möglich nid_möglich verruckt verrückt crazy no_way
        """,
    "sorge": """
        sorg* angst ängst* fürcht* fuerch* nervös* stress* gstresst gestresst überforder*
        panik schiss bedenk* unsicher* hoffentli* hoffentlich worried worry anxious scared
        nervous afraid krank chrank spital notfall weh schmerz* müed* mued* kaputt kaputt*
        erschöpft fertig_mit
        """,
    "trauer": """
        trurig traurig truur* trur* schad schade leider leid tuet_mer_leid deprimiert
        einsam elei allei allein heul* brüel* gränn* verloren
        enttüscht* enttäuscht* sad unhappy lonely depressed disappointed sorry
        schlimm hert hart schwierig schwär
        """,
    "wut": """
        hässig hässi* sauer wüetig wütend wut verruckt_mache nerv* gnerv* genervt aaregt*
        aufgeregt ufregt ufreg* kotz* chotz* scheiss* schiis* schiss_druf mist seich* blöd*
        doof* idiot* dumm* tubel* dubel* trottel* arsch* fuck* fck shit damn wtf hass* hasse
        unfair frech* uverschämt* unverschämt* reklamier* ärger* ärgerlich muehsam müehsam
        mühsam angry annoyed annoying pissed hate furious ugh grr* jetzt_längts längts
        reicht_mir es_reicht gnueg genug
        """,
}

# phrases with "_" are matched on the normalized, space-joined text
EMOJI_EMOTIONS = {
    # 👍 👌 are mostly acknowledgements ("ok") -> deliberately not an emotion
    "freude": "😀😃😄😁😊🙂☺️😎🥳🎉🎊✨🌞☀️💪🙌🤩😋🍾🥂🍻",
    "liebe": "❤️❤💕💖💗💓💞💘💝😍🥰😘😚😙💋🤗🫶♥️",
    "dankbarkeit": "🙏",
    "humor": "😂🤣😆😅😹😜😝🤪😛",
    "ueberraschung": "😮😯😲😳🤯😱❗‼️⁉️",
    "sorge": "😟😧😨😰😥🤒🤕😷😬",
    "trauer": "😢😭😞😔☹️🙁😿💔🥺😓",
    "wut": "😠😡🤬😤🙄😒👎🖕💢😑",
}

# note: "no" is NOT a negation in Swiss German ("bin no am schaffe" = still working)
NEGATIONS = {"nöd", "nod", "noed", "nid", "ned", "nit", "nicht", "net", "kei", "keis", "keine", "kein", "keni",
             "nie", "niemals", "not", "never", "dont", "don't", "isnt", "gar_nod"}
INTENSIFIERS = {"mega", "so", "sehr", "voll", "huere", "hure", "extrem", "total", "echt", "würkli",
                "wirkli", "really", "very", "zimli", "recht", "brutal", "uh", "uu"}

# common, weak signals: count, but only a little ("guet, mach ich")
WEAK = {"guet", "gut", "good", "easy", "fein", "ok", "okay", "lieb", "leider", "sorry", "schad",
        "danke", "merci", "thanks", "spannend"}
WEAK_WEIGHT = 0.4

WORD_RE = re.compile(r"[a-z0-9']+")
LAUGH_RE = re.compile(r"\b(?:h[aeiä]){2,}h?\b|\bl+o+l+\b|\bxd+\b", re.I)


def normalize(text: str) -> str:
    t = text.lower()
    # ä→ae (not ä→a/e): keeps "schön" (schoen) apart from "scho"/"schon" (already)
    t = t.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    return re.sub(r"([a-z])\1+", r"\1", t)


def _build():
    exact: dict[str, str] = {}
    prefix: list[tuple[str, str]] = []
    phrases: list[tuple[str, str]] = []
    for emo, words in EMOTION_WORDS.items():
        for w in words.split():
            star = w.endswith("*")
            w = w.rstrip("*")
            if "_" in w:
                phrases.append((normalize(w.replace("_", " ")), emo))
                continue
            n = normalize(w).rstrip("?")
            if star:
                prefix.append((n, emo))
            else:
                exact.setdefault(n, emo)
    prefix.sort(key=lambda x: -len(x[0]))
    emoji = []
    for emo, chars in EMOJI_EMOTIONS.items():
        # split into grapheme-ish units: base char + optional variation selector
        for m in re.finditer(r".\ufe0f?", chars):
            emoji.append((m.group(), emo))
    emoji.sort(key=lambda x: -len(x[0]))
    return exact, prefix, phrases, emoji


_EXACT, _PREFIX, _PHRASES, _EMOJI = _build()
_NEG_NORM = {normalize(n) for n in NEGATIONS}
_INT_NORM = {normalize(n) for n in INTENSIFIERS}
_WEAK_NORM = {normalize(n) for n in WEAK}
_EMOJI_RE = re.compile("|".join(re.escape(e) for e, _ in _EMOJI))
_EMOJI_MAP = dict(_EMOJI)


@lru_cache(maxsize=100_000)
def _word_emotion(w: str) -> str | None:
    if w in _EXACT:
        return _EXACT[w]
    if len(w) >= 3:
        for p, emo in _PREFIX:
            if w.startswith(p) and len(p) >= 3:
                return emo
    return None


def analyze(text) -> tuple[float, dict[str, float]]:
    """Returns (valence in [-1, 1], {emotion: weight}) for one message."""
    if not isinstance(text, str) or not text.strip():
        return 0.0, {}
    emotions: dict[str, float] = {}
    valence, hits, strong = 0.0, 0, 0

    def add(emo: str, weight: float, negated: bool = False):
        nonlocal valence, hits, strong
        strong += weight >= 0.5
        v = VALENCE[emo] * weight
        if negated:
            v = -v * 0.7
            if VALENCE[emo] > 0:  # "nöd guet" -> mild frustration/sadness, not joy
                emo = "trauer" if emo in ("freude", "liebe") else emo
                emotions[emo] = emotions.get(emo, 0) + 0.5 * weight
            valence += v
            hits += 1
            return
        emotions[emo] = emotions.get(emo, 0) + weight
        valence += v
        hits += 1

    norm = normalize(text)
    words = WORD_RE.findall(norm)
    for i, w in enumerate(words):
        emo = _word_emotion(w)
        if not emo:
            continue
        prev = words[max(0, i - 2):i]
        negated = any(p in _NEG_NORM for p in prev)
        weight = 1.5 if any(p in _INT_NORM for p in prev) else 1.0
        if w in _WEAK_NORM:
            weight *= WEAK_WEIGHT
        add(emo, weight, negated)
    joined = " " + " ".join(words) + " "
    for phrase, emo in _PHRASES:
        if f" {phrase} " in joined:
            add(emo, 1.2)
    if LAUGH_RE.search(text) and "humor" not in emotions:
        add("humor", 1.0)
    for e in _EMOJI_RE.findall(text):
        add(_EMOJI_MAP[e], 1.3)
    if not hits:
        return 0.0, {}
    if "!" in text:
        valence *= 1.15
        emotions = {k: v * 1.1 for k, v in emotions.items()}
    if "?" in text and text.count("?") >= 2:
        emotions["ueberraschung"] = emotions.get("ueberraschung", 0) + 0.5
    score = max(-1.0, min(1.0, valence / (hits ** 0.5) / 1.3))
    if not strong:  # only weak words like "ok", "sorry", "merci": stays (almost) neutral
        return round(score * 0.5, 3), {}
    total = sum(emotions.values()) or 1.0
    return score, {k: round(v / total, 3) for k, v in emotions.items() if v > 0}


def dominant(emotions: dict[str, float]) -> str | None:
    return max(emotions, key=emotions.get) if emotions else None
