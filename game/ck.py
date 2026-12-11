"""Cities & Knights rules, layered on top of the base game in engine.py.

What changes from the base game
  - Your second setup placement is a city.
  - Cities on forest, pasture and mountains make 1 resource + 1 commodity
    (paper, cloth, coin) instead of 2 resources.
  - Three dice: red + yellow for production, plus an event die.
    Ship (3 faces): the barbarian ship moves 1 step. After 7 steps the barbarians attack.
    City gate (trade / politics / science): everyone whose improvement level in
    that color is high enough for the red die draws a progress card.
  - Development cards and largest army are gone. Progress cards replace them.
  - Knights: build (sheep + ore), activate (wheat), promote (sheep + ore).
    Active knights defend against barbarians, move along your roads, push away
    weaker knights, and chase the robber.
  - City improvements in 3 colors, paid with commodities. Level 3 unlocks an
    ability, level 4 can win the metropolis (+2 points).
  - City walls (2 brick) raise how many cards you can hold on a 7 by 2.
  - The robber stays put until the barbarians have attacked once.
  - First to 13 points on their own turn wins.
"""

from __future__ import annotations

from collections import Counter

from .board import PIPS, RESOURCES, Board
from .engine import COSTS, Game, RuleError, describe

COMMODITIES = ["paper", "cloth", "coin"]
CARDS = RESOURCES + COMMODITIES
COMMODITY_OF = {"wood": "paper", "sheep": "cloth", "ore": "coin"}
COMMODITY_BANK = 12

TRACKS = {"trade": "cloth", "politics": "coin", "science": "paper"}
TRACK_LEVELS = {
    "trade": ["Market", "Merchant Guild", "Trading House", "Bank", "Great Exchange"],
    "politics": ["Town Hall", "Church", "Fortress", "Cathedral", "High Assembly"],
    "science": ["Abbey", "Library", "Aqueduct", "Theater", "University"],
}

CK_COSTS = {
    "knight": {"sheep": 1, "ore": 1},
    "activate": {"wheat": 1},
    "promote": {"sheep": 1, "ore": 1},
    "wall": {"brick": 2},
    "medicine": {"ore": 2, "wheat": 1},
}
KNIGHT_PIECES = {1: 2, 2: 2, 3: 2}  # each player has 2 basic, 2 strong and 2 mighty knights
MAX_WALLS = 3
BARBARIAN_TRACK = 7
EVENT_FACES = ["ship", "ship", "ship", "trade", "politics", "science"]
PROGRESS_LIMIT = 4
CK_WIN_POINTS = 13

PROGRESS_CARDS = {
    "science": {
        "alchemist": 2, "crane": 2, "engineer": 1, "inventor": 2, "irrigation": 2,
        "medicine": 2, "mining": 2, "printer": 1, "road_building": 2, "smith": 2,
    },
    "trade": {
        "commercial_harbor": 2, "master_merchant": 2, "merchant_fleet": 2,
        "merchant": 6, "resource_monopoly": 4, "commodity_monopoly": 2,
    },
    "politics": {
        "bishop": 2, "constitution": 1, "deserter": 2, "diplomat": 2, "intrigue": 2,
        "saboteur": 2, "spy": 3, "warlord": 2, "wedding": 2,
    },
}
CARD_COLOR = {card: color for color, cards in PROGRESS_CARDS.items() for card in cards}
VP_CARDS = {"printer", "constitution"}
INVENTOR_SKIP = {2, 12, 6, 8}


