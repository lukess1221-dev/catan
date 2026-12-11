// Cities & Knights screen pieces. app.js calls these when the game has ck turned on.
// They use app.js helpers (G, ME, isMyTurn, draft, mode, pending, esc, plural, nameOf, ...).

const COMMODITIES = ["paper", "cloth", "coin"];
const COMMODITY_NAME = { paper: "Paper", cloth: "Cloth", coin: "Coin" };
const TRACK_NAME = { trade: "Trade", politics: "Politics", science: "Science" };
const TRACK_ABILITY = {
  trade: "Trading House: trade commodities 2 for 1.",
  politics: "Fortress: promote strong knights to mighty.",
  science: "Aqueduct: when a roll gives you nothing, take a resource.",
};
const PROGRESS_NAME = {
  alchemist: "Alchemist", crane: "Crane", engineer: "Engineer", inventor: "Inventor", irrigation: "Irrigation",
  medicine: "Medicine", mining: "Mining", road_building: "Road building", smith: "Smith",
  commercial_harbor: "Commercial harbor", master_merchant: "Master merchant", merchant_fleet: "Merchant fleet",
  merchant: "Merchant", resource_monopoly: "Resource monopoly", commodity_monopoly: "Commodity monopoly",
  bishop: "Bishop", deserter: "Deserter", diplomat: "Diplomat", intrigue: "Intrigue", saboteur: "Saboteur",
  spy: "Spy", warlord: "Warlord", wedding: "Wedding",
};
const PROGRESS_HELP = {
  alchemist: "Before rolling, choose both production dice.",
  crane: "Your next city improvement this turn costs 1 commodity less.",
  engineer: "Build a city wall for free.",
  inventor: "Swap two number tokens (not 2, 12, 6 or 8).",
  irrigation: "Take 2 wheat for each field next to your buildings.",
  medicine: "Upgrade a settlement to a city for 2 ore and 1 wheat.",
  mining: "Take 2 ore for each mountain next to your buildings.",
  road_building: "Build 2 roads for free.",
  smith: "Promote up to 2 knights for free.",
  commercial_harbor: "Give each player 1 resource; each gives you 1 commodity back.",
  master_merchant: "Look at the hand of a player with more points and take 2 cards.",
  merchant_fleet: "This turn, trade one card type with the bank 2 for 1.",
  merchant: "Place the merchant: +1 point, and trade that tile's resource 2 for 1.",
  resource_monopoly: "Each player gives you up to 2 of one resource.",
  commodity_monopoly: "Each player gives you 1 of one commodity.",
  bishop: "Move the robber and steal a card from each player next to it.",
  deserter: "One of a player's knights deserts. You may place one of the same strength.",
  diplomat: "Remove a road with a loose end. If it's yours, rebuild it for free.",
  intrigue: "Push away an opposing knight that stands on one of your roads.",
  saboteur: "Players with as many or more points discard half their cards.",
  spy: "Look at a player's progress cards and take one.",
  warlord: "Activate all your knights for free.",
  wedding: "Players with more points each give you 2 cards of their choice.",
};
const KNIGHT_LEVEL = { 1: "basic", 2: "strong", 3: "mighty" };

function cardList() {
  return G() && G().ck ? [...RES, ...COMMODITIES] : RES;
}

function ckDie(event) {
  if (!event) return `<div class="die event blank" aria-label="event die not rolled"></div>`;
  if (event === "ship") return `<div class="die event ship" aria-label="barbarian ship">Ship</div>`;
  return `<div class="die event gate track-${event}" aria-label="${event} gate">${TRACK_NAME[event]}</div>`;
}

function sectionBarbarians() {
  const g = G();
  const dots = Array.from({ length: g.barbarian_track }, (_, i) =>
    `<span class="${i < g.barbarian ? "on" : ""} ${i === g.barbarian_track - 1 ? "last" : ""}"></span>`).join("");
  const ahead = g.knight_strength >= g.barbarian_strength;
  return `<section class="barbarians">
    <h2>Barbarians</h2>
    <div class="track-dots" aria-label="${g.barbarian} of ${g.barbarian_track} steps">${dots}</div>
    <p>Barbarians ${g.barbarian_strength} (one per city) against active knights ${g.knight_strength}.
      ${g.barbarian_strength === 0 ? "" : ahead ? "Catan would hold right now." : "Catan would lose right now: the weakest defenders lose a city."}
      ${g.attacks ? "" : " The robber stays put until the first attack."}</p>
  </section>`;
}

