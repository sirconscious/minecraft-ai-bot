"""Family 2: LOGIC / SYMBOLIC AI.

Part A - Knowledge base of crafting rules + BACKWARD CHAINING
    Each rule is a Horn clause, e.g.
        have(planks, 3) AND have(stick, 2) AND near(crafting_table)  =>  have(wooden_pickaxe, 1)
        tool(wooden_pickaxe) AND mine(stone)                         =>  have(cobblestone, 1)
    To prove the goal have(X) we look for a rule whose conclusion is X, then try to prove
    every premise (recursively). The recursion builds a GOAL TREE (AND tree), and the
    post-order of the tree is an executable PLAN.

Part B - Reactive rules + FORWARD CHAINING
    From facts observed in the world (time, health, mobs...) we fire every rule whose
    premises are all true, add its conclusion as a new fact, and repeat until nothing
    new can be derived (fixpoint). Conclusions starting with "action:" are what the
    bot should do right now.
"""
import math
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Knowledge base
# ---------------------------------------------------------------------------
# Generic names: "log" means any *_log, "planks" any *_planks (oak, birch, spruce...).


@dataclass
class Rule:
    item: str
    kind: str                       # "craft" or "gather"
    needs: dict = field(default_factory=dict)    # ingredients consumed (craft)
    yields: int = 1                 # how many items one craft gives
    station: str = None             # block that must be nearby (crafting_table)
    tool: str = None                # tool needed in inventory (gather)
    blocks: list = field(default_factory=list)  # block names to mine (gather)

    def as_clause(self):
        pre = [f"have({k},{v})" for k, v in self.needs.items()]
        if self.station:
            pre.append(f"near({self.station})")
        if self.tool:
            pre.append(f"tool({self.tool})")
        if self.kind == "gather":
            pre.append(f"mine({'|'.join(self.blocks)})")
        return f"{' AND '.join(pre)}  =>  have({self.item},{self.yields})"


KB = {r.item: r for r in [
    Rule("log", "gather", blocks=["oak_log", "birch_log", "spruce_log", "jungle_log",
                                   "acacia_log", "dark_oak_log", "mangrove_log", "cherry_log"]),
    Rule("planks", "craft", {"log": 1}, yields=4),
    Rule("stick", "craft", {"planks": 2}, yields=4),
    Rule("crafting_table", "craft", {"planks": 4}),
    Rule("wooden_pickaxe", "craft", {"planks": 3, "stick": 2}, station="crafting_table"),
    Rule("wooden_axe", "craft", {"planks": 3, "stick": 2}, station="crafting_table"),
    Rule("wooden_sword", "craft", {"planks": 2, "stick": 1}, station="crafting_table"),
    Rule("wooden_shovel", "craft", {"planks": 1, "stick": 2}, station="crafting_table"),
    Rule("cobblestone", "gather", tool="wooden_pickaxe", blocks=["stone", "cobblestone"]),
    Rule("stone_pickaxe", "craft", {"cobblestone": 3, "stick": 2}, station="crafting_table"),
    Rule("stone_axe", "craft", {"cobblestone": 3, "stick": 2}, station="crafting_table"),
    Rule("stone_sword", "craft", {"cobblestone": 2, "stick": 1}, station="crafting_table"),
    Rule("furnace", "craft", {"cobblestone": 8}, station="crafting_table"),
    Rule("coal", "gather", tool="wooden_pickaxe", blocks=["coal_ore", "deepslate_coal_ore"]),
    Rule("torch", "craft", {"coal": 1, "stick": 1}, yields=4),
    Rule("chest", "craft", {"planks": 8}, station="crafting_table"),
]}

# A better tool also satisfies a requirement for a weaker one.
TOOL_TIERS = {
    "wooden_pickaxe": ["wooden_pickaxe", "stone_pickaxe", "iron_pickaxe", "diamond_pickaxe",
                       "netherite_pickaxe"],
}


def generic_name(mc_name):
    """oak_log -> log, birch_planks -> planks, anything else unchanged."""
    if mc_name.endswith("_log") and not mc_name.startswith("stripped"):
        return "log"
    if mc_name.endswith("_planks"):
        return "planks"
    return mc_name


def generic_inventory(mc_inventory):
    inv = {}
    for name, n in mc_inventory.items():
        g = generic_name(name)
        inv[g] = inv.get(g, 0) + n
    return inv


def has_tool(inv, tool):
    return any(inv.get(t, 0) > 0 for t in TOOL_TIERS.get(tool, [tool]))


