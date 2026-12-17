# AIBot: a Minecraft bot built on three families of AI algorithms

A Minecraft 1.20.4 bot written in Python. Mineflayer, a Node.js library, does the low-level
work: it connects to the game, moves the bot and digs blocks. Every decision is made by
algorithms written in this project:

| Family | Where | What it does in the game |
|---|---|---|
| **Search** | `ai/search.py` | A\*, BFS and Greedy best-first find a path in the 3D block grid. The bot can walk, jump up one block, drop down, and optionally dig through blocks. |
| **Logic / symbolic** | `ai/logic.py` | A knowledge base of crafting rules. **Backward chaining** turns a goal such as `wooden_pickaxe` into a goal tree and a plan. **Forward chaining** fires reactive rules (night, low health, hostile mob nearby, hunger). |
| **Metaheuristics** | `ai/metaheuristics.py` | A **genetic algorithm** and **simulated annealing** choose the order in which to visit resource blocks (a TSP-like problem), compared with the greedy nearest-neighbour order. |

```
 chat "goal stone_pickaxe"
        │
        ▼
 backward chaining (KB of rules) ──► goal tree ──► plan: gather log ×3, craft planks, ...
        │                                              │
        │                 gather step: GA / SA choose the visiting order of the blocks
        │                 every move:  A* in the 3D grid (scan of the world)
        ▼                                              ▼
 forward chaining every second            bot/helpers.js (Mineflayer): walk, dig, craft
 (night? low health? mob?) ──► flee / attack / eat
                                                       │
                          dashboard on http://localhost:3000 + CSV files in stats/
```

## Project layout

```
ai/world.py           3D grid model (scan of the game, or synthetic terrain)
ai/search.py          A*, BFS, Greedy best-first + PathProblem (states, moves, costs, heuristic)
ai/logic.py           knowledge base, backward chaining planner, forward chaining rules
ai/metaheuristics.py  greedy order, genetic algorithm, simulated annealing, brute force
ai/stats.py           CSV logging
bot/agent.py          the agent: chat commands, plan execution, reactive loop
bot/helpers.js        low-level Mineflayer actions (scan, follow path, dig, craft, eat, flee)
dashboard/            Flask server + web page (live goal tree, search map, GA curves)
simulate.py           offline experiments (no game needed) -> stats/*.csv
charts.py             stats/*.csv -> stats/charts/*.png for the report
tests/test_ai.py      unit tests of the algorithms
```

## Installation (once)

You need Python 3.10 or newer and Node.js 18 or newer (`node -v`).

