# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Game State Machine (GSM): state, turn flow, commands and events. Must not import ui/pygame."""
from beastborn.game.attack_plan import AttackPlan
from beastborn.game.bgn import BgnError, GameRecord, read_bgn
from beastborn.game.commands import (
    AttackCommand, Command, CommandResult, CommandType, EndTurnCommand, MoveCommand, WrapperCommand,
)
from beastborn.game.listener import GameListener
from beastborn.game.maps import GameMap, MapError, load_maps
from beastborn.game.recorder import GameRecorder
from beastborn.game.setup import custom_game, map_game, new_game
from beastborn.game.state import GameState, Phase
from beastborn.game.state_machine import GameStateMachine
from beastborn.game.view import GameView, PlayerView, UnitView

__all__ = [
    "AttackCommand", "AttackPlan", "Command", "CommandResult", "CommandType", "EndTurnCommand", "MoveCommand",
    "WrapperCommand", "BgnError", "GameListener", "GameRecord", "GameRecorder", "read_bgn",
    "GameMap", "MapError", "load_maps", "custom_game", "map_game", "new_game", "GameState", "Phase", "GameStateMachine", "GameView", "PlayerView", "UnitView",
]
