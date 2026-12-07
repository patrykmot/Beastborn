# Beastborn story
Long, long ago, there was a vast and peaceful land called Mysteria, where people lived happily beside great lakes and deep forests. One day, a giant ogre named Kali grew hungry and stomped out of the dark woods. He snatched a village girl named Jenny and carried her back to his lair. Only Sir Konrad can rescue Jenny from the big bad ogre. Will you help him?

# Introduction
This is turn-based tactics for two: player vs player (hot-seat) or player vs Kali (AI bot), you will fine of pre created or random maps.
In each turn you need to make a move one of your unit, and take down the other boss.

## Rules
* Each unit got attack, defence, energy and health.
* Watch out for terrain, grass is neutral, swamp will make you slow and weak, hills will give you boost for attack.
* Have fun, learn it, and figure it out best tactics to win it all!
* Be sure your Boss Sir Konrad is safe, if he goes down game is over.
* **Combat has zero randomness.** What happens depends only on energy, position and unit stats. So deep tactics matter!

![img.png](docs/pic/img_101.png)

## Run
Download the source code, install Python 3.12+ and run in a console:
```bash
python -m venv venv
venv\Scripts\activate            # Windows  (Linux/macOS: source venv/bin/activate)
pip install -r requirements.txt

python main.py                   # then open http://127.0.0.1:8000 in browser
```
Playing against the bot (Kali) also needs `clang` on the PATH, because tinygrad compiles the AI network with it.
Windows: install LLVM (`winget install LLVM.LLVM`) or set the `CC` environment variable to the path of clang.

# Technical side

## 1. Technologies used
* **Python 3.12+** - the whole game logic (rules engine, state machine, bot).
* **Flask** + **pydantic** - web server and JSON API; games live in server memory.
* **jQuery**, **Bootstrap**, **Bootstrap Icons**, **ZzFX** (sound effects) - browser client.
* **tinygrad** + **numpy** - the neural network of the bot (weights stored as `.safetensors`).
* **tkinter** - desktop tools: training monitor and balance report.
* **pytest** - tests; **GitHub Actions** - auto deploy to **PythonAnywhere** on push to `main`.

## 2. Reinforcement learning AI
Kali (the bot) has two parts:
* **Alpha-beta search (actually not used, so moves are pure network output)** - looks 10 unit turns ahead (`BOT_SEARCH_DEPTH`) on all CPU cores.
* **Neural network** - there are too many moves to check them all, so the network ranks every possible move of the
  active unit and the search goes deeper only into the best 2 (`AI_MAX_RETURNED_COMMANDS`).

Value of a move = **score right after the move + network's guess how the score will still change later**.
The score is known exactly (HP lost by enemy units, Boss HP counts more, bonus per kill); the network's job is to
see what the score cannot see yet, e.g. a walk now that gives a big hit two turns later.

**Where the intelligence comes from:** only from games the bot played against itself. No human games, no hand-written
tactics. Everything it knows is in the weights files:
* `beastborn/data/ai_bot.safetensors` - general bot, trained on random maps,
* `beastborn/data/ai_bot.adventure.safetensors` - adventure bot, trained on the hand-made maps (used on them in game).

**How training works** (Q-learning on afterstates, self-play):
1. The learner plays many 10x10 games against an opponent (a frozen copy of itself, updated after every epoch);
   sides swap so it learns both.
2. Sometimes it plays a random move instead of the best one, to try new tactics. How often is set by the
   temperature, and **Cosine Annealing with Warm Restarts was the key to good training**: each cycle starts with a high
   temperature (many random moves, wide exploration) and falls along a cosine towards 0 (only the best moves), then
   jumps back up (warm restart). So the bot keeps searching for better ways to maximize its score instead of getting
   stuck in a local maximum, one tactic that is "good enough". Inside each game the temperature falls to 0 as well.
3. After every move it gets a reward: score change, minus a small cost per turn (be quick), plus a bit for getting
   closer to the enemy Boss and for hills; +/- a big reward for win / loss; a time-out counts as half a loss.
4. Learning: target = reward + gamma x network(next board), gamma = 0.98. The network is moved towards the target
   (MSE loss, Adam optimizer) on random batches of remembered moves.

![Network topology](docs/pic/network_topology.jpg)

`network_topology.jpg` - the network (`AfterstateNet`, a small ResNet). The game field is always 10x10. Input: the
board after the move as 16 planes of 10x10 (terrain, unit types, HP, energy, venom - for both sides). A 3x3
convolution with 32 filters and 3 residual blocks (two 3x3 convolutions + skip connection each) read the board; a 1x1
head reduces it to 2 planes (200 values), which are flattened and joined with the **turns left** (201 values, so the
bot knows when it must hurry). A hidden layer of 128 units gives one number: the expected future score change.
All activations are LeakyReLU, so neurons cannot "die" during training.

## 3. How to run training
From the project root (`clang` needed, see Run):
```bash
python tools/train_ai_bot.py --games 100 --epochs 500 --seed 5                                   # new network
python tools/train_ai_bot.py --games 100 --epochs 50 --seed 3 --load beastborn/data/ai_bot.safetensors   # continue
python tools/train_ai_bot.py --adventure --games 91 --epochs 500 --seed 5                        # adventure bot
```
* `--games` = games per epoch, `--epochs` = number of epochs; after each epoch the opponent gets the learner's weights.
* Weights are saved every 10 games, at the end and on Ctrl+C; the last log line tells how to continue.
* Output: `train_ai_bot.log` (log), `.csv` (stats per epoch), `.bgn` (all games). Do not run two trainings at once.
* IntelliJ / PyCharm run configurations: `train_ai_bot`, `train_ai_bot NEW AI`, `train_ai_bot ADVENTURE`.

## 4. How to run monitoring
Start it in a second console while training runs (same folder as the training):
```bash
python tools/train_monitor.py          # finds train_ai_bot.csv and .bgn by itself
```
* **Training** tab - live charts per epoch: wins / losses / time-outs, turns, score, loss, temperature.
  Every few epochs it plays a **benchmark** against a fixed bot (`TRAIN_MONITOR_BENCHMARK_AI`) - the real progress.
* **Games** tab - replay any training game step by step (arrows, Space = play / pause).
* **Network** tab - health of the network: weights, dead neurons, output spread.
