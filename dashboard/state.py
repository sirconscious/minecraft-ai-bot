"""Shared state shown by the web dashboard. The bot (or the offline simulator) writes into
STATE; the Flask server only reads it and sends it as JSON to the browser."""
import threading
import time

LOCK = threading.Lock()
STATE = {
    "mode": "idle",
    "status": "starting",
    "pos": None,
    "inventory": {},
    "goal": None,
    "tree": None,
    "plan": [],
    "search": None,
    "compare": [],
    "tour": None,
    "reactive": {"facts": [], "trace": [], "action": None},
    "log": [],
    "updated": time.time(),
}


def update(**kw):
    with LOCK:
        STATE.update(kw)
        STATE["updated"] = time.time()


def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with LOCK:
        STATE["log"] = (STATE["log"] + [line])[-60:]
        STATE["updated"] = time.time()


def search_view(result, world, start, goal):
    """Project a 3D search onto the x/z plane for the top-down canvas."""
    seen, explored = set(), []
    for n in result.explored:
        k = (n[0], n[2])
        if k not in seen:
            seen.add(k)
            explored.append(k)
    return {
        **result.summary(),
        "start": list(start), "goal": list(goal),
        "box": {"ox": world.ox, "oz": world.oz, "sx": world.sx, "sz": world.sz},
        "terrain": world.top_down(),
        "explored": explored,
        "path": [[p[0], p[1], p[2], len(p[3])] for p in result.path],
    }


def tour_view(points, start, results):
    return {
        "start": list(start),
        "points": [list(p) for p in points],
        "results": {r["method"]: {"order": r["order"], "length": round(r["length"], 2),
                                  "time_ms": round(r["time_ms"], 1)} for r in results},
        "ga_curve": next((r["curve"] for r in results if r["method"] == "ga"), []),
        "sa_curve": next((r["curve"] for r in results if r["method"] == "sa"), []),
    }


def snapshot():
    with LOCK:
        import copy
        return copy.deepcopy(STATE)
