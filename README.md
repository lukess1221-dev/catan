# Isles

An online island-building board game for you and up to 3 friends. It plays like the classic hex-and-resources game, with its own look. Everyone plays on their own phone or laptop, from anywhere.

## How a game works

1. One person (the host) opens the site, types a name and clicks **Create a room**.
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

Run `pytest`. The tests cover the board rules, the game rules (including 30 full games played by random moves), and rooms with four simulated players: joining, hidden cards, out-of-turn moves and reconnecting.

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
6. Polish: chat, turn timer, sounds, animations, a "your turn" alert
7. Room settings like Colonist's: victory points to win, discard limit, turn timer
8. Save games so a server restart doesn't end them
