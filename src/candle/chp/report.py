"""Summarize grades by scheduled pair, with separate cost and score denominators."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path

from candle.chp import archive, grade, seal
from candle.chp.dialects import canonical
from candle.chp.progress import locked
from candle.chp.records import Plan
from candle.chp.verdict import SCORED

ARMS = ("control", "treatment")


def _reason(record, plan, slot, root):
    if record["triage"] not in SCORED:
        return record["triage"] + (" " + record["reason"] if record.get("reason") else "")
    if type(record.get("passed")) is not bool:
        return "missing score"
    if plan:
        if record.get("execution_id") != plan.execution_id or record.get("plan_sha256") != plan.sha256 or record.get("order") != slot.order:
            return "foreign trial"
        if record.get("grader_sha256") != plan.grader_sha256[slot.task]:
            return "grader mismatch"
        if record.get("source") != plan.source:
            return "source mismatch"
        if root:
            try:
                trial = archive.read_trial(root, slot, plan)
            except archive.ArchiveError:
                return "broken seal"
            if trial.seal_sha256 != record.get("seal_sha256"):
                return "seal mismatch"
    return None


def _cost_reason(row):
    if not (row.get("metrics") or {}).get("usage_complete"):
        return "incomplete usage"
    rule = next((r for r in row["rules"] if r["rule"] == "usage"), None)
    if not rule or "conflict" in rule["fields"].values():
        return "usage conflict"
    return None


def _coverage():
    return {"measured": 0, "unreported": 0, "invalid": 0, "cache_read_tokens": None, "lead_input_tokens": None, "ratio": None}


def _cache(bucket, row):
    metrics = row["metrics"]
    read, total = metrics.get("cache_read_tokens"), metrics.get("lead_input_tokens")
    if read is None or total is None or total == 0 or row.get("operations", {}).get("lead_input_complete") is False:
        bucket["unreported"] += 1
    elif type(read) is not int or type(total) is not int or not 0 <= read <= total:
        bucket["invalid"] += 1
    else:
        bucket["measured"] += 1
        bucket["cache_read_tokens"] = (bucket["cache_read_tokens"] or 0) + read
        bucket["lead_input_tokens"] = (bucket["lead_input_tokens"] or 0) + total
        bucket["ratio"] = bucket["cache_read_tokens"] / bucket["lead_input_tokens"]


def _operations(rows):
    result = {}
    for row in rows:
        source = row.get("source", "unknown")
        if source not in result:
            result[source] = {
                "unit": {"scripted": "estimated tokens", "live": "provider tokens"}.get(source),
                "records": 0,
                "unavailable": 0,
                "observed_tokens": None,
                "unknown_usage": 0,
                "outcomes": Counter(),
                "assignments": Counter(),
                "problems": Counter(),
                "attempts": Counter(),
                "issues": Counter(),
                "terminal_issues": Counter(),
                "fallbacks": Counter(),
                "by_arm": Counter(),
            }
        counts = result[source]
        op = row.get("operations")
        if not op:
            counts["unavailable"] += 1
            continue
        counts["records"] += 1
        counts["by_arm"][row["arm"]] += 1
        counts["outcomes"][op["outcome"]] += 1
        counts["assignments"][op["assignment"]] += 1
        if op["problem"]:
            counts["problems"][op["problem"]] += 1
        for key in ("attempts", "issues", "terminal_issues", "fallbacks"):
            counts[key].update(op[key])
        counts["unknown_usage"] += op["unknown_usage"]
        if op["attempts"].get("answered", 0) > op["unknown_usage"]:
            counts["observed_tokens"] = (counts["observed_tokens"] or 0) + op["served_tokens"]
    for counts in result.values():
        if counts["observed_tokens"] == 0 and (counts["unknown_usage"] or counts["unavailable"]):
            counts["observed_tokens"] = None
    return result


def _publish(rows, plan):
    """Only numeric and boolean leaves named in the frozen task may leave the grade."""
    for row in rows:
        specs = {c.id: c for c in plan.tasks[row["task"]].checks if c.type == "probe"} if plan else {}
        for check in row.get("checks", ()):
            if check["id"] not in specs:
                continue
            params = specs[check["id"]].params
            allowed = params.get("publish", [])
            fields = check["fields"]
            public = {}
            for name in allowed if isinstance(allowed, list) else ():
                if not isinstance(name, str):
                    continue
                value = fields
                for key in name.split("."):
                    value = value.get(key) if isinstance(value, dict) else None
                public[name] = value if type(value) in (int, float, bool) else None
            yield {
                "task": row["task"],
                "arm": row["arm"],
                "rep": row["rep"],
                "id": check["id"],
                "passed": check["passed"],
                "fields": public,
                "field_count": len(fields),
            }


def compare(rows: Sequence[dict], plan: Plan | None = None, root: Path | None = None) -> dict:
    groups = defaultdict(list)
    slots = {(s.task, s.rep, s.arm): s for s in plan.schedule} if plan else {}
    pairs = dict.fromkeys((task, rep) for task, rep, _ in slots)
    for row in rows:
        key = row["task"], row["rep"], row["arm"]
        if key[-1] not in ARMS or plan and key not in slots:
            raise ValueError("unscheduled grade")
        groups[key].append(row)
        pairs[key[:2]] = None
    included, excluded, costs, unpriced = [], [], [], []
    coverage = defaultdict(lambda: {"states": Counter(), "levels": Counter()})
    cache = defaultdict(lambda: {arm: {pos: _coverage() for pos in ("first", "second", "unknown")} for arm in ARMS})
    passed = Counter()
    for task, rep in pairs:
        identity = {"task": task, "rep": rep}
        arms, reasons = {}, {}
        for arm in ARMS:
            key = task, rep, arm
            group = groups[key]
            if len(group) != 1:
                reasons[arm] = "duplicate grade" if group else "missing grade"
                continue
            row = group[0]
            arms[arm] = row
            if reason := _reason(row, plan, slots.get(key), root):
                reasons[arm] = reason
            for tap, level in row.get("levels", {}).items():
                coverage[tap]["states"][level["state"]] += 1
                coverage[tap]["levels"][level["level"] or "unknown"] += 1
        if not reasons:
            for name in ("grader_sha256", "graded_with_sha256", "execution_id", "plan_sha256", "source"):
                if arms["control"].get(name) != arms["treatment"].get(name):
                    reasons["pair"] = f"different {name}"
                    break
        if reasons:
            excluded.append({**identity, "reasons": reasons})
            continue
        score = {a: row["passed"] for a, row in arms.items()}
        passed.update(a for a, ok in score.items() if ok)
        included.append({**identity, **score})
        if plan and plan.effect == "launch":
            a, b = (arms[arm].get("wire_sha256") for arm in ARMS)
            included[-1]["effect"] = "shown" if a and b and a != b else "not shown"
        reasons = {a: reason for a, row in arms.items() if (reason := _cost_reason(row))}
        if reasons:
            unpriced.append({**identity, "reasons": reasons})
        else:
            tokens = {a: row["metrics"]["total_tokens"] for a, row in arms.items()}
            source = arms["control"].get("source", "unknown")
            costs.append({**identity, "source": source, **tokens, "delta": tokens["treatment"] - tokens["control"]})
            orders = [row.get("order") for row in arms.values()]
            ordered = all(type(order) is int for order in orders) and orders[0] != orders[1]
            for arm, row in arms.items():
                position = "unknown" if not ordered else "first" if row["order"] == min(orders) else "second"
                _cache(cache[source][arm][position], row)
    return {
        "arms": {a: {"passed": passed[a], "scored": len(included)} for a in ARMS},
        "delta_pp": 100 * (passed["treatment"] - passed["control"]) / len(included) if included else None,
        "included": included,
        "excluded": excluded,
        "cost_pairs": costs,
        "cost_excluded": unpriced,
        "coverage": dict(sorted(coverage.items())),
        "cache": dict(cache),
        "operations": _operations(rows),
        "probes": list(_publish(rows, plan)),
        "failures": [
            {"task": row["task"], "arm": row["arm"], "rep": row["rep"], "triage": row["triage"], "failed_checks": [c["id"] for c in row.get("checks", ()) if c["passed"] is not True]} for row in rows if row.get("passed") is not True
        ],
    }


def _grades(root: Path, directory: Path, plan: Plan, receipt: grade.Stage, *, complete: bool):
    data = seal.read_file(grade.stage_path(directory, "grades", receipt.version), "grades.jsonl")
    rows = [archive.parse(line) for line in data.splitlines()]
    if not data.endswith(b"\n") or len(rows) != len(plan.schedule):
        raise ValueError("incomplete grades")
    cells = {(c.task, c.arm): c for c in plan.cells}
    for slot, row in zip(plan.schedule, rows, strict=True):
        expected = {**slot.model_dump(), "execution_id": plan.execution_id, "plan_sha256": plan.sha256, "source": plan.source, "grader_sha256": plan.grader_sha256[slot.task]}
        if not isinstance(row, dict) or "seal_sha256" not in row or any(row.get(k) != v or type(row.get(k)) is not type(v) for k, v in expected.items()):
            raise ValueError("foreign or misplaced grade")
        if not complete and row.get("seal_sha256") is None and row.get("triage") == "eval_error" and row.get("passed") is None:
            continue
        trial = archive.read_trial(root, slot, plan)
        if trial.seal_sha256 != row.get("seal_sha256"):
            raise ValueError("trial seal mismatch")
        if row.get("graded_with_sha256") != grade.grader_digest(plan.tasks[slot.task], cells[slot.task, slot.arm].job.markers, plan.staged):
            raise ValueError("grader mismatch")
    expected = grade.Stage(
        stage="grades",
        version=receipt.version,
        execution_id=plan.execution_id,
        plan_sha256=plan.sha256,
        previous_sha256=grade.evidence_digest(plan, rows),
        history=receipt.history,
        code_sha256=grade.code_digest("grades"),
        file_sha256=archive.sha(data),
    )
    if receipt != expected:
        raise ValueError("invalid grades seal")
    return rows


def _summary(plan, rows, version, parent, history):
    summary = compare(rows, plan)
    if any(row["seal_sha256"] is None for row in rows):
        summary["warning"] = "Diagnostic report. Some scheduled trials could not be verified."
    summary.update(
        execution_id=plan.execution_id,
        plan_sha256=plan.sha256,
        version=version,
        grades_seal_sha256=parent,
        source=plan.source,
        runner_sha256=plan.runner_sha256,
        resources={
            "kind": plan.experiment.place.kind,
            "limits": plan.experiment.place.limits.model_dump(),
            "preview_enforced": plan.place.enforced if plan.place else None,
            "capabilities": plan.manifest.capabilities,
            "build": plan.manifest.build,
        },
    )
    data = (canonical(summary) + "\n").encode()
    receipt = grade.Stage(stage="report", version=version, execution_id=plan.execution_id, plan_sha256=plan.sha256, previous_sha256=parent, history=history, code_sha256=grade.code_digest("report"), file_sha256=archive.sha(data))
    return summary, data, receipt


def report(path: Path, out: Path | None = None) -> dict:
    path = Path(path)
    root = path if path.is_dir() else path.parent
    if root.name == "grades" and not (root / "plan.json").exists():
        root = root.parent
    if root.parent.name == "stages" and root.name.isdecimal():
        root = root.parent.parent
    with locked(root) as plan:
        stages = grade.versions(root)
        if not stages:
            raise ValueError("no sealed grades")
        if not path.is_dir() and path.name != "grades.jsonl":
            raise ValueError("expected grades.jsonl")
        directory = stages[-1] if path == root else path if path.is_dir() else path.parent
        if directory == root / "grades":
            directory = root
        version = stages.index(directory) + 1
        summary, data, receipt, published = _check(root, plan, stages, version)
        if not published:
            grade.publish(directory, receipt, data)
        if out is not None:
            if out.resolve() not in (directory.resolve(), grade.stage_path(directory, "report", version).resolve()):
                grade.publish(out, receipt, data, export="report.json")
            grade.write_new(out / "report.txt", (render(summary) + "\n").encode())
        return summary


def _check_layout(root: Path, plan: Plan, rows: list[dict]):
    expected = {archive.trial_dir(root, slot) for slot in plan.schedule}
    missing = {archive.trial_dir(root, slot) for slot, row in zip(plan.schedule, rows, strict=True) if row["seal_sha256"] is None}
    directories = {root / "trials"}
    if missing == expected and not (root / "trials").exists() and not (root / "trials").is_symlink():
        return
    for _ in range(3):
        children = set()
        for directory in directories:
            if directory.is_symlink() or not directory.is_dir():
                raise ValueError("unsafe trials directory")
            children.update(directory.iterdir())
        directories = children
    if not expected - missing <= directories <= expected:
        raise ValueError("missing or unscheduled trial")


def _check(root: Path, plan: Plan, stages: list[Path], requested: int | None = None):
    """Both commands check the same archive before returning or publishing a report."""
    if seal.read_file(root, "plan.sha256") != (plan.sha256 + "\n").encode() or seal.read_file(root, "plan.json") != (canonical(plan.model_dump(mode="json")) + "\n").encode():
        raise ValueError("plan bytes changed")
    grade._staged(root, plan)
    chain = grade.history(stages)
    selected = requested or len(stages)
    for version, directory in enumerate(stages, 1):
        grades = chain[version, "grades"]
        # Earlier snapshots can include missing slots from before resume.
        rows = _grades(root, directory, plan, grades, complete=requested is None and version == len(stages))
        if version == len(stages):
            _check_layout(root, plan, rows)
        published = chain.get((version, "report"))
        if not published and version != selected:
            continue
        if not published and requested is None:
            raise ValueError("no sealed report")
        history = published.history if published else tuple(s.sha256 for s in chain.values())
        summary, data, receipt = _summary(plan, rows, version, grades.sha256, history)
        if published and published != receipt:
            raise ValueError("report differs from grades")
        if version == selected:
            result = summary, data, receipt, published is not None
    return result


def verify(root: Path) -> dict:
    """Check each link and reproduce the report without executing archived probes."""
    root = Path(root)
    with locked(root, exclusive=False) as plan:
        stages = grade.versions(root)
        if not stages:
            raise ValueError("no sealed grades")
        summary, _, receipt, _ = _check(root, plan, stages)
        return {
            "execution_id": plan.execution_id,
            "plan_sha256": plan.sha256,
            "source": plan.source,
            "version": len(stages),
            "report_seal_sha256": receipt.sha256,
            "grades_seal_sha256": receipt.previous_sha256,
            "grader_code_sha256": grade.code_digest("grades"),
            "report_code_sha256": receipt.code_sha256,
            "runner_sha256": plan.runner_sha256,
            "slots": len(plan.schedule),
            "quality_pairs": len(summary["included"]),
            "cost_pairs": len(summary["cost_pairs"]),
            "excluded_pairs": len(summary["excluded"]),
            "usage_incomplete_pairs": len(summary["cost_excluded"]),
        }


def render(summary: dict) -> str:
    lines = [f"{a} {counts['passed']}/{counts['scored']} passed" for a, counts in summary["arms"].items()]
    if "warning" in summary:
        lines.insert(0, summary["warning"])
    if summary["delta_pp"] is not None:
        lines.append(f"Treatment difference {summary['delta_pp']:+.2f} percentage points")
    for name in ("included", "excluded", "cost_pairs", "cost_excluded"):
        lines.append(f"{name.replace('_', ' ').capitalize()} {len(summary[name])}")
        for pair in summary[name]:
            detail = ", ".join(f"{key} {value}" for key, value in pair.get("reasons", pair).items() if key not in ("task", "rep"))
            lines.append(f"  {pair['task']} #{pair['rep']}  {detail}")
    for source, counts in summary["operations"].items():
        tokens = counts["observed_tokens"]
        amount = "unknown" if tokens is None else f"at least {tokens}" if counts["unknown_usage"] or counts["unavailable"] else str(tokens)
        lines.append(f"{source}  {counts['records']} records, {sum(counts['attempts'].values())} attempts, {sum(counts['issues'].values())} observed issues, {amount} {counts['unit']}")
        for arm, positions in summary["cache"].get(source, {}).items():
            for pos, bucket in positions.items():
                if pos == "unknown" and not any(bucket.values()):
                    continue
                ratio = "unknown" if bucket["ratio"] is None else f"{bucket['ratio']:.1%}"
                lines.append(f"  {arm} {pos} cache {ratio}  {bucket['measured']} measured, {bucket['unreported']} unreported, {bucket['invalid']} invalid")
    lines.append("Tap coverage")
    for tap, counts in summary["coverage"].items():
        lines.append(f"  {tap}  " + ", ".join(f"{key} {n}" for group in counts.values() for key, n in sorted(group.items())))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    summary = report(args.archive, args.out)
    data = json.dumps(summary, indent=2, sort_keys=True)
    plain = render(summary)
    print(data if args.json else plain)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
