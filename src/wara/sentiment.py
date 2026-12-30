"""Message sentiment: score in [-1, 1] per message.

Two methods:

* ``lexicon`` (default, offline, no dependencies, fast): the emotion lexicon in
  ``lexicon.py`` (Swiss German spelling normalization, emojis, laughter, negations).
  Crude but transparent; emojis carry a lot of signal in chats.
* ``transformer`` (optional, ``pip install -e '.[sentiment]'``): the multilingual
  ``cardiffnlp/twitter-xlm-roberta-base-sentiment`` model, run locally. Much better on
  real language, slow on CPU (~100-300 msgs/s). Results are cached in the ``sentiment``
  table by ``wara sentiment --method transformer``.

Nothing is ever sent to an external service.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .lexicon import analyze

POS_THRESHOLD = 0.2   # score > this -> positive
NEG_THRESHOLD = -0.2  # score < this -> negative


def lexicon_score(text) -> float:
    """Valence in [-1, 1] from the Swiss German / German / English lexicon (see lexicon.py)."""
    return analyze(text)[0]


# ------------------------------------------------------------------ cache table
SCHEMA = "CREATE TABLE IF NOT EXISTS sentiment(message_id INTEGER PRIMARY KEY, score REAL NOT NULL, method TEXT)"


def load_cached(db_path: str | Path) -> dict[int, float]:
    con = sqlite3.connect(db_path)
    con.execute(SCHEMA)
    out = dict(con.execute("SELECT message_id, score FROM sentiment").fetchall())
    con.close()
    return out


def compute_transformer(db_path: str | Path, batch_size: int = 64, limit: int | None = None,
                        model: str = "cardiffnlp/twitter-xlm-roberta-base-sentiment") -> int:
    """Score all text messages without a cached transformer score. Returns count."""
    try:
        from transformers import pipeline  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise SystemExit("transformers not installed: pip install -e '.[sentiment]'") from e
    con = sqlite3.connect(db_path)
    con.execute(SCHEMA)
    rows = con.execute(
        "SELECT m.id, m.text FROM messages m LEFT JOIN sentiment s ON s.message_id = m.id "
        "WHERE m.text IS NOT NULL AND (s.method IS NULL OR s.method != 'transformer')"
        + (f" LIMIT {int(limit)}" if limit else "")
    ).fetchall()
    clf = pipeline("sentiment-analysis", model=model, tokenizer=model, top_k=None, truncation=True)
    done = 0
    for i in range(0, len(rows), batch_size):
        chunk = rows[i:i + batch_size]
        preds = clf([t[:512] for _, t in chunk], batch_size=batch_size)
        vals = []
        for (mid, _), pred in zip(chunk, preds):
            p = {d["label"].lower(): d["score"] for d in pred}
            score = p.get("positive", 0.0) - p.get("negative", 0.0)
            vals.append((mid, round(score, 3), "transformer"))
        con.executemany("INSERT OR REPLACE INTO sentiment VALUES(?,?,?)", vals)
        con.commit()
        done += len(chunk)
        print(f"\r{done}/{len(rows)}", end="", flush=True)
    print()
    con.close()
    return done
