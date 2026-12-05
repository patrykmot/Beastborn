# Beastborn

Turn-based tactics for two: player vs player (hot-seat) or player vs bot, always on a 10×10 map. Beasts fight on a random battlefield with mud and hills.
**Combat has zero randomness.** What happens depends only on energy, position and unit stats.

Made with fun by Patryk Motyczyński.

![Beastborn in the browser](docs/screenshot.png)

## Run

```bash
python -m venv venv
venv\Scripts\activate            # Windows  (Linux/macOS: source venv/bin/activate)
pip install -r requirements.txt

python main.py                   # then open http://127.0.0.1:8000 and press Start
python main.py --port 9000 --reload   # other port, auto-restart on code changes
```

Requires Python 3.10+, Flask, numpy and tinygrad. Choose **Player vs Player** or **Player vs Bot** (the bot plays Player 2) and an optional seed, then press **Start**.
Every game gets its own id in the URL (`/?game=<id>`). Refreshing the page keeps the game, and several games can run at once.
Games live in server memory. They are lost when the server stops and expire after 2 h without activity.
Settings: `BEASTBORN_SESSION_TTL` (seconds, default 7200) and `BEASTBORN_MAX_GAMES` (default 500).

**Hall of Fame**: who beat the Ogre on a battlefield (a hand-made map), most points first. The winner writes a name
(the browser remembers it for next time); the points are the trophy score from the turn bar. The list is kept in
`~/.beastborn/hof.json` in the home folder of the user running the server (outside the code, so a new version or a
deploy never overwrites it), or in the file named by `BEASTBORN_HOF_FILE`. A missing file is created at server start
with one record (Capitan Pump). The start screen shows the Hall of Fame by itself after 15 s without input, and goes
back after 15 s more.

## Deploy on PythonAnywhere
Its automatically deployed from github actions (push to main branch). Look into file deploy.yml.

## Test

```bash
python -m pytest
```

## Balance report

A desktop app (tkinter, nothing to install) that shows how the attack mechanic plays out between units.

```bash
python -m beastborn.reports.report   # or run beastborn/reports/report.py in PyCharm
```

- **Attack report:** every unit attacks every unit. A table shows rounds (and hits) to kill for each pair, and a list
  shows the target's HP after every hit and Venom tick. Choose the attacker's and defender's terrain and height on top.
- **Attack simulation:** one unit against another, step by step, with both units' stats, the next hit and an HP chart.

The attacker stands still and hits while it has energy; the target does nothing. Fights run on the real game engine.

## AI move ordering (training)

`AIFindActionStrategy` sorts the bot's candidate moves with a small neural network (tinygrad), 10x10 maps only.
Train it by playing games; progress and results go to the console and `train_ai_bot.log`:

```bash
python tools/train_ai_bot.py --games 200 --seed 1                                     # a new network
python tools/train_ai_bot.py --games 200 --load beastborn/data/ai_bot.safetensors --seed 201
python tools/train_ai_bot.py --adventure --games 100 --seed 1                         # the adventure bot
```

`--adventure` trains a second, separate bot only on the hand-made maps of `beastborn/data/maps.json` (`--maps FILE`
for another file): every game is played on one of them, rolled at random. It has its own weights,
`beastborn/data/ai_bot.adventure.safetensors` (opponent `ai_bot.adventure.opponent.safetensors`), so it never
overwrites the classic bot, but it writes the same `train_ai_bot.log` / `.csv` / `.bgn`, so `tools/train_monitor.py`
follows it as it is (do not train both at once). The IntelliJ run configuration "train_ai_bot ADVENTURE" starts it.

The weights are saved to `beastborn/data/ai_bot.safetensors` every 10 games, at the end and on Ctrl+C; the last log
line tells you how to continue (`--load ... --seed ...`). Every game is recorded in `train_ai_bot.bgn`
(Beastborn Game Notation, one game per line, see [docs/bgn.md](docs/bgn.md); emptied when training starts,
`--bgn ""` = off).
Every second game is played against the training challenger, a fixed AI from `AI_TRAINING_CHALLENGER` in
`beastborn/constant.py` that always plays its best move (`--challenger FILE`, `--challenger ""` = off); the others
against the opponent that gets the learner's weights after every epoch. The monitor's benchmarks are played against
`TRAIN_MONITOR_BENCHMARK_AI`.

Watch the training with `python tools/train_monitor.py`: the Training tab charts the epochs, the Games tab replays the
recorded games (pick one; step forwards and backwards with the buttons or the arrow keys, Space plays and pauses),
with each player's score and the result. tinygrad (0.11.0, the newest for Python 3.10) runs its CPU device with
`clang`: it must be on the PATH (Windows: install LLVM, which includes clang), or name it with the `CC` environment
variable. The AI tests need it too; the rest of the game does not. Details: `docs/architecture.md`, Bots.

## Rules in short

- **Win:** kill every enemy Boss. If your Boss dies, your whole army leaves the battlefield.
- **The sands of time (against the bot):** a game against the bot lasts at most `MAX_GAME_TURNS` (200) unit turns;
  the hourglass next to the round shows how many are left. When the sand runs out, every Boss falls: nobody wins, and
  you have lost. Player vs Player has no limit.
- **Round and turns:** in every round each unit gets one turn. The game picks the unit, players cannot choose:
  players take turns in order (Player 1, Player 2, ..., Player 1, ...), each player's units go in a fixed order,
  and a unit that cannot move or attack right now is put off to the end of the round. Every round starts with Player 1.
