# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""What happened, as ``Text`` (a label key + parameters, beastborn/i18n.py). Shared by all frontends.

The browser formats these in the player's language; ``str(text)`` gives English.
"""
from __future__ import annotations

from beastborn import constant as C
from beastborn.engine.results import AttackResult, fmt
from beastborn.game import events as ev
from beastborn.game.view import GameView, UnitView
from beastborn.i18n import Text, raw, t


def round_header(round_number: int) -> Text:
    return t("log.round", round=round_number)


def unit_name(key: str, name: str) -> Text:
    """A unit type's name, e.g. 'Big Rat' (``name`` from units.json when the type has no label)."""
    return t(f"unit.{key}", fallback=name)


def owned_name(owner: int, key: str, name: str) -> Text:
    """E.g. 'P1 Big Rat'."""
    return t("log.unit", player=owner + 1, name=unit_name(key, name))


def unit_label(view: GameView, unit_id: int) -> Text:
    unit: UnitView | None = view.unit(unit_id)
    if unit is None:
        return raw(f"#{unit_id}")
    return owned_name(unit.owner, unit.stats.key, unit.name)


def player_label(view: GameView, index: int) -> Text:
    """'Player 2' / 'Player 2 (Bot)' in the player's language; a custom name (e.g. from a .bgn file) as it is."""
    name: str = view.players[index].name
    for template, key in ((C.PLAYER_NAME_TEMPLATE, "player.name"), (C.BOT_NAME_TEMPLATE, "player.bot")):
        if name == template.format(number=index + 1):
            return t(key, number=index + 1)
    return raw(name)


def attack_formula(result: AttackResult) -> Text:
    """``AttackResult.formula()`` as a ``Text``: same numbers, translated words ('6 x1.3 height - 2 = 5.8 -> 5')."""
    if result.out_of_range:
        return t("formula.out_of_range")
    height: Text | str = (
        t("formula.height", x=fmt(result.momentum / result.atk)) if result.elevation_modifier and result.atk else ""
    )
    attack_range: Text | str = t("formula.range", x=fmt(result.range_multiplier)) if result.ranged else ""
    outcome: Text | str = ""
    if result.blocked:
        outcome = t("formula.blocked")
    elif result.damage != result.raw_damage:
        outcome = t("formula.damage", damage=result.damage)
    return t("formula.attack", atk=result.atk, height=height, range=attack_range, **{"def": result.current_defense},
             raw=fmt(result.raw_damage), result=outcome)


def effect_name(kind: str) -> Text:
    return t(f"effect.{kind}", fallback=kind)


def describe(event: ev.GameEvent, before: GameView, after: GameView) -> Text | None:
    """One log line for an event, or None for events not worth logging.

    ``before`` is the view from before the command (dead units are still in it).
    """

    def label(unit_id: int) -> Text:
        return unit_label(before if before.unit(unit_id) else after, unit_id)

    if isinstance(event, ev.RoundStarted):
        return round_header(event.round)
    if isinstance(event, ev.TurnEnded):
        return t("log.waits", unit=label(event.unit_id)) if event.idle else None
    if isinstance(event, ev.UnitMoved):
        return t("log.moved", unit=label(event.unit_id), cost=event.cost,
                 **{"from": str(event.path[0]), "to": str(event.path[-1])})
    if isinstance(event, ev.UnitAttacked):
        r: AttackResult = event.result
        units: dict[str, Text] = {"attacker": label(event.attacker_id), "target": label(event.target_id)}
        if r.blocked:
            return t("log.shot_blocked" if r.ranged else "log.hit_blocked", **units)
        return t("log.shot" if r.ranged else "log.hit", **units, damage=r.damage, formula=attack_formula(r),
                 hp=event.target_hp_after)
    if isinstance(event, ev.EffectTicked):
        return t("log.effect", unit=label(event.unit_id), amount=event.amount, effect=effect_name(event.kind.value),
                 hp=event.hp_after)
    if isinstance(event, ev.UnitDied):
        dead: UnitView | None = before.unit(event.unit_id)
        key: str = dead.stats.key if dead is not None else ""
        return t("log.died", unit=owned_name(event.owner, key, event.name))
    if isinstance(event, ev.PlayerEliminated):
        return t("log.eliminated", player=player_label(after, event.player))
    if isinstance(event, ev.TimeRanOut):
        return t("log.time_out", turns=event.turns)
    if isinstance(event, ev.GameOver):
        if after.timed_out:
            return t("log.time_out_end")
        if event.winner is None:
            return t("log.no_winner")
        return t("log.wins", player=player_label(after, event.winner))
    return None  # TurnStarted, EnergyRegenerated: visible on the board already