# ---------------------------------------------------------------------------
# Backward chaining
# ---------------------------------------------------------------------------
class Planner:
    """plan(goal) -> (goal_tree, plan_steps).

    The inventory is copied and updated while we reason ("if I craft 4 planks I will
    have 4 planks"), so shared sub-goals are not counted twice."""

    def __init__(self, kb=KB):
        self.kb = kb

    def plan(self, goal, qty, inventory):
        self.inv = dict(inventory)
        self.steps, self._id = [], 0
        tree = self._prove(goal, qty, depth=0)
        return tree, self.steps

    def _node(self, item, qty, how, rule=None):
        self._id += 1
        return {"id": self._id, "item": item, "qty": qty, "how": how,
                "rule": rule.as_clause() if rule else None, "children": [], "status": "pending"}

    def _prove(self, item, qty, depth):
        if depth > 12:
            raise ValueError(f"rule loop while proving {item}")
        have = self.inv.get(item, 0)
        if have >= qty:                                   # fact already true
            self.inv[item] = have - qty
            return self._node(item, qty, "have")
        missing = qty - have
        self.inv[item] = 0
        rule = self.kb.get(item)
        if rule is None:
            node = self._node(item, missing, "unknown")
            node["status"] = "failed"
            return node
        node = self._node(item, missing, rule.kind, rule)
        if have:
            node["children"].append(self._node(item, have, "have"))

        if rule.kind == "craft":
            batches = math.ceil(missing / rule.yields)
            for ing, n in rule.needs.items():                    # AND: every premise
                node["children"].append(self._prove(ing, n * batches, depth + 1))
            if rule.station:
                node["children"].append(self._require_kept(rule.station, depth))
            node["batches"] = batches
            self.steps.append({"node": node["id"], "action": "craft", "item": item,
                               "batches": batches, "station": rule.station})
            self.inv[item] = self.inv.get(item, 0) + batches * rule.yields - missing
        else:  # gather
            if rule.tool:
                node["children"].append(self._require_kept(rule.tool, depth))
            self.steps.append({"node": node["id"], "action": "gather", "item": item,
                               "count": missing, "blocks": rule.blocks, "tool": rule.tool})
        return node

    def _require_kept(self, item, depth):
        """A station or tool must exist but is not consumed."""
        if has_tool(self.inv, item):
            return self._node(item, 1, "have")
        child = self._prove(item, 1, depth + 1)
        self.inv[item] = self.inv.get(item, 0) + 1   # it is still there after use
        return child


def tree_to_text(node, indent=0):
    """Readable goal tree (for the console and the report)."""
    tag = {"have": "✓ have", "craft": "craft", "gather": "gather", "unknown": "?? no rule"}[node["how"]]
    line = "  " * indent + f"{node['item']} x{node['qty']}  [{tag}]"
    return "\n".join([line] + [tree_to_text(c, indent + 1) for c in node["children"]])


# ---------------------------------------------------------------------------
# Forward chaining (reactive behaviour)
# ---------------------------------------------------------------------------
@dataclass
class FRule:
    name: str
    premises: list          # literals; "not x" means x must be absent
    conclusion: str

    def holds(self, facts):
        for p in self.premises:
            if p.startswith("not "):
                if p[4:] in facts:
                    return False
            elif p not in facts:
                return False
        return True


REACTIVE_RULES = [
    FRule("R1 night",        ["time_night"],                         "dangerous_time"),
    FRule("R2 threat",       ["hostile_near"],                       "threat"),
    FRule("R3 weak",         ["health_low"],                         "vulnerable"),
    FRule("R4 flee",         ["threat", "vulnerable"],               "action:flee"),
    FRule("R5 fight",        ["threat", "not vulnerable"],           "action:attack"),
    FRule("R6 eat",          ["hungry", "has_food", "not threat"],   "action:eat"),
    FRule("R7 night alert",  ["dangerous_time", "not threat"],       "action:warn_night"),
    FRule("R8 rest",         ["vulnerable", "not threat", "not has_food"], "action:pause"),
]


def observe(raw):
    """Turn raw numbers from the game into symbolic facts."""
    facts = set()
    t = raw.get("time", 0) % 24000
    if 13000 <= t <= 23000:
        facts.add("time_night")
    if raw.get("hostile_dist") is not None and raw["hostile_dist"] < 8:
        facts.add("hostile_near")
    if raw.get("health", 20) <= 8:
        facts.add("health_low")
    if raw.get("food", 20) <= 14:
        facts.add("hungry")
    if raw.get("has_food"):
        facts.add("has_food")
    return facts


def forward_chain(facts, rules=REACTIVE_RULES):
    """Fire rules until fixpoint. Returns (all_facts, trace of fired rules, actions)."""
    facts = set(facts)
    trace, changed = [], True
    while changed:
        changed = False
        for r in rules:
            if r.conclusion not in facts and r.holds(facts):
                facts.add(r.conclusion)
                trace.append(f"{r.name}: {' ∧ '.join(r.premises)} → {r.conclusion}")
                changed = True
    actions = sorted(f[7:] for f in facts if f.startswith("action:"))
    return facts, trace, actions


ACTION_PRIORITY = ["flee", "attack", "eat", "pause", "warn_night"]


def choose_action(actions):
    for a in ACTION_PRIORITY:
        if a in actions:
            return a
    return None


def optimize_plan(steps, kb=KB):
    """Merge repeated steps so the bot does not go back to the forest three times.
    - all 'gather X' steps are merged into the first one (gathering earlier never hurts)
    - 'craft X' steps whose ingredients are only gathered items (planks <- log) are merged
      too, because after merging the gathers those ingredients are already available."""
    def raw_only(item):
        return all(kb.get(i) and kb[i].kind == "gather" for i in kb[item].needs)
    out, first = [], {}
    for s in steps:
        key = (s["action"], s["item"])
        mergeable = s["action"] == "gather" or raw_only(s["item"])
        if mergeable and key in first:
            tgt = first[key]
            if s["action"] == "gather":
                tgt["count"] += s["count"]
            else:
                tgt["batches"] += s["batches"]
            tgt.setdefault("merged_nodes", []).append(s["node"])
            continue
        s = dict(s)
        out.append(s)
        if mergeable:
            first[key] = s
    return out
