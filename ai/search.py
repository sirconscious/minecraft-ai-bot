"""Family 1: SEARCH.  Path finding in the 3D block grid.

State space (a graph):
    node  = (x, y, z) position of the bot's feet
    edge  = one move: walk to a horizontal neighbour, step up 1 block (jump),
            or drop down 1-3 blocks.  Optionally break blocks in the way.
    cost  = 1 per move  (+0.5 for a jump, +0.5 per extra block dropped,
            +DIG_COST per block broken)

Algorithms (same interface, so they can be compared fairly):
    astar   f(n) = g(n) + h(n)   optimal (h is admissible), efficient
    bfs     explores level by level   optimal in number of moves, ignores costs
    greedy  f(n) = h(n)          fast, but not optimal
"""
import heapq
import math
import time
from collections import deque
from dataclasses import dataclass, field

from .world import PASSABLE, SOLID, HARD, LIQUID

DIG_COST = 4.0
HORIZONTAL = [(1, 0), (-1, 0), (0, 1), (0, -1)]


@dataclass
class SearchResult:
    algo: str
    found: bool
    path: list            # list of steps: (x, y, z, [blocks to dig before entering])
    cost: float
    expanded: int         # nodes taken out of the frontier
    generated: int        # nodes put into the frontier
    time_ms: float
    explored: list = field(default_factory=list)   # expanded nodes, in order (for the dashboard)

    @property
    def length(self):
        return max(0, len(self.path) - 1)

    def summary(self):
        return {"algo": self.algo, "found": self.found, "path_len": self.length,
                "cost": round(self.cost, 2) if self.found else None, "expanded": self.expanded,
                "generated": self.generated, "time_ms": round(self.time_ms, 2)}


class PathProblem:
    """Search problem: go from `start` to `goal` (exactly, or within `reach` blocks
    of the goal block, which is what we need to mine something)."""

    def __init__(self, world, start, goal, reach=None, allow_dig=False):
        self.w, self.start, self.goal = world, tuple(start), tuple(goal)
        self.reach, self.allow_dig = reach, allow_dig

    # ---- goal test and heuristic -------------------------------------------------
    def is_goal(self, n):
        if self.reach is None:
            return n == self.goal
        gx, gy, gz = self.goal
        eye = (n[0] + 0.5, n[1] + 1.6, n[2] + 0.5)
        return math.dist(eye, (gx + 0.5, gy + 0.5, gz + 0.5)) <= self.reach

    def h(self, n):
        """Admissible: every move changes x or z by exactly 1 and costs >= 1."""
        dx, dz = abs(n[0] - self.goal[0]), abs(n[2] - self.goal[2])
        if self.reach is None:
            return dx + dz
        return max(0.0, math.hypot(dx, dz) - self.reach)

    # ---- successor function ----------------------------------------------------
    def _clear(self, cells):
        """Can these cells be made passable? Returns (ok, blocks_to_dig)."""
        dig = []
        for c in cells:
            code = self.w.cell(*c)
            if code == PASSABLE:
                continue
            if code == SOLID and self.allow_dig and not self._near_liquid(c):
                dig.append(c)
                continue
            return False, None
        return True, dig

    def _near_liquid(self, c):
        x, y, z = c
        return any(self.w.cell(x + dx, y + dy, z + dz) == LIQUID
                   for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, -1)))

    def neighbors(self, n):
        x, y, z = n
        w = self.w
        for dx, dz in HORIZONTAL:
            nx, nz = x + dx, z + dz
            # 1) walk on the same level
            if w.solid(nx, y - 1, nz):
                ok, dig = self._clear([(nx, y, nz), (nx, y + 1, nz)])
                if ok:
                    yield (nx, y, nz), 1.0 + DIG_COST * len(dig), dig
            # 2) step up one block (jump): need room above our head too
            if w.solid(nx, y, nz):
                ok, dig = self._clear([(x, y + 2, z), (nx, y + 1, nz), (nx, y + 2, nz)])
                if ok:
                    yield (nx, y + 1, nz), 1.5 + DIG_COST * len(dig), dig
            # 3) staircase down one block, digging if needed (mining towards stone/ores)
            if self.allow_dig and w.solid(nx, y - 2, nz) and not w.passable(nx, y - 1, nz):
                ok, dig = self._clear([(nx, y + 1, nz), (nx, y, nz), (nx, y - 1, nz)])
                if ok:
                    yield (nx, y - 1, nz), 1.5 + DIG_COST * len(dig), dig
            # 4) drop down 1..3 blocks (no digging when falling)
            if w.passable(nx, y, nz) and w.passable(nx, y + 1, nz):
                for drop in (1, 2, 3):
                    if not w.passable(nx, y - drop, nz):
                        break
                    if w.solid(nx, y - drop - 1, nz):
                        yield (nx, y - drop, nz), 1.0 + 0.5 * drop, []
                        break