function sectionImprovements() {
  const g = G();
  const p = g.players[ME()];
  const main = isMyTurn() && g.stage === "main" && !g.offer;
  const rows = Object.keys(g.tracks).map((track) => {
    const level = p.levels[track];
    const commodity = g.tracks[track];
    const cost = g.legal.improve[track];
    const affordable = cost !== null && cost !== undefined && p.hand[commodity] >= cost;
    const m = g.metropolis[track];
    const next = level < 5 ? g.track_levels[track][level] : null;
    const pips = Array.from({ length: 5 }, (_, i) => `<span class="${i < level ? "on" : ""}"></span>`).join("");
    return `<div class="track-row track-${track}">
      <div>
        <strong>${TRACK_NAME[track]}</strong> <span class="hint">${COMMODITY_NAME[commodity].toLowerCase()}</span>
        <div class="levels" aria-label="level ${level} of 5">${pips}</div>
        <p>${level >= 3 ? TRACK_ABILITY[track] : "Level 3 unlocks " + TRACK_ABILITY[track].split(":")[0] + "."}
          ${m ? ` Metropolis: ${m.player === ME() ? "yours" : nameOf(m.player)}.` : ""}</p>
      </div>
      ${next ? `<button class="secondary small" data-act="improve" data-track="${track}" ${main && affordable ? "" : "disabled"}>
        Build ${esc(next)} <span class="cost">${costChips({ [commodity]: cost ?? level + 1 })}</span></button>` : `<span class="hint">Complete</span>`}
    </div>`;
  }).join("");
  return `<section>
    <h2>City improvements</h2>
    <div class="tracks">${rows}</div>
    <p class="hint">Higher levels draw progress cards more often. The first to level 4 in a color gets its metropolis (+2 points).${g.crane ? " Crane: your next improvement costs 1 less." : ""}</p>
  </section>`;
}

function sectionKnightActions() {
  const g = G();
  const p = g.players[ME()];
  const L = g.legal;
  const main = isMyTurn() && g.stage === "main" && !g.offer;
  const has = (cost) => Object.entries(cost).every(([r, n]) => p.hand[r] >= n);
  const mine = Object.values(g.knights).filter((k) => k.player === ME());
  if (!mine.length) return "";
  const buttons = [
    ["knight_activate", "Activate", g.ck_costs.activate, L.knight_activate.length],
    ["knight_promote", "Promote", g.ck_costs.promote, L.knight_promote.length],
    ["knight_move", "Move", null, Object.keys(L.knight_moves).length],
    ["knight_chase", "Chase robber", null, L.knight_chase.length],
  ];
  return `<section>
    <h2>Your knights</h2>
    <p class="hint">${mine.map((k) => `${KNIGHT_LEVEL[k.level]} (${k.active ? "active" : "inactive"})`).join(", ")}. Strength ${p.strength}.</p>
    <div class="knight-actions">${buttons.map(([m, label, cost, room]) => {
      const ok = main && room && (!cost || has(cost));
      return `<button class="build-btn" data-act="mode" data-mode="${m}" ${ok ? "" : "disabled"} aria-pressed="${mode === m}">
        <span>${label}</span>${cost ? `<span class="cost">${costChips(cost)}</span>` : ""}</button>`;
    }).join("")}</div>
  </section>`;
}

function sectionProgress() {
  const g = G();
  const p = g.players[ME()];
  if (!p.progress.length) return "";
  const targets = g.legal.cards || {};
  const rows = p.progress.map((card, i) => {
    const spec = targets[card];
    const open = pending && pending.card === card && pending.index === i;
    let extra = "";
    if (open) {
      const kind = spec.kind;
      if (kind === "dice") {
        const sel = (field, v) => `<select data-field="${field}">${[1, 2, 3, 4, 5, 6].map((n) => `<option ${n === v ? "selected" : ""}>${n}</option>`).join("")}</select>`;
        extra = `<div class="pick">Red ${sel("alchRed", draft.alch[0])} Yellow ${sel("alchYellow", draft.alch[1])}</div>`;
      } else if (kind === "resource" || kind === "commodity" || kind === "card") {
        const list = kind === "resource" ? RES : kind === "commodity" ? COMMODITIES : [...RES, ...COMMODITIES];
        if (!list.includes(draft.cardPick)) draft.cardPick = list[0];
        extra = `<div class="pick">${resourceSelect("cardPick", draft.cardPick, null, list)}</div>`;
      } else if (kind === "player") {
        if (!spec.options.includes(draft.victim)) draft.victim = spec.options[0];
        extra = `<div class="pick"><select data-field="victim">${spec.options.map((pid) => `<option value="${pid}" ${pid === draft.victim ? "selected" : ""}>${nameOf(pid)}</option>`).join("")}</select></div>`;
      } else if (kind === "vertices") {
        extra = `<div class="pick"><span class="hint">Click up to 2 of your knights on the board.</span></div>`;
      } else {
        extra = `<div class="pick"><span class="hint">Click a glowing spot on the board.</span></div>`;
      }
      const confirm = ["dice", "resource", "commodity", "card", "player"].includes(kind) || (kind === "vertices" && pending.picks.length);
      extra += `<div class="row">${confirm ? `<button class="primary small" data-act="card_confirm">Play</button>` : ""}
        <button class="link" data-act="card_cancel">Cancel</button></div>`;
    }
    return `<li class="dev progress-card">
      <div><strong>${PROGRESS_NAME[card]}</strong><p>${PROGRESS_HELP[card]}</p>${extra}</div>
      ${open ? "" : `<button class="secondary small" data-act="card_play" data-card="${card}" data-index="${i}" ${spec ? "" : "disabled"}>Play</button>`}
    </li>`;
  });
  return `<section><h2>Your progress cards</h2><ul class="devs">${rows.join("")}</ul>
    <p class="hint">You can hold 4. Most are played after rolling; the Alchemist before.</p></section>`;
}

