# AIBot: how the bot really works

This guide explains the whole project: what problem the bot solves, how the parts are connected, how
each algorithm works, what the results mean, and what a professor is likely to ask. Every section
names the file and function to open if you want to read the real code.

---

## 1. The problem in one paragraph

We want a Minecraft bot that reaches a goal by itself. When a player types `goal wooden_pickaxe`, the
bot must find out which items it needs (wood, planks, sticks, a crafting table). It must then find the
trees, decide in which order to visit them, walk there without getting stuck, chop the wood and craft
everything. While it works it must also react to danger: night, hostile mobs, low health and hunger.

Each of these sub-problems is solved by a different family of AI:

| Sub-problem | Question | AI family | Algorithms |
|---|---|---|---|
| Moving in the world | "How do I get from here to there?" | **Search** | A\*, BFS, Greedy best-first |
| Knowing what to do | "What do I need to make a pickaxe?" | **Logic / symbolic** | Backward chaining on a knowledge base |
| Reacting | "A zombie is close and I'm hurt, so what now?" | **Logic / symbolic** | Forward chaining on rules |
| Being efficient | "In which order should I visit the 10 trees?" | **Metaheuristics** | Genetic algorithm, simulated annealing, compared with greedy |

---

## 2. Architecture: brain in Python, muscles in JavaScript

```
                    Minecraft 1.20.4 (your world, opened to LAN)
                                   ▲
                                   │ network protocol
                                   ▼
   ┌──────────────── Node.js ────────────────┐
   │ Mineflayer (library that plays the game) │
   │ bot/helpers.js  ("muscles")              │  scan blocks, walk a path, dig, craft,
   │                                          │  place a table, eat, attack, flee
   └──────────────────▲───────────────────────┘
                      │  `javascript` bridge (Python calls JS functions, data as JSON)
   ┌──────────────────┴─────── Python ("brain") ──────────────────────────────┐
   │ bot/agent.py         the agent: chat commands, plan execution, reactive loop│
   │ ai/search.py         A*, BFS, Greedy                                       │
   │ ai/logic.py          knowledge base, backward + forward chaining           │
   │ ai/metaheuristics.py greedy order, GA, simulated annealing, brute force    │
   │ ai/world.py          the 3D grid model of the world                        │
   │ ai/stats.py          CSV logging                                           │
   │ dashboard/           Flask web server on http://localhost:3000             │
   └────────────────────────────────────────────────────────────────────────────┘
```

**Why two languages?** Mineflayer is the best library for controlling a Minecraft player, and it is
written in JavaScript. The course is about algorithms, so all the decisions are written in Python, where
they are easy to read and test. JavaScript only does the work that must happen every game tick (1/20 s),
such as holding the "forward" key or aiming at a block.

**Important:** we do *not* use `mineflayer-pathfinder`. The path is computed by our own A\* in Python, and
`helpers.js` only walks from one waypoint to the next.

### Data flow of one command, `goal wooden_pickaxe`

1. The chat message arrives in `Agent._register_events → on_chat` and goes into a queue. A worker thread
   runs it, so the bot keeps listening to chat in the meantime.
2. `Agent.achieve` reads the inventory and calls the **backward chaining planner**, which returns a goal
   tree and a plan. The plan is shortened with `optimize_plan`.
3. For each `gather` step, `Agent.gather` finds the matching blocks nearby. The **GA / SA** then choose the
   visiting order (`Agent.optimise_order`).
4. For each block to visit, `Agent.goto` scans the area into a 3D grid, runs **A\***, and sends the path to
   `helpers.followPath`, which walks it.
5. The bot digs the block (`helpers.digBlock`) and picks up the item that drops.
6. For each `craft` step, `Agent.craft` goes to a crafting table, or places one, and crafts.
7. **In parallel**, `Agent._reactive_loop` runs **forward chaining** every second. If a rule concludes
   `flee`, `attack` or `eat`, it interrupts the current path, acts, and then the plan continues.
8. Every result is written to the dashboard state and to CSV files in `stats/`.

---

## 3. The world model (`ai/world.py`)

A* cannot search the real game directly, because each `blockAt` call through the bridge is too slow.
So before searching we **scan a box** around the bot and the target, in a single JS call
(`helpers.scan`), and store it as a string with one character per block:

