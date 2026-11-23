# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the bot says after its turns: a little humour, chosen by mood.

The lines are labels ``bot.<mood>.<n>`` in ``beastborn/data/labels_<language>.json`` (beastborn/i18n.py), so new
text needs no code: add ``bot.attack.11`` to every labels file. The bot picks a label key; the browser shows it in
the player's language. A new kind of message = a new ``Mood`` value + its ``bot.<mood>.1``... labels.
"""
from __future__ import annotations

import random
import re
from collections.abc import Mapping, Sequence
from enum import Enum

from beastborn import constant as C
from beastborn.i18n import load_labels


class Mood(Enum):
    """Why the bot speaks. Ideas for later: KILL, BOSS_HIT, WINNING / LOSING (from the search value), GAME_OVER."""

    START = "start"  # the bot's first turn in the game
    ATTACK = "attack"  # its unit attacked this turn
    DEFENSE = "defense"  # its unit only moved or waited


def load_bot_lines(language: str = C.DEFAULT_LANGUAGE) -> dict[Mood, tuple[str, ...]]:
    """The label keys of every mood's lines (``bot.start.1``, ``bot.start.2``...), in number order.

    Every ``Mood`` needs at least one line.
    """
    labels: Mapping[str, str] = load_labels(language)
    lines: dict[Mood, tuple[str, ...]] = {}
    for mood in Mood:
        pattern: re.Pattern[str] = re.compile(rf"bot\.{mood.value}\.(\d+)")
        numbered: list[tuple[int, str]] = [
            (int(match.group(1)), key) for key in labels if (match := pattern.fullmatch(key)) and labels[key].strip()
        ]
        if not numbered:
            raise ValueError(f"labels_{language}.json: mood '{mood.value}' needs lines bot.{mood.value}.1, ...")
        lines[mood] = tuple(key for _, key in sorted(numbered))
    return lines


class BotVoice:
    """Picks what to say. ``lines``: per mood, label keys (default) or, in tests, plain texts."""

    def __init__(self, lines: Mapping[Mood, Sequence[str]] | None = None, rng: random.Random | None = None):
        self._lines: Mapping[Mood, Sequence[str]] = lines if lines is not None else load_bot_lines()
        self._rng: random.Random = rng or random.Random()
        self._last: str | None = None

    def line(self, mood: Mood) -> str:
        """A random line for ``mood``; never the line said just before (when there is another one)."""
        options: list[str] = [t for t in self._lines[mood] if t != self._last] or list(self._lines[mood])
        self._last = self._rng.choice(options)
        return self._last
