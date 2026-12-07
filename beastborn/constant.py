# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Every constant of the Beastborn package, in one place.

This module is a leaf: it imports nothing from ``beastborn``, so any layer (domain, engine,
game, control, ui) may import it without creating an import cycle or breaking the layering
rules checked by tests/test_architecture.py.

The rule numbers (movement, combat, effects, energy) are read directly by the Calculation Engine
(``engine.standard_engine``): change a value here and every game uses it.
Map generation and turn settings are read directly too. Every game is the same format: NUM_PLAYERS players (each a
human or the bot) on a MAP_SIZE x MAP_SIZE map; nothing about it is chosen per game except the seed.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Final

# =============================================s========================= application
GAME_NAME: Final[str] = "Beastborn"
GAME_VERSION: Final[str] = "1.0"
GAME_TITLE: Final[str] = f"{GAME_NAME} v{GAME_VERSION}"  # shown in the browser and the server console

# ====================================================================== paths
PACKAGE_DIR: Final[Path] = Path(__file__).resolve().parent
PROJECT_DIR: Final[Path] = PACKAGE_DIR.parent
DEFAULT_UNITS_FILE: Final[Path] = PACKAGE_DIR / "data" / "units.json"
DEFAULT_MAPS_FILE: Final[Path] = PACKAGE_DIR / "data" / "maps.json"  # the hand-made maps (beastborn/game/maps.py)
STATIC_DIR: Final[Path] = PACKAGE_DIR / "ui" / "web" / "static"
LABELS_DIR: Final[Path] = PACKAGE_DIR / "data"  # labels_<language>.json: every text a player sees (beastborn/i18n.py)
LANGUAGES: Final[tuple[str, ...]] = ("en", "pl")  # a new language = its labels file + its code here
DEFAULT_LANGUAGE: Final[str] = "en"

# ====================================================================== board / terrain
# Text symbol -> TerrainType value, used by Board.from_strings() and str(board).
TERRAIN_SYMBOLS: Final[Mapping[str, str]] = MappingProxyType({".": "grass", "m": "mud"})

# ====================================================================== players
NUM_PLAYERS: Final[int] = 2  # every game: Player 1 vs Player 2, each a human or the bot
PLAYER_NAME_TEMPLATE: Final[str] = "Player {number}"  # number = index + 1

# ====================================================================== game setup
MAP_SIZE: Final[int] = 10  # every map is MAP_SIZE x MAP_SIZE tiles (the AI network reads exactly this size)
# Every army: one Boss (the unit with "boss": true) + these units next to it, same for every player.
BIG_RATS_PER_PLAYER: Final[int] = 1
PEASANTS_PER_PLAYER: Final[int] = 1
ARCHERS_PER_PLAYER: Final[int] = 1
UNITS_PER_PLAYER: Final[int] = BIG_RATS_PER_PLAYER + PEASANTS_PER_PLAYER + ARCHERS_PER_PLAYER  # without the Boss
MAX_ELEVATION: Final[int] = 2
SMOOTH_ELEVATION: Final[bool] = True  # neighbouring tiles differ by at most 1 level (D8)
HILLS_PER_100_TILES: Final[int] = 4
MUD_PATCHES_PER_100_TILES: Final[int] = 4
SPAWN_ZONE_SIZE: Final[int] = 3  # flat grass square in each starting corner
MAX_ATTACKS_PER_TURN: Final[int | None] = None  # None = limited only by energy (D3)
# An attack on an enemy out of range first moves the attacker to a tile it can hit from, if its energy pays for
# the move and the attack. The tile: cheapest move, then most damage, then best own DEF there, then top-left first.
AUTO_MOVE_TO_ATTACK: Final[bool] = True
# The sands of time: a game against the bot (or a bot against a bot: training, benchmarks) lasts at most this many unit
# turns. When they run out, every Boss on the board falls: nobody wins, and the human facing the bot has lost. A game
# of humans only has no limit. The AI reads the turns left (AI_TIME_INPUTS) and is punished for running out of them
# (AI_TIMEOUT_REWARD), so it learns to finish the fight in time.
MAX_GAME_TURNS: Final[int] = 200
# Speed only (never changes the rules): pathfinding results a Game State Machine keeps; the cache is emptied when full.
REACHABLE_CACHE_SIZE: Final[int] = 4096

