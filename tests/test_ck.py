import random

import pytest

from game.board import RESOURCES, generate_board
from game.ck import BARBARIAN_TRACK, CARDS, COMMODITIES, PROGRESS_CARDS, CKGame
from game.engine import RuleError


def new_game(seed=1, players=("Ann", "Ben", "Cal"), variant="base", turn_rule="special_build"):
    return CKGame(generate_board(seed, variant), list(players), seed=seed, turn_rule=turn_rule)


def finish_setup(g):
    while g.phase == "setup":
        pid = g.current
        g.act(pid, {"type": "place_settlement", "vertex": g.legal_settlements(pid)[0]})
        g.act(pid, {"type": "place_road", "edge": g.legal_roads(pid)[0]})


def to_main(g, red=2, yellow=3, event="trade"):
    """Roll with chosen dice so the test controls what happens."""
    dice = iter([red, yellow])
    g.rng.randint = lambda a, b: next(dice)
    g.rng.choice = lambda seq: event if seq and seq[0] == "ship" else random.choice(seq)
    g.act(g.current, {"type": "roll"})
    g.rng = random.Random(0)


def give(g, pid, **cards):
    for c, n in cards.items():
        g.players[pid].hand[c] += n
        g.bank[c] -= n


# ---------------------------------------------------------------- setup + production


def test_second_placement_is_a_city():
    g = new_game()
    finish_setup(g)
    for p in g.players:
        kinds = sorted(b["type"] for b in g.buildings.values() if b["player"] == p.id)
        assert kinds == ["city", "settlement"]
        assert p.pieces["city"] == 3 and p.pieces["settlement"] == 4
    assert g.win_points == 13 and g.deck == []