| Code | Meaning | Examples |
|---|---|---|
| `0` | passable: the bot can be inside it | air, grass, flowers |
| `1` | solid and diggable: the bot can stand on it or break it | dirt, stone, logs, leaves |
| `2` | solid, never dig | bedrock, fences, sand/gravel (they fall), chests |
| `3` | liquid: never enter it, never dig next to it | water, lava |

Anything outside the box counts as `2`, an obstacle. The box is the bounding box of start and goal plus
10 blocks of margin (8 vertically). A scan of 65×17×65 blocks takes about 0.4 s.

A cell is **standable** if the feet cell and the head cell are passable and the cell below is solid
(`GridWorld.standable`). The bot is 2 blocks tall, which is why both feet and head must be free.

---

## 4. Search (`ai/search.py`)

### 4.1 Formulation as a graph

| Element | Definition in the code |
|---|---|
| **State (node)** | `(x, y, z)`, the position of the bot's feet |
| **Initial state** | the bot's current block (`Agent.start_cell`) |
| **Goal test** | `PathProblem.is_goal`: either exactly the target cell, or the bot's eyes within `reach` blocks of the target block, which is how we get close enough to mine it (reach = 4) |
| **Actions / successors** | `PathProblem.neighbors`, which yields `(next_state, cost, blocks_to_dig)` |
| **Path cost** | sum of the move costs |

**The moves** (for each of the 4 horizontal directions):

| Move | Condition | Cost |
|---|---|---|
| Walk | floor under the next cell is solid, feet + head cells free | 1 |
| Jump up 1 block | next cell is solid, the 3 cells above (our head + their feet/head) free | 1.5 |
| Drop down 1 to 3 blocks | next cells free and there is a floor 1 to 3 blocks lower | 1 + 0.5 per extra block |
| *(if digging is allowed)* walk/jump through a diggable block | the blocks to break are diggable and not next to a liquid | + 4 per block broken |
| *(if digging is allowed)* staircase down | dig 3 cells in front, step one block down | 1.5 + 4 per block |

Digging is only allowed when the bot gathers stone. For a normal `goto`, A\* first tries without
digging and only allows it if no walking path exists.

### 4.2 The heuristic

```
h(n) = |x − x_goal| + |z − z_goal|        (Manhattan distance on the ground)
```

**Why is it admissible (never overestimates)?** Every move changes x or z by exactly 1, and every move
costs at least 1. So reaching the goal needs at least `|dx| + |dz|` moves, which cost at least
`|dx| + |dz|`. Because `h` is admissible and also consistent, **A\* always returns an optimal path**.
When the goal is "be within `reach` of a block", we use `max(0, horizontal_distance − reach)`, which is
also admissible.

### 4.3 The three algorithms

All three have the same interface (`astar`, `bfs`, `greedy`) and return a `SearchResult` with `path`,
`cost`, `expanded` (nodes taken out of the frontier), `generated`, `time_ms` and `explored`. This makes
the comparison fair.

| | Frontier | Order of expansion | Optimal? | Notes |
|---|---|---|---|---|
| **A\*** | priority queue on `f = g + h` | most promising node, counting the cost so far | **yes**, with an admissible h | keeps the best `g` for each node and skips stale queue entries |
| **BFS** | FIFO queue | level by level (number of moves) | optimal in *number of moves*, **not** in cost | ignores costs (jumps, digging) and expands many nodes |
| **Greedy best-first** | priority queue on `h` only | node that *looks* closest to the goal | **no** | very fast, but can take detours |

### 4.4 A worked example

A 6×6 flat area, seen from above. `#` is a wall (x = 2, z = 0..2). S = start (0,0), G = goal (4,0).

```
      x→ 0 1 2 3 4 5
 z=0     S . # . G .
 z=1     . . # . . .
 z=2     . . # . . .
 z=3     . . . . . .
 z=4     . . . . . .
 z=5     . . . . . .
```

The first A\* steps:

| Node | g (cost so far) | h = \|dx\|+\|dz\| | f = g + h |
|---|---|---|---|
| S (0,0) | 0 | 4 | 4 |
| (1,0) | 1 | 3 | 4 → expanded next (lowest f) |
| (0,1) | 1 | 5 | 6 |
| (1,1) | 2 | 4 | 6 |
| … the wall forces a detour, so f grows to 10 along the way around … | | | |

