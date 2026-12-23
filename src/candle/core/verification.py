"""Bind an archived report to the exact pipeline invocation that produced it."""

import json
import re
from pathlib import Path

from .archive import _fingerprint

STAGES = ["validate", "plan", "run", "grade", "report"]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def verified_report(root: Path, document: dict, name: str, *, batch: str) -> dict:
    """Verify completed offline pipeline events and archived bytes before applying project policy."""
    events = document["events"]
    _require([e["stage"] for e in events] == STAGES and all(e["exit"] == 0 and e["status"] == "complete" and e["batch"] == batch for e in events), "incomplete pipeline stage")
    validation, plan, run, grade, report = events
    _require(Path(document["archive"]).resolve() == root.resolve() and validation["experiment"] == plan["experiment"] == name, "unexpected pipeline")
    _require(all(re.fullmatch("[0-9a-f]{32}", e["id"]) for e in events), "invalid event ID")
    _require(plan["id"] == run["design"] == run["run"] == grade["run"] == report["run"] and run["id"] == grade["run_event"] == report["run_event"], "wrong run")
    _require(plan["execution_id"] == run["execution_id"] == grade["execution_id"] == report["execution_id"] and not run["live"], "wrong execution")
    _require(grade["id"] == grade["grade"] == report["grade"] and grade["sha256"] == report["grade_sha256"] and grade["grader_source"] == "staged", "wrong grade")
    _require(run["sha256"] == grade["evidence_sha256"] == report["evidence_sha256"], "different evidence")
    for folder, key, event in (("designs", plan["id"], plan), ("runs", run["run"], run), ("grades", grade["id"], grade), ("reports", report["id"], report)):
        _require(_fingerprint(root / folder / key) == event["sha256"], f"{folder} digest mismatch")

    data = json.loads((root / "reports" / report["id"] / "report.json").read_text(encoding="utf-8"))
    meta = data["archive"]
    _require(meta["report"] == report["id"] and all(meta[key] == report[key] for key in ("run", "grade", "grade_sha256", "execution_id", "evidence_sha256", "batch")), "wrong report version")
    return data