```bash
cd ~/programing/minecraft-ai-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

The first time the bot starts, the `javascript` bridge downloads `mineflayer` with npm
automatically, which takes about a minute.

## Running the bot

1. Start Minecraft **Java 1.20.4** from TLauncher and open a single-player world.
2. Press Esc, choose **Open to LAN**, then **Start LAN World**. The chat shows a message
   such as `Local game hosted on port 41234`. Write that port down, because it changes every time.
3. Start the bot with that port:

```bash
source .venv/bin/activate
python main.py --port 41234
```

4. Open the dashboard at **http://localhost:3000**.
5. Press `T` in the game and type commands in the chat. You can also type the same commands in the
   box at the top of the dashboard.

| Command | Effect |
|---|---|
| `help` | list the commands |
| `goal wooden_pickaxe` | backward chaining, then the bot gathers and crafts everything itself |
| `goal stick 8` | same, for 8 sticks |
| `plan stone_pickaxe` | only shows the goal tree and plan, without executing it |
| `goto 120 64 -30` | A\* path to these coordinates (`goto x y z bfs` or `greedy` to use another algorithm) |
| `come` | the bot comes to you |
| `compare astar bfs greedy` | runs the three algorithms on the same map and target, with no movement. The target is the last `goto`, or a random spot 20 to 30 blocks away. You can also pass one: `compare astar bfs greedy 100 64 20` |
| `tour` | GA vs SA vs greedy on the nearest 12 trees, with no movement |
| `inv` | inventory |
| `stop` | stops everything immediately |

Items the knowledge base knows: `log, planks, stick, crafting_table, wooden_pickaxe, wooden_axe,
wooden_sword, wooden_shovel, cobblestone, stone_pickaxe, stone_axe, stone_sword, furnace,
coal, torch, chest`.

**Tips for the demo:** use a world with trees near the spawn point, and give the bot
some space. If the bot dies, it respawns and you can repeat the command.

## Offline experiments (for the report)

```bash
python simulate.py              # benchmarks on synthetic terrains -> stats/*.csv
python charts.py                # -> stats/charts/*.png
python simulate.py --dashboard  # also shows an example on the dashboard (backup demo without the game)
python -m pytest -q             # unit tests
```

CSV files in `stats/`:

| File | Content |
|---|---|
| `search_runs.csv` | each search: algorithm, nodes expanded, path length, cost, time (`source` = live / compare / sim) |
| `dig_runs.csv` | A\* with and without digging allowed |
| `tour_runs.csv` | tour length and time of greedy / GA / SA / exact |
| `ga_curve_*.csv`, `sa_curve_*.csv` | fitness curve per generation / temperature step |
| `ga_params.csv` | GA parameter study (population size × mutation rate) |
| `plans.csv` | plan length before and after optimisation |

## How each part works (for the oral presentation)

### 1. Search (`ai/search.py`)
- **State** = position of the bot's feet `(x, y, z)`. **Actions** = move to one of the 4 neighbours
  on the same level, jump up one block, or drop down 1 to 3 blocks. With `allow_dig`, the bot can also
  break blocks in the way.
- **Cost**: 1 per move, +0.5 for a jump, +0.5 per extra block dropped, +4 per block broken.
- **Heuristic** `h = |dx| + |dz|` (Manhattan distance on the ground). It is admissible because every
  move changes x or z by exactly 1 and costs at least 1, so A\* returns an optimal path.
- **BFS** ignores costs: it finds the path with the fewest moves but expands many more nodes.
  **Greedy** uses only `h`: it is very fast but its paths are longer.
- The world is scanned once into a grid of codes (air / solid / undiggable / liquid) and the search
  runs on that snapshot. If the bot gets stuck it scans and plans again.

Typical results (`simulate.py`, 55 random paths on 72×72 terrains):

| | nodes expanded | path cost | time |
|---|---|---|---|
| A\* | 470 | **52.0** (optimal) | 13 ms |
| BFS | 2555 | 55.1 | 63 ms |
| Greedy | **51** | 55.9 | **1.5 ms** |

### 2. Logic (`ai/logic.py`)
- Each rule is a Horn clause, for example
  `have(planks,3) ∧ have(stick,2) ∧ near(crafting_table) ⇒ have(wooden_pickaxe,1)`.
- **Backward chaining**: to prove `have(X)`, either X is already in the inventory (a fact), or we find
  the rule that concludes X and prove each premise recursively. The recursion is the **goal tree**
  (an AND tree) and its post-order traversal is the **plan**. The planner keeps a virtual inventory
  so that leftover items, such as 4 planks from 1 log, are reused.
- **Plan optimisation**: repeated steps are merged (`gather log ×1` three times becomes `gather log ×3`),
  so the bot visits the forest once: 9 → 5 steps for a wooden pickaxe.
- **Forward chaining**: facts observed every second (`time_night`, `hostile_near`, `health_low`,
  `hungry`, `has_food`) → rules fire until nothing new can be derived (fixpoint) → actions
  `flee` > `attack` > `eat` > `pause` > `warn_night`. The rules are ordered so that a fact is
  derived before any rule that tests `not` that fact (stratified negation).

### 3. Metaheuristics (`ai/metaheuristics.py`)
- Problem: visit N blocks starting from the bot. There are N! orders (479 million for N = 12).
- **Greedy**: always go to the nearest block. It is fast but often far from the best order.
- **Genetic algorithm**: a chromosome is a permutation of the blocks and fitness is the tour length.
  It uses tournament selection, order crossover (OX), swap or reversal mutation, and elitism.
- **Simulated annealing**: one solution and a random swap or reversal at each step. A worse solution
  is accepted with probability `e^(−Δ/T)`, and T decreases geometrically.
- Results: GA and SA are 5 to 9 % shorter than greedy, and match the exact optimum for N ≤ 8.

## Troubleshooting
- **`ECONNREFUSED`**: the LAN port is wrong or the world is no longer open to LAN.
- **The bot is kicked for "outdated client"**: the world must be 1.20.4. Use `--version` otherwise.
- **The first start is slow**: npm is installing mineflayer. Wait for "spawned in the world".
- **Crafting times out with "updateSlot:0"**: the server answered too slowly. The bot already crafts
  one item at a time and retries; run the command again if it still fails.
- **Port 3000 is already in use**: `python main.py --port 41234 --web 3001`.
