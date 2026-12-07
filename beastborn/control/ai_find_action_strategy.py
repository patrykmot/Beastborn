# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""AI move ordering: a small tinygrad network rates the board after each action; the actions come best first.

``AIFindActionStrategy`` lists the same actions as its base strategy (default ``AllFindActionStrategy``), sorted by
the **value of the afterstate** (the board right after the action) for the player who moves now:

    value(A) = evaluate(A) / AI_SCORE_SCALE + net(A)

``evaluate`` is the exact score difference (my score minus my opponent's, as the bot's ``evaluate``); the network
(``AfterstateNet``, a Mini-ResNet) only guesses how that score will change later. Its last layer starts at zero, so a
new network predicts 0 and the order is the exact score order. A won game is ``+inf``, a lost one ``-inf``.
``rank`` always lists every action, best first.

Proportional Top-K Sampling (``choose``): the move is drawn from the best ``top_k`` actions (``AI_TOP_K``) with
weights softmax(value / ``temperature``) (``top_k_probabilities``; ``temperature`` 1.0 = plain softmax, the
default; training passes an annealed one to ``choose``). A won game (+inf) is always taken.
``find_all_possible_actions`` puts the drawn action first, then the others best first, and returns at most
``max_returned_commands`` of them (default ``AI_MAX_RETURNED_COMMANDS``; None = all). So with 1 the bot plays the
drawn action. ``top_k=1`` = always the best action (no randomness).

Modes (``AIMode``): WORKING rates and sorts. LEARNING also keeps a replay memory (``remember``) and trains the network
(``train_step``): target = reward + gamma * net(best next afterstate of the same player), MSE loss, Adam.
Training games: ``tools/train_ai_bot.py``.

