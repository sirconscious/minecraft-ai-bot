"""Offline experiments (no Minecraft needed) for the report, and a backup demo.

    python simulate.py                 # run all benchmarks, write CSV files in stats/
    python simulate.py --dashboard     # same, then show one example on http://localhost:3000

Experiments
    1. Search: A* vs BFS vs Greedy on N random start/goal pairs, on synthetic terrains
    2. Search: A* with and without digging allowed
    3. Tour:   greedy vs GA vs SA (vs exact brute force for small N) for N = 6..20 points
    4. GA parameter study: population size and mutation rate
    5. Logic:  plan size before/after optimisation for every item of the knowledge base
"""
import argparse
import random
import statistics
import time

from ai import logic, metaheuristics as mh, search, stats
from ai.world import generate_terrain, random_standable
from dashboard import state


def bench_search(n_pairs=60, seeds=(1, 2, 3)):
    print("== search benchmark ==")
    rows = []
    for seed in seeds:
        world, _ = generate_terrain(72, 26, seed=seed)
        rnd = random.Random(seed * 100)
        for _ in range(n_pairs // len(seeds)):
            s, g = random_standable(world, rnd), random_standable(world, rnd)
            for algo in ("astar", "bfs", "greedy"):
                r = search.run(algo, search.PathProblem(world, s, g), record=False)
                row = {"source": "sim", "terrain_seed": seed, "start": s, "goal": g,
                       "box": f"{world.sx}x{world.sy}x{world.sz}", "allow_dig": False, **r.summary()}
                stats.append("search_runs.csv", row)
                rows.append(row)
    for algo in ("astar", "bfs", "greedy"):
        rs = [r for r in rows if r["algo"] == algo and r["found"]]
        print(f"  {algo:7s} found {len(rs):3d}  expanded {statistics.mean(r['expanded'] for r in rs):8.1f}"
              f"  cost {statistics.mean(r['cost'] for r in rs):6.2f}  time {statistics.mean(r['time_ms'] for r in rs):7.2f} ms")
    return rows


def bench_dig(n_pairs=20):
    print("== A* with / without digging ==")
    world, _ = generate_terrain(64, 24, seed=7)
    rnd = random.Random(7)
    for _ in range(n_pairs):
        s, g = random_standable(world, rnd), random_standable(world, rnd)
        for dig in (False, True):
            r = search.astar(search.PathProblem(world, s, g, allow_dig=dig), record=False)
            stats.append("dig_runs.csv", {"allow_dig": dig, "start": s, "goal": g,
                                          "dug_blocks": sum(len(p[3]) for p in r.path), **r.summary()})
    print("  written stats/dig_runs.csv")


def bench_tour(sizes=(6, 8, 10, 12, 15, 20), reps=10):
    print("== tour benchmark ==")
    for n in sizes:
        acc = {}
        for rep in range(reps):
            world, logs = generate_terrain(80, 26, seed=1000 + rep, trees=60)
            rnd = random.Random(rep)
            trunks = list({(x, z): (x, y, z) for x, y, z in logs}.values())
            pts = rnd.sample(trunks, min(n, len(trunks)))
            start = (40, 12, 40)
            results = [mh.greedy_order(pts, start), mh.genetic_algorithm(pts, start, seed=rep),
                       mh.simulated_annealing(pts, start, seed=rep)]
            if n <= 8:
                results.append(mh.brute_force(pts, start))
            for r in results:
                stats.append("tour_runs.csv", {"source": "sim", "n_points": n, "rep": rep,
                                               "method": r["method"], "length": round(r["length"], 3),
                                               "time_ms": round(r["time_ms"], 2)})
                acc.setdefault(r["method"], []).append(r["length"])
        print(f"  N={n:2d} " + "  ".join(f"{m} {statistics.mean(v):7.2f}" for m, v in acc.items()))


def bench_ga_params(n=15, reps=5):
    print("== GA parameter study ==")
    world, logs = generate_terrain(80, 26, seed=42, trees=60)
    trunks = list({(x, z): (x, y, z) for x, y, z in logs}.values())
    pts = random.Random(42).sample(trunks, n)
    start = (40, 12, 40)
    for pop in (20, 60, 120):
        for mut in (0.05, 0.3, 0.6):
            lens = [mh.genetic_algorithm(pts, start, pop_size=pop, mutation_rate=mut, seed=r)["length"]
                    for r in range(reps)]
            stats.append("ga_params.csv", {"pop_size": pop, "mutation_rate": mut, "n_points": n,
                                           "mean_length": round(statistics.mean(lens), 3),
                                           "best_length": round(min(lens), 3)})
            print(f"  pop {pop:3d} mutation {mut:.2f}  mean {statistics.mean(lens):7.2f}")
    ga = mh.genetic_algorithm(pts, start, seed=0)
    sa = mh.simulated_annealing(pts, start, seed=0)
    stats.write_curve("ga_curve_sim.csv", ga["curve"])
    stats.write_curve("sa_curve_sim.csv", sa["curve"])


def bench_plans():
    print("== backward chaining plans ==")
    for item in logic.KB:
        tree, raw = logic.Planner().plan(item, 1, {})
        opt = logic.optimize_plan(raw)
        stats.append("plans.csv", {"goal": item, "qty": 1, "raw_steps": len(raw),
                                   "optimized_steps": len(opt), "inventory": "{}"})
        print(f"  {item:15s} {len(raw):2d} -> {len(opt):2d} steps")


def demo_dashboard(port):
    """Fill the dashboard with a synthetic example (useful if the game is not available)."""
    from dashboard import server
    server.start(port)
    world, logs = generate_terrain(72, 26, seed=3)
    rnd = random.Random(5)
    while True:                                    # pick a solvable, not too short example
        s, g = random_standable(world, rnd), random_standable(world, rnd)
        r = search.astar(search.PathProblem(world, s, g), record=False)
        if r.found and r.length > 40:
            break
    views = []
    for algo in ("astar", "bfs", "greedy"):
        r = search.run(algo, search.PathProblem(world, s, g))
        views.append(state.search_view(r, world, s, g))
    tree, raw = logic.Planner().plan("stone_pickaxe", 1, {})
    plan = logic.optimize_plan(raw)
    for i, p in enumerate(plan):
        p["status"] = "done" if i < 3 else ("doing" if i == 3 else "pending")
    trunks = list({(x, z): (x, y, z) for x, y, z in logs}.values())
    pts = rnd.sample(trunks, 12)
    results = [mh.greedy_order(pts, s), mh.genetic_algorithm(pts, s), mh.simulated_annealing(pts, s)]
    facts, trace, actions = logic.forward_chain(logic.observe(
        {"time": 15000, "hostile_dist": 5, "health": 15, "food": 18}))
    state.update(mode="simulation", status="offline simulation", pos=list(s), goal="stone_pickaxe x1",
                 tree=tree, plan=plan, search=views[0], compare=views,
                 tour=state.tour_view(pts, s, results),
                 reactive={"facts": sorted(facts), "trace": trace, "action": logic.choose_action(actions)})
    state.log("offline demo loaded (synthetic terrain)")
    print(f"open http://localhost:{port}  (Ctrl+C to quit)")
    while True:
        time.sleep(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dashboard", action="store_true")
    ap.add_argument("--quick", action="store_true", help="smaller benchmarks")
    ap.add_argument("--web", type=int, default=3000)
    a = ap.parse_args()
    if a.quick:
        bench_search(n_pairs=15); bench_tour(sizes=(6, 10), reps=2); bench_plans()
    else:
        bench_search(); bench_dig(); bench_tour(); bench_ga_params(); bench_plans()
    print(f"CSV files written to {stats.STATS_DIR}")
    if a.dashboard:
        demo_dashboard(a.web)
