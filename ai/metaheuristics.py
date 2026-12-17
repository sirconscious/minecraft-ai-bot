"""Family 3: HEURISTICS / METAHEURISTICS.

Problem: the bot stands at `start` and must visit N resource blocks (trees, ores...).
In which ORDER should it visit them so that the total walking distance is minimal?
This is a Travelling-Salesman-like problem (open tour, fixed start): N! orders,
so we cannot try them all for N = 12 (479 million orders).

    greedy_order        nearest-neighbour heuristic: always go to the closest one
    genetic_algorithm   population of orders, selection + crossover + mutation
    simulated_annealing one order, random changes, sometimes accept worse ones
"""
import math
import random
import time


def dist(a, b):
    # vertical moves are harder in Minecraft (jumping, digging): weigh them more
    return math.sqrt((a[0] - b[0]) ** 2 + (2 * (a[1] - b[1])) ** 2 + (a[2] - b[2]) ** 2)


def tour_length(order, points, start):
    total, cur = 0.0, start
    for i in order:
        total += dist(cur, points[i])
        cur = points[i]
    return total


# ---------------------------------------------------------------------------
def greedy_order(points, start):
    t0 = time.perf_counter()
    left, cur, order = set(range(len(points))), start, []
    while left:
        nxt = min(left, key=lambda i: dist(cur, points[i]))
        order.append(nxt); left.remove(nxt); cur = points[nxt]
    return {"method": "greedy", "order": order, "length": tour_length(order, points, start),
            "time_ms": (time.perf_counter() - t0) * 1000, "curve": []}


# ---------------------------------------------------------------------------
def _order_crossover(p1, p2, rnd):
    """OX: copy a slice from parent 1, fill the rest in parent 2's order."""
    n = len(p1)
    a, b = sorted(rnd.sample(range(n), 2))
    child = [None] * n
    child[a:b + 1] = p1[a:b + 1]
    used = set(child[a:b + 1])
    fill = [g for g in p2 if g not in used]
    j = 0
    for i in range(n):
        if child[i] is None:
            child[i] = fill[j]; j += 1
    return child


def _mutate(order, rnd):
    """Swap mutation or segment reversal (2-opt move)."""
    o = order[:]
    i, j = sorted(rnd.sample(range(len(o)), 2))
    if rnd.random() < 0.5:
        o[i], o[j] = o[j], o[i]
    else:
        o[i:j + 1] = reversed(o[i:j + 1])
    return o


def genetic_algorithm(points, start, pop_size=60, generations=150, crossover_rate=0.9,
                      mutation_rate=0.3, elite=2, tournament=3, seed=None, seed_greedy=False):
    """Chromosome = a permutation of the point indices.  Fitness = 1 / tour length."""
    rnd = random.Random(seed)
    t0 = time.perf_counter()
    n = len(points)
    if n < 3:
        r = greedy_order(points, start); r["method"] = "ga"; return r
    pop = [rnd.sample(range(n), n) for _ in range(pop_size)]
    if seed_greedy:
        pop[0] = greedy_order(points, start)["order"]
    length = lambda o: tour_length(o, points, start)
    curve = []
    for gen in range(generations):
        scored = sorted(pop, key=length)
        lens = [length(o) for o in scored]
        curve.append({"gen": gen, "best": lens[0], "avg": sum(lens) / len(lens)})
        new_pop = [o[:] for o in scored[:elite]]                 # elitism

        def select():                                             # tournament selection
            return min(rnd.sample(scored, tournament), key=length)
        while len(new_pop) < pop_size:
            p1, p2 = select(), select()
            child = _order_crossover(p1, p2, rnd) if rnd.random() < crossover_rate else p1[:]
            if rnd.random() < mutation_rate:
                child = _mutate(child, rnd)
            new_pop.append(child)
        pop = new_pop
    best = min(pop, key=length)
    return {"method": "ga", "order": best, "length": length(best),
            "time_ms": (time.perf_counter() - t0) * 1000, "curve": curve}


# ---------------------------------------------------------------------------
def simulated_annealing(points, start, t_start=50.0, t_end=0.05, alpha=0.995,
                        iters_per_temp=20, seed=None):
    rnd = random.Random(seed)
    t0 = time.perf_counter()
    n = len(points)
    if n < 3:
        r = greedy_order(points, start); r["method"] = "sa"; return r
    cur = rnd.sample(range(n), n)
    cur_len = tour_length(cur, points, start)
    best, best_len = cur[:], cur_len
    T, step, curve = t_start, 0, []
    while T > t_end:
        for _ in range(iters_per_temp):
            cand = _mutate(cur, rnd)
            cand_len = tour_length(cand, points, start)
            delta = cand_len - cur_len
            # always accept better; accept worse with probability e^(-delta/T)
            if delta < 0 or rnd.random() < math.exp(-delta / T):
                cur, cur_len = cand, cand_len
                if cur_len < best_len:
                    best, best_len = cur[:], cur_len
        curve.append({"step": step, "temp": T, "current": cur_len, "best": best_len})
        T *= alpha
        step += 1
    return {"method": "sa", "order": best, "length": best_len,
            "time_ms": (time.perf_counter() - t0) * 1000, "curve": curve}


def brute_force(points, start):
    """Exact optimum, only usable for very small N (reference for the report)."""
    import itertools
    t0 = time.perf_counter()
    best = min(itertools.permutations(range(len(points))),
               key=lambda o: tour_length(o, points, start))
    return {"method": "exact", "order": list(best), "length": tour_length(best, points, start),
            "time_ms": (time.perf_counter() - t0) * 1000, "curve": []}
