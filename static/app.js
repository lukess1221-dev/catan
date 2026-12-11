// All the screens: home, join, waiting room and game.
// Each device keeps one live connection to the server. You send a move; the server
// checks it against the rules and sends every player their own updated view.

const RES = ["wood", "brick", "sheep", "wheat", "ore"];
const RES_NAME = { wood: "Wood", brick: "Brick", sheep: "Sheep", wheat: "Wheat", ore: "Ore" };
const DEV_NAME = {
  knight: "Knight",
  vp: "Victory point",
  road_building: "Road building",
  year_of_plenty: "Year of plenty",
  monopoly: "Monopoly",
};
const DEV_HELP = {
  knight: "Move the robber and steal a card.",
  vp: "Worth 1 point. Hidden from others until the game ends.",
  road_building: "Build 2 roads for free.",
  year_of_plenty: "Take any 2 cards from the bank.",
  monopoly: "Everyone gives you all of one resource.",
};
const GAME_TYPES = {
  base: ["Classic", "2 to 4 players, 19 tiles"],
  big: ["5–6 player expansion", "Up to 6 players, 30 tiles, 2 deserts"],
};
const TURN_RULES = {
  special_build: ["Special build phase", "After each turn, everyone else may build with the cards in hand. No trading. This is the rule Colonist uses."],
  paired: ["Paired players", "Each turn is shared with the player 3 seats to the left, who may build, trade with the bank and play a development card. The official rule since 2021."],
};
function gameLabel(variant, rule) {
  return variant === "big" ? `${GAME_TYPES.big[0]}, ${TURN_RULES[rule][0].toLowerCase()}` : GAME_TYPES.base[0];
}

const THEMES = [
  ["chart", "Sea chart", ["#3f6b4a", "#e0b548", "#163a45"]],
  ["night", "Night", ["#1f7a5c", "#f2c14e", "#141a33"]],
  ["paper", "Paper", ["#7fb48a", "#f5d67d", "#cfe3ea"]],
];

const panel = document.getElementById("panel");
const connBanner = document.getElementById("conn");

let screen = "home"; // home | join | room (room covers waiting + game)
let joinInfo = null; // room details shown on the join screen
let room = null; // latest view from the server
let socket = null;
let retry = 0;
let mode = null; // "road" | "settlement" | "city" | "robber" while picking a spot
let error = null;
let draft = freshDraft();
let homeVariant = null; // set from saved choice at start
let homeRule = null;

function freshDraft() {
  const zero = () => Object.fromEntries(RES.map((r) => [r, 0]));
  return { give: zero(), get: zero(), discard: zero(), to: null, bankGive: "wood", bankGet: "brick", yop: ["wood", "wood"], mono: "wood" };
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// ---------- saved in this browser

function store(key, value) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch (e) { /* storage blocked: you'll just need to rejoin after a refresh */ }
}
function load(key) {
  try { return localStorage.getItem(key); } catch (e) { return null; }
}
const tokenKey = (code) => `isles:seat:${code}`;

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Something went wrong.");
  return data;
}

// =================================================================== themes

function setTheme(name) {
  document.documentElement.dataset.theme = name;
  store("theme", name);
}
function themePicker() {
  const now = document.documentElement.dataset.theme;
  return `<section>
    <h2>Look</h2>
    <div class="themes">${THEMES.map(([id, label, colors]) => `
      <button class="theme-btn" data-act="theme" data-pick="${id}" aria-pressed="${id === now}">
        <div class="swatch">${colors.map((c) => `<span style="background:${c}"></span>`).join("")}</div>${label}
      </button>`).join("")}
    </div>
    <p class="hint">The look is just for your screen. Friends can pick their own.</p>
  </section>`;
}

// =================================================================== live connection