The path found is `S → (1,0) → (1,1) → (1,2) → (1,3) → (2,3) → (3,3) → (4,3) → (4,2) → (4,1) → G`
(10 moves, cost 10).

The real code gives on this exact map:

| Algorithm | Nodes expanded | Path cost |
|---|---|---|
| A\* | 17 | 10 |
| BFS | 32 (almost the whole map) | 10 |
| Greedy | 13 | 10 |

Here all three find the same path because the map is tiny. On real terrain the differences are much
larger (section 7).

### 4.5 From path to movement

`helpers.followPath` receives the list of waypoints. For each waypoint it digs the blocks listed by A\*,
turns towards the centre of the block, and holds "forward", plus "jump" when the waypoint is higher.
If it doesn't reach a waypoint in 4 seconds, it reports `stuck`. `Agent.goto` then **scans again and
re-plans** (up to 4 times). If the target is further than about 110 blocks, `goto` first plans to an
intermediate point, so the scanned box stays small.

---

## 5. Logic / symbolic AI (`ai/logic.py`)

### 5.1 The knowledge base

Each crafting rule is a **Horn clause** (a conjunction of premises implies one conclusion). The class
`Rule` stores it and `Rule.as_clause()` prints it in logic form:

```
have(log,1)                                            ⇒ have(planks,4)
have(planks,2)                                         ⇒ have(stick,4)
have(planks,4)                                         ⇒ have(crafting_table,1)
have(planks,3) ∧ have(stick,2) ∧ near(crafting_table)  ⇒ have(wooden_pickaxe,1)
tool(wooden_pickaxe) ∧ mine(stone|cobblestone)         ⇒ have(cobblestone,1)
have(cobblestone,3) ∧ have(stick,2) ∧ near(crafting_table) ⇒ have(stone_pickaxe,1)
mine(oak_log|birch_log|…)                              ⇒ have(log,1)
```

There are 16 rules in `KB`, for log, planks, stick, crafting_table, the wooden and stone tools,
cobblestone, furnace, coal, torch and chest. "log" and "planks" are generic names: any wood type works
(`generic_name`). A better tool also satisfies a weaker requirement (`TOOL_TIERS`): a stone pickaxe can
do what a wooden one does.

The inventory forms the **facts**: `have(planks, 3)` is true if the bot holds 3 planks.

### 5.2 Backward chaining: from the goal to a plan

`Planner.plan(goal, qty, inventory)` → `(goal_tree, steps)`

Algorithm (`Planner._prove`), starting from the goal `have(item, qty)`:

1. If the virtual inventory already has `qty` of the item, the goal is **proven by a fact**. The items
   are marked as used and a `have` leaf is returned.
2. Otherwise, find the rule whose conclusion is that item. Then:
   - **craft rule**: compute how many crafts are needed (`batches = ceil(missing / yields)`), then
     **prove every premise recursively** (an AND node). Stations such as the crafting table are proven
     with `_require_kept`: they must exist, but they are not consumed.
   - **gather rule**: prove the required tool, then add a `gather` step.
3. After the children are proven, add the step itself to the plan. Because a step is added only after
   its children, the plan is the **post-order** of the goal tree, so every step's requirements are
   already done when it runs.
4. Update the virtual inventory with what the craft produces. Leftovers are reused: 1 log gives
   4 planks, so if we need 3, the 4th is still available for the next sub-goal.

The **goal tree** for `stone_pickaxe` with an empty inventory (the real output of the program):

```
stone_pickaxe x1  [craft]
  cobblestone x3  [gather]
    wooden_pickaxe x1  [craft]
      planks x3  [craft]
        log x1  [gather]
      stick x2  [craft]
        planks x1  [craft]
          planks x1  [✓ have]      ← leftover from the first craft
          log x1  [gather]
      crafting_table x1  [craft]
        planks x1  [craft]
          planks x3  [✓ have]
          log x1  [gather]
  stick x2  [✓ have]               ← leftover sticks (1 craft gives 4)
  crafting_table x1  [✓ have]      ← already made, not consumed
```

