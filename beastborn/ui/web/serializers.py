# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Interaction -> JSON render model for the browser. Read-only: nothing is recomputed here.

Texts (log, message, formulas, bot lines, player names) are ``Text`` JSON: ``{"key", "params", "fallback"}``,
formatted by the browser in the player's language (labels from ``GET /api/labels/<language>``).
"""
from __future__ import annotations

from typing import Any

from beastborn.constant import LOG_LINES
from beastborn.domain.board import Board
from beastborn.domain.position import Position
from beastborn.domain.terrain import Tile
from beastborn.domain.unit import UnitStats
from beastborn.engine.results import AttackResult
from beastborn.game.attack_plan import AttackPlan
from beastborn.game.maps import GameMap
from beastborn.game.pathfinding import PathInfo
from beastborn.game.view import GameView, UnitView
from beastborn.i18n import t
from beastborn.ui.interaction import AttackAnimation, BotSpeech, EffectAnimation, Interaction, MoveAnimation, Step
from beastborn.ui.text import attack_formula, player_label

JSON = dict[str, Any]


def unit_json(unit: UnitView) -> JSON:
    s: UnitStats = unit.stats
    return {
        "id": unit.id,
        "owner": unit.owner,
        "type": s.key,
        "name": s.name,
        "code": s.code,
        "boss": s.is_boss,
        "x": unit.position.x,
        "y": unit.position.y,
        "hp": unit.hp,
        "max_hp": s.hp,
        "energy": unit.energy,
        "max_en": s.max_en,
        "reg_en": s.reg_en,
        "atk": s.atk,
        "en_atk": s.en_atk,
        "def": unit.defense,
        "base_def": s.defense,
        "current_def": unit.current_defense,
        "range": s.attack_range,
        "move_penalty": s.move_penalty,
        "effects": [{"kind": e.kind.value, "magnitude": e.magnitude, "turns": e.remaining_turns} for e in unit.effects],
        "on_hit": [e.kind.value for e in s.on_hit],
    }


def render(game_id: str, ui: Interaction) -> JSON:
    view: GameView = ui.view
    board: Board = view.board
    return {
        "game_id": game_id,
        "seed": view.seed,
        "map": t(view.map_name).to_json() if view.map_name is not None else None,  # name of a hand-made map
        "round": view.round,
        "phase": view.phase.value,
        "active_player": view.active_player,
        "active_unit": ui.active_unit.id if ui.active_unit is not None else None,  # the unit whose turn it is
        "winner": view.winner,
        # the sands of time (games against the bot): unit turns given so far, the limit (None = no limit), the turns
        # not over yet (the running one too) and whether they ran out (every Boss fell, nobody won)
        "time": None if view.max_turns is None else {
            "turns": view.turns, "max_turns": view.max_turns, "left": view.turns_left, "out": view.timed_out,
        },
        "human_turn": ui.human_turn,
        "watching": ui.watching,  # WatchState: a bot plays, the browser blocks input and asks for bot steps
        "score": ui.score,  # of the active player
        "board": {"width": board.width, "height": board.height, "tiles": _tiles_json(board)},
        "players": [
            {
                "index": p.index,
                "name": p.name,
                "label": player_label(view, p.index).to_json(),  # the name to show (translated when it is the default)
                "bot": ui.is_bot(p.index),
                "eliminated": p.eliminated,
                "units": len(view.units_of(p.index)),
            }
            for p in view.players
        ],
        "units": [unit_json(u) for u in view.units],
        # what the active unit can do: tiles it can move to, and every enemy a click attacks
        # ("move" is set when the unit walks there first)
        "reachable": [_reachable_json(pos, info) for pos, info in sorted(ui.reachable.items())],
        "targets": [_target_json(plan) for _, plan in sorted(ui.attack_plans.items())],
        # moves, attacks and bot speech since the last intent or bot step, in order, for animations;
        # "seq" lets a reloaded page skip ones it already saw
        "actions": {"seq": ui.action_seq, "steps": [_step_json(a) for a in ui.last_actions]},
        "message": {"text": ui.message.to_json() if ui.message is not None else None, "error": ui.message_is_error},
        "log": [line.to_json() for line in list(ui.log)[-LOG_LINES:]],
    }


def map_json(game_map: GameMap) -> JSON:
    """A hand-made map for the start screen: its name, description and a preview (tiles and Boss start tiles)."""
    board: Board = game_map.board
    return {
        "key": game_map.key,
        "name": t(game_map.name).to_json(),
        "description": t(game_map.description).to_json(),
        "board": {"width": board.width, "height": board.height, "tiles": _tiles_json(board)},
        "starts": [{"player": index, "x": pos.x, "y": pos.y} for index, pos in enumerate(game_map.starts)],
    }


def _xy(pos: Position) -> list[int]:
    return [pos.x, pos.y]


def _tiles_json(board: Board) -> list[list[JSON]]:
    return [[_tile_json(board.tile(Position(x, y))) for x in range(board.width)] for y in range(board.height)]


def _tile_json(tile: Tile) -> JSON:
    return {"terrain": tile.terrain.value, "elevation": tile.elevation}


def _reachable_json(pos: Position, info: PathInfo) -> JSON:
    return {"x": pos.x, "y": pos.y, "cost": info.cost, "path": [_xy(p) for p in info.path]}


def _target_json(plan: AttackPlan) -> JSON:
    result: AttackResult = plan.result
    move: JSON | None = None
    if plan.move is not None:
        move = {"x": plan.origin.x, "y": plan.origin.y, "cost": plan.move.cost, "path": [_xy(p) for p in plan.move.path]}
    return {
        "unit_id": plan.target_id,
        "damage": result.damage,
        "formula": attack_formula(result).to_json(),
        "blocked": result.blocked,
        "move": move,
    }


def _step_json(a: Step) -> JSON:
    if isinstance(a, BotSpeech):
        return {"kind": "say", "seq": a.seq, "player": a.player, "unit_id": a.unit_id, "text": a.text.to_json()}
    if isinstance(a, MoveAnimation):
        return {"kind": "move", "seq": a.seq, "unit_id": a.unit_id, "owner": a.owner, "path": [_xy(p) for p in a.path],
                "cost": a.cost}
    if isinstance(a, EffectAnimation):
        return {"kind": "tick", "seq": a.seq, "unit_id": a.unit_id, "owner": a.owner, "effect": a.kind,
                "amount": a.amount, "at": _xy(a.tile), "killed": a.killed}
    return {
        "kind": "attack",
        "seq": a.seq,
        "attacker_id": a.attacker_id,
        "target_id": a.target_id,
        "attacker_type": a.attacker_type,
        "owner": a.owner,
        "from": _xy(a.source),
        "to": _xy(a.target),
        "ranged": a.ranged,
        "damage": a.damage,
        "killed": a.killed,
        "energy": a.energy,
    }