The network reads ``constant.MAP_SIZE`` x ``MAP_SIZE`` boards, the size of every game; a custom board of another
size raises ``ValueError``. Next to the planes it reads how much time is left (``time_left``: the turns not over yet /
the game's turn limit, constant.MAX_GAME_TURNS), one number that joins the board features at the hidden layer, so it
can learn to hurry. An afterstate is therefore its planes and its time, everywhere: ``Ranked``, ``Transition``,
``predict``.

Read only, like every strategy: each action is tried with ``submit`` and always undone with ``rollback``.

tinygrad picks its device itself (its CPU device compiles with ``clang``: on the PATH, or named by ``CC``).

tinygrad is not thread-safe (its compile cache is one SQLite connection, usable only by the thread that opened it), but
the web server answers each request on its own thread. So every tinygrad call of this module runs on one thread of its
own (``_on_tinygrad_thread``), whatever thread asks.
"""
from __future__ import annotations

import functools
import json
import logging
import math
import os
import random
import threading
import time
import weakref
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, NamedTuple, ParamSpec, Sequence, TypeVar

import numpy as np
from tinygrad import Tensor, TinyJit, nn
from tinygrad.nn.state import get_parameters, get_state_dict, load_state_dict

from beastborn import constant as C
from beastborn.control.find_action_strategy import AllFindActionStrategy, FindActionStrategy
from beastborn.domain.effects import EffectKind
from beastborn.domain.player import opponent
from beastborn.game.commands import Command, CommandResult
from beastborn.game.state import Phase
from beastborn.game.state_machine import GameStateMachine
from beastborn.game.view import GameView

# Input planes (AI_CHANNELS), defined in constant.py. "My" = the player who chooses the action, see
# ``AIFindActionStrategy.rank``. Enemy planes = my planes + CH_ENEMY_OFFSET.
CH_ELEVATION, CH_DIFFICULT = C.CH_ELEVATION, C.CH_DIFFICULT
CH_MY_RAT, CH_MY_PEASANT, CH_MY_ARCHER, CH_MY_BOSS = C.CH_MY_RAT, C.CH_MY_PEASANT, C.CH_MY_ARCHER, C.CH_MY_BOSS
CH_MY_HP, CH_MY_ENERGY, CH_MY_VENOM = C.CH_MY_HP, C.CH_MY_ENERGY, C.CH_MY_VENOM
CH_ENEMY_RAT, CH_ENEMY_PEASANT, CH_ENEMY_ARCHER, CH_ENEMY_BOSS = (C.CH_ENEMY_RAT, C.CH_ENEMY_PEASANT,
                                                                  C.CH_ENEMY_ARCHER, C.CH_ENEMY_BOSS)
CH_ENEMY_HP, CH_ENEMY_ENERGY, CH_ENEMY_VENOM = C.CH_ENEMY_HP, C.CH_ENEMY_ENERGY, C.CH_ENEMY_VENOM
CH_MY_IDENTITY: tuple[int, ...] = (CH_MY_RAT, CH_MY_PEASANT, CH_MY_ARCHER, CH_MY_BOSS)  # one per unit type
CH_ENEMY_IDENTITY: tuple[int, ...] = tuple(ch + C.CH_ENEMY_OFFSET for ch in CH_MY_IDENTITY)

log: logging.Logger = logging.getLogger("find_action_strategy")

class AIMode(str, Enum):
    WORKING = "WORKING"  # rate and sort the actions
    LEARNING = "LEARNING"  # also remember transitions and train the network


@dataclass(frozen=True, eq=False)
class Ranked:
    """One action with the board after it, from the point of view of the player who chose it."""

    action: Command
    value: float  # score / AI_SCORE_SCALE + net, or +inf / -inf for a won / lost game
    score: int  # score difference after the action (my score minus my opponent's)
    afterstate: np.ndarray  # (AI_CHANNELS, MAP_SIZE, MAP_SIZE), float32
    time: float  # time_left after the action (1.0 = all the time, 0.0 = it has run out)


class Transition(NamedTuple):
    state: np.ndarray  # float16
    time: float  # the state's time_left
    reward: float
    next_state: np.ndarray  # float16
    next_time: float  # the next state's time_left (0.0 when ``done``: not read)
    done: bool


def score_difference(gsm: GameStateMachine, me: int) -> int:
    """My score minus my opponent's (the bot's ``evaluate``)."""
    return gsm.score(me) - gsm.score(opponent(me))

def scale_score_for_ai(score):
    return score / C.AI_SCORE_SCALE


def time_left(view: GameView) -> float:
    """The network's time input: unit turns not over yet / the game's turn limit (1.0 = all the time, 0.0 = it has
    run out); 1.0 in a game without a limit. The same for both sides."""
    left: int | None = view.turns_left
    return 1.0 if left is None or view.max_turns is None else left / view.max_turns


def top_k_probabilities(values: Sequence[float], temperature: float = 1.0) -> list[float]:
    """Softmax of ``values`` (sorted, best first) / ``temperature``: probabilities that sum to 1.0.

    Stable: the best value is subtracted first, so every exp() is in (0, 1]. A won game (+inf) at the top gets 1.0;
    a lost one (-inf) gets 0.0; when every value is -inf the first one gets 1.0. ``temperature`` <= 0: greedy (the
    first one gets 1.0), as the limit of an ever lower temperature.
    """
    best: float = values[0]
    if not math.isfinite(best) or temperature <= 0:
        return [1.0] + [0.0] * (len(values) - 1)
    weights: list[float] = [math.exp((v - best) / temperature) for v in values]
    total: float = sum(weights)
    return [w / total for w in weights]

# ---------------------------------------------------------------------- one thread for tinygrad
_P = ParamSpec("_P")
_R = TypeVar("_R")
_tinygrad_pool: ThreadPoolExecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tinygrad")
_tinygrad_thread: threading.local = threading.local()  # .inside = True on the tinygrad thread


def _on_tinygrad_thread(function: Callable[_P, _R]) -> Callable[_P, _R]:
    """Run ``function`` on the one tinygrad thread and wait for it (directly when already there)."""
    def run(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        _tinygrad_thread.inside = True
        return function(*args, **kwargs)

    @functools.wraps(function)
    def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        if getattr(_tinygrad_thread, "inside", False):
            return function(*args, **kwargs)
        return _tinygrad_pool.submit(run, *args, **kwargs).result()

    return wrapper


# ---------------------------------------------------------------------- weights files (.safetensors)
# Read and written with plain file I/O, not tinygrad's safe_load / safe_save: those go through tinygrad's "disk"
# device, which memory-maps the file and keeps it open, so on Windows the next save of the same file fails
# (WinError 32, "the file is used by another process").
_SAFETENSORS_F32: str = "F32"
_LEAKY_SLOPE_KEY: str = "leaky_slope"  # in the file's __metadata__ (AfterstateNet.leaky_slope); missing = 0 (ReLU)
# Windows: putting the new file in place fails (WinError 5 / 32) while another program has the old one open for a
# moment (antivirus, search indexer, IDE, a bot loading it), so it is tried again a few times before giving up.
_REPLACE_TRIES: int = 10
_REPLACE_WAIT: float = 0.1  # seconds before the 1st retry, 0.2 before the 2nd, ... (4.5 s in all)


def write_weights(path: Path, tensors: dict[str, Tensor], metadata: dict[str, str] | None = None) -> None:
    """Save float32 tensors as a ``.safetensors`` file: written next to it first, then put in its place.
    ``metadata``: text values for the format's ``__metadata__`` (e.g. the activation's slope)."""
    arrays: dict[str, np.ndarray] = {name: t.numpy().astype("<f4") for name, t in tensors.items()}
    header: dict[str, Any] = {"__metadata__": metadata} if metadata else {}
    offset: int = 0
    for name, array in arrays.items():
        header[name] = {"dtype": _SAFETENSORS_F32, "shape": list(array.shape),
                        "data_offsets": [offset, offset + array.nbytes]}
        offset += array.nbytes
    text: bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 8)  # the format pads the header to 8 bytes
    temporary: Path = path.with_name(path.name + ".tmp")
    with open(temporary, "wb") as file:
        file.write(len(text).to_bytes(8, "little"))
        file.write(text)
        for array in arrays.values():
            file.write(array.tobytes())
    for attempt in range(1, _REPLACE_TRIES + 1):
        try:
            os.replace(temporary, path)  # a save stopped half-way never leaves a broken weights file
            return
        except PermissionError:  # the file is open elsewhere for a moment (Windows): wait, try again
            if attempt == _REPLACE_TRIES:
                raise  # the new weights stay in ``temporary``
            time.sleep(_REPLACE_WAIT * attempt)


def read_weights(path: Path) -> dict[str, Tensor]:
    """Load a ``.safetensors`` file of float32 tensors into memory (the file is closed afterwards)."""
    data: bytes = path.read_bytes()
    size: int = int.from_bytes(data[:8], "little")
    header: dict[str, Any] = json.loads(data[8:8 + size])
    body: memoryview = memoryview(data)[8 + size:]
    tensors: dict[str, Tensor] = {}
    for name, info in header.items():
        if name == "__metadata__":
            continue
        if info["dtype"] != _SAFETENSORS_F32:
            raise ValueError(f"{path}: {name} is {info['dtype']}, only {_SAFETENSORS_F32} weights are supported")
        start, end = info["data_offsets"]
        tensors[name] = Tensor(np.frombuffer(body[start:end], dtype="<f4").reshape(info["shape"]).copy())
    return tensors


def read_leaky_slope(path: Path) -> float:
    """The LeakyReLU slope the network in ``path`` was trained with; 0 (= ReLU) for files saved before it was kept."""
    with open(path, "rb") as file:
        size: int = int.from_bytes(file.read(8), "little")
        header: dict[str, Any] = json.loads(file.read(size))
    return float(header.get("__metadata__", {}).get(_LEAKY_SLOPE_KEY, 0.0))


# ---------------------------------------------------------------------- the network
class ResBlock:
    def __init__(self, filters: int, leaky_slope: float = C.AI_LEAKY_SLOPE) -> None:
        self.conv1: nn.Conv2d = nn.Conv2d(filters, filters, 3, padding=1)
        self.conv2: nn.Conv2d = nn.Conv2d(filters, filters, 3, padding=1)
        self.leaky_slope: float = leaky_slope

    def __call__(self, x: Tensor) -> Tensor:
        return (self.conv2(self.conv1(x).leaky_relu(self.leaky_slope)) + x).leaky_relu(self.leaky_slope)


class AfterstateNet:
    """Mini-ResNet: (B, AI_CHANNELS, 10, 10) afterstates and (B,) times left -> (B,) how the score will change later
    (for the mover). The time joins the flattened head at the hidden layer (AI_TIME_INPUTS more inputs).

    Every activation is LeakyReLU with slope ``leaky_slope`` below 0 (a new network: AI_LEAKY_SLOPE), so a unit never
    stops learning ("dying ReLU" once killed the 2-channel head). Slope 0 = plain ReLU: networks saved before the slope
    was kept run with it, as they were trained (``read_leaky_slope``); the weights themselves are the same.
    """

    def __init__(self, channels: int = C.AI_CHANNELS, filters: int = C.AI_FILTERS, blocks: int = C.AI_BLOCKS,
                 size: int = C.MAP_SIZE, leaky_slope: float = C.AI_LEAKY_SLOPE) -> None:
        self.leaky_slope: float = leaky_slope
        self.stem: nn.Conv2d = nn.Conv2d(channels, filters, 3, padding=1)
        self.blocks: list[ResBlock] = [ResBlock(filters, leaky_slope) for _ in range(blocks)]
        self.head: nn.Conv2d = nn.Conv2d(filters, 2, 1)
        self.hidden: nn.Linear = nn.Linear(2 * size * size + C.AI_TIME_INPUTS, 128)  # + the time left
        self.value: nn.Linear = nn.Linear(128, 1)
        # A new network predicts exactly 0 (the order is then the exact score order). Only the last layer: its
        # inputs are not zero, so it still learns from the first step.
        self.value.weight = Tensor.zeros(1, 128).contiguous().realize()
        assert self.value.bias is not None
        self.value.bias = Tensor.zeros(1).contiguous().realize()

    def __call__(self, x: Tensor, turns_left: Tensor) -> Tensor:
        x = self.stem(x).leaky_relu(self.leaky_slope)
        for block in self.blocks:
            x = block(x)
        x = self.head(x).leaky_relu(self.leaky_slope).flatten(1)
        x = x.cat(turns_left.reshape(-1, C.AI_TIME_INPUTS), dim=1)  # the time left joins the board features
        return self.value(self.hidden(x).leaky_relu(self.leaky_slope)).flatten()


# ---------------------------------------------------------------------- the strategy
class AIFindActionStrategy(FindActionStrategy):
    """The base strategy's actions, best first by the afterstate value (see the module docstring).

    ``weights``: a ``.safetensors`` file to load (a missing file raises ``FileNotFoundError``); None = a new network
    (built from ``seed``, so it is the same every time). The network is built on first use.
    ``max_returned_commands``: how many actions ``find_all_possible_actions`` returns (None = all).
    ``top_k`` / ``temperature``: Proportional Top-K Sampling (``choose``); ``top_k=1`` = always the best action.
    ``rng``: draws the sampled action (None = ``random.Random(seed)``).
    The ranking is cached for the last state asked about (one GSM, one ``version``); the draw is not.
    A WORKING strategy can be sent to the bot's worker processes (they load ``weights`` again); a LEARNING one cannot.
    """

    def __init__(
        self, mode: AIMode | str = AIMode.WORKING, weights: Path | str | None = None,
        base: FindActionStrategy | None = None, seed: int = 0, gamma: float = C.AI_GAMMA,
        learning_rate: float = C.AI_LEARNING_RATE, memory_size: int = C.AI_MEMORY_SIZE,
        max_returned_commands: int | None = C.AI_MAX_RETURNED_COMMANDS,
        top_k: int = C.AI_TOP_K, temperature: float = 1.0, rng: random.Random | None = None,
    ) -> None:
        if max_returned_commands is not None and max_returned_commands < 1:
            raise ValueError(f"max_returned_commands must be at least 1 or None, got {max_returned_commands}")
        if top_k < 1:
            raise ValueError(f"top_k must be at least 1, got {top_k}")
        self.max_returned_commands: int | None = max_returned_commands
        self.top_k: int = top_k
        self.temperature: float = temperature
        self.choice_rng: random.Random = rng or random.Random(seed)  # Top-K draws (``_rng`` samples replay batches)
        self.mode: AIMode = AIMode(mode)
        self.weights: Path | None = Path(weights) if weights is not None else None
        if self.weights is not None and not self.weights.is_file():
            raise FileNotFoundError(f"AI weights file not found: {self.weights}")
        self.base: FindActionStrategy = base or AllFindActionStrategy()
        self.seed: int = seed
        self.gamma: float = gamma
        self.learning_rate: float = learning_rate
        self.memory: deque[Transition] = deque(maxlen=memory_size)
        self._rng: random.Random = random.Random(seed)
        self._net: AfterstateNet | None = None
        self._optimizer: nn.optim.Optimizer | None = None
        # compiled (TinyJit) network calls, one per batch size: ~2x faster than plain calls
        self._forward: dict[int, Callable[[Tensor], Tensor]] = {}
        self._train: dict[int, Callable[[Tensor, Tensor], Tensor]] = {}
        self._terrain: tuple[object, np.ndarray] | None = None  # (board, its two terrain planes)
        self._cache: tuple[weakref.ref[GameStateMachine], int, tuple[Ranked, ...]] | None = None

    # ------------------------------------------------------------------ FindActionStrategy
    def find_all_possible_actions(self, gsm: GameStateMachine) -> list[Command]:
        """The action drawn by ``choose`` first, then the others best first; at most ``max_returned_commands``."""
        ranked: list[Ranked] = self.rank(gsm)
        # if self.top_k > 1 and len(ranked) > 1:
        #     chosen: Ranked = self.choose(ranked)
        #     ranked.remove(chosen)  # by identity (Ranked has eq=False)
        #     ranked.insert(0, chosen)
        return [r.action for r in ranked[:self.max_returned_commands]]

    def choose(self, ranked: Sequence[Ranked], temperature: float | None = 0) -> Ranked:
        if temperature is None:
            raise ValueError("temperature cannot be None")
        best: Ranked = ranked[0]
        if self.choice_rng.random() <= temperature:
            # Higher temperature, higher random move possibility
            best = self.choice_rng.choice(ranked)
        return best
        # """Proportional Top-K Sampling from ``ranked`` (best first, as ``rank`` returns it).
        #
        # 1. keep the best ``top_k``; 2. softmax(value / ``temperature``) of them; 3. one weighted random draw.
        # ``temperature``: None = ``self.temperature`` (training passes its annealed one; <= 0 = the best).
        # """
        # top: Sequence[Ranked] = ranked[:self.top_k]
        # if len(top) == 1:
        #     return top[0]
        # weights: list[float] = top_k_probabilities([r.value for r in top],
        #                                            self.temperature if temperature is None else temperature)
        # return self.choice_rng.choices(top, weights=weights)[0]

    def __getstate__(self) -> dict[str, Any]:
        """Settings and the weights path only; a worker process builds or loads the network again."""
        if self.mode is AIMode.LEARNING:
            raise TypeError("A LEARNING AIFindActionStrategy cannot be sent to worker processes (save it, then use "
                            "a WORKING one with the saved weights)")
        state: dict[str, Any] = self.__dict__.copy()
        state.update(_net=None, _optimizer=None, _forward={}, _train={}, _terrain=None, _cache=None,
                     memory=deque(maxlen=self.memory.maxlen))
        return state

    # ------------------------------------------------------------------ ranking
    def rank(self, gsm: GameStateMachine) -> list[Ranked]:
        """Every action of the base strategy with its afterstate and value, best first (ties keep the base order).

        Empty when the game is over. Values are for ``me`` = the player to move now, read before any action is
        tried (between ``submit`` and ``rollback`` ``gsm.active_player`` is already the next player to move).
        """
        if gsm.phase is not Phase.AWAITING_COMMAND or gsm.active_unit is None:
            return []
        cache = self._cache
        if cache is not None and cache[0]() is gsm and cache[1] == gsm.version:
            return list(cache[2])
        me: int = gsm.active_player
        start: GameView = gsm.view()
        self._check_board(start)
        other: int = opponent(me)
        actions: list[Command] = self.base.find_all_possible_actions(gsm)
        states: np.ndarray = np.zeros((len(actions), C.AI_CHANNELS, C.MAP_SIZE, C.MAP_SIZE), np.float32)
        times: np.ndarray = np.zeros(len(actions), np.float32)
        scores: list[int] = []
        exact: list[float | None] = []  # +inf / -inf for a finished game, else None
        for index, action in enumerate(actions):
            log_size: int = len(gsm.command_log)
            result: CommandResult = gsm.submit(action)
            if not result.ok:  # cannot happen: the base lists only what submit accepts
                if len(gsm.command_log) > log_size:  # a wrapper rejected part-way is logged: undo it too
                    gsm.rollback()
                raise RuntimeError(f"Possible action {action!r} was rejected: {result.error}")
            try:
                view: GameView = gsm.view()
                self._encode(view, me, states[index])
                times[index] = time_left(view)
                scores.append(gsm.score(me) - gsm.score(other))  # = score_difference(gsm, me)
                exact.append(None if view.phase is not Phase.GAME_OVER or view.winner is None
                             else float("inf") if view.winner == me else float("-inf"))
            finally:
                gsm.rollback()
        predicted: np.ndarray = self.predict(states, times)
        #formatted = [(s, round(float(p), 4)) for s, p in zip(scores, predicted)]
        # log.info("rank -> (score, predicted) = " + str(formatted))
        values: list[float] = [
            e if e is not None else scale_score_for_ai(s) + float(p) for e, s, p in zip(exact, scores, predicted) # WHy this is  scale_score_for_ai(s) + float(p) ?
        ]
        order: list[int] = sorted(range(len(actions)), key=lambda i: -values[i])  # stable: ties keep the base order
        ranked: tuple[Ranked, ...] = tuple(Ranked(actions[i], values[i], scores[i], states[i], float(times[i]))
                                           for i in order)
        self._cache = (weakref.ref(gsm), gsm.version, ranked)
        return list(ranked)

    def state_to_tensor(self, gsm: GameStateMachine, me: int) -> np.ndarray:
        """The board now as the network sees it, for player ``me``: (AI_CHANNELS, 10, 10), float32. Its time input:
        ``time_left(gsm.view())``."""
        view: GameView = gsm.view()
        self._check_board(view)
        out: np.ndarray = np.zeros((C.AI_CHANNELS, C.MAP_SIZE, C.MAP_SIZE), np.float32)
        self._encode(view, me, out)
        return out

    _state_to_tensor = state_to_tensor  # the name used in the request (12_AIBoot.md)

    @_on_tinygrad_thread
    def predict(self, states: np.ndarray, times: np.ndarray) -> np.ndarray:
        """The network's part of the value for each afterstate (its planes and its time left; no training). The batch
        is padded to 16, 32, 64... so only a few shapes are ever compiled."""
        count: int = len(states)
        if count != len(times):
            raise ValueError(f"{count} afterstates but {len(times)} times")
        if count == 0:
            return np.zeros(0, np.float32)
        size: int = max(C.AI_MIN_BATCH, 1 << (count - 1).bit_length())
        padded: np.ndarray = np.zeros((size, *states.shape[1:]), np.float32)
        padded[:count] = states
        padded_times: np.ndarray = np.zeros(size, np.float32)
        padded_times[:count] = times
        forward: Callable[[Tensor, Tensor], Tensor] | None = self._forward.get(size)
        if forward is None:
            net: AfterstateNet = self._model()
            forward = self._forward[size] = TinyJit(lambda x, t: net(x, t).realize())
        return forward(Tensor(padded), Tensor(padded_times)).numpy()[:count]

    @staticmethod
    def _check_board(view: GameView) -> None:
        if (view.board.width, view.board.height) != (C.MAP_SIZE, C.MAP_SIZE):
            raise ValueError(f"The AI strategy supports only {C.MAP_SIZE}x{C.MAP_SIZE} boards, "
                             f"got {view.board.width}x{view.board.height}")

    def _encode(self, view: GameView, me: int, out: np.ndarray) -> None:
        """Write the planes into ``out`` (zeros). Terrain never changes in a game: built once per board."""
        if self._terrain is None or self._terrain[0] is not view.board:
            terrain: np.ndarray = np.zeros((2, C.MAP_SIZE, C.MAP_SIZE), np.float32)
            for pos in view.board.positions():
                tile = view.board.tile(pos)
                terrain[0, pos.y, pos.x] = tile.elevation / C.MAX_ELEVATION
                terrain[1, pos.y, pos.x] = 1.0 if tile.terrain.value in C.DIFFICULT_TERRAINS else 0.0
            self._terrain = (view.board, terrain)
        out[CH_ELEVATION:CH_DIFFICULT + 1] = self._terrain[1]
        for unit in view.units:
            side: int = 0 if unit.owner == me else C.CH_ENEMY_OFFSET  # my planes, or the enemy's (+ offset)
            x, y = unit.position.x, unit.position.y
            # Unit identity: one plane per unit type (a Boss by its flag, the others by their units.json key).
            identity: int | None = CH_MY_BOSS if unit.stats.is_boss else C.AI_UNIT_CHANNELS.get(unit.stats.key)
            if identity is not None:
                out[identity + side, y, x] = 1.0
            out[CH_MY_HP + side, y, x] = unit.hp / unit.stats.hp
            out[CH_MY_ENERGY + side, y, x] = unit.energy / unit.stats.max_en
            # Venom: rounds left of every stack on the unit (one per attacker), 1.0 = one fresh stack.
            venom: int = sum(e.remaining_turns for e in unit.effects if e.kind is EffectKind.VENOM)
            if venom:
                out[CH_MY_VENOM + side, y, x] = venom / C.VENOM_DURATION

    @_on_tinygrad_thread
    def _model(self) -> AfterstateNet:
        if self._net is None:
            Tensor.manual_seed(self.seed)
            net: AfterstateNet = AfterstateNet(
                leaky_slope=read_leaky_slope(self.weights) if self.weights is not None else C.AI_LEAKY_SLOPE)
            if self.weights is not None:
                load_state_dict(net, read_weights(self.weights), verbose=False)
                log.info("AI weights read from %s", self.weights.resolve())
            self._net = net
        return self._net

    # ------------------------------------------------------------------ learning
    def remember(self, state: np.ndarray, time: float, reward: float, next_state: np.ndarray, next_time: float,
                 done: bool) -> None:
        """Store one transition of a player: afterstate (planes, time left) -> (reward) -> that player's best next
        afterstate (planes, time left)."""
        self._require_learning()
        self.memory.append(Transition(state.astype(np.float16), float(time), float(reward),
                                      next_state.astype(np.float16), float(next_time), bool(done)))

    @_on_tinygrad_thread
    def train_step(self, batch_size: int = C.AI_BATCH_SIZE) -> float | None:
        """One Adam step on a random batch from memory; the loss (MSE), or None while the memory is too small."""
        self._require_learning()
        if len(self.memory) < batch_size:
            return None
        batch: list[Transition] = self._rng.sample(self.memory, batch_size)
        states: np.ndarray = np.stack([t.state for t in batch]).astype(np.float32)
        times: np.ndarray = np.array([t.time for t in batch], np.float32)
        targets: np.ndarray = self.targets(batch)
        step: Callable[[Tensor, Tensor, Tensor], Tensor] | None = self._train.get(batch_size)
        if step is None:
            step = self._train[batch_size] = TinyJit(self._step)
        loss: float = step(Tensor(states), Tensor(times), Tensor(targets)).item()
        self._cache = None  # the network changed
        return loss

    def _step(self, states: Tensor, times: Tensor, targets: Tensor) -> Tensor:
        """One Adam step (MSE of net(states, times) against targets); compiled by ``TinyJit`` in ``train_step``."""
        net: AfterstateNet = self._model()
        if self._optimizer is None:
            self._optimizer = nn.optim.Adam(get_parameters(net), lr=self.learning_rate)
        with Tensor.train():
            self._optimizer.zero_grad()
            loss: Tensor = ((net(states, times) - targets) ** 2).mean().backward()
            return loss.realize(*self._optimizer.schedule_step()) #FIXME is this one step enough to train? Where is bigger loop?

    def targets(self, batch: list[Transition]) -> np.ndarray:
        """reward + gamma * net(next_state); just the reward when the game ended (``done``)."""
        rewards: np.ndarray = np.array([t.reward for t in batch], np.float32)
        done: np.ndarray = np.array([t.done for t in batch], np.float32)
        following: np.ndarray = self.predict(np.stack([t.next_state for t in batch]).astype(np.float32),
                                             np.array([t.next_time for t in batch], np.float32))
        return (rewards + self.gamma * following * (1.0 - done)).astype(np.float32)

    @_on_tinygrad_thread
    def save(self, path: Path | str) -> Path:
        """Write the network's weights (``.safetensors``, with its LeakyReLU slope); a later WORKING strategy can load
        them."""
        target: Path = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        net: AfterstateNet = self._model()
        write_weights(target, get_state_dict(net), {_LEAKY_SLOPE_KEY: repr(net.leaky_slope)})
        return target

    def _require_learning(self) -> None:
        if self.mode is not AIMode.LEARNING:
            raise RuntimeError("Only a LEARNING AIFindActionStrategy remembers and trains")
