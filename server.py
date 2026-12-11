"""Web server: serves the site, runs rooms, and keeps every player's screen in sync.

Run it with:   python server.py
Then open:     http://localhost:8000

How online play works
  1. The host creates a room and gets a 5-letter code plus an invite link.
  2. Friends open the link on their own device and pick a name. Each person gets a
     private token, saved in their browser, that ties them to their seat.
  3. Every device keeps a live WebSocket connection open. When anyone makes a move,
     the server checks it with the rules engine and sends each player their own view
     (your cards are visible to you only).
  4. If someone's connection drops, reopening the link puts them back in their seat.

Rooms live in memory, so restarting the server ends every game.
"""

import os
import secrets
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from game.board import generate_board
from game.ck import CKGame
from game.engine import TURN_RULES, VARIANTS, Game, RuleError

STATIC = Path(__file__).parent / "static"
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L mix-ups
MIN_PLAYERS = 2
ROOM_IDLE_LIMIT = 12 * 60 * 60  # forget rooms nobody has touched for 12 hours

app = FastAPI(title="Isles")


class Seat:
    def __init__(self, name: str):
        self.name = name
        self.token = secrets.token_urlsafe(16)
        self.sockets: set[WebSocket] = set()


class Room:
    def __init__(self, code: str, variant: str = "base", turn_rule: str = "special_build", ck: bool = False):
        self.code = code
        self.ck = ck  # Cities & Knights
        self.variant = variant  # "base" (2-4 players) or "big" (5-6 player expansion)
        self.turn_rule = turn_rule
        self.max_players = VARIANTS[variant]["max_players"]
        self.seats: list[Seat] = []
        self.game: Game | None = None
        self.touched = time.time()
        self.shuffle()

    def shuffle(self) -> None:
        self.board = generate_board(variant=self.variant)

    def seat_of(self, token: str) -> int | None:
        for i, seat in enumerate(self.seats):
            if secrets.compare_digest(seat.token, token):
                return i
        return None

    def view(self, you: int) -> dict:
        """What one player's screen needs."""
        return {
            "kind": "room",
            "code": self.code,
            "you": you,
            "host": 0,
            "variant": self.variant,
            "turn_rule": self.turn_rule,
            "ck": self.ck,
            "max_players": self.max_players,
            "players": [{"name": s.name, "online": bool(s.sockets)} for s in self.seats],
            "board": self.board.to_dict() if self.game is None else None,
            "game": self.game.to_dict(viewer=you) if self.game else None,
        }

    async def broadcast(self) -> None:
        self.touched = time.time()
        for i, seat in enumerate(self.seats):
            for ws in list(seat.sockets):
                try:
                    await ws.send_json(self.view(i))
                except Exception:
                    seat.sockets.discard(ws)


rooms: dict[str, Room] = {}


def new_code() -> str:
    while True:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(5))
        if code not in rooms:
            return code


def clean_name(name: str) -> str:
    name = " ".join(name.split())[:20]
    if not name:
        raise HTTPException(400, "Enter a name first.")
    return name


def find_room(code: str) -> Room:
    room = rooms.get(code.upper())
    if room is None:
        raise HTTPException(404, "There's no room with that code. Check it with the host.")
    return room


# ---------------------------------------------------------------- HTTP


class NameIn(BaseModel):
    name: str


class NewRoom(BaseModel):
    name: str
    variant: str = "base"
    turn_rule: str = "special_build"
    ck: bool = False


@app.get("/api/board")
def preview_board(variant: str = "base"):
    """A random board for the home screen."""
    if variant not in VARIANTS:
        raise HTTPException(400, "Unknown board.")
    return generate_board(variant=variant).to_dict()


