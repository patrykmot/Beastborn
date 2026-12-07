# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only snapshots of the game for frontends and bots."""
from __future__ import annotations

from dataclasses import dataclass

from beastborn.domain.board import Board
from beastborn.domain.effects import StatusEffect
from beastborn.domain.position import Position
from beastborn.domain.unit import UnitStats
from beastborn.game.state import Phase


@dataclass(frozen=True)
class UnitView:
    id: int
    owner: int
    stats: UnitStats
    position: Position
    hp: int
    energy: int
    defense: int  # base DEF after Acid, before terrain
    current_defense: int  # DEF on the tile the unit stands on
    effects: tuple[StatusEffect, ...]

    @property
    def name(self) -> str:
        return self.stats.name

    @property
    def is_boss(self) -> bool:
        return self.stats.is_boss


@dataclass(frozen=True)
class PlayerView:
    index: int
    name: str
    eliminated: bool


@dataclass(frozen=True)
class GameView:
    board: Board  # immutable after generation
    units: tuple[UnitView, ...]
    players: tuple[PlayerView, ...]
    active_player: int
    active_unit: int | None  # the unit whose turn it is; only it can act
    round: int
    phase: Phase
    winner: int | None
    seed: int | None
    map_name: str | None = None  # label key of a hand-made map's name; None = random (seed) or custom map
    map_key: str | None = None  # that map's key in maps.json
    turns: int = 0  # unit turns given so far (the running one too)
    max_turns: int | None = None  # the game's turn limit (constant.MAX_GAME_TURNS); None = no limit
    timed_out: bool = False  # the turns ran out: every Boss fell, nobody won

    @property
    def turns_left(self) -> int | None:
        """Unit turns not over yet, the running one too: ``max_turns`` at the first turn, 1 in the last one, 0 when
        the time has run out (or the game is over). None = no limit."""
        if self.max_turns is None:
            return None
        running: int = 1 if self.phase is Phase.AWAITING_COMMAND else 0
        return max(0, self.max_turns - self.turns + running)

    def unit(self, unit_id: int) -> UnitView | None:
        return next((u for u in self.units if u.id == unit_id), None)

    def unit_at(self, pos: Position) -> UnitView | None:
        return next((u for u in self.units if u.position == pos), None)

    def units_of(self, player: int) -> list[UnitView]:
        return [u for u in self.units if u.owner == player]
