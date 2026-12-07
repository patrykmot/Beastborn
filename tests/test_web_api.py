# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Web API tests (Flask test client - no browser needed)."""
import logging
import re
from dataclasses import replace
from pathlib import Path

import pytest

from beastborn import constant as C
from beastborn.constant import STATIC_DIR, UNITS_PER_PLAYER
from beastborn.domain import Board
from beastborn.game import custom_game
from beastborn.control import BotPlayerController, RandomAllFindActionStrategy
from beastborn.ui.web.app import create_app
from beastborn.ui.web.sessions import SessionStore
from tests.conftest import KING, SOLDIER, en

pytestmark = pytest.mark.usefixtures("scenario_rules")  # tests/conftest.py


@pytest.fixture
def store():
    return SessionStore(max_sessions=5)


@pytest.fixture
def client(store):
    def quick_bot(rng, weights=None):  # depth 1 and the random strategy: the AI reads only 10x10 boards
        return BotPlayerController(depth=1, rng=rng, find_action_strategy=RandomAllFindActionStrategy(rng))

    return create_app(store, bot_factory=quick_bot).test_client()


def new(client, **body):
    response = client.post("/api/games", json={"seed": 42, **body})
    assert response.status_code == 201, response.text
    return response.json


def intent(client, game_id, **body):
    response = client.post(f"/api/games/{game_id}/intents", json=body)
    assert response.status_code == 200, response.text
    return response.json


def active_unit(state):
    return next(u for u in state["units"] if u["id"] == state["active_unit"])


# ---------------------------------------------------------------- games
def test_create_game_state_shape(client):
    state = new(client)
    assert re.fullmatch(r"[0-9a-f]{32}", state["game_id"])
    assert state["phase"] == "awaiting_command"
    assert state["active_player"] == 0 and state["round"] == 1 and state["seed"] == 42
    assert state["board"]["width"] == C.MAP_SIZE and len(state["board"]["tiles"]) == C.MAP_SIZE
    assert state["board"]["tiles"][0][0] == {"terrain": "grass", "elevation": 0}
    assert len(state["units"]) == 2 * (1 + UNITS_PER_PLAYER)
    assert {"id", "owner", "type", "x", "y", "hp", "max_hp", "energy", "current_def", "effects"} <= set(state["units"][0])
    unit = active_unit(state)  # the game picks the unit; at the start it can only move
    start = min(unit["max_en"], C.STARTING_ENERGY)
    assert unit["owner"] == 0 and unit["energy"] == min(unit["max_en"], start + unit["reg_en"])
    assert state["reachable"] and state["targets"] == []
    assert state["message"] == {"text": None, "error": False}


def test_every_game_is_two_players_on_10x10(client):
    state = new(client)
    assert (state["board"]["width"], state["board"]["height"]) == (10, 10)
    assert [p["name"] for p in state["players"]] == ["Player 1", "Player 2"]


def test_many_games_at_once(client):
    a, b = new(client, seed=1), new(client, seed=2)
    assert a["game_id"] != b["game_id"]
    assert a["board"] != b["board"]
    intent(client, a["game_id"], type="end_turn")
    assert client.get(f"/api/games/{a['game_id']}").json["active_player"] == 1
    assert client.get(f"/api/games/{b['game_id']}").json["active_player"] == 0


def test_same_seed_same_board(client):
    assert new(client, seed=5)["board"] == new(client, seed=5)["board"]


def test_random_seed_when_missing(client):
    state = client.post("/api/games", json={}).json
    assert isinstance(state["seed"], int)


@pytest.mark.parametrize(
    "body",
    # player count and map size are fixed: asking for them at all is an error, not silently ignored
    [{"players": 2}, {"players": 4}, {"size": 10}, {"size": 16}, {"seed": -1}, {"seed": C.MAX_SEED + 1}],
)
def test_invalid_new_game(client, body):
    assert client.post("/api/games", json=body).status_code == 422