def test_city_on_forest_makes_paper():
    g = new_game()
    finish_setup(g)
    forest = next(t for t in g.board.tiles if t.resource == "wood" and t.id != g.robber)
    v = next(v for v in forest.vertices if v not in g.buildings)
    g.buildings = {v: {"player": 0, "type": "city"}}
    to_main(g, red=forest.number // 2, yellow=forest.number - forest.number // 2)
    assert g.players[0].hand["paper"] >= 1


def test_robber_waits_for_first_attack():
    g = new_game()
    finish_setup(g)
    to_main(g, red=3, yellow=4)  # a 7
    assert g.stage in ("main", "discard") and g.stage != "robber"


# ---------------------------------------------------------------- barbarians


def test_barbarians_pillage_weakest_and_defender():
    g = new_game()
    finish_setup(g)
    g.barbarian = BARBARIAN_TRACK - 1
    to_main(g, event="ship")
    assert g.attacks == 1 and g.barbarian == 0
    # 3 cities vs 0 knights: everyone ties at 0 strength and loses their city
    assert all(b["type"] == "settlement" for b in g.buildings.values())


def test_knights_defend_and_win_defender_point():
    g = new_game()
    finish_setup(g)
    spot = g.knight_spots(1)[0]
    g.knights[spot] = {"player": 1, "level": 3, "active": True, "built": -5, "acted": -1, "promoted": -1}
    g.barbarian = BARBARIAN_TRACK - 1
    to_main(g, event="ship")
    assert g.players[1].defender == 1
    assert not g.knights[spot]["active"], "knights go inactive after an attack"


def test_metropolis_cannot_be_pillaged():
    g = new_game()
    finish_setup(g)
    city = g.cities(0)[0]
    g.metropolis["trade"] = {"player": 0, "vertex": city}
    g.barbarian = BARBARIAN_TRACK - 1
    to_main(g, event="ship")
    assert g.buildings[city]["type"] == "city"


# ---------------------------------------------------------------- knights


def test_knight_build_activate_promote_move():
    g = new_game()
    finish_setup(g)
    to_main(g)
    give(g, 0, sheep=3, ore=3, wheat=2, wood=2, brick=2)
    spot = g.knight_spots(0)[0]
    g.act(0, {"type": "build_knight", "vertex": spot})
    g.act(0, {"type": "activate_knight", "vertex": spot})
    with pytest.raises(RuleError):  # can't act the turn it was built
        g.act(0, {"type": "move_knight", "vertex": spot, "to": 0})
    g.act(0, {"type": "promote_knight", "vertex": spot})
    assert g.knights[spot]["level"] == 2
    with pytest.raises(RuleError, match="once per turn"):
        g.act(0, {"type": "promote_knight", "vertex": spot})
    g.knights[spot]["level"] = 2
    g.players[0].knight_pieces[3] = 2
    g.knights[spot]["promoted"] = -1
    with pytest.raises(RuleError, match="Fortress"):
        g.act(0, {"type": "promote_knight", "vertex": spot})


def test_knights_block_roads_and_settlements():
    g = new_game()
    finish_setup(g)
    spot = g.knight_spots(0)[0]
    g.knights[spot] = {"player": 0, "level": 1, "active": False, "built": -1, "acted": -1, "promoted": -1}
    assert spot not in g.legal_settlements(0)
    assert g._blocked(spot, 1)


def test_displace_weaker_knight():
    g = new_game()
    finish_setup(g)
    to_main(g)
    give(g, 0, wood=4, brick=4)
    for _ in range(2):  # a road from the setup road
        g.act(0, {"type": "place_road", "edge": g.legal_roads(0)[0]})
    spots = g.knight_spots(0)
    mine, theirs = spots[0], None
    g.knights[mine] = {"player": 0, "level": 2, "active": True, "built": -1, "acted": -1, "promoted": -1}
    dests = g.knight_destinations(0, mine)
    assert dests
    theirs = dests[0]
    g.knights[theirs] = {"player": 1, "level": 1, "active": False, "built": -1, "acted": -1, "promoted": -1}
    g.players[1].knight_pieces[1] -= 1
    assert theirs in g.knight_destinations(0, mine)
    g.act(0, {"type": "move_knight", "vertex": mine, "to": theirs})
    assert g.knights[theirs]["player"] == 0
    assert sum(1 for k in g.knights.values() if k["player"] == 1) + g.players[1].knight_pieces[1] == 2


# ---------------------------------------------------------------- improvements + cards


def test_improvements_metropolis_and_progress_draw():
    g = new_game()
    finish_setup(g)
    to_main(g)
    give(g, 0, cloth=10)
    for _ in range(4):
        g.act(0, {"type": "improve", "track": "trade"})
    assert g.players[0].levels["trade"] == 4
    assert g.metropolis["trade"]["player"] == 0
    assert g.points(0) == 1 + 2 + 2
    # level 4: red 1-5 draws a trade card on a trade gate
    g._draw_progress("trade", 5)
    assert len(g.players[0].progress) + g.players[0].vp_cards == 1


def test_trading_house_ratio():
    g = new_game()
    g.players[0].levels["trade"] = 3
    assert g.trade_ratio(0, "coin") == 2
    assert g.trade_ratio(0, "wood") in (2, 3, 4)


def test_progress_hand_limit():
    g = new_game()
    finish_setup(g)
    g.players[0].progress = ["spy", "spy", "warlord", "crane"]
    g.progress_decks["science"].insert(0, "smith")
    g._give_progress(0, "science")
    assert len(g.players[0].progress) == 4


def test_cards_return_to_deck_and_wedding():
    g = new_game()
    finish_setup(g)
    to_main(g)
    g.players[1].vp_cards = 5  # Ben is ahead
    give(g, 1, wood=3)
    g.players[0].progress = ["wedding"]
    g.act(0, {"type": "play_progress", "card": "wedding"})
    assert g.stage == "discard" and g.discards == {1: 2} and g.discard_to == 0
    g.act(1, {"type": "discard", "cards": {"wood": 2}})
    assert g.stage == "main" and g.players[0].hand["wood"] >= 2
    assert g.progress_decks["politics"][-1] == "wedding"


def test_deck_sizes():
    g = new_game()
    assert {c: len(d) for c, d in g.progress_decks.items()} == {"science": 18, "trade": 18, "politics": 18}
    assert sum(sum(c.values()) for c in PROGRESS_CARDS.values()) == 54


# ---------------------------------------------------------------- fuzz: random full games


def random_move(g, rng):
    pid = g.active_player()
    p = g.players[pid]
    if g.stage == "settlement":
        return pid, {"type": "place_settlement", "vertex": rng.choice(g.legal_settlements(pid))}
    if g.stage in ("road", "road_building"):
        return pid, {"type": "place_road", "edge": rng.choice(g.legal_roads(pid))}
    if g.stage == "pick":
        return pid, {"type": "pick", "resource": rng.choice(RESOURCES)}
    if g.stage == "discard":
        pool = [c for c, n in p.hand.items() for _ in range(n)
                if g.discard_kind == "any" or c in COMMODITIES]
        picks = rng.sample(pool, g.discards[pid])
        return pid, {"type": "discard", "cards": {c: picks.count(c) for c in set(picks)}}
    if g.offer:
        return pid, {"type": "respond_trade", "accept": rng.random() < 0.5}
    if g.stage == "robber":
        return pid, {"type": "move_robber", "tile": rng.choice([t.id for t in g.board.tiles if t.id != g.robber])}
    if g.stage == "steal":
        return pid, {"type": "steal", "victim": rng.choice(g.steal_from)}
    if g.stage == "place_knight":
        return pid, {"type": "place_knight", "vertex": rng.choice(g.knight_spots(pid))}
    if g.stage == "take_cards":
        victim = g.players[g.reveal["victim"]]
        pool = [c for c, n in victim.hand.items() for _ in range(n)]
        picks = rng.sample(pool, g.reveal["count"])
        return pid, {"type": "take_cards", "cards": {c: picks.count(c) for c in set(picks)}}
    if g.stage == "take_progress":
        return pid, {"type": "take_progress", "card": rng.choice(g.players[g.reveal["victim"]].progress)}

    targets = g.card_targets(pid)
    if g.stage == "roll":
        if "alchemist" in targets and rng.random() < 0.5:
            return pid, {"type": "play_progress", "card": "alchemist", "red": rng.randint(1, 6), "yellow": rng.randint(1, 6)}
        return pid, {"type": "roll"}

    d = g.to_dict()
    legal = d["legal"]
    options = [{"type": "end_turn"}]
    if legal["settlements"] and p.has({"wood": 1, "brick": 1, "sheep": 1, "wheat": 1}):
        options += [{"type": "place_settlement", "vertex": rng.choice(legal["settlements"])}] * 4
    if legal["cities"] and p.has({"wheat": 2, "ore": 3}):
        options += [{"type": "place_city", "vertex": rng.choice(legal["cities"])}] * 4
    if legal["roads"] and p.has({"wood": 1, "brick": 1}):
        options += [{"type": "place_road", "edge": rng.choice(legal["roads"])}] * 2
    if legal["knight_spots"] and p.has({"sheep": 1, "ore": 1}):
        options += [{"type": "build_knight", "vertex": rng.choice(legal["knight_spots"])}] * 2
    if legal["knight_activate"] and p.hand["wheat"]:
        options += [{"type": "activate_knight", "vertex": rng.choice(legal["knight_activate"])}] * 2
    if legal["knight_promote"] and p.has({"sheep": 1, "ore": 1}):
        options.append({"type": "promote_knight", "vertex": rng.choice(legal["knight_promote"])})
    for v, dests in legal["knight_moves"].items():
        options.append({"type": "move_knight", "vertex": int(v), "to": rng.choice(dests)})
    for v in legal["knight_chase"]:
        options.append({"type": "chase_robber", "vertex": v})
    if legal["wall_spots"] and p.hand["brick"] >= 2:
        options.append({"type": "build_wall", "vertex": rng.choice(legal["wall_spots"])})
    for track, cost in legal["improve"].items():
        commodity = {"trade": "cloth", "politics": "coin", "science": "paper"}[track]
        if cost is not None and p.hand[commodity] >= cost:
            options += [{"type": "improve", "track": track}] * 4
    for card, spec in targets.items():
        a = {"type": "play_progress", "card": card}
        kind = spec["kind"]
        if kind in ("vertex", "tile", "edge"):
            a[kind] = rng.choice(spec["options"])
        elif kind == "tiles":
            if len(spec["options"]) < 2:
                continue
            a["tiles"] = rng.sample(spec["options"], 2)
        elif kind == "vertices":
            a["vertices"] = rng.sample(spec["options"], min(len(spec["options"]), rng.randint(1, 2)))
        elif kind == "player":
            a["victim"] = rng.choice(spec["options"])
        elif kind == "resource":
            a["resource"] = rng.choice(RESOURCES)
        elif kind == "commodity":
            a["resource"] = rng.choice(COMMODITIES)
        elif kind == "card":
            a["resource"] = rng.choice(CARDS)
        options.append(a)
    for c in CARDS:
        if p.hand[c] >= g.trade_ratio(pid, c):
            options.append({"type": "bank_trade", "give": c, "get": rng.choice([x for x in CARDS if x != c])})
    have = [c for c in CARDS if p.hand[c]]
    if have and g.sub == "own" and rng.random() < 0.3:
        give_c = rng.choice(have)
        options.append({"type": "offer_trade", "to": rng.choice([x.id for x in g.players if x.id != pid]),
                        "give": {give_c: 1}, "get": {rng.choice([c for c in CARDS if c != give_c]): 1}})
    if g.sub == "special":
        allowed = {"end_turn", "place_city", "place_settlement", "place_road", "build_knight",
                   "activate_knight", "promote_knight", "build_wall", "improve"}
        options = [o for o in options if o["type"] in allowed]
    return pid, rng.choice(options)


def check_invariants(g):
    for c in CARDS:
        total = g.bank[c] + sum(p.hand[c] for p in g.players)
        assert total == (12 if c in COMMODITIES else g.bank_size), f"{c} went missing"
    for p in g.players:
        assert all(n >= 0 for n in p.hand.values()), p.hand
        assert len(p.progress) <= 4
        on_board = Counter_levels(g, p.id)
        for level in (1, 2, 3):
            assert on_board.get(level, 0) + p.knight_pieces[level] == 2
        assert len(p.walls) <= 3
        assert all(g.buildings.get(v, {}).get("type") == "city" for v in p.walls)
    assert len(set(g.knights) & set(g.buildings)) == 0, "a knight is standing on a building"
    assert sum(len(d) for d in g.progress_decks.values()) + sum(len(p.progress) for p in g.players) \
        + sum(p.vp_cards for p in g.players) == 54


def Counter_levels(g, pid):
    out = {}
    for k in g.knights.values():
        if k["player"] == pid:
            out[k["level"]] = out.get(k["level"], 0) + 1
    return out


@pytest.mark.parametrize("seed", range(25))
def test_random_ck_games_finish(seed):
    rng = random.Random(seed)
    g = new_game(seed, players=("A", "B", "C", "D")[: 3 + seed % 2])
    played = set()
    for _ in range(60000):
        if g.phase == "over":
            break
        pid, action = random_move(g, rng)
        try:
            g.act(pid, action)
            if action["type"] == "play_progress":
                played.add(action["card"])
        except RuleError:
            pass
        check_invariants(g)
    assert g.phase == "over", "game never ended"
    assert g.points(g.winner) >= 13
    g.to_dict(viewer=1)


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("rule", ["special_build", "paired"])
def test_random_ck_six_player_games(seed, rule):
    rng = random.Random(100 + seed)
    g = new_game(seed, players=("A", "B", "C", "D", "E", "F")[: 5 + seed % 2], variant="big", turn_rule=rule)
    for _ in range(90000):
        if g.phase == "over":
            break
        pid, action = random_move(g, rng)
        try:
            g.act(pid, action)
        except RuleError:
            pass
        check_invariants(g)
    assert g.phase == "over"


def test_every_card_gets_played_across_games():
    seen = set()
    for seed in range(40):
        rng = random.Random(seed)
        g = new_game(seed, players=("A", "B", "C", "D"))
        for _ in range(60000):
            if g.phase == "over":
                break
            pid, action = random_move(g, rng)
            try:
                g.act(pid, action)
                if action["type"] == "play_progress":
                    seen.add(action["card"])
            except RuleError:
                pass
        if len(seen) >= 23:
            break
    all_playable = {c for cards in PROGRESS_CARDS.values() for c in cards} - {"printer", "constitution"}
    assert seen == all_playable, f"never played: {all_playable - seen}"