function connect(code, token) {
  if (socket) socket.close();
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/${code}?token=${encodeURIComponent(token)}`);
  socket = ws;
  ws.onopen = () => { retry = 0; connBanner.hidden = true; };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.kind === "room") onRoom(msg);
    if (msg.kind === "error") { error = msg.message; render(); }
    if (msg.kind === "gone") {
      store(tokenKey(code), null);
      socket = null;
      ws.close();
      goHome(msg.message);
    }
  };
  ws.onclose = () => {
    if (socket !== ws) return; // we closed it on purpose
    connBanner.hidden = false;
    retry = Math.min(retry + 1, 5);
    setTimeout(() => { if (socket === ws) connect(code, token); }, retry * 1000);
  };
}

function send(msg) {
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    error = "Not connected. Trying again…";
    return render();
  }
  error = null;
  socket.send(JSON.stringify(msg));
}
const act = (action) => {
  if (["offer_trade", "discard"].includes(action.type)) draft = { ...freshDraft(), bankGive: draft.bankGive, bankGet: draft.bankGet };
  if (["place_road", "place_settlement", "place_city"].includes(action.type) && room.game.stage === "main") mode = null;
  send({ kind: "action", action });
};

function onRoom(view) {
  const before = room;
  room = view;
  screen = "room";
  history.replaceState(null, "", `?room=${view.code}`);
  if (view.board) BoardView.render(view.board);
  if (view.game) {
    if (!before || !before.game) draft = freshDraft();
    const g = view.game;
    const mine = g.active === view.you;
    const autoModes = { settlement: "settlement", road: "road", road_building: "road", robber: "robber" };
    if (mine && autoModes[g.stage]) mode = autoModes[g.stage];
    else if (!mine || g.stage !== "main" || g.offer || g.phase === "over" || mode === "robber") mode = null;
    document.title = g.phase === "play" && g.active === view.you ? "Your turn · Isles" : "Isles";
  } else {
    document.title = "Isles";
  }
  render();
}

function goHome(message) {
  if (socket) { const s = socket; socket = null; s.close(); }
  room = null;
  screen = "home";
  error = message || null;
  connBanner.hidden = true;
  history.replaceState(null, "", location.pathname);
  showPreview();
  render();
}

function showPreview() {
  api(`/api/board?variant=${homeVariant}`).then((b) => { if (screen !== "room") BoardView.render(b); });
}

// =================================================================== home + join

function renderHome() {
  return `<div><h1>Isles</h1><p>Play with friends on your own phones and laptops, wherever everyone is.</p></div>
  ${error ? `<p class="error" role="alert">${esc(error)}</p>` : ""}
  <section>
    <h2>Start a room</h2>
    <label class="field">Your name <input id="name" maxlength="20" value="${esc(load("isles:name") || "")}" autocomplete="nickname"></label>
    <h3>Game</h3>
    <div class="choices">${Object.entries(GAME_TYPES).map(([id, [label, sub]]) => `
      <button class="choice" data-act="variant" data-v="${id}" aria-pressed="${homeVariant === id}"><strong>${label}</strong><span>${sub}</span></button>`).join("")}
    </div>
    ${homeVariant === "big" ? `
    <h3>Between turns</h3>
    <div class="choices stacked">${Object.entries(TURN_RULES).map(([id, [label, sub]]) => `
      <button class="choice" data-act="rule" data-v="${id}" aria-pressed="${homeRule === id}"><strong>${label}</strong><span>${sub}</span></button>`).join("")}
    </div>
    <p class="hint">This only applies once there are 5 or 6 players. With fewer, turns work as in the classic game.</p>` : ""}
    <button class="primary" data-act="create">Create a room</button>
  </section>
  <section>
    <h2>Join a friend's room</h2>
    <div class="row join">
      <input id="code" maxlength="5" placeholder="Room code" aria-label="Room code" autocapitalize="characters">
      <button class="secondary" data-act="find">Join</button>
    </div>
  </section>
  ${themePicker()}`;
}

function renderJoin() {
  const r = joinInfo;
  const blocked = r.started ? "This game has already started." : r.full ? "This room is full." : null;
  return `<div><h1>Join ${esc(r.host)}'s room</h1><p>Room ${r.code}: ${gameLabel(r.variant, r.turn_rule)}. ${plural(r.players.length, "player")} so far: ${r.players.map(esc).join(", ")}.</p></div>
  ${error ? `<p class="error" role="alert">${esc(error)}</p>` : ""}
  ${blocked ? `<p class="error">${blocked}</p><button class="secondary" data-act="home">Back</button>` : `
  <section>
    <label class="field">Your name <input id="name" maxlength="20" value="${esc(load("isles:name") || "")}" autocomplete="nickname"></label>
    <button class="primary" data-act="join">Join the room</button>
  </section>`}
  ${themePicker()}`;
}

async function createRoom() {
  const name = document.getElementById("name").value;
  try {
    const r = await api("/api/rooms", { name, variant: homeVariant, turn_rule: homeRule });
    store("isles:name", name.trim());
    store(tokenKey(r.code), r.token);
    connect(r.code, r.token);
  } catch (e) { error = e.message; render(); }
}

async function openRoom(code) {
  code = code.trim().toUpperCase();
  if (!code) { error = "Type the 5-letter room code."; return render(); }
  const token = load(tokenKey(code));
  try {
    joinInfo = await api(`/api/rooms/${code}`);
  } catch (e) {
    return goHome(e.message);
  }
  if (token) return connect(code, token); // you've been here before: take your seat back
  screen = "join";
  error = null;
  history.replaceState(null, "", `?room=${code}`);
  render();
}

async function joinRoom() {
  const name = document.getElementById("name").value;
  try {
    const r = await api(`/api/rooms/${joinInfo.code}/join`, { name });
    store("isles:name", name.trim());
    store(tokenKey(r.code), r.token);
    connect(r.code, r.token);
  } catch (e) { error = e.message; render(); }
}

// =================================================================== waiting room

function drawYield(board) {
  const totals = Object.fromEntries(RES.map((r) => [r, 0]));
  for (const t of board.tiles) if (t.number) totals[t.resource] += board.pips[t.number];
  const max = Math.max(12, ...Object.values(totals));
  return `<ul class="yield">${RES.map(
    (r) => `<li><span>${RES_NAME[r]}</span>
      <span class="bar"><span class="fill ${r}" style="width:${(totals[r] / max) * 100}%"></span></span>
      <span class="num">${totals[r]}</span></li>`
  ).join("")}</ul>`;
}

function renderWaiting() {
  const r = room;
  const host = r.you === r.host;
  const link = `${location.origin}/?room=${r.code}`;
  const seatsLeft = r.max_players - r.players.length;
  return `<div><h1>Room ${r.code}</h1><p class="game-type">${gameLabel(r.variant, r.turn_rule)}</p><p>${host ? "Send this link to your friends. They'll show up below when they join." : `You're in. Waiting for ${esc(r.players[r.host].name)} to start the game.`}</p></div>
  ${error ? `<p class="error" role="alert">${esc(error)}</p>` : ""}
  <section>
    <h2>Invite link</h2>
    <div class="row invite"><input readonly value="${esc(link)}" aria-label="Invite link" id="invite"><button class="secondary small" data-act="copy">Copy</button></div>
  </section>
  <section>
    <h2>Players</h2>
    <ul class="players">${r.players.map((p, i) => `<li class="pc${i}">
      <span class="dot"></span>
      <span class="pname">${esc(p.name)}${i === r.you && i === r.host ? " (you, host)" : i === r.you ? " (you)" : i === r.host ? " (host)" : ""}</span>
      <span class="pstats">${p.online ? "Connected" : "Not connected"}</span>
      ${host && i !== r.host ? `<button class="link points" data-act="remove" data-seat="${i}">Remove</button>` : ""}
    </li>`).join("")}</ul>
    ${seatsLeft ? `<p class="hint">Room for ${plural(seatsLeft, "more player")}.</p>` : ""}
  </section>
  ${host ? `<section class="host-controls">
    <button class="secondary" data-act="shuffle">Shuffle board</button>
    <button class="primary" data-act="start" ${r.players.length < 2 ? "disabled" : ""}>Start game</button>
    ${r.players.length < 2 ? `<p class="hint">You need at least one friend in the room to start.</p>` : `<p class="hint">Starting locks in this board for everyone.</p>`}
  </section>` : ""}
  <section><h2>Resource odds on this board</h2>${drawYield(r.board)}
    <p class="hint">Total dots on each resource's number tokens. More dots, more often it pays out.</p></section>
  ${themePicker()}
  <button class="link" data-act="leave">Leave this room</button>`;
}

// =================================================================== game

const G = () => room.game;
const ME = () => room.you;
const nameOf = (pid) => esc(G().players[pid].name);
const isMyTurn = () => G().current === ME();

function headline() {
  const g = G();
  const me = ME();
  if (g.phase === "over") return [g.winner === me ? "You win!" : `${nameOf(g.winner)} wins`, `${plural(g.players[g.winner].points, "point")}. Every card is now face up.`];
  if (g.stage === "discard") {
    const waiting = Object.keys(g.discards).map(Number);
    if (waiting.includes(me)) return ["Discard", `A 7 was rolled and you have too many cards. Pick ${g.discards[me]} to give up.`];
    return ["Waiting", `${waiting.map(nameOf).join(" and ")} ${waiting.length === 1 ? "is" : "are"} discarding.`];
  }
  if (g.offer) {
    if (g.offer.to === me) return ["Trade offer", `${nameOf(g.offer.from)} wants to trade with you.`];
    if (g.offer.from === me) return ["Your turn", `Waiting for ${nameOf(g.offer.to)} to answer your offer.`];
    return [`${nameOf(g.current)}'s turn`, `${nameOf(g.offer.from)} offered ${nameOf(g.offer.to)} a trade.`];
  }
  if (g.sub === "special") {
    if (isMyTurn()) return ["Special build", "You may build or buy a development card with the cards you have. No trading or playing cards."];
    return ["Special build", `${nameOf(g.current)} may build before ${nameOf((g.turn_owner + 1) % g.players.length)}'s turn.`];
  }
  if (g.sub === "paired") {
    if (isMyTurn()) return ["Your paired turn", mode ? "Click a glowing spot to build. Press Esc to cancel." : "Build, trade with the bank, or play one development card. No dice roll or player trades."];
    return [`${nameOf(g.current)}'s paired turn`, `${nameOf(g.current)} is sharing ${nameOf(g.turn_owner)}'s turn.`];
  }
  if (!isMyTurn()) {
    const doing = {
      settlement: "is placing a settlement",
      road: "is placing a road",
      roll: "is about to roll",
      robber: "is moving the robber",
      steal: "is picking who to rob",
      road_building: "is placing free roads",
      main: "is building and trading",
    }[g.stage];
    return [`${nameOf(g.current)}'s turn`, `${nameOf(g.current)} ${doing}.`];
  }
  const second = Object.values(g.buildings).filter((b) => b.player === me).length > 0;
  const prompts = {
    settlement: second ? "Place your second settlement. It pays out one of each tile it touches." : "Place a settlement on a glowing corner.",
    road: "Place a road next to your new settlement.",
    roll: "Roll the dice.",
    robber: "Click a tile to move the robber there.",
    steal: "Pick who to steal a card from.",
    road_building: `Place ${plural(g.free_roads, "free road")}.`,
    main: mode ? "Click a glowing spot to build. Press Esc to cancel." : "Build, trade, or end your turn.",
  };
  return ["Your turn", prompts[g.stage]];
}