- **Unit turn:** the unit regenerates `REG_EN` energy (up to `MAX_EN`), then its status effects tick (Venom).
  Units start a game with 0 energy. Then it moves and attacks until it cannot do anything more (the turn passes
  by itself) or you press End turn (the unit waits).
- **Movement** (4 directions, units block tiles):
- **Attack** enemy unit. Move can be made if needed.
- **Effects** (applied on every hit): Venom HP at the start of each of your turns. Acid  DEF permanently per hit (not yet used).
- 
## Controls (browser)

| Action | Input |
|---|---|
| Active unit | Chosen by the game (yellow frame, shown under "Active unit") |
| Move | Left click a highlighted tile (number = EN cost) |
| Attack | Left click an enemy with a red reticle (hover shows exact damage). Arrows and melee hits are animated |
| Move + attack | Left click an enemy with an orange reticle: the unit walks to the marked tile, then attacks (hover shows the path, move cost and damage) |
| Preview | Hover: path + move cost, or exact damage on a target; a tooltip next to the tile shows terrain, unit and hit preview |
| End turn (the unit waits, the next unit acts) | E / Space / button |
| Music / effects | Gear button: on / off and volume for each (remembered in the browser); M: all sound on / off |
| Language | Gear button: English / Polski (default: the browser's language, Polish → Polski, else English; remembered) |

## Project layout

```
beastborn/
  domain/    pure data: Position, Tile, Board, UnitStats/UnitState, effects, roster loader
  engine/    Calculation Engine (CE): interface + StandardCalculationEngine (numbers in constant.py)
  game/      Game State Machine (GSM): state, commands, events, listeners, pathfinding, map generator, setup,
             BGN game records (bgn.py, recorder.py)
  control/   player controllers: human, the alpha-beta bot (bot.py, bot_voice.py), AI move ordering, replay of a record
  ui/        frontend-neutral intents + presenter (interface.py, interaction.py, text.py), replay.py (watch a record)
    web/     Flask backend (sessions, JSON API) + static/ page (jQuery + Bootstrap)
  data/      units.json, labels_en.json / labels_pl.json (every text, bot lines included), ai_bot.safetensors (AI weights)
  i18n.py    Text (label key + parameters) and the labels loader
  reports/   report.py - desktop balance report (tkinter)
tests/       pytest suite (engine, GSM, map, UI, web API, balance report, architecture rules)
tools/       fetch_assets.py - re-downloads vendor libraries and icons; train_ai_bot.py - trains the AI network;
             train_monitor.py - training charts and recorded games
docs/        architecture.md, bgn.md (game record format)
main.py      entry point (local web server)
gercio_eu_pythonanywhere_com_wsgi.py   PythonAnywhere WSGI entry point (production)
```

## Web API

| Method | Path | Body |
|---|---|---|
| `GET` | `/api/labels/{language}` | → `{"language", "languages", "labels": {key: text}}` (`en`, `pl`; 404 otherwise) |
| `POST` | `/api/games` | `{"seed": null, "bots": [1]}` → new game state (always 2 players on 10x10; `bots`: seats played by the bot, at most 1, default none) |
| `GET` | `/api/games/{id}` | → state |
| `POST` | `/api/games/{id}/intents` | `{"type": "click", "x": 3, "y": 5}` / `{"type": "end_turn"}` → state |
| `POST` | `/api/games/{id}/bot-step` | no body → the bot plays one unit turn (only while `watching`) → state |
| `DELETE` | `/api/games/{id}` | → 204 |
| `GET` | `/api/hall-of-fame` | → `{"entries": [{"name", "points", "date", "map", "map_key"}]}`, most points first |
| `POST` | `/api/games/{id}/hall-of-fame` | `{"name": "Kuba", "language": "pl"}` → 201 `{"entry", "place", "entries"}` (only a won game against the bot on a hand-made map, once; 409 otherwise) |

## Credits

Icons by Delapouite, Lorc & Sbed from [game-icons.net](https://game-icons.net) (CC BY 3.0).
Pixelify Sans font (SIL OFL 1.1). jQuery, Bootstrap, Bootstrap Icons and ZzFX (MIT).
Music made with Suno: [intro](https://suno.com/song/fb10f16a-0556-42f9-891b-bd7f930c8daa?sh=eWH9OwrQMnj4DoGS), [fight](https://suno.com/song/16c670d4-c8c3-4f61-b53d-6cbd05519d0c?sh=SRSmE8KxfvxHQYEI).
Details: `beastborn/ui/web/static/CREDITS.md`.

See [docs/architecture.md](docs/architecture.md) for how to swap the rules or the UI.

## Languages

Every text a player sees is in `beastborn/data/labels_en.json` and `labels_pl.json` (the ogre's lines too:
`bot.<mood>.<n>`). Change a text there; a new line for the ogre = a new numbered key in both files. A new language =
a new `labels_<code>.json` + its code in `LANGUAGES` (`beastborn/constant.py`) and in `I18n` (`beastborn.js`).
`tests/test_i18n.py` checks that both files have the same keys and placeholders.

## License

Beastborn — Copyright (C) 2026 Patryk Motyczyński

This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License in
[LICENSE](LICENSE) for more details.

Every source file says so in its first lines (`SPDX-License-Identifier: GPL-3.0-or-later`). Bundled third-party
files keep their own licences, listed in `beastborn/ui/web/static/CREDITS.md`: the icons (CC BY 3.0), the font
(SIL OFL 1.1), jQuery, Bootstrap, Bootstrap Icons and ZzFX (MIT). The music (`static/music/`) was made with Suno and
is used under Suno's terms; it is not covered by the GPL.
