"""Check the bundled DeerFlow comparisons. Only the reviewed summary goes to stdout."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from candle import __version__
from candle.core.config import SCRIPTED_MODEL_USE
from candle.core.materials.harness import runner_digest
from candle.core.repository import HOST_ENV, run_git
from candle.core.verification import verified_report

PROMPT = "system-prompt-stability"
TASKS = {
    "smoke": {"deliver-csv-summary"},
    "compaction-observation": {"compaction-single", "compaction-none"},
    PROMPT: {"system-stable-first-durable", "system-stable-tool-result"},
}
CLEAN = hashlib.sha256(b"").hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _compaction(report: dict) -> None:
    """The task grades both arms alike. The experiment owns the expected difference."""
    coverage = [r for r in report.get("observations", []) if r["evidence"] == "context_compaction.v1" and r["rep"] == 1]
    observed = {(row["task_id"], row["arm"]): row for row in coverage}
    _require(len(coverage) == len(observed) == 4, "incomplete compaction coverage")
    for row in report["trial_checks"]:
        task, arm = row["task_id"], row["arm"]
        active = task == "compaction-single"
        _require((task, arm) in observed, "missing compaction coverage")
        event = observed[task, arm]
        status = "observed" if active else "no_events_confirmed"
        _require(event["status"] == status and event["expected"] == event["records"] == int(active), "missing compaction coverage")
        if active:
            expected = {"sources.compactions": 1, "sources.turn": 3, "summary-request.summary_calls": 1, "summary-request.template_markers.active_user_requirements": int(arm == "treatment")}
        else:
            expected = {"no-compaction.compactions": 0, "no-summary-call.summary_calls": 0}
        _require(all(type(row["facts"].get(k)) is int and row["facts"][k] == value for k, value in expected.items()), "unexpected compaction or missing template marker")


def _prompt(report: dict, head: str) -> None:
    subjects = report["experiment"]["subjects"]
    a, b = subjects["control"], subjects["treatment"]
    _require(a["revision"] == b["revision"] == head and a["baseline"] == b["baseline"] == b["tree"], "prompt baseline mismatch")
    _require(bool(a["patch"]) and b["patch"] is None and a["tree"] != b["tree"], "expected reverse patch on control only")
    observed = [r for r in report["observations"] if r["evidence"] == "model_requests.v1"]
    # The tool-result case scripts a retry. The durable-context case needs two calls.
    counts = {"system-stable-first-durable": 2, "system-stable-tool-result": 3}
    pairs = {(r["task_id"], r["arm"], r["rep"]) for r in observed if r["status"] == "observed" and r["records"] == counts.get(r["task_id"])}
    _require(len(observed) == len(pairs) == 4 and pairs == {(r["task_id"], r["arm"], r["rep"]) for r in report["trial_checks"]}, "missing prompt observations")


def verify_pipeline(root: Path, document: dict, name: str, expected_head: str, *, expected_runner: str | None = None) -> dict:
    """Apply the expected outcomes of one frozen example to a verified report."""
    data = verified_report(root, document, name, batch="smoke")
    _, plan, run, grade, report = document["events"]
    exp, pairs = data["experiment"], data["paired"]
    if expected_runner is not None:
        runner = exp.get("runner") or {}
        _require(runner.get("version") == __version__ and runner.get("sha256") == expected_runner, "Candle version or digest mismatch")
    _require(exp["git_head"] == expected_head and exp["git_diff_sha256"] == CLEAN, "revision mismatch or dirty checkout")
    _require(exp["name"] == name and exp["batch"] == "smoke" and exp["execution_id"] == report["execution_id"] and exp["model"]["use"] == SCRIPTED_MODEL_USE, "unexpected experiment")
    expected = {(task, arm, 1) for task in TASKS[name] for arm in ("control", "treatment")}
    checks = data["trial_checks"]
    count = len(TASKS[name])
    _require(len(checks) == len(expected) == run["completed"] == plan["planned"] and {(r["task_id"], r["arm"], r["rep"]) for r in checks} == expected, "incomplete trial coverage")
    coverage = (report["pairs"], report["cost_pairs"], pairs["planned_pairs"], pairs["pairs_with_trials"], pairs["pairs"], pairs["cost_pairs"])
    _require(not data["unexpected_rows"] and not pairs["excluded_pairs"] and pairs["cost_excluded_pairs"] == 0 and all(type(n) is int and n == count for n in coverage), "incomplete pair or usage coverage")
    expected_passes = {"control": 0 if name == PROMPT else count, "treatment": count}
    _require(grade["passed"] == sum(expected_passes.values()) and grade["failed"] == len(expected) - grade["passed"] and grade["unscored"] == 0, "scripted outcome failed")
    for row in checks:
        failures = ["system-stable"] if name == PROMPT and row["arm"] == "control" else []
        _require(row["included"] and row["triage"] == "behavior" and row["passed"] is (not failures) and row["failed_checks"] == failures, "unexpected scripted verdict")
    for arm, wanted in expected_passes.items():
        passes, rate = pairs[f"{arm}_passes"], pairs[f"{arm}_pass_rate"]
        _require(type(passes) is int and passes == wanted and type(rate) in (int, float) and rate == wanted / count, "inconsistent aggregate pass rate")
    delta = pairs["pass_rate_delta_pp"]
    _require(type(delta) in (int, float) and delta == (100 if name == PROMPT else 0), "inconsistent aggregate delta")
    summary = {"experiment": name, "report": report["id"], "pairs": pairs["pairs"], "cost_pairs": pairs["cost_pairs"], "passes": expected_passes}
    if name == PROMPT:
        _prompt(data, expected_head)
        summary["control_failures"] = ["system-stable"]
    if name == "compaction-observation":
        _compaction(data)
        summary["active_user_requirements"] = {r["arm"]: r["facts"]["summary-request.template_markers.active_user_requirements"] for r in checks if r["task_id"] == "compaction-single"}
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--deerflow-root", type=Path, default=os.environ.get(HOST_ENV), required=not os.environ.get(HOST_ENV))
    parser.add_argument("--include-prompt", action="store_true", help="Also check the historical #9171 reverse patch")
    parser.add_argument("--expected-runner-sha256", help="Optional independent pin of Candle's executable content")
    args = parser.parse_args()
    root = args.archive.resolve()
    host = args.deerflow_root.resolve()
    digest = runner_digest()
    if args.expected_runner_sha256 is not None and args.expected_runner_sha256 != digest:
        parser.error("Candle digest mismatch")
    try:
        actual = run_git(host, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    except (OSError, ValueError):
        parser.error("cannot resolve the selected checkout")
    if actual != args.expected_head:
        parser.error("DeerFlow revision mismatch")
    summaries = []
    for name in TASKS:
        if name == PROMPT and not args.include_prompt:
            continue
        command = [sys.executable, "-I", "-m", "candle", "pipeline", name, "--deerflow-root", str(host), "--batch", "smoke", "--archive", str(root), "--json"]
        if name != "smoke":
            command.append("--offline-observers")
        result = subprocess.run(command, capture_output=True, check=False)
        if result.returncode:
            raise SystemExit(f"{name} pipeline failed (exit {result.returncode}). Inspect the private archive.")
        try:
            summaries.append(verify_pipeline(root, json.loads(result.stdout), name, args.expected_head, expected_runner=digest))
        except (KeyError, TypeError, OSError, json.JSONDecodeError):
            raise SystemExit(f"{name} rejected: invalid pipeline evidence") from None
        except ValueError as exc:
            raise SystemExit(f"{name} rejected: {exc}") from None
    print(json.dumps({"revision": args.expected_head, "candle": __version__, "runner_sha256": digest, "scripted": summaries}, indent=2))


if __name__ == "__main__":
    main()