const PIPS = { 1: [4], 2: [0, 8], 3: [0, 4, 8], 4: [0, 2, 6, 8], 5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8] };
function die(n) {
  const cells = Array.from({ length: 9 }, (_, i) => `<span class="${n && PIPS[n].includes(i) ? "on" : ""}"></span>`);
  return `<div class="die${n ? "" : " blank"}" aria-label="${n || "not rolled"}">${cells.join("")}</div>`;
}

function costChips(cost) {
  return Object.entries(cost)
    .flatMap(([r, n]) => Array.from({ length: n }, () => `<span class="sw ${r}" title="${RES_NAME[r]}"></span>`))
    .join("");
}

function stepper(group, res, max) {
  const value = draft[group][res];
  return `<div class="step">
    <span class="sw ${res}"></span><span class="step-name">${RES_NAME[res]}</span>
    <button class="mini" data-act="dec" data-key="${group}" data-res="${res}" ${value <= 0 ? "disabled" : ""} aria-label="Less ${res}">−</button>
    <span class="step-n">${value}</span>
    <button class="mini" data-act="inc" data-key="${group}" data-res="${res}" ${value >= max ? "disabled" : ""} aria-label="More ${res}">+</button>
  </div>`;
}

function resourceSelect(name, selected, ratios) {
  return `<select data-field="${name}">${RES.map(
    (r) => `<option value="${r}" ${r === selected ? "selected" : ""}>${ratios ? `${ratios[r]} ` : ""}${RES_NAME[r]}</option>`
  ).join("")}</select>`;
}