# ====================================================================== seeds
SEED_RANGE: Final[int] = 1_000_000  # random seeds are drawn from [0, SEED_RANGE)
MAX_SEED: Final[int] = 2**31 - 1  # largest seed accepted from the web client

# ====================================================================== map generator
HILL_BASE_ELEVATION: Final[int] = 1  # the diamond around a hill's peak
MIN_HILLS: Final[int] = 1
MIN_MUD_PATCHES: Final[int] = 1
MUD_WALK_MIN_STEPS: Final[int] = 3
MUD_WALK_MAX_STEPS: Final[int] = 6
TILES_PER_DENSITY_UNIT: Final[int] = 100  # "HILLS_PER_100_TILES" etc.

# ====================================================================== hand-made maps (beastborn/data/maps.json)
# Each map: "key", "name" / "description" (label keys, translated in labels_<language>.json) and three grids of
# MAP_SIZE rows x MAP_SIZE characters: "terrain" (TERRAIN_SYMBOLS), "elevation" (digits 0..MAX_ELEVATION) and
# "start": "1" .. str(NUM_PLAYERS) = where that player's Boss stands, MAP_NO_START elsewhere. The rest of the army
# is placed on the free tiles closest to its Boss, as on a random map. The same rules as the map generator hold:
# mud is level 0 and (SMOOTH_ELEVATION) neighbouring tiles differ by at most 1 level.
MAP_KEY_PATTERN: Final[str] = r"[a-z0-9_]+"  # a map's "key": what the web client sends to start a game on it
MAP_KEY_MAX_LENGTH: Final[int] = 64
MAP_NO_START: Final[str] = "."

# ====================================================================== unit keys ("key" in units.json)
UNIT_BOSS: Final[str] = "boss"
UNIT_BIG_RAT: Final[str] = "big_rat"
UNIT_PEASANT: Final[str] = "peasant"
UNIT_ARCHER: Final[str] = "archer"

# ====================================================================== unit data defaults (units.json)
DEFAULT_ATTACK_RANGE: Final[int] = 1
DEFAULT_MOVE_PENALTY: Final[int] = 0
MELEE_RANGE: Final[int] = 1  # attack_range > MELEE_RANGE = ranged unit

# ====================================================================== rules (read by the Calculation Engine)
# Movement: energy per tile; a unit's move_penalty is added to every step.
EN_NT: Final[int] = 2  # normal terrain
EN_DT: Final[int] = 3  # difficult terrain
EN_MU: Final[int] = 2  # extra per elevation level gained (uphill)
EN_MD_NORMAL: Final[int] = 2  # moving downhill into normal terrain
EN_MD_DIFFICULT: Final[int] = 5  # moving downhill into difficult terrain (2 + 3 penalty)
DIFFICULT_TERRAINS: Final[frozenset[str]] = frozenset({"mud"})  # TerrainType values that cost EN_DT / EN_MD_DIFFICULT

# Combat (docs/game_mechanics.md, section numbers in brackets).
# [2] Momentum = ATK + ELEVATION_COEF * ATK * Elevation_Modifier
# Damage bonus per elevation level: 0.3 = +30% ATK per level above the target, -30% per level below.
# Change this one number to rebalance height. Used exactly (0.3 -> 3/10), so no float rounding errors.
ELEVATION_COEF: Final[float] = 0.3
# [3] RP damage multiplier by distance, only for ranged units. Farther = cannot attack.
RANGE_DISSIPATION: Final[Mapping[int, float]] = MappingProxyType({1: 0.5, 2: 1.0, 3: 0.8, 4: 0.8})
# [4] Effective DEF = floor(DEF / divisor) on these terrains (TerrainType value -> divisor); others: DEF
TERRAIN_DEFENSE_DIVISOR: Final[Mapping[str, int]] = MappingProxyType({"mud": 2})
MIN_DAMAGE: Final[int] = 1  # [5] every hit deals at least 1
ALLOW_BLOCK: Final[bool] = False  # [5] if True, floor(Base_Damage - DEF) <= 0 deals 0 and applies no effects

