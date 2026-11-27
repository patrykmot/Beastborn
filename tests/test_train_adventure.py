# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""The adventure bot's training (tools/train_ai_bot.py --adventure): the hand-made maps of maps.json, its own files."""
import functools

import pytest

from beastborn import constant as C
from beastborn.game import load_maps
from beastborn.game.bgn import read_bgn, replay

pytest.importorskip("tinygrad")


def test_adventure_weights_have_their_own_files():
    assert C.AI_ADVENTURE_WEIGHTS_FILE.name == "ai_bot.adventure.safetensors"
    assert C.AI_ADVENTURE_WEIGHTS_FILE.parent == C.AI_WEIGHTS_FILE.parent


def test_training_rolls_the_hand_made_maps(tmp_path):
    from tools.train_ai_bot import train

    maps = load_maps()
    out, bgn, log_file = tmp_path / "ai_bot.adventure.safetensors", tmp_path / "train.bgn", tmp_path / "train.log"
    summary = train(games=8, epochs=1, max_game_turns=4, out=out, log_file=log_file, seed=3, bgn_file=bgn,
                    challenger_weights=None, maps=maps)
    assert summary.games == 8
    records = read_bgn(bgn)
    keys = [r.map_key for r in records]
    assert all(r.seed is None for r in records) and set(keys) <= {m.key for m in maps}
    if len(maps) > 1:
        assert len(set(keys)) > 1  # rolled, not always the same map
    for record in records:
        assert len(replay(record).command_log) == len(record.entries)
    assert out.is_file() and out.with_name("ai_bot.adventure.opponent.safetensors").is_file()
    assert f"Maps: {len(maps)} hand-made" in log_file.read_text(encoding="utf-8")
    again = train(games=8, epochs=1, max_game_turns=4, out=out, log_file=None, seed=3, bgn_file=bgn,
                  challenger_weights=None, maps=maps)
    assert again.games == 8 and [r.map_key for r in read_bgn(bgn)] == keys  # the same seed rolls the same maps


def short_games(monkeypatch, turns):
    """``main`` trains on games with a turn limit of ``turns`` (MAX_GAME_TURNS is long for a test)."""
    from tools import train_ai_bot

    monkeypatch.setattr(train_ai_bot, "train", functools.partial(train_ai_bot.train, max_game_turns=turns))


def test_adventure_argument_picks_the_maps_and_the_weights(tmp_path, monkeypatch):
    from tools.train_ai_bot import main

    monkeypatch.chdir(tmp_path)
    short_games(monkeypatch, 4)
    out = tmp_path / "ai_bot.adventure.safetensors"
    main(["--adventure", "--games", "2", "--epochs", "1", "--challenger", "", "--out", str(out)])
    for name in ("train_ai_bot.log", "train_ai_bot.csv", "train_ai_bot.bgn"):  # the same files as the classic bot
        assert (tmp_path / name).is_file(), name
    assert all(r.map_key is not None for r in read_bgn(tmp_path / "train_ai_bot.bgn"))
    assert out.with_name("ai_bot.adventure.opponent.safetensors").is_file()


def test_the_monitor_benchmarks_the_weights_the_run_trains(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from tools.train_ai_bot import main
    from tools.train_monitor import training_weights

    monkeypatch.chdir(tmp_path)
    short_games(monkeypatch, 2)
    out = tmp_path / "ai_bot.adventure.safetensors"
    main(["--adventure", "--games", "1", "--epochs", "1", "--challenger", "", "--out", str(out)])
    assert training_weights(tmp_path / "train_ai_bot.csv") == out.resolve()


def test_there_is_no_max_turns_argument_any_more(capsys):
    """The game itself ends a game against the bot at MAX_GAME_TURNS: training has no limit of its own."""
    from tools.train_ai_bot import main

    with pytest.raises(SystemExit):
        main(["--max-turns", "4"])
    assert "--max-turns" in capsys.readouterr().err


def test_a_broken_maps_file_stops_before_training(tmp_path, monkeypatch, capsys):
    from tools.train_ai_bot import main

    monkeypatch.chdir(tmp_path)
    (tmp_path / "maps.json").write_text('{"maps": []}', encoding="utf-8")
    with pytest.raises(SystemExit):
        main(["--adventure", "--maps", str(tmp_path / "maps.json"), "--out", str(tmp_path / "ai.safetensors")])
    assert "at least one map" in capsys.readouterr().err
    assert not (tmp_path / "ai.safetensors").exists()
