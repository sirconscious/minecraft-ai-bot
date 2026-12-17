"""Unit tests of the three AI families (no Minecraft needed):  python -m pytest -q"""
import random

from ai import logic, metaheuristics as mh, search
from ai.world import GridWorld, generate_terrain, random_standable


def flat_world(size=20, wall=False):
    """Flat floor at y=0, bot walks at y=1. Optional wall at x=10 with one gap."""
    w = GridWorld((0, 0, 0), (size, 6, size), "0" * (size * 6 * size))
    for x in range(size):
        for z in range(size):
            w.set(x, 0, z, "1")
    if wall:
        for z in range(size):
            if z != 17:
                for y in (1, 2, 3):
                    w.set(10, y, z, "2")
    return w


def test_astar_straight_line():
    w = flat_world()
    r = search.astar(search.PathProblem(w, (1, 1, 1), (8, 1, 1)))
    assert r.found and r.length == 7 and r.cost == 7


def test_all_algorithms_go_around_wall():
    w = flat_world(wall=True)
    p = lambda: search.PathProblem(w, (2, 1, 2), (15, 1, 2))
    a, b, g = search.astar(p()), search.bfs(p()), search.greedy(p())
    assert a.found and b.found and g.found
    assert a.cost <= g.cost                 # A* is optimal
    assert a.expanded <= b.expanded         # and expands fewer nodes than BFS
    assert (10, 1, 17) in [s[:3] for s in a.path]   # through the gap


def test_digging_through_wall_is_shorter():
    w = flat_world()
    for z in range(20):
        for y in (1, 2, 3):
            w.set(10, y, z, "1")            # diggable wall, no gap
    no = search.astar(search.PathProblem(w, (2, 1, 2), (15, 1, 2)))
    yes = search.astar(search.PathProblem(w, (2, 1, 2), (15, 1, 2), allow_dig=True))
    assert not no.found and yes.found
    assert sum(len(s[3]) for s in yes.path) == 2   # feet + head block


def test_step_up_and_drop():
    w = flat_world()
    w.set(5, 1, 1, "1")                       # one-block step
    r = search.astar(search.PathProblem(w, (1, 1, 1), (5, 2, 1)))
    assert r.found and r.path[-1][:3] == (5, 2, 1)


def test_astar_optimal_vs_bfs_cost_on_terrain():
    w, _ = generate_terrain(48, 22, seed=4)
    rnd = random.Random(1)
    for _ in range(5):
        s, g = random_standable(w, rnd), random_standable(w, rnd)
        a = search.astar(search.PathProblem(w, s, g))
        b = search.bfs(search.PathProblem(w, s, g))
        assert a.found == b.found
        if a.found:
            assert a.cost <= b.cost + 1e-9


def test_backward_chaining_wooden_pickaxe():
    tree, steps = logic.Planner().plan("wooden_pickaxe", 1, {})
    plan = logic.optimize_plan(steps)
    assert [(s["action"], s["item"]) for s in plan] == [
        ("gather", "log"), ("craft", "planks"), ("craft", "stick"),
        ("craft", "crafting_table"), ("craft", "wooden_pickaxe")]
    assert plan[0]["count"] == 3              # 3 logs -> 12 planks: 3 + 2 (sticks) + 4 (table)


def test_backward_chaining_uses_inventory():
    tree, steps = logic.Planner().plan("wooden_pickaxe", 1, {"planks": 3, "stick": 2, "crafting_table": 1})
    assert [s["item"] for s in steps] == ["wooden_pickaxe"]


def test_forward_chaining():
    facts, trace, actions = logic.forward_chain(logic.observe(
        {"time": 18000, "hostile_dist": 3, "health": 5, "food": 20}))
    assert "action:flee" in facts and logic.choose_action(actions) == "flee"
    facts, _, actions = logic.forward_chain(logic.observe({"time": 18000, "health": 20, "food": 20}))
    assert actions == ["warn_night"]


def test_metaheuristics_not_worse_than_random():
    rnd = random.Random(0)
    pts = [(rnd.randint(0, 60), 64, rnd.randint(0, 60)) for _ in range(8)]
    start = (30, 64, 30)
    exact = mh.brute_force(pts, start)["length"]
    ga = mh.genetic_algorithm(pts, start, seed=1)["length"]
    sa = mh.simulated_annealing(pts, start, seed=1)["length"]
    greedy = mh.greedy_order(pts, start)["length"]
    assert exact <= min(ga, sa, greedy) + 1e-9
    assert ga <= exact * 1.05 and sa <= exact * 1.05