# [6] On-hit effects.
VENOM_DURATION: Final[int] = 5  # rounds; one stack per attacker (re-hit refreshes it), every stack ticks
VENOM_ATK_DIVISOR: Final[int] = 2  # Venom damage per round = max(1, ATK // VENOM_ATK_DIVISOR)
ACID_ATK_DIVISOR: Final[int] = 10  # Acid DEF shred = max(1, ATK // 10)
MIN_EFFECT_MAGNITUDE: Final[int] = 1  # the "max(1, ...)" above

# Energy.
STARTING_ENERGY: Final[int] = 0  # D6: units start empty and regenerate at turn start

# Score of a board for one player (CalculationEngine.score), used by bots to compare moves. Higher = better.
SCORE_PER_MISSING_HP: Final[int] = 1  # per HP an opponent's unit (not a Boss) has lost
SCORE_PER_MISSING_BOSS_HP: Final[int] = 2  # per HP an opponent's Boss has lost
SCORE_PER_ELEVATION_LEVEL: Final[int] = 0  # per level above the ground each of my units stands on
SCORE_PER_KILL: Final[int] = 10  # extra per opponent's unit that has fallen (killed, or its Boss died)

# ====================================================================== bot (beastborn/control/bot.py)
BOT_SEARCH_DEPTH: Final[int] = 10  # unit turns the bot searches ahead (one ply = one whole unit turn)
AI_MAX_RETURNED_COMMANDS: Final[int | None] = 2  # find_all_possible_actions returns only the best N (None = all)
BOT_WORKERS: Final[int | None] = None  # processes for one bot search: None = all CPU cores, 1 = no extra processes
BOT_WIN_SCORE: Final[int] = 1_000_000  # search value of a won game (a lost one = minus this); far above any score
MAX_BOTS: Final[int] = 1  # bots per game
BOT_NAME_TEMPLATE: Final[str] = "Player {number} (Bot)"  # number = index + 1

