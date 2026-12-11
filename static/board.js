// Draws the board and pieces. The server owns the game; this file only paints it.

const BoardView = (() => {
  const S = 60; // pixels per tile unit
  const SVG_NS = "http://www.w3.org/2000/svg";
  const svg = document.getElementById("board");
  let board = null;
  let layers = {};

  function el(tag, attrs = {}, parent = null) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (parent) parent.appendChild(node);
    return node;
  }

  function hexPoints(cx, cy, scale = 1) {
    const pts = [];
    for (let i = 0; i < 6; i++) {
      const a = (Math.PI / 180) * (60 * i - 30);
      pts.push([(cx + Math.cos(a) * scale) * S, (cy + Math.sin(a) * scale) * S]);
    }
    return pts;
  }
  const toAttr = (pts) => pts.map((p) => p.map((n) => n.toFixed(2)).join(",")).join(" ");

  function drawSea(layer) {
    // Each ring is the union of enlarged hexes, which gives a soft coastline.
    let b = [Infinity, Infinity, -Infinity, -Infinity];
    for (const [cls, scale] of [["ring-outer", 1.8], ["ring-inner", 1.35], ["shore", 1.03]]) {
      const g = el("g", { class: cls }, layer);
      for (const t of board.tiles) {
        const pts = hexPoints(t.x, t.y, scale);
        el("polygon", { points: toAttr(pts) }, g);
        if (cls === "ring-outer") {
          for (const [x, y] of pts) b = [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)];
        }
      }
    }
    const pad = 20;
    svg.setAttribute("viewBox", `${b[0] - pad} ${b[1] - pad} ${b[2] - b[0] + pad * 2} ${b[3] - b[1] + pad * 2}`);
  }

  function drawTiles(layer) {
    for (const t of board.tiles) {
      const g = el("g", { "data-tile": t.id }, layer);
      el("polygon", { class: `tile ${t.resource}`, points: toAttr(hexPoints(t.x, t.y, 0.97)) }, g);
      const glyphY = t.number ? t.y - 0.5 : t.y - 0.05;
      const glyph = el("g", {
        class: "glyph",
        transform: `translate(${t.x * S} ${glyphY * S}) scale(${t.number ? S : S * 1.4})`,
      }, g);
      glyph.innerHTML = GLYPHS[t.resource];
      if (t.number) drawToken(t, board.pips[t.number], g);
    }
  }

  function drawToken(t, pips, parent) {
    const cx = t.x * S;
    const cy = (t.y + 0.16) * S;
    const hot = t.number === 6 || t.number === 8;
    const g = el("g", { class: `token${hot ? " hot" : ""}` }, parent);
    el("circle", { cx, cy, r: 0.31 * S }, g);
    const text = el("text", { x: cx, y: cy - 0.045 * S, "font-size": (hot ? 0.34 : 0.3) * S }, g);
    text.textContent = t.number;
    const gap = 0.075 * S;
    for (let i = 0; i < pips; i++) {
      el("circle", { class: "pip", cx: cx + (i - (pips - 1) / 2) * gap, cy: cy + 0.17 * S, r: 0.026 * S }, g);
    }
  }

  function drawPorts(layer) {
    for (const p of board.ports) {
      const g = el("g", { class: "port" }, layer);
      for (const vid of p.vertices) {
        const v = board.vertices[vid];
        el("line", { class: "port-line", x1: p.x * S, y1: p.y * S, x2: v.x * S, y2: v.y * S }, g);
      }
      el("circle", { class: "port-badge", cx: p.x * S, cy: p.y * S, r: 0.27 * S }, g);
      const label = el("text", {
        class: "port-text", x: p.x * S, y: (p.y - (p.kind === "any" ? 0 : 0.06)) * S, "font-size": 0.17 * S,
      }, g);
      label.textContent = `${p.ratio}:1`;
      if (p.kind !== "any") {
        el("circle", { class: `port-dot tile ${p.kind}`, cx: p.x * S, cy: (p.y + 0.12) * S, r: 0.065 * S }, g);
      }
    }
  }

  function drawRobber(tileId, layer) {
    const t = board.tiles[tileId];
    const x = t.x * S;
    const y = (t.y + (t.number ? -0.32 : 0.15)) * S; // sits above the token so the number stays readable
    const g = el("g", { class: "robber" }, layer);
    el("circle", { cx: x, cy: y - 0.2 * S, r: 0.1 * S }, g);
    el("path", {
      d: `M${x - 0.07 * S},${y - 0.11 * S} L${x + 0.07 * S},${y - 0.11 * S} L${x + 0.15 * S},${y + 0.2 * S} L${x - 0.15 * S},${y + 0.2 * S} Z`,
    }, g);
    el("ellipse", { cx: x, cy: y + 0.2 * S, rx: 0.18 * S, ry: 0.05 * S }, g);
  }

  // Road endpoints pulled in a little so roads don't overlap the buildings.
  function roadEnds(eid, inset = 0.2) {
    const e = board.edges[eid];
    const a = board.vertices[e.a];
    const b = board.vertices[e.b];
    const lerp = (p, q, t) => (p + (q - p) * t) * S;
    return { x1: lerp(a.x, b.x, inset), y1: lerp(a.y, b.y, inset), x2: lerp(a.x, b.x, 1 - inset), y2: lerp(a.y, b.y, 1 - inset) };
  }

  const SETTLEMENT = "M-0.15,0.12 L-0.15,-0.04 L0,-0.18 L0.15,-0.04 L0.15,0.12 Z";
  const CITY = "M-0.25,0.15 L-0.25,-0.03 L-0.07,-0.03 L-0.07,-0.13 L0.06,-0.25 L0.19,-0.13 L0.19,0.15 Z";

  const KNIGHT = "M-0.15,-0.13 L0.15,-0.13 L0.15,0.03 Q0.15,0.16 0,0.22 Q-0.15,0.16 -0.15,0.03 Z"; // a shield

  function drawPieces(state, layer) {
    // city walls sit under their cities
    for (const [vid, pid] of Object.entries(state.walls || {})) {
      const v = board.vertices[+vid];
      el("rect", {
        class: `wall pc${pid}`, x: (v.x - 0.3) * S, y: (v.y - 0.3) * S, width: 0.6 * S, height: 0.6 * S, rx: 0.12 * S,
      }, layer);
    }
    for (const [eid, pid] of Object.entries(state.roads)) {
      const g = el("g", { class: `pc${pid}` }, layer);
      el("line", { class: "road-edge", ...roadEnds(+eid) }, g);
      el("line", { class: "road-piece", ...roadEnds(+eid) }, g);
    }
    for (const [vid, b] of Object.entries(state.buildings)) {
      const v = board.vertices[+vid];
      el("path", {
        class: `building pc${b.player}`,
        d: b.type === "city" ? CITY : SETTLEMENT,
        transform: `translate(${v.x * S} ${v.y * S}) scale(${S * 1.35})`,
        "vector-effect": "non-scaling-stroke",
      }, layer);
    }
    // metropolis: a flag in the improvement's color above the city
    for (const [track, m] of Object.entries(state.metropolis || {})) {
      if (!m) continue;
      const v = board.vertices[m.vertex];
      const x = (v.x + 0.12) * S, y = (v.y - 0.42) * S;
      el("line", { class: "metro-pole", x1: x, y1: y, x2: x, y2: y + 0.24 * S }, layer);
      el("path", { class: `metro-flag track-${track}`, d: `M${x},${y} L${x + 0.2 * S},${y + 0.06 * S} L${x},${y + 0.12 * S} Z` }, layer);
    }
    // knights: a shield with one bar per level; inactive knights are faded
    for (const [vid, k] of Object.entries(state.knights || {})) {
      const v = board.vertices[+vid];
      const g = el("g", { class: `knight pc${k.player} ${k.active ? "active" : "inactive"}`,
        transform: `translate(${v.x * S} ${v.y * S}) scale(${S * 1.3})` }, layer);
      el("path", { class: "knight-body", d: KNIGHT, "vector-effect": "non-scaling-stroke" }, g);
      for (let i = 0; i < k.level; i++) {
        el("rect", { class: "knight-bar", x: -0.09, y: -0.08 + i * 0.075, width: 0.18, height: 0.04, rx: 0.015 }, g);
      }
    }
    if (state.merchant) {
      const t = board.tiles[state.merchant.tile];
      const x = (t.x + 0.42) * S, y = (t.y - 0.18) * S;
      const g = el("g", { class: `merchant pc${state.merchant.player}` }, layer);
      el("circle", { cx: x, cy: y, r: 0.16 * S }, g);
      const label = el("text", { x, y, "font-size": 0.18 * S }, g);
      label.textContent = "M";
    }
  }

  // ui.targets = { vertices, edges, tiles, selected } lists the things you can click right now.
  function drawTargets(state, ui, layer) {
    const t = ui.targets || {};
    const selected = new Set(t.selected || []);
    for (const vid of t.vertices || []) {
      const v = board.vertices[vid];
      const c = el("circle", { class: `spot live${selected.has(vid) ? " picked" : ""}`, cx: v.x * S, cy: v.y * S, r: 0.17 * S }, layer);
      c.addEventListener("click", () => ui.onVertex(vid));
    }
    for (const eid of t.edges || []) {
      const line = el("line", { class: "edge-spot live", ...roadEnds(eid, 0.18) }, layer);
      line.addEventListener("click", () => ui.onEdge(eid));
    }
    for (const tid of t.tiles || []) {
      const tile = board.tiles[tid];
      const poly = el("polygon", { class: `tile-target${selected.has(tid) ? " picked" : ""}`, points: toAttr(hexPoints(tile.x, tile.y, 0.9)) }, layer);
      poly.addEventListener("click", () => ui.onTile(tid));
    }
  }

  function render(newBoard) {
    board = newBoard;
    svg.innerHTML = "";
    layers = Object.fromEntries(
      ["sea", "ports", "tiles", "pieces", "robber", "targets"].map((n) => [n, el("g", { id: `layer-${n}` }, svg)])
    );
    drawSea(layers.sea);
    drawPorts(layers.ports);
    drawTiles(layers.tiles);
    drawRobber(board.robber_tile, layers.robber);
  }

  function drawState(state, ui) {
    if (board !== state.board && (!board || board.seed !== state.board.seed)) render(state.board);
    for (const n of ["pieces", "robber", "targets"]) layers[n].innerHTML = "";
    drawPieces(state, layers.pieces);
    drawRobber(state.robber, layers.robber);
    drawTargets(state, ui, layers.targets);
    const t = ui.targets || {};
    svg.classList.toggle("picking", Boolean((t.vertices || []).length || (t.edges || []).length || (t.tiles || []).length));
  }

  return { render, drawState };
})();