function sectionTurn() {
  const g = G();
  const [title, line] = headline();
  const color = g.phase === "over" ? g.winner : g.offer && g.offer.to === ME() ? g.offer.from : g.stage === "discard" ? ME() : g.current;
  return `<div class="turn pc${color}">
    <span class="dot big"></span>
    <div><h1 class="turn-title">${title}</h1><p>${line}</p></div>
  </div>
  ${error ? `<p class="error" role="alert">${esc(error)}</p>` : ""}`;
}

function sectionDice() {
  const g = G();
  const [a, b] = g.dice || [0, 0];
  const p = g.players[ME()];
  const canRoll = isMyTurn() && g.stage === "roll";
  const canKnight = canRoll && p.dev.includes("knight") && !g.dev_played;
  return `<section class="dice-row">
    ${die(a)}${die(b)}
    <div class="dice-total">${g.dice ? a + b : ""}</div>
    ${isMyTurn() && g.sub === "own" ? `<button class="primary small" data-act="roll" ${canRoll ? "" : "disabled"}>Roll dice</button>` : ""}
  </section>
  ${canKnight ? `<button class="link" data-act="play" data-card="knight">Play a knight before rolling</button>` : ""}`;
}

function sectionHand() {
  const p = G().players[ME()];
  return `<section>
    <h2>Your cards</h2>
    <div class="hand">${RES.map(
      (r) => `<div class="card ${p.hand[r] ? "" : "empty"}"><span class="card-face ${r}">${p.hand[r]}</span><span>${RES_NAME[r]}</span></div>`
    ).join("")}</div>
  </section>`;
}