@app.post("/api/rooms")
def create_room(req: NewRoom):
    if req.variant not in VARIANTS or req.turn_rule not in TURN_RULES:
        raise HTTPException(400, "Pick a game type.")
    now = time.time()
    for code in [c for c, r in rooms.items() if now - r.touched > ROOM_IDLE_LIMIT]:
        del rooms[code]
    room = Room(new_code(), req.variant, req.turn_rule, req.ck)
    seat = Seat(clean_name(req.name))
    room.seats.append(seat)
    rooms[room.code] = room
    return {"code": room.code, "token": seat.token}


@app.get("/api/rooms/{code}")
def room_info(code: str):
    room = find_room(code)
    return {
        "code": room.code,
        "host": room.seats[0].name,
        "players": [s.name for s in room.seats],
        "started": room.game is not None,
        "full": len(room.seats) >= room.max_players,
        "variant": room.variant,
        "turn_rule": room.turn_rule,
        "ck": room.ck,
        "max_players": room.max_players,
    }


@app.post("/api/rooms/{code}/join")
async def join_room(code: str, req: NameIn):
    room = find_room(code)
    name = clean_name(req.name)
    if room.game is not None:
        raise HTTPException(400, "That game has already started.")
    if len(room.seats) >= room.max_players:
        raise HTTPException(400, "That room is full.")
    if any(s.name.lower() == name.lower() for s in room.seats):
        raise HTTPException(400, "Someone in the room already has that name. Pick another.")
    seat = Seat(name)
    room.seats.append(seat)
    await room.broadcast()
    return {"code": room.code, "token": seat.token}


# ---------------------------------------------------------------- live connection


@app.websocket("/ws/{code}")
async def live(ws: WebSocket, code: str, token: str = ""):
    await ws.accept()
    room = rooms.get(code.upper())
    you = room.seat_of(token) if room else None
    if you is None:
        await ws.send_json({"kind": "gone", "message": "That seat doesn't exist anymore. Join the room again."})
        await ws.close()
        return

    room.seats[you].sockets.add(ws)
    await room.broadcast()
    try:
        while True:
            msg = await ws.receive_json()
            you = room.seat_of(token)  # seats can shift if the host removes someone
            if you is None:
                await ws.send_json({"kind": "gone", "message": "The host removed you from the room."})
                break
            try:
                await handle(room, you, msg, ws)
            except RuleError as e:
                await ws.send_json({"kind": "error", "message": str(e)})
    except WebSocketDisconnect:
        pass
    finally:
        for seat in room.seats:
            seat.sockets.discard(ws)
        await room.broadcast()


async def handle(room: Room, you: int, msg: dict, ws: WebSocket) -> None:
    kind = msg.get("kind")
    is_host = you == 0
    if kind == "ping":  # browsers check in every few minutes so free hosting doesn't fall asleep mid-game
        return

    if kind == "action":
        if room.game is None:
            raise RuleError("The game hasn't started yet.")
        room.game.act(you, msg.get("action") or {})

    elif kind == "shuffle":
        if not is_host or room.game:
            raise RuleError("Only the host can shuffle, before the game starts.")
        room.shuffle()

    elif kind == "start":
        if not is_host or room.game:
            raise RuleError("Only the host can start the game.")
        if len(room.seats) < MIN_PLAYERS:
            raise RuleError("You need at least one friend in the room to start.")
        game_class = CKGame if room.ck else Game
        room.game = game_class(room.board, [s.name for s in room.seats], turn_rule=room.turn_rule)

    elif kind == "remove":
        seat = msg.get("seat")
        if not is_host or room.game or not isinstance(seat, int) or not 0 < seat < len(room.seats):
            raise RuleError("Only the host can remove players, before the game starts.")
        gone = room.seats.pop(seat)
        for sock in list(gone.sockets):
            await sock.send_json({"kind": "gone", "message": "The host removed you from the room."})

    elif kind == "play_again":
        if not is_host or room.game is None or room.game.phase != "over":
            raise RuleError("The host can start a new game once this one ends.")
        room.game = None
        room.shuffle()

    else:
        raise RuleError("Unknown message.")

    await room.broadcast()


# Everything else (index.html, css, js, fonts) comes from the static folder.
app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload="PORT" not in os.environ)
