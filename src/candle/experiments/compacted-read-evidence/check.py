"""Check the frozen pilot's expectations after verifying its archive. Run in Candle."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from prepare import CASES, HEAD, HERE

from candle.core.config import SCRIPTED_MODEL_USE
from candle.core.verification import verified_report


def require(condition, error):
    if not condition:
        raise ValueError(error)


def check(data):
    experiment = data["experiment"]
    require(experiment["model"]["use"] == SCRIPTED_MODEL_USE, "unexpected model")
    require(
        experiment["git_head"] == HEAD and experiment["git_diff_sha256"] == hashlib.sha256(b"").hexdigest(),
        "expected a clean pinned checkout",
    )
    target = "agents/middlewares/summarization_middleware.py"
    require(not experiment["descriptor_diff"] and experiment["comparison"]["differences"] == [target], "unexpected change")
    a, b = (experiment["subjects"][k] for k in ("control", "treatment"))
    require(
        a["revision"] == b["revision"] == HEAD and a["baseline"] == b["baseline"] == a["tree"] != b["tree"],
        "wrong baseline",
    )
    require(
        a["patch"] is None and b["patch"] == hashlib.sha256((HERE / "project.patch").read_bytes()).hexdigest(),
        "wrong intervention",
    )

    tasks = {f"read-{name}{suffix}" for name in CASES for suffix in ("", "-hidden")}
    keys = {(task, arm, rep) for task in tasks for arm in ("control", "treatment") for rep in (1, 2)}
    for task in tasks:
        control, treatment = (experiment["previews"][arm][task] for arm in ("control", "treatment"))
        require(control["settings_sha256"] == treatment["settings_sha256"], "settings differ across arms")
        for preview, subject in ((control, a), (treatment, b)):
            require(preview["loaded"].get(target) == subject["targets"][target], "preview did not load the expected module")
    rows = data["trial_checks"]
    pairs = data["paired"]
    require(len(rows) == len(keys) and {(r["task_id"], r["arm"], r["rep"]) for r in rows} == keys, "incomplete coverage")
    require(
        not data["unexpected_rows"] and not pairs["excluded_pairs"] and pairs["cost_excluded_pairs"] == 0,
        "unexpected exclusions",
    )
    require(
        all(pairs[k] == len(keys) // 2 for k in ("planned_pairs", "pairs_with_trials", "pairs", "cost_pairs")),
        "incomplete denominator",
    )

    passes = Counter()
    for row in rows:
        task, arm = row["task_id"], row["arm"]
        ambiguous = arm == "control" and not task.startswith("read-ordinary")
        require(row["included"] and row["triage"] == "behavior", "unscored trial")
        require(
            row["passed"] is (not ambiguous) and row["failed_checks"] == (["decision"] if ambiguous else []),
            f"unexpected verdict in {task}/{arm}",
        )
        facts = row["facts"]
        require(facts["scenario.read"] is True and facts["scenario.source"] is True, "missed trigger")
        require(
            facts["decision.possible_outcomes"] == (2 if ambiguous else 1) and facts["decision.matched"] is (not ambiguous),
            "incorrect outcome set",
        )
        require(facts["retained.committed"] is True and facts["retained.current"] == 1, "lost summary or current request")
        require(
            facts["retained.handle_saved"] is task.startswith("read-literal") and facts["retained.handle_shown"] is (task == "read-literal"),
            "unexpected artifact cue",
        )
        passes[arm] += int(row["passed"])
    for arm, count in passes.items():
        require(
            pairs[f"{arm}_passes"] == count and pairs[f"{arm}_pass_rate"] == round(count / pairs["pairs"], 6),
            "inconsistent totals",
        )
    return {"pairs": pairs["pairs"], "cost_pairs": pairs["cost_pairs"], "passes": dict(passes)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("pipeline", type=Path)
    args = parser.parse_args()
    doc = json.loads(args.pipeline.read_text(encoding="utf-8"))
    report = verified_report(args.archive, doc, "compacted-read-evidence", batch="pilot")
    print(json.dumps(check(report), sort_keys=True))
