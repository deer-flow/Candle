"""parity.py BASE NEW: grades of the present pipeline against those made through the protocol, trial by trial.

BASE and NEW hold one directory per experiment, each with ``grades.jsonl``. Prints every difference; exits 1 when a verdict differs.
"""

import json
import sys
from pathlib import Path

TIMES = ("wall_seconds", "llm_latency_ms")


def rows(path: Path) -> dict:
    return {(row.get("task_id") or row["task"], row["arm"], row["rep"]): row for row in map(json.loads, path.read_text().splitlines())}


base, new = map(Path, sys.argv[1:])
bad = 0
for name in ("smoke", "compaction-observation", "system-prompt-stability"):
    left, right = rows(base / name / "grades.jsonl"), rows(new / name / "grades.jsonl")
    assert left.keys() == right.keys(), name
    for key, old in left.items():
        now = right[key]
        verdict = all(old[field] == now[field] for field in ("triage", "passed")) and [(c["id"], c["passed"]) for c in old["checks"]] == [(c["id"], c["passed"]) for c in now["checks"]]
        bad += not verdict
        differs = {m: (v, now["metrics"].get(m)) for m, v in old["metrics"].items() if m not in TIMES and v != now["metrics"].get(m)}
        print(name, *key, "same verdict and checks" if verdict else "DIFFERENT VERDICT", len(old["checks"]), "checks; metrics that differ:", differs or "none")
sys.exit(bool(bad))
