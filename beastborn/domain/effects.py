# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Status effects."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class EffectKind(Enum):
    VENOM = "venom"  # damage over time
    ACID = "acid"  # permanent armour shred on hit


@dataclass(frozen=True)
class EffectSpec:
    """An on-hit effect a unit's attack carries (defined in unit data).

    Its strength scales with the attacker's ATK. That is a rule, so the numbers
    live in ``beastborn/constant.py`` (see docs/game_mechanics.md, section 6).
    """

    kind: EffectKind


@dataclass(frozen=True)
class StatusEffect:
    """An effect currently active on a unit.

    ``source_id`` is the unit that applied it. Venom stacks once per source: a second attacker adds
    its own stack (both tick every turn), the same attacker only refreshes its stack.
    """

    kind: EffectKind
    magnitude: int
    remaining_turns: int
    source_id: int | None = None
