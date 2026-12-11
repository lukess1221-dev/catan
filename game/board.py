"""Board generation for the base 3-4 player island.

Geometry uses pointy-top hexes with unit size (center to corner = 1).
The browser scales these coordinates up, so the server never cares about pixels.

The board is a graph:
  tiles    -> 19 land hexes, each with a resource and a number token
  vertices -> 54 corners where settlements and cities go
  edges    -> 72 sides where roads go
  ports    -> 9 harbors, each touching two coastal vertices
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, field

SQRT3 = math.sqrt(3)

RESOURCES = ["wood", "brick", "sheep", "wheat", "ore"]
TILE_BAG = ["wood"] * 4 + ["sheep"] * 4 + ["wheat"] * 4 + ["brick"] * 3 + ["ore"] * 3 + ["desert"]
NUMBER_BAG = [2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 10, 11, 11, 12]
PORT_BAG = ["any"] * 4 + RESOURCES
# Spacing (in coastal edges) between consecutive ports going around the island. Sums to 30.
PORT_GAPS = [3, 3, 4, 3, 3, 4, 3, 3, 4]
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

    def to_dict(self) -> dict:
        data = asdict(self)
        data["pips"] = PIPS
        return data


def hex_coords(radius: int = 2) -> list[tuple[int, int]]:
    """Axial coordinates of every hex within `radius` of the center, top row first."""
    coords = [
        (q, r)
        for r in range(-radius, radius + 1)
        for q in range(-radius, radius + 1)
        if abs(q + r) <= radius
    ]
    return sorted(coords, key=lambda c: (c[1], c[0]))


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


def _place_numbers(tiles: list[Tile], rng: random.Random) -> None:
    """Shuffle number tokens until no two red numbers (6 and 8) touch."""
    neighbors = tile_neighbors(tiles)
    land = [t for t in tiles if t.resource != "desert"]
    while True:
        numbers = NUMBER_BAG[:]
        rng.shuffle(numbers)
        for tile, n in zip(land, numbers):
            tile.number = n
        clash = any(
            t.number in HOT_NUMBERS and any(tiles[n].number in HOT_NUMBERS for n in neighbors[t.id])
            for t in land
        )
        if not clash:
            return


def _place_ports(tiles, vertices, edges, rng: random.Random) -> list[Port]:
    coastal = [e for e in edges if len(e.tiles) == 1]

    def midpoint(e: Edge):
        return (vertices[e.a].x + vertices[e.b].x) / 2, (vertices[e.a].y + vertices[e.b].y) / 2

    coastal.sort(key=lambda e: math.atan2(midpoint(e)[1], midpoint(e)[0]))
    kinds = PORT_BAG[:]
    rng.shuffle(kinds)
    offset = rng.randrange(len(coastal))

    ports = []
    index = offset
    for port_id, (gap, kind) in enumerate(zip(PORT_GAPS, kinds)):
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


def generate_board(seed: int | None = None) -> Board:
    if seed is None:
        seed = random.randrange(1, 1_000_000)
    rng = random.Random(seed)

    tiles, vertices, edges = _build_graph(hex_coords(2))

    resources = TILE_BAG[:]
    rng.shuffle(resources)
    for tile, resource in zip(tiles, resources):
        tile.resource = resource

    _place_numbers(tiles, rng)
    ports = _place_ports(tiles, vertices, edges, rng)
    robber = next(t.id for t in tiles if t.resource == "desert")

    return Board(seed=seed, tiles=tiles, vertices=vertices, edges=edges, ports=ports, robber_tile=robber)
