"""Local web server: JSON API + single-page UI. Binds to 127.0.0.1 only."""

from __future__ import annotations

from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from . import training
from .analysis import Analyzer
from .lexicon import EMOTIONS
from .store import Store

STATIC = Path(__file__).parent / "static"


def create_app(db_path: str | Path, tz: str = "Europe/Zurich") -> Flask:
    Store(db_path).close()  # brings databases of older versions up to date
    app = Flask(__name__, static_folder=None)
    app.config["WARA_DB"] = str(db_path)
    an = Analyzer(db_path, tz=tz)

    def df():
        return an.frame(request.args.get("start") or None, request.args.get("end") or None)

    sampler: dict = {}

    def get_sampler() -> training.Sampler:
        if "s" not in sampler:
            sampler["s"] = training.Sampler(db_path)
        return sampler["s"]

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/train")
    def train_page():
        return send_from_directory(STATIC, "train.html")

    # ------------------------------------------------------------- training API
    @app.get("/api/train/next")
    def train_next():
        a = request.args
        exclude = {int(x) for x in a.get("exclude", "").split(",") if x.isdigit()}
        mid = get_sampler().next(mode=a.get("mode", "mixed"), emotion=a.get("emotion") or None,
                                 person=a.get("person") or None, side=a.get("side", "all"), exclude=exclude)
        if mid is None:
            return jsonify({"done": True})
        return jsonify(training.message_with_context(db_path, mid))

    @app.get("/api/train/message/<int:mid>")
    def train_message(mid):
        res = training.message_with_context(db_path, mid)
        if not res:
            abort(404)
        return jsonify(res)

    def label_stats() -> dict:
        """Cheap progress numbers (no analysis) – returned after every save/delete."""
        lab = training.labelled_frame(db_path)
        recent = lab.tail(15).iloc[::-1]
        return {
            "n": int(len(lab)),
            "min_labels": training.MIN_LABELS,
            "min_class": training.MIN_CLASS,
            "valence": {str(k): int(v) for k, v in lab["valence"].value_counts().items()},
            "emotions": {e: int(sum(e in es for es in lab["emotions"])) for e in EMOTIONS},
            "irony": int(lab["irony"].sum()) if len(lab) else 0,
            # text is NaN for media messages (image, sticker) – must not crash the progress panel
            "recent": [{"id": int(r.id), "text": r.text[:120] if isinstance(r.text, str) else "[Medien]",
                        "emotions": r.emotions, "valence": int(r.valence)} for r in recent.itertuples()],
            "metrics": training.load_metrics(db_path),
        }

    @app.post("/api/train/label")
    def train_label():
        d = request.get_json(force=True)
        try:
            res = training.save_label(db_path, int(d["id"]), d.get("emotions", []), d.get("valence"),
                                      bool(d.get("irony")))
        except KeyError:
            abort(404)
        get_sampler().mark_labelled(int(d["id"]))
        return jsonify({"label": res, "stats": label_stats()})

    @app.delete("/api/train/label/<int:mid>")
    def train_unlabel(mid):
        training.delete_label(db_path, mid)
        return jsonify({"stats": label_stats()})

    @app.get("/api/train/stats")
    def train_stats():
        return jsonify(label_stats())

    @app.get("/api/train/persons")
    def train_persons():
        return jsonify([{"id": p["id"], "name": p["name"]} for p in an.people(an.frame())])

    @app.post("/api/train/fit")
    def train_fit():
        metrics = training.fit_and_apply(db_path)
        if metrics.get("ok"):
            an.reload()
            get_sampler().reload()
        return jsonify(metrics)

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC, name)

    @app.get("/api/summary")
    def summary():
        return jsonify({**an.summary(df()), "full_range": an.range(), "db": Path(db_path).name})

    @app.get("/api/people")
    def people():
        return jsonify(an.people(df()))

    @app.get("/api/network")
    def network():
        return jsonify(an.network(df(), limit=int(request.args.get("limit", 40))))

    @app.get("/api/timeline")
    def timeline():
        ids = [i for i in request.args.getlist("id") if i]  # repeated: ids like "name:A, B" contain commas
        return jsonify(an.timeline(df(), top=int(request.args.get("top", 8)), ids=ids or None,
                                   freq=request.args.get("freq", "M")))

    @app.get("/api/messages")
    def messages():
        a = request.args
        if a.get("id") not in an.persons:
            abort(404)
        try:
            return jsonify(an.messages(df(), a["id"], a.get("period", ""), freq=a.get("freq", "M")))
        except ValueError:
            abort(400)

    @app.get("/api/person/<pid>")
    def person(pid):
        if pid not in an.persons:
            abort(404)
        return jsonify(an.person(df(), pid))

    @app.get("/api/mood/<pid>")
    def mood(pid):
        if pid not in an.persons:
            abort(404)
        return jsonify(an.mood_timeline(df(), pid, freq=request.args.get("freq", "M")))

    @app.post("/api/reload")
    def reload():
        an.reload()
        return jsonify({"ok": True})

    return app
