from collections import Counter

import pytest

from game.board import HOT_NUMBERS, NUMBER_BAG, generate_board, tile_neighbors

SEEDS = range(1, 201)


@pytest.mark.parametrize("seed", [1, 42, 999])
def test_graph_sizes(seed):
    board = generate_board(seed)
    assert len(board.tiles) == 19
    assert len(board.vertices) == 54
    assert len(board.edges) == 72
    assert len(board.ports) == 9
    assert sum(1 for e in board.edges if len(e.tiles) == 1) == 30


def test_resource_and_number_counts():
    board = generate_board(7)
    assert Counter(t.resource for t in board.tiles) == {
        "wood": 4, "sheep": 4, "wheat": 4, "brick": 3, "ore": 3, "desert": 1,
    }
    numbers = sorted(t.number for t in board.tiles if t.number is not None)
    assert numbers == sorted(NUMBER_BAG)
    desert = next(t for t in board.tiles if t.resource == "desert")
    assert desert.number is None
    assert board.robber_tile == desert.id


@pytest.mark.parametrize("seed", SEEDS)
def test_red_numbers_never_touch(seed):
    board = generate_board(seed)
    neighbors = tile_neighbors(board.tiles)
    for t in board.tiles:
        if t.number in HOT_NUMBERS:
            assert all(board.tiles[n].number not in HOT_NUMBERS for n in neighbors[t.id])


@pytest.mark.parametrize("seed", SEEDS)
def test_ports_are_coastal_and_apart(seed):
    board = generate_board(seed)
    used = [v for p in board.ports for v in p.vertices]
    assert len(used) == len(set(used)), "two ports share a corner"
    for vid in used:
        assert len(board.vertices[vid].tiles) < 3, "port corner is inland"
    assert Counter(p.kind for p in board.ports) == {
        "any": 4, "wood": 1, "brick": 1, "sheep": 1, "wheat": 1, "ore": 1,
    }


def test_vertex_degrees():
    board = generate_board(3)
    for v in board.vertices:
        assert 2 <= len(v.neighbors) <= 3
        assert len(v.neighbors) == len(v.edges)


def test_same_seed_same_board():
    assert generate_board(123).to_dict() == generate_board(123).to_dict()
    assert generate_board(123).to_dict() != generate_board(124).to_dict()


# ---------------------------------------------------------------- 5-6 player island


@pytest.mark.parametrize("seed", SEEDS)
def test_big_board_matches_the_expansion(seed):
    board = generate_board(seed, "big")
    assert board.variant == "big"
    assert len(board.tiles) == 30
    assert Counter(t.resource for t in board.tiles) == {
        "wood": 6, "sheep": 6, "wheat": 6, "brick": 5, "ore": 5, "desert": 2,
    }
    numbers = Counter(t.number for t in board.tiles if t.number)
    assert numbers == {2: 2, 12: 2, **{n: 3 for n in (3, 4, 5, 6, 8, 9, 10, 11)}}
    assert all(t.number is None for t in board.tiles if t.resource == "desert")
    assert Counter(p.kind for p in board.ports) == {
        "any": 5, "sheep": 2, "wood": 1, "brick": 1, "wheat": 1, "ore": 1,
    }
    used = [v for p in board.ports for v in p.vertices]
    assert len(used) == len(set(used))
    neighbors = tile_neighbors(board.tiles)
    for t in board.tiles:
        if t.number in HOT_NUMBERS:
            assert all(board.tiles[n].number not in HOT_NUMBERS for n in neighbors[t.id])
    assert board.tiles[board.robber_tile].resource == "desert"


def test_big_board_rows():
    board = generate_board(1, "big")
    rows = Counter(t.r for t in board.tiles)
    assert [rows[r] for r in sorted(rows)] == [3, 4, 5, 6, 5, 4, 3]
