import random

import pytest

from game.board import RESOURCES, generate_board
from game.engine import COSTS, Game, RuleError


def new_game(seed=1, players=("Ann", "Ben", "Cal")):
    return Game(generate_board(seed), list(players), seed=seed)


def finish_setup(g):
    """Each player takes the first legal settlement and road."""
    while g.phase == "setup":
        pid = g.current
        g.act(pid, {"type": "place_settlement", "vertex": g.legal_settlements(pid)[0]})
        g.act(pid, {"type": "place_road", "edge": g.legal_roads(pid)[0]})


def random_move(g, rng):
    """Pick a random legal move for whoever the game is waiting on. Used to fuzz the rules."""
    pid = g.active_player()
    p = g.players[pid]
    if g.stage == "settlement":
        return pid, {"type": "place_settlement", "vertex": rng.choice(g.legal_settlements(pid))}
    if g.stage in ("road", "road_building"):
        return pid, {"type": "place_road", "edge": rng.choice(g.legal_roads(pid))}
    if g.stage == "discard":
        pool = [r for r, n in p.hand.items() for _ in range(n)]
        picks = rng.sample(pool, g.discards[pid])
        return pid, {"type": "discard", "cards": {r: picks.count(r) for r in set(picks)}}
    if g.offer:
        return pid, {"type": "respond_trade", "accept": rng.random() < 0.5}
    if g.stage == "roll":
        if "knight" in p.dev and not g.dev_played and rng.random() < 0.3:
            return pid, {"type": "play_dev", "card": "knight"}
        return pid, {"type": "roll"}
    if g.stage == "robber":
        return pid, {"type": "move_robber", "tile": rng.choice([t.id for t in g.board.tiles if t.id != g.robber])}
    if g.stage == "steal":
        return pid, {"type": "steal", "victim": rng.choice(g.steal_from)}

    options = [{"type": "end_turn"}]
    if p.has(COSTS["city"]) and g.legal_cities(pid):
        options += [{"type": "place_city", "vertex": rng.choice(g.legal_cities(pid))}] * 4
    if p.has(COSTS["settlement"]) and p.pieces["settlement"] and g.legal_settlements(pid):
        options += [{"type": "place_settlement", "vertex": rng.choice(g.legal_settlements(pid))}] * 4
    if p.has(COSTS["road"]) and p.pieces["road"] and g.legal_roads(pid):
        options += [{"type": "place_road", "edge": rng.choice(g.legal_roads(pid))}] * 2
    if p.has(COSTS["dev"]) and g.deck:
        options += [{"type": "buy_dev"}] * 2
    for card in set(p.dev) - {"vp"}:
        if not g.dev_played:
            extra = {}
            if card == "year_of_plenty":
                extra = {"resources": [rng.choice(RESOURCES), rng.choice(RESOURCES)]}
            if card == "monopoly":
                extra = {"resource": rng.choice(RESOURCES)}
            options.append({"type": "play_dev", "card": card, **extra})
    for r in RESOURCES:
        if p.hand[r] >= g.trade_ratio(pid, r):
            options.append({"type": "bank_trade", "give": r, "get": rng.choice([x for x in RESOURCES if x != r])})
    have = [r for r in RESOURCES if p.hand[r]]
    if have:
        give = rng.choice(have)
        want = rng.choice([r for r in RESOURCES if r != give])
        other = rng.choice([x.id for x in g.players if x.id != pid])
        options.append({"type": "offer_trade", "to": other, "give": {give: 1}, "get": {want: 1}})
    return pid, rng.choice(options)


def check_invariants(g):
    for r in RESOURCES:
        assert g.bank[r] + sum(p.hand[r] for p in g.players) == 19, f"{r} cards went missing"
    for p in g.players:
        assert all(n >= 0 for n in p.hand.values())
        assert 0 <= p.pieces["road"] <= 15
    assert len(g.deck) + sum(len(p.dev) + len(p.new_dev) for p in g.players) + sum(
        p.knights for p in g.players
    ) <= 25


# ---------------------------------------------------------------- setup


def test_setup_order_is_snake():
    g = new_game(players=("A", "B", "C", "D"))
    order = []
    while g.phase == "setup":
        order.append(g.current)
        pid = g.current
        g.act(pid, {"type": "place_settlement", "vertex": g.legal_settlements(pid)[0]})
        g.act(pid, {"type": "place_road", "edge": g.legal_roads(pid)[0]})
    assert order == [0, 1, 2, 3, 3, 2, 1, 0]
    assert g.stage == "roll" and g.current == 0


def test_second_settlement_pays_out():
    g = new_game()
    finish_setup(g)
    for p in g.players:
        # first round gives nothing, second gives one card per adjacent non-desert tile
        assert 0 < p.cards() <= 3


def test_distance_rule():
    g = new_game()
    g.act(0, {"type": "place_settlement", "vertex": 0})
    g.act(0, {"type": "place_road", "edge": g.legal_roads(0)[0]})
    neighbor = g.board.vertices[0].neighbors[0]
    with pytest.raises(RuleError):
        g.act(1, {"type": "place_settlement", "vertex": neighbor})


