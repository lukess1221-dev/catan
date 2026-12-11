import random

import pytest

from game.board import RESOURCES, generate_board
from game.engine import COSTS, VARIANTS, Game, RuleError


def new_game(seed=1, players=("Ann", "Ben", "Cal"), variant="base", turn_rule="special_build"):
    return Game(generate_board(seed, variant), list(players), seed=seed, turn_rule=turn_rule)


SIX = ("Ann", "Ben", "Cal", "Dee", "Eve", "Fay")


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
    if g.sub == "special":  # special build: only building and buying
        return pid, rng.choice([o for o in options if o["type"] in ("end_turn", "place_city", "place_settlement", "place_road", "buy_dev")])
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
    if have and g.sub == "own":
        give = rng.choice(have)
        want = rng.choice([r for r in RESOURCES if r != give])
        other = rng.choice([x.id for x in g.players if x.id != pid])
        options.append({"type": "offer_trade", "to": other, "give": {give: 1}, "get": {want: 1}})
    return pid, rng.choice(options)


def check_invariants(g):
    for r in RESOURCES:
        assert g.bank[r] + sum(p.hand[r] for p in g.players) == g.bank_size, f"{r} cards went missing"
    for p in g.players:
        assert all(n >= 0 for n in p.hand.values())
        assert 0 <= p.pieces["road"] <= 15
    assert len(g.deck) + sum(len(p.dev) + len(p.new_dev) for p in g.players) + sum(
        p.knights for p in g.players
    ) <= len(VARIANTS[g.variant]["deck"])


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


# ---------------------------------------------------------------- 5-6 player expansion


def play_to_main(g):
    """Finish setup and roll until the dice roller is in the build/trade step."""
    finish_setup(g)
    dice = iter([2, 3] * 50)  # always roll 5, never a 7
    g.rng.randint = lambda a, b: next(dice)
    g.act(g.current, {"type": "roll"})
    assert g.stage == "main"


def test_expansion_bank_and_deck():
    g = new_game(variant="big", players=SIX)
    assert g.bank_size == 24 and all(n == 24 for n in g.bank.values())
    assert len(g.deck) == 34 and g.deck.count("knight") == 20
    with pytest.raises(RuleError):
        new_game(variant="base", players=SIX)  # the base island tops out at 4
    with pytest.raises(RuleError):
        new_game(variant="big", players=SIX + ("Gus",))


def test_between_turn_rule_needs_five_players():
    assert new_game(variant="big", players=SIX[:4]).turn_rule is None
    assert new_game(variant="big", players=SIX[:5]).turn_rule == "special_build"


def test_special_build_phase_order_and_limits():
    g = new_game(variant="big", players=SIX)
    play_to_main(g)
    for p in g.players:  # everyone can afford a road
        p.hand.update(wood=1, brick=1)
    g.players[2].hand.update(wood=0, brick=0, sheep=0, wheat=0, ore=0)  # Cal can't build anything
    g.act(0, {"type": "end_turn"})
    assert g.sub == "special" and g.current == 1  # clockwise from the next player
    with pytest.raises(RuleError, match="special build"):
        g.act(1, {"type": "bank_trade", "give": "wood", "get": "ore"})
    with pytest.raises(RuleError):
        g.act(1, {"type": "offer_trade", "to": 0, "give": {"wood": 1}, "get": {"ore": 1}})
    g.act(1, {"type": "place_road", "edge": g.legal_roads(1)[0]})
    g.act(1, {"type": "end_turn"})
    assert g.current == 3, "Cal had nothing to build, so he's skipped"
    for pid in (3, 4, 5):
        g.act(pid, {"type": "end_turn"})
    assert g.sub == "own" and g.current == 1 and g.stage == "roll"


def test_special_build_cannot_play_dev_cards():
    g = new_game(variant="big", players=SIX[:5])
    play_to_main(g)
    g.players[1].dev.append("monopoly")
    g.players[1].hand.update(sheep=1, wheat=1, ore=1)
    g.act(0, {"type": "end_turn"})
    assert g.current == 1 and g.sub == "special"
    with pytest.raises(RuleError, match="special build"):
        g.act(1, {"type": "play_dev", "card": "monopoly", "resource": "wood"})


def test_win_waits_for_your_own_turn_after_special_build():
    g = new_game(variant="big", players=SIX)
    play_to_main(g)
    g.players[1].hand.update(sheep=1, wheat=1, ore=1)
    g.deck.append("vp")
    g.players[1].dev += ["vp"] * 9  # 2 settlements + 9 = 11 points once the card is bought
    g.act(0, {"type": "end_turn"})
    assert g.current == 1 and g.sub == "special"
    assert g.phase == "play"
    g.act(1, {"type": "buy_dev"})
    assert g.phase == "play", "no win during someone else's turn"
    while g.sub == "special":
        g.act(g.current, {"type": "end_turn"})
    assert g.phase == "over" and g.winner == 1  # wins as their turn begins


def test_paired_turn():
    g = new_game(variant="big", players=SIX, turn_rule="paired")
    play_to_main(g)
    assert g.partner() == 3  # third player to the left
    p = g.players[3]
    p.hand.update(wood=5, brick=1)
    p.dev.append("year_of_plenty")
    g.act(0, {"type": "end_turn"})
    assert g.sub == "paired" and g.current == 3 and g.stage == "main"
    with pytest.raises(RuleError):
        g.act(3, {"type": "roll"})
    with pytest.raises(RuleError, match="dice roller"):
        g.act(3, {"type": "offer_trade", "to": 0, "give": {"wood": 1}, "get": {"ore": 1}})
    g.act(3, {"type": "bank_trade", "give": "wood", "get": "ore"})  # bank trades are fine
    g.act(3, {"type": "play_dev", "card": "year_of_plenty", "resources": ["ore", "ore"]})
    assert p.hand["ore"] == 3
    g.act(3, {"type": "place_road", "edge": g.legal_roads(3)[0]})
    g.act(3, {"type": "end_turn"})
    assert g.sub == "own" and g.current == 1 and g.turn_owner == 1 and g.partner() == 4


def test_paired_partner_can_win():
    g = new_game(variant="big", players=SIX[:5], turn_rule="paired")
    play_to_main(g)
    partner = g.partner()
    g.players[partner].dev += ["vp"] * 7
    g.players[partner].hand.update(wheat=2, ore=3)
    g.act(0, {"type": "end_turn"})
    g.act(partner, {"type": "place_city", "vertex": g.legal_cities(partner)[0]})
    assert g.phase == "over" and g.winner == partner


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("rule", ["special_build", "paired"])
def test_random_expansion_games_finish(seed, rule):
    rng = random.Random(seed)
    g = new_game(seed, players=SIX[: 5 + seed % 2], variant="big", turn_rule=rule)
    for _ in range(40000):
        if g.phase == "over":
            break
        pid, action = random_move(g, rng)
        try:
            g.act(pid, action)
        except RuleError:
            pass
        check_invariants(g)
    assert g.phase == "over", "game never ended"
    assert g.points(g.winner) >= 10
    g.to_dict(viewer=0)
