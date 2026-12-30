import pytest

from wara.cli import main
from wara.server import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    main(["demo", "--out", str(d)])
    return create_app(d / "demo.db").test_client()


def test_every_label_is_counted_immediately(client):
    ids = []
    for i in range(12):
        nxt = client.get("/api/train/next?mode=random").get_json()
        mid = nxt["message"]["id"]
        assert mid not in ids, "already labelled message offered again"
        ids.append(mid)
        emotions = ["freude"] if i % 3 == 0 else ["wut"] if i % 3 == 1 else []
        res = client.post("/api/train/label", json={"id": mid, "emotions": emotions, "valence": None}).get_json()
        assert res["stats"]["n"] == i + 1            # progress comes back with the save
    stats = client.get("/api/train/stats").get_json()
    assert stats["n"] == 12
    assert stats["emotions"]["freude"] == 4 and stats["emotions"]["wut"] == 4
    assert stats["valence"] == {"1": 4, "-1": 4, "0": 4}   # inferred from emotions
    assert stats["recent"][0]["id"] == ids[-1]


def test_relabel_and_delete(client):
    mid = client.get("/api/train/next").get_json()["message"]["id"]
    n0 = client.get("/api/train/stats").get_json()["n"]
    client.post("/api/train/label", json={"id": mid, "emotions": ["sorge"], "valence": -1})
    res = client.post("/api/train/label", json={"id": mid, "emotions": ["humor"], "valence": 1}).get_json()
    assert res["stats"]["n"] == n0 + 1               # re-rating replaces, doesn't duplicate
    assert client.get(f"/api/train/message/{mid}").get_json()["label"]["emotions"] == ["humor"]
    assert client.delete(f"/api/train/label/{mid}").get_json()["stats"]["n"] == n0


def test_fit_requires_minimum(client):
    res = client.post("/api/train/fit").get_json()
    assert res["ok"] is False and "30" in res["reason"]



def test_media_label_does_not_break_progress(client):
    """Regression: a rated image/sticker (text NULL) made /stats fail, freezing the progress panel."""
    import sqlite3

    db = client.application.config["WARA_DB"]
    mid = sqlite3.connect(db).execute("SELECT id FROM messages WHERE text IS NULL LIMIT 1").fetchone()[0]
    assert client.post("/api/train/label", json={"id": mid, "emotions": [], "valence": 0}).status_code == 200
    stats = client.get("/api/train/stats").get_json()
    assert stats["recent"][0]["text"] == "[Medien]"