def test_wrong_player_rejected():
    g = new_game()
    with pytest.raises(RuleError, match="not your turn"):
        g.act(1, {"type": "place_settlement", "vertex": 10})


# ---------------------------------------------------------------- play


def test_cannot_build_before_rolling():
    g = new_game()
    finish_setup(g)
    with pytest.raises(RuleError, match="Roll"):
        g.act(0, {"type": "end_turn"})


def test_seven_makes_big_hands_discard():
    g = new_game()
    finish_setup(g)
    g.players[1].hand = {"wood": 5, "brick": 4, "sheep": 0, "wheat": 0, "ore": 0}
    g.bank["wood"] -= 5
    g.bank["brick"] -= 4
    dice = iter([3, 4])  # force a 7
    g.rng.randint = lambda a, b: next(dice)
    g.act(0, {"type": "roll"})
    assert g.stage == "discard" and g.discards == {1: 4}
    with pytest.raises(RuleError):
        g.act(1, {"type": "discard", "cards": {"wood": 3}})
    g.act(1, {"type": "discard", "cards": {"wood": 2, "brick": 2}})
    assert g.stage == "robber"
    assert g.players[1].cards() == 5


def test_longest_road_needs_five():
    g = new_game()
    g.phase, g.stage = "play", "main"  # skip setup: empty board, one settlement in the middle
    center = g.board.tiles[9].vertices[0]
    g.buildings[center] = {"player": 0, "type": "settlement"}
    g.players[0].hand.update(wood=10, brick=10)
    g.bank.update(wood=9, brick=9)

    def extend():  # pick the road that makes the chain longest
        def length_with(e):
            g.roads[e] = 0
            n = g.road_length(0)
            del g.roads[e]
            return n
        return max(g.legal_roads(0), key=length_with)

    for _ in range(4):
        g.act(0, {"type": "place_road", "edge": extend()})
    assert g.road_length(0) == 4 and g.longest_road is None
    g.act(0, {"type": "place_road", "edge": extend()})
    assert g.road_length(0) == 5 and g.longest_road == 0
    assert g.points(0) == 3


def test_opponent_settlement_breaks_road():
    g = new_game()
    g.phase, g.stage = "play", "main"
    path = [g.board.tiles[9].vertices[0]]
    while len(path) < 7:  # walk 6 edges along unique vertices
        nxt = next(n for n in g.board.vertices[path[-1]].neighbors if n not in path)
        path.append(nxt)
    for a, b in zip(path, path[1:]):
        edge = next(e for e in g.board.vertices[a].edges if b in (g.board.edges[e].a, g.board.edges[e].b))
        g.roads[edge] = 0
    assert g.road_length(0) == 6
    g.buildings[path[3]] = {"player": 1, "type": "settlement"}
    assert g.road_length(0) == 3


def test_port_ratio():
    g = new_game()
    port = g.board.ports[0]
    g.buildings[port.vertices[0]] = {"player": 0, "type": "settlement"}
    expected = 3 if port.kind == "any" else 2
    resource = "wood" if port.kind == "any" else port.kind
    assert g.trade_ratio(0, resource) == expected


def test_dev_card_not_playable_same_turn():
    g = new_game()
    finish_setup(g)
    g.stage = "main"
    g.players[0].hand.update(sheep=1, wheat=1, ore=1)
    g.deck.append("knight")
    g.act(0, {"type": "buy_dev"})
    with pytest.raises(RuleError, match="bought it this turn"):
        g.act(0, {"type": "play_dev", "card": "knight"})


# ---------------------------------------------------------------- fuzz


@pytest.mark.parametrize("seed", range(30))
def test_random_games_finish_without_breaking_rules(seed):
    rng = random.Random(seed)
    g = new_game(seed, players=("A", "B", "C", "D")[: 3 + seed % 2])
    for _ in range(20000):
        if g.phase == "over":
            break
        pid, action = random_move(g, rng)
        try:
            g.act(pid, action)
        except RuleError:
            pass  # random trades/robber picks may be refused; the state must stay valid
        check_invariants(g)
    assert g.phase == "over", "game never ended"
    assert g.points(g.winner) >= 10
    g.to_dict()  # serializable at the end


def test_viewer_only_sees_own_cards():
    g = new_game()
    finish_setup(g)
    g.players[1].new_dev.append("vp")
    view = g.to_dict(viewer=0)
    assert view["players"][0]["hand"] is not None
    assert view["players"][1]["hand"] is None and view["players"][1]["dev"] is None
    assert view["players"][1]["cards"] == g.players[1].cards()
    assert view["players"][1]["points"] == g.points(1) - 1  # hidden victory point
    assert g.to_dict(viewer=1)["players"][1]["points"] == g.points(1)
    # only the player whose move it is gets the clickable spots
    assert g.to_dict(viewer=1)["legal"]["settlements"] == []
