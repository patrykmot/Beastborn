# Architecture

```
 Browser (jQuery + Bootstrap)          Flask    beastborn/ui/web                      unchanged core
┌───────────────────────────┐ intents ┌───────────────────────────────┐
│ static/index.html          │────────▶│ app.py      routes             │
│ static/js/beastborn.js     │         │ intents.py  JSON → UIIntent    │
│  render(state)             │◀────────│ serializers Interaction → JSON │
│  hover previews (local)    │  state  │ sessions.py game id → session  │
└───────────────────────────┘         └──────────────┬────────────────┘
                                                      │ one per game
                                             ┌────────▼─────────┐  Command   ┌───────────────────────┐
                                             │ Interaction       │──────────▶│ GameStateMachine (GSM) │
                                             │ (ui presenter)    │◀─ events ─│  state, turn flow,     │
                                             └──────────────────┘  GameView │  validation            │
                       PlayerController (bot) ── Command ─────────────────▶ └──────────┬────────────┘
                                                                                       │ values in / values out
                                                                            ┌──────────▼────────────┐
                                                                            │ CalculationEngine (CE) │
                                                                            │  stateless formulas    │
                                                                            └───────────────────────┘
```

Dependencies only point down: `domain` ← `engine` ← `game` ← `control` / `ui`.
`tests/test_architecture.py` fails if a layer imports something it must not. For example, Flask, Werkzeug and pydantic are only allowed in `ui/web`.

All constants (default rule numbers, map and session limits, paths, asset URLs) live in `beastborn/constant.py`.

## Calculation Engine (`beastborn/engine`)

- `CalculationEngine` (ABC) is the single interface for every rule calculation:
  - `step_cost`
  - `initial_energy`, `regenerate`, `attack_cost`, `in_attack_range`
  - `elevation_modifier`, `current_defense`, `range_multiplier`, `resolve_attack` (the rules in [game_mechanics.md](game_mechanics.md))
  - `tick_effects`
  - `score(state, player)`: how good a `GameState` is for a player (enemy HP lost, Boss HP ×10, killed enemies count with all their HP lost plus a kill bonus, + points per level of height of own units; numbers in `constant.py`). For bots; the browser shows it for the active player.
- It only computes. It gets snapshots (`CombatantSnapshot`, `Tile`, `UnitStats`) and returns results (`AttackResult`, `TickResult`). It never changes game state.
- `AttackResult` keeps every step of the calculation (momentum, effective RP, effective DEF, exact fractions). `formula()` turns it into text such as `8 x1.3 height x0.8 range - 2 = 6.32 -> 6`.
- `StandardCalculationEngine` implements the design document. It reads all its numbers straight from `beastborn/constant.py`.

**Change the rules:**

Tweak numbers: edit `beastborn/constant.py` (e.g. `ELEVATION_COEF`, `RANGE_DISSIPATION`, `ALLOW_BLOCK`).

Write a new rule set:

```python
from beastborn.engine import StandardCalculationEngine
from beastborn.game import new_game

class MyEngine(StandardCalculationEngine):
    def step_cost(self, unit, src, dst):
        return 1
gsm = new_game(engine=MyEngine())
```

Nothing in `game/` or `ui/` changes. `test_swapping_calculation_engine_changes_rules_without_touching_gsm` checks this.

## Game State Machine (`beastborn/game`)

- Every game made by `new_game(seed)` has two players (`NUM_PLAYERS`) on a `MAP_SIZE` x `MAP_SIZE` (10x10) map;
  neither can be chosen. `custom_game` (tests, scenarios) takes a hand-made board of any size, still with two players.