class CKGame(Game):
    def __init__(self, board: Board, names: list[str], seed: int | None = None, turn_rule: str = "special_build"):
        super().__init__(board, names, seed=seed, turn_rule=turn_rule)
        self.ck = True
        self.win_points = CK_WIN_POINTS
        self.deck = []  # no development cards
        for c in COMMODITIES:
            self.bank[c] = COMMODITY_BANK
        for p in self.players:
            p.hand.update({c: 0 for c in COMMODITIES})
            p.levels = {t: 0 for t in TRACKS}
            p.progress = []
            p.vp_cards = 0
            p.defender = 0
            p.knight_pieces = dict(KNIGHT_PIECES)
            p.walls = set()

        self.knights: dict[int, dict] = {}  # vertex -> knight
        self.metropolis = {t: None for t in TRACKS}  # track -> {"player", "vertex"}
        self.merchant: dict | None = None  # {"player", "tile"}
        self.barbarian = 0
        self.attacks = 0
        self.event: str | None = None
        self.progress_decks = {}
        for color, cards in PROGRESS_CARDS.items():
            deck = [c for c, n in cards.items() for _ in range(n)]
            self.rng.shuffle(deck)
            self.progress_decks[color] = deck

        self.epoch = 0  # counts every part of every turn; knights remember when they last acted
        self.crane = False
        self.fleet: tuple[int, str] | None = None
        self.forced_dice: tuple[int, int] | None = None
        self.picks: dict[int, str] = {}  # players choosing a free resource (aqueduct)
        self.discard_to: int | None = None  # None = discards go to the bank
        self.discard_kind = "any"
        self.after_discard = "robber"
        self.free_knight: int | None = None  # level of a knight to place for free (deserter)
        self.reveal: dict | None = None  # spy / master merchant: what the player may look at

    # ------------------------------------------------------------------ basics

    def _occupied(self, vertex: int) -> bool:
        return vertex in self.buildings or vertex in self.knights

    def _blocked(self, vertex: int, pid: int) -> bool:
        k = self.knights.get(vertex)
        return super()._blocked(vertex, pid) or bool(k and k["player"] != pid)

    def hand_limit(self, pid: int) -> int:
        return 7 + 2 * len(self.players[pid].walls)

    def _resource(self, value) -> str:
        if value not in CARDS:
            raise RuleError("Pick a resource or commodity.")
        return value

    def _plain_resource(self, value) -> str:
        if value not in RESOURCES:
            raise RuleError("Pick a resource.")
        return value

    def is_metropolis(self, vertex: int) -> bool:
        return any(m and m["vertex"] == vertex for m in self.metropolis.values())

    def cities(self, pid: int) -> list[int]:
        return [v for v, b in self.buildings.items() if b["player"] == pid and b["type"] == "city"]

    def points(self, pid: int) -> int:
        pts = 0
        for b in self.buildings.values():
            if b["player"] == pid:
                pts += 2 if b["type"] == "city" else 1
        pts += 2 * sum(1 for m in self.metropolis.values() if m and m["player"] == pid)
        p = self.players[pid]
        pts += p.vp_cards + p.defender
        pts += 1 if self.merchant and self.merchant["player"] == pid else 0
        pts += 2 if self.longest_road == pid else 0
        return pts

    def trade_ratio(self, pid: int, card: str) -> int:
        if self.fleet == (pid, card):
            return 2
        ratio = 4
        for v, b in self.buildings.items():
            port_id = self.board.vertices[v].port
            if b["player"] != pid or port_id is None:
                continue
            kind = self.board.ports[port_id].kind
            if kind == "any":
                ratio = min(ratio, 3)
            elif kind == card:
                ratio = 2
        if card in COMMODITIES and self.players[pid].levels["trade"] >= 3:
            ratio = 2  # Trading House
        if (
            card in RESOURCES
            and self.merchant
            and self.merchant["player"] == pid
            and self.board.tiles[self.merchant["tile"]].resource == card
        ):
            ratio = 2
        return ratio

    def active_player(self) -> int | None:
        if self.phase != "over" and self.stage == "pick":
            return min(self.picks)
        return super().active_player()

    def act(self, pid: int, action: dict) -> None:
        if action.get("type") == "pick":
            if self.phase == "over":
                raise RuleError("The game is over.")
            if pid not in self.picks:
                raise RuleError("You have nothing to pick.")
            self._do_pick(pid, action)
            return
        super().act(pid, action)

    def _not_special(self, what: str) -> None:
        if self.sub == "special":
            raise RuleError(f"You can't {what} during the special build phase.")

    # ------------------------------------------------------------------ setup

    def _do_place_settlement(self, pid: int, a: dict) -> None:
        second_round = self.phase == "setup" and self.setup_index >= len(self.players)
        super()._do_place_settlement(pid, a)
        if second_round:  # the second setup placement is a city
            v = self.last_settlement
            self.buildings[v]["type"] = "city"
            p = self.players[pid]
            p.pieces["settlement"] += 1
            p.pieces["city"] -= 1
            for i in range(len(self.log) - 1, -1, -1):
                if self.log[i] == f"{p.name} built a settlement.":
                    self.log[i] = f"{p.name} built a city."
                    break

    # ------------------------------------------------------------------ dice

    def _do_roll(self, pid: int, a: dict) -> None:
        self._need("roll")
        if self.forced_dice:
            red, yellow = self.forced_dice
            self.forced_dice = None
        else:
            red, yellow = self.rng.randint(1, 6), self.rng.randint(1, 6)
        self.event = self.rng.choice(EVENT_FACES)
        self.dice = (red, yellow)
        total = red + yellow
        self.log.append(f"{self.name(pid)} rolled {total} (red {red}).")

        if self.event == "ship":
            self.barbarian += 1
            if self.barbarian >= BARBARIAN_TRACK:
                self._barbarian_attack()
            else:
                self.log.append(f"The barbarians sail closer ({self.barbarian} of {BARBARIAN_TRACK}).")
        else:
            self._draw_progress(self.event, red)

        if total == 7:
            self.discards = {p.id: p.cards() // 2 for p in self.players if p.cards() > self.hand_limit(p.id)}
            self.discard_to, self.discard_kind = None, "any"
            self.after_discard = "robber" if self.attacks else "main"  # robber waits for the first attack
            self.after_robber = "main"
            if not self.attacks:
                self.log.append("The robber stays put until the barbarians attack.")
            self.stage = "discard" if self.discards else self.after_discard
            return

        got = self._produce(total)
        for p in self.players:
            if p.levels["science"] >= 3 and p.id not in got:  # Aqueduct
                self.picks[p.id] = "aqueduct"
        self.stage = "pick" if self.picks else "main"

    def _produce(self, total: int) -> set[int]:
        owed = {c: Counter() for c in CARDS}
        for t in self.board.tiles:
            if t.number != total or t.id == self.robber:
                continue
            for v in t.vertices:
                b = self.buildings.get(v)
                if not b:
                    continue
                if b["type"] == "settlement":
                    owed[t.resource][b["player"]] += 1
                elif t.resource in COMMODITY_OF:
                    owed[t.resource][b["player"]] += 1
                    owed[COMMODITY_OF[t.resource]][b["player"]] += 1
                else:
                    owed[t.resource][b["player"]] += 2
        gains = {p.id: Counter() for p in self.players}
        for c, per_player in owed.items():
            needed = sum(per_player.values())
            if not needed:
                continue
            if needed > self.bank[c] and len(per_player) > 1:
                self.log.append(f"The bank is short on {c}, so nobody gets any.")
                continue
            for pid, n in per_player.items():
                gains[pid][c] += self._give(pid, c, n)
        got = set()
        for pid, cards in gains.items():
            if sum(cards.values()):
                got.add(pid)
                self.log.append(f"{self.name(pid)} got {describe(cards)}.")
        return got

    def _do_pick(self, pid: int, a: dict) -> None:
        r = self._plain_resource(a.get("resource"))
        if self.bank[r] == 0:
            raise RuleError(f"The bank is out of {r}.")
        self._give(pid, r, 1)
        del self.picks[pid]
        self.log.append(f"{self.name(pid)} took 1 {r} (Aqueduct).")
        if not self.picks:
            self.stage = "main"

    def _do_discard(self, pid: int, a: dict) -> None:
        self._need("discard")
        cards = self._cards(a.get("cards"))
        need = self.discards[pid]
        if sum(cards.values()) != need:
            raise RuleError(f"Pick exactly {need} cards.")
        if self.discard_kind == "commodity" and any(c not in COMMODITIES for c in cards):
            raise RuleError("Pick commodities only.")
        if not self.players[pid].has(cards):
            raise RuleError("You don't have those cards.")
        if self.discard_to is None:
            self._pay(pid, cards)
            self.log.append(f"{self.name(pid)} discarded {need} cards.")
        else:
            for c, n in cards.items():
                self.players[pid].hand[c] -= n
                self.players[self.discard_to].hand[c] += n
            self.log.append(f"{self.name(pid)} gave {self.name(self.discard_to)} {need} cards.")
        del self.discards[pid]
        if not self.discards:
            self.stage = self.after_discard
            self.discard_to, self.discard_kind = None, "any"

    # ------------------------------------------------------------------ barbarians

    def _barbarian_attack(self) -> None:
        self.barbarian = 0
        self.attacks += 1
        city_count = sum(1 for b in self.buildings.values() if b["type"] == "city")
        strength = {p.id: sum(k["level"] for k in self.knights.values() if k["player"] == p.id and k["active"])
                    for p in self.players}
        defense = sum(strength.values())
        self.log.append(f"The barbarians attack! Barbarians {city_count}, knights {defense}.")

        if city_count == 0:
            self.log.append("There are no cities to attack, so the barbarians sail home.")
        elif defense >= city_count:
            best = max(strength.values())
            leaders = [pid for pid, s in strength.items() if s == best]
            if len(leaders) == 1:
                self.players[leaders[0]].defender += 1
                self.log.append(f"Catan holds! {self.name(leaders[0])} is Defender of Catan (+1 point).")
            else:
                self.log.append("Catan holds! The top defenders tie and each draw a progress card.")
                for pid in self._clockwise(leaders):
                    color = max(self.progress_decks, key=lambda c: len(self.progress_decks[c]))
                    self._give_progress(pid, color)
        else:
            exposed = [p.id for p in self.players if any(not self.is_metropolis(v) for v in self.cities(p.id))]
            if exposed:
                weakest = min(strength[pid] for pid in exposed)
                for pid in exposed:
                    if strength[pid] == weakest:
                        self._pillage(pid)
        for k in self.knights.values():
            k["active"] = False

    def _pillage(self, pid: int) -> None:
        """The barbarians knock one of this player's cities down to a settlement.
        Picks the city the player would most likely give up: no wall, least production."""
        p = self.players[pid]
        options = [v for v in self.cities(pid) if not self.is_metropolis(v)]
        v = min(options, key=lambda v: (v in p.walls, self._vertex_pips(v)))
        self.buildings[v]["type"] = "settlement"
        p.pieces["city"] += 1
        p.pieces["settlement"] = max(0, p.pieces["settlement"] - 1)
        p.walls.discard(v)
        self.log.append(f"The barbarians pillage one of {p.name}'s cities.")

    def _vertex_pips(self, v: int) -> int:
        return sum(PIPS.get(self.board.tiles[t].number, 0) for t in self.board.vertices[v].tiles)

    def _clockwise(self, pids) -> list[int]:
        n = len(self.players)
        return sorted(pids, key=lambda pid: (pid - self.turn_owner) % n)

    # ------------------------------------------------------------------ progress cards

    def _draw_progress(self, color: str, red: int) -> None:
        n = len(self.players)
        for i in range(n):
            pid = (self.turn_owner + i) % n
            level = self.players[pid].levels[color]
            if level and red <= level + 1:
                self._give_progress(pid, color)

    def _give_progress(self, pid: int, color: str) -> None:
        deck = self.progress_decks[color]
        if not deck:
            return
        card = deck.pop(0)
        p = self.players[pid]
        label = card.replace("_", " ")
        if card in VP_CARDS:
            p.vp_cards += 1
            self.log.append(f"{p.name} drew {label} (+1 point).")
        elif len(p.progress) >= PROGRESS_LIMIT:
            deck.append(card)
            self.log.append(f"{p.name}'s progress hand is full, so the card goes back.")
        else:
            p.progress.append(card)
            self.log.append(f"{p.name} drew a {color} progress card.")

    def _do_play_progress(self, pid: int, a: dict) -> None:
        card = a.get("card")
        p = self.players[pid]
        if card not in p.progress:
            raise RuleError("You don't have that progress card.")
        self._not_special("play progress cards")
        self._need("roll") if card == "alchemist" else self._need("main")
        idx = p.progress.index(card)
        p.progress.pop(idx)
        start = len(self.log)
        try:
            getattr(self, f"_card_{card}")(pid, a)
        except RuleError:
            p.progress.insert(idx, card)
            del self.log[start:]
            raise
        self.progress_decks[CARD_COLOR[card]].append(card)
        self.log.insert(start, f"{p.name} played {card.replace('_', ' ')}.")

    def _target(self, a: dict, pid: int, options: list[int], what: str) -> int:
        target = a.get("victim")
        if target not in options:
            raise RuleError(f"Pick a player {what}.")
        return target

    # science
    def _card_alchemist(self, pid, a):
        try:
            red, yellow = int(a.get("red")), int(a.get("yellow"))
        except (TypeError, ValueError):
            raise RuleError("Pick both dice.") from None
        if not (1 <= red <= 6 and 1 <= yellow <= 6):
            raise RuleError("Dice go from 1 to 6.")
        self.forced_dice = (red, yellow)
        self._do_roll(pid, {})

    def _card_crane(self, pid, a):
        self.crane = True

    def _card_engineer(self, pid, a):
        v = self._int(a, "vertex", len(self.board.vertices))
        if v not in self.wall_spots(pid, free=True):
            raise RuleError("Pick one of your cities without a wall.")
        self.players[pid].walls.add(v)

    def _card_inventor(self, pid, a):
        tiles = a.get("tiles")
        if not isinstance(tiles, list) or len(tiles) != 2 or tiles[0] == tiles[1]:
            raise RuleError("Pick two tiles.")
        if any(t not in self.inventor_tiles() for t in tiles):
            raise RuleError("Pick tiles whose number isn't 2, 12, 6 or 8.")
        x, y = self.board.tiles[tiles[0]], self.board.tiles[tiles[1]]
        x.number, y.number = y.number, x.number
        self.log.append(f"{self.name(pid)} swapped two number tokens ({y.number} and {x.number}).")

    def _card_irrigation(self, pid, a):
        self._bonus(pid, "wheat")

    def _card_mining(self, pid, a):
        self._bonus(pid, "ore")

    def _bonus(self, pid, resource):
        mine = {v for v, b in self.buildings.items() if b["player"] == pid}
        tiles = [t for t in self.board.tiles if t.resource == resource and mine & set(t.vertices)]
        got = self._give(pid, resource, 2 * len(tiles))
        self.log.append(f"{self.name(pid)} took {got} {resource}.")

    def _card_medicine(self, pid, a):
        v = self._int(a, "vertex", len(self.board.vertices))
        p = self.players[pid]
        if v not in self.legal_cities(pid):
            raise RuleError("Pick one of your settlements.")
        if not p.pieces["city"]:
            raise RuleError("You have no cities left.")
        if not p.has(CK_COSTS["medicine"]):
            raise RuleError("Medicine needs 2 ore and 1 wheat.")
        self._pay(pid, CK_COSTS["medicine"])
        self.buildings[v]["type"] = "city"
        p.pieces["city"] -= 1
        p.pieces["settlement"] += 1

    def _card_road_building(self, pid, a):
        self.free_roads = min(2, self.players[pid].pieces["road"])
        if self.free_roads and self.legal_roads(pid):
            self.stage = "road_building"
        else:
            self.free_roads = 0

    def _card_smith(self, pid, a):
        spots = a.get("vertices")
        if not isinstance(spots, list) or not 1 <= len(spots) <= 2 or len(set(spots)) != len(spots):
            raise RuleError("Pick one or two of your knights.")
        pieces = dict(self.players[pid].knight_pieces)
        for v in spots:
            k = self.knights.get(v)
            if not k or k["player"] != pid or not self._can_promote(pid, k, pieces):
                raise RuleError("One of those knights can't be promoted.")
            pieces[k["level"]] += 1
            pieces[k["level"] + 1] -= 1
        for v in spots:
            self._promote(pid, v)

    # trade
    def _card_commercial_harbor(self, pid, a):
        r = self._plain_resource(a.get("resource"))
        p = self.players[pid]
        if not p.hand[r]:
            raise RuleError(f"You don't have any {r} to offer.")
        for other in self._clockwise([x.id for x in self.players if x.id != pid]):
            o = self.players[other]
            have = [c for c in COMMODITIES if o.hand[c]]
            if not have or not p.hand[r]:
                continue
            c = max(have, key=lambda c: o.hand[c])
            p.hand[r] -= 1
            o.hand[r] += 1
            o.hand[c] -= 1
            p.hand[c] += 1
            self.log.append(f"{o.name} traded 1 {c} for 1 {r}.")

    def _card_master_merchant(self, pid, a):
        victim = self._target(a, pid, self.richer_players(pid, strictly=True, with_cards=True), "with more points")
        self.reveal = {"kind": "hand", "victim": victim, "count": min(2, self.players[victim].cards())}
        self.stage = "take_cards"

    def _do_take_cards(self, pid, a):
        self._need("take_cards")
        cards = self._cards(a.get("cards"))
        victim, count = self.reveal["victim"], self.reveal["count"]
        if sum(cards.values()) != count or not self.players[victim].has(cards):
            raise RuleError(f"Pick {count} of their cards.")
        for c, n in cards.items():
            self.players[victim].hand[c] -= n
            self.players[pid].hand[c] += n
        self.log.append(f"{self.name(pid)} took {count} cards from {self.name(victim)}.")
        self.reveal = None
        self.stage = "main"

    def _card_merchant(self, pid, a):
        t = self._int(a, "tile", len(self.board.tiles))
        if t not in self.merchant_tiles(pid):
            raise RuleError("Put the merchant on a tile next to your settlement or city.")
        self.merchant = {"player": pid, "tile": t}
        self.log.append(f"{self.name(pid)} placed the merchant (+1 point).")

    def _card_merchant_fleet(self, pid, a):
        self.fleet = (pid, self._resource(a.get("resource")))

    def _card_resource_monopoly(self, pid, a):
        self._monopoly(pid, self._plain_resource(a.get("resource")), 2)

    def _card_commodity_monopoly(self, pid, a):
        c = a.get("resource")
        if c not in COMMODITIES:
            raise RuleError("Pick a commodity.")
        self._monopoly(pid, c, 1)

    def _monopoly(self, pid, card, most):
        taken = 0
        for o in self.players:
            if o.id != pid:
                n = min(most, o.hand[card])
                o.hand[card] -= n
                taken += n
        self.players[pid].hand[card] += taken
        self.log.append(f"{self.name(pid)} took {taken} {card}.")

    # politics
    def _card_bishop(self, pid, a):
        if not self.attacks:
            raise RuleError("The robber can't move until the barbarians attack.")
        t = self._int(a, "tile", len(self.board.tiles))
        if t == self.robber:
            raise RuleError("Move the robber to a different tile.")
        self.robber = t
        for victim in self.robber_victims(t, pid):
            self._steal(pid, victim)

    def _card_deserter(self, pid, a):
        victim = self._target(a, pid, self.players_with_knights(pid), "who has a knight")
        v, k = min(((v, k) for v, k in self.knights.items() if k["player"] == victim),
                   key=lambda vk: (vk[1]["level"], vk[1]["active"]))
        del self.knights[v]
        self.players[victim].knight_pieces[k["level"]] += 1
        self.log.append(f"One of {self.name(victim)}'s knights deserted.")
        self._update_longest_road()
        if self.players[pid].knight_pieces[k["level"]] and self.knight_spots(pid):
            self.free_knight = k["level"]
            self.stage = "place_knight"

    def _do_place_knight(self, pid, a):
        self._need("place_knight")
        v = self._int(a, "vertex", len(self.board.vertices))
        if v not in self.knight_spots(pid):
            raise RuleError("Place the knight next to one of your roads.")
        level = self.free_knight
        self.knights[v] = self._new_knight(pid, level)
        self.players[pid].knight_pieces[level] -= 1
        self.free_knight = None
        self.stage = "main"
        self.log.append(f"{self.name(pid)} placed the deserter.")
        self._update_longest_road()

    def _card_diplomat(self, pid, a):
        e = self._int(a, "edge", len(self.board.edges))
        if e not in self.open_roads():
            raise RuleError("Pick a road with a loose end.")
        owner = self.roads.pop(e)
        self.players[owner].pieces["road"] += 1
        self.log.append(f"{self.name(pid)} removed one of {self.name(owner)}'s roads.")
        if owner == pid and self.legal_roads(pid):
            self.free_roads = 1
            self.stage = "road_building"
        self._update_longest_road()

    def _card_intrigue(self, pid, a):
        v = self._int(a, "vertex", len(self.board.vertices))
        if v not in self.intrigue_targets(pid):
            raise RuleError("Pick an opposing knight on one of your roads.")
        k = self.knights.pop(v)
        self._relocate(k, v)
        self._update_longest_road()

    def _card_saboteur(self, pid, a):
        mine = self.points(pid)
        self.discards = {o.id: o.cards() // 2 for o in self.players
                         if o.id != pid and self.points(o.id) >= mine and o.cards() >= 2}
        if self.discards:
            self.discard_to, self.discard_kind, self.after_discard = None, "any", "main"
            self.stage = "discard"

    def _card_spy(self, pid, a):
        victim = self._target(a, pid, self.spy_targets(pid), "with progress cards")
        self.reveal = {"kind": "progress", "victim": victim}
        self.stage = "take_progress"

    def _do_take_progress(self, pid, a):
        self._need("take_progress")
        victim = self.reveal["victim"]
        card = a.get("card")
        if card not in self.players[victim].progress:
            raise RuleError("Pick one of their progress cards.")
        self.players[victim].progress.remove(card)
        self.players[pid].progress.append(card)
        self.log.append(f"{self.name(pid)} took a progress card from {self.name(victim)}.")
        self.reveal = None
        self.stage = "main"

    def _card_warlord(self, pid, a):
        for k in self.knights.values():
            if k["player"] == pid:
                k["active"] = True

    def _card_wedding(self, pid, a):
        richer = self.richer_players(pid, strictly=True, with_cards=True)
        self.discards = {o: min(2, self.players[o].cards()) for o in richer}
        if self.discards:
            self.discard_to, self.discard_kind, self.after_discard = pid, "any", "main"
            self.stage = "discard"

    # ------------------------------------------------------------------ knights

    def _new_knight(self, pid: int, level: int) -> dict:
        return {"player": pid, "level": level, "active": False, "built": self.epoch, "acted": -1, "promoted": -1}

    def knight_spots(self, pid: int) -> list[int]:
        return [v.id for v in self.board.vertices
                if not self._occupied(v.id) and any(self.roads.get(e) == pid for e in v.edges)]

    def can_act(self, k: dict) -> bool:
        return k["active"] and k["built"] != self.epoch and k["acted"] != self.epoch

    def knight_destinations(self, pid: int, start: int) -> list[int]:
        """Where a knight can go along its owner's roads: empty corners, or onto a weaker opponent."""
        level = self.knights[start]["level"]
        seen, queue, out = {start}, [start], []
        while queue:
            v = queue.pop(0)
            for e in self.board.vertices[v].edges:
                if self.roads.get(e) != pid:
                    continue
                edge = self.board.edges[e]
                w = edge.b if edge.a == v else edge.a
                if w in seen:
                    continue
                seen.add(w)
                b, k = self.buildings.get(w), self.knights.get(w)
                if b:
                    if b["player"] == pid:
                        queue.append(w)  # pass through your own buildings
                elif k:
                    if k["player"] == pid:
                        queue.append(w)
                    elif k["level"] < level:
                        out.append(w)  # displace a weaker knight
                else:
                    out.append(w)
                    queue.append(w)
        return out

    def _relocate(self, k: dict, frm: int) -> None:
        """A pushed-away knight moves to the nearest free corner along its owner's roads, or goes home."""
        pid = k["player"]
        seen, queue = {frm}, [frm]
        while queue:
            v = queue.pop(0)
            for e in self.board.vertices[v].edges:
                if self.roads.get(e) != pid:
                    continue
                edge = self.board.edges[e]
                w = edge.b if edge.a == v else edge.a
                if w in seen:
                    continue
                seen.add(w)
                if not self._occupied(w):
                    self.knights[w] = k
                    self.log.append(f"{self.name(pid)}'s knight was pushed away.")
                    return
                if (self.buildings.get(w) or self.knights.get(w))["player"] == pid:
                    queue.append(w)
        self.players[pid].knight_pieces[k["level"]] += 1
        self.log.append(f"{self.name(pid)}'s knight had nowhere to go and was removed.")

    def _can_promote(self, pid: int, k: dict, pieces: dict) -> bool:
        level = k["level"]
        if level >= 3 or not pieces[level + 1]:
            return False
        return level == 1 or self.players[pid].levels["politics"] >= 3  # Fortress

    def _promote(self, pid: int, v: int) -> None:
        k = self.knights[v]
        p = self.players[pid]
        p.knight_pieces[k["level"]] += 1
        k["level"] += 1
        p.knight_pieces[k["level"]] -= 1
        k["promoted"] = self.epoch

    def _own_knight(self, pid: int, a: dict) -> tuple[int, dict]:
        v = self._int(a, "vertex", len(self.board.vertices))
        k = self.knights.get(v)
        if not k or k["player"] != pid:
            raise RuleError("Pick one of your knights.")
        return v, k

    def _do_build_knight(self, pid, a):
        self._need("main")
        v = self._int(a, "vertex", len(self.board.vertices))
        p = self.players[pid]
        if not p.has(CK_COSTS["knight"]):
            raise RuleError("A knight costs sheep and ore.")
        if not p.knight_pieces[1]:
            raise RuleError("You have no basic knights left.")
        if v not in self.knight_spots(pid):
            raise RuleError("Knights go on an empty corner next to your roads.")
        self._pay(pid, CK_COSTS["knight"])
        self.knights[v] = self._new_knight(pid, 1)
        p.knight_pieces[1] -= 1
        self.log.append(f"{p.name} recruited a knight.")
        self._update_longest_road()

    def _do_activate_knight(self, pid, a):
        self._need("main")
        v, k = self._own_knight(pid, a)
        if k["active"]:
            raise RuleError("That knight is already active.")
        if not self.players[pid].has(CK_COSTS["activate"]):
            raise RuleError("Activating a knight costs wheat.")
        self._pay(pid, CK_COSTS["activate"])
        k["active"] = True
        self.log.append(f"{self.name(pid)} activated a knight.")

    def _do_promote_knight(self, pid, a):
        self._need("main")
        v, k = self._own_knight(pid, a)
        p = self.players[pid]
        if k["promoted"] == self.epoch:
            raise RuleError("A knight can only be promoted once per turn.")
        if not self._can_promote(pid, k, p.knight_pieces):
            raise RuleError("That knight can't be promoted. Mighty knights need the Fortress.")
        if not p.has(CK_COSTS["promote"]):
            raise RuleError("Promoting costs sheep and ore.")
        self._pay(pid, CK_COSTS["promote"])
        self._promote(pid, v)
        self.log.append(f"{p.name} promoted a knight.")

    def _do_move_knight(self, pid, a):
        self._need("main")
        self._not_special("move knights")
        v, k = self._own_knight(pid, a)
        if not self.can_act(k):
            raise RuleError("That knight can't act right now.")
        to = self._int(a, "to", len(self.board.vertices))
        if to not in self.knight_destinations(pid, v):
            raise RuleError("The knight can't reach that corner.")
        pushed = self.knights.pop(to, None)
        self.knights[to] = self.knights.pop(v)
        k["active"] = False
        k["acted"] = self.epoch
        self.log.append(f"{self.name(pid)} moved a knight.")
        if pushed:
            self._relocate(pushed, to)
        self._update_longest_road()

    def _do_chase_robber(self, pid, a):
        self._need("main")
        self._not_special("chase the robber")
        if not self.attacks:
            raise RuleError("The robber can't move until the barbarians attack.")
        v, k = self._own_knight(pid, a)
        if not self.can_act(k) or v not in self.board.tiles[self.robber].vertices:
            raise RuleError("Use an active knight next to the robber.")
        k["active"] = False
        k["acted"] = self.epoch
        self.after_robber = "main"
        self.stage = "robber"
        self.log.append(f"{self.name(pid)}'s knight chased the robber away.")

    # ------------------------------------------------------------------ walls + improvements

    def wall_spots(self, pid: int, free: bool = False) -> list[int]:
        p = self.players[pid]
        if len(p.walls) >= MAX_WALLS:
            return []
        return [v for v in self.cities(pid) if v not in p.walls]

    def _do_build_wall(self, pid, a):
        self._need("main")
        v = self._int(a, "vertex", len(self.board.vertices))
        p = self.players[pid]
        if v not in self.wall_spots(pid):
            raise RuleError("Walls go under your cities, up to 3.")
        if not p.has(CK_COSTS["wall"]):
            raise RuleError("A city wall costs 2 brick.")
        self._pay(pid, CK_COSTS["wall"])
        p.walls.add(v)
        self.log.append(f"{p.name} built a city wall.")

    def improvement_cost(self, pid: int, track: str) -> int | None:
        """Commodities the next level costs, or None if it can't be built now."""
        p = self.players[pid]
        level = p.levels[track]
        if level >= 5 or not self.cities(pid):
            return None
        if level + 1 >= 4:
            m = self.metropolis[track]
            owns = m and m["player"] == pid
            if not owns and not any(not self.is_metropolis(v) for v in self.cities(pid)):
                return None
        return max(0, level + 1 - (1 if self.crane else 0))

    def _do_improve(self, pid, a):
        self._need("main")
        track = a.get("track")
        if track not in TRACKS:
            raise RuleError("Pick trade, politics or science.")
        p = self.players[pid]
        cost = self.improvement_cost(pid, track)
        if cost is None:
            raise RuleError("You need a city for this improvement.")
        commodity = TRACKS[track]
        if p.hand[commodity] < cost:
            raise RuleError(f"You need {cost} {commodity}.")
        self._pay(pid, {commodity: cost})
        if self.crane:
            self.crane = False
        p.levels[track] += 1
        level = p.levels[track]
        self.log.append(f"{p.name} built the {TRACK_LEVELS[track][level - 1]} ({track} {level}).")
        m = self.metropolis[track]
        if level == 4 and m is None:
            self._place_metropolis(pid, track)
        elif level == 5 and m and m["player"] != pid and self.players[m["player"]].levels[track] < 5:
            self.log.append(f"{p.name} takes the {track} metropolis from {self.name(m['player'])}.")
            self._place_metropolis(pid, track)

    def _place_metropolis(self, pid: int, track: str) -> None:
        options = [v for v in self.cities(pid) if not self.is_metropolis(v)]
        v = max(options, key=self._vertex_pips)  # your best city becomes the metropolis
        self.metropolis[track] = {"player": pid, "vertex": v}
        self.log.append(f"{self.name(pid)} built the {track} metropolis (+2 points).")

    # ------------------------------------------------------------------ helpers for cards

    def richer_players(self, pid: int, strictly: bool, with_cards: bool) -> list[int]:
        mine = self.points(pid)
        return [o.id for o in self.players if o.id != pid
                and (self.points(o.id) > mine if strictly else self.points(o.id) >= mine)
                and (o.cards() > 0 or not with_cards)]

    def players_with_knights(self, pid: int) -> list[int]:
        return sorted({k["player"] for k in self.knights.values() if k["player"] != pid})

    def spy_targets(self, pid: int) -> list[int]:
        return [o.id for o in self.players if o.id != pid and o.progress]

    def inventor_tiles(self) -> list[int]:
        return [t.id for t in self.board.tiles if t.number and t.number not in INVENTOR_SKIP]

    def merchant_tiles(self, pid: int) -> list[int]:
        mine = {v for v, b in self.buildings.items() if b["player"] == pid}
        return [t.id for t in self.board.tiles if t.resource != "desert" and mine & set(t.vertices)]

    def open_roads(self) -> list[int]:
        """Roads with a loose end: one end touches none of the owner's other roads or buildings."""
        out = []
        for eid, owner in self.roads.items():
            e = self.board.edges[eid]
            for end in (e.a, e.b):
                b = self.buildings.get(end)
                if b and b["player"] == owner:
                    continue
                if any(self.roads.get(x) == owner for x in self.board.vertices[end].edges if x != eid):
                    continue
                out.append(eid)
                break
        return out

    def intrigue_targets(self, pid: int) -> list[int]:
        return [v for v, k in self.knights.items()
                if k["player"] != pid and any(self.roads.get(e) == pid for e in self.board.vertices[v].edges)]

    def card_targets(self, pid: int) -> dict:
        """For each progress card in hand that can be played right now, what it needs picked."""
        p = self.players[pid]
        out = {}
        if self.sub == "special" or self.offer:
            return out
        for card in set(p.progress):
            if card == "alchemist":
                if self.stage == "roll":
                    out[card] = {"kind": "dice"}
                continue
            if self.stage != "main":
                continue
            spec = None
            if card in ("crane", "irrigation", "mining", "warlord", "saboteur", "wedding"):
                spec = {"kind": "none"}
            elif card == "road_building" and p.pieces["road"] and self.legal_roads(pid):
                spec = {"kind": "none"}
            elif card == "engineer" and self.wall_spots(pid):
                spec = {"kind": "vertex", "options": self.wall_spots(pid)}
            elif card == "inventor":
                spec = {"kind": "tiles", "count": 2, "options": self.inventor_tiles()}
            elif card == "medicine" and p.pieces["city"] and self.legal_cities(pid) and p.has(CK_COSTS["medicine"]):
                spec = {"kind": "vertex", "options": self.legal_cities(pid)}
            elif card == "smith":
                opts = [v for v, k in self.knights.items() if k["player"] == pid and self._can_promote(pid, k, p.knight_pieces)]
                if opts:
                    spec = {"kind": "vertices", "count": 2, "options": opts}
            elif card == "commercial_harbor" and any(p.hand[r] for r in RESOURCES):
                spec = {"kind": "resource"}
            elif card == "master_merchant" and self.richer_players(pid, True, True):
                spec = {"kind": "player", "options": self.richer_players(pid, True, True)}
            elif card == "merchant" and self.merchant_tiles(pid):
                spec = {"kind": "tile", "options": self.merchant_tiles(pid)}
            elif card == "merchant_fleet":
                spec = {"kind": "card"}
            elif card == "resource_monopoly":
                spec = {"kind": "resource"}
            elif card == "commodity_monopoly":
                spec = {"kind": "commodity"}
            elif card == "bishop" and self.attacks:
                spec = {"kind": "tile", "options": [t.id for t in self.board.tiles if t.id != self.robber]}
            elif card == "deserter" and self.players_with_knights(pid):
                spec = {"kind": "player", "options": self.players_with_knights(pid)}
            elif card == "diplomat" and self.open_roads():
                spec = {"kind": "edge", "options": self.open_roads()}
            elif card == "intrigue" and self.intrigue_targets(pid):
                spec = {"kind": "vertex", "options": self.intrigue_targets(pid)}
            elif card == "spy" and self.spy_targets(pid):
                spec = {"kind": "player", "options": self.spy_targets(pid)}
            if spec:
                out[card] = spec
        return out

    # ------------------------------------------------------------------ turn flow

    def can_build(self, pid: int) -> bool:
        p = self.players[pid]
        if super().can_build(pid):
            return True
        if p.has(CK_COSTS["knight"]) and p.knight_pieces[1] and self.knight_spots(pid):
            return True
        if p.has(CK_COSTS["wall"]) and self.wall_spots(pid):
            return True
        if p.has(CK_COSTS["activate"]) and any(k["player"] == pid and not k["active"] for k in self.knights.values()):
            return True
        if p.has(CK_COSTS["promote"]) and any(k["player"] == pid and self._can_promote(pid, k, p.knight_pieces)
                                              for k in self.knights.values()):
            return True
        for track, commodity in TRACKS.items():
            cost = self.improvement_cost(pid, track)
            if cost is not None and p.hand[commodity] >= cost:
                return True
        return False

    def _do_end_turn(self, pid, a):
        super()._do_end_turn(pid, a)
        self.epoch += 1
        self.crane = False
        self.fleet = None

    def _do_buy_dev(self, pid, a):
        raise RuleError("Cities & Knights uses progress cards instead of development cards.")

    def _do_play_dev(self, pid, a):
        raise RuleError("Cities & Knights uses progress cards instead of development cards.")

    # ------------------------------------------------------------------ output

    def to_dict(self, viewer: int | None = None) -> dict:
        d = super().to_dict(viewer)
        active = d["active"]
        hidden = lambda pid: viewer is not None and viewer != pid and self.phase != "over"  # noqa: E731
        for pd in d["players"]:
            p = self.players[pd["id"]]
            pd.update({
                "levels": p.levels,
                "walls": len(p.walls),
                "progress": None if hidden(p.id) else p.progress,
                "progress_count": len(p.progress),
                "vp_cards": p.vp_cards,
                "defender": p.defender,
                "knight_pieces": {str(k): n for k, n in p.knight_pieces.items()},
                "hand_limit": self.hand_limit(p.id),
                "strength": sum(k["level"] for k in self.knights.values() if k["player"] == p.id and k["active"]),
                "ratios": {c: self.trade_ratio(p.id, c) for c in CARDS},
            })
        me = viewer if viewer is not None else active
        legal = d["legal"]
        legal.update({"knight_spots": [], "knight_moves": {}, "knight_chase": [], "knight_activate": [],
                      "knight_promote": [], "wall_spots": [], "improve": {}, "cards": {}})
        if me is not None and me == active and me == self.current and not self.offer:
            p = self.players[me]
            if self.stage == "main":
                if p.knight_pieces[1]:
                    legal["knight_spots"] = self.knight_spots(me)
                mine = [(v, k) for v, k in self.knights.items() if k["player"] == me]
                if self.sub != "special":
                    legal["knight_moves"] = {str(v): self.knight_destinations(me, v) for v, k in mine if self.can_act(k)}
                    legal["knight_moves"] = {v: ds for v, ds in legal["knight_moves"].items() if ds}
                    if self.attacks:
                        legal["knight_chase"] = [v for v, k in mine if self.can_act(k)
                                                 and v in self.board.tiles[self.robber].vertices]
                legal["knight_activate"] = [v for v, k in mine if not k["active"]]
                legal["knight_promote"] = [v for v, k in mine if k["promoted"] != self.epoch
                                           and self._can_promote(me, k, p.knight_pieces)]
                legal["wall_spots"] = self.wall_spots(me)
                legal["improve"] = {t: self.improvement_cost(me, t) for t in TRACKS}
            if self.stage == "place_knight":
                legal["knight_spots"] = self.knight_spots(me)
            legal["cards"] = self.card_targets(me)
        reveal = None
        if self.reveal and (viewer is None or viewer == self.current):
            victim = self.players[self.reveal["victim"]]
            reveal = dict(self.reveal)
            reveal["hand" if self.reveal["kind"] == "hand" else "progress"] = (
                victim.hand if self.reveal["kind"] == "hand" else victim.progress)
        d.update({
            "ck": True,
            "event": self.event,
            "barbarian": self.barbarian,
            "barbarian_track": BARBARIAN_TRACK,
            "attacks": self.attacks,
            "barbarian_strength": sum(1 for b in self.buildings.values() if b["type"] == "city"),
            "knight_strength": sum(k["level"] for k in self.knights.values() if k["active"]),
            "knights": {str(v): {"player": k["player"], "level": k["level"], "active": k["active"],
                                 "can_act": self.can_act(k)} for v, k in self.knights.items()},
            "metropolis": self.metropolis,
            "walls": {str(v): p.id for p in self.players for v in p.walls},
            "merchant": self.merchant,
            "picks": {str(pid): kind for pid, kind in self.picks.items()},
            "discard_to": self.discard_to,
            "discard_kind": self.discard_kind,
            "free_knight": self.free_knight,
            "reveal": reveal,
            "crane": self.crane,
            "fleet": self.fleet[1] if self.fleet else None,
            "progress_left": {c: len(deck) for c, deck in self.progress_decks.items()},
            "track_levels": TRACK_LEVELS,
            "tracks": TRACKS,
            "ck_costs": CK_COSTS,
        })
        return d
