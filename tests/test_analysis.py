from datetime import date

import pytest

from wara.analysis import Analyzer
from wara.cli import main
from wara.server import create_app


@pytest.fixture(scope="module")
def analyzer(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    main(["demo", "--out", str(d)])
    return Analyzer(d / "demo.db")


@pytest.fixture(scope="module")
def client(analyzer):
    return create_app(analyzer.db_path).test_client()


def test_people_and_dedupe(analyzer):
    df = analyzer.frame()
    people = {p["name"]: p for p in analyzer.people(df)}
    assert people["Lena Brunner"]["score"] == max(p["score"] for p in people.values())
    assert people["Mama"]["init_me"] < 0.4          # mum starts most conversations
    assert people["Simon Graf"]["total"] > 0         # iOS-only chat imported
    assert people["Claudia Steiner"]["total"] == 0   # group-only person
    # Nina exists on Android and iOS: the iOS copy must be fully deduplicated
    import sqlite3
    con = sqlite3.connect(analyzer.db_path)
    assert con.execute("SELECT COUNT(*) FROM messages WHERE chat_id='41791110008' AND source='ios-txt'").fetchone()[0] == 0


def test_mood_timeline_shows_conflict(analyzer):
    df = analyzer.frame()
    t = analyzer.mood_timeline(df, "41791110001", "M")
    net = dict(zip(t["periods"], t["net"]))
    assert net["2024-03"] < net["2023-06"] - 0.2     # conflict phase with Lena
    marco = dict(zip(*[analyzer.mood_timeline(df, "41791110005", "M")[k] for k in ("periods", "pos")]))
    assert marco["2023-12"] < 20                      # (almost) no contact during the falling-out


def test_endpoints(analyzer):
    df = analyzer.frame("2025-01-01", "2025-12-31")
    assert analyzer.network(df)["nodes"][0]["id"] == "me"
    assert analyzer.person(df, "41791110002")["heatmap"]
    assert analyzer.timeline(df)["series"]


def test_timeline_endpoint_takes_any_persons(client):
    ranked = [p["id"] for p in client.get("/api/people").json if p["total"] > 0]
    chosen = [ranked[-1], ranked[0]]                 # least important person included
    res = client.get("/api/timeline", query_string={"id": chosen}).json
    assert [s["id"] for s in res["series"]] == chosen
    assert all(sum(s["data"]) > 0 for s in res["series"])
    # ids of TXT-only persons are display names and may contain commas
    res = client.get("/api/timeline", query_string={"id": ["name:Muster, Anna"]}).json
    assert [s["id"] for s in res["series"]] == ["name:Muster, Anna"]


@pytest.mark.parametrize("freq", ["W", "M", "Q"])
def test_messages_match_the_charts(client, freq):
    pid = "41791110001"
    mood = client.get(f"/api/mood/{pid}", query_string={"freq": freq}).json
    i = len(mood["periods"]) // 2
    query = {"id": pid, "freq": freq, "period": mood["periods"][i]}
    msgs = client.get("/api/messages", query_string=query).json["messages"]
    assert len(msgs) == mood["pos"][i] + mood["neu"][i] + mood["neg"][i] > 0
    assert [m["date"] + m["time"] for m in msgs] == sorted(m["date"] + m["time"] for m in msgs)
    assert client.get("/api/messages", query_string={**query, "period": "x"}).status_code == 400
    assert client.get("/api/messages", query_string={**query, "id": "x"}).status_code == 404


def test_weeks_start_on_monday(analyzer):
    t = analyzer.timeline(analyzer.frame(), ids=["41791110001"], freq="W")
    assert {date.fromisoformat(p).weekday() for p in t["periods"]} == {0}
    assert sum(t["series"][0]["data"]) == sum(analyzer.timeline(analyzer.frame(), ids=["41791110001"])["series"][0]["data"])