function sectionBuild() {
  const g = G();
  const p = g.players[ME()];
  const main = isMyTurn() && g.stage === "main" && !g.offer;
  const has = (cost) => Object.entries(cost).every(([r, n]) => p.hand[r] >= n);
  const items = [
    ["road", "Road", g.costs.road, p.pieces.road && g.legal.roads.length],
    ["settlement", "Settlement", g.costs.settlement, p.pieces.settlement && g.legal.settlements.length],
    ["city", "City", g.costs.city, p.pieces.city && g.legal.cities.length],
    ["dev", "Development card", g.costs.dev, g.deck_left],
  ];
  return `<section>
    <h2>Build</h2>
    <div class="build">${items.map(([key, label, cost, room]) => {
      const ok = main && has(cost) && room;
      const a = key === "dev" ? `data-act="buy_dev"` : `data-act="mode" data-mode="${key}"`;
      return `<button class="build-btn" ${a} ${ok ? "" : "disabled"} aria-pressed="${mode === key}">
        <span>${label}</span><span class="cost">${costChips(cost)}</span></button>`;
    }).join("")}</div>
    <p class="hint">${p.pieces.road} roads, ${p.pieces.settlement} settlements, ${p.pieces.city} cities left. ${g.deck_left} development cards in the deck.</p>
  </section>`;
}