def test_unknown_game(client):
    assert client.get("/api/games/nope").status_code == 404
    assert client.post("/api/games/nope/intents", json={"type": "end_turn"}).status_code == 404
    assert client.delete("/api/games/nope").status_code == 404


def test_delete_game(client):
    gid = new(client)["game_id"]
    assert client.delete(f"/api/games/{gid}").status_code == 204
    assert client.get(f"/api/games/{gid}").status_code == 404


def test_too_many_games(client):
    for _ in range(5):
        new(client)
    assert client.post("/api/games", json={}).status_code == 503


def test_error_bodies_are_json(client):
    """The page reads errors as {"detail": str} or {"detail": [{"msg": ...}, ...]} (beastborn.js errorText)."""
    response = client.get("/api/games/nope")
    assert response.status_code == 404
    assert response.json == {"detail": "Game not found or expired"}

    response = client.post("/api/games", json={"players": 9})
    assert response.status_code == 422
    detail = response.json["detail"]
    assert isinstance(detail, list) and detail
    assert detail[0]["loc"] == ["body", "players"] and detail[0]["msg"]


def test_non_json_body_is_422(client):
    assert client.post("/api/games", data="x").status_code == 422
    gid = new(client)["game_id"]
    assert client.post(f"/api/games/{gid}/intents", data="x").status_code == 422


# ---------------------------------------------------------------- intents
def test_move_the_active_unit(client):
    state = new(client)
    unit = active_unit(state)
    dest = state["reachable"][0]
    assert dest["path"][0] == [unit["x"], unit["y"]] and dest["path"][-1] == [dest["x"], dest["y"]]

    state = intent(client, state["game_id"], type="click", x=dest["x"], y=dest["y"])
    moved = next(u for u in state["units"] if u["id"] == unit["id"])
    assert (moved["x"], moved["y"]) == (dest["x"], dest["y"])
    assert moved["energy"] == unit["energy"] - dest["cost"]
    assert any("moved" in en(line) for line in state["log"])


def test_end_turn_passes_to_the_next_players_unit(client):
    state = new(client)
    first = state["active_unit"]
    state = intent(client, state["game_id"], type="end_turn")
    assert state["active_player"] == 1 and active_unit(state)["owner"] == 1
    assert en(state["log"][-1]).endswith("waits") and state["active_unit"] != first


def test_other_own_unit_cannot_be_chosen(client):
    state = new(client)
    other = next(u for u in state["units"] if u["owner"] == 0 and u["id"] != state["active_unit"])
    after = intent(client, state["game_id"], type="click", x=other["x"], y=other["y"])
    assert after["message"]["error"] and "now it is" in en(after["message"]["text"])
    assert after["active_unit"] == state["active_unit"] and after["units"] == state["units"]


def test_rejected_action_reports_error_and_keeps_state(client):
    state = new(client)
    enemy = next(u for u in state["units"] if u["owner"] == 1)
    before = {u["id"]: (u["x"], u["y"], u["hp"], u["energy"]) for u in state["units"]}
    state = intent(client, state["game_id"], type="click", x=enemy["x"], y=enemy["y"])  # far away
    assert state["message"]["error"] and "range" in en(state["message"]["text"])
    assert {u["id"]: (u["x"], u["y"], u["hp"], u["energy"]) for u in state["units"]} == before


@pytest.mark.parametrize(
    "body",
    [{"type": "jump"}, {"type": "cancel"}, {"type": "click"}, {"type": "click", "x": C.MAP_SIZE, "y": 0},
     {"type": "click", "x": -1, "y": 0}],
)
def test_invalid_intents(client, body):
    gid = new(client)["game_id"]
    assert client.post(f"/api/games/{gid}/intents", json=body).status_code == 422


# ---------------------------------------------------------------- combat & game over (hand-made game)
def inject(store, gsm) -> str:
    return store.create(gsm).id


