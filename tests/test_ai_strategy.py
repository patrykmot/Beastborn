# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""AIFindActionStrategy: the same actions as its base, best first by a tinygrad afterstate network; never changes the
game. The order never changes the bot's search value. LEARNING mode: replay memory, training, save / load."""
import os
import pickle
import random
import shutil
import threading
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from tinygrad.nn.state import safe_load

from beastborn import constant as C
from beastborn.control import AIFindActionStrategy, AIMode, AllFindActionStrategy, BotPlayerController, BotVoice, Mood
from beastborn.control import ai_find_action_strategy as ai
from beastborn.control.ai_find_action_strategy import scale_score_for_ai
from beastborn.domain import Board, EffectKind
from beastborn.domain.effects import StatusEffect
from beastborn.game import custom_game, new_game
from beastborn.game.commands import AttackCommand, WrapperCommand
from tests.conftest import (FIXED_ARCHER, FIXED_BIG_RAT, FIXED_BOSS, FIXED_PEASANT, FIXED_UNITS, KING,
                            SOLDIER)

pytestmark = pytest.mark.usefixtures("scenario_rules")  # tests/conftest.py


FLAT = Board.from_strings(["." * 10] * 10)
LINES = {mood: ["..."] for mood in Mood}


def snapshot(gsm):
    """Everything a strategy could change by mistake (as in test_bot.py)."""
    return list(gsm.command_log), gsm.view(), gsm.score(0), gsm.score(1), gsm.version


def game_after(seed, turns):
    """A 10x10 game after ``turns`` random unit turns."""
    gsm = new_game(seed=seed)
    rng = random.Random(seed)
    for _ in range(turns):
        gsm.submit(rng.choice(AllFindActionStrategy().find_all_possible_actions(gsm)))
    return gsm


def winning_hit_game():
    """P1 Soldier (1) next to a nearly dead P2 King (3): one hit wins. Unit 1 is to move."""
    return custom_game(FLAT, [(0, SOLDIER, (1, 1)), (0, KING, (0, 0)), (1, replace(KING, hp=3), (2, 1)),
                              (1, SOLDIER, (8, 8))])


# ---------------------------------------------------------------- encoding
def test_channel_layout():
    """Terrain (2), then 7 planes per side; the enemy's are mine + CH_ENEMY_OFFSET; every plane used once. The time
    left is no plane: it joins at the hidden layer."""
    mine = [C.CH_MY_RAT, C.CH_MY_PEASANT, C.CH_MY_ARCHER, C.CH_MY_BOSS, C.CH_MY_HP, C.CH_MY_ENERGY, C.CH_MY_VENOM]
    enemy = [C.CH_ENEMY_RAT, C.CH_ENEMY_PEASANT, C.CH_ENEMY_ARCHER, C.CH_ENEMY_BOSS, C.CH_ENEMY_HP,
             C.CH_ENEMY_ENERGY, C.CH_ENEMY_VENOM]
    assert enemy == [ch + C.CH_ENEMY_OFFSET for ch in mine]
    assert sorted([C.CH_ELEVATION, C.CH_DIFFICULT, *mine, *enemy]) == list(range(C.AI_CHANNELS))
    assert C.AI_CHANNELS == 16 and C.AI_TIME_INPUTS == 1
    assert set(C.AI_UNIT_CHANNELS) == {u.key for u in FIXED_UNITS}  # a plane for every unit type of units.json