# ====================================================================== AI (control/ai_find_action_strategy.py)
# A small tinygrad network rates the board after each possible action; the bot's strategy lists actions best first.
# Input planes, [channel, y, x]. "My" = the player who chooses the action. One identity plane per unit type
# (1.0 where such a unit stands); a unit whose key is not one of these (and that is not a Boss) has no identity plane.
# HP and energy: current / max. Venom: remaining rounds of all its Venom stacks / VENOM_DURATION.
# Enemy planes are my planes + CH_ENEMY_OFFSET, so swapping the two sides is one fixed permutation.
CH_ELEVATION: Final[int] = 0  # elevation / MAX_ELEVATION
CH_DIFFICULT: Final[int] = 1  # 1.0 on DIFFICULT_TERRAINS
CH_MY_RAT: Final[int] = 2
CH_MY_PEASANT: Final[int] = 3
CH_MY_ARCHER: Final[int] = 4
CH_MY_BOSS: Final[int] = 5
CH_MY_HP: Final[int] = 6
CH_MY_ENERGY: Final[int] = 7
CH_MY_VENOM: Final[int] = 8
CH_ENEMY_OFFSET: Final[int] = 7  # = the number of planes per side
CH_ENEMY_RAT: Final[int] = CH_MY_RAT + CH_ENEMY_OFFSET  # 9
CH_ENEMY_PEASANT: Final[int] = CH_MY_PEASANT + CH_ENEMY_OFFSET  # 10
CH_ENEMY_ARCHER: Final[int] = CH_MY_ARCHER + CH_ENEMY_OFFSET  # 11
CH_ENEMY_BOSS: Final[int] = CH_MY_BOSS + CH_ENEMY_OFFSET  # 12
CH_ENEMY_HP: Final[int] = CH_MY_HP + CH_ENEMY_OFFSET  # 13
CH_ENEMY_ENERGY: Final[int] = CH_MY_ENERGY + CH_ENEMY_OFFSET  # 14
CH_ENEMY_VENOM: Final[int] = CH_MY_VENOM + CH_ENEMY_OFFSET  # 15
AI_CHANNELS: Final[int] = CH_ENEMY_VENOM + 1  # 16: terrain (2) + my planes (7) + enemy planes (7)
# Time is not a plane: one number, unit turns not over yet / the game's turn limit (1.0 = all the time, 0.0 = the sand
# has run out; 1.0 in a game without a limit), joins the flattened board features at the hidden layer.
AI_TIME_INPUTS: Final[int] = 1
# Unit key -> my identity plane (the enemy's = + CH_ENEMY_OFFSET). A Boss (``is_boss``) always uses CH_MY_BOSS.
AI_UNIT_CHANNELS: Final[Mapping[str, int]] = MappingProxyType({
    UNIT_BIG_RAT: CH_MY_RAT, UNIT_PEASANT: CH_MY_PEASANT, UNIT_ARCHER: CH_MY_ARCHER, UNIT_BOSS: CH_MY_BOSS,
})
AI_FILTERS: Final[int] = 32  # filters of every 3x3 convolution
AI_BLOCKS: Final[int] = 3  # residual blocks
# AfterstateNet activation of a new network: LeakyReLU, x for x > 0, AI_LEAKY_SLOPE * x below. Unlike ReLU (slope 0) a
# unit that is "off" still passes a small gradient, so it cannot die for good. The slope is saved in the weights file;
# older files (none saved) run with slope 0 = ReLU, as they were trained.
AI_LEAKY_SLOPE: Final[float] = 0.01
AI_SCORE_SCALE: Final[int] = 100  # value of an afterstate = score difference / AI_SCORE_SCALE + network
AI_WIN_REWARD: Final[float] = 5.0  # training reward for a won game (minus this for a lost one)
# training: the learner's Boss fell because MAX_GAME_TURNS ran out: half a lost game, so it rushes to end the fight
AI_TIMEOUT_REWARD: Final[float] = -AI_WIN_REWARD / 2
AI_GAMMA: Final[float] = 0.98  # discount of the next afterstate's value (low = only rewards a few turns away count)
AI_EPSILON: Final[float] = 0.05
# training: Top-K temperature in two Cosine Annealing steps (tools/train_ai_bot.py, ``cosine_annealing_temperature``):
# 1. per game: the game's max temperature, from AI_TEMPERATURE_MAX down to AI_TEMPERATURE_MIN over a cycle of
#    AI_TEMPERATURE_CYCLE_EPOCHS epochs, then a warm restart; 2. inside the game: from that max down to 0 over
#    MAX_GAME_TURNS unit turns. Values differ by ~0.04-0.07 between the best 3 moves: 0.5 = nearly uniform, 0.01 = greedy.
AI_TEMPERATURE_MIN: Final[float] = 0.000001  # least randomness, reached at the end of a cycle
AI_TEMPERATURE_MAX: Final[float] = 1.0  # most randomness, at the start of every cycle (after each warm restart)
AI_TEMPERATURE_CYCLE_EPOCHS: Final[int] = 500  # epochs in one cycle: 1 = full cycle every epoch, 10 = one over 10
AI_LEARNING_RATE: Final[float] = 1e-3  # Adam
AI_MEMORY_SIZE: Final[int] = 300_000  # replay memory (transitions)
AI_BATCH_SIZE: Final[int] = 128  # transitions per training step
AI_TRANSITIONS_PER_TRAIN_STEP: Final[int] = 4  # training: one train_step per N transitions a finished game stored
AI_STEP_COST: Final[float] = 0.04  # training: reward taken off every learner turn (= 1 HP of score): be quick
AI_PROGRESS_REWARD: Final[float] = 0.02  # training: x how much closer (0..1 of width + height) a unit got to the enemy Boss
AI_HILL_REWARD: Final[float] = 0.01  # training: per elevation level under each of my units, every learner turn
AI_SWAMP_REWARD: Final[float] = -0.01  # training: per unit of mine on difficult terrain (mud), every learner turn
AI_WARMUP_MEMORY: Final[int] = 1_000  # training with --load: no train_step until the memory holds this many transitions

# Proportional Top-K Sampling (AIFindActionStrategy.choose): the move is drawn from the best AI_TOP_K actions with
# softmax(value / temperature) weights. Real games: plain softmax (temperature 1.0). Training: the temperature is
# annealed (AI_TEMPERATURE_*). AI_TOP_K = 1 = always the best action (the old greedy play).
AI_TOP_K: Final[int] = 50

