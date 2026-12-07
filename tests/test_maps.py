# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Hand-made maps (beastborn/data/maps.json): loading, validation, playing one, choosing one in the web API."""
import copy
import json
import random

import pytest

from beastborn import constant as C
from beastborn.control.bot import BotPlayerController
from beastborn.control.find_action_strategy import RandomAllFindActionStrategy
from beastborn.domain import Position, TerrainType
from beastborn.game import MapError, load_maps, map_game
from beastborn.game.maps import parse_maps
from beastborn.i18n import load_labels
from beastborn.ui.interaction import Interaction
from beastborn.ui.web.app import bot_weights, create_app, default_bot
from beastborn.ui.web.sessions import SessionStore

FLAT = ["." * 10] * 10
ZERO = ["0" * 10] * 10
STARTS = ["1" + "." * 9] + ["." * 10] * 8 + ["." * 9 + "2"]


def a_map(**changes):
    entry = {"key": "test", "name": "map.test.name", "description": "map.test.description",
             "terrain": list(FLAT), "elevation": list(ZERO), "start": list(STARTS)}
    entry.update(changes)
    return entry


def with_row(grid, y, row):
    rows = list(grid)
    rows[y] = row
    return rows


# ------------------------------------------------------------------ the shipped maps file
def test_shipped_maps_load_and_the_order_is_kept():
    """Whatever maps maps.json ships (no fixed list: maps come and go), in the file's order, each key once."""
    maps = load_maps()
    in_file = [entry["key"] for entry in json.loads(C.DEFAULT_MAPS_FILE.read_text(encoding="utf-8"))["maps"]]
    assert maps and [m.key for m in maps] == in_file and len(set(in_file)) == len(in_file)
    for m in maps:
        assert (m.board.width, m.board.height) == (C.MAP_SIZE, C.MAP_SIZE)
        assert len(m.starts) == C.NUM_PLAYERS


@pytest.mark.parametrize("language", C.LANGUAGES)
def test_every_map_name_and_description_is_translated(language):
    labels = load_labels(language)
    for m in load_maps():
        assert m.name in labels and m.description in labels, m.key


@pytest.mark.parametrize("game_map", load_maps(), ids=lambda m: m.key)
def test_a_game_starts_on_every_map(game_map):
    view = map_game(game_map).view()
    assert view.seed is None and view.map_name == game_map.name
    assert str(view.board) == str(game_map.board)
    assert len(view.units) == C.NUM_PLAYERS * (1 + C.UNITS_PER_PLAYER)
    for player, start in enumerate(game_map.starts):
        boss = next(u for u in view.units_of(player) if u.is_boss)
        assert boss.position == start
    assert Interaction(map_game(game_map)).log[0].render("en").startswith("Map: ")


def test_maps_are_fair_both_sides_mirror_each_other():
    for m in load_maps():
        last = C.MAP_SIZE - 1
        for pos in m.board.positions():
            assert m.board.tile(pos) == m.board.tile(Position(last - pos.x, last - pos.y)), (m.key, pos)


def test_king_of_the_hill_is_a_hill_ringed_by_mud():
    board = next(m for m in load_maps() if m.key == "king_of_the_hill").board
    hill = {p for p in board.positions() if board.tile(p).elevation > 0}
    assert max(board.tile(p).elevation for p in hill) == C.MAX_ELEVATION
    for p in hill:
        for n in board.neighbours(p):
            assert n in hill or board.tile(n).terrain is TerrainType.MUD, n


# ------------------------------------------------------------------ validation
@pytest.mark.parametrize("entry, message", [
    (a_map(terrain=FLAT[:9]), "'terrain' has 9 rows"),
    (a_map(elevation=with_row(ZERO, 2, "0" * 11)), "'elevation' row 3 has 11 characters"),
    (a_map(terrain=with_row(FLAT, 4, "....x....."), start=STARTS), "terrain row 5, column 5: 'x'"),
    (a_map(elevation=with_row(ZERO, 0, "0003000000")), "elevation row 1, column 4: '3'"),
    (a_map(terrain=with_row(FLAT, 5, ".....m...."), elevation=with_row(ZERO, 5, "0000010000")), "mud is never high"),
    (a_map(elevation=with_row(with_row(ZERO, 5, "0000020000"), 4, "0000010000")), "differs by more than 1"),
    (a_map(start=["." * 10] * 9 + ["." * 9 + "2"]), "no tile for player 1"),
    (a_map(start=["11" + "." * 8] + STARTS[1:]), "player 1 is marked more than once"),
    (a_map(start=with_row(STARTS, 3, "...3......")), "'3' is not"),
    (a_map(key="Bad Key"), "'key' must be"),
    (a_map(name=""), "'name' must be"),
    (a_map(terrain="..........\n" * 10), "'terrain' must be a list"),
])
def test_a_wrong_map_is_reported_with_its_place(entry, message):
    with pytest.raises(MapError, match="map 1") as error:
        parse_maps({"maps": [entry]})
    assert message in str(error.value)