def test_attack_and_game_over(client, store):
    board = Board.from_strings([".....", ".....", "....."])
    weak_king = replace(KING, hp=3)
    gsm = custom_game(board, [(0, SOLDIER, (1, 1)), (0, KING, (0, 0)), (1, weak_king, (2, 1)), (1, SOLDIER, (4, 2))])
    gid = inject(store, gsm)

    state = client.get(f"/api/games/{gid}").json
    assert state["active_unit"] == 1
    assert state["targets"] == [
        {"unit_id": 3, "damage": 3, "formula": state["targets"][0]["formula"], "blocked": False, "move": None}
    ]
    assert en(state["targets"][0]["formula"]) == "4 - 1 = 3"
    state = intent(client, gid, type="click", x=2, y=1)
    assert state["phase"] == "game_over" and state["winner"] == 0
    assert state["players"][1]["eliminated"] and state["players"][1]["units"] == 0
    assert en(state["log"][-1]) == "Player 1 wins!"
    state = intent(client, gid, type="end_turn")  # ignored after game over
    assert state["phase"] == "game_over"


# ---------------------------------------------------------------- page & static files
def test_index_and_all_referenced_static_files_exist(client):
    response = client.get("/")
    assert response.status_code == 200 and "Beastborn" in response.text
    html = response.text
    css = (STATIC_DIR / "css" / "beastborn.css").read_text(encoding="utf-8")
    js = (STATIC_DIR / "js" / "beastborn.js").read_text(encoding="utf-8")
    referenced = set(re.findall(r'(?:src|href)="/static/([^"?]+)', html))  # without ?v=<version>
    referenced |= set(re.findall(r"url\(/static/([^)]+)\)", html + css))
    referenced |= {f"img/units/{name}.svg" for name in re.findall(r'"(boss|knight|big_rat|peasant|archer)"', js)}
    assert referenced, "nothing found - regexes broken?"
    for rel in sorted(referenced):
        assert (STATIC_DIR / rel).is_file(), rel
        assert client.get(f"/static/{rel}").status_code == 200, rel


def test_music_tracks_are_served(client):
    js = (STATIC_DIR / "js" / "beastborn.js").read_text(encoding="utf-8")
    tracks = re.findall(r'"/static/(music/[A-Za-z_]+\.m4a)"', js)
    assert sorted(tracks) == ["music/fight.m4a", "music/intro.m4a", "music/lostGame.m4a", "music/wonGame.m4a"]
    for rel in tracks:
        assert (STATIC_DIR / rel).is_file(), rel
        assert client.get(f"/static/{rel}").status_code == 200, rel


def test_static_files_are_cached_for_a_day_but_the_page_is_not(client):
    response = client.get("/static/css/beastborn.css")
    assert response.status_code == 200
    assert response.cache_control.max_age == C.STATIC_MAX_AGE_SECONDS == 24 * 60 * 60
    assert not response.cache_control.no_cache
    response.close()
    assert client.get("/").cache_control.max_age is None
    assert client.get("/api/maps").cache_control.max_age is None


def test_static_requests_are_not_in_the_server_log(client):
    werkzeug_log = logging.getLogger(C.WERKZEUG_LOGGER)

    def request_line(path, code):  # what werkzeug's development server logs for every request
        return logging.LogRecord(C.WERKZEUG_LOGGER, logging.INFO, __file__, 0, '127.0.0.1 - - [07/Dec/2026 08:24:22] "%s" %s %s',
                                 (f"GET {path} HTTP/1.1", code, "-"), None)

    assert not werkzeug_log.filter(request_line("/static/img/terrain/px/grass_0.png", 304))
    assert not werkzeug_log.filter(request_line("/static/js/beastborn.js", 200))
    assert werkzeug_log.filter(request_line("/api/games/0123/intents", 200))
    assert werkzeug_log.filter(request_line("/", 200))


def test_index_shows_name_and_version(client):
    from beastborn.constant import GAME_NAME, GAME_TITLE, GAME_VERSION

    html = client.get("/").text
    assert f"<title>{GAME_TITLE}</title>" in html
    assert GAME_NAME in html and f"v{GAME_VERSION}" in html
    assert "{{" not in html, "a template placeholder was left unfilled"