def test_encoding_planes():
    board = Board.from_strings(["m" + "." * 9] + ["." * 10] * 9, ["2" + "1" + "0" * 8] + ["0" * 10] * 9)
    gsm = custom_game(board, [(0, FIXED_BIG_RAT, (3, 1)), (0, FIXED_PEASANT, (4, 1)), (0, KING, (0, 2)),
                              (1, FIXED_ARCHER, (5, 5)), (1, FIXED_BOSS, (9, 9)), (1, SOLDIER, (7, 7))])
    gsm._state.units[4].hp = FIXED_ARCHER.hp // 2  # units by id (from 1): the enemy Archer
    planes = AIFindActionStrategy().state_to_tensor(gsm, 0)
    assert planes.shape == (C.AI_CHANNELS, 10, 10) and planes.dtype == np.float32
    assert planes[ai.CH_ELEVATION, 0, 0] == 1.0 and planes[ai.CH_ELEVATION, 0, 1] == 1 / C.MAX_ELEVATION
    assert planes[ai.CH_DIFFICULT, 0, 0] == 1.0 and planes[ai.CH_DIFFICULT].sum() == 1.0
    # unit identity: one plane per unit type and side, [channel, y, x]
    for channel, (x, y) in ((ai.CH_MY_RAT, (3, 1)), (ai.CH_MY_PEASANT, (4, 1)), (ai.CH_MY_BOSS, (0, 2)),
                            (ai.CH_ENEMY_ARCHER, (5, 5)), (ai.CH_ENEMY_BOSS, (9, 9))):
        assert planes[channel, y, x] == 1.0 and planes[channel].sum() == 1.0, channel
    assert planes[ai.CH_MY_ARCHER].sum() == planes[ai.CH_ENEMY_RAT].sum() == planes[ai.CH_ENEMY_PEASANT].sum() == 0
    # the King is a Boss by its flag; the Soldier's key has no plane, but its HP and energy are there
    assert planes[[*ai.CH_MY_IDENTITY, *ai.CH_ENEMY_IDENTITY], 7, 7].sum() == 0
    assert planes[ai.CH_ENEMY_HP, 7, 7] == 1.0
    assert planes[ai.CH_ENEMY_HP, 5, 5] == 0.5
    rat = gsm.view().units[0]
    assert planes[ai.CH_MY_ENERGY, 1, 3] == rat.energy / FIXED_BIG_RAT.max_en
    assert planes[ai.CH_MY_VENOM].sum() == planes[ai.CH_ENEMY_VENOM].sum() == 0  # nobody is poisoned


def test_encoding_venom():
    """Venom plane: rounds left of all Venom stacks / VENOM_DURATION; Acid does not count."""
    gsm = custom_game(FLAT, [(0, FIXED_BIG_RAT, (3, 1)), (0, FIXED_BOSS, (0, 0)), (1, FIXED_ARCHER, (5, 5)),
                             (1, FIXED_BOSS, (9, 9))])
    gsm._state.units[1].effects = (StatusEffect(EffectKind.VENOM, 2, 3, source_id=3),
                                   StatusEffect(EffectKind.ACID, 1, 9))
    gsm._state.units[3].effects = (StatusEffect(EffectKind.VENOM, 2, C.VENOM_DURATION, source_id=1),
                                   StatusEffect(EffectKind.VENOM, 2, 2, source_id=4))
    planes = AIFindActionStrategy().state_to_tensor(gsm, 0)
    assert planes[ai.CH_MY_VENOM, 1, 3] == pytest.approx(3 / C.VENOM_DURATION)
    assert planes[ai.CH_ENEMY_VENOM, 5, 5] == pytest.approx((C.VENOM_DURATION + 2) / C.VENOM_DURATION)
    assert np.count_nonzero(planes[ai.CH_MY_VENOM]) == np.count_nonzero(planes[ai.CH_ENEMY_VENOM]) == 1


def test_a_big_rat_hit_shows_a_fresh_venom_stack():
    gsm = custom_game(FLAT, [(0, FIXED_BIG_RAT, (3, 3)), (0, FIXED_BOSS, (0, 0)), (1, FIXED_PEASANT, (4, 3)),
                             (1, FIXED_BOSS, (9, 9))])
    assert gsm.active_unit == 1 and gsm.submit(AttackCommand(1, 3)).ok
    planes = AIFindActionStrategy().state_to_tensor(gsm, 0)
    assert planes[ai.CH_ENEMY_VENOM, 3, 4] == 1.0 and np.count_nonzero(planes[ai.CH_ENEMY_VENOM]) == 1
    assert planes[ai.CH_MY_VENOM, 3, 4] == 0  # seen from the other side, it is "my" unit that is poisoned
    assert AIFindActionStrategy().state_to_tensor(gsm, 1)[ai.CH_MY_VENOM, 3, 4] == 1.0


