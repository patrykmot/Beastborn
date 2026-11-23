# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Players."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Player:
    index: int
    name: str
    eliminated: bool = False


def opponent(player: int) -> int:
    """The other player's index: every game has exactly two players (``constant.NUM_PLAYERS``), 0 and 1."""
    return 1 - player
