"""Game rules.

Every move goes through Game.act(player_id, action). It checks the move is legal,
changes the state, or raises RuleError with a message to show the player.
This runs only on the server, so nobody can cheat from their browser.

Turn flow
  setup:  each player places settlement + road, in order 1-2-3-4-4-3-2-1.
          The second settlement pays one of each adjacent resource.
  play:   roll -> (on a 7: discard -> move robber -> steal) -> main -> end turn
          In "main" a player can build, buy/play development cards, and trade.

5-6 player expansion (board variant "big", with 5 or 6 players)
  Between turns, one of two official rules gives other players a chance to act:
  special_build  After your turn, every other player in order may build with the
                 cards in hand (roads, settlements, cities, development cards).
                 No trading and no playing development cards.
  paired         Each turn is shared by two players: you, and the third player to
                 your left. After you finish, your partner may build, trade with the
                 bank and play one development card, but may not roll or trade
                 with other players. Then the turn moves to your left.
  You can only win while it's your turn (including your paired turn). Points reached
  during someone else's special build count when your own turn starts.
"""

from __future__ import annotations

import random
from collections import Counter

from .board import RESOURCES, Board

COSTS = {
    "road": {"wood": 1, "brick": 1},
    "settlement": {"wood": 1, "brick": 1, "sheep": 1, "wheat": 1},
    "city": {"wheat": 2, "ore": 3},
    "dev": {"sheep": 1, "wheat": 1, "ore": 1},
}
DEV_DECK = ["knight"] * 14 + ["vp"] * 5 + ["road_building"] * 2 + ["year_of_plenty"] * 2 + ["monopoly"] * 2
PIECE_LIMITS = {"road": 15, "settlement": 5, "city": 4}
BANK_SIZE = 19
WIN_POINTS = 10

# The 5-6 player expansion adds 5 of each resource card and 9 development cards
# (6 knights and 1 each of monopoly, year of plenty and road building).
VARIANTS = {
    "base": {"bank": BANK_SIZE, "deck": DEV_DECK, "max_players": 4},
    "big": {
        "bank": 24,
        "deck": ["knight"] * 20 + ["vp"] * 5 + ["road_building"] * 3 + ["year_of_plenty"] * 3 + ["monopoly"] * 3,
        "max_players": 6,
    },
}
TURN_RULES = ("special_build", "paired")
BETWEEN_TURNS_MIN_PLAYERS = 5
LONGEST_ROAD_MIN = 5
LARGEST_ARMY_MIN = 3


class RuleError(Exception):
    """A move that isn't allowed. The message is shown to the player."""


class Player:
    def __init__(self, pid: int, name: str):
        self.id = pid
        self.name = name
        self.hand = {r: 0 for r in RESOURCES}
        self.dev: list[str] = []  # development cards that can be played
        self.new_dev: list[str] = []  # bought this turn, playable from next turn
        self.knights = 0
        self.pieces = dict(PIECE_LIMITS)

    def cards(self) -> int:
        return sum(self.hand.values())

    def has(self, cost: dict) -> bool:
        return all(self.hand[r] >= n for r, n in cost.items())


def describe(cards: dict) -> str:
    parts = [f"{n} {r}" for r, n in cards.items() if n]
    return ", ".join(parts) if parts else "nothing"


