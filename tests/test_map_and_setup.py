# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
import random

import pytest
from tests.conftest import KING

from beastborn import constant as C
from beastborn.domain import Board, Position, TerrainType, load_roster
from beastborn.game import new_game
from beastborn.game.setup import custom_game, make_army
from beastborn.game.map_generator import corner_positions, generate_board, spawn_zone


def test_army_size_comes_from_constants(roster, monkeypatch):
    monkeypatch.setattr(C, "BIG_RATS_PER_PLAYER", 0)
    monkeypatch.setattr(C, "PEASANTS_PER_PLAYER", 3)
    monkeypatch.setattr(C, "ARCHERS_PER_PLAYER", 2)
    assert [u.key for u in make_army(roster)] == [C.UNIT_BOSS] + [C.UNIT_PEASANT] * 3 + [C.UNIT_ARCHER] * 2


def test_units_file_has_every_army_unit():
    real = load_roster()  # beastborn/data/units.json: only its keys are checked, never its stats
    assert real.boss.key == C.UNIT_BOSS
    assert {C.UNIT_BOSS, C.UNIT_BIG_RAT, C.UNIT_PEASANT, C.UNIT_ARCHER} <= {u.key for u in real}
    assert len(new_game(seed=1, roster=real).view().units) == 2 * (1 + C.UNITS_PER_PLAYER)


def test_every_game_is_two_players_on_a_10x10_map():
    view = new_game(seed=1).view()
    assert (view.board.width, view.board.height) == (C.MAP_SIZE, C.MAP_SIZE) == (10, 10)
    assert [p.name for p in view.players] == ["Player 1", "Player 2"]
    assert {u.owner for u in view.units} == {0, 1}


@pytest.mark.parametrize("names", [[], ["Solo"], ["a", "b", "c"]])
def test_new_game_needs_one_name_per_player(names):
    with pytest.raises(ValueError):
        new_game(seed=1, player_names=names)


def test_custom_game_has_two_players():
    board = Board.from_strings(["...."])
    assert len(custom_game(board, [(0, KING, (0, 0)), (1, KING, (3, 0))]).view().players) == C.NUM_PLAYERS
    with pytest.raises(ValueError):
        custom_game(board, [(0, KING, (0, 0)), (2, KING, (3, 0))])


def test_spawn_zones_fit_the_map():
    assert C.MAP_SIZE >= 2 * C.SPAWN_ZONE_SIZE
    assert C.UNITS_PER_PLAYER + 1 <= C.SPAWN_ZONE_SIZE**2  # Boss + units


def test_two_players_start_in_opposite_corners():
    assert corner_positions() == [Position(0, 0), Position(9, 9)]


@pytest.mark.parametrize("seed", range(25))
def test_generated_board_rules(seed):
    board = generate_board(random.Random(seed))
    assert (board.width, board.height) == (C.MAP_SIZE, C.MAP_SIZE)
    for pos in board.positions():
        tile = board.tile(pos)
        assert 0 <= tile.elevation <= C.MAX_ELEVATION
        if C.SMOOTH_ELEVATION:
            for n in board.neighbours(pos):
                assert abs(tile.elevation - board.tile(n).elevation) <= 1
    last = C.MAP_SIZE - 1
    for corner in (Position(0, 0), Position(last, last), Position(last, 0), Position(0, last)):  # all four stay flat
        for pos in spawn_zone(corner):
            assert board.tile(pos).terrain is TerrainType.GRASS and board.tile(pos).elevation == 0


@pytest.mark.parametrize("seed", range(200))
def test_mud_is_never_high_ground(seed):
    board = generate_board(random.Random(seed))
    for pos in board.positions():
        if board.tile(pos).terrain is TerrainType.MUD:
            assert board.tile(pos).elevation == 0, pos


def test_maps_have_hills_and_mud():
    tiles = [generate_board(random.Random(s)) for s in range(10)]
    all_tiles = [b.tile(p) for b in tiles for p in b.positions()]
    assert any(t.elevation == C.MAX_ELEVATION for t in all_tiles)
    assert any(t.terrain is TerrainType.MUD for t in all_tiles)


def test_same_seed_same_game():
    a, b = new_game(seed=123).view(), new_game(seed=123).view()
    assert str(a.board) == str(b.board)
    assert [(u.stats.key, u.position) for u in a.units] == [(u.stats.key, u.position) for u in b.units]
    c = new_game(seed=124).view()
    assert str(a.board) != str(c.board)
