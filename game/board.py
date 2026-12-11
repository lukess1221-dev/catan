"""Board generation.

Two islands:
  base -> 19 hexes in rows of 3-4-5-4-3, 18 number tokens, 9 harbors (2-4 players)
  big  -> 30 hexes in rows of 3-4-5-6-5-4-3, 28 number tokens, 11 harbors
          (the 5-6 player expansion)

Geometry uses pointy-top hexes with unit size (center to corner = 1).
The browser scales these coordinates up, so the server never cares about pixels.

The board is a graph:
  tiles    -> land hexes, each with a resource and a number token
  vertices -> corners where settlements and cities go
  edges    -> sides where roads go
  ports    -> harbors, each touching two coastal vertices
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, field

SQRT3 = math.sqrt(3)

RESOURCES = ["wood", "brick", "sheep", "wheat", "ore"]

LAYOUTS = {
    "base": {
        "rows": [3, 4, 5, 4, 3],
        "tiles": ["wood"] * 4 + ["sheep"] * 4 + ["wheat"] * 4 + ["brick"] * 3 + ["ore"] * 3 + ["desert"],
        "numbers": [2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 10, 11, 11, 12],
        "ports": ["any"] * 4 + RESOURCES,
    },
    # 5-6 player expansion: adds 1 desert and 2 each of the other terrains,
    # uses its own 28 number tokens, and 2 extra harbors (one 3:1, one wool 2:1).
    "big": {
        "rows": [3, 4, 5, 6, 5, 4, 3],
        "tiles": ["wood"] * 6 + ["sheep"] * 6 + ["wheat"] * 6 + ["brick"] * 5 + ["ore"] * 5 + ["desert"] * 2,
        "numbers": [2, 2] + [n for n in (3, 4, 5, 6, 8, 9, 10, 11) for _ in range(3)] + [12, 12],
        "ports": ["any"] * 5 + RESOURCES + ["sheep"],
    },
}
# Backwards-compatible names for the base island
TILE_BAG = LAYOUTS["base"]["tiles"]
NUMBER_BAG = LAYOUTS["base"]["numbers"]
PORT_BAG = LAYOUTS["base"]["ports"]
HOT_NUMBERS = {6, 8}
# Number of dots under a token = how many of the 36 dice combinations roll it.
PIPS = {2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 8: 5, 9: 4, 10: 3, 11: 2, 12: 1}

AXIAL_NEIGHBORS = [(1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)]


@dataclass
class Tile:
    id: int
    q: int
    r: int
    x: float
    y: float
    resource: str
    number: int | None = None
    vertices: list[int] = field(default_factory=list)


@dataclass
class Vertex:
    id: int
    x: float
    y: float
    tiles: list[int] = field(default_factory=list)
    neighbors: list[int] = field(default_factory=list)
    edges: list[int] = field(default_factory=list)
    port: int | None = None


@dataclass
class Edge:
    id: int
    a: int
    b: int
    tiles: list[int] = field(default_factory=list)


@dataclass
class Port:
    id: int
    kind: str  # "any" or a resource name
    ratio: int  # 3 for "any", 2 for a specific resource
    vertices: list[int]
    x: float  # where to draw the harbor, out in the water
    y: float


@dataclass
class Board:
    seed: int
    tiles: list[Tile]
    vertices: list[Vertex]
    edges: list[Edge]
    ports: list[Port]
    robber_tile: int
    variant: str = "base"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["pips"] = PIPS
        return data


def row_coords(rows: list[int]) -> list[tuple[int, int]]:
    """Axial coordinates for an island given its row lengths, top row first.
    Each row is centered under the one above it."""
    coords = []
    half = len(rows) // 2
    for i, length in enumerate(rows):
        r = i - half
        q_start = math.floor(-(length - 1) / 2 - r / 2 + 0.5)
        coords += [(q, r) for q in range(q_start, q_start + length)]
    return coords


def hex_coords(radius: int = 2) -> list[tuple[int, int]]:
    """Axial coordinates of a regular hexagon-shaped island, top row first."""
    return row_coords([2 * radius + 1 - abs(r) for r in range(-radius, radius + 1)])


def hex_center(q: int, r: int) -> tuple[float, float]:
    return SQRT3 * (q + r / 2), 1.5 * r


def hex_corners(q: int, r: int) -> list[tuple[float, float]]:
    cx, cy = hex_center(q, r)
    corners = []
    for i in range(6):
        angle = math.radians(60 * i - 30)
        corners.append((cx + math.cos(angle), cy + math.sin(angle)))
    return corners


def _build_graph(coords):
    """Create tiles (without resources yet), plus deduplicated vertices and edges."""
    tiles: list[Tile] = []
    vertices: list[Vertex] = []
    edges: list[Edge] = []
    vertex_by_key: dict[tuple[float, float], int] = {}
    edge_by_key: dict[tuple[int, int], int] = {}

    for tile_id, (q, r) in enumerate(coords):
        x, y = hex_center(q, r)
        tile = Tile(id=tile_id, q=q, r=r, x=round(x, 4), y=round(y, 4), resource="")
        for cx, cy in hex_corners(q, r):
            key = (round(cx, 3), round(cy, 3))
            if key not in vertex_by_key:
                vertex_by_key[key] = len(vertices)
                vertices.append(Vertex(id=len(vertices), x=round(cx, 4), y=round(cy, 4)))
            vid = vertex_by_key[key]
            vertices[vid].tiles.append(tile_id)
            tile.vertices.append(vid)
        tiles.append(tile)

        for i in range(6):
            a, b = tile.vertices[i], tile.vertices[(i + 1) % 6]
            key = (min(a, b), max(a, b))
            if key not in edge_by_key:
                edge_by_key[key] = len(edges)
                edges.append(Edge(id=len(edges), a=key[0], b=key[1]))
                vertices[a].neighbors.append(b)
                vertices[b].neighbors.append(a)
                vertices[a].edges.append(edge_by_key[key])
                vertices[b].edges.append(edge_by_key[key])
            edges[edge_by_key[key]].tiles.append(tile_id)

    return tiles, vertices, edges


def tile_neighbors(tiles: list[Tile]) -> dict[int, list[int]]:
    by_coord = {(t.q, t.r): t.id for t in tiles}
    return {
        t.id: [by_coord[(t.q + dq, t.r + dr)] for dq, dr in AXIAL_NEIGHBORS if (t.q + dq, t.r + dr) in by_coord]
        for t in tiles
    }


def _place_numbers(tiles: list[Tile], numbers: list[int], rng: random.Random) -> None:
    """Deal number tokens so no two red numbers (6 and 8) touch.
    Red tokens go down first on tiles that don't touch each other, then the rest fill in."""
    neighbors = tile_neighbors(tiles)
    land = [t for t in tiles if t.resource != "desert"]
    hot = [n for n in numbers if n in HOT_NUMBERS]
    cold = [n for n in numbers if n not in HOT_NUMBERS]
    while True:
        order = land[:]
        rng.shuffle(order)
        chosen, blocked = [], set()
        for t in order:
            if len(chosen) == len(hot):
                break
            if t.id not in blocked:
                chosen.append(t)
                blocked.add(t.id)
                blocked.update(neighbors[t.id])
        if len(chosen) == len(hot):
            break
    rng.shuffle(hot)
    rng.shuffle(cold)
    for tile, n in zip(chosen, hot):
        tile.number = n
    for tile, n in zip([t for t in land if t not in chosen], cold):
        tile.number = n


