"""Human-in-the-loop training: label messages, learn from the labels, feed results into the analysis.

How labels flow into the analysis (precedence, highest first)::

    1. human label            (table ``labels``; keyed by the message's dedupe key, so labels
                               survive a re-import into a fresh database)
    2. trained model          (table ``model_pred``, written by ``fit_and_apply``) – only for the
                               parts (valence / each emotion) where the model beat the lexicon in
                               cross-validation
    3. transformer valence    (table ``sentiment``, optional)
    4. lexicon                (lexicon.py)

The model: TF-IDF over character n-grams of the *normalized* text (robust against Swiss German
spelling variants) + the lexicon's outputs as extra features (so the lexicon acts as a prior
and the model learns corrections). Logistic regression for valence (3 classes) and one binary
classifier per emotion that has enough examples.
"""

from __future__ import annotations

import json
import pickle
import random
import sqlite3
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .lexicon import EMOTIONS, analyze, normalize
from .sentiment import NEG_THRESHOLD, POS_THRESHOLD
from .store import ME

MIN_LABELS = 30          # minimum labelled text messages before a model is trained
MIN_CLASS = 8            # minimum positives (and negatives) to train a classifier for one emotion
CONTEXT_BEFORE = 4
CONTEXT_AFTER = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS labels(
  dedupe TEXT PRIMARY KEY,         -- messages.dedupe: stable across re-imports
  emotions TEXT NOT NULL,          -- JSON list of emotion keys
  valence INTEGER NOT NULL,        -- -1 / 0 / 1
  irony INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS model_pred(
  message_id INTEGER PRIMARY KEY, valence REAL, emotions TEXT);
"""


def connect(db_path) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA)
    return con


def model_path(db_path) -> Path:
    p = Path(db_path)
    return p.with_name(p.stem + ".model.pkl")


# ------------------------------------------------------------------------ labels
def save_label(db_path, message_id: int, emotions: list[str], valence: int | None, irony: bool = False) -> dict:
    emotions = [e for e in emotions if e in EMOTIONS]
    if valence is None:  # infer from emotions
        from .lexicon import VALENCE
        v = sum(VALENCE[e] for e in emotions)
        valence = 1 if v > 0.2 else -1 if v < -0.2 else 0
    con = connect(db_path)
    row = con.execute("SELECT dedupe FROM messages WHERE id=?", (message_id,)).fetchone()
    if not row:
        con.close()
        raise KeyError(message_id)
    con.execute("INSERT OR REPLACE INTO labels VALUES(?,?,?,?,?)",
                (row[0], json.dumps(emotions), int(valence), int(bool(irony)), time.time()))
    con.commit()
    con.close()
    return {"id": message_id, "emotions": emotions, "valence": valence, "irony": bool(irony)}


def delete_label(db_path, message_id: int) -> None:
    con = connect(db_path)
    con.execute("DELETE FROM labels WHERE dedupe=(SELECT dedupe FROM messages WHERE id=?)", (message_id,))
    con.commit()
    con.close()


def labelled_frame(db_path) -> pd.DataFrame:
    con = connect(db_path)
    df = pd.read_sql_query(
        "SELECT m.id, m.text, m.sender_id, m.chat_id, l.emotions, l.valence, l.irony, l.created "
        "FROM labels l JOIN messages m ON m.dedupe = l.dedupe ORDER BY l.created", con)
    con.close()
    df["emotions"] = df["emotions"].map(json.loads)
    return df


def export_labels(db_path, out: str | Path) -> int:
    con = connect(db_path)
    rows = con.execute("SELECT dedupe, emotions, valence, irony, created FROM labels").fetchall()
    con.close()
    data = [{"dedupe": d, "emotions": json.loads(e), "valence": v, "irony": bool(i), "created": c}
            for d, e, v, i, c in rows]
    Path(out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(data)


def import_labels(db_path, src: str | Path) -> int:
    data = json.loads(Path(src).read_text(encoding="utf-8"))
    con = connect(db_path)
    con.executemany("INSERT OR REPLACE INTO labels VALUES(?,?,?,?,?)",
                    [(d["dedupe"], json.dumps(d["emotions"]), d["valence"], int(d.get("irony", 0)),
                      d.get("created", time.time())) for d in data])
    con.commit()
    con.close()
    return len(data)


# ---------------------------------------------------------------------- sampling
def _message(con, mid: int, names: dict) -> dict | None:
    r = con.execute(
        "SELECT m.id, m.chat_id, m.sender_id, m.ts, m.kind, m.text, c.name, c.is_group "
        "FROM messages m JOIN chats c ON c.id = m.chat_id WHERE m.id=?", (mid,)).fetchone()
    if not r:
        return None
    return {"id": r[0], "chat_id": r[1], "sender": "Ich" if r[2] == ME else names.get(r[2], r[2]),
            "from_me": r[2] == ME, "ts": r[3], "kind": r[4], "text": r[5], "chat": r[6], "is_group": bool(r[7])}


def message_with_context(db_path, mid: int) -> dict | None:
    con = connect(db_path)
    names = dict(con.execute("SELECT id, name FROM persons").fetchall())
    msg = _message(con, mid, names)
    if not msg:
        con.close()
        return None
    before = con.execute("SELECT id FROM messages WHERE chat_id=? AND (ts<? OR (ts=? AND id<?)) "
                         "ORDER BY ts DESC, id DESC LIMIT ?",
                         (msg["chat_id"], msg["ts"], msg["ts"], mid, CONTEXT_BEFORE)).fetchall()
    after = con.execute("SELECT id FROM messages WHERE chat_id=? AND (ts>? OR (ts=? AND id>?)) "
                        "ORDER BY ts, id LIMIT ?",
                        (msg["chat_id"], msg["ts"], msg["ts"], mid, CONTEXT_AFTER)).fetchall()
    ctx = [_message(con, i, names) for (i,) in reversed(before)] + [msg] + [_message(con, i, names) for (i,) in after]
    lab = con.execute("SELECT emotions, valence, irony FROM labels WHERE dedupe=(SELECT dedupe FROM messages WHERE id=?)",
                      (mid,)).fetchone()
    pred = con.execute("SELECT valence, emotions FROM model_pred WHERE message_id=?", (mid,)).fetchone()
    con.close()
    lex_v, lex_e = analyze(msg["text"])
    suggestion = {"source": "lexicon", "valence": lex_v, "emotions": sorted(lex_e, key=lex_e.get, reverse=True)}
    if pred:
        pe = json.loads(pred[1]) if pred[1] else {}
        suggestion = {"source": "model", "valence": pred[0] if pred[0] is not None else lex_v,
                      "emotions": [e for e, w in sorted(pe.items(), key=lambda x: -x[1]) if w > 0] if pe else suggestion["emotions"]}
    return {
        "message": msg, "context": ctx, "suggestion": suggestion,
        "label": {"emotions": json.loads(lab[0]), "valence": lab[1], "irony": bool(lab[2])} if lab else None,
    }


class Sampler:
    """Chooses the next message to label. Keeps a candidate frame in memory."""

    MODES = ("mixed", "random", "uncertain", "emotion")

    def __init__(self, db_path):
        self.db_path = db_path
        self.reload()

    def reload(self) -> None:
        con = connect(self.db_path)
        df = pd.read_sql_query(
            "SELECT m.id, m.chat_id, m.sender_id, m.text, m.dedupe FROM messages m "
            "WHERE m.text IS NOT NULL AND length(m.text) >= 2", con)
        preds = pd.read_sql_query("SELECT message_id AS id, valence AS model_v FROM model_pred", con)
        labelled = {d for (d,) in con.execute("SELECT dedupe FROM labels")}
        con.close()
        lex = df["text"].map(analyze)
        df["lex_v"] = [r[0] for r in lex]
        df["lex_emo"] = [max(r[1], key=r[1].get) if r[1] else None for r in lex]
        df["norm"] = df["text"].map(lambda t: normalize(t).strip())
        df = df.merge(preds, on="id", how="left")
        self.labelled_norm = set(df.loc[df["dedupe"].isin(labelled), "norm"])
        self.df = df[~df["dedupe"].isin(labelled)]

    def mark_labelled(self, mid: int) -> None:
        row = self.df[self.df["id"] == mid]
        if not row.empty:
            self.labelled_norm.add(row["norm"].iloc[0])
            self.df = self.df[self.df["id"] != mid]

    def next(self, mode: str = "mixed", emotion: str | None = None, person: str | None = None,
             side: str = "all", exclude: set[int] | None = None) -> int | None:
        df = self.df
        if person:
            df = df[(df["chat_id"] == person) | (df["sender_id"] == person)]
        if side == "me":
            df = df[df["sender_id"] == ME]
        elif side == "them":
            df = df[df["sender_id"] != ME]
        df = df[~df["norm"].isin(self.labelled_norm)]  # identical texts only once
        if exclude:
            df = df[~df["id"].isin(exclude)]
        if df.empty:
            return None
        if mode == "mixed":
            mode = random.choices(["random", "uncertain", "emotion"], [0.4, 0.3, 0.3])[0]
        if mode == "uncertain":
            v = df["model_v"].fillna(df["lex_v"])
            # close to the decision thresholds, or model and lexicon disagree in sign
            near = (v.abs().between(0.05, 0.45)) | (np.sign(df["model_v"].fillna(0)) * np.sign(df["lex_v"]) < 0)
            cand = df[near]
            df = cand if len(cand) else df
        elif mode == "emotion":
            if emotion:
                cand = df[df["lex_emo"] == emotion]
            else:
                # rarest lexicon emotion first, so rare classes get labels too
                counts = df["lex_emo"].value_counts()
                cand = df[df["lex_emo"] == counts.idxmin()] if len(counts) else df
            df = cand if len(cand) else df
        return int(df.sample(1)["id"].iloc[0])


# ------------------------------------------------------------------------- model
def _lex_features(texts) -> np.ndarray:
    rows = []
    for t in texts:
        v, e = analyze(t)
        rows.append([v, float(v > POS_THRESHOLD), float(v < NEG_THRESHOLD)] + [e.get(k, 0.0) for k in EMOTIONS])
    return np.array(rows)


def _features(vec, texts, fit: bool = False):
    from scipy.sparse import csr_matrix, hstack

    norm = [normalize(t) for t in texts]
    x_txt = vec.fit_transform(norm) if fit else vec.transform(norm)
    return hstack([x_txt, csr_matrix(_lex_features(texts) * 2.0)]).tocsr()


def _lex_valence_class(texts) -> np.ndarray:
    v = np.array([analyze(t)[0] for t in texts])
    return np.where(v > POS_THRESHOLD, 1, np.where(v < NEG_THRESHOLD, -1, 0))


def _lex_emotion(texts, emo) -> np.ndarray:
    return np.array([int(analyze(t)[1].get(emo, 0) >= 0.5) for t in texts])


def fit_and_apply(db_path, folds: int = 5) -> dict:
    """Train on all labels, evaluate against the lexicon, predict all messages. Returns metrics."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, f1_score
    from sklearn.model_selection import KFold, StratifiedKFold

    lab = labelled_frame(db_path)
    lab = lab[lab["text"].notna() & (lab["text"].str.len() > 0)]
    if len(lab) < MIN_LABELS:
        return {"ok": False, "reason": f"Mindestens {MIN_LABELS} bewertete Textnachrichten nötig (aktuell {len(lab)})."}
    texts = lab["text"].tolist()
    y_val = lab["valence"].to_numpy()

    def new_vec():
        return TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=1, sublinear_tf=True, max_features=60000)

    # scikit-learn 1.10 replaced C by alpha = 1/C
    strength = {"alpha": 0.5} if "alpha" in LogisticRegression().get_params() else {"C": 2.0}

    def new_clf():
        return LogisticRegression(max_iter=2000, class_weight="balanced", **strength)

    def cv_predict(y, stratify=True):
        """Out-of-fold predictions (vectorizer fitted per fold -> no leakage)."""
        _, counts = np.unique(y, return_counts=True)
        n_splits = min(folds, int(counts.min())) if stratify else folds
        kf = StratifiedKFold(n_splits, shuffle=True, random_state=0) if stratify else KFold(n_splits, shuffle=True, random_state=0)
        out = np.zeros_like(y)
        for tr, te in kf.split(texts, y):
            vec = new_vec()
            x_tr = _features(vec, [texts[i] for i in tr], fit=True)
            x_te = _features(vec, [texts[i] for i in te])
            out[te] = new_clf().fit(x_tr, y[tr]).predict(x_te)
        return out

    metrics: dict = {"ok": True, "n_labels": int(len(lab)), "trained_at": time.time(), "emotions": {}}

    # ---- valence
    use_valence = False
    _, val_counts = np.unique(y_val, return_counts=True)
    if len(val_counts) >= 2 and val_counts.min() >= 2:
        pred = cv_predict(y_val)
        base = _lex_valence_class(texts)
        m_f1 = f1_score(y_val, pred, average="macro")
        l_f1 = f1_score(y_val, base, average="macro")
        use_valence = m_f1 > l_f1
        metrics["valence"] = {"model_f1": round(m_f1, 3), "lexicon_f1": round(l_f1, 3),
                              "model_acc": round(accuracy_score(y_val, pred), 3),
                              "lexicon_acc": round(accuracy_score(y_val, base), 3), "used": use_valence}

    # ---- emotions (one binary classifier each)
    used_emotions = []
    for emo in EMOTIONS:
        y = np.array([int(emo in es) for es in lab["emotions"]])
        pos = int(y.sum())
        info = {"positives": pos, "used": False}
        if pos >= MIN_CLASS and len(y) - pos >= MIN_CLASS:
            pred = cv_predict(y)
            base = _lex_emotion(texts, emo)
            info.update(model_f1=round(f1_score(y, pred, zero_division=0), 3),
                        lexicon_f1=round(f1_score(y, base, zero_division=0), 3))
            info["used"] = info["model_f1"] > info["lexicon_f1"]
            if info["used"]:
                used_emotions.append(emo)
        metrics["emotions"][emo] = info

    # ---- final models on all labels, predict every text message
    vec = new_vec()
    x_all = _features(vec, texts, fit=True)
    models = {"vec": vec, "valence": None, "emotions": {}}
    if use_valence:
        models["valence"] = new_clf().fit(x_all, y_val)
    for emo in used_emotions:
        models["emotions"][emo] = new_clf().fit(x_all, np.array([int(emo in es) for es in lab["emotions"]]))
    with open(model_path(db_path), "wb") as f:
        pickle.dump({"models": models, "metrics": metrics}, f)

    con = connect(db_path)
    con.execute("DELETE FROM model_pred")
    if use_valence or used_emotions:
        rows = con.execute("SELECT id, text FROM messages WHERE text IS NOT NULL").fetchall()
        for i in range(0, len(rows), 20000):
            chunk = rows[i:i + 20000]
            x = _features(vec, [t for _, t in chunk])
            val = None
            if use_valence:
                proba = models["valence"].predict_proba(x)
                cls = list(models["valence"].classes_)
                pos = proba[:, cls.index(1)] if 1 in cls else 0
                neg = proba[:, cls.index(-1)] if -1 in cls else 0
                val = np.round(pos - neg, 3)
            emo_p = {e: models["emotions"][e].predict_proba(x)[:, 1] for e in used_emotions}
            out = []
            for j, (mid, _) in enumerate(chunk):
                emos = {e: round(float(p[j]), 3) for e, p in emo_p.items()}
                out.append((mid, None if val is None else float(val[j]), json.dumps(emos) if emos else None))
            con.executemany("INSERT INTO model_pred VALUES(?,?,?)", out)
        metrics["predicted"] = len(rows)
    con.commit()
    con.close()
    return metrics


