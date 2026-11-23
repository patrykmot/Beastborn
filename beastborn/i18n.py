# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Translations: every text a player sees lives in ``beastborn/data/labels_<language>.json``.

A labels file is a flat ``{"key": "text"}`` map (keys starting with ``_`` are comments). Texts may hold
``{name}`` placeholders. Plural forms use the suffixes of ``Intl.PluralRules`` (``.one`` / ``.few`` /
``.many`` / ``.other``); English needs ``.one`` and ``.other``, Polish ``.one``, ``.few`` and ``.many``.

Python code that produces text for the browser (log lines, messages, bot lines, attack formulas) does not
format it: it makes a ``Text`` (a key with parameters), which the browser formats in the player's language
with the labels from ``GET /api/labels/<language>``. ``str(text)`` formats it in English (tests, tools).
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

from beastborn import constant as C

PLACEHOLDER: re.Pattern[str] = re.compile(r"\{(\w+)\}")
RAW_KEY: str = "raw"  # labels: "raw": "{text}" - a text that has no translation (e.g. a custom bot line)


def labels_path(language: str) -> Path:
    return C.LABELS_DIR / f"labels_{language}.json"


@cache
def load_labels(language: str) -> Mapping[str, str]:
    """All labels of ``language`` (read once). ``ValueError`` for a language the game does not have."""
    if language not in C.LANGUAGES:
        raise ValueError(f"Unknown language '{language}': choose one of {', '.join(C.LANGUAGES)}")
    data: dict[str, Any] = json.loads(labels_path(language).read_text(encoding="utf-8"))
    labels: dict[str, str] = {key: value for key, value in data.items() if not key.startswith("_")}
    bad: list[str] = [key for key, value in labels.items() if not isinstance(value, str)]
    if bad:
        raise ValueError(f"{labels_path(language)}: labels must be strings: {', '.join(bad)}")
    return MappingProxyType(labels)


@dataclass(frozen=True)
class Text:
    """A text to show: a label key, its parameters (numbers, strings or other ``Text``s) and an optional fallback
    used when the key has no label (e.g. the name of a unit added to units.json without a translation)."""

    key: str
    params: Mapping[str, Any] = field(default_factory=dict)
    fallback: str | None = None

    def render(self, language: str = C.DEFAULT_LANGUAGE) -> str:
        labels: Mapping[str, str] = load_labels(language)
        template: str = labels.get(self.key) or self.fallback or self.key

        def value(match: re.Match[str]) -> str:
            name: str = match.group(1)
            if name not in self.params:
                return match.group(0)
            param: Any = self.params[name]
            return param.render(language) if isinstance(param, Text) else str(param)

        return PLACEHOLDER.sub(value, template)

    def to_json(self) -> dict[str, Any]:
        """``{"key", "params", "fallback"}``, nested ``Text`` parameters included (the browser's ``tx()`` reads it)."""
        data: dict[str, Any] = {
            "key": self.key,
            "params": {name: p.to_json() if isinstance(p, Text) else p for name, p in self.params.items()},
        }
        if self.fallback is not None:
            data["fallback"] = self.fallback
        return data

    def __str__(self) -> str:
        return self.render()

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Text:
        """The inverse of ``to_json``."""
        params: dict[str, Any] = {
            name: cls.from_json(p) if isinstance(p, Mapping) else p for name, p in data.get("params", {}).items()
        }
        return cls(data["key"], params, data.get("fallback"))


def t(key: str, fallback: str | None = None, **params: Any) -> Text:
    return Text(key, params, fallback)


def raw(text: str) -> Text:
    """A text shown as it is, in every language."""
    return Text(RAW_KEY, {"text": text})


# Errors of the game rules (``GameStateMachine``) are plain English; these are their labels.
CORE_ERRORS: Mapping[str, str] = MappingProxyType({
    "Target is out of range": "error.out_of_range",
    "Target is out of range and cannot be reached this turn": "error.out_of_reach",
    "Game is not accepting commands": "error.not_accepting",
    "Unit does not exist": "error.no_unit",
    "That unit belongs to another player": "error.not_your_unit",
    "It is not this unit's turn": "error.not_its_turn",
    "Destination is outside the board": "error.outside",
    "Destination is occupied": "error.occupied",
    "Not enough energy to reach that tile": "error.energy_move",
    "Target does not exist": "error.no_target",
    "Cannot attack that unit": "error.cannot_attack",
    "Not enough energy to move to that tile and attack": "error.energy_move_attack",
    "Target is out of range from that tile": "error.out_of_range_from_tile",
    "Cannot attack your own unit": "error.own_unit",
    "Not enough energy to attack": "error.energy_attack",
    "No attacks left this turn": "error.no_attacks",
    "The unit's turn is already over": "error.turn_over",
})
_WRAPPED_ERROR: re.Pattern[str] = re.compile(r"Command \d+ of \d+ rejected: (.*)", re.DOTALL)
_PHASE_ERROR: re.Pattern[str] = re.compile(r"Game is not accepting commands \(phase: \w+\)")


def core_error(message: str) -> Text:
    """The label of a rules error (its English text as the fallback); an unknown one is shown as it is."""
    wrapped: re.Match[str] | None = _WRAPPED_ERROR.fullmatch(message)
    if wrapped:  # a move + attack rejected part-way: the reason is what matters
        return core_error(wrapped.group(1))
    if _PHASE_ERROR.fullmatch(message):
        message = "Game is not accepting commands"
    key: str | None = CORE_ERRORS.get(message)
    return t(key, fallback=message) if key else raw(message)
