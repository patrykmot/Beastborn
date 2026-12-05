# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Hall of Fame: the file (beastborn/ui/web/hall_of_fame.py) and its two web routes."""
import json
from dataclasses import replace
from datetime import datetime

import pytest

from beastborn import constant as C
from beastborn.control import BotPlayerController, RandomAllFindActionStrategy
from beastborn.domain import Board
from beastborn.game import custom_game
from beastborn.ui.web.app import create_app
from beastborn.ui.web.hall_of_fame import HallOfFame, default_hof_file
from beastborn.ui.web.sessions import SessionStore
from tests.conftest import KING, SOLDIER

pytestmark = pytest.mark.usefixtures("scenario_rules")  # tests/conftest.py

KING_OF_THE_HILL = "king_of_the_hill"


@pytest.fixture
def hof_file(tmp_path):
    return tmp_path / "hof" / "hof.json"


@pytest.fixture
def store():
    return SessionStore(max_sessions=5)


@pytest.fixture
def client(store, hof_file):
    def quick_bot(rng, weights=None):
        return BotPlayerController(depth=1, rng=rng, find_action_strategy=RandomAllFindActionStrategy(rng))

    return create_app(store, bot_factory=quick_bot, hof_file=hof_file).test_client()


def winnable_game(store, bot=True, on_map=True):
    """Player 1's soldier kills the bot's weak King with one click on (2, 1): Player 1 wins."""
    board = Board.from_strings([".....", ".....", "....."])
    gsm = custom_game(board, [(0, SOLDIER, (1, 1)), (0, KING, (0, 0)), (1, replace(KING, hp=3), (2, 1)),
                              (1, SOLDIER, (4, 2))])
    if on_map:  # as if it were played on a hand-made map (custom_game has none)
        gsm._state.map_name = f"map.{KING_OF_THE_HILL}.name"
        gsm._state.map_key = KING_OF_THE_HILL
    controllers = {1: BotPlayerController(depth=1)} if bot else {}
    return store.create(gsm, controllers).id


def win(client, game_id):
    state = client.post(f"/api/games/{game_id}/intents", json={"type": "click", "x": 2, "y": 1}).json
    assert state["phase"] == "game_over" and state["winner"] == 0
    return state


# ---------------------------------------------------------------- the file
def test_missing_file_is_created_with_the_default_record(hof_file):
    HallOfFame(hof_file).ensure()
    data = json.loads(hof_file.read_text(encoding="utf-8"))
    assert data == {"entries": [dict(C.HOF_DEFAULT_ENTRY)]}
    assert data["entries"][0]["name"] == "Capitan Pump" and data["entries"][0]["map"] == "Król wzgórza"


def test_existing_file_is_kept(hof_file):
    hof_file.parent.mkdir(parents=True)
    hof_file.write_text(json.dumps({"entries": [{"name": "Ala", "points": 50, "date": "2026-01-01 10:00",
                                                 "map": "X"}]}), encoding="utf-8")
    hof = HallOfFame(hof_file)
    hof.ensure()
    assert [e.name for e in hof.entries()] == ["Ala"]


def test_entries_best_first_and_place_of_a_new_one(hof_file):
    hof = HallOfFame(hof_file, clock=lambda: datetime(2026, 12, 5, 18, 30))
    hof.ensure()
    hof.add("Ola", 40, "Map", None)
    entry, place = hof.add("Jaś", 25, "Mapa", KING_OF_THE_HILL)
    assert [e.points for e in hof.entries()] == [40, 25, 1]
    assert place == 1 and entry.date == "2026-12-05 18:30" and entry.map_key == KING_OF_THE_HILL


def test_broken_file_is_moved_aside(hof_file):
    hof_file.parent.mkdir(parents=True)
    hof_file.write_text("{ not json", encoding="utf-8")
    hof = HallOfFame(hof_file)
    assert hof.entries() == []
    assert hof_file.with_name("hof.json.broken").exists()
    hof.add("Ola", 3, "Map", None)
    assert [e.name for e in hof.entries()] == ["Ola"]


def test_default_location_is_outside_the_code(monkeypatch, tmp_path):
    monkeypatch.delenv(C.ENV_HOF_FILE, raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert default_hof_file() == tmp_path / ".beastborn" / "hof.json"
    monkeypatch.setenv(C.ENV_HOF_FILE, str(tmp_path / "elsewhere.json"))
    assert default_hof_file() == tmp_path / "elsewhere.json"


# ---------------------------------------------------------------- web
def test_server_start_creates_the_file(client, hof_file):
    assert hof_file.exists()
    entries = client.get("/api/hall-of-fame").json["entries"]
    assert [e["name"] for e in entries] == ["Capitan Pump"]


def test_winner_against_the_bot_on_a_map_is_saved(client, store, hof_file):
    gid = winnable_game(store)
    win(client, gid)
    session = store.get(gid)
    points = session.interaction.gsm.score(0)
    response = client.post(f"/api/games/{gid}/hall-of-fame", json={"name": "  Kuba  ", "language": "pl"})
    assert response.status_code == 201, response.text
    body = response.json
    assert body["entry"]["name"] == "Kuba" and body["entry"]["points"] == points > 1
    assert body["entry"]["map"] == "Król Wzgórza" and body["entry"]["map_key"] == KING_OF_THE_HILL
    assert body["place"] == 0 and [e["name"] for e in body["entries"]] == ["Kuba", "Capitan Pump"]
    assert [e["name"] for e in json.loads(hof_file.read_text(encoding="utf-8"))["entries"]] == ["Kuba", "Capitan Pump"]
    # once per game
    again = client.post(f"/api/games/{gid}/hall-of-fame", json={"name": "Kuba"})
    assert again.status_code == 409


@pytest.mark.parametrize("bot, on_map", [(False, True), (True, False)])
def test_only_a_win_against_the_bot_on_a_map(client, store, bot, on_map):
    gid = winnable_game(store, bot=bot, on_map=on_map)
    win(client, gid)
    assert client.post(f"/api/games/{gid}/hall-of-fame", json={"name": "Kuba"}).status_code == 409


def test_not_before_the_game_is_won(client, store):
    gid = winnable_game(store)
    assert client.post(f"/api/games/{gid}/hall-of-fame", json={"name": "Kuba"}).status_code == 409


@pytest.mark.parametrize("name", ["", "   ", "x" * (C.HOF_NAME_MAX_LENGTH + 1)])
def test_name_is_checked(client, store, name):
    gid = winnable_game(store)
    win(client, gid)
    assert client.post(f"/api/games/{gid}/hall-of-fame", json={"name": name}).status_code == 422


def test_unknown_game(client):
    assert client.post("/api/games/nope/hall-of-fame", json={"name": "Kuba"}).status_code == 404