**Plan optimisation (`optimize_plan`).** The raw plan has "gather log ×1" three times, so the bot would
go back to the forest three times. We merge repeated steps into the first one:
- all `gather X` steps are merged, because gathering earlier never hurts;
- `craft X` steps whose ingredients are only gathered items (planks ← log) are merged too.

Result for the stone pickaxe: **11 steps → 7 steps**:
`gather log ×3 → craft planks ×3 → craft stick → craft crafting_table → craft wooden_pickaxe →
gather cobblestone ×3 → craft stone_pickaxe`.

The bot also checks the world before planning. If a crafting table is placed within 24 blocks, it
counts as a fact, so the bot doesn't craft a new one.

### 5.3 Forward chaining: reactive rules

Every second `Agent._reactive_loop` reads raw values from the game (`helpers.facts`). `observe` turns
them into **symbolic facts**:

| Fact | True when |
|---|---|
| `time_night` | time of day between 13000 and 23000 ticks |
| `hostile_near` | a hostile mob is less than 8 blocks away |
| `health_low` | health ≤ 8 (out of 20) |
| `hungry` | food ≤ 14 (out of 20) |
| `has_food` | there is food in the inventory |

The rules (`REACTIVE_RULES`):

```
R1  time_night                       → dangerous_time
R2  hostile_near                     → threat
R3  health_low                       → vulnerable
R4  threat ∧ vulnerable              → action:flee
R5  threat ∧ ¬vulnerable             → action:attack
R6  hungry ∧ has_food ∧ ¬threat      → action:eat
R7  dangerous_time ∧ ¬threat         → action:warn_night
R8  vulnerable ∧ ¬threat ∧ ¬has_food → action:pause
```

`forward_chain` repeats "fire every rule whose premises are true and whose conclusion is new" until
**nothing new can be derived** (a fixpoint). Some facts are derived from other derived facts
(R2 → R4), which is why we loop instead of passing over the rules once.

Example: at night, a zombie 4 blocks away, health 6:
`time_night, hostile_near, health_low` → R1 `dangerous_time` → R2 `threat` → R3 `vulnerable`
→ R4 **`action:flee`**.

When several actions are derived, a fixed priority chooses one: flee > attack > eat > pause >
warn_night (`choose_action`). `flee`, `attack` and `eat` interrupt the current path
(`helpers.stop`), and `goto` re-plans once the reaction is over.

**Negation (`¬`)** means "the fact is not known" (negation as failure). It is safe here because the
rules are ordered so that a fact is always derived before any rule that tests its absence (stratified
negation).

**Backward vs forward, in one sentence each.** Backward chaining starts from a *goal* and works out
what is needed, so it is **goal-driven** (used for planning). Forward chaining starts from *facts* and
works out what follows, so it is **data-driven** (used for reacting).

---

## 6. Metaheuristics (`ai/metaheuristics.py`)

### 6.1 The problem

The bot is at `start` and must visit N resource blocks. In which **order** should it visit them so
that the total distance is as short as possible? This is an open version of the **Travelling Salesman
Problem** (fixed start, no return). There are N! possible orders: 3.6 million for N = 10 and
479 million for N = 12. Trying them all takes too long, so we use heuristics.

**Distance** (`dist`) is Euclidean, but a height difference counts double, because climbing or digging
costs more than walking: `√(dx² + (2·dy)² + dz²)`.
**Objective**: minimise `tour_length(order)`, the sum of the distances along the order.

### 6.2 Greedy nearest neighbour (the baseline)
Always go to the closest block that hasn't been visited. It takes O(N²) time and is almost instant
(0.07 ms), but it makes early choices it cannot undo, so the end of the tour is often long.

### 6.3 Genetic algorithm (`genetic_algorithm`)

| GA concept | In our problem |
|---|---|
| **Chromosome** | a permutation of the block indices, e.g. `[3, 0, 7, 1, …]` |
| **Fitness** | the tour length (lower is better), so fitness = 1 / length |
| **Initial population** | 60 random permutations |
| **Selection** | tournament of 3: pick 3 random individuals and keep the best |
| **Crossover** (rate 0.9) | **Order crossover (OX)**: copy a slice from parent 1, then fill the remaining positions with the missing genes in parent 2's order. The child is always a valid permutation. |
| **Mutation** (rate 0.3) | either swap two blocks, or reverse a segment (a 2-opt move, which removes crossing paths) |
| **Elitism** | the 2 best individuals are copied unchanged into the next generation |
| **Stop** | 150 generations (120 in the live bot) |