function sectionPick() {
  const g = G();
  if (g.picks[ME()] === undefined) return "";
  return `<section><h2>Aqueduct: take a resource</h2><div class="pick-row">${RES.map(
    (r) => `<button class="secondary small" data-act="pick" data-res="${r}"><span class="sw ${r}"></span>${RES_NAME[r]}</button>`
  ).join("")}</div></section>`;
}

function sectionReveal() {
  const g = G();
  const r = g.reveal;
  if (!r || !isMyTurn()) return "";
  if (r.kind === "progress") {
    return `<section><h2>${nameOf(r.victim)}'s progress cards</h2><ul class="devs">${r.progress.map(
      (card) => `<li class="dev"><div><strong>${PROGRESS_NAME[card]}</strong><p>${PROGRESS_HELP[card]}</p></div>
        <button class="primary small" data-act="take_progress" data-card="${card}">Take</button></li>`
    ).join("")}</ul></section>`;
  }
  const picked = Object.values(draft.take).reduce((a, b) => a + b, 0);
  const list = [...RES, ...COMMODITIES].filter((c) => r.hand[c]);
  return `<section class="discard"><h2>Take ${r.count} of ${nameOf(r.victim)}'s cards</h2>
    ${list.map((c) => stepper("take", c, Math.min(r.hand[c], draft.take[c] + r.count - picked))).join("")}
    <button class="primary" data-act="take_cards" ${picked === r.count ? "" : "disabled"}>Take ${plural(picked, "card")}</button>
  </section>`;
}

function ckHeadline() {
  const g = G();
  const me = ME();
  if (g.stage === "pick") {
    const waiting = Object.keys(g.picks).map(Number);
    if (waiting.includes(me)) return ["Aqueduct", "This roll gave you nothing. Pick a free resource."];
    return ["Waiting", `${waiting.map(nameOf).join(" and ")} ${waiting.length === 1 ? "is" : "are"} picking a resource.`];
  }
  if (g.stage === "discard" && g.discard_to !== null && g.discard_to !== undefined) {
    if (g.discards[me] !== undefined) return ["Give cards", `Give ${nameOf(g.discard_to)} ${plural(g.discards[me], "card")} of your choice.`];
    return ["Waiting", `Players are giving ${nameOf(g.discard_to)} cards.`];
  }
  if (!isMyTurn()) {
    const doing = { take_cards: "is choosing cards to take", take_progress: "is spying on progress cards", place_knight: "is placing a knight" }[g.stage];
    return doing ? [`${nameOf(g.current)}'s turn`, `${nameOf(g.current)} ${doing}.`] : null;
  }
  if (g.stage === "take_cards") return ["Master merchant", `Pick ${g.reveal.count} cards to take.`];
  if (g.stage === "take_progress") return ["Spy", "Pick a progress card to take."];
  if (g.stage === "place_knight") return ["Deserter", `Place your new ${KNIGHT_LEVEL[g.free_knight]} knight next to one of your roads.`];
  if (g.phase === "setup" && g.stage === "settlement" && Object.values(g.buildings).some((b) => b.player === me)) {
    return ["Your turn", "Place your city. It pays out one of each tile it touches."];
  }
  const modeLines = {
    knight_build: "Click a glowing corner next to your roads to place a knight.",
    knight_activate: "Click a knight to activate it.",
    knight_promote: "Click a knight to promote it.",
    knight_chase: "Click a knight next to the robber.",
    knight_move: moveFrom !== null ? "Click where the knight should go." : "Click the knight you want to move.",
    wall: "Click one of your cities to build a wall.",
    card: "Pick on the board, or press Esc to cancel.",
  };
  if (g.stage === "main" && modeLines[mode]) return [g.sub === "own" ? "Your turn" : "Your paired turn", modeLines[mode]];
  return null;
}

function ckPlayerLine(p) {
  const g = G();
  const lv = p.levels;
  return `strength ${p.strength}, trade ${lv.trade} politics ${lv.politics} science ${lv.science}, ${plural(p.progress_count, "progress card")}`;
}

function ckBadges(p) {
  const g = G();
  const out = [];
  for (const [track, m] of Object.entries(g.metropolis)) if (m && m.player === p.id) out.push(`${TRACK_NAME[track]} metropolis`);
  if (p.defender) out.push(`Defender${p.defender > 1 ? ` ×${p.defender}` : ""}`);
  if (g.merchant && g.merchant.player === p.id) out.push("Merchant");
  return out.map((b) => `<span class="badge">${b}</span>`).join("");
}