AI_MIN_BATCH: Final[int] = 16  # network calls are padded to 16, 32, 64, ... so only a few shapes get compiled
AI_WEIGHTS_FILE: Final[Path] = PACKAGE_DIR / "data" / "ai_bot.safetensors"
# The "adventure" bot: trained only on the hand-made maps of maps.json (tools/train_ai_bot.py --adventure); its
# opponent file is ai_bot.adventure.opponent.safetensors, next to it.
AI_ADVENTURE_WEIGHTS_FILE: Final[Path] = PACKAGE_DIR / "data" / "ai_bot.adventure.safetensors"
# tools/train_ai_bot.py: every second training game is played against this fixed AI (the TRAINING_CHALLENGER, always
# its best action) instead of the opponent that gets the learner's weights after every epoch.
# AI_TRAINING_CHALLENGER: Final[Path] = PACKAGE_DIR / "data" / "ai_bot.safetensors.good1"
AI_TRAINING_CHALLENGER: Final[Path | None] = None  # None = no challenger: every game against the opponent

# ====================================================================== AI benchmark (tools/eval_ai_bot.py)
# The defaults of tools/eval_ai_bot.py, also used by tools/train_monitor.py: every BENCHMARK_EVERY_EPOCHS training
# epochs it plays a benchmark of the newest weights (AI_WEIGHTS_FILE) against an opponent that does not change.
BENCHMARK_EVERY_EPOCHS: Final[int] = 2  # train_monitor.py: a benchmark after epoch 10, 20, 30...
BENCHMARK_GAMES: Final[int] = 100  # games per benchmark
BENCHMARK_OPPONENT: Final[str] = "ai"  # "random" (a random legal turn) or "ai" (BENCHMARK_OPPONENT_WEIGHTS)
BENCHMARK_OPPONENT_WEIGHTS: Final[Path] = PACKAGE_DIR / "data" / "ai_bot.safetensors.good7.20261129"
# tools/train_monitor.py: the AI its benchmarks are played against (always "ai", shown in the Benchmarks panel)
TRAIN_MONITOR_BENCHMARK_AI: Final[Path] = PACKAGE_DIR / "data" / "ai_bot.safetensors.good7.20261129"
BENCHMARK_MAP_SEED: Final[int] = 1  # seed of the first map (game i uses BENCHMARK_MAP_SEED + i)
BENCHMARK_SEED: Final[int] = 1  # seed of the random choices (Top-K sampling, random opponent, ties)

# ====================================================================== ui
LOG_HISTORY: Final[int] = 200  # log lines kept by Interaction
LOG_LINES: Final[int] = 50  # log lines sent to the browser

# ====================================================================== web server
LOG_FORMAT: Final[str] = "%(asctime)s %(levelname)s %(name)s: %(message)s"  # server console (e.g. bot searches)
DEFAULT_HOST: Final[str] = "127.0.0.1"
DEFAULT_PORT: Final[int] = 8000
STATIC_URL_PATH: Final[str] = "/static"
INDEX_FILE: Final[str] = "index.html"
SESSIONS_KEY: Final[str] = "beastborn.sessions"  # Flask app.extensions key
STATIC_MAX_AGE_SECONDS: Final[int] = 24 * 60 * 60  # browsers reuse a /static file this long without asking again
WERKZEUG_LOGGER: Final[str] = "werkzeug"  # request log of the development server (python main.py)
DEFAULT_TTL_SECONDS: Final[int] = 30 * 60  # idle time before a game expires
DEFAULT_MAX_SESSIONS: Final[int] = 100  # games kept in memory at once
ENV_SESSION_TTL: Final[str] = "BEASTBORN_SESSION_TTL"
ENV_MAX_GAMES: Final[str] = "BEASTBORN_MAX_GAMES"
GAME_NOT_FOUND: Final[str] = "Game not found or expired"

# ====================================================================== Hall of Fame (beastborn/ui/web/hall_of_fame.py)
# Players who beat the bot on a hand-made map. The file lives outside the code (in the user's home folder), so a new
# version of the game never overwrites it; the environment variable below can point it somewhere else.
ENV_HOF_FILE: Final[str] = "BEASTBORN_HOF_FILE"
HOF_DIR_NAME: Final[str] = ".beastborn"  # ~/.beastborn/
HOF_FILE_NAME: Final[str] = "hof.json"
HOF_NAME_MAX_LENGTH: Final[int] = 20  # characters of a player's name
HOF_DATE_FORMAT: Final[str] = "%Y-%m-%d %H:%M"  # server's local time
HOF_DEFAULT_ENTRY: Final[Mapping[str, object]] = MappingProxyType({  # the first record of a new Hall of Fame
    "name": "Capitan Pump",
    "points": 1,
    "date": "1999-05-05 12:00",
    "map": "Król wzgórza",
    "map_key": "king_of_the_hill",
})

