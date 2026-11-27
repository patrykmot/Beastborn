# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Train the AI move-ordering network (``AIFindActionStrategy``) by playing games, with logs to follow progress.

Run from the project root::

    python tools/train_ai_bot.py --games 200 --seed 1
    python tools/train_ai_bot.py --games 200 --load beastborn/data/ai_bot.safetensors --seed 201
    python tools/train_ai_bot.py --games 100 --epochs 20 --opponent-weights beastborn/data/ai_bot.opponent.safetensors
    python tools/train_ai_bot.py --games 100 --challenger ""   # only the opponent, no TRAINING_CHALLENGER
    python tools/train_ai_bot.py --adventure --games 100 --epochs 50   # the adventure bot, on the maps of maps.json

Two kinds of bot are trained the same way; only the maps and the weights differ:

- classic (default): random maps, game i of an epoch on the map of seed i; weights AI_WEIGHTS_FILE
  (``ai_bot.safetensors``, opponent ``ai_bot.opponent.safetensors``);
- adventure (``--adventure``): the hand-made maps of ``--maps`` (default ``beastborn/data/maps.json``), each game on
  one of them rolled at random (repeatable for ``--seed``); weights AI_ADVENTURE_WEIGHTS_FILE
  (``ai_bot.adventure.safetensors``, opponent ``ai_bot.adventure.opponent.safetensors``).

Both write the same ``train_ai_bot.log`` / ``.csv`` / ``.bgn``, so ``tools/train_monitor.py`` follows either one
(it finds the weights being trained in the log). So do not run both at once: the second run would empty the log and
the games of the first. Each run is its own run in the csv; its log says which maps it plays (``Maps: ...``).

Training runs in ``--epochs`` rounds (default 10) of ``--games`` games each, so ``--games 100 --epochs 20`` plays
2000 games. After every epoch the learner's weights are written to the opponent's file (``--opponent-weights``,
default ``<out>.opponent.safetensors`` next to ``--out``) and the opponent is loaded again from that file, so it
gets smarter epoch by epoch. Each epoch ends with one summary line in the log.

The learner (a LEARNING ``AIFindActionStrategy``) plays one side of 10x10 games: P1 in even games, P2 in odd ones,
so it learns both sides. It looks one unit turn ahead (no alpha-beta): it plays the best action, or, with probability
``temperature``, a random one of all its actions (``AIFindActionStrategy.choose``). The Bellman target still uses the
best afterstate (Q-learning). The opponent always plays its best action. The temperature comes from Cosine Annealing
with Warm Restarts (``cosine_annealing_temperature``) in two steps:

1. per game, the game's max temperature (``max_epoch_t``): it starts each cycle at AI_TEMPERATURE_MAX, falls along a
   half cosine to AI_TEMPERATURE_MIN and jumps back to AI_TEMPERATURE_MAX when a cycle of ``total_games_number``
   games is over (default games x AI_TEMPERATURE_CYCLE_EPOCHS: a cycle lasts that many epochs and restarts together
   with a new epoch), so the learner keeps trying other moves instead of sticking to one tactic;
2. inside the game, per unit turn: from ``max_epoch_t`` down to 0 over MAX_GAME_TURNS unit turns, so the play
   gets greedier as the game goes on.

 Equally good actions come in random order (base strategy ``RandomAllFindActionStrategy``, repeatable
for the seed): with a fixed order the first one, waiting, would always win the tie, and a new network (all moves
worth 0) would never walk towards the enemy. The opponent is a frozen WORKING copy of the network loaded from
``--opponent-weights`` (default the ``--load`` file; without a file: a new network = best score).

Every second game is played against the TRAINING_CHALLENGER instead: a fixed AI loaded from ``--challenger`` (default
AI_TRAINING_CHALLENGER in constant.py; None there or ``--challenger ""`` = none: every game against the opponent),
which also always plays its best action and is never updated. So the learner meets one opponent that grows with it
and one that does not. The learner's seat then changes every two games (P1 against both, then P2 against both), so it
plays both sides against each of them.