def load_metrics(db_path) -> dict | None:
    p = model_path(db_path)
    if not p.exists():
        return None
    with open(p, "rb") as f:
        return pickle.load(f)["metrics"]


def load_overrides(db_path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(model predictions, human labels) as frames with columns id, sent, e_<emotion>...

    Model frame: emotion columns are NaN for emotions the model doesn't handle (-> lexicon stays).
    Emotion weights are normalized per message like the lexicon's.
    """
    con = connect(db_path)
    preds = pd.read_sql_query("SELECT message_id AS id, valence, emotions FROM model_pred", con)
    labels = pd.read_sql_query(
        "SELECT m.id, l.valence, l.emotions FROM labels l JOIN messages m ON m.dedupe = l.dedupe", con)
    con.close()

    def frame(df, is_label):
        out = pd.DataFrame({"id": df["id"], "sent": df["valence"].astype(float)})
        emos = df["emotions"].map(lambda s: json.loads(s) if s else None)
        for e in EMOTIONS:
            if is_label:
                out["e_" + e] = [float(e in es) / max(1, len(es)) for es in emos]
            else:
                out["e_" + e] = [(1.0 if es[e] >= 0.5 else 0.0) if es and e in es else np.nan for es in emos]
        return out

    return frame(preds, False), frame(labels, True)
