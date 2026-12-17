"""CSV logging of every experiment, for the report charts (see charts.py)."""
import csv
import os
import threading
import time

STATS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stats")
_lock = threading.Lock()


def append(filename, row):
    os.makedirs(STATS_DIR, exist_ok=True)
    path = os.path.join(STATS_DIR, filename)
    row = {"timestamp": time.strftime("%Y-%m-%d %H:%M:%S"), **row}
    with _lock:
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(row.keys()))
            if new:
                w.writeheader()
            w.writerow(row)
    return path


def write_curve(filename, rows):
    os.makedirs(STATS_DIR, exist_ok=True)
    path = os.path.join(STATS_DIR, filename)
    if not rows:
        return path
    with _lock, open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return path
