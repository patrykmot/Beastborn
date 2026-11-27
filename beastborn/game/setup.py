# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Creating a new game: map, players, armies."""
from __future__ import annotations

import random
from collections.abc import Sequence

from beastborn import constant as C
from beastborn.domain.board import Board
from beastborn.domain.player import Player
from beastborn.domain.position import Position
from beastborn.domain.roster import Roster, load_roster
from beastborn.domain.unit import UnitState, UnitStats
from beastborn.engine.interface import CalculationEngine
from beastborn.engine.standard_engine import StandardCalculationEngine
from beastborn.game.listener import GameListener
from beastborn.game.map_generator import corner_positions, generate_board, spawn_positions
from beastborn.game.maps import GameMap
from beastborn.game.state import GameState
from beastborn.game.state_machine import GameStateMachine

Placement = tuple[int, UnitStats, tuple[int, int]]  # (owner, stats, (x, y))


def new_game(
    seed: int | None = None,
    engine: CalculationEngine | None = None,
    roster: Roster | None = None,
    player_names: Sequence[str] | None = None,
    start: bool = True,
    listeners: Sequence[GameListener] = (),
    max_turns: int | None = None,
) -> GameStateMachine:
    """A ``NUM_PLAYERS``-player game on a random ``MAP_SIZE`` x ``MAP_SIZE`` map, the same army (see ``make_army``)
    in each player's corner.

    The same seed always produces the same map. ``player_names``: one per player (default ``Player 1``,
    ``Player 2``). ``listeners``: given to the ``GameStateMachine``. ``max_turns``: the game's turn limit, the sands
    of time (``MAX_GAME_TURNS`` in every game with a bot); None = no limit.
    """
    engine = engine or StandardCalculationEngine()
    roster = roster or load_roster()
    if seed is None:
        seed = random.SystemRandom().randrange(C.SEED_RANGE)
    rng: random.Random = random.Random(seed)

    players: list[Player] = make_players(player_names)  # validates the names first
    board: Board = generate_board(rng)
    armies: list[list[UnitStats]] = [make_army(roster) for _ in players]

    units: dict[int, UnitState] = place_armies(board, corner_positions(), armies, engine)
    state: GameState = GameState(board=board, players=players, units=units, seed=seed, max_turns=_limit(max_turns))
    return _create_machine(state, engine, start, listeners)


def map_game(
    game_map: GameMap,
    engine: CalculationEngine | None = None,
    roster: Roster | None = None,
    player_names: Sequence[str] | None = None,
    start: bool = True,
    listeners: Sequence[GameListener] = (),
    max_turns: int | None = None,
) -> GameStateMachine:
    """A game on a hand-made map (beastborn/data/maps.json): the same armies as ``new_game``, each Boss on its
    map's start tile and the other units on the free tiles closest to it. Such a game has no seed.
    ``max_turns``: as in ``new_game``.
    """
    engine = engine or StandardCalculationEngine()
    roster = roster or load_roster()
    players: list[Player] = make_players(player_names)  # validates the names first
    armies: list[list[UnitStats]] = [make_army(roster) for _ in players]
    units: dict[int, UnitState] = place_armies(game_map.board, list(game_map.starts), armies, engine)
    state: GameState = GameState(board=game_map.board, players=players, units=units, map_name=game_map.name,
                                  map_key=game_map.key, max_turns=_limit(max_turns))
    return _create_machine(state, engine, start, listeners)


def custom_game(
    board: Board,
    placements: list[Placement],
    engine: CalculationEngine | None = None,
    start: bool = True,
    listeners: Sequence[GameListener] = (),
    max_turns: int | None = None,
) -> GameStateMachine:
    """A game on a hand-made board: ``placements`` = [(owner, stats, (x, y)), ...]. For tests and scenarios.
    ``max_turns``: as in ``new_game``.

    The board may have any size (small boards keep tests short); there are always ``NUM_PLAYERS`` players.
    """
    for owner, _stats, _xy in placements:
        if not 0 <= owner < C.NUM_PLAYERS:
            raise ValueError(f"Unit owner must be a player from 0 to {C.NUM_PLAYERS - 1}, got {owner}")
    engine = engine or StandardCalculationEngine()
    units: dict[int, UnitState] = {
        unit_id: make_unit(unit_id, owner, stats, Position(*xy), engine)
        for unit_id, (owner, stats, xy) in enumerate(placements, start=1)
    }
    state: GameState = GameState(board=board, players=make_players(), units=units, max_turns=_limit(max_turns))
    return _create_machine(state, engine, start, listeners)


def make_army(roster: Roster) -> list[UnitStats]:
    """Boss first (it gets the corner), then ``*_PER_PLAYER`` units of each kind (constant.py)."""
    counts: list[tuple[str, int]] = [
        (C.UNIT_BIG_RAT, C.BIG_RATS_PER_PLAYER),
        (C.UNIT_PEASANT, C.PEASANTS_PER_PLAYER),
        (C.UNIT_ARCHER, C.ARCHERS_PER_PLAYER),
    ]
    return [roster.boss] + [roster[key] for key, count in counts for _ in range(count)]


def make_players(names: Sequence[str] | None = None) -> list[Player]:
    """The ``NUM_PLAYERS`` players: ``Player 1``, ``Player 2`` unless ``names`` (one per player) are given."""
    if names is None:
        names = [C.PLAYER_NAME_TEMPLATE.format(number=i + 1) for i in range(C.NUM_PLAYERS)]
    if len(names) != C.NUM_PLAYERS:
        raise ValueError(f"A game has {C.NUM_PLAYERS} players, got {len(names)} names")
    return [Player(i, name) for i, name in enumerate(names)]


def place_armies(
    board: Board, corners: list[Position], armies: list[list[UnitStats]], engine: CalculationEngine
) -> dict[int, UnitState]:
    units: dict[int, UnitState] = {}
    taken: set[Position] = set()
    next_id: int = 1
    for owner, (corner, army) in enumerate(zip(corners, armies)):
        spots: list[Position] = spawn_positions(board, corner, len(army), taken)  # Boss gets the corner itself
        for stats, pos in zip(army, spots):
            units[next_id] = make_unit(next_id, owner, stats, pos, engine)
            taken.add(pos)
            next_id += 1
    return units


def make_unit(unit_id: int, owner: int, stats: UnitStats, pos: Position, engine: CalculationEngine) -> UnitState:
    return UnitState(
        id=unit_id,
        owner=owner,
        stats=stats,
        position=pos,
        hp=stats.hp,
        energy=engine.initial_energy(stats),
        defense=stats.defense,
    )


def _limit(max_turns: int | None) -> int | None:
    if max_turns is not None and max_turns < 1:
        raise ValueError(f"max_turns must be at least 1 or None (no limit), got {max_turns}")
    return max_turns


def _create_machine(
    state: GameState, engine: CalculationEngine, start: bool, listeners: Sequence[GameListener]
) -> GameStateMachine:
    gsm: GameStateMachine = GameStateMachine(state, engine, listeners)
    if start:
        gsm.start()
    return gsm
