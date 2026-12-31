"""Relationship analytics on top of the normalized store (pandas).

All functions take a filtered messages DataFrame (see ``Analyzer.frame``) and return
plain JSON-serializable structures for the web UI.
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections import Counter
from pathlib import Path

import pandas as pd

from . import sentiment as senti
from . import training
from .lexicon import EMOTIONS, analyze
from .store import ME

CONVERSATION_GAP_H = 6       # a message after this many hours of silence starts a new conversation
RESPONSE_MAX_H = 12          # longer gaps are not counted as response times
GROUP_REPLY_MIN = 10         # consecutive group messages within this window count as interaction
SCORE_HALF_LIFE_DAYS = 120   # recency weighting for the relationship score
GROUP_SCORE_WEIGHT = 0.15    # a message in a shared group counts this much vs. a direct message

EMOJI_RE = re.compile(
    "[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2764]\ufe0f?"
)
WORD_RE = re.compile(r"[^\W\d_]{3,}", re.U)
STOPWORDS = set("""
und oder aber der die das den dem des ein eine einen einem einer ist sind war bin bist hast hat
habe haben ich du er sie wir ihr mich dich mir dir uns euch nicht kein keine auch noch schon
mal nur so wie was wer wo wann dann denn doch ja nein mit von für auf aus bei nach zu zum zur
im in am an als bis über unter um wenn weil dass ob es man sich sein seine mein meine dein
deine hier da the and you for that this with are was have not but what all can just your
i'm its it's get got will hey okay haha hahaha bin isch ich du het hesch han gsi nöd nid
mer mir ned scho grad au und oder no
""".split())


# UI key -> pandas period. "W-SUN" = weeks *ending* on Sunday, i.e. Monday to Sunday.
FREQS = {"W": "W-SUN", "M": "M", "Q": "Q"}


def period_label(p: pd.Period) -> str:
    """'2024-03-04' (first day of the week), '2024-03' or '2024Q1'; pd.Period(label, freq) reverses it."""
    return p.start_time.strftime("%Y-%m-%d") if p.freqstr.startswith("W") else str(p)


class Analyzer:
    def __init__(self, db_path: str | Path, tz: str = "Europe/Zurich"):
        self.db_path = Path(db_path)
        self.tz = tz
        self.reload()

    def reload(self) -> None:
        con = sqlite3.connect(self.db_path)
        df = pd.read_sql_query(
            "SELECT m.id, m.chat_id, m.sender_id, m.ts, m.kind, m.text, c.is_group, c.name AS chat_name "
            "FROM messages m JOIN chats c ON c.id = m.chat_id ORDER BY m.chat_id, m.ts",
            con,
        )
        self.persons = dict(con.execute("SELECT id, name FROM persons").fetchall())
        self.chats = {cid: (name, bool(g)) for cid, name, g in con.execute("SELECT id, name, is_group FROM chats")}
        con.close()
        df["dt"] = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert(self.tz)
        df["from_me"] = df["sender_id"] == ME
        df["is_group"] = df["is_group"].astype(bool)
        df["chars"] = df["text"].fillna("").str.len()
        cached = senti.load_cached(self.db_path)  # transformer scores, if computed
        lex = df["text"].map(analyze)  # (valence, {emotion: weight}) per message
        emo_cols = [f"e_{e}" for e in EMOTIONS]
        for e in EMOTIONS:
            df["e_" + e] = [r[1].get(e, 0.0) for r in lex]
        df["sent"] = df["id"].map(cached) if cached else float("nan")
        missing = df["sent"].isna()
        df.loc[missing, "sent"] = [r[0] for r in lex[missing]]
        df["sent"] = df["sent"].astype(float)

        # trained model, then human labels override (see training.py for precedence)
        preds, labels = training.load_overrides(self.db_path)
        df = df.set_index("id")
        if len(preds):
            df.update(preds.set_index("id"))
        if len(labels):
            df.update(labels.set_index("id"))
        df = df.reset_index()
        tot = df[emo_cols].sum(axis=1)
        df.loc[tot > 0, emo_cols] = df.loc[tot > 0, emo_cols].div(tot[tot > 0], axis=0)
        df["has_emo"] = tot > 0
        metrics = training.load_metrics(self.db_path) if len(preds) else None
        self.annotation = {
            "labels": int(len(labels)),
            "model": bool(len(preds)),
            "model_valence": bool(metrics and metrics.get("valence", {}).get("used")),
            "model_emotions": [e for e, i in (metrics or {}).get("emotions", {}).items() if i.get("used")],
            "transformer": bool(cached),
        }
        self.sentiment_method = (
            "model" if self.annotation["model_valence"] else "transformer" if cached else "lexicon")
        df["pol"] = 0
        df.loc[df["sent"] > senti.POS_THRESHOLD, "pol"] = 1
        df.loc[df["sent"] < senti.NEG_THRESHOLD, "pol"] = -1
        self.df = df

    # ---------------------------------------------------------------- filtering
    def frame(self, start: str | None = None, end: str | None = None) -> pd.DataFrame:
        df = self.df
        if start:
            df = df[df["dt"] >= pd.Timestamp(start, tz=self.tz)]
        if end:
            df = df[df["dt"] < pd.Timestamp(end, tz=self.tz) + pd.Timedelta(days=1)]
        return df

    def name(self, pid: str) -> str:
        if pid == ME:
            return "Ich"
        name = self.persons.get(pid, pid)
        return f"+{name}" if name.isdigit() else name

    def range(self) -> dict:
        if self.df.empty:
            return {"min": None, "max": None}
        return {"min": self.df["dt"].min().date().isoformat(), "max": self.df["dt"].max().date().isoformat()}

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _conversations(chat: pd.DataFrame) -> pd.Series:
        gap = chat["ts"].diff().fillna(math.inf) > CONVERSATION_GAP_H * 3600
        return gap

    @staticmethod
    def _response_times(chat: pd.DataFrame) -> tuple[list[float], list[float]]:
        """Response times in minutes: (mine, theirs) for a 1:1 chat sorted by ts."""
        prev_me = chat["from_me"].shift()
        delta = chat["ts"].diff()
        switch = (chat["from_me"] != prev_me) & prev_me.notna() & (delta < RESPONSE_MAX_H * 3600)
        mine = (delta[switch & chat["from_me"]] / 60).tolist()
        theirs = (delta[switch & ~chat["from_me"]] / 60).tolist()
        return mine, theirs

    def _score(self, df: pd.DataFrame, ref_ts: float) -> pd.Series:
        age_days = (ref_ts - df["ts"]) / 86400
        return 0.5 ** (age_days / SCORE_HALF_LIFE_DAYS)

    def _group_edges(self, df: pd.DataFrame) -> Counter:
        """Interaction counts between pairs of senders in groups (consecutive replies)."""
        edges: Counter = Counter()
        g = df[df["is_group"]]
        for _, chat in g.groupby("chat_id", sort=False):
            s = chat["sender_id"].to_numpy()
            t = chat["ts"].to_numpy()
            for i in range(1, len(s)):
                if s[i] != s[i - 1] and t[i] - t[i - 1] < GROUP_REPLY_MIN * 60:
                    edges[tuple(sorted((s[i], s[i - 1])))] += 1
        return edges

    # ----------------------------------------------------------------- overview
    def people(self, df: pd.DataFrame) -> list[dict]:
        if df.empty:
            return []
        ref = df["ts"].max()
        df = df.assign(w=self._score(df, ref))
        direct = df[~df["is_group"]]
        groups = df[df["is_group"]]
        edges = self._group_edges(df)
        group_with_me = Counter()
        for (a, b), n in edges.items():
            if a == ME:
                group_with_me[b] += n
            elif b == ME:
                group_with_me[a] += n

        out = {}
        for pid, chat in direct.groupby("chat_id", sort=False):
            mine, theirs = self._response_times(chat)
            starts = chat[self._conversations(chat)]
            recent = chat[chat["ts"] > ref - 90 * 86400]
            before = chat[(chat["ts"] <= ref - 90 * 86400) & (chat["ts"] > ref - 180 * 86400)]
            out[pid] = {
                "id": pid, "name": self.name(pid),
                "total": int(len(chat)),
                "from_me": int(chat["from_me"].sum()),
                "from_them": int((~chat["from_me"]).sum()),
                "chars_me": int(chat.loc[chat["from_me"], "chars"].sum()),
                "chars_them": int(chat.loc[~chat["from_me"], "chars"].sum()),
                "first": chat["dt"].min().date().isoformat(),
                "last": chat["dt"].max().date().isoformat(),
                "active_days": int(chat["dt"].dt.date.nunique()),
                "conversations": int(len(starts)),
                "init_me": round(float(starts["from_me"].mean()), 3) if len(starts) else None,
                "resp_me_min": round(float(pd.Series(mine).median()), 1) if mine else None,
                "resp_them_min": round(float(pd.Series(theirs).median()), 1) if theirs else None,
                "recent_90d": int(len(recent)),
                "prev_90d": int(len(before)),
                "score": float(chat["w"].sum()),
                **_mood(chat),
                "emotions_them": _top_emotions(chat[~chat["from_me"]]),
                "emotions_me": _top_emotions(chat[chat["from_me"]]),
            }

        # group-only people and group contributions
        for pid, sub in groups[groups["sender_id"] != ME].groupby("sender_id", sort=False):
            p = out.setdefault(pid, {
                "id": pid, "name": self.name(pid), "total": 0, "from_me": 0, "from_them": 0,
                "chars_me": 0, "chars_them": 0, "first": sub["dt"].min().date().isoformat(),
                "last": sub["dt"].max().date().isoformat(), "active_days": 0, "conversations": 0,
                "init_me": None, "resp_me_min": None, "resp_them_min": None,
                "recent_90d": 0, "prev_90d": 0, "score": 0.0, **_mood(sub, prefix_only_them=True),
                "emotions_them": _top_emotions(sub), "emotions_me": [],
            })
            p["group_msgs"] = int(len(sub))
            p["groups"] = sorted({self.chats[c][0] for c in sub["chat_id"].unique()})
            # group presence counts much less than direct conversation
            p["score"] += GROUP_SCORE_WEIGHT * float(sub["w"].sum())
            p["group_interactions"] = int(group_with_me.get(pid, 0))
        for p in out.values():
            p.setdefault("group_msgs", 0)
            p.setdefault("groups", [])
            p.setdefault("group_interactions", 0)
            p["score"] = round(p["score"], 2)
            p["trend"] = (
                round((p["recent_90d"] - p["prev_90d"]) / max(p["prev_90d"], 1), 2)
                if p["recent_90d"] + p["prev_90d"] >= 20 else None
            )
        return sorted(out.values(), key=lambda p: -p["score"])

    def summary(self, df: pd.DataFrame) -> dict:
        return {
            "messages": int(len(df)),
            "from_me": int(df["from_me"].sum()),
            "chats_direct": int(df.loc[~df["is_group"], "chat_id"].nunique()),
            "chats_group": int(df.loc[df["is_group"], "chat_id"].nunique()),
            "range": {
                "min": df["dt"].min().date().isoformat() if len(df) else None,
                "max": df["dt"].max().date().isoformat() if len(df) else None,
            },
        }

    def network(self, df: pd.DataFrame, limit: int = 40) -> dict:
        people = self.people(df)[:limit]
        ids = {p["id"] for p in people}
        # colour by community: the group a person is most active in, else "direct only"
        primary = {}
        g = df[df["is_group"] & df["sender_id"].isin(ids)]
        for pid, sub in g.groupby("sender_id"):
            primary[pid] = self.chats[sub["chat_id"].value_counts().idxmax()][0]
        categories = sorted(set(primary.values())) + ["nur direkt"]
        max_score = max((p["score"] for p in people), default=1) or 1

        nodes = [{"id": ME, "name": "Ich", "value": None, "symbolSize": 46, "category": len(categories)}]
        links = []
        for p in people:
            cat = categories.index(primary.get(p["id"], "nur direkt"))
            nodes.append({
                "id": p["id"], "name": p["name"], "value": p["total"] + p["group_msgs"],
                "score": p["score"], "category": cat, "mood": p.get("mood"),
                "emotions": p.get("emotions_them", []),
                "symbolSize": 10 + 36 * math.sqrt(p["score"] / max_score),
            })
            weight = p["score"]
            if weight > 0:
                links.append({"source": ME, "target": p["id"], "value": round(weight, 2), "kind": "direct",
                              "lineStyle": {"width": 0.5 + 6 * weight / max_score, "opacity": 0.55}})
        edges = self._group_edges(df)
        max_e = max((n for (a, b), n in edges.items() if ME not in (a, b)), default=1)
        for (a, b), n in edges.items():
            if a in ids and b in ids and n >= 3:
                links.append({"source": a, "target": b, "value": n, "kind": "group",
                              "lineStyle": {"width": 0.3 + 3 * n / max_e, "opacity": 0.25, "type": "dashed"}})
        return {"nodes": nodes, "links": links,
                "categories": [{"name": c} for c in categories] + [{"name": "Ich"}]}

    def timeline(self, df: pd.DataFrame, top: int = 8, ids: list[str] | None = None,
                 freq: str = "M") -> dict:
        freq = FREQS.get(freq, "M")
        direct = df[~df["is_group"]]
        if direct.empty:
            return {"periods": [], "series": []}
        if not ids:
            ids = [p["id"] for p in self.people(df) if p["total"] > 0][:top]
        naive = direct["dt"].dt.tz_localize(None)
        periods = pd.period_range(naive.min().to_period(freq), naive.max().to_period(freq), freq=freq)
        sub = direct[direct["chat_id"].isin(ids)]
        counts = (sub.assign(m=sub["dt"].dt.tz_localize(None).dt.to_period(freq))
                  .groupby(["chat_id", "m"]).size())
        series = []
        for pid in ids:
            vals = counts.get(pid, pd.Series(dtype=int)) if pid in counts.index.get_level_values(0) else pd.Series(dtype=int)
            series.append({"id": pid, "name": self.name(pid),
                           "data": [int(vals.get(p, 0)) for p in periods]})
        return {"periods": [period_label(p) for p in periods], "series": series}

    # ----------------------------------------------------------------- messages
    def messages(self, df: pd.DataFrame, pid: str, period: str, freq: str = "M") -> dict:
        """The direct chat with a person in one period of a chart. ValueError if the period is invalid."""
        p = pd.Period(period, freq=FREQS.get(freq, "M"))
        chat = df[(df["chat_id"] == pid) & ~df["is_group"]]
        local = chat["dt"].dt.tz_localize(None)
        chat = chat[(local >= p.start_time) & (local < (p + 1).start_time)]
        return {"id": pid, "name": self.name(pid), "messages": [
            {"date": r.dt.strftime("%Y-%m-%d"), "time": r.dt.strftime("%H:%M"), "from_me": bool(r.from_me),
             "kind": r.kind, "text": r.text if isinstance(r.text, str) else None}  # media: NaN
            for r in chat[["dt", "from_me", "kind", "text"]].itertuples(index=False)]}

    # --------------------------------------------------------------- mood timeline
    def mood_timeline(self, df: pd.DataFrame, pid: str, freq: str = "M") -> dict:
        """Per period: message counts by polarity and net mood (me / them / both).

        The period axis spans the whole (filtered) dataset, not just this chat, so phases
        without any contact show up as gaps.
        """
        freq = FREQS.get(freq, "M")
        if df.empty:
            return {"periods": []}
        naive_all = df["dt"].dt.tz_localize(None)
        periods = pd.period_range(naive_all.min().to_period(freq), naive_all.max().to_period(freq), freq=freq)
        chat = df[(df["chat_id"] == pid) & ~df["is_group"]]
        grp = df[df["is_group"] & (df["sender_id"] == pid)]
        c = chat.assign(p=chat["dt"].dt.tz_localize(None).dt.to_period(freq))
        g = grp.assign(p=grp["dt"].dt.tz_localize(None).dt.to_period(freq))
        cnt = c.groupby(["p", "pol"]).size()
        net = c.groupby("p")["pol"].agg(["mean", "size"])
        net_me = c[c["from_me"]].groupby("p")["pol"].agg(["mean", "size"])
        net_them = c[~c["from_me"]].groupby("p")["pol"].agg(["mean", "size"])
        gcnt = g.groupby("p").size()
        min_n = 3

        def val(frame, p):
            if p in frame.index and frame.loc[p, "size"] >= min_n:
                return round(float(frame.loc[p, "mean"]), 3)
            return None

        return {
            "freq": freq[0],
            "periods": [period_label(p) for p in periods],
            "pos": [int(cnt.get((p, 1), 0)) for p in periods],
            "neu": [int(cnt.get((p, 0), 0)) for p in periods],
            "neg": [int(cnt.get((p, -1), 0)) for p in periods],
            "net": [val(net, p) for p in periods],
            "net_me": [val(net_me, p) for p in periods],
            "net_them": [val(net_them, p) for p in periods],
            "group": [int(gcnt.get(p, 0)) for p in periods],
            # share of each emotion among the emotional messages of the period (None if < 5)
            "emotions": _emotion_series(c, periods),
        }

    # ------------------------------------------------------------------- person
    def person(self, df: pd.DataFrame, pid: str) -> dict:
        direct = df[(df["chat_id"] == pid) & ~df["is_group"]]
        in_groups = df[df["is_group"] & (df["sender_id"] == pid)]
        info = next((p for p in self.people(df) if p["id"] == pid), None)
        res: dict = {"id": pid, "name": self.name(pid), "stats": info,
                     "sentiment_method": self.sentiment_method, "annotation": self.annotation}
        if not direct.empty:
            m = direct.assign(m=direct["dt"].dt.tz_localize(None).dt.to_period("M"))
            months = pd.period_range(m["m"].min(), m["m"].max(), freq="M")
            by = m.groupby(["m", "from_me"]).size()
            res["monthly"] = {
                "months": [str(x) for x in months],
                "me": [int(by.get((x, True), 0)) for x in months],
                "them": [int(by.get((x, False), 0)) for x in months],
            }
            hw = direct.groupby([direct["dt"].dt.day_of_week, direct["dt"].dt.hour]).size()
            res["heatmap"] = [[int(h), int(d), int(n)] for (d, h), n in hw.items()]
            mine, theirs = self._response_times(direct)
            res["response"] = {
                "me": _quantiles(mine), "them": _quantiles(theirs),
            }
            res["kinds"] = {
                "me": direct[direct["from_me"]]["kind"].value_counts().to_dict(),
                "them": direct[~direct["from_me"]]["kind"].value_counts().to_dict(),
            }
            res["emojis"] = {
                "me": _top(EMOJI_RE.findall(" ".join(direct.loc[direct["from_me"], "text"].dropna())), 12),
                "them": _top(EMOJI_RE.findall(" ".join(direct.loc[~direct["from_me"], "text"].dropna())), 12),
            }
            words = [w.lower() for w in WORD_RE.findall(" ".join(direct["text"].dropna()))]
            res["emotion_profile"] = {
                "me": _emotion_profile(direct[direct["from_me"]]),
                "them": _emotion_profile(direct[~direct["from_me"]]),
            }
            res["emotion_examples"] = _emotion_examples(direct)
            res["words"] = _top([w for w in words if w not in STOPWORDS], 25)
            days = pd.Series(sorted(direct["dt"].dt.date.unique()))
            res["longest_streak_days"] = _longest_streak(days)
        if not in_groups.empty:
            res["groups"] = (in_groups.groupby("chat_id").size().sort_values(ascending=False)
                             .rename(index=lambda c: self.chats[c][0]).to_dict())
        return res


def _mood(msgs: pd.DataFrame, prefix_only_them: bool = False) -> dict:
    """Net mood = (positive - negative) / all messages, in [-1, 1]."""
    if msgs.empty:
        return {"mood": None, "mood_me": None, "mood_them": None, "pos": 0, "neg": 0}
    me = msgs[msgs["from_me"]]
    them = msgs[~msgs["from_me"]]
    m = lambda x: round(float(x["pol"].mean()), 3) if len(x) >= 5 else None  # noqa: E731
    return {
        "mood": m(msgs), "mood_me": None if prefix_only_them else m(me), "mood_them": m(them),
        "pos": int((msgs["pol"] > 0).sum()), "neg": int((msgs["pol"] < 0).sum()),
    }


def _emotion_profile(msgs: pd.DataFrame) -> dict:
    """% of messages expressing each emotion (weights: a message with two emotions counts half each)."""
    n = len(msgs)
    if not n:
        return {}
    return {e: round(100 * float(msgs["e_" + e].sum()) / n, 2) for e in EMOTIONS}


def _top_emotions(msgs: pd.DataFrame, k: int = 3) -> list[list]:
    prof = _emotion_profile(msgs)
    return [[e, v] for e, v in sorted(prof.items(), key=lambda x: -x[1])[:k] if v >= 0.5]


def _emotion_series(c: pd.DataFrame, periods) -> dict:
    cols = ["e_" + e for e in EMOTIONS]
    if c.empty:
        return {e: [None] * len(periods) for e in EMOTIONS}
    sums = c.groupby("p")[cols].sum()
    n_emo = c[c["has_emo"]].groupby("p").size()
    out = {}
    for e in EMOTIONS:
        vals = []
        for p in periods:
            if p in sums.index and n_emo.get(p, 0) >= 5:
                tot = float(sums.loc[p].sum()) or 1.0
                vals.append(round(100 * float(sums.loc[p, "e_" + e]) / tot, 1))
            else:
                vals.append(None)
        out[e] = vals
    return out


def _emotion_examples(direct: pd.DataFrame, k: int = 4) -> dict:
    """A few recent example messages per emotion and side, to judge the classifier."""
    out = {}
    for e in EMOTIONS:
        col = "e_" + e
        hits = direct[direct[col] >= 0.5].sort_values("ts", ascending=False)
        out[e] = {
            side: [{"id": int(r.id), "date": r.dt.date().isoformat(), "text": r.text[:200]}
                   for r in grp.head(40).sample(min(k, len(grp.head(40))), random_state=1)
                   .sort_values("ts", ascending=False).itertuples()]
            for side, grp in (("me", hits[hits["from_me"]]), ("them", hits[~hits["from_me"]]))
        }
    return out


def _quantiles(vals: list[float]) -> dict | None:
    if not vals:
        return None
    s = pd.Series(vals)
    return {"median": round(float(s.median()), 1), "p25": round(float(s.quantile(0.25)), 1),
            "p75": round(float(s.quantile(0.75)), 1), "n": int(len(s))}


def _top(items, n) -> list[list]:
    return [[k, v] for k, v in Counter(items).most_common(n)]


def _longest_streak(days: pd.Series) -> int:
    if days.empty:
        return 0
    best = cur = 1
    for a, b in zip(days, days[1:]):
        cur = cur + 1 if (b - a).days == 1 else 1
        best = max(best, cur)
    return best