**Why OX and not normal one-point crossover?** One-point crossover on permutations creates
duplicates, for example the same block visited twice and another one never. OX always produces a valid
permutation.

Each generation records the best and average length, which gives the **fitness curve** on the dashboard.

### 6.4 Simulated annealing (`simulated_annealing`)

- Start from a random order and a high temperature `T = 50`.
- Repeat: make a small change (the same swap / reversal as the mutation) and compute
  `Δ = new_length − current_length`.
  - If Δ < 0 (better), accept it.
  - If Δ ≥ 0 (worse), accept it anyway with probability **`e^(−Δ / T)`**.
- After 20 tries at each temperature, cool down: `T ← 0.995 · T`. Stop when T < 0.05 (about 1,380
  temperature steps, 27,600 evaluations).
- The best order ever seen is returned.

**Intuition:** at high T the algorithm accepts almost everything (exploration), so it can escape local
minima. At low T it only accepts improvements (exploitation). The cooling schedule moves smoothly from
one to the other.

### 6.5 Exact solution (`brute_force`)
For N ≤ 8 (40,320 orders) we also compute the true optimum by trying every permutation. This lets us
check how close GA and SA get.

### 6.6 In the live bot
In `Agent.gather`, the 10 nearest matching blocks are passed to `optimise_order`. It runs greedy, GA
and SA (and brute force when N ≤ 8), sends everything to the dashboard and CSV files, and the bot
follows the **shortest** order.

---

## 7. Results and interpretation

All numbers below come from the CSV files in `stats/` (charts in `stats/charts/`). "Simulation" means
`simulate.py` on synthetic terrains with hills, trees and ponds. "Live" means your world.

### 7.1 Search: A\* vs BFS vs Greedy

**Simulation**: 55 random start/goal pairs on 72×72 terrains (`search_comparison.png`)

| | Nodes expanded | Path cost | Time |
|---|---|---|---|
| A\* | 470 | **52.0** (optimal) | 13 ms |
| BFS | 2,555 | 55.1 | 63 ms |
| Greedy | **51** | 55.9 | **1.5 ms** |

**Live**, in your world (`compare astar bfs greedy`, same snapshot, same target):

| | Nodes expanded | Moves | Cost | Time |
|---|---|---|---|---|
| A\* | 234 | 37 | **39** | 20 ms |
| BFS | 1,118 | 37 | 44 | 72 ms |
| Greedy | **60** | 47 | 54 | **3 ms** |

**Interpretation**
- **A\* always has the lowest cost.** It is optimal because the heuristic is admissible. It expands
  about 5 times fewer nodes than BFS because `h` steers it towards the goal.
- **BFS** finds a path with the *same number of moves* as A\* (37 = 37) but a *higher cost* (44 vs 39).
  It minimises moves, not cost, so it happily takes jumps (1.5) and drops. It also explores in every
  direction, which is why it expands so many nodes.
- **Greedy** is the fastest (60 nodes, 3 ms) but its path is 27 % longer in moves and 38 % more expensive
  in cost, because it only looks at the distance to the goal and walks into dead ends.
- **Trade-off:** A\* gives the best quality for a reasonable effort. Greedy is useful when speed matters
  more than quality. BFS would only be optimal if every move cost the same.

`search_effort_vs_distance.png` shows that BFS effort grows very fast with distance (it explores a
whole disc), while A\* grows much more slowly.

**A\* with digging** (`dig_runs.csv`): allowing digging finds paths in cases where walking alone fails
(18 found instead of 16), at about 1.5 times the time, because each node has more successors.

### 7.2 Logic: plans

`plan_lengths.png`: merging repeated steps shortens every plan that uses wood more than once.

| Goal | Raw plan | Optimised |
|---|---|---|
| wooden_pickaxe | 9 | **5** |
| stone_pickaxe | 11 | **7** |
| torch | 11 | **7** |

**Live:** `goal wooden_pickaxe` and `goal stone_pickaxe` were both completed in your world. The bot used
what was already in its inventory (planks and sticks) as facts, so the second plan only had the
missing steps.

### 7.3 Metaheuristics: visiting order