After every learner turn it collects (previous afterstate, reward, best afterstate now); at the end of a game
(last afterstate, final reward, done). reward = score change / AI_SCORE_SCALE - AI_STEP_COST (every turn costs a
little: quicker is better) + AI_HILL_REWARD per hill level under each of its units + AI_SWAMP_REWARD (< 0) per unit
of it on mud (in the afterstate of its last action) + AI_PROGRESS_REWARD x how much closer its unit nearest to the
enemy Boss got (not in the last transition); the last one also gets +- AI_WIN_REWARD for a win / loss.

Every training game is a game against the bot, so it has the turn limit of one (MAX_GAME_TURNS, the sands of time):
when it runs out, both Bosses fall and nobody wins ("stopped" in the log and the csv). The learner's last transition
then gets AI_TIMEOUT_REWARD (half a lost game) instead of a score change (the time-out takes both armies off the
board, so the score after it says nothing), so it learns to finish the fight in time. The network reads the turns
left (its time input, next to the board planes), so it can tell a quiet start from a last chance. After each game the learner does one ``train_step`` per
AI_TRANSITIONS_PER_TRAIN_STEP transitions it stored (batches of AI_BATCH_SIZE).

The weights are saved every ``--save-every`` games, at the end, and on Ctrl+C. Continue a run with ``--load`` (only
the weights are loaded; the replay memory and Adam start empty). Logs: console and ``--log`` (default
train_ai_bot.log, overwritten when training starts). tinygrad on CPU needs ``clang`` on the PATH (or named by ``CC``).

Every epoch also appends one row to ``--csv`` (default train_ai_bot.csv, ``--csv ""`` = none): results, mean unit
turns (all games, won ones, lost ones), mean score, mean loss, memory, training steps and seconds. The file is
opened, written and closed once per epoch, so it costs nothing next to the games. ``tools/train_monitor.py`` shows
it as live charts.

Every game is also recorded in Beastborn Game Notation (``beastborn/game/bgn.py``) and appended to ``--bgn``
(default train_ai_bot.bgn, ``--bgn ""`` = none) when it ends: one line per game, players named Learner and Opponent.
The file is emptied when training starts. The Games tab of ``tools/train_monitor.py`` replays these games.