function sectionDev() {
  const g = G();
  const p = g.players[ME()];
  const cards = [...p.dev.map((c) => [c, false]), ...p.new_dev.map((c) => [c, true])];
  if (!cards.length) return "";
  const rows = cards.map(([c, isNew]) => {
    const stageOk = c === "knight" ? ["roll", "main"].includes(g.stage) : g.stage === "main";
    const playable = isMyTurn() && g.sub !== "special" && c !== "vp" && !isNew && !g.dev_played && stageOk && !g.offer;
    let extra = "";
    if (c === "year_of_plenty" && playable) extra = `<div class="pick">${resourceSelect("yop0", draft.yop[0])}${resourceSelect("yop1", draft.yop[1])}</div>`;
    if (c === "monopoly" && playable) extra = `<div class="pick">${resourceSelect("mono", draft.mono)}</div>`;
    return `<li class="dev">
      <div><strong>${DEV_NAME[c]}</strong><p>${isNew && c !== "vp" ? "Playable next turn." : DEV_HELP[c]}</p>${extra}</div>
      ${c === "vp" ? "" : `<button class="secondary small" data-act="play" data-card="${c}" ${playable ? "" : "disabled"}>Play</button>`}
    </li>`;
  });
  return `<section><h2>Your development cards</h2><ul class="devs">${rows.join("")}</ul></section>`;
}

function sectionOffer() {
  const g = G();
  const o = g.offer;
  const list = (cards) => Object.entries(cards).map(([r, n]) => `${n} ${RES_NAME[r]}`).join(", ");
  if (o.to === ME()) {
    return `<section class="offer pc${o.from}">
      <h2>${nameOf(o.from)} offers you a trade</h2>
      <p>You get <strong>${list(o.give)}</strong> and give <strong>${list(o.get)}</strong>.</p>
      <div class="row">
        <button class="primary small" data-act="respond" data-accept="1">Accept</button>
        <button class="secondary small" data-act="respond" data-accept="0">Decline</button>
      </div>
    </section>`;
  }
  return `<section class="offer pc${o.to}">
    <h2>Trade offer to ${nameOf(o.to)}</h2>
    <p>${nameOf(o.from)} gives <strong>${list(o.give)}</strong> for <strong>${list(o.get)}</strong>.</p>
    ${o.from === ME() ? `<div class="row"><button class="link" data-act="cancel_trade">Cancel offer</button></div>` : ""}
  </section>`;
}

function sectionTrade() {
  const g = G();
  if (g.offer) return sectionOffer();
  if (!isMyTurn() || g.stage !== "main" || g.sub === "special") return "";
  const p = g.players[ME()];
  const others = g.players.filter((x) => x.id !== p.id);
  if (draft.to === null || draft.to === p.id) draft.to = others[0].id;
  const ratio = p.ratios[draft.bankGive];
  const bankOk = p.hand[draft.bankGive] >= ratio && draft.bankGive !== draft.bankGet && g.bank[draft.bankGet] > 0;
  const giveTotal = RES.reduce((s, r) => s + draft.give[r], 0);
  const getTotal = RES.reduce((s, r) => s + draft.get[r], 0);
  return `<section>
    <h2>Trade with the bank</h2>
    <div class="row bank">
      <label>Give ${resourceSelect("bankGive", draft.bankGive, p.ratios)}</label>
      <label>for 1 ${resourceSelect("bankGet", draft.bankGet)}</label>
      <button class="secondary small" data-act="bank" ${bankOk ? "" : "disabled"}>Trade</button>
    </div>
    <p class="hint">Numbers show how many you give. Ports you've built on lower them.</p>
  </section>
  ${g.sub !== "own" ? "" : `<section>
    <h2>Offer a trade</h2>
    <label class="to">To <select data-field="to">${others.map((o) => `<option value="${o.id}" ${o.id === draft.to ? "selected" : ""}>${esc(o.name)} (${plural(o.cards, "card")})</option>`).join("")}</select></label>
    <div class="trade-cols">
      <div><h3>You give</h3>${RES.map((r) => stepper("give", r, p.hand[r])).join("")}</div>
      <div><h3>You get</h3>${RES.map((r) => stepper("get", r, 19)).join("")}</div>
    </div>
    <button class="secondary small" data-act="offer" ${giveTotal && getTotal ? "" : "disabled"}>Send offer</button>
  </section>`}`;
}