# ====================================================================== web assets (tools/fetch_assets.py)
CDN: Final[str] = "https://cdn.jsdelivr.net/npm"
JQUERY_VERSION: Final[str] = "3.7.1"
BOOTSTRAP_VERSION: Final[str] = "5.3.3"
BOOTSTRAP_ICONS_VERSION: Final[str] = "1.11.3"
GAME_ICONS_VERSION: Final[str] = "1.2.4"
ZZFX_VERSION: Final[str] = "1.4.0"
PIXELIFY_VERSION: Final[str] = "5.3.0"  # @fontsource/pixelify-sans: the page's pixel font (Google Font, SIL OFL 1.1)

# target file (relative to STATIC_DIR) -> download URL
VENDOR_FILES: Final[Mapping[str, str]] = MappingProxyType({
    f"vendor/jquery/jquery-{JQUERY_VERSION}.min.js": f"{CDN}/jquery@{JQUERY_VERSION}/dist/jquery.min.js",
    "vendor/bootstrap/bootstrap.min.css": f"{CDN}/bootstrap@{BOOTSTRAP_VERSION}/dist/css/bootstrap.min.css",
    "vendor/bootstrap/bootstrap.bundle.min.js": f"{CDN}/bootstrap@{BOOTSTRAP_VERSION}/dist/js/bootstrap.bundle.min.js",
    "vendor/bootstrap-icons/bootstrap-icons.min.css":
        f"{CDN}/bootstrap-icons@{BOOTSTRAP_ICONS_VERSION}/font/bootstrap-icons.min.css",
    "vendor/bootstrap-icons/fonts/bootstrap-icons.woff2":
        f"{CDN}/bootstrap-icons@{BOOTSTRAP_ICONS_VERSION}/font/fonts/bootstrap-icons.woff2",
    "vendor/bootstrap-icons/fonts/bootstrap-icons.woff":
        f"{CDN}/bootstrap-icons@{BOOTSTRAP_ICONS_VERSION}/font/fonts/bootstrap-icons.woff",
    "vendor/zzfx/ZzFX.js": f"{CDN}/zzfx@{ZZFX_VERSION}/ZzFX.js",
    **{
        f"vendor/pixelify-sans/pixelify-sans-{subset}-{weight}-normal.woff2":
            f"{CDN}/@fontsource/pixelify-sans@{PIXELIFY_VERSION}/files/pixelify-sans-{subset}-{weight}-normal.woff2"
        for subset in ("latin", "latin-ext") for weight in (400, 700)
    },
    "vendor/pixelify-sans/OFL.txt": f"{CDN}/@fontsource/pixelify-sans@{PIXELIFY_VERSION}/LICENSE",
})
GAME_ICONS_JSON: Final[str] = f"{CDN}/@iconify-json/game-icons@{GAME_ICONS_VERSION}/icons.json"
GAME_ICONS_DEFAULT_SIZE: Final[int] = 512
DOWNLOAD_TIMEOUT_SECONDS: Final[int] = 60

# target file (relative to STATIC_DIR) -> (game-icons name, author); licence CC BY 3.0, see static/CREDITS.md
ICON_FILES: Final[Mapping[str, tuple[str, str]]] = MappingProxyType({
    f"img/units/{UNIT_BOSS}.svg": ("ogre", "Delapouite"),
    f"img/units/{UNIT_BIG_RAT}.svg": ("rat", "Delapouite"),
    f"img/units/{UNIT_PEASANT}.svg": ("farmer", "Delapouite"),
    f"img/units/{UNIT_ARCHER}.svg": ("archer", "Delapouite"),
    "img/terrain/grass.svg": ("grass", "Delapouite"),
    "img/terrain/swamp.svg": ("swamp", "Delapouite"),
    "img/terrain/hills.svg": ("hills", "Delapouite"),
    "img/effects/venom.svg": ("poison-bottle", "Lorc"),
    "img/effects/acid.svg": ("acid", "Sbed"),
})
