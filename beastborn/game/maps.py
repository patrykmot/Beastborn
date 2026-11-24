# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Hand-made maps from ``beastborn/data/maps.json`` (the other kind of map is the random one, made from a seed).

The file is plain JSON meant to be edited by hand: every map row is one string, so the map can be read in a text
editor. The format is described in ``beastborn/constant.py`` ("hand-made maps") and in the file's ``_comment``.
``load_maps`` checks every rule and names the map, grid and row of the first problem it finds.
"""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from beastborn import constant as C
from beastborn.domain.board import Board
from beastborn.domain.position import Position
from beastborn.domain.terrain import TerrainType

GRIDS: tuple[str, ...] = ("terrain", "elevation", "start")
_KEY: re.Pattern[str] = re.compile(C.MAP_KEY_PATTERN)


class MapError(ValueError):
    """The maps file breaks a rule; the message says which map and where."""


@dataclass(frozen=True)
class GameMap:
    key: str  # what the web client sends to play this map
    name: str  # label key of the map's name (labels_<language>.json)
    description: str  # label key of its description
    board: Board
    starts: tuple[Position, ...]  # where each player's Boss stands, by player index


def load_maps(path: Path = C.DEFAULT_MAPS_FILE) -> list[GameMap]:
    """Every map of the file, in the file's order (the first one is the default). ``MapError`` if any is wrong."""
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MapError(f"{path.name}: cannot read the maps file: {exc}") from exc
    return parse_maps(data, source=path.name)


def parse_maps(data: Any, source: str = "maps") -> list[GameMap]:
    """The maps of an already parsed maps file (``{"maps": [...]}``)."""
    if not isinstance(data, dict) or not isinstance(data.get("maps"), list):
        raise MapError(f'{source}: expected {{"maps": [ ... ]}}')
    if not data["maps"]:
        raise MapError(f"{source}: there must be at least one map")
    maps: list[GameMap] = []
    for index, entry in enumerate(data["maps"]):
        game_map: GameMap = parse_map(entry, where=f"{source}: map {index + 1}")
        if any(m.key == game_map.key for m in maps):
            raise MapError(f"{source}: map key '{game_map.key}' is used twice")
        maps.append(game_map)
    return maps


def find_map(maps: Sequence[GameMap], key: str) -> GameMap | None:
    return next((m for m in maps if m.key == key), None)


def parse_map(entry: Any, where: str = "map") -> GameMap:
    if not isinstance(entry, dict):
        raise MapError(f"{where}: a map must be a JSON object")
    key: Any = entry.get("key")
    if not isinstance(key, str) or len(key) > C.MAP_KEY_MAX_LENGTH or not _KEY.fullmatch(key):
        raise MapError(f"{where}: 'key' must be lowercase letters, digits and _ (got {key!r})")
    where = f"{where} '{key}'"
    texts: list[str] = []
    for field in ("name", "description"):
        value: Any = entry.get(field)
        if not isinstance(value, str) or not value:
            raise MapError(f"{where}: '{field}' must be a label key (text)")
        texts.append(value)
    grids: dict[str, list[str]] = {name: _grid(entry, name, where) for name in GRIDS}

    terrain: list[str] = grids["terrain"]
    elevation: list[str] = grids["elevation"]
    for y in range(C.MAP_SIZE):
        for x in range(C.MAP_SIZE):
            if terrain[y][x] not in C.TERRAIN_SYMBOLS:
                symbols: str = ", ".join(f"'{s}' = {v}" for s, v in C.TERRAIN_SYMBOLS.items())
                raise MapError(f"{where}: terrain row {y + 1}, column {x + 1}: '{terrain[y][x]}' is not {symbols}")
            if not elevation[y][x].isdigit() or int(elevation[y][x]) > C.MAX_ELEVATION:
                raise MapError(
                    f"{where}: elevation row {y + 1}, column {x + 1}: '{elevation[y][x]}' is not 0..{C.MAX_ELEVATION}"
                )
    board: Board = Board.from_strings(terrain, elevation)
    _check_board(board, where)
    return GameMap(key, texts[0], texts[1], board, _starts(grids["start"], where))


def _grid(entry: dict[str, Any], name: str, where: str) -> list[str]:
    rows: Any = entry.get(name)
    if not isinstance(rows, list) or not all(isinstance(row, str) for row in rows):
        raise MapError(f"{where}: '{name}' must be a list of {C.MAP_SIZE} texts (one per row)")
    if len(rows) != C.MAP_SIZE:
        raise MapError(f"{where}: '{name}' has {len(rows)} rows, needs {C.MAP_SIZE}")
    for y, row in enumerate(rows):
        if len(row) != C.MAP_SIZE:
            raise MapError(f"{where}: '{name}' row {y + 1} has {len(row)} characters, needs {C.MAP_SIZE}")
    return rows


def _check_board(board: Board, where: str) -> None:
    """The rules every generated map keeps (see map_generator.py), so hand-made maps play the same way."""
    for pos in board.positions():
        tile = board.tile(pos)
        here: str = f"row {pos.y + 1}, column {pos.x + 1}"
        if tile.terrain is TerrainType.MUD and tile.elevation != 0:
            raise MapError(f"{where}: {here}: mud is never high ground, its elevation must be 0")
        if C.SMOOTH_ELEVATION:
            for n in board.neighbours(pos):
                if abs(tile.elevation - board.tile(n).elevation) > 1:
                    raise MapError(f"{where}: {here}: elevation differs by more than 1 from row {n.y + 1}, "
                                   f"column {n.x + 1}")


def _starts(rows: list[str], where: str) -> tuple[Position, ...]:
    """Player index -> the tile marked with its number ("1" = Player 1)."""
    marks: dict[str, Position] = {}
    numbers: list[str] = [str(i + 1) for i in range(C.NUM_PLAYERS)]
    for y, row in enumerate(rows):
        for x, symbol in enumerate(row):
            if symbol == C.MAP_NO_START:
                continue
            if symbol not in numbers:
                raise MapError(f"{where}: start row {y + 1}, column {x + 1}: '{symbol}' is not "
                               f"'{C.MAP_NO_START}' or a player number 1..{C.NUM_PLAYERS}")
            if symbol in marks:
                raise MapError(f"{where}: start: player {symbol} is marked more than once")
            marks[symbol] = Position(x, y)
    missing: list[str] = [n for n in numbers if n not in marks]
    if missing:
        raise MapError(f"{where}: start: no tile for player {', '.join(missing)}")
    return tuple(marks[n] for n in numbers)