So the big files do not grow from run to run, three files are overwritten when training starts: ``--log``,
``--bgn`` and the benchmark games of ``tools/train_monitor.py`` next to ``--csv`` (``train_ai_bot.benchmark.bgn``).
"""
from __future__ import annotations

import argparse
import csv
import logging
import math
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from random import Random
from typing import Tuple

if not __package__:  # run as a file: make the 'beastborn' package importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402  (imports below the sys.path fix on purpose)
from tinygrad import Device  # noqa: E402

from beastborn import constant as C  # noqa: E402
from beastborn.control import (  # noqa: E402
    AIFindActionStrategy, AIMode, RandomAllFindActionStrategy,
)
from beastborn.control import ai_find_action_strategy as ai  # noqa: E402
from beastborn.control.ai_find_action_strategy import Ranked, score_difference, scale_score_for_ai  # noqa: E402
from beastborn.game import GameMap, GameRecorder, Phase, load_maps, map_game, new_game  # noqa: E402
from beastborn.game.bgn import append_bgn  # noqa: E402
from beastborn.game.commands import Command  # noqa: E402
from beastborn.game.state_machine import GameStateMachine  # noqa: E402

log: logging.Logger = logging.getLogger("train_ai_bot")

SUMMARY_EVERY: int = 10  # games per summary line
BENCHMARK_GAMES_SUFFIX: str = ".benchmark.bgn"  # train_ai_bot.csv -> train_ai_bot.benchmark.bgn (train_monitor.py)
DEFAULT_EPOCHS: int = 10  # rounds of ``games`` games; the opponent is refreshed after each one
LEARNER_NAME: str = "Learner"  # player names in the recorded games (--bgn)
OPPONENT_NAME: str = "Opponent"
CHALLENGER_NAME: str = "Challenger"  # the TRAINING_CHALLENGER (C.AI_TRAINING_CHALLENGER)
CSV_COLUMNS: tuple[str, ...] = (  # one row per epoch in --csv (read by tools/train_monitor.py)
    "run", "time", "epoch", "epochs", "games", "wins", "losses", "draws", "stopped",
    "unit_turns", "win_turns", "loss_turns", "score", "loss", "memory", "steps", "seconds",
)


@dataclass(frozen=True)
class GameResult:
    """One game, as the learner saw it (for the epoch summary)."""

    result: str  # win, loss, draw or stopped (the time ran out)
    turns: int
    score: int  # the learner's final score difference
    loss: float | None  # mean training loss of the game (None = no training step)
    opponent: str = OPPONENT_NAME  # who it played: OPPONENT_NAME or CHALLENGER_NAME


@dataclass
class Summary:
    """What a training run did (also returned to tests)."""

    games: int = 0
    wins: int = 0
    losses: int = 0
    draws: int = 0
    stopped: int = 0  # games whose time ran out (MAX_GAME_TURNS): both Bosses fell
    steps: int = 0  # training steps
    results: list[str] = field(default_factory=list)
    next_seed: int = 0


def cosine_annealing_temperature(step: int, total_steps: int, temperature_min: float = C.AI_TEMPERATURE_MIN,
                                 temperature_max: float = C.AI_TEMPERATURE_MAX) -> float:
    """Top-K temperature by Cosine Annealing with Warm Restarts.

    T_t = T_min + 1/2 (T_max - T_min) (1 + cos(T_cur / T_i * pi)), with T_i = ``total_steps`` (steps in one cycle)
    and T_cur = steps since the last restart (``step`` % T_i, so it is 0 again when a new cycle starts).
    Used twice: per game (step = games played, the game's max temperature) and per unit turn inside a game
    (step = unit turns played, ``total_steps`` = max turns, from that max down to 0).
    """
    if total_steps < 1:
        raise ValueError("total_steps must be at least 1")
    t_cur: int = step % total_steps
    return temperature_min + 0.5 * (temperature_max - temperature_min) * (1 + math.cos((t_cur / total_steps) * math.pi))


def train(
    games: int = 100, opponent_weights: Path | None = None, load: Path | None = None,
    out: Path = C.AI_WEIGHTS_FILE, seed: int = 1, save_every: int = 10, max_game_turns: int = C.MAX_GAME_TURNS,
    log_file: Path | None = Path("train_ai_bot.log"), epochs: int = DEFAULT_EPOCHS,
    csv_file: Path | None = None, bgn_file: Path | None = None, temperature_min: float = C.AI_TEMPERATURE_MIN,
    temperature_max: float = C.AI_TEMPERATURE_MAX, total_games_number: int | None = None,
    challenger_weights: Path | None = C.AI_TRAINING_CHALLENGER, maps: list[GameMap] | None = None,
) -> Summary:
    """Play ``epochs`` x ``games`` training games and save the learner's weights to ``out``. Ctrl+C saves and stops.

    Max temperature of each game: ``cosine_annealing_temperature`` from ``temperature_max`` down to
    ``temperature_min`` over a cycle of ``total_games_number`` games (None = games x AI_TEMPERATURE_CYCLE_EPOCHS, i.e.
    that many epochs), then a warm restart. Inside a game it falls from there to 0 over ``max_game_turns`` unit turns.
    ``max_game_turns``: the turn limit of every game (MAX_GAME_TURNS, as against the bot; shorter = quicker tests).
    The opponent: ``opponent_weights`` (None = ``load``; no file = a new network), always its best action.
    After every epoch the opponent gets the learner's weights: they are saved to its file and loaded again.
    ``challenger_weights``: the TRAINING_CHALLENGER, a fixed AI (always its best action) that plays every second game
    instead of the opponent (None = no challenger: every game against the opponent).
    ``csv_file``: one row of epoch statistics is appended there after every epoch (None = no file).
    ``bgn_file``: emptied now, then every game is appended to it in BGN when it ends (None = no file).
    ``log_file`` is overwritten now, and the benchmark games next to ``csv_file`` (if there are any) are emptied.
    ``maps``: hand-made maps (the adventure bot): every game is played on one of them, rolled at random (repeatable
    for ``seed``). None = random maps, as always: game i of every epoch on the map of seed i.
    """
    if epochs < 1:
        raise ValueError("epochs must be at least 1")
    if maps is not None and not maps:
        raise ValueError("maps: at least one map (None = random maps)")
    if total_games_number is None:
        total_games_number = games * C.AI_TEMPERATURE_CYCLE_EPOCHS  # one cycle = AI_TEMPERATURE_CYCLE_EPOCHS epochs
    opponent_file: Path = (Path(opponent_weights) if opponent_weights is not None
                           else Path(out).with_name(Path(out).stem + ".opponent.safetensors"))
    handler: logging.Handler | None = _log_to_file(log_file)
    try:
        rng = random.Random(seed)
        map_rng: Random | None = random.Random(seed) if maps else None  # its own: the rest plays as without maps
        learner = AIFindActionStrategy(AIMode.LEARNING, weights=load, seed=seed,
                                       base=RandomAllFindActionStrategy(random.Random(rng.random())))
        frozen: AIFindActionStrategy = getOpponent(None, load, opponent_weights, rng, seed)
        challenger: AIFindActionStrategy | None = (getOpponent(None, None, Path(challenger_weights), rng, seed)
                                                   if challenger_weights is not None else None)
        train_from: int = C.AI_WARMUP_MEMORY
        log.info("Training: %d epochs x %d games from seed %d vs ai (%s), max %d unit turns, "
                 "temperature %.2f..%.2f per game (cosine, restart every %d games), then down to 0 in a game, "
                 "save every %d to %s", epochs, games, seed,
                 frozen.weights or "new network", max_game_turns,
                 temperature_max, temperature_min, total_games_number, save_every, out)
        log.info("Every second game vs %s: %s", CHALLENGER_NAME,
                 challenger.weights if challenger is not None else "none (every game vs the opponent)")
        log.info(f"Training from = {train_from}")
        log.info("Learner weights: %s; device: %s", load or "new network", Device.DEFAULT)
        log.info("Maps: %s", f"{len(maps)} hand-made, rolled every game: {', '.join(m.key for m in maps)}"
                 if maps else "random (game i of an epoch: seed i)")
        if bgn_file is not None:
            bgn_file = _new_bgn_file(Path(bgn_file))
        if csv_file is not None:  # the last run's benchmark games (tools/train_monitor.py)
            _empty_file(Path(csv_file).with_name(Path(csv_file).stem + BENCHMARK_GAMES_SUFFIX))
        epsilon: float = C.AI_EPSILON
        summary = Summary(next_seed=seed)
        started: float = time.perf_counter()
        run: str = time.strftime("%Y-%m-%d %H:%M:%S")  # names this run's rows in the csv file
        try:
            for epoch in range(epochs):
                epoch_started: float = time.perf_counter()
                played: list[GameResult] = []
                for index in range(games):
                    warming: bool = len(learner.memory) < train_from
                    max_epoch_t: float = cosine_annealing_temperature(summary.games, total_games_number,
                                                                      temperature_min, temperature_max)
                    # with a challenger: opponent, challenger, opponent... and the seat changes every two games
                    vs_challenger: bool = challenger is not None and summary.games % 2 == 1
                    seat: int = (summary.games // (2 if challenger is not None else 1)) % 2
                    game_map: GameMap | None = map_rng.choice(maps) if map_rng is not None and maps else None
                    played.append(_play(epoch, epochs, index, games, index, learner,
                                        challenger if vs_challenger else frozen, rng, max_game_turns,
                                        max_epoch_t,
                                        summary, epsilon, train=not warming, bgn_file=bgn_file, seat=seat,
                                        opponent_name=CHALLENGER_NAME if vs_challenger else OPPONENT_NAME,
                                        game_map=game_map))
                    if warming and len(learner.memory) >= train_from:
                        log.info("Warm-up done: %d transitions in memory, training starts", len(learner.memory))
                    summary.next_seed = seed + summary.games
                    if summary.games % SUMMARY_EVERY == 0:
                        _log_summary(summary)
                    if summary.games % save_every == 0:
                        _save(learner, out)
                seconds: float = time.perf_counter() - epoch_started
                _log_epoch(epoch, epochs, played, len(learner.memory), seconds)
                if csv_file is not None:
                    _append_csv(csv_file, run, epoch, epochs, played, len(learner.memory), summary.steps, seconds)
                if _save(learner, opponent_file):  # a smarter opponent: the learner now
                    frozen = getOpponent(frozen, load, opponent_file, rng, seed)

                    log.info("epoch %d/%d: opponent updated from %s", epoch + 1, epochs, opponent_file)
        except KeyboardInterrupt:
            log.info("Stopped by Ctrl+C after %d games", summary.games)
        _save(learner, out)
        log.info("Done: %d games (%d wins, %d losses, %d draws, %d stopped), %d training steps, %.0f s",
                 summary.games, summary.wins, summary.losses, summary.draws, summary.stopped, summary.steps,
                 time.perf_counter() - started)
        log.info("continue with: --load %s --seed %d", out, summary.next_seed)
        return summary
    finally:
        if handler is not None:
            log.removeHandler(handler)
            handler.close()


def getOpponent(frozen: AIFindActionStrategy | None, load: Path | None, opponent_weights: Path | None, rng: Random,
                seed: int) -> AIFindActionStrategy:
    frozen = AIFindActionStrategy(AIMode.WORKING, weights=opponent_weights or load, seed=seed,
                                  base=RandomAllFindActionStrategy(random.Random(rng.random())),
                                  rng=random.Random(rng.random()), temperature=0.0,
                                  top_k=1)  # Top-K keep it low  0.2 means be greedy, play best moves mostly!
    return frozen


def _play(epoch: int, epochs: int, index: int, games: int, game_seed: int, learner: AIFindActionStrategy,
          opponent_strategy: AIFindActionStrategy, rng: random.Random, max_game_turns: int, max_epoch_t: float,
          summary: Summary,  epsilon: float, train: bool = True, bgn_file: Path | None = None, seat: int = 0,
          opponent_name: str = OPPONENT_NAME, game_map: GameMap | None = None) -> GameResult:
    """Game ``index`` of epoch ``epoch`` (both from 0); the learner remembers its transitions and trains after it.

    ``seat``: the learner's player (0 = P1). ``opponent_strategy`` plays the other one, named ``opponent_name``
    (the opponent or the challenger).
    ``bgn_file``: the game is appended to it in BGN when it ends.
    ``game_map``: a hand-made map to play on (None = the random map of ``game_seed``).
    ``max_game_turns``: the game's turn limit (the sands of time); when it runs out both Bosses fall.
    Top-K temperature of each unit turn (both sides): from ``max_epoch_t`` down to 0 over ``max_game_turns`` unit
    turns.
    """
    started: float = time.perf_counter()
    names: list[str] = [LEARNER_NAME, opponent_name] if seat == 0 else [opponent_name, LEARNER_NAME]
    gsm: GameStateMachine = (map_game(game_map, player_names=names, max_turns=max_game_turns) if game_map is not None
                             else new_game(seed=game_seed, player_names=names, max_turns=max_game_turns))
    where: str = f"map {game_map.key}" if game_map is not None else f"seed {game_seed}"
    recorder: GameRecorder | None = GameRecorder(gsm) if bgn_file is not None else None
    pending: Ranked | None = None  # the learner's last afterstate
    losses: list[float] = []
    results: list = []
    turns: int = 0
    last_score: int = 0  # the learner's score difference before the last unit turn (a time-out wipes the board)
    assert max_epoch_t <= 1 # Otherwise max_epoch_t^2 will be bigger not smaller!
    min_temp =  max_epoch_t * max_epoch_t
    while gsm.phase is Phase.AWAITING_COMMAND:  # the turn limit always ends the game
        temperature: float = cosine_annealing_temperature(turns, max_game_turns, min_temp, max_epoch_t)
        turns += 1
        last_score = score_difference(gsm, seat)
        if gsm.active_player != seat:
            action = get_opponent_move(gsm, opponent_strategy, rng, temperature)
            _submit(gsm, action)
            continue
        ranked: list[Ranked] = learner.rank(gsm)
        if pending is not None:  # the best afterstate now is the "max" of the Bellman target
            reward: float = (scale_score_for_ai(ranked[0].score - pending.score) - C.AI_STEP_COST
                             + C.AI_PROGRESS_REWARD * _progress(pending.afterstate, ranked[0].afterstate)
                             + _terrain_reward(pending.afterstate))
            results.append((pending.afterstate, pending.time, reward, ranked[0].afterstate, ranked[0].time, False))
        pending = learner.choose(ranked, temperature)  # Proportional Top-K Sampling
        #pending = ranked[0] if rng.random() >= max_epoch_t else rng.choice(ranked)

        _submit(gsm, pending.action)

    if recorder is not None and bgn_file is not None:
        _append_bgn(bgn_file, recorder)
    winner: int | None = gsm.view().winner
    result: str
    bonus: float
    timed_out: bool = gsm.view().timed_out
    if timed_out:  # both Bosses fell: half a lost game, so the learner hurries
        result, bonus = "stopped", C.AI_TIMEOUT_REWARD
        summary.stopped += 1
    elif winner is None:
        result, bonus = "draw", 0
        summary.draws += 1
    elif winner == seat:
        result, bonus = "win", C.AI_WIN_REWARD
        summary.wins += 1
    else:
        result, bonus = "loss", -C.AI_WIN_REWARD
        summary.losses += 1
    # after a time-out both armies are off the board (score difference 0): the score before the last unit turn
    final: int = last_score if timed_out else score_difference(gsm, seat)
    score_for_network = 0
    if pending is not None:
        change: float = 0.0 if timed_out else scale_score_for_ai(final - pending.score)
        score_for_network = change + bonus - C.AI_STEP_COST
        results.append((pending.afterstate, pending.time, score_for_network,
                        np.zeros_like(pending.afterstate), 0.0, True))

    for r in results:  # every turn cost and every step towards the enemy Boss is worth learning
        learner.remember(*r)
    for _ in range(-(-len(results) // C.AI_TRANSITIONS_PER_TRAIN_STEP) if train else 0):  # ceil: more data, more steps
        loss: float | None = learner.train_step()
        if loss is None:
            break
        losses.append(loss)
        summary.steps += 1

    summary.games += 1
    summary.results.append(result)

    mean_loss: str = f"{np.mean(losses):.4f}" if losses else "-"
    log.info("epoch %d/%d game %d/%d %s as P%d vs %s: %s after %d unit turns, score %+d, score for net %+.2f, "
             "loss %s (%d steps), memory %d, max temperature %.3f, training = "+ str(train)+", %.1f s",
             epoch + 1, epochs, index + 1, games, where, seat + 1, opponent_name, result, turns, final,
             score_for_network, mean_loss, len(losses), len(learner.memory), max_epoch_t,
             time.perf_counter() - started)
    return GameResult(result, turns, final, float(np.mean(losses)) if losses else None, opponent_name)


def _boss_distance(planes: np.ndarray) -> float | None:
    """Distance (Manhattan, / width + height) from my unit nearest to the enemy Boss, in the learner's planes.

    My own Boss does not count (it should not lead the attack). None when there is no such unit or no enemy Boss.
    """
    fighters: tuple[int, ...] = tuple(ch for ch in ai.CH_MY_IDENTITY if ch != ai.CH_MY_BOSS)
    mine: np.ndarray = np.argwhere(planes[list(fighters)].max(axis=0) > 0)
    boss: np.ndarray = np.argwhere(planes[ai.CH_ENEMY_BOSS] > 0)
    if len(mine) == 0 or len(boss) == 0:
        return None
    return float(np.abs(mine - boss[0]).sum(axis=1).min()) / (planes.shape[1] + planes.shape[2])


def _terrain_reward(planes: np.ndarray) -> float:
    """Where my units stand, in the learner's planes: AI_HILL_REWARD per elevation level under each of them, plus
    AI_SWAMP_REWARD (< 0) for each of them on difficult terrain (mud)."""
    mine: np.ndarray = planes[ai.CH_MY_HP] > 0  # every living unit of mine, the Boss too
    levels: float = float(np.rint(planes[ai.CH_ELEVATION][mine] * C.MAX_ELEVATION).sum())
    swamp: float = float((planes[ai.CH_DIFFICULT][mine] > 0).sum())
    return C.AI_HILL_REWARD * levels + C.AI_SWAMP_REWARD * swamp


def _progress(before: np.ndarray, after: np.ndarray) -> float:
    """How much closer (0..1) my nearest unit got to the enemy Boss from one afterstate to the next (< 0 = away)."""
    start: float | None = _boss_distance(before)
    end: float | None = _boss_distance(after)
    return 0.0 if start is None or end is None else start - end


def get_opponent_move(gsm: GameStateMachine, opponent_strategy: AIFindActionStrategy, rng: Random,
                      temperature: float | None = None) -> Command:
    """The opponent's best action (``rng`` and ``temperature``: for the variants below)."""
    # return opponent_strategy.choose(opponent_strategy.rank(gsm), temperature).action
    # Return randomly two best possible actions:
    # return rng.choice(opponent_strategy.rank(gsm)[0:2]).action
    return opponent_strategy.rank(gsm)[0].action


def _save(learner: AIFindActionStrategy, path: Path) -> bool:
    """Save the learner's weights to ``path``; False (and a warning) when the file cannot be written. Never stops
    training: the next save tries again."""
    try:
        log.info("Saved %s", learner.save(path))
        return True
    except OSError as error:  # e.g. Windows: the file stayed open in another program
        log.warning("Could not save %s (the new weights are in %s.tmp): %s", path, Path(path).name, error)
        return False


def _submit(gsm: GameStateMachine, action: Command) -> None:
    if not gsm.submit(action).ok:  # cannot happen: strategies list only what submit accepts
        raise RuntimeError(f"Action {action!r} was rejected")


def _log_summary(summary: Summary) -> None:
    last: list[str] = summary.results[-SUMMARY_EVERY:]
    log.info("last %d games: %d wins, %d losses, %d draws, %d stopped (total %d games, %d wins)",
             len(last), last.count("win"), last.count("loss"), last.count("draw"), last.count("stopped"),
             summary.games, summary.wins)


def _log_epoch(epoch: int, epochs: int, played: list[GameResult], memory: int, seconds: float) -> None:
    """One line per epoch, like the game line: results, mean unit turns, mean score, mean loss."""
    results: list[str] = [g.result for g in played]
    losses: list[float] = [g.loss for g in played if g.loss is not None]
    mean_loss: str = f"{np.mean(losses):.4f}" if losses else "-"
    log.info("epoch %d/%d: %d games, %d wins, %d losses, %d draws, %d stopped, %.1f unit turns, score %+.1f, "
             "loss %s, memory %d, %.1f s",
             epoch + 1, epochs, len(played), results.count("win"), results.count("loss"), results.count("draw"),
             results.count("stopped"), np.mean([g.turns for g in played]) if played else 0.0,
             np.mean([g.score for g in played]) if played else 0.0, mean_loss, memory, seconds)
    for name in (OPPONENT_NAME, CHALLENGER_NAME):  # results per opponent (only when both played)
        games: list[GameResult] = [g for g in played if g.opponent == name]
        if games and len(games) < len(played):
            results = [g.result for g in games]
            log.info("epoch %d/%d vs %s: %d games, %d wins, %d losses, %d draws, %d stopped, score %+.1f",
                     epoch + 1, epochs, name, len(games), results.count("win"), results.count("loss"),
                     results.count("draw"), results.count("stopped"), np.mean([g.score for g in games]))


def _append_csv(csv_file: Path, run: str, epoch: int, epochs: int, played: list[GameResult], memory: int,
                steps: int, seconds: float) -> None:
    """Append one epoch row to ``csv_file`` (with the header first when the file is new). Never stops training."""
    def mean(values: list[float]) -> str:
        return f"{sum(values) / len(values):.2f}" if values else ""

    results: list[str] = [g.result for g in played]
    row: tuple = (
        run, time.strftime("%Y-%m-%d %H:%M:%S"), epoch + 1, epochs, len(played),
        results.count("win"), results.count("loss"), results.count("draw"), results.count("stopped"),
        mean([g.turns for g in played]),
        mean([g.turns for g in played if g.result == "win"]),
        mean([g.turns for g in played if g.result == "loss"]),
        mean([g.score for g in played]),
        f"{np.mean([g.loss for g in played if g.loss is not None]):.4f}" if any(g.loss is not None for g in played)
        else "",
        memory, steps, f"{seconds:.1f}",
    )
    try:
        new: bool = not csv_file.exists() or csv_file.stat().st_size == 0
        with open(csv_file, "a", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            if new:
                writer.writerow(CSV_COLUMNS)
            writer.writerow(row)
    except OSError as error:  # e.g. the file is open in Excel: skip this row, keep training
        log.warning("Could not write %s: %s", csv_file, error)


def _new_bgn_file(bgn_file: Path) -> Path | None:
    """An empty ``bgn_file`` for this run (None = it cannot be written: no games are recorded)."""
    try:
        bgn_file.write_text("", encoding="utf-8")
    except OSError as error:
        log.warning("Could not create %s, games are not recorded: %s", bgn_file, error)
        return None
    log.info("Games are recorded in %s", bgn_file)
    return bgn_file


def _empty_file(path: Path) -> None:
    """Empty ``path`` if it exists. Never stops training."""
    if not path.exists():
        return
    try:
        path.write_text("", encoding="utf-8")
    except OSError as error:
        log.warning("Could not empty %s: %s", path, error)
        return
    log.info("Emptied %s", path)


def _append_bgn(bgn_file: Path, recorder: GameRecorder) -> None:
    """Append the recorder's game to ``bgn_file``. Never stops training."""
    try:
        append_bgn(bgn_file, recorder.record())
    except OSError as error:  # e.g. the file is locked: skip this game, keep training
        log.warning("Could not write %s: %s", bgn_file, error)


def _log_to_file(log_file: Path | None) -> logging.Handler | None:
    log.setLevel(logging.INFO)
    if log_file is None:
        return None
    handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")  # overwritten: one run per log
    handler.setFormatter(logging.Formatter(C.LOG_FORMAT))
    log.addHandler(handler)
    return handler


def main(argv: list[str] | None = None) -> None:
    # no abbreviations: an old "--opponent ai" must not be taken for "--opponent-weights ai"
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    parser.add_argument("--adventure", action="store_true",
                        help="train the adventure bot: only on the hand-made maps of --maps, its own weights")
    parser.add_argument("--maps", type=Path, default=C.DEFAULT_MAPS_FILE,
                        help="the hand-made maps of --adventure (default beastborn/data/maps.json)")
    parser.add_argument("--games", type=int, default=100, help="games per epoch")
    parser.add_argument("--epochs", type=int, default=DEFAULT_EPOCHS,
                        help="rounds of --games games; the opponent gets the learner's weights after each one")
    parser.add_argument("--opponent-weights", type=Path,
                        help="weights of the opponent (default: --load); overwritten after every epoch")
    parser.add_argument("--challenger", default=str(C.AI_TRAINING_CHALLENGER or ""),  # None in constant.py: none
                        help='weights of the TRAINING_CHALLENGER, the fixed AI of every second game ("" = none)')
    parser.add_argument("--load", type=Path, help="weights to continue from (default: a new network)")
    parser.add_argument("--out", type=Path,
                        help="where the weights are saved (default AI_WEIGHTS_FILE, --adventure: AI_ADVENTURE_WEIGHTS_FILE)")
    parser.add_argument("--seed", type=int, default=1, help="seed of the first game (game i uses seed + i)")
    parser.add_argument("--save-every", type=int, default=10, help="save the weights every N games")
    parser.add_argument("--log", type=Path, default=Path("train_ai_bot.log"), help="log file, overwritten at the start")
    parser.add_argument("--csv", default="train_ai_bot.csv",
                        help='epoch statistics, one row per epoch, for tools/train_monitor.py ("" = none)')
    parser.add_argument("--bgn", default="train_ai_bot.bgn",
                        help='every game in BGN, emptied at the start, for tools/train_monitor.py ("" = none)')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format=C.LOG_FORMAT)
    try:
        maps: list[GameMap] | None = load_maps(args.maps) if args.adventure else None
    except ValueError as error:  # MapError: say what is wrong with the file, no traceback
        parser.error(str(error))
    train(args.games, args.opponent_weights, args.load,
          args.out or (C.AI_ADVENTURE_WEIGHTS_FILE if args.adventure else C.AI_WEIGHTS_FILE), args.seed,
          args.save_every, log_file=args.log, epochs=args.epochs,
          csv_file=Path(args.csv) if args.csv else None, bgn_file=Path(args.bgn) if args.bgn else None,
          challenger_weights=Path(args.challenger) if args.challenger else None, maps=maps)


if __name__ == "__main__":
    main()
