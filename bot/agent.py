"""The agent: connects to Minecraft through Mineflayer and glues the three AI families together.

    chat command ──► goal item ──► backward chaining (logic.py) ──► plan
                                                        │
                       for every "gather" step:  GA orders the resource blocks (metaheuristics.py)
                       for every move:           A* finds the path in the 3D grid (search.py)
                                                        │
                                   helpers.js walks / digs / crafts (Mineflayer)
    in parallel, every second: forward chaining on world facts ──► reactive action
"""
import json
import math
import os
import queue
import random
import threading
import time

from javascript import require, On

from ai import logic, metaheuristics as mh, search, stats
from ai.world import GridWorld
from dashboard import state

HERE = os.path.dirname(os.path.abspath(__file__))
mineflayer = require("mineflayer")
helpers = require("./helpers.js")          # relative to this file
helpers.init(require("vec3"))

MAX_BOX = 140          # largest horizontal size of the world snapshot used by a search
JS_TIMEOUT = 600       # seconds the Python side waits for a long JS call (walking, digging)


class Agent:
    def __init__(self, host, port, username="AIBot", version="1.20.4"):
        self.host, self.port = host, port
        self.commands = queue.Queue()
        self.user_stop = False
        self.reacting = False
        self.last_target = None
        self.night_warned = False
        state.update(status="connecting", mode="minecraft")
        state.log(f"connecting to {host}:{port} as {username}")
        self.bot = mineflayer.createBot({"host": host, "port": port, "username": username,
                                         "version": version, "auth": "offline",
                                         "hideErrors": False})
        self._register_events()
        from dashboard import server
        server.command_handler = self.dashboard_command

    def dashboard_command(self, text):
        """Commands typed in the dashboard behave like chat commands."""
        state.log(f"<dashboard> {text}")
        if text.lower() in ("stop", "cancel"):
            self.stop()
        else:
            self.commands.put(("dashboard", text))

    # ------------------------------------------------------------------ events
    def _register_events(self):
        bot = self.bot

        @On(bot, "spawn")
        def on_spawn(this):
            state.update(status="ready")
            state.log("spawned in the world")
            bot.chat("AIBot ready. Commands: goal <item>, goto x y z, compare astar bfs greedy, tour, stop, help")
            if not getattr(self, "_threads_started", False):
                self._threads_started = True
                threading.Thread(target=self._worker, daemon=True).start()
                threading.Thread(target=self._reactive_loop, daemon=True).start()

        @On(bot, "chat")
        def on_chat(this, username, message, *args):
            if username == bot.username:
                return
            message = str(message).strip()
            state.log(f"<{username}> {message}")
            if message.lower() in ("stop", "cancel"):
                self.stop()
                return
            self.commands.put((username, message))

        @On(bot, "kicked")
        def on_kicked(this, reason, *args):
            state.update(status="kicked")
            state.log(f"kicked: {reason}")

        @On(bot, "error")
        def on_error(this, err, *args):
            state.log(f"error: {err}")

        @On(bot, "end")
        def on_end(this, *args):
            state.update(status="disconnected")
            state.log("disconnected")

    def say(self, msg):
        state.log("AIBot: " + msg)
        try:
            self.bot.chat(msg[:250])
        except Exception:
            pass

    def stop(self):
        self.user_stop = True
        helpers.stop(self.bot)
        with self.commands.mutex:
            self.commands.queue.clear()
        self.say("stopped")

    # ------------------------------------------------------------- perception
    def position(self):
        p = self.bot.entity.position
        x, y, z = math.floor(p.x), math.floor(p.y + 0.01), math.floor(p.z)
        return (x, y, z)

    def inventory(self):
        inv = json.loads(helpers.inventory(self.bot))
        state.update(inventory=inv, pos=list(self.position()))
        return inv

    def snapshot(self, a, b, pad=10, vpad=8):
        """Scan the box containing a and b (+ margins) into a GridWorld."""
        x0, x1 = min(a[0], b[0]) - pad, max(a[0], b[0]) + pad
        z0, z1 = min(a[2], b[2]) - pad, max(a[2], b[2]) + pad
        y0, y1 = min(a[1], b[1]) - vpad, max(a[1], b[1]) + vpad
        sx, sy, sz = x1 - x0 + 1, y1 - y0 + 1, z1 - z0 + 1
        t0 = time.perf_counter()
        data = helpers.scan(self.bot, x0, y0, z0, sx, sy, sz, timeout=120)
        world = GridWorld((x0, y0, z0), (sx, sy, sz), str(data))
        state.log(f"scanned {sx}x{sy}x{sz} blocks in {(time.perf_counter() - t0) * 1000:.0f} ms")
        return world

    def start_cell(self, world):
        s = self.position()
        if not world.passable(*s):                     # standing on a slab, path, farmland...
            s = (s[0], s[1] + 1, s[2])
        return s

    # ---------------------------------------------------------------- movement
    def goto(self, target, reach=None, allow_dig=False, algo="astar", tries=4, quiet=False):
        """Plan with our own search algorithm, then walk the path. Re-plans if stuck."""
        target = tuple(int(v) for v in target)
        for attempt in range(tries):
            if self.user_stop:
                return False
            me = self.position()
            # target too far for one snapshot: aim for an intermediate point first
            dx, dz = target[0] - me[0], target[2] - me[2]
            far = math.hypot(dx, dz)
            hop = target
            limit = MAX_BOX - 30
            if far > limit:
                k = limit / far
                hop = (me[0] + round(dx * k), target[1], me[2] + round(dz * k))
            world = self.snapshot(me, hop)
            start = self.start_cell(world)
            goal, hop_reach = hop, reach
            if hop != target:
                hop_reach = 6
            elif reach is None and not world.standable(*goal):
                fixed = world.nearest_standable_in_column(*goal)
                goal, hop_reach = (fixed, None) if fixed else (goal, 2.0)
            problem = search.PathProblem(world, start, goal, reach=hop_reach, allow_dig=allow_dig)
            res = search.run(algo, problem)
            self.publish_search(res, world, start, goal, source="live")
            if not res.found:
                if not allow_dig:
                    state.log("no walking path, retrying with digging allowed")
                    allow_dig = True
                    continue
                (state.log if quiet else self.say)(f"{algo}: no path to {goal}")
                return False
            steps = [[p[0], p[1], p[2], [list(c) for c in p[3]]] for p in res.path]
            out = json.loads(helpers.followPath(self.bot, json.dumps(steps), timeout=JS_TIMEOUT))
            if out["ok"]:
                if hop == target:
                    return True
                continue
            if out.get("reason") == "stopped":
                if self.user_stop:
                    return False
                self._wait_reactive()
                continue
            state.log(f"path following failed ({out.get('reason')}), re-planning")
        return False

    def _wait_reactive(self):
        while self.reacting and not self.user_stop:
            time.sleep(0.2)

    def publish_search(self, res, world, start, goal, source):
        view = state.search_view(res, world, start, goal)
        state.update(search=view)
        stats.append("search_runs.csv", {"source": source, "start": start, "goal": goal,
                                         "box": f"{world.sx}x{world.sy}x{world.sz}",
                                         "allow_dig": res.path and any(p[3] for p in res.path),
                                         **res.summary()})
        state.log(f"{res.algo}: {'found' if res.found else 'NO path'} · expanded {res.expanded}"
                  f" · {res.length} moves · cost {res.cost:.1f} · {res.time_ms:.1f} ms")

    # ------------------------------------------------------------- the worker
    def _worker(self):
        while True:
            user, msg = self.commands.get()
            self.user_stop = False
            try:
                self.handle(user, msg)
            except Exception as e:                      # keep the bot alive in the demo
                state.log(f"command failed: {e!r}")
                self.say(f"error: {e}")
            state.update(status="ready")

    def handle(self, user, msg):
        parts = msg.split()
        if not parts:
            return
        cmd, args = parts[0].lower(), parts[1:]
        if cmd == "help":
            self.say("goal <item> [n] | plan <item> | goto x y z [astar|bfs|greedy] | come | "
                     "compare astar bfs greedy [x y z] | tour [n] | inv | stop")
        elif cmd in ("goal", "plan") and args:
            n = int(args[1]) if len(args) > 1 and args[1].isdigit() else 1
            self.achieve(args[0].lower(), n, execute=(cmd == "goal"))
        elif cmd == "goto" and len(args) >= 3:
            algo = args[3].lower() if len(args) > 3 else "astar"
            target = tuple(int(float(a)) for a in args[:3])
            self.last_target = target
            state.update(status=f"goto {target} ({algo})")
            ok = self.goto(target, algo=algo)
            self.say(f"arrived at {target}" if ok else f"could not reach {target}")
        elif cmd == "come":
            player = self.bot.players[user]
            if not player or not player.entity:
                self.say("I can't see you")
                return
            p = player.entity.position
            target = (math.floor(p.x), math.floor(p.y), math.floor(p.z))
            self.last_target = target
            ok = self.goto(target, reach=2.5)
            self.say("here!" if ok else "I couldn't reach you")
        elif cmd == "compare":
            algos = [a.lower() for a in args if a.lower() in search.ALGORITHMS] or ["astar", "bfs", "greedy"]
            nums = [a for a in args if a.lstrip("-").isdigit()]
            target = tuple(int(v) for v in nums[:3]) if len(nums) >= 3 else None
            self.compare(algos, target)
        elif cmd == "tour":
            n = int(args[0]) if args and args[0].isdigit() else 12
            self.tour_demo(n)
        elif cmd == "inv":
            inv = self.inventory()
            self.say(", ".join(f"{k} x{v}" for k, v in inv.items()) or "empty inventory")
        else:
            self.say("unknown command, say help")

    # ------------------------------------------------- logic: goal -> plan -> act
    def achieve(self, item, qty=1, execute=True):
        inv = logic.generic_inventory(self.inventory())
        if json.loads(helpers.nearestTable(self.bot, 24)):
            inv["crafting_table"] = inv.get("crafting_table", 0) + 1   # a placed table counts
        if item not in logic.KB and inv.get(item, 0) < qty:
            self.say(f"I have no rule to obtain {item}. Known: {', '.join(sorted(logic.KB))}")
            return
        tree, raw_steps = logic.Planner().plan(item, qty, inv)
        steps = logic.optimize_plan(raw_steps)
        for s in steps:
            s["status"] = "pending"
        state.update(goal=f"{item} x{qty}", tree=tree, plan=steps)
        state.log("goal tree:\n" + logic.tree_to_text(tree))
        stats.append("plans.csv", {"goal": item, "qty": qty, "raw_steps": len(raw_steps),
                                   "optimized_steps": len(steps), "inventory": json.dumps(inv)})
        if not steps:
            self.say(f"I already have {item}")
            return
        self.say(f"plan for {item}: " + " > ".join(
            f"{s['action']} {s['item']}" for s in steps) + f" ({len(raw_steps)} -> {len(steps)} steps)")
        if not execute:
            return
        for s in steps:
            if self.user_stop:
                return
            s["status"] = "doing"
            state.update(plan=steps, status=f"{s['action']} {s['item']}")
            ok, note = (self.gather(s) if s["action"] == "gather" else self.craft(s))
            s["status"], s["note"] = ("done" if ok else "failed"), note
            state.update(plan=steps)
            if not ok:
                self.say(f"failed at {s['action']} {s['item']}: {note}")
                return
        self.inventory()
        self.say(f"goal reached: {item} x{qty}")

    # ------------------------------------------------------------ gather step
    def gather(self, step):
        item, need = step["item"], step["count"]
        count = lambda: logic.generic_inventory(self.inventory()).get(item, 0)
        target_total = count() + need
        dig = step.get("tool") is not None                 # stone & ores: allowed to dig tunnels
        failures = set()
        for _round in range(6):
            if count() >= target_total:
                return True, f"got {need}"
            me = self.position()
            found = json.loads(helpers.findBlocks(self.bot, json.dumps(step["blocks"]), 48, 80))
            found = [tuple(p) for p in found if tuple(p) not in failures
                     and (dig or me[1] - 4 <= p[1] <= me[1] + 4)]
            if not found:
                return False, f"no {item} block found nearby"
            found.sort(key=lambda p: mh.dist(me, p))
            points = found[:10]
            order = self.optimise_order(points, me)          # metaheuristic
            for i in order:
                if self.user_stop or count() >= target_total:
                    break
                block = points[i]
                state.update(status=f"gather {item}: going to {block}")
                if not self.goto(block, reach=4.0, allow_dig=dig, quiet=True):
                    failures.add(block)
                    continue
                res = json.loads(helpers.digBlock(self.bot, *block, timeout=JS_TIMEOUT))
                if not res["ok"]:
                    failures.add(block)
                    continue
                self.pick_up_drops()
        return (count() >= target_total), f"{count()}/{target_total}"

    def pick_up_drops(self):
        time.sleep(0.4)
        for _ in range(3):
            drop = json.loads(helpers.nearestDrop(self.bot, 6))
            if not drop:
                return
            self.goto(tuple(drop), reach=None, tries=1, quiet=True)
            time.sleep(0.3)

    def optimise_order(self, points, start, publish=True):
        greedy = mh.greedy_order(points, start)
        ga = mh.genetic_algorithm(points, start, generations=120)
        sa = mh.simulated_annealing(points, start)
        results = [greedy, ga, sa]
        if len(points) <= 8:
            results.append(mh.brute_force(points, start))
        if publish:
            state.update(tour=state.tour_view(points, start, results))
        for r in results:
            stats.append("tour_runs.csv", {"source": "live", "n_points": len(points),
                                           "method": r["method"], "length": round(r["length"], 3),
                                           "time_ms": round(r["time_ms"], 2)})
        stats.write_curve("ga_curve_last.csv", ga["curve"])
        stats.write_curve("sa_curve_last.csv", sa["curve"])
        state.log(f"tour of {len(points)} blocks: greedy {greedy['length']:.1f}, "
                  f"GA {ga['length']:.1f}, SA {sa['length']:.1f}")
        best = min((greedy, ga, sa), key=lambda r: r["length"])
        return best["order"]

    def tour_demo(self, n):
        me = self.position()
        blocks = logic.KB["log"].blocks
        found = json.loads(helpers.findBlocks(self.bot, json.dumps(blocks), 64, 200))
        if len(found) < 3:
            self.say("not enough trees around for a tour")
            return
        # one block per tree trunk (same x,z) so the tour visits n different trees
        trunks = {}
        for p in found:
            trunks.setdefault((p[0], p[2]), tuple(p))
        points = sorted(trunks.values(), key=lambda p: mh.dist(me, p))[:n]
        self.optimise_order(points, me)
        t = state.snapshot()["tour"]["results"]
        self.say(f"tour of {len(points)} trees: greedy {t['greedy']['length']}, "
                 f"GA {t['ga']['length']}, SA {t['sa']['length']}")

    # ------------------------------------------------------------- craft step
    def craft(self, step):
        item = step["item"]
        name = item
        inv = self.inventory()
        if item == "planks":                                 # pick the wood type we have
            logs = {k: v for k, v in inv.items() if logic.generic_name(k) == "log"}
            if not logs:
                return False, "no logs"
            name = max(logs, key=logs.get).replace("_log", "_planks")
        if step.get("station") == "crafting_table":
            pos = json.loads(helpers.nearestTable(self.bot, 32))
            if pos:
                if mh.dist(self.position(), pos) > 3.5:
                    self.goto(tuple(pos), reach=3.5)
            else:
                placed = json.loads(helpers.placeTable(self.bot, timeout=JS_TIMEOUT))
                if not placed["ok"]:
                    return False, placed["reason"]
                state.log(f"placed crafting table at {placed['pos']}")
        res = json.loads(helpers.craft(self.bot, name, step["batches"], timeout=JS_TIMEOUT))
        self.inventory()
        return res["ok"], res.get("reason", f"crafted {name}")

    # --------------------------------------------------------- search compare
    def compare(self, algos, target=None):
        me = self.position()
        if target is None:
            target = self.last_target
        if target is None:                                   # pick a random spot 20-30 blocks away
            world = self.snapshot(me, me, pad=32)
            rnd = random.Random()
            for _ in range(4000):
                x = me[0] + rnd.randint(-30, 30); z = me[2] + rnd.randint(-30, 30)
                if 20 <= math.hypot(x - me[0], z - me[2]) <= 30:
                    c = world.nearest_standable_in_column(x, me[1], z, span=6)
                    if c:
                        target = c
                        break
            if target is None:
                self.say("no target found, use: compare astar bfs greedy x y z")
                return
        world = self.snapshot(me, target)
        start = self.start_cell(world)
        goal = target if world.standable(*target) else (world.nearest_standable_in_column(*target) or target)
        views, lines = [], []
        for a in algos:
            res = search.run(a, search.PathProblem(world, start, goal))
            views.append(state.search_view(res, world, start, goal))
            stats.append("search_runs.csv", {"source": "compare", "start": start, "goal": goal,
                                             "box": f"{world.sx}x{world.sy}x{world.sz}",
                                             "allow_dig": False, **res.summary()})
            lines.append(f"{a}: {res.expanded} nodes, {res.length} moves, cost {res.cost:.1f}, {res.time_ms:.0f}ms")
        state.update(compare=views, search=views[0])
        self.last_target = goal
        self.say(f"compare to {goal}: " + " | ".join(lines))

    # ------------------------------------------------- forward-chaining loop
    def _reactive_loop(self):
        while True:
            time.sleep(1.0)
            try:
                raw = json.loads(helpers.facts(self.bot))
            except Exception:
                continue
            facts = logic.observe(raw)
            facts, trace, actions = logic.forward_chain(facts)
            action = logic.choose_action(actions)
            state.update(pos=raw["pos"],
                         reactive={"facts": sorted(facts), "trace": trace, "action": action,
                                   "raw": raw})
            if "time_night" not in facts:
                self.night_warned = False
            if action in ("flee", "attack", "eat"):
                self.reacting = True
                try:
                    helpers.stop(self.bot)                   # interrupt the current path
                    fn = {"flee": helpers.flee, "attack": helpers.attack, "eat": helpers.eat}[action]
                    state.log(f"reactive rule -> {action}: {fn(self.bot, timeout=30)}")
                finally:
                    self.reacting = False
            elif action == "warn_night" and not self.night_warned:
                self.night_warned = True
                self.say("It is night: hostile mobs may spawn, I will stay alert.")