**Simulation** (`tour_comparison.png`), mean tour length over 10 random sets of trees:

| N blocks | Greedy | GA | SA | Exact |
|---|---|---|---|---|
| 6 | 157.5 | 144.7 | 144.7 | 144.7 |
| 8 | 187.5 | 174.5 | 173.5 | 173.5 |
| 12 | 235.6 | 222.7 | 219.3 | — |
| 20 | 315.8 | 290.5 | 288.5 | — |

Mean time: greedy 0.07 ms, SA 222 ms, GA 416 ms, exact (N ≤ 8) 57 ms.

**Live:** a tour of 10 logs gave greedy **42.3**, GA **36.7**, SA **36.7**, so the bot walked
**13 % less** than with the greedy order.

**Interpretation**
- GA and SA are **5 to 9 % shorter than greedy** in simulation, and **match the exact optimum for
  N ≤ 8**. They find the best order without trying all N! orders.
- The gain grows with N: greedy's mistakes add up on longer tours.
- SA is slightly better than GA and about 2 times faster here. For a permutation problem of this size,
  one well-cooled solution is enough, while the GA spends time evaluating a whole population.
- Cost: hundreds of milliseconds instead of 0.07 ms. That is negligible next to the seconds the bot
  spends walking, so the optimisation is worth it.
- **GA parameters** (`ga_params.csv`, N = 15): a very low mutation rate (0.05) with a small population
  (20) is clearly worse (mean 290). The population converges too early, so diversity matters. Between
  0.3 and 0.6 mutation with 60 to 120 individuals, results are similar (258 to 264).
- The fitness curve (`fitness_curves_sim.png`) shows the classic shape: a fast improvement during the
  first 20 to 30 generations, then a plateau. The average stays above the best because of mutation,
  which keeps diversity.

---

## 8. Limits and possible improvements (good for the "discussion" step)

- **The snapshot is static.** If a block changes while the bot walks (another player, a falling block),
  the bot only notices when it gets stuck, and then it re-plans. A more advanced version would use D\* Lite
  (incremental re-planning).
- **Simple movement model.** There are no diagonals, swimming, ladders or placing blocks to build
  bridges. Adding moves would make paths shorter, but the graph bigger.
- **Distance in the tour is a straight line**, not the real A\* path length. Using A\* distances would be
  more accurate but would need N² searches.
- **The knowledge base is hand-written** (16 rules). It could be generated automatically from Minecraft's
  recipe data.
- **Reactive rules are simple thresholds.** A utility-based or fuzzy approach would give smoother
  behaviour.
- **Mining underground** works by digging stairs down, but the bot does not search for ores that are far
  below.

---

## 9. Likely professor questions, with answers

**Q: Why A\* rather than Dijkstra?**
Dijkstra is A\* with h = 0. It is optimal but explores in every direction, like BFS. Our heuristic
keeps optimality and cuts the number of expanded nodes several times.

**Q: Prove your heuristic is admissible.**
Each move changes x or z by exactly 1 and costs at least 1, so the remaining cost is at least
`|dx| + |dz|`, which is exactly h. It never overestimates. It is also consistent: one move changes h by at
most 1 and costs at least 1.

**Q: Why is BFS not optimal here?**
BFS is optimal for the *number of moves*. Our moves have different costs (a jump is 1.5, digging is +4),
so the path with the fewest moves is not always the cheapest. Live example: same 37 moves, cost 44 vs 39.

**Q: When would you use Greedy?**
When you need an answer immediately and a slightly longer path is acceptable, for example when fleeing
or re-planning very often. Live, it was 7 times faster than A\* but 38 % more expensive.

**Q: What is the size of the search space?**
At most the number of cells in the scanned box (about 70,000 for 65×17×65), but only standable cells are
reachable, usually a few thousand. The branching factor is at most 4 to 8 (4 directions × walk/jump/drop,
plus the dig moves).

**Q: What happens if the path becomes invalid?**
`followPath` reports "stuck" after 4 s without reaching a waypoint. `goto` scans the area again and
re-plans from the new position, up to 4 times.