def test_encoding_from_the_other_side_swaps_my_and_enemy_planes():
    gsm = game_after(3, 4)
    strategy = AIFindActionStrategy()
    mine, theirs = strategy.state_to_tensor(gsm, 0), strategy._state_to_tensor(gsm, 1)
    swap = [0, 1, *range(9, 16), *range(2, 9)]  # terrain stays; my 7 planes and the enemy's 7 trade places
    assert np.array_equal(theirs, mine[swap])
    assert mine[[*ai.CH_MY_IDENTITY, *ai.CH_ENEMY_IDENTITY]].sum() == len(gsm.view().units)  # every unit has a type


def test_only_10x10_boards():
    small = custom_game(Board.from_strings(["....."] * 5), [(0, KING, (0, 0)), (1, KING, (4, 4))])
    with pytest.raises(ValueError, match="10x10"):
        AIFindActionStrategy().rank(small)


# ---------------------------------------------------------------- ranking (WORKING)
def test_same_actions_and_the_game_untouched():
    for seed, turns in ((7, 0), (11, 6), (5, 15)):
        gsm = game_after(seed, turns)
        before = snapshot(gsm)
        actions = AIFindActionStrategy(max_returned_commands=None).find_all_possible_actions(gsm)
        assert snapshot(gsm) == before
        assert Counter(actions) == Counter(AllFindActionStrategy().find_all_possible_actions(gsm))


def test_new_network_gives_the_exact_score_order():
    gsm = game_after(11, 10)
    ranked = AIFindActionStrategy().rank(gsm)
    assert all(r.value == scale_score_for_ai(r.score) for r in ranked if abs(r.value) != float("inf"))
    assert [r.value for r in ranked] == sorted((r.value for r in ranked), reverse=True)
    me = gsm.active_player
    for r in ranked[:3]:  # the score is the mover's score difference right after that action
        gsm.submit(r.action)
        assert r.score == ai.score_difference(gsm, me)
        gsm.rollback()


def test_only_the_best_commands_are_returned():
    gsm = game_after(11, 10)
    strategy = AIFindActionStrategy(top_k=1)  # no sampling: the plain best-first order
    best = C.AI_MAX_RETURNED_COMMANDS
    assert strategy.max_returned_commands == best
    ranked = [r.action for r in strategy.rank(gsm)]
    assert len(ranked) > 3 and strategy.find_all_possible_actions(gsm) == ranked[:best]
    assert AIFindActionStrategy(max_returned_commands=3, top_k=1).find_all_possible_actions(gsm) == ranked[:3]
    assert AIFindActionStrategy(max_returned_commands=1, top_k=1).find_all_possible_actions(gsm) == ranked[:1]
    with pytest.raises(ValueError, match="max_returned_commands"):
        AIFindActionStrategy(max_returned_commands=0)


def test_top_k_probabilities():
    """Softmax of the best K values sums to 1, best = most likely; a win or temperature 0 = the best only."""
    probabilities = ai.top_k_probabilities([0.5, 0.45, 0.4], temperature=0.05)
    assert sum(probabilities) == pytest.approx(1.0) and probabilities == sorted(probabilities, reverse=True)
    assert ai.top_k_probabilities([float("inf"), 1.0, 0.0]) == [1.0, 0.0, 0.0]
    assert ai.top_k_probabilities([0.5, 0.45, 0.4], temperature=0.0) == [1.0, 0.0, 0.0]  # annealed to 0: greedy
    with pytest.raises(ValueError, match="top_k"):
        AIFindActionStrategy(top_k=0)