- Phases: `SETUP → AWAITING_COMMAND ⇄ … → GAME_OVER`.
- `gsm.start()` begins round 1 and the first unit's turn. `new_game()` calls it for you.
- Turn flow (the GSM picks the unit, players cannot):
  - A round gives every unit on the board one turn. `gsm.active_unit` is the unit whose turn it is,
    `gsm.active_player` its owner. Only the active unit can be used in commands and queries.
  - Players take turns (P1, P2, P1, ...), each round starting with Player 1; a player's units go in id order.
    A unit that cannot move or attack now (checked with the energy it will have after its regeneration) is put off
    until no unit that can act is left in the round.
  - Start of a unit's turn: 1. energy regeneration, 2. status ticks, 3. death.
  - The unit moves and attacks (several commands) until it cannot move one tile nor hit anything: then the GSM
    ends its turn by itself and the next unit's turn starts in the same `CommandResult`. `EndTurnCommand` ends it
    earlier (the unit waits).
  - When every unit had its turn, the next round starts.
  - Events: `RoundStarted`, `TurnStarted(player, round, unit_id)`, `TurnEnded(player, unit_id, idle)`
    (`idle` = it neither moved nor attacked).
  - The sands of time: `new_game` / `map_game` / `custom_game(..., max_turns=N)` give a game at most N unit turns
    (`GameState.max_turns`, `turns`; the web server sets `MAX_GAME_TURNS` for every game with a bot, none for humans
    only; units skipped because they cannot act use none). When the last one is over: `TimeRanOut(turns)`, every
    Boss falls with its army, every player is eliminated, `GameOver(None)`, `GameView.timed_out`.
    `GameView.turns_left` counts the turns not over yet (the running one too). BGN records the limit (`[t200]`).
- Queries:
  - `view()` returns a read-only `GameView` (with `active_unit`).
  - `reachable_tiles(unit_id)` returns cost and path for every tile the active unit can reach.
  - `attack_targets(unit_id)` lists enemies the active unit can attack now, from where it stands.
  - `attack_plans(unit_id)` lists every enemy one `AttackCommand` can hit, including those it first has to move to,
    as `AttackPlan`s (tile it attacks from, the move, the exact result). `plan_attack(a, t, move_to=None)` returns one.
  - `preview_attack(a, t)` returns the exact result, because combat has no RNG.
  - `score(player)` returns the CE score of the current board for that player.
  - For action strategies (below, Bots): `attack_commands(unit_id, reach=None)` lists every single attack the active
    unit can make now (from where it stands, and after a move with an explicit `move_to`); `turn_situation()` is
    everything the rest of the unit's turn depends on (to search a situation reached twice only once);
    `turn_over(unit_id, events)` says whether a command's events ended that unit's turn (or the game); `version` is one
    number per distinct state (`rollback` brings the old number back), to cache results of a state.