**Q: Explain backward chaining on an example.**
Goal `have(wooden_pickaxe)`. The rule needs `planks×3 ∧ stick×2 ∧ near(table)`. Prove planks: rule
`log ⇒ planks`, prove log: rule `mine(log)`, which is a gather action. Prove sticks: rule
`planks×2 ⇒ stick`… The recursion builds the tree, and its post-order is the plan.

**Q: How do you avoid counting resources twice?**
The planner keeps a *virtual inventory*. Each proven premise consumes items and each craft adds its
output, so leftovers (4 planks from 1 log) are reused by the next sub-goal. Tools and stations are
checked but not consumed.

**Q: Forward vs backward chaining, and why use both?**
Backward is goal-driven, for deciding *what to do* to reach a goal. Forward is data-driven, for
deciding *how to react* to what we observe. A real agent needs both: deliberation and reaction.

**Q: Your rules use negation. Is that a problem?**
Negation as failure can be order-dependent. Here the rules are stratified: `threat` and `vulnerable` are
derived by R2/R3 before R4 to R8 test them, so the result is deterministic.

**Q: Why a metaheuristic for only 10 blocks?**
10 blocks means 3.6 million orders, and 12 blocks means 479 million. Brute force is already impossible
in real time. GA and SA find the optimum for N ≤ 8, where we can check it, in less than half a second.

**Q: Explain your crossover.**
Order crossover: keep a slice of parent 1 in place, then fill the gaps with the missing blocks in the
order they appear in parent 2. The child is always a valid permutation, with no duplicates and no
missing blocks.

**Q: What does the temperature do in simulated annealing?**
It controls the probability `e^(−Δ/T)` of accepting a worse solution. High T means exploration, to escape
local minima, and low T means exploitation. We cool geometrically (`T × 0.995`).

**Q: GA or SA, which is better?**
In our tests SA is slightly better and about 2 times faster. The problem is small and has one
"landscape", so a single well-cooled solution is enough. The GA would be more useful with several
objectives or a much bigger space.

**Q: Are the results reproducible?**
Yes. `simulate.py` uses fixed random seeds, and every live run is also logged in `stats/*.csv`.

**Q: What is the real bottleneck of the bot?**
Not the algorithms (milliseconds) but the game: walking, digging and server latency (seconds). That is
why spending 400 ms on a GA to save 13 % of the walking is worth it.

---

## 10. Where to look in the code (cheat sheet)

| Concept | File → function |
|---|---|
| State, moves, costs, heuristic | `ai/search.py` → `PathProblem` (`neighbors`, `h`, `is_goal`) |
| A\* / BFS / Greedy | `ai/search.py` → `astar`, `bfs`, `greedy` |
| World grid, codes, standable | `ai/world.py` → `GridWorld` |
| Rules (Horn clauses) | `ai/logic.py` → `Rule`, `KB` |
| Backward chaining | `ai/logic.py` → `Planner.plan`, `Planner._prove` |
| Plan optimisation | `ai/logic.py` → `optimize_plan` |
| Forward chaining | `ai/logic.py` → `observe`, `REACTIVE_RULES`, `forward_chain`, `choose_action` |
| Greedy / GA / SA / exact | `ai/metaheuristics.py` → `greedy_order`, `genetic_algorithm`, `simulated_annealing`, `brute_force` |
| Chat commands | `bot/agent.py` → `Agent.handle` |
| Plan execution | `bot/agent.py` → `achieve`, `gather`, `craft`, `goto` |
| Reactive loop | `bot/agent.py` → `_reactive_loop` |
| Scan, walk, dig, craft (JS) | `bot/helpers.js` → `scan`, `followPath`, `digBlock`, `craft`, `placeTable` |
| Dashboard | `dashboard/server.py`, `dashboard/static/index.html` |
| Experiments and charts | `simulate.py`, `charts.py` |
| Unit tests | `tests/test_ai.py` |

### Commands to remember

```bash
python main.py --port <LAN port>       # run the bot + dashboard (http://localhost:3000)
python simulate.py                     # offline experiments → stats/*.csv
python charts.py                       # charts → stats/charts/*.png
python simulate.py --dashboard         # backup demo without the game
python -m pytest -q                    # unit tests
```

In-game chat: `goal wooden_pickaxe`, `goal stone_pickaxe`, `plan torch`, `goto x y z`, `come`,
`compare astar bfs greedy`, `tour`, `inv`, `stop`.