function sectionDiscard() {
  const g = G();
  const p = g.players[ME()];
  const need = g.discards[ME()];
  const picked = RES.reduce((s, r) => s + draft.discard[r], 0);
  return `<section class="discard">
    <h2>Pick ${need} cards to discard</h2>
    ${RES.map((r) => stepper("discard", r, Math.min(p.hand[r], draft.discard[r] + need - picked))).join("")}
    <button class="primary" data-act="discard" ${picked === need ? "" : "disabled"}>Discard ${plural(picked, "card")}</button>
  </section>`;
}

function sectionSteal() {
  const g = G();
  return `<section><h2>Steal from</h2><div class="row">${g.steal_from.map(
    (pid) => `<button class="secondary pc${pid}" data-act="steal" data-victim="${pid}"><span class="dot"></span>${nameOf(pid)} (${plural(g.players[pid].cards, "card")})</button>`
  ).join("")}</div></section>`;
}

function sectionPlayers() {
  const g = G();
  return `<section>
    <h2>Players</h2>
    <ul class="players">${g.players.map((p) => `<li class="pc${p.id} ${p.id === g.current ? "current" : ""}">
      <span class="dot"></span>
      <span class="pname">${esc(p.name)}${p.id === ME() ? " (you)" : ""}${room.players[p.id].online ? "" : ` <span class="offline">offline</span>`}</span>
      <span class="badges">${g.turn_rule && p.id === g.turn_owner ? `<span class="badge">Rolling</span>` : ""}${g.partner === p.id ? `<span class="badge">Paired</span>` : ""}${g.longest_road === p.id ? `<span class="badge">Longest road</span>` : ""}${g.largest_army === p.id ? `<span class="badge">Largest army</span>` : ""}</span>
      <span class="pstats">${plural(p.cards, "card")}, ${plural(p.dev_count, "dev card")}, ${plural(p.knights, "knight")}</span>
      <span class="points">${p.points}</span>
    </li>`).join("")}</ul>
    <p class="hint">First to ${g.win_points} points wins. Hidden victory point cards aren't shown until the end.${g.turn_rule ? ` ${g.turn_rule === "paired" ? "Each turn, the roller shares the turn with the player 3 seats to their left." : "After each turn, the other players may build in order."} You can only win on your own turn.` : ""}</p>
  </section>`;
}

function sectionLog() {
  return `<section><h2>Game log</h2><ol class="log">${[...G().log].reverse().slice(0, 12).map((l) => `<li>${esc(l)}</li>`).join("")}</ol></section>`;
}

function renderGame() {
  const g = G();
  const parts = [sectionTurn()];
  if (g.phase === "over") {
    parts.push(room.you === room.host
      ? `<button class="primary" data-act="play_again">Play again with a new board</button>`
      : `<p>${esc(room.players[room.host].name)} can start a new game.</p>`);
    parts.push(sectionPlayers(), sectionLog());
  } else if (g.phase === "setup") {
    parts.push(sectionPlayers(), sectionLog());
  } else {
    parts.push(sectionDice());
    if (g.stage === "discard" && g.discards[ME()] !== undefined) parts.push(sectionDiscard());
    if (g.stage === "steal" && isMyTurn()) parts.push(sectionSteal());
    parts.push(sectionHand(), sectionBuild(), sectionDev(), sectionTrade());
    const endLabel = { own: "End turn", paired: "End paired turn", special: "Done building" }[g.sub];
    if (isMyTurn()) parts.push(`<button class="primary" data-act="end_turn" ${g.stage === "main" && !g.offer ? "" : "disabled"}>${endLabel}</button>`);
    parts.push(sectionPlayers(), sectionLog());
  }
  return parts.join("");
}

// =================================================================== drawing

function render() {
  let html;
  if (screen === "home") html = renderHome();
  else if (screen === "join") html = renderJoin();
  else if (room.game) html = renderGame();
  else html = renderWaiting();

  if (screen === "room" && room.game) {
    BoardView.drawState(room.game, { mode, ...boardHandlers });
  }
  // keep whatever someone was typing when the screen redraws
  const typing = document.activeElement && document.activeElement.id === "name" ? document.activeElement.value : null;
  const scroll = panel.scrollTop;
  panel.innerHTML = html;
  panel.scrollTop = scroll;
  if (typing !== null && document.getElementById("name")) document.getElementById("name").value = typing;
}

