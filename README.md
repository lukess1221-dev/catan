# Isles

An online island-building board game for you and up to 5 friends. It plays like the classic hex-and-resources game, with its own look. Everyone plays on their own phone or laptop, from anywhere.

## Game types

Pick one on the home page when you create a room.

- **Classic:** 2 to 4 players on a 19-tile island.
- **5–6 player expansion:** up to 6 players on a 30-tile island (rows of 3-4-5-6-5-4-3) with 2 deserts, 28 number tokens, 11 harbors, 24 of each resource card and 34 development cards. With 5 or 6 players, one of two official rules lets players act between turns:
  - **Special build phase:** after each turn, every other player in order may build or buy development cards with the cards in hand. No trading and no playing cards. Players who can't afford anything are skipped automatically. Colonist uses this rule.
  - **Paired players:** each turn is shared by the dice roller and the player 3 seats to their left. The partner may build, trade with the bank and play one development card, but can't roll or trade with players. This is the official rule since 2021.

  Either way, you can only win on your own turn (including your paired turn).

### Cities & Knights

Switch it on under **Expansions** when you create a room. It works with either board and turn rule.

- Your second setup placement is a city. Cities on forest, pasture and mountains produce a resource plus a commodity (paper, cloth, coin).
- Three dice: red, yellow and an event die. Ship faces move the barbarians; after 7 steps they attack. Barbarian strength is the number of cities; defense is the total strength of active knights. If the knights hold, the strongest defender gets a Defender of Catan point; if not, the weakest defenders each lose a city. Gate faces give progress cards to players whose improvement level in that color covers the red die.
- Knights: recruit (sheep + ore), activate (wheat), promote (sheep + ore, mighty needs the Fortress). Active knights can move along your roads, push away weaker knights, and chase the robber. Knights block other players' roads.
- City improvements in trade (cloth), politics (coin) and science (paper). Level 3 unlocks the Trading House, Fortress or Aqueduct; the first to level 4 in a color gets its metropolis (+2 points).
- City walls (2 brick) let you hold 2 more cards on a 7. The robber doesn't move until the first barbarian attack.
- All 54 progress cards replace development cards. You can hold 4; victory point cards are revealed right away.
- First to 13 points on their own turn wins.

To keep online games moving, three choices that belong to other players are made automatically: which city the barbarians take (one without a wall and with the least production), which knight leaves on a Deserter (the weakest), and which commodity is handed over for a Commercial Harbor (the one they have most of). A new metropolis goes on your best city.

## How a game works

1. One person (the host) opens the site, types a name, picks a game type and clicks **Create a room**.
2. The host copies the **invite link** and texts it to friends.
3. Each friend opens the link, types a name and clicks **Join the room**. They show up in the host's player list.
4. The host clicks **Shuffle board** until they like it, then **Start game**. That board is locked in for everyone.
5. Each person only sees their own cards. If someone's phone locks or their Wi-Fi drops, they reopen the same link and land back in their seat.

## Run it on your computer

You need Python 3.10 or newer.

```bash
cd isles
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python server.py
```

Open http://localhost:8000. Friends on the **same Wi-Fi** can join with your computer's local address instead of `localhost` (for example `http://192.168.1.20:8000`).

## Play with friends anywhere

### Option A: tonight, from your own computer (free, no account)

Cloudflare's quick tunnel gives your running server a public `https://….trycloudflare.com` address.

1. Install it once:
   - Mac: `brew install cloudflared`
   - Windows: `winget install --id Cloudflare.cloudflared`
2. Start the game server (`python server.py`), then in a **second** terminal run:
   ```bash
   cloudflared tunnel --url http://localhost:8000
   ```
3. It prints a link ending in `trycloudflare.com`. Open that link yourself, create a room, and send friends the invite link the page shows you.

Your computer has to stay on and awake while you play. The address changes every time you restart the tunnel.

### Option B: a permanent link with Render (free)

1. Put this folder in a new GitHub repository.
2. Sign up at render.com with your GitHub account.
3. Click **New > Blueprint**, pick the repository, and confirm. Render reads `render.yaml` and sets everything up.
4. After a few minutes you get a permanent address like `https://isles-xxxx.onrender.com`. Share that.

On the free plan, the site goes to sleep after 15 minutes with nobody connected. The first visit after that takes about a minute to load, and any game that was left open is lost. While a game is open, each browser checks in every few minutes to keep the server awake.

## Tests

Run `pytest`. The tests cover both boards, the game rules (including full games played by random moves with 3 to 6 players under both expansion rules), and rooms: joining, hidden cards, out-of-turn moves, reconnecting and 6-player rooms.

## Where things live

| File | What it does |
|---|---|
| `game/engine.py` | **All the rules.** Every move is checked here; illegal moves come back with a message |
| `game/board.py` | Builds the board: tiles, number tokens, ports, and the corners and sides pieces go on |
| `server.py` | Rooms, invite codes, seats, and the live connection that keeps every screen in sync |
| `static/theme.css` | **Every color, font and size.** Edit this to change the look |
| `static/icons.js` | The pictures on each resource tile. Replace them with your own SVG art |
| `static/board.js` | Draws the board, pieces and clickable spots |
| `static/app.js` | Home, join, waiting room and game screens |
| `game/ck.py` | **Cities & Knights rules**, built on top of the base engine |
| `static/ck.js` | Cities & Knights panels: barbarians, knights, improvements, progress cards |
| `static/app.css` | Page layout and shapes |
| `render.yaml` | Hosting setup for Render |

## Changing the look

Open `static/theme.css`. Each theme is one block of variables, for example `--tile-wheat`, `--token-hot` or `--sea`. Change a value and refresh the page. To add a theme, copy a block, give it a new `data-theme` name, and add it to the `THEMES` list at the top of `static/app.js`. Each player picks their own look on their own device.

## Roadmap

1. ~~Project setup~~
2. ~~Board: random layout, numbers, ports, robber, themes~~
3. ~~Game engine and game screen~~
4. ~~Online play: rooms, invite links, one device per player, hidden cards, reconnecting~~
5. Put it online with a permanent link (see Option B)
6. ~~5–6 player expansion~~
6. ~~Cities & Knights~~
7. Polish: chat, turn timer, sounds, animations, a "your turn" alert
8. Room settings like Colonist's: victory points to win, discard limit, turn timer
9. Save games so a server restart doesn't end them
