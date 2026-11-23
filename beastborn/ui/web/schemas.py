# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Request bodies (validated by pydantic)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from beastborn.constant import MAX_BOTS, MAX_SEED, NUM_PLAYERS

IntentType = Literal["click", "end_turn"]


class NewGameRequest(BaseModel):
    """Every game is Player 1 vs Player 2 on the same size of map: only the seed and the bot seats are chosen."""

    model_config = ConfigDict(extra="forbid")  # no "players" / "size" any more: say so instead of ignoring them

    seed: int | None = Field(None, ge=0, le=MAX_SEED)
    bots: list[int] = Field(default_factory=list)  # seats (player indices) played by the bot; none = player vs player

    @model_validator(mode="after")
    def check_bots(self) -> NewGameRequest:
        if len(self.bots) > MAX_BOTS:
            raise ValueError(f"At most {MAX_BOTS} bot per game")
        if len(set(self.bots)) != len(self.bots) or not all(0 <= seat < NUM_PLAYERS for seat in self.bots):
            raise ValueError(f"Bot seats must be different player numbers from 0 to {NUM_PLAYERS - 1}")
        return self


class IntentRequest(BaseModel):
    type: IntentType
    x: int | None = Field(None, ge=0)
    y: int | None = Field(None, ge=0)