@pytest.mark.parametrize("data, message", [
    ([], "expected"),
    ({"maps": []}, "at least one map"),
    ({"maps": [a_map(), a_map()]}, "'test' is used twice"),
])
def test_a_wrong_maps_file_is_reported(data, message):
    with pytest.raises(MapError, match=message):
        parse_maps(data)


def test_a_file_that_is_not_json_is_reported(tmp_path):
    path = tmp_path / "maps.json"
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(MapError, match="cannot read"):
        load_maps(path)
    with pytest.raises(MapError, match="cannot read"):
        load_maps(tmp_path / "missing.json")


def test_a_valid_map_file_loads(tmp_path):
    path = tmp_path / "maps.json"
    entry = a_map(terrain=with_row(FLAT, 5, "....mm...."), elevation=with_row(ZERO, 2, "0001210000"))
    entry["elevation"] = with_row(entry["elevation"], 1, "0000100000")
    entry["elevation"] = with_row(entry["elevation"], 3, "0000100000")
    path.write_text(json.dumps({"_comment": "hand-made", "maps": [entry]}), encoding="utf-8")
    (game_map,) = load_maps(path)
    assert game_map.key == "test" and game_map.starts == (Position(0, 0), Position(9, 9))
    assert game_map.board.tile(Position(4, 2)).elevation == 2
    assert game_map.board.tile(Position(5, 5)).terrain is TerrainType.MUD


# ------------------------------------------------------------------ web API
def quick_bot(rng, weights=None):  # depth 1 and the random strategy (as in test_web_api.py)
    return BotPlayerController(depth=1, rng=rng, find_action_strategy=RandomAllFindActionStrategy(rng))


@pytest.fixture
def client():
    return create_app(SessionStore(), bot_factory=quick_bot).test_client()


def test_maps_endpoint_lists_the_maps_in_order(client):
    body = client.get("/api/maps").json
    assert [m["key"] for m in body["maps"]] == [m.key for m in load_maps()]
    first, expected = body["maps"][0], load_maps()[0]  # the first map of maps.json, whichever it is
    assert first["name"] == {"key": expected.name, "params": {}}
    assert first["board"]["width"] == C.MAP_SIZE and len(first["board"]["tiles"]) == C.MAP_SIZE
    assert first["starts"] == [{"player": player, "x": start.x, "y": start.y}
                               for player, start in enumerate(expected.starts)]


def test_new_game_on_a_map(client):
    response = client.post("/api/games", json={"map": "king_of_the_hill", "bots": [1]})
    assert response.status_code == 201
    state = response.json
    assert state["seed"] is None and state["map"] == {"key": "map.king_of_the_hill.name", "params": {}}
    assert state["board"]["tiles"][4][4] == {"terrain": "grass", "elevation": 2}
    random_game = client.post("/api/games", json={"seed": 5}).json
    assert random_game["map"] is None and random_game["seed"] == 5


@pytest.mark.parametrize("body", [{"map": "atlantis"}, {"map": "great_mire", "seed": 3}, {"map": ""}])
def test_invalid_map_choice(client, body):
    assert client.post("/api/games", json=body).status_code == 422


def test_broken_maps_file_is_reported_but_random_maps_still_work(tmp_path):
    path = tmp_path / "maps.json"
    broken = copy.deepcopy(a_map(terrain=FLAT[:3]))
    path.write_text(json.dumps({"maps": [broken]}), encoding="utf-8")
    client = create_app(SessionStore(), bot_factory=quick_bot, maps_file=path).test_client()
    response = client.get("/api/maps")
    assert response.status_code == 500 and "'terrain' has 3 rows" in response.json["detail"]
    assert client.post("/api/games", json={"map": "test"}).status_code == 500
    assert client.post("/api/games", json={"seed": 1}).status_code == 201

# ---------------------------------------------------------------- which AI Kali plays with
def test_kali_plays_the_adventure_ai_on_a_hand_made_map_and_the_general_ai_on_a_random_map():
    used = []

    def recording_bot(rng, weights):
        used.append(weights)
        return quick_bot(rng, weights)

    client = create_app(SessionStore(), bot_factory=recording_bot).test_client()
    assert client.post("/api/games", json={"map": "king_of_the_hill", "bots": [1]}).status_code == 201
    assert client.post("/api/games", json={"seed": 7, "bots": [1]}).status_code == 201
    assert used == [C.AI_ADVENTURE_WEIGHTS_FILE, C.AI_WEIGHTS_FILE]
    assert C.AI_ADVENTURE_WEIGHTS_FILE.name == "ai_bot.adventure.safetensors"
    assert C.AI_WEIGHTS_FILE.name == "ai_bot.safetensors"


def test_the_default_bot_loads_the_weights_it_is_given():
    bot = default_bot(random.Random(1), C.AI_ADVENTURE_WEIGHTS_FILE)
    assert bot.find_action_strategy.weights == C.AI_ADVENTURE_WEIGHTS_FILE


def test_missing_adventure_ai_falls_back_to_the_general_one(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "AI_ADVENTURE_WEIGHTS_FILE", tmp_path / "missing.safetensors")
    assert bot_weights(hand_made_map=True) == C.AI_WEIGHTS_FILE