def _port_gaps(coastal: int, count: int) -> list[int]:
    """Spread harbors evenly around the coast. The base island uses the classic 3-3-4 rhythm."""
    if coastal == 30 and count == 9:
        return [3, 3, 4, 3, 3, 4, 3, 3, 4]
    spots = [round(i * coastal / count) for i in range(count)] + [coastal]
    return [b - a for a, b in zip(spots, spots[1:])]


def _place_ports(tiles, vertices, edges, kinds: list[str], rng: random.Random) -> list[Port]:
    coastal = [e for e in edges if len(e.tiles) == 1]
    cx = sum(t.x for t in tiles) / len(tiles)
    cy = sum(t.y for t in tiles) / len(tiles)

    def midpoint(e: Edge):
        return (vertices[e.a].x + vertices[e.b].x) / 2, (vertices[e.a].y + vertices[e.b].y) / 2

    coastal.sort(key=lambda e: math.atan2(midpoint(e)[1] - cy, midpoint(e)[0] - cx))
    kinds = kinds[:]
    rng.shuffle(kinds)
    gaps = _port_gaps(len(coastal), len(kinds))
    index = rng.randrange(len(coastal))

    ports = []
    for port_id, (gap, kind) in enumerate(zip(gaps, kinds)):
        edge = coastal[index % len(coastal)]
        mx, my = midpoint(edge)
        tile = tiles[edge.tiles[0]]
        dx, dy = mx - tile.x, my - tile.y
        length = math.hypot(dx, dy)
        px, py = mx + dx / length * 0.62, my + dy / length * 0.62
        port = Port(
            id=port_id,
            kind=kind,
            ratio=3 if kind == "any" else 2,
            vertices=[edge.a, edge.b],
            x=round(px, 4),
            y=round(py, 4),
        )
        for vid in port.vertices:
            vertices[vid].port = port_id
        ports.append(port)
        index += gap
    return ports


def generate_board(seed: int | None = None, variant: str = "base") -> Board:
    if variant not in LAYOUTS:
        raise ValueError(f"Unknown board: {variant}")
    layout = LAYOUTS[variant]
    if seed is None:
        seed = random.randrange(1, 1_000_000)
    rng = random.Random(seed)

    tiles, vertices, edges = _build_graph(row_coords(layout["rows"]))

    resources = layout["tiles"][:]
    rng.shuffle(resources)
    for tile, resource in zip(tiles, resources):
        tile.resource = resource

    _place_numbers(tiles, layout["numbers"], rng)
    ports = _place_ports(tiles, vertices, edges, layout["ports"], rng)
    robber = next(t.id for t in tiles if t.resource == "desert")

    return Board(
        seed=seed, tiles=tiles, vertices=vertices, edges=edges, ports=ports, robber_tile=robber, variant=variant
    )