def test_own_css_and_js_urls_carry_the_game_version(client):
    """Browsers cache /static files for a day: a new version must be a new URL, or players keep the old JS/CSS."""
    from beastborn.constant import GAME_VERSION

    html = client.get("/").text
    assert f'href="/static/css/beastborn.css?v={GAME_VERSION}"' in html
    assert f'src="/static/js/beastborn.js?v={GAME_VERSION}"' in html


def test_every_roster_unit_has_a_sprite():
    from beastborn.domain import load_roster

    for unit in load_roster():
        assert (STATIC_DIR / "img" / "units" / f"{unit.key}.svg").is_file(), unit.key


def test_credits_cover_all_icons():
    credits = (STATIC_DIR / "CREDITS.md").read_text(encoding="utf-8")
    for svg in Path(STATIC_DIR, "img").rglob("*.svg"):
        assert svg.relative_to(STATIC_DIR).as_posix() in credits, svg


# ---------------------------------------------------------------- bot & WatchState
def bot_step(client, game_id):
    response = client.post(f"/api/games/{game_id}/bot-step")
    assert response.status_code == 200, response.text
    return response.json


def test_new_game_with_a_bot(client):
    state = new(client, bots=[1])
    assert [p["bot"] for p in state["players"]] == [False, True]
    assert state["players"][1]["name"] == C.BOT_NAME_TEMPLATE.format(number=2)
    assert state["human_turn"] and not state["watching"]
    assert not any(p["bot"] for p in new(client)["players"])  # the API adds no bot unless asked


@pytest.mark.parametrize(
    "body",
    [{"bots": [0, 1]}, {"bots": [1, 1]}, {"bots": [2]}, {"bots": [-1]}, {"players": 2, "bots": [1]}, {"bots": "x"}],
)
def test_invalid_bots(client, body):
    response = client.post("/api/games", json=body)
    assert response.status_code == 422 and response.json["detail"][0]["msg"]


def test_watch_the_bot_play(client):
    state = new(client, bots=[1])
    state = intent(client, state["game_id"], type="end_turn")
    assert state["watching"] and not state["human_turn"] and state["active_player"] == 1
    assert state["reachable"] == [] and state["targets"] == []  # no previews for the bot's unit
    frozen = intent(client, state["game_id"], type="end_turn")  # input is ignored while watching
    assert (frozen["active_unit"], frozen["units"]) == (state["active_unit"], state["units"])

    speech = []
    for _ in range(2 * (1 + UNITS_PER_PLAYER)):
        if not state["watching"]:
            break
        state = bot_step(client, state["game_id"])
        speech += [s for s in state["actions"]["steps"] if s["kind"] == "say"]
    assert not state["watching"] and state["human_turn"] and state["active_player"] == 0
    assert speech and speech[0]["player"] == 1 and speech[0]["text"]
    assert any(en(line).startswith(f'{state["players"][1]["name"]}: "') for line in state["log"])


def test_bot_in_the_first_seat_starts(client):
    state = new(client, bots=[0])
    assert state["watching"] and state["active_player"] == 0
    state = bot_step(client, state["game_id"])
    assert state["actions"]["steps"][-1]["kind"] == "say"


def test_same_seed_same_bot_moves(client):
    first, second = new(client, bots=[0]), new(client, bots=[0])  # seed 42 for both: the bot's rng too
    assert bot_step(client, first["game_id"])["units"] == bot_step(client, second["game_id"])["units"]


def test_bot_step_on_a_human_turn_changes_nothing(client):
    state = new(client, bots=[1])
    after = bot_step(client, state["game_id"])
    assert (after["active_unit"], after["units"], after["actions"]["seq"]) == (
        state["active_unit"], state["units"], state["actions"]["seq"]
    )
    assert client.post("/api/games/nope/bot-step").status_code == 404
