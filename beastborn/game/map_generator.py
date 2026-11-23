# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Random (seeded) battlefield generation.

RNG is allowed here: it only shapes the map. Combat itself has no randomness.
"""
from __future__ import annotations

import random

from beastborn import constant as C
from beastborn.domain.board import Board
from beastborn.domain.position import Position
from beastborn.domain.terrain import TerrainType, Tile

Grid = list[list[int]]


def corner_positions() -> list[Position]:
    """Where each player's Boss starts: P1 top-left, P2 bottom-right (they face each other)."""
    last: int = C.MAP_SIZE - 1
    return [Position(0, 0), Position(last, last)]


def spawn_zone(corner: Position, size: int = C.SPAWN_ZONE_SIZE) -> set[Position]:
    """The ``size`` x ``size`` square of tiles in ``corner``."""
    xs: range = range(0, size) if corner.x == 0 else range(C.MAP_SIZE - size, C.MAP_SIZE)
    ys: range = range(0, size) if corner.y == 0 else range(C.MAP_SIZE - size, C.MAP_SIZE)
    return {Position(x, y) for x in xs for y in ys}


def _all_corners() -> list[Position]:
    """The four corners of the map: the two spawn corners and the two empty ones."""
    last: int = C.MAP_SIZE - 1
    return [Position(0, 0), Position(last, last), Position(last, 0), Position(0, last)]


def _density_count(per_100_tiles: int, minimum: int) -> int:
    """How many features (hills, mud patches) the map gets."""
    return max(minimum, C.MAP_SIZE * C.MAP_SIZE * per_100_tiles // C.TILES_PER_DENSITY_UNIT)


def generate_board(rng: random.Random) -> Board:
    """A random ``MAP_SIZE`` x ``MAP_SIZE`` map; the same ``rng`` state always gives the same map."""
    w = h = C.MAP_SIZE
    terrain: list[list[TerrainType]] = [[TerrainType.GRASS] * w for _ in range(h)]
    elevation: Grid = [[0] * w for _ in range(h)]

    protected: set[Position] = set()
    # All four corners stay flat grass, not only the two spawn corners (as when 3-4 player games existed).
    for corner in _all_corners():
        protected |= spawn_zone(corner)
    free: list[Position] = [Position(x, y) for y in range(h) for x in range(w) if Position(x, y) not in protected]

    # Hills: a raised diamond (base level) with a peak (base level .. MAX_ELEVATION) in the middle.
    for _ in range(_density_count(C.HILLS_PER_100_TILES, C.MIN_HILLS)):
        centre: Position = rng.choice(free)
        peak: int = rng.randint(C.HILL_BASE_ELEVATION, C.MAX_ELEVATION)
        for p in (centre, *centre.neighbours()):
            if p.inside(w, h):
                elevation[p.y][p.x] = max(elevation[p.y][p.x], C.HILL_BASE_ELEVATION)
        elevation[centre.y][centre.x] = max(elevation[centre.y][centre.x], peak)

    # Mud: short random walks.
    for _ in range(_density_count(C.MUD_PATCHES_PER_100_TILES, C.MIN_MUD_PATCHES)):
        pos: Position = rng.choice(free)
        for _ in range(rng.randint(C.MUD_WALK_MIN_STEPS, C.MUD_WALK_MAX_STEPS)):
            terrain[pos.y][pos.x] = TerrainType.MUD
            step: Position = rng.choice(pos.neighbours())
            if step.inside(w, h):
                pos = step

    # Spawn zones: flat grass.
    for p in protected:
        terrain[p.y][p.x] = TerrainType.GRASS
        elevation[p.y][p.x] = 0

    # Mud is never high ground: always level 0 (smoothing below only lowers tiles, so it stays 0).
    for y in range(h):
        for x in range(w):
            if terrain[y][x] is TerrainType.MUD:
                elevation[y][x] = 0

    for row in elevation:
        for x, value in enumerate(row):
            row[x] = max(0, min(C.MAX_ELEVATION, value))

    if C.SMOOTH_ELEVATION:
        _smooth(elevation, w, h)

    return Board([[Tile(terrain[y][x], elevation[y][x]) for x in range(w)] for y in range(h)])


def _smooth(elevation: Grid, w: int, h: int) -> None:
    """Lower tiles until no tile is more than 1 level above a neighbour."""
    changed: bool = True
    while changed:
        changed = False
        for y in range(h):
            for x in range(w):
                for p in Position(x, y).neighbours():
                    if p.inside(w, h) and elevation[y][x] > elevation[p.y][p.x] + 1:
                        elevation[y][x] = elevation[p.y][p.x] + 1
                        changed = True


def spawn_positions(board: Board, corner: Position, count: int, taken: set[Position]) -> list[Position]:
    """The ``count`` free tiles closest to ``corner`` (deterministic order).

    Diagonal tiles are filled last at each distance, so the Boss is not boxed in on turn 1.
    """

    def key(p: Position) -> tuple[int, bool, int, int]:
        dx: int = abs(p.x - corner.x)
        dy: int = abs(p.y - corner.y)
        return (dx + dy, dx == dy, p.y, p.x)

    candidates: list[Position] = sorted((p for p in board.positions() if p not in taken), key=key)
    if len(candidates) < count:
        raise ValueError("Not enough free tiles to place units")
    return candidates[:count]