- Commands: every command is a `Command` (frozen dataclass) with a `kind` (`CommandType`: `MOVE`, `ATTACK`,
  `END_TURN`, `WRAPPER`); `submit` dispatches on the kind and returns a `CommandResult(ok, events, error)`.
  - A rejected command never changes state (except a `WrapperCommand`, see below).
  - `WrapperCommand(commands)`: several commands of one unit's turn, run in order. Must not be empty, nested, or have
    `EndTurnCommand` before its end. If a wrapped command is rejected (or the unit's turn is already over), the rest
    is skipped: the commands that ran stay done, the result is `ok=False` with their events, and the log keeps a
    `WrapperCommand` of just those. Exception: when the GSM already ended the turn by itself (no energy left) or the
    game ended, a last `EndTurnCommand` is accepted and does nothing.
  - Accepted commands are stored in `command_log`. Seed + log is enough to replay a game.
  - `rollback()` undoes the last logged command exactly (state and log) and returns it (None = nothing to undo); it can
    be repeated back to the start of the game. `submit` keeps the state from before each command untouched in a
    history next to `command_log` and works on a copy (`GameState.copy()`, the board is shared because it never
    changes), so a rollback brings back the very same objects. A rejected or failing command leaves the state as it was.
    Cost: one copy of the game state (a few KB) per command.
  - `AttackCommand(attacker, target, move_to=None)`: gsm will attack target, if needed move is a swell made before attack.
- Listeners (`listener.py`): a `GameListener` given to `GameStateMachine(state, engine, listeners=[...])` (also
  `new_game(..., listeners=...)`, `custom_game`) or added with `gsm.add_listener` gets `on_command(gsm, command, result)`
  after every logged command (the command as logged) and `on_rollback(gsm, command)` after every `rollback`. Bots and
  strategies submit and roll back while they search, so a listener always sees the same command log as the GSM.
  `unit_position(unit_id)` is a cheap query for listeners.
- Recorded games (`bgn.py`, `recorder.py`, format in [bgn.md](bgn.md)): `GameRecorder(gsm)` follows a game made by
  `new_game` or `map_game` from its first command and `record()` returns a `GameRecord` (seed or map key, player names, one
  `BgnEntry` per logged command). `GameRecord.to_line()` / `from_line()`, `read_bgn`, `write_bgn`, `append_bgn` read
  and write `.bgn` files; `replay(record)` plays a record to its end in a new GSM (`record.new_game()`).
- Map generation (`map_generator.py`) is the only random part. It uses `random.Random(seed)`.
- Hand-made maps (`maps.py`, data in `beastborn/data/maps.json`): `load_maps()` reads and checks the file (sizes,
  symbols, mud at level 0, smooth elevation, one start tile per player) and raises `MapError` naming the map, grid and
  row of the problem. Each map has a `key`, label keys for its `name` / `description` and three text grids (`terrain`,
  `elevation`, `start`), one string per row, so it can be edited by hand. `map_game(game_map)` places the same armies
  as `new_game` (Boss on its start tile, the rest nearest to it); such a game has no seed and
  `GameView.map_name` holds the map's name label.
  Every army is the same: a Boss + `BIG_RATS_PER_PLAYER` / `PEASANTS_PER_PLAYER` / `ARCHERS_PER_PLAYER` (`constant.py`).

## UI (`beastborn/ui`)

- `interface.py` defines the neutral contracts:
  - intents: `ClickTile`, `HoverTile`, `EndTurn`, `Quit`
  - `InputAdapter` and `Frontend`, for loop-based clients such as a console client. The web client is request-driven, so it reuses the intents but not these two.
- `interaction.py` (`Interaction`) holds the hover state and turns intents into commands for the GSM's active unit
  (click an enemy = attack, click a reachable tile = move, `EndTurn` = end the unit's turn). It knows nothing about the web and is unit-tested.
- `text.py` turns events into log lines.
- `replay.py` (`Replay`): watching a `GameRecord`. An `Interaction` with a `ReplayController` on every seat plays one
  entry per `step()`; `back()` and `goto(n)` build the game again and play it up to that entry. `scores()`,
  `outcome()` / `result_text()` (how the recorded game ends), `error` when an entry does not fit the game. The Games
  tab of `tools/train_monitor.py` draws it with tkinter.

### Web client (`beastborn/ui/web`)

- `sessions.py`: `SessionStore` keeps one `GameSession` (an `Interaction` plus a lock) per game id (`uuid4().hex`).
  - Sessions live in memory, so run a single server process (threads are fine).
  - A game expires after `BEASTBORN_SESSION_TTL` seconds idle (default 2 h). At most `BEASTBORN_MAX_GAMES` (default 500) run at once.
- `intents.py` maps request JSON to the existing intents: `click` → `ClickTile`, `end_turn` → `EndTurn`.
- `serializers.py` turns an `Interaction` into the state JSON: board, units, players, `active_unit`, what it can do (`reachable` tiles with cost and path, `targets` with exact damage), message and log. Nothing is recomputed.
- `app.py`: `create_app(store=None)` returns the Flask app.
  - `POST /api/games` (body: `map` = key of a hand-made map, or an optional `seed` for a random map - not both -,
    and `bots: [seat]` for a bot; `players` / `size` are rejected), `GET /api/games/{id}`, `POST /api/games/{id}/intents`,
    `POST /api/games/{id}/bot-step`, `DELETE /api/games/{id}`, plus the static page at `/`.
  - `GET /api/maps`: the hand-made maps for the start screen (name, description, preview tiles, start tiles), read
    from `maps.json` on every request, so an edited file shows up without a restart; a broken file is a 500 with the
    `MapError` text (random maps keep working).
  - Each intent runs under the game's lock: `interaction.handle(intent)` → `render(...)`. Intents are ignored while
    a bot plays.
  - `bot-step` (WatchState): under the game's lock the bot whose turn it is plays **one unit turn**
    (`interaction.tick()`); it does nothing on a human's turn or after the game.
  - The state has `watching` (a bot plays: the browser blocks the board, End turn and E/Space, and keeps calling
    `bot-step`, animating each turn, until a human is to move) and `players[i].bot`. `actions.steps` can hold a
    `{"kind": "say", "seq", "player", "unit_id", "text"}` step after a bot turn: the browser shows it as a speech
    bubble over the bot's unit (and the log has the line).
- `static/`: `index.html`, `css/beastborn.css`, `js/beastborn.js` (jQuery), the pictures in `img/` and the vendored
  libraries in `vendor/` (Bootstrap, jQuery, Bootstrap Icons, ZzFX, the Pixelify Sans pixel font).
  - The browser redraws the whole board from every state response. Tiles snap to 32 / 48 / 64 px so the 16x16 pixel
    textures (`img/terrain/px/`, drawn by `tools/make_pixel_tiles.py`) scale cleanly (`image-rendering: pixelated`).
    Raised tiles move up by one `--lift` per level and show a cliff face below them (faux 3D).
  - Units: `.unit > .pedestal` (team-coloured ring) + `.actor` (lunges) `> .pose` (idle bob, attack, hurt, death:
    CSS `steps()` animations; the idle bob is out of phase between units) `> .body` (the sprite; `.face-left` flips
    it, remembered per unit across redraws). A unit type listed in `img/units/sheets/sheets.json` is drawn from its
    PNG sprite sheet (frames facing right, rows idle / attack / hurt, frame counts in the JSON; team colour as a
    1 px outline). Every other type is drawn from `img/units/<unit key>.svg`, turned into a 24x24 pixel sprite in a
    canvas (team-tinted, outlined); a type without a picture shows its letter `code`. Missing sheet files fall back
    to the built-in sprite, so the board always renders.
  - Hover previews come from the last state, so they need no requests: the path with its cost, a red reticle on
    enemies in range (orange dashed: after a move), the damage over the target and a floating tooltip (terrain,
    move cost, unit, hit preview with the formula). Each entry of `targets` has `move: null` (in range) or
    `{x, y, cost, path}` (moves there first).
  - Animations: the state has `actions: {seq, steps: [...]}`. `steps` holds only what happened since the last
    intent, in order (a move + attack is a move step, then an attack step; more if bots played):
    `move` (path, `cost` in EN), `attack` (from / to tile, ranged, damage, killed, `energy` spent), `tick` (a status
    effect at a unit's turn start: `effect`, `amount`, tile `at`, killed) and `say` (bot speech). `Interaction` keeps
    just these small records (`MoveAnimation`, `AttackAnimation`, `EffectAnimation`, `BotSpeech`), not game
    snapshots, and clears them on the next intent. The browser plays steps newer than the last `seq` it saw on the
    old board (walk with footsteps, arrow or lunge, hurt / death pose, floating `-4 HP`, `-2 Venom`, `-3 EN`), then
    draws the new state. A page reload only remembers `seq`, so nothing is replayed.
  - Sound: ZzFX makes every effect in code (no audio files); `vendor/zzfx/ZzFX.js` is imported on the first click or
    key, which also starts the Web Audio context. Music: `music/intro.m4a` on the start screen, `music/fight.m4a`
    in a game, looped HTML5 `Audio` that fades between tracks; it starts on the first click or key (browsers block
    it before) and pauses while the tab is hidden. The gear menu in the navbar switches music and effects on / off
    and sets their volumes (M: all on / off); the settings are kept in `localStorage` (`beastborn.audio`).
  - Languages (`beastborn/i18n.py`): every text lives in `beastborn/data/labels_<language>.json` (`en`, `pl`; a flat
    key -> text map with `{name}` placeholders and `.one` / `.few` / `.many` / `.other` plural forms). The page gets
    them from `GET /api/labels/<language>` and formats everything itself (`I18n` in `beastborn.js`: `T`, `TN`
    plurals, `TX`, `TH`; static HTML carries `data-i18n*` attributes). The server never formats text for the browser:
    log lines, messages, attack formulas, bot lines and player names are `Text` JSON (`{key, params, fallback}`,
    built in `ui/text.py` and `Interaction`), so switching the language redraws even the log. Rules errors of the GSM
    stay English in the core; `core_error()` maps them to labels. Default language: the browser's (Polish -> `pl`,
    else `en`); the gear menu changes it, kept in `localStorage` (`beastborn.lang`). The pixel font (Pixelify Sans)
    has the Polish letters too. `str(text)` = English (tests, tools, `Replay.log`).

## Bots (`beastborn/control`)

- A bot is a `PlayerController` whose `choose_command(gsm)` returns the command for `gsm.active_unit`. Give the
  session's `Interaction` the controllers (`Interaction(gsm, controllers={player_index: MyBot()})`); `tick()` lets the
  bot whose turn it is play one command, and the web client calls it through `bot-step`.
- `BotPlayerController` (`bot.py`) is the real bot. At most one per game (`MAX_BOTS`; the web API
  checks it), on either seat. It runs **alpha-beta** search over whole unit turns:
  - one ply = one action of its `FindActionStrategy` (a whole unit turn); depth `BOT_SEARCH_DEPTH` = 4.
  - each action is tried with `submit` and always undone with `rollback` (in a `finally`), so the game is exactly the
    same afterwards; `choose_command` checks the command log and `view()` after every search and raises if not.
  - a node maximises when the bot's player is to move and minimises otherwise (turns do not strictly alternate:
    a side with more units left plays several in a row).
  - `evaluate(gsm, me)` = `score(me) - score(opponent)` is the one place that defines a good board. A won game is
    `+BOT_WIN_SCORE` (a lost one `-BOT_WIN_SCORE`), adjusted so sooner wins and later losses are preferred.
  - the default strategy gives the actions in random order (`RandomAllFindActionStrategy(rng)`); the bot tries attacks first (more
    cut-offs; a stable sort keeps the random order within attacks, moves and waiting). Ties go to the first action,
    so among equally good actions (e.g. the opening moves) the bot picks one at random. The web app seeds the bot's
    `rng` with the game seed, so the same seed replays the same bot moves.
- **Action strategies** (`find_action_strategy.py`): `FindActionStrategy.find_all_possible_actions(gsm)` lists the
  actions (whole turns of `gsm.active_unit`) a bot searches; `BotPlayerController(find_action_strategy=...)` takes one.
  - `AllFindActionStrategy` returns every way the active unit can play its **whole turn**, one command per way
    (REQ_LOG_08_01). A turn is: attacks (each may move first, as `AttackCommand` with an explicit `move_to`), then maybe
    one `MoveCommand`, then always `EndTurnCommand`. Every command is a `WrapperCommand` that ends with `EndTurnCommand`,
    except waiting: `EndTurnCommand` alone (listed first). Every distinct command sequence is listed (also ones ending
    on the same board). It is read only (REQ_LOG_08_02): every attack is tried with `submit` and undone with
    `rollback`, so the list is exactly what `submit` accepts. The list is cached for the last state asked about (one
    GSM and its `version`). Typical: ~1 ms, crowded fights up to ~65 ms and several hundred actions.
  - `RandomAllFindActionStrategy(rng)` (the bot's default, with the bot's `rng`) returns the same actions in random
    order: shuffled with `rng` once per state and cached, so the same state keeps the same order.
  - A strategy must leave the game exactly as it was, be picklable (module level; the cache is not pickled) and gives
    worker processes `for_worker(seed)` (a copy with its own repeatable randomness; a strategy without one returns itself).
  - `AIFindActionStrategy` (`ai_find_action_strategy.py`, tinygrad + numpy) returns its base strategy's actions
    (default `AllFindActionStrategy`) **best first** by the value of the board right after each action, for the player
    who moves now: `value = score difference / AI_SCORE_SCALE + net(afterstate)`. The score part is exact; the network
    (`AfterstateNet`, a small ResNet over 16 planes of 10x10: terrain, both sides' units with HP, energy and venom,
    both Bosses; the turns left join at the hidden layer, `AI_TIME_INPUTS`; LeakyReLU activations, slope `AI_LEAKY_SLOPE`; drawing: `docs/beastborn_afterstate_net.png`) only
    guesses how the score will change later. Its last layer starts at zero, so a new network gives the
    exact score order. A won game is `+inf`, a lost one `-inf`. It reads `MAP_SIZE` x `MAP_SIZE` boards (a custom
    board of another size raises `ValueError`). Each action is tried with `submit` and undone with `rollback`; the ranking is
    cached per state. Network calls are batched, padded to 16, 32, 64... and compiled with `TinyJit`.
    - The bot finds the same value with any order of the same actions (alpha-beta); the order only changes how many
      branches are cut. The bot still sorts attacks, then moves, then waiting; the AI order counts inside each group.
    - `AIMode.WORKING` rates and sorts (`weights=` a `.safetensors` file, default `AI_WEIGHTS_FILE`; None = a new
      network). `AIMode.LEARNING` also keeps a replay memory (`remember(state, reward, next_state, done)`) and trains
      (`train_step()`: target = reward + `AI_GAMMA` * net(next afterstate), MSE, Adam); `save(path)` writes the weights.
    - Training: `tools/train_ai_bot.py` (self-play against a random or a frozen AI opponent, logs to the console and a
      file, continue with `--load`). `--adventure` trains a separate bot (`AI_ADVENTURE_WEIGHTS_FILE`) the same way,
      but every game on a hand-made map of maps.json rolled at random; it writes the same log / csv / bgn files, so
      `tools/train_monitor.py` follows it (its benchmark copies the weights named in the run's log). A WORKING strategy can go to worker processes (they load the weights again).
- After each of its turns the bot says something (`last_message`): `BotVoice` (`bot_voice.py`) picks a line by
  `Mood` (`START` = its first turn, `ATTACK`, `DEFENSE` = moved or waited) from the labels `bot.<mood>.<n>` in
  `beastborn/data/labels_<language>.json`, never the same line twice in a row. `last_message` is the label key;
  the browser shows it in the player's language. More text = more numbered labels (in every labels file); a new kind
  of message = a new `Mood` + its labels.
- **Several CPU cores** (`BOT_WORKERS`: None = all cores, 1 = one process; or `BotPlayerController(workers=...)`):
  the bot searches the first root action itself (its value = alpha), then sends the other root actions to a pool of
  worker processes (`spawn`, created on the first search and kept), one task each, searched with (alpha, +inf).
  Workers get a copy of the `GameState` and the engine and build their own GSM, so the real game is never sent or
  changed. Ties go to the first action in the root order, so the move is the same as with one process (and the same
  for the same seed). If processes cannot be used (or a worker dies), the bot logs a warning and searches alone.
  A subclass of the bot (e.g. its own `evaluate`) must be defined at module level to run in worker processes.
- `PassController` is a trivial example: it ends every unit's turn without acting.
- `ReplayController(record)` (`replay.py`) plays a recorded game (BGN): its command is the record's entry number
  `len(gsm.command_log)`, so one controller serves every seat (`ReplayController.for_players(record)` gives the
  controllers for `Interaction`), a `rollback` makes it play the same entry again, and after the last entry it
  returns None.
- Thinking time grows fast with depth and with fights (many actions per unit turn); lower `BOT_SEARCH_DEPTH` if a
  server is too slow.
