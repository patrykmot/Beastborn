# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Two languages: labels files, Text formatting, the labels endpoint."""
import json
import re

import pytest

from beastborn import constant as C
from beastborn.domain import Board
from beastborn.game import custom_game, new_game
from beastborn.i18n import CORE_ERRORS, Text, core_error, labels_path, load_labels, raw, t
from beastborn.ui.interaction import Interaction
from beastborn.ui.text import attack_formula
from beastborn.ui.web.app import create_app
from beastborn.ui.web.sessions import SessionStore
from tests.conftest import ARCHER, KING, SOLDIER

PLURAL = re.compile(r"\.(one|few|many|other)$")


def base_keys(language):
    return {PLURAL.sub("", key) for key in load_labels(language)}


def test_every_language_has_every_label():
    english = base_keys(C.DEFAULT_LANGUAGE)
    for language in C.LANGUAGES:
        assert base_keys(language) == english, language
        assert load_labels(language)["raw"] == "{text}"


@pytest.mark.parametrize("language", C.LANGUAGES)
def test_labels_keep_their_placeholders(language):
    """A translation uses the same {names} as the English text (plural forms: as any English form)."""
    english = load_labels(C.DEFAULT_LANGUAGE)
    for key, text in load_labels(language).items():
        base = PLURAL.sub("", key)
        forms = [english[k] for k in english if PLURAL.sub("", k) == base]
        assert any(set(re.findall(r"\{(\w+)\}", text)) == set(re.findall(r"\{(\w+)\}", f)) for f in forms), key


@pytest.mark.parametrize("language", C.LANGUAGES)
def test_plurals_have_the_forms_of_the_language(language):
    needed = {"en": {"one", "other"}, "pl": {"one", "few", "many", "other"}}[language]
    labels = load_labels(language)
    for base in {PLURAL.sub("", k) for k in labels if PLURAL.search(k)}:
        assert {f for f in needed if f"{base}.{f}" in labels} == needed, base


def test_labels_files_are_valid_json_with_comments():
    for language in C.LANGUAGES:
        data = json.loads(labels_path(language).read_text(encoding="utf-8"))
        assert "_comment" in data
    with pytest.raises(ValueError):
        load_labels("xx")


def test_text_formats_nested_params_and_falls_back():
    text = t("log.waits", unit=t("log.unit", player=1, name=t("unit.big_rat")))
    assert str(text) == "P1 Big Rat waits"
    assert text.render("pl") == "G1 Wielki Szczur czeka"
    assert Text.from_json(json.loads(json.dumps(text.to_json()))) == text
    assert str(t("unit.dragon", fallback="Dragon")) == "Dragon" and str(t("no.such.key")) == "no.such.key"
    assert raw("Kali!").render("pl") == "Kali!"


def test_rules_errors_are_translated():
    for message, key in CORE_ERRORS.items():
        assert str(core_error(message)) == message  # the English label is the rules' own text
        assert core_error(message).render("pl") == load_labels("pl")[key]
    assert core_error("Command 2 of 2 rejected: Target is out of range").key == "error.out_of_range"
    assert core_error("Game is not accepting commands (phase: game_over)").key == "error.not_accepting"
    assert core_error("Something new") == raw("Something new")


def test_attack_formula_text_is_the_engines_formula_in_english():
    board = Board.from_strings([".....", ".....", ".....", "....."], ["01000", "00200", "00000", "00000"])
    gsm = custom_game(board, [(0, ARCHER, (0, 0)), (0, SOLDIER, (1, 0)), (1, KING, (4, 3)), (1, SOLDIER, (2, 1))])
    seen = 0
    for attacker in gsm.view().units:
        for target in gsm.view().units:
            if attacker.owner != target.owner:
                result = gsm.preview_attack(attacker.id, target.id)
                assert str(attack_formula(result)) == result.formula()
                seen += 1
    assert seen >= 4
    for seed in range(20):  # real armies on real maps: heights and ranges
        g = new_game(seed=seed)
        for target in g.view().units:
            if target.owner == 1:
                result = g.preview_attack(g.view().active_unit, target.id)
                assert str(attack_formula(result)) == result.formula()


def test_a_whole_log_renders_in_polish():
    ui = Interaction(new_game(seed=4))
    lines = [line.render("pl") for line in ui.log]
    assert lines == ["Ziarno 4", "--- Runda 1 ---"]


def test_labels_endpoint():
    client = create_app(store=SessionStore()).test_client()
    for language in C.LANGUAGES:
        body = client.get(f"/api/labels/{language}").json
        assert body["language"] == language and body["languages"] == list(C.LANGUAGES)
        assert body["labels"] == dict(load_labels(language))
    assert client.get("/api/labels/pl").json["labels"]["ui.new_game"] == "Nowa gra"
    response = client.get("/api/labels/de")
    assert response.status_code == 404 and "en, pl" in response.json["detail"]