const boardHandlers = {
  onVertex: (vertex) => act({ type: mode === "city" ? "place_city" : "place_settlement", vertex }),
  onEdge: (edge) => act({ type: "place_road", edge }),
  onTile: (tile) => act({ type: "move_robber", tile }),
};

// =================================================================== clicks

panel.addEventListener("click", (ev) => {
  const btn = ev.target.closest("button[data-act]");
  if (!btn || btn.disabled) return;
  const d = btn.dataset;
  switch (d.act) {
    case "theme": setTheme(d.pick); return render();
    case "variant":
      homeVariant = d.v;
      store("isles:variant", d.v);
      showPreview();
      return render();
    case "rule":
      homeRule = d.v;
      store("isles:rule", d.v);
      return render();
    case "create": return createRoom();
    case "find": return openRoom(document.getElementById("code").value);
    case "join": return joinRoom();
    case "home": return goHome();
    case "copy": {
      const input = document.getElementById("invite");
      input.select();
      navigator.clipboard?.writeText(input.value).catch(() => {});
      btn.textContent = "Copied";
      return;
    }
    case "leave":
      store(tokenKey(room.code), null);
      return goHome();
    case "shuffle": return send({ kind: "shuffle" });
    case "start": return send({ kind: "start" });
    case "remove": return send({ kind: "remove", seat: +d.seat });
    case "play_again": return send({ kind: "play_again" });

    case "roll": return act({ type: "roll" });
    case "end_turn": return act({ type: "end_turn" });
    case "buy_dev": return act({ type: "buy_dev" });
    case "mode":
      mode = mode === d.mode ? null : d.mode;
      return render();
    case "play": {
      const action = { type: "play_dev", card: d.card };
      if (d.card === "year_of_plenty") action.resources = draft.yop;
      if (d.card === "monopoly") action.resource = draft.mono;
      return act(action);
    }
    case "bank": return act({ type: "bank_trade", give: draft.bankGive, get: draft.bankGet });
    case "offer": return act({ type: "offer_trade", to: draft.to, give: draft.give, get: draft.get });
    case "respond": return act({ type: "respond_trade", accept: d.accept === "1" });
    case "cancel_trade": return act({ type: "cancel_trade" });
    case "steal": return act({ type: "steal", victim: +d.victim });
    case "discard": return act({ type: "discard", cards: draft.discard });
    case "inc":
    case "dec":
      draft[d.key][d.res] += d.act === "inc" ? 1 : -1;
      return render();
  }
});

panel.addEventListener("change", (ev) => {
  const f = ev.target.dataset.field;
  if (!f) return;
  const v = ev.target.value;
  if (f === "to") draft.to = +v;
  else if (f === "yop0") draft.yop[0] = v;
  else if (f === "yop1") draft.yop[1] = v;
  else draft[f] = v;
  render();
});

panel.addEventListener("keydown", (ev) => {
  if (ev.key !== "Enter") return;
  if (ev.target.id === "code") openRoom(ev.target.value);
  if (ev.target.id === "name") (screen === "join" ? joinRoom : createRoom)();
});

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && room && room.game && ["road", "settlement", "city"].includes(mode) && room.game.stage === "main") {
    mode = null;
    render();
  }
});

// Check in every 4 minutes so the connection (and free hosting) stays awake during long turns.
setInterval(() => {
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ kind: "ping" }));
}, 4 * 60 * 1000);

// =================================================================== start

setTheme(load("theme") || "chart");
homeVariant = GAME_TYPES[load("isles:variant")] ? load("isles:variant") : "base";
homeRule = TURN_RULES[load("isles:rule")] ? load("isles:rule") : "special_build";
const startCode = new URLSearchParams(location.search).get("room");
if (startCode) openRoom(startCode);
else goHome();