def _rebuild(parent, step_dig, end):
    path, n = [], end
    while n is not None:
        path.append((n[0], n[1], n[2], step_dig.get(n, [])))
        n = parent[n]
    return path[::-1]


def astar(problem, max_expand=200_000, record=True):
    t0 = time.perf_counter()
    start = problem.start
    g = {start: 0.0}
    parent, dig_of = {start: None}, {}
    frontier = [(problem.h(start), 0, start)]
    closed, explored = set(), []
    counter = generated = 1
    while frontier and len(closed) < max_expand:
        _, _, n = heapq.heappop(frontier)
        if n in closed:
            continue                       # stale entry (a better one was already popped)
        closed.add(n)
        if record:
            explored.append(n)
        if problem.is_goal(n):
            return SearchResult("astar", True, _rebuild(parent, dig_of, n), g[n], len(closed),
                                generated, (time.perf_counter() - t0) * 1000, explored)
        for m, cost, dig in problem.neighbors(n):
            new_g = g[n] + cost
            if m not in g or new_g < g[m]:
                g[m], parent[m], dig_of[m] = new_g, n, dig
                counter += 1; generated += 1
                heapq.heappush(frontier, (new_g + problem.h(m), counter, m))
    return SearchResult("astar", False, [], math.inf, len(closed), generated,
                        (time.perf_counter() - t0) * 1000, explored)


def bfs(problem, max_expand=200_000, record=True):
    t0 = time.perf_counter()
    start = problem.start
    parent, dig_of, cost_of = {start: None}, {}, {start: 0.0}
    frontier = deque([start])
    explored, expanded, generated = [], 0, 1
    while frontier and expanded < max_expand:
        n = frontier.popleft()
        expanded += 1
        if record:
            explored.append(n)
        if problem.is_goal(n):
            return SearchResult("bfs", True, _rebuild(parent, dig_of, n), cost_of[n], expanded,
                                generated, (time.perf_counter() - t0) * 1000, explored)
        for m, cost, dig in problem.neighbors(n):
            if m not in parent:            # visited check when generating
                parent[m], dig_of[m], cost_of[m] = n, dig, cost_of[n] + cost
                generated += 1
                frontier.append(m)
    return SearchResult("bfs", False, [], math.inf, expanded, generated,
                        (time.perf_counter() - t0) * 1000, explored)


def greedy(problem, max_expand=200_000, record=True):
    t0 = time.perf_counter()
    start = problem.start
    parent, dig_of, cost_of = {start: None}, {}, {start: 0.0}
    frontier = [(problem.h(start), 0, start)]
    explored, expanded, counter = [], 0, 1
    while frontier and expanded < max_expand:
        _, _, n = heapq.heappop(frontier)
        expanded += 1
        if record:
            explored.append(n)
        if problem.is_goal(n):
            return SearchResult("greedy", True, _rebuild(parent, dig_of, n), cost_of[n], expanded,
                                counter, (time.perf_counter() - t0) * 1000, explored)
        for m, cost, dig in problem.neighbors(n):
            if m not in parent:
                parent[m], dig_of[m], cost_of[m] = n, dig, cost_of[n] + cost
                counter += 1
                heapq.heappush(frontier, (problem.h(m), counter, m))
    return SearchResult("greedy", False, [], math.inf, expanded, counter,
                        (time.perf_counter() - t0) * 1000, explored)


ALGORITHMS = {"astar": astar, "bfs": bfs, "greedy": greedy}


def run(algo, problem, **kw):
    return ALGORITHMS[algo](problem, **kw)