class Game:
    def __init__(self, board: Board, names: list[str], seed: int | None = None, turn_rule: str = "special_build"):
        self.variant = getattr(board, "variant", "base")
        rules = VARIANTS[self.variant]
        if not 2 <= len(names) <= rules["max_players"]:
            raise RuleError(f"A game on this board needs 2 to {rules['max_players']} players.")
        if turn_rule not in TURN_RULES:
            raise RuleError("Unknown turn rule.")
        self.board = board
        self.rng = random.Random(seed)
        self.players = [Player(i, n) for i, n in enumerate(names)]
        self.bank = {r: rules["bank"] for r in RESOURCES}
        self.bank_size = rules["bank"]
        self.deck = rules["deck"][:]
        self.rng.shuffle(self.deck)
        # The between-turns rule only kicks in on the big board with 5 or 6 players.
        big_game = self.variant == "big" and len(names) >= BETWEEN_TURNS_MIN_PLAYERS
        self.turn_rule = turn_rule if big_game else None
        self.turn_owner = 0  # whose turn it is (the dice roller)
        self.sub = "own"  # own | paired | special: which part of the turn we're in
        self.special_queue: list[int] = []
        self.win_points = WIN_POINTS

        self.buildings: dict[int, dict] = {}  # vertex id -> {"player": id, "type": "settlement"|"city"}
        self.roads: dict[int, int] = {}  # edge id -> player id
        self.robber = board.robber_tile

        n = len(self.players)
        self.setup_queue = list(range(n)) + list(reversed(range(n)))
        self.setup_index = 0
        self.last_settlement: int | None = None

        self.phase = "setup"  # setup | play | over
        self.stage = "settlement"  # see module docstring
        self.current = 0
        self.turn = 1
        self.dice: tuple[int, int] | None = None
        self.discards: dict[int, int] = {}
        self.steal_from: list[int] = []
        self.after_robber = "main"
        self.free_roads = 0
        self.dev_played = False
        self.offer: dict | None = None

        self.longest_road: int | None = None
        self.largest_army: int | None = None
        self.winner: int | None = None
        self.log: list[str] = [f"{names[0]} places first."]

    # ------------------------------------------------------------------ helpers

    def name(self, pid: int) -> str:
        return self.players[pid].name

    def active_player(self) -> int | None:
        """Whose input the game is waiting for right now."""
        if self.phase == "over":
            return None
        if self.stage == "discard":
            return min(self.discards)
        if self.offer:
            return self.offer["to"]
        return self.current

    def _need(self, *stages: str) -> None:
        if self.stage not in stages:
            raise RuleError(STAGE_HINTS.get(self.stage, "You can't do that right now."))

    def _give(self, pid: int, resource: str, n: int) -> int:
        n = min(n, self.bank[resource])
        self.bank[resource] -= n
        self.players[pid].hand[resource] += n
        return n

    def _pay(self, pid: int, cost: dict) -> None:
        for r, n in cost.items():
            self.players[pid].hand[r] -= n
            self.bank[r] += n

    def _int(self, action: dict, key: str, limit: int) -> int:
        try:
            value = int(action[key])
        except (KeyError, TypeError, ValueError):
            raise RuleError(f"Missing {key}.") from None
        if not 0 <= value < limit:
            raise RuleError(f"No such {key}.")
        return value

    def _resource(self, value) -> str:
        if value not in RESOURCES:
            raise RuleError("Pick a resource.")
        return value

    def _cards(self, value) -> dict:
        if not isinstance(value, dict):
            raise RuleError("Pick some cards.")
        out = {}
        for r, n in value.items():
            self._resource(r)
            if not isinstance(n, int) or n < 0:
                raise RuleError("Card counts must be whole numbers.")
            if n:
                out[r] = n
        return out

    # ------------------------------------------------------------------ legal spots

    def legal_settlements(self, pid: int) -> list[int]:
        out = []
        for v in self.board.vertices:
            if self._occupied(v.id) or any(n in self.buildings for n in v.neighbors):
                continue
            if self.phase == "play" and not any(self.roads.get(e) == pid for e in v.edges):
                continue
            out.append(v.id)
        return out

    def legal_roads(self, pid: int) -> list[int]:
        if self.phase == "setup":
            if self.stage != "road":
                return []
            return [e for e in self.board.vertices[self.last_settlement].edges if e not in self.roads]
        out = []
        for e in self.board.edges:
            if e.id in self.roads:
                continue
            for end in (e.a, e.b):
                b = self.buildings.get(end)
                if b and b["player"] == pid:
                    out.append(e.id)
                    break
                if self._blocked(end, pid):  # an opponent's piece stops the road continuing here
                    continue
                if any(self.roads.get(x) == pid for x in self.board.vertices[end].edges if x != e.id):
                    out.append(e.id)
                    break
        return out

    def _occupied(self, vertex: int) -> bool:
        """Is something already standing on this corner?"""
        return vertex in self.buildings

    def _blocked(self, vertex: int, pid: int) -> bool:
        """Does another player's piece on this corner cut pid's roads?"""
        b = self.buildings.get(vertex)
        return bool(b and b["player"] != pid)

    def hand_limit(self, pid: int) -> int:
        """Cards you can hold when a 7 is rolled without discarding."""
        return 7

    def legal_cities(self, pid: int) -> list[int]:
        return [v for v, b in self.buildings.items() if b["player"] == pid and b["type"] == "settlement"]

    def robber_victims(self, tile: int, pid: int) -> list[int]:
        owners = {self.buildings[v]["player"] for v in self.board.tiles[tile].vertices if v in self.buildings}
        return sorted(p for p in owners if p != pid and self.players[p].cards() > 0)

    def trade_ratio(self, pid: int, resource: str) -> int:
        ratio = 4
        for v, b in self.buildings.items():
            port_id = self.board.vertices[v].port
            if b["player"] != pid or port_id is None:
                continue
            kind = self.board.ports[port_id].kind
            if kind == "any":
                ratio = min(ratio, 3)
            elif kind == resource:
                ratio = 2
        return ratio

    # ------------------------------------------------------------------ scoring

    def points(self, pid: int) -> int:
        pts = 0
        for b in self.buildings.values():
            if b["player"] == pid:
                pts += 2 if b["type"] == "city" else 1
        p = self.players[pid]
        pts += (p.dev + p.new_dev).count("vp")
        pts += 2 if self.longest_road == pid else 0
        pts += 2 if self.largest_army == pid else 0
        return pts

    def road_length(self, pid: int) -> int:
        adj: dict[int, list[tuple[int, int]]] = {}
        for eid, owner in self.roads.items():
            if owner != pid:
                continue
            e = self.board.edges[eid]
            adj.setdefault(e.a, []).append((eid, e.b))
            adj.setdefault(e.b, []).append((eid, e.a))
        best = 0

        def walk(v: int, used: set, length: int) -> None:
            nonlocal best
            best = max(best, length)
            if length and self._blocked(v, pid):
                return  # can't pass through an opponent's piece
            for eid, nxt in adj[v]:
                if eid not in used:
                    used.add(eid)
                    walk(nxt, used, length + 1)
                    used.remove(eid)

        for v in adj:
            walk(v, set(), 0)
        return best

    def _update_longest_road(self) -> None:
        lengths = {p.id: self.road_length(p.id) for p in self.players}
        best = max(lengths.values())
        before = self.longest_road
        if best < LONGEST_ROAD_MIN:
            self.longest_road = None
        elif before is None or lengths[before] != best:
            leaders = [p for p, n in lengths.items() if n == best]
            self.longest_road = leaders[0] if len(leaders) == 1 else None
        if self.longest_road != before and self.longest_road is not None:
            self.log.append(f"{self.name(self.longest_road)} now has the longest road ({best}).")

    def _update_largest_army(self, pid: int) -> None:
        knights = self.players[pid].knights
        holder = self.largest_army
        if knights >= LARGEST_ARMY_MIN and (holder is None or knights > self.players[holder].knights):
            if holder != pid:
                self.log.append(f"{self.name(pid)} now has the largest army ({knights}).")
            self.largest_army = pid

    # ------------------------------------------------------------------ moves

    def act(self, pid: int, action: dict) -> None:
        if self.phase == "over":
            raise RuleError("The game is over.")
        kind = action.get("type")
        handler = getattr(self, f"_do_{kind}", None)
        if handler is None:
            raise RuleError(f"Unknown move: {kind}")
        if kind == "discard":
            if pid not in self.discards:
                raise RuleError("You don't need to discard.")
        elif kind == "respond_trade":
            if not self.offer or pid != self.offer["to"]:
                raise RuleError("There's no trade offer waiting for you.")
        elif pid != self.current:
            raise RuleError("It's not your turn.")
        elif self.offer and kind != "cancel_trade":
            raise RuleError("Wait for a reply to your trade offer, or cancel it.")
        handler(pid, action)
        # You can't win during someone else's special build phase.
        if self.phase == "play" and self.sub != "special":
            self._check_win(self.current)

    def _check_win(self, pid: int) -> None:
        if self.points(pid) >= self.win_points:
            self.phase = "over"
            self.winner = pid
            self.log.append(f"{self.name(pid)} wins with {self.points(pid)} points!")

    def partner(self) -> int | None:
        """Under the paired rule, the third player to the left of the dice roller."""
        if self.turn_rule != "paired":
            return None
        return (self.turn_owner + 3) % len(self.players)

    def can_build(self, pid: int) -> bool:
        """Whether a player could build or buy anything with the cards in hand."""
        p = self.players[pid]
        return bool(
            (p.has(COSTS["road"]) and p.pieces["road"] and self.legal_roads(pid))
            or (p.has(COSTS["settlement"]) and p.pieces["settlement"] and self.legal_settlements(pid))
            or (p.has(COSTS["city"]) and p.pieces["city"] and self.legal_cities(pid))
            or (p.has(COSTS["dev"]) and self.deck)
        )

    def _do_place_settlement(self, pid: int, a: dict) -> None:
        v = self._int(a, "vertex", len(self.board.vertices))
        p = self.players[pid]
        if self.phase == "setup":
            self._need("settlement")
        else:
            self._need("main")
            if not p.has(COSTS["settlement"]):
                raise RuleError("A settlement costs wood, brick, sheep and wheat.")
            if p.pieces["settlement"] == 0:
                raise RuleError("You have no settlements left. Upgrade one to a city.")
        if v not in self.legal_settlements(pid):
            raise RuleError("You can't build a settlement there.")

        if self.phase == "play":
            self._pay(pid, COSTS["settlement"])
        self.buildings[v] = {"player": pid, "type": "settlement"}
        p.pieces["settlement"] -= 1
        self.log.append(f"{p.name} built a settlement.")

        if self.phase == "setup":
            self.last_settlement = v
            self.stage = "road"
            if self.setup_index >= len(self.players):  # second round pays out
                got = Counter()
                for tid in self.board.vertices[v].tiles:
                    t = self.board.tiles[tid]
                    if t.resource != "desert":
                        got[t.resource] += self._give(pid, t.resource, 1)
                self.log.append(f"{p.name} collected {describe(got)}.")
        self._update_longest_road()

    def _do_place_road(self, pid: int, a: dict) -> None:
        e = self._int(a, "edge", len(self.board.edges))
        p = self.players[pid]
        free = self.phase == "setup" or self.stage == "road_building"
        if self.phase == "setup":
            self._need("road")
        elif not free:
            self._need("main")
            if not p.has(COSTS["road"]):
                raise RuleError("A road costs wood and brick.")
        if p.pieces["road"] == 0:
            raise RuleError("You have no roads left.")
        if e not in self.legal_roads(pid):
            raise RuleError("You can't build a road there.")

        if not free:
            self._pay(pid, COSTS["road"])
        self.roads[e] = pid
        p.pieces["road"] -= 1
        self.log.append(f"{p.name} built a road.")

        if self.phase == "setup":
            self.setup_index += 1
            if self.setup_index == len(self.setup_queue):
                self.phase = "play"
                self.current = 0
                self.turn_owner = 0
                self.stage = "roll"
                self.log.append(f"Setup done. {self.name(0)} rolls first.")
            else:
                self.current = self.setup_queue[self.setup_index]
                self.stage = "settlement"
        elif self.stage == "road_building":
            self.free_roads -= 1
            if self.free_roads == 0 or p.pieces["road"] == 0 or not self.legal_roads(pid):
                self.free_roads = 0
                self.stage = "main"
        self._update_longest_road()

    def _do_place_city(self, pid: int, a: dict) -> None:
        self._need("main")
        v = self._int(a, "vertex", len(self.board.vertices))
        p = self.players[pid]
        if not p.has(COSTS["city"]):
            raise RuleError("A city costs 2 wheat and 3 ore.")
        if p.pieces["city"] == 0:
            raise RuleError("You have no cities left.")
        if v not in self.legal_cities(pid):
            raise RuleError("Cities go on top of your own settlements.")
        self._pay(pid, COSTS["city"])
        self.buildings[v]["type"] = "city"
        p.pieces["city"] -= 1
        p.pieces["settlement"] += 1
        self.log.append(f"{p.name} built a city.")

    def _do_roll(self, pid: int, a: dict) -> None:
        self._need("roll")
        self.dice = (self.rng.randint(1, 6), self.rng.randint(1, 6))
        total = sum(self.dice)
        self.log.append(f"{self.name(pid)} rolled {total}.")
        if total == 7:
            self.discards = {p.id: p.cards() // 2 for p in self.players if p.cards() > self.hand_limit(p.id)}
            self.after_robber = "main"
            self.stage = "discard" if self.discards else "robber"
            return
        self._produce(total)
        self.stage = "main"

    def _produce(self, total: int) -> None:
        owed = {r: Counter() for r in RESOURCES}
        for t in self.board.tiles:
            if t.number != total or t.id == self.robber:
                continue
            for v in t.vertices:
                b = self.buildings.get(v)
                if b:
                    owed[t.resource][b["player"]] += 2 if b["type"] == "city" else 1
        gains = {p.id: Counter() for p in self.players}
        for r, per_player in owed.items():
            needed = sum(per_player.values())
            if not needed:
                continue
            if needed > self.bank[r] and len(per_player) > 1:
                self.log.append(f"The bank is short on {r}, so nobody gets any.")
                continue
            for pid, n in per_player.items():
                gains[pid][r] += self._give(pid, r, n)
        for pid, got in gains.items():
            if sum(got.values()):
                self.log.append(f"{self.name(pid)} got {describe(got)}.")

    def _do_discard(self, pid: int, a: dict) -> None:
        self._need("discard")
        cards = self._cards(a.get("cards"))
        need = self.discards[pid]
        if sum(cards.values()) != need:
            raise RuleError(f"Pick exactly {need} cards to discard.")
        if not self.players[pid].has(cards):
            raise RuleError("You don't have those cards.")
        self._pay(pid, cards)
        del self.discards[pid]
        self.log.append(f"{self.name(pid)} discarded {need} cards.")
        if not self.discards:
            self.stage = "robber"

    def _do_move_robber(self, pid: int, a: dict) -> None:
        self._need("robber")
        t = self._int(a, "tile", len(self.board.tiles))
        if t == self.robber:
            raise RuleError("Move the robber to a different tile.")
        self.robber = t
        self.log.append(f"{self.name(pid)} moved the robber.")
        victims = self.robber_victims(t, pid)
        if len(victims) == 1:
            self._steal(pid, victims[0])
        if len(victims) > 1:
            self.steal_from = victims
            self.stage = "steal"
        else:
            self.stage = self.after_robber

    def _do_steal(self, pid: int, a: dict) -> None:
        self._need("steal")
        victim = a.get("victim")
        if victim not in self.steal_from:
            raise RuleError("Pick a player next to the robber.")
        self._steal(pid, victim)
        self.steal_from = []
        self.stage = self.after_robber

    def _steal(self, thief: int, victim: int) -> None:
        pool = [r for r, n in self.players[victim].hand.items() for _ in range(n)]
        r = self.rng.choice(pool)
        self.players[victim].hand[r] -= 1
        self.players[thief].hand[r] += 1
        self.log.append(f"{self.name(thief)} stole a card from {self.name(victim)}.")

    def _do_buy_dev(self, pid: int, a: dict) -> None:
        self._need("main")
        p = self.players[pid]
        if not self.deck:
            raise RuleError("The development card deck is empty.")
        if not p.has(COSTS["dev"]):
            raise RuleError("A development card costs sheep, wheat and ore.")
        self._pay(pid, COSTS["dev"])
        p.new_dev.append(self.deck.pop())
        self.log.append(f"{p.name} bought a development card.")

    def _do_play_dev(self, pid: int, a: dict) -> None:
        card = a.get("card")
        p = self.players[pid]
        if card == "vp":
            raise RuleError("Victory point cards count automatically.")
        if card not in p.dev:
            raise RuleError("You don't have that card, or you bought it this turn.")
        if self.sub == "special":
            raise RuleError("You can't play development cards during the special build phase.")
        if self.dev_played:
            raise RuleError("You can only play one development card per turn.")
        self._need("roll", "main") if card == "knight" else self._need("main")

        if card == "year_of_plenty":
            picks = a.get("resources")
            if not isinstance(picks, list) or len(picks) != 2:
                raise RuleError("Pick two resources.")
            wanted = Counter(self._resource(r) for r in picks)
            if any(self.bank[r] < n for r, n in wanted.items()):
                raise RuleError("The bank doesn't have enough of that.")
        if card == "monopoly":
            target = self._resource(a.get("resource"))

        p.dev.remove(card)
        self.dev_played = True
        label = card.replace("_", " ")
        self.log.append(f"{p.name} played {label}.")

        if card == "knight":
            p.knights += 1
            self._update_largest_army(pid)
            self.after_robber = self.stage
            self.stage = "robber"
        elif card == "road_building":
            self.free_roads = min(2, p.pieces["road"])
            if self.free_roads and self.legal_roads(pid):
                self.stage = "road_building"
            else:
                self.free_roads = 0
        elif card == "year_of_plenty":
            for r, n in wanted.items():
                self._give(pid, r, n)
        elif card == "monopoly":
            taken = 0
            for other in self.players:
                if other.id != pid:
                    taken += other.hand[target]
                    other.hand[target] = 0
            p.hand[target] += taken
            self.log.append(f"{p.name} took {taken} {target}.")

    def _do_bank_trade(self, pid: int, a: dict) -> None:
        self._need("main")
        if self.sub == "special":
            raise RuleError("You can't trade during the special build phase.")
        give, get = self._resource(a.get("give")), self._resource(a.get("get"))
        if give == get:
            raise RuleError("Pick two different resources.")
        ratio = self.trade_ratio(pid, give)
        if self.players[pid].hand[give] < ratio:
            raise RuleError(f"You need {ratio} {give} for this trade.")
        if self.bank[get] == 0:
            raise RuleError(f"The bank is out of {get}.")
        self._pay(pid, {give: ratio})
        self._give(pid, get, 1)
        self.log.append(f"{self.name(pid)} traded {ratio} {give} for 1 {get}.")

    def _do_offer_trade(self, pid: int, a: dict) -> None:
        self._need("main")
        if self.sub != "own":
            raise RuleError("Trading with other players only happens on the dice roller's turn.")
        to = a.get("to")
        if to not in range(len(self.players)) or to == pid:
            raise RuleError("Pick another player to trade with.")
        give, get = self._cards(a.get("give")), self._cards(a.get("get"))
        if not give or not get:
            raise RuleError("A trade needs cards on both sides.")
        if set(give) & set(get):
            raise RuleError("Don't put the same resource on both sides.")
        if not self.players[pid].has(give):
            raise RuleError("You don't have the cards you're offering.")
        self.offer = {"from": pid, "to": to, "give": give, "get": get}
        self.log.append(f"{self.name(pid)} offered {self.name(to)} {describe(give)} for {describe(get)}.")

    def _do_respond_trade(self, pid: int, a: dict) -> None:
        offer = self.offer
        self.offer = None
        if not a.get("accept"):
            self.log.append(f"{self.name(pid)} declined the trade.")
            return
        frm, to = self.players[offer["from"]], self.players[offer["to"]]
        if not to.has(offer["get"]):
            self.offer = offer
            raise RuleError("You don't have the cards they asked for.")
        for r, n in offer["give"].items():
            frm.hand[r] -= n
            to.hand[r] += n
        for r, n in offer["get"].items():
            to.hand[r] -= n
            frm.hand[r] += n
        self.log.append(f"{to.name} accepted the trade.")

    def _do_cancel_trade(self, pid: int, a: dict) -> None:
        if not self.offer:
            raise RuleError("There's no offer to cancel.")
        self.offer = None

    def _do_end_turn(self, pid: int, a: dict) -> None:
        self._need("main")
        p = self.players[pid]
        p.dev += p.new_dev  # cards bought now become playable next time this player acts
        p.new_dev = []
        self.dev_played = False
        self.free_roads = 0

        if self.turn_rule == "paired" and self.sub == "own":
            self.sub = "paired"
            self.current = self.partner()
            self.stage = "main"
            self.log.append(f"{self.name(self.current)}'s paired turn.")
            return

        if self.turn_rule == "special_build":
            if self.sub == "own":
                n = len(self.players)
                self.special_queue = [(self.turn_owner + i) % n for i in range(1, n)]
            while self.special_queue:
                nxt = self.special_queue.pop(0)
                if self.can_build(nxt):  # skip anyone who couldn't build anything anyway
                    self.sub = "special"
                    self.current = nxt
                    self.stage = "main"
                    self.log.append(f"{self.name(nxt)} may build (special build phase).")
                    return

        self._start_next_turn()

    def _start_next_turn(self) -> None:
        self.turn_owner = (self.turn_owner + 1) % len(self.players)
        self.current = self.turn_owner
        self.sub = "own"
        self.special_queue = []
        self.stage = "roll"
        self.dice = None
        self.dev_played = False
        self.turn += 1
        self.log.append(f"{self.name(self.current)}'s turn.")
        # Points earned during someone else's special build phase win now.
        self._check_win(self.current)

    # ------------------------------------------------------------------ output

    def to_dict(self, viewer: int | None = None) -> dict:
        """The game state as JSON. With a viewer, other players' cards are hidden:
        you see how many cards they hold, not which ones."""
        active = self.active_player()
        legal = {"settlements": [], "roads": [], "cities": [], "robber_tiles": []}
        if active is not None and active == self.current and not self.offer:
            if self.stage == "settlement" or self.stage == "main":
                legal["settlements"] = self.legal_settlements(active)
            if self.stage in ("road", "road_building", "main"):
                legal["roads"] = self.legal_roads(active)
            if self.stage == "main":
                legal["cities"] = self.legal_cities(active)
            if self.stage == "robber":
                legal["robber_tiles"] = [t.id for t in self.board.tiles if t.id != self.robber]

        return {
            "board": self.board.to_dict(),
            "phase": self.phase,
            "stage": self.stage,
            "current": self.current,
            "active": active,
            "variant": self.variant,
            "turn_rule": self.turn_rule,
            "sub": self.sub,
            "turn_owner": self.turn_owner,
            "partner": self.partner(),
            "special_queue": self.special_queue,
            "bank_size": self.bank_size,
            "turn": self.turn,
            "dice": self.dice,
            "players": [self._player_dict(p, viewer) for p in self.players],
            "buildings": {str(v): b for v, b in self.buildings.items()},
            "roads": {str(e): pid for e, pid in self.roads.items()},
            "robber": self.robber,
            "bank": self.bank,
            "deck_left": len(self.deck),
            "discards": {str(p): n for p, n in self.discards.items()},
            "steal_from": self.steal_from,
            "free_roads": self.free_roads,
            "dev_played": self.dev_played,
            "offer": self.offer,
            "longest_road": self.longest_road,
            "largest_army": self.largest_army,
            "winner": self.winner,
            "win_points": self.win_points,
            "costs": COSTS,
            "legal": legal if viewer is None or viewer == active else {k: [] for k in legal},
            "log": self.log[-40:],
        }

    def _player_dict(self, p: Player, viewer: int | None) -> dict:
        hidden = viewer is not None and viewer != p.id and self.phase != "over"
        secret_vp = (p.dev + p.new_dev).count("vp")
        return {
            "id": p.id,
            "name": p.name,
            "hand": None if hidden else p.hand,
            "cards": p.cards(),
            "dev": None if hidden else p.dev,
            "new_dev": None if hidden else p.new_dev,
            "dev_count": len(p.dev) + len(p.new_dev),
            "knights": p.knights,
            "pieces": p.pieces,
            "points": self.points(p.id) - (secret_vp if hidden else 0),
            "road_length": self.road_length(p.id),
            "ratios": {r: self.trade_ratio(p.id, r) for r in RESOURCES},
        }


STAGE_HINTS = {
    "settlement": "Place a settlement first.",
    "road": "Place a road next to your new settlement.",
    "roll": "Roll the dice first.",
    "discard": "Waiting for players to discard.",
    "robber": "Move the robber first.",
    "steal": "Pick someone to steal from first.",
    "road_building": "Place your free roads first.",
    "main": "You've already rolled.",
}
