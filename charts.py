"""Turn the CSV files of stats/ into PNG charts for the report (stats/charts/)."""
import csv
import os
import statistics
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from ai.stats import STATS_DIR

OUT = os.path.join(STATS_DIR, "charts")
COLORS = {"astar": "#2a9d8f", "bfs": "#457b9d", "greedy": "#e9c46a",
          "ga": "#e76f51", "sa": "#8e7dbe", "exact": "#264653"}


def read(name):
    path = os.path.join(STATS_DIR, name)
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return list(csv.DictReader(f))


def save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, name), dpi=150)
    plt.close(fig)
    print("  ", os.path.join(OUT, name))


def search_charts():
    rows = [r for r in read("search_runs.csv") if r["found"] == "True"]
    if not rows:
        return
    algos = ["astar", "bfs", "greedy"]
    by = {a: [r for r in rows if r["algo"] == a] for a in algos}
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.6))
    for ax, key, title in zip(axes, ("expanded", "cost", "time_ms"),
                              ("Nodes expanded", "Path cost", "Time (ms)")):
        means = [statistics.mean(float(r[key]) for r in by[a]) if by[a] else 0 for a in algos]
        ax.bar(algos, means, color=[COLORS[a] for a in algos])
        ax.set_title(title)
        for i, m in enumerate(means):
            ax.text(i, m, f"{m:.1f}", ha="center", va="bottom", fontsize=9)
    save(fig, "search_comparison.png")

    fig, ax = plt.subplots(figsize=(6, 4))
    for a in algos:
        ax.scatter([float(r["path_len"]) for r in by[a]], [float(r["expanded"]) for r in by[a]],
                   s=12, label=a, color=COLORS[a], alpha=.7)
    ax.set_xlabel("path length (moves)"); ax.set_ylabel("nodes expanded"); ax.legend()
    ax.set_title("Search effort vs distance")
    save(fig, "search_effort_vs_distance.png")


def tour_charts():
    rows = read("tour_runs.csv")
    if not rows:
        return
    acc = defaultdict(lambda: defaultdict(list))
    for r in rows:
        acc[r["method"]][int(r["n_points"])].append(float(r["length"]))
    fig, ax = plt.subplots(figsize=(6.5, 4))
    for m, d in acc.items():
        ns = sorted(d)
        ax.plot(ns, [statistics.mean(d[n]) for n in ns], marker="o", label=m, color=COLORS.get(m))
    ax.set_xlabel("number of resource blocks"); ax.set_ylabel("mean tour length (blocks)")
    ax.set_title("Visiting order: greedy vs GA vs SA"); ax.legend()
    save(fig, "tour_comparison.png")


def curve_charts():
    for tag in ("sim", "last"):
        ga, sa = read(f"ga_curve_{tag}.csv"), read(f"sa_curve_{tag}.csv")
        if not ga:
            continue
        fig, ax = plt.subplots(1, 2, figsize=(11, 3.6))
        ax[0].plot([float(r["best"]) for r in ga], color=COLORS["ga"], label="best")
        ax[0].plot([float(r["avg"]) for r in ga], color=COLORS["ga"], alpha=.4, label="population average")
        ax[0].set_title("Genetic algorithm"); ax[0].set_xlabel("generation"); ax[0].set_ylabel("tour length")
        ax[0].legend()
        if sa:
            ax[1].plot([float(r["current"]) for r in sa], color=COLORS["sa"], alpha=.4, label="current")
            ax[1].plot([float(r["best"]) for r in sa], color=COLORS["sa"], label="best")
            ax2 = ax[1].twinx(); ax2.plot([float(r["temp"]) for r in sa], color="gray", ls="--", lw=1)
            ax2.set_ylabel("temperature", color="gray")
            ax[1].set_title("Simulated annealing"); ax[1].set_xlabel("temperature step"); ax[1].legend()
        save(fig, f"fitness_curves_{tag}.png")


def plan_charts():
    rows = read("plans.csv")
    if not rows:
        return
    latest = {}
    for r in rows:
        if r["inventory"] == "{}":
            latest[r["goal"]] = r
    goals = list(latest)
    fig, ax = plt.subplots(figsize=(9, 3.8))
    x = range(len(goals))
    ax.bar([i - .2 for i in x], [int(latest[g]["raw_steps"]) for g in goals], .4, label="raw plan")
    ax.bar([i + .2 for i in x], [int(latest[g]["optimized_steps"]) for g in goals], .4, label="optimised")
    ax.set_xticks(list(x)); ax.set_xticklabels(goals, rotation=40, ha="right")
    ax.set_ylabel("steps"); ax.set_title("Backward chaining plan length"); ax.legend()
    save(fig, "plan_lengths.png")


if __name__ == "__main__":
    print("writing charts:")
    search_charts(); tour_charts(); curve_charts(); plan_charts()
