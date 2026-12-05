# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""The sands of time: a game against the bot lasts at most MAX_GAME_TURNS unit turns, then every Boss falls.

Humans only: no limit. The AI reads the turns left (its time input) and is punished for running out of them.
"""
import random
from dataclasses import replace

import numpy as np
import pytest

from beastborn import constant as C
from beastborn.control import BotPlayerController, RandomAllFindActionStrategy
from beastborn.domain import Board
from beastborn.game import custom_game, new_game
from beastborn.game import events as ev
from beastborn.game.bgn import GameRecord, replay
from beastborn.game.commands import AttackCommand, EndTurnCommand
from beastborn.game.recorder import GameRecorder
from beastborn.game.state import Phase
from beastborn.ui.interaction import Interaction
from beastborn.ui.replay import Replay
from beastborn.ui.web.app import create_app
from beastborn.ui.web.sessions import SessionStore
from tests.conftest import KING, SOLDIER, en

pytestmark = pytest.mark.usefixtures("scenario_rules")  # tests/conftest.py

FLAT = Board.from_strings(["." * 10] * 10)


def far_apart(max_turns=None):
    """Two Kings with a Soldier each, far from each other: nobody can hit anybody for a while."""
    return custom_game(FLAT, [(0, KING, (0, 0)), (0, SOLDIER, (1, 0)), (1, KING, (9, 9)), (1, SOLDIER, (8, 9))],
                       max_turns=max_turns)


def wait(gsm, turns):
    events = []
    for _ in range(turns):
        result = gsm.submit(EndTurnCommand())
        assert result.ok, result.error
        events += result.events
    return events


# ---------------------------------------------------------------- the rule
def test_the_limit_is_two_hundred_unit_turns():
    assert C.MAX_GAME_TURNS == 200
    assert not hasattr(C, "BENCHMARK_MAX_TURNS")  # the game itself ends a game, no tool stops it any more


def test_without_a_limit_a_game_goes_on():
    gsm = far_apart()
    wait(gsm, 30)
    view = gsm.view()
    assert view.phase is Phase.AWAITING_COMMAND and view.max_turns is None and view.turns_left is None
    assert view.turns == 31 and not view.timed_out


def test_turns_left_counts_down_with_every_unit_turn():
    gsm = far_apart(max_turns=3)
    assert gsm.view().turns_left == 3  # the first turn is running: all of them are left
    wait(gsm, 1)
    assert gsm.view().turns_left == 2 and gsm.view().turns == 2
    wait(gsm, 1)
    assert gsm.view().turns_left == 1  # the last one


def test_when_the_sand_runs_out_every_boss_falls_and_nobody_wins():
    gsm = far_apart(max_turns=3)
    events = wait(gsm, 3)
    view = gsm.view()
    assert view.phase is Phase.GAME_OVER and view.winner is None and view.timed_out
    assert view.turns_left == 0 and view.units == () and all(p.eliminated for p in view.players)
    out = [e for e in events if isinstance(e, ev.TimeRanOut)]
    assert out == [ev.TimeRanOut(3)]
    tail = events[events.index(out[0]):]
    assert [type(e) for e in tail] == [ev.TimeRanOut, ev.UnitDied, ev.UnitDied, ev.PlayerEliminated,
                                        ev.UnitDied, ev.UnitDied, ev.PlayerEliminated, ev.GameOver]
    assert tail[1].name == KING.name and tail[4].name == KING.name  # each Boss falls first, its army with it
    assert tail[-1] == ev.GameOver(None)
    assert not gsm.submit(EndTurnCommand()).ok  # it is over


def test_rollback_brings_the_time_back():
    gsm = far_apart(max_turns=2)
    wait(gsm, 1)
    before = gsm.view()
    wait(gsm, 1)
    assert gsm.view().timed_out
    gsm.rollback()
    assert gsm.view() == before and not gsm.view().timed_out and gsm.view().turns_left == 1


def test_a_boss_killed_in_time_still_wins():
    board = Board.from_strings(["." * 10] * 10)
    gsm = custom_game(board, [(0, SOLDIER, (1, 1)), (0, KING, (0, 0)), (1, replace(KING, hp=3), (2, 1)),
                              (1, SOLDIER, (8, 8))], max_turns=1)
    result = gsm.submit(AttackCommand(1, 3))
    assert result.ok
    view = gsm.view()
    assert view.winner == 0 and not view.timed_out
    assert not any(isinstance(e, ev.TimeRanOut) for e in result.events)


def test_a_limit_must_be_at_least_one_turn():
    with pytest.raises(ValueError, match="max_turns"):
        new_game(seed=1, max_turns=0)


# ---------------------------------------------------------------- recorded games (BGN)
def test_bgn_keeps_the_limit_and_the_replay_times_out_the_same_way():
    gsm = new_game(seed=7, max_turns=4)
    recorder = GameRecorder(gsm, game_id=1)
    while gsm.phase is Phase.AWAITING_COMMAND:
        gsm.submit(EndTurnCommand())
    record = recorder.record()
    line = record.to_line()
    assert line.endswith("[t4]") and record.max_turns == 4
    again = GameRecord.from_line(line)
    assert again == record
    end = replay(again).view()
    assert end.timed_out and end.winner is None
    assert Replay(again).result_text() == "Time ran out after 4 unit turns: no winner"


def test_a_bgn_line_without_the_field_has_no_limit():
    record = GameRecorder(new_game(seed=7), game_id=1).record()
    assert record.max_turns is None and "[t" not in record.to_line()
    assert GameRecord.from_line(record.to_line()).max_turns is None
    assert record.new_game().view().max_turns is None


# ---------------------------------------------------------------- the browser
@pytest.fixture
def client():
    def quick_bot(rng, weights=None):
        return BotPlayerController(depth=1, rng=rng, find_action_strategy=RandomAllFindActionStrategy(rng))

    return create_app(SessionStore(max_sessions=5), bot_factory=quick_bot).test_client()


def test_a_game_against_the_bot_has_the_sands_of_time(client):
    state = client.post("/api/games", json={"seed": 42, "bots": [1]}).json
    assert state["time"] == {"turns": 1, "max_turns": C.MAX_GAME_TURNS, "left": C.MAX_GAME_TURNS, "out": False}


def test_players_alone_play_as_long_as_they_wish(client):
    state = client.post("/api/games", json={"seed": 42}).json
    assert state["time"] is None


def test_the_log_says_the_time_ran_out():
    ui = Interaction(far_apart(max_turns=2))
    ui.submit(EndTurnCommand())
    ui.submit(EndTurnCommand())
    lines = [str(line) for line in ui.log]
    assert "The sands of time have run out after 2 turns: every Boss falls!" in lines
    assert lines[-1] == "Game over - time ran out, nobody wins"


def test_the_bot_counts_running_out_of_time_as_half_a_loss():
    gsm = far_apart(max_turns=1)
    wait(gsm, 1)
    bot = BotPlayerController(depth=1, rng=random.Random(1), find_action_strategy=RandomAllFindActionStrategy())
    assert bot._terminal_value(gsm, 0, 3) == -C.BOT_WIN_SCORE // 2 - 3


# ---------------------------------------------------------------- the AI
tinygrad = pytest.importorskip("tinygrad")


def test_the_network_reads_the_time_left():
    from beastborn.control.ai_find_action_strategy import AIFindActionStrategy, time_left

    assert time_left(far_apart().view()) == 1.0  # no limit: all the time
    gsm = far_apart(max_turns=8)
    wait(gsm, 2)
    assert time_left(gsm.view()) == 6 / 8  # the third of 8 turns is running: 6 are not over yet
    ranked = AIFindActionStrategy().rank(gsm)
    assert {r.time for r in ranked} <= {5 / 8, 0.0}  # after the action: the next turn runs (or the game is over)
    assert ranked[0].afterstate.shape == (C.AI_CHANNELS, 10, 10)  # the time is no plane


def test_the_time_left_joins_the_hidden_layer_and_changes_the_value():
    from tinygrad import Tensor

    from beastborn.control.ai_find_action_strategy import AfterstateNet, _on_tinygrad_thread

    @_on_tinygrad_thread  # tinygrad is used by one thread only
    def values():
        Tensor.manual_seed(5)
        net = AfterstateNet()
        assert net.hidden.weight.shape == (128, 2 * 10 * 10 + C.AI_TIME_INPUTS)
        net.value.weight = Tensor.randn(1, 128).contiguous().realize()  # a trained one: not the zero start
        board = Tensor(np.random.default_rng(2).random((2, C.AI_CHANNELS, 10, 10), dtype=np.float32))
        return net(board, Tensor([1.0, 0.1])).numpy(), net(board, Tensor([1.0, 1.0])).numpy()

    hurried, calm = values()
    assert hurried.shape == (2,) and hurried[0] == pytest.approx(calm[0])  # the same time: the same value
    assert hurried[1] != pytest.approx(calm[1])  # less time: another value


def test_training_punishes_the_learner_when_the_time_runs_out():
    from beastborn.control import AIFindActionStrategy, AIMode
    from tools.train_ai_bot import Summary, _play, getOpponent

    rng = random.Random(4)
    learner = AIFindActionStrategy(AIMode.LEARNING, seed=4, base=RandomAllFindActionStrategy(random.Random(1)))
    opponent = getOpponent(None, None, None, rng, 4)
    summary = Summary()
    result = _play(0, 1, 0, 1, 3, learner, opponent, rng, 4, 0.0, summary, 0.0, train=False)
    assert result.result == "stopped" and summary.stopped == 1 and result.turns == 4
    last = learner.memory[-1]
    assert last.done and last.reward == pytest.approx(C.AI_TIMEOUT_REWARD - C.AI_STEP_COST)
    assert C.AI_TIMEOUT_REWARD == -C.AI_WIN_REWARD / 2


def test_the_benchmark_has_no_max_turns_argument_any_more(capsys):
    from tools.eval_ai_bot import main

    with pytest.raises(SystemExit):
        main(["--max-turns", "4"])
    assert "--max-turns" in capsys.readouterr().err