def test_choose_plays_a_random_action_with_probability_temperature():
    """``choose``: temperature 0 = always the best action, 1 = always a random one of all, in between = sometimes."""
    gsm = game_after(11, 10)
    strategy = AIFindActionStrategy(rng=random.Random(0))
    ranked = strategy.rank(gsm)
    assert len(ranked) > 2
    assert all(strategy.choose(ranked, 0.0) is ranked[0] for _ in range(200))
    assert all(strategy.choose(ranked) is ranked[0] for _ in range(200))  # default: 0
    picks = Counter(id(strategy.choose(ranked, 1.0)) for _ in range(600))
    assert set(picks) <= {id(r) for r in ranked} and len(picks) > len(ranked) // 2  # any of them, not only the top
    best = sum(strategy.choose(ranked, 0.3) is ranked[0] for _ in range(2000)) / 2000
    assert best == pytest.approx(0.7 + 0.3 / len(ranked), abs=0.05)
    with pytest.raises(ValueError, match="temperature"):
        strategy.choose(ranked, None)
    assert strategy.find_all_possible_actions(gsm) == strategy.find_all_possible_actions(gsm)  # no draw: best first
    assert AIFindActionStrategy(rng=random.Random(0)).choose(AIFindActionStrategy().rank(winning_hit_game())).value \
        == float("inf")


def test_a_winning_hit_comes_first():
    best = AIFindActionStrategy().rank(winning_hit_game())[0]
    parts = best.action.commands if isinstance(best.action, WrapperCommand) else (best.action,)
    assert best.value == float("inf") and isinstance(parts[0], AttackCommand) and parts[0].target_id == 3


def test_ranking_is_cached_per_state():
    gsm = game_after(7, 2)
    strategy = AIFindActionStrategy(top_k=1)  # no sampling: the same answer twice
    calls = []
    real = strategy.predict
    strategy.predict = lambda states, times: calls.append(len(states)) or real(states, times)
    first = strategy.find_all_possible_actions(gsm)
    assert strategy.find_all_possible_actions(gsm) == first and len(calls) == 1


def test_the_bot_finds_the_same_value_with_the_ai_order():
    """Alpha-beta gives the same value for any order of the same actions; the order only changes the cut-offs."""
    for seed, turns in ((7, 0), (11, 8), (5, 14)):
        gsm = game_after(seed, turns)
        plain = BotPlayerController(3, BotVoice(LINES), random.Random(0), 1, AllFindActionStrategy())
        smart = BotPlayerController(3, BotVoice(LINES), random.Random(0), 1,
                                    AIFindActionStrategy(max_returned_commands=None))
        before = snapshot(gsm)
        plain.choose_command(gsm)
        command = smart.choose_command(gsm)
        assert smart.last_value == plain.last_value
        assert snapshot(gsm) == before and gsm.submit(command).ok


def test_missing_weights_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        AIFindActionStrategy(weights=tmp_path / "none.safetensors")


# ---------------------------------------------------------------- learning
def planes(seed):
    return np.random.default_rng(seed).random((C.AI_CHANNELS, 10, 10), dtype=np.float32)


def test_memory_size_and_only_learning_mode_remembers():
    strategy = AIFindActionStrategy(AIMode.LEARNING, memory_size=5)
    for i in range(7):
        strategy.remember(planes(i), 1.0, 0.1, planes(i + 1), 0.9, False)
    assert len(strategy.memory) == 5 and strategy.train_step(8) is None
    with pytest.raises(RuntimeError):
        AIFindActionStrategy().remember(planes(0), 1.0, 0.0, planes(1), 0.0, True)


def test_targets():
    strategy = AIFindActionStrategy("LEARNING", gamma=0.5)
    strategy.remember(planes(0), 0.5, 0.3, planes(1), 0.0, True)
    strategy.remember(planes(2), 0.5, 0.3, planes(3), 0.25, False)
    done, going_on = strategy.targets(list(strategy.memory))
    assert done == pytest.approx(0.3)  # the game ended: just the reward
    following = strategy.predict(planes(3)[None].astype(np.float16).astype(np.float32), np.array([0.25]))[0]
    assert going_on == pytest.approx(0.3 + 0.5 * following, abs=1e-3)


def test_training_lowers_the_loss():
    strategy = AIFindActionStrategy(AIMode.LEARNING, seed=1)
    for i in range(16):
        strategy.remember(planes(i), 0.5, (-1) ** i * 0.5, planes(i), 0.0, True)
    losses = [strategy.train_step(16) for _ in range(40)]
    assert losses[-1] < losses[0] / 2


