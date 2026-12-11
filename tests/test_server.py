import pytest
from fastapi.testclient import TestClient

from server import app, rooms


@pytest.fixture
def client():
    rooms.clear()
    return TestClient(app)


def make_room(client, names=("Luke", "Sam", "Jordan", "Alex")):
    host = client.post("/api/rooms", json={"name": names[0]}).json()
    tokens = [host["token"]]
    for n in names[1:]:
        r = client.post(f"/api/rooms/{host['code']}/join", json={"name": n})
        assert r.status_code == 200, r.text
        tokens.append(r.json()["token"])
    return host["code"], tokens


def latest(ws):
    msg = ws.receive_json()
    assert msg["kind"] == "room"
    return msg


def test_join_rules(client):
    code, _ = make_room(client)
    assert client.post(f"/api/rooms/{code}/join", json={"name": "Fifth"}).status_code == 400  # full
    assert client.get("/api/rooms/NOPE1").status_code == 404
    code2, _ = make_room(client, ("A", "B"))
    r = client.post(f"/api/rooms/{code2}/join", json={"name": "b"})
    assert "already has that name" in r.json()["detail"]
    info = client.get(f"/api/rooms/{code2.lower()}").json()  # codes aren't case sensitive
    assert info["host"] == "A" and info["players"] == ["A", "B"]


def test_four_devices_play_and_only_see_their_own_cards(client):
    code, tokens = make_room(client)
    socks = [client.websocket_connect(f"/ws/{code}?token={t}") for t in tokens]
    conns = [s.__enter__() for s in socks]
    try:
        # each connection triggers a broadcast to everyone already connected
        for i, ws in enumerate(conns):
            for _ in range(len(conns) - i):
                view = latest(ws)
        assert view["you"] == 3 and all(p["online"] for p in view["players"])

        # only the host can start
        conns[1].send_json({"kind": "start"})
        assert conns[1].receive_json()["kind"] == "error"

        conns[0].send_json({"kind": "start"})
        views = [latest(ws) for ws in conns]
        assert all(v["game"]["phase"] == "setup" for v in views)

        # setup through the live connection, each device moving for itself
        while views[0]["game"]["phase"] == "setup":
            g = views[0]["game"]
            me = g["active"]
            mine = views[me]["game"]["legal"]
            if g["stage"] == "settlement":
                action = {"type": "place_settlement", "vertex": mine["settlements"][0]}
            else:
                action = {"type": "place_road", "edge": mine["roads"][0]}
            conns[me].send_json({"kind": "action", "action": action})
            views = [latest(ws) for ws in conns]

        for i, v in enumerate(views):
            for p in v["game"]["players"]:
                assert (p["hand"] is not None) == (p["id"] == i)

        # a move out of turn goes back only to the device that tried it
        conns[2].send_json({"kind": "action", "action": {"type": "roll"}})
        err = conns[2].receive_json()
        assert err["kind"] == "error" and "not your turn" in err["message"]
    finally:
        for s in socks:
            s.__exit__(None, None, None)


def test_reconnect_with_saved_token(client):
    code, tokens = make_room(client, ("Luke", "Sam"))
    with client.websocket_connect(f"/ws/{code}?token={tokens[1]}") as ws:
        assert latest(ws)["you"] == 1
    with client.websocket_connect(f"/ws/{code}?token={tokens[1]}") as ws:
        assert latest(ws)["you"] == 1
    with client.websocket_connect(f"/ws/{code}?token=wrong") as ws:
        assert ws.receive_json()["kind"] == "gone"


def test_host_can_shuffle_and_remove_before_start(client):
    code, tokens = make_room(client, ("Luke", "Sam", "Jordan"))
    with client.websocket_connect(f"/ws/{code}?token={tokens[0]}") as host:
        first = latest(host)["board"]["seed"]
        host.send_json({"kind": "shuffle"})
        assert latest(host)["board"]["seed"] != first
        host.send_json({"kind": "remove", "seat": 1})
        assert [p["name"] for p in latest(host)["players"]] == ["Luke", "Jordan"]
    with client.websocket_connect(f"/ws/{code}?token={tokens[1]}") as removed:
        assert removed.receive_json()["kind"] == "gone"


def test_six_player_room(client):
    host = client.post("/api/rooms", json={"name": "P1", "variant": "big", "turn_rule": "paired"}).json()
    for i in range(2, 7):
        r = client.post(f"/api/rooms/{host['code']}/join", json={"name": f"P{i}"})
        assert r.status_code == 200, r.text
    assert client.post(f"/api/rooms/{host['code']}/join", json={"name": "P7"}).status_code == 400
    info = client.get(f"/api/rooms/{host['code']}").json()
    assert info["variant"] == "big" and info["max_players"] == 6 and info["full"]
    with client.websocket_connect(f"/ws/{host['code']}?token={host['token']}") as ws:
        view = latest(ws)
        assert len(view["board"]["tiles"]) == 30
        ws.send_json({"kind": "start"})
        game = latest(ws)["game"]
        assert game["variant"] == "big" and game["turn_rule"] == "paired" and len(game["players"]) == 6


def test_bad_game_type_rejected(client):
    assert client.post("/api/rooms", json={"name": "A", "variant": "huge"}).status_code == 400


def test_cities_and_knights_room(client):
    host = client.post("/api/rooms", json={"name": "A", "ck": True}).json()
    client.post(f"/api/rooms/{host['code']}/join", json={"name": "B"})
    assert client.get(f"/api/rooms/{host['code']}").json()["ck"] is True
    with client.websocket_connect(f"/ws/{host['code']}?token={host['token']}") as ws:
        latest(ws)
        ws.send_json({"kind": "start"})
        game = latest(ws)["game"]
        assert game["ck"] is True and game["win_points"] == 13
        assert "paper" in game["players"][0]["hand"]
        assert game["players"][1]["progress"] is None  # other players' progress cards are hidden