def test_save_load_and_pickle(tmp_path):
    learner = AIFindActionStrategy(AIMode.LEARNING, seed=2)
    for i in range(16):
        learner.remember(planes(i), i / 16, 0.2 * i, planes(i), 0.0, True)
    for _ in range(5):
        learner.train_step(16)
    path = learner.save(tmp_path / "net.safetensors")
    batch, times = np.stack([planes(i) for i in range(3)]), np.array([1.0, 0.5, 0.0], np.float32)
    worker = AIFindActionStrategy(weights=path)
    assert np.allclose(worker.predict(batch, times), learner.predict(batch, times), atol=1e-5)
    assert np.abs(worker.predict(batch, times)).max() > 0  # really trained, not the zero start
    copy = pickle.loads(pickle.dumps(worker))
    gsm = game_after(11, 5)
    assert copy.find_all_possible_actions(gsm) == worker.find_all_possible_actions(gsm)
    with pytest.raises(TypeError):
        pickle.dumps(learner)


def test_works_from_any_thread():
    """The web server asks from a new thread per request; tinygrad may only be used by one thread."""
    strategy = AIFindActionStrategy()
    batch = np.stack([planes(i) for i in range(70)])  # a batch size (128) no other test compiles
    times = np.linspace(0, 1, 70, dtype=np.float32)
    here = strategy.predict(batch[:5], times[:5])
    results, errors = [], []

    def request():
        try:
            results.append(strategy.predict(batch, times))
        except Exception as error:  # pragma: no cover - only when the fix is missing
            errors.append(error)

    thread = threading.Thread(target=request)
    thread.start()
    thread.join()
    assert not errors and np.allclose(results[0][:5], here)


# ---------------------------------------------------------------- training script (tools/train_ai_bot.py)
def test_training_script_plays_saves_and_logs(tmp_path):
    from tools.train_ai_bot import train

    out, log_file = tmp_path / "ai.safetensors", tmp_path / "train.log"
    summary = train(games=2, max_game_turns=12, out=out, log_file=log_file, seed=5, epochs=1, challenger_weights=None)
    assert summary.games == 2 and summary.next_seed == 7 and out.is_file()
    text = log_file.read_text(encoding="utf-8")
    assert "game 1/2 seed" in text and "game 2/2 seed" in text and "--load" in text  # the map seed is fixed now
    assert out.with_name("ai.opponent.safetensors").is_file()  # the opponent got the learner's weights
    benchmark_games = tmp_path / "train.benchmark.bgn"
    benchmark_games.write_text("last run's games\n", encoding="utf-8")
    again = train(games=1, load=out, out=out, log_file=log_file, max_game_turns=6, epochs=1,  # continue
                  csv_file=tmp_path / "train.csv", challenger_weights=None)
    assert again.games == 1
    text = log_file.read_text(encoding="utf-8")
    assert text.count("Training:") == 1 and "game 1/1 seed" in text  # overwritten, not appended to
    assert benchmark_games.read_text(encoding="utf-8") == ""  # emptied when training starts


def test_cosine_annealing_temperature_falls_from_max_to_min_and_restarts():
    from tools.train_ai_bot import cosine_annealing_temperature as anneal

    cycle = 100  # T_i
    t_max, t_min = C.AI_TEMPERATURE_MAX, C.AI_TEMPERATURE_MIN
    assert anneal(0, cycle) == pytest.approx(t_max)  # cycle start: most random
    assert anneal(50, cycle) == pytest.approx((t_max + t_min) / 2)  # half way
    assert anneal(99, cycle) == pytest.approx(t_min, abs=1e-3)  # cycle end: least random
    assert anneal(100, cycle) == pytest.approx(t_max)  # warm restart: T_cur is 0 again
    values = [anneal(game, cycle) for game in range(cycle)]
    assert values == sorted(values, reverse=True)  # never rises inside a cycle
    max_epoch_t = anneal(30, cycle)  # inside a game: from the game's max down to 0 over the max turns
    assert anneal(0, 60, 0.0, max_epoch_t) == pytest.approx(max_epoch_t)
    assert 0 < anneal(59, 60, 0.0, max_epoch_t) < max_epoch_t / 100
