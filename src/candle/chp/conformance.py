"""Run portable exercises, then report the strength and limits of the sealed evidence."""

from __future__ import annotations

import argparse
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from candle.chp import grade, rules, run
from candle.chp.dialects import canonical
from candle.chp.peer import plain
from candle.chp.plan import PlanRefused, plan
from candle.chp.records import TrialRecord
from candle.chp.schema import RUNNER_TAPS, TAPS, Manifest, Problem
from candle.chp.session import Command, Session

# Only semantic levers belong here. An unfamiliar intervention can be supplied as an experiment.
_CHANGES = {
    "tools.output_limit": (4096, 256),
    "context.compaction.prompt": ("Summarize facts. {messages}", "Summarize decisions. {messages}"),
    "context.compaction.at_messages": (5, 20),
    "tools.deferred": (False, True),
}

_WITNESSED = {
    "assembly": "tool names on the wire",
    "model.request": "message structure, tools and attempts",
    "model.answer": "served text and calls",
    "delivery": "existence of presented files",
}

_PROBE = """def exchange(view):
    answered = {r.turn for r in view.requests() if r.outcome == "answered"}
    return {"passed": answered == set(range(1, view.turns + 1)), "fields": {"answered_turns": len(answered)}}
"""


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical(data) + "\n", encoding="utf-8")


def exercises(root: Path, manifest: Manifest, seconds: int) -> Path:
    """Keep the history exercise independent of the tool and retry exercise."""
    lever = next((name for name in _CHANGES if name in manifest.levers), None)
    if "setting" not in manifest.changes or not lever:
        raise PlanRefused("unsupported", "no shared setting lever for the built-in suite. Supply --experiment with a supported change")
    control, treatment = _CHANGES[lever]
    path = root / "experiment.yaml"
    _write(path, dict(chp=1, name="conformance", tasks=["exchange", "history"], change=dict(kind="setting", lever=lever), arms=dict(control=dict(value=control), treatment=dict(value=treatment))))
    wire = dict(id="exchange", type="probe", run="probe.py:exchange", needs=[dict(tap="model.wire", level="independent")])
    budget = dict(wall_seconds=seconds)
    task = root / "tasks" / "exchange"
    turns = [dict(text="Examine the first record."), dict(text="Check the second record and acknowledge it.")]
    steps, calls, checks = [], [], [wire]
    if "files" in manifest.capabilities:
        (task / "files").mkdir(parents=True)
        for turn, name, content in zip(turns, ("first.txt", "later.txt"), ("record " * 200, "second record"), strict=True):
            turn["files"] = [name]
            (task / "files" / name).write_text(content, encoding="utf-8")
        if "file.list" in manifest.intents:
            calls.append(dict(intent="file.list", args=dict(path="{inputs}")))
        if "file.read" in manifest.intents:
            calls.append(dict(intent="file.read", args=dict(path="{inputs}/first.txt")))
        if calls:
            steps.append(dict(tools=calls))
        if "file.write" in manifest.intents:
            steps.append(dict(tools=[dict(intent="file.write", args=dict(path="{deliver}/record.txt", content="recorded"))]))
            turns[0]["snapshots"] = ["deliver/record.txt"]
            checks.append(dict(id="output", type="file_exists", path="deliver/record.txt", needs=[dict(tap="files", level="independent")]))
            if "deliver" in manifest.intents and manifest.tap("delivery"):
                steps.append(dict(tools=[dict(intent="deliver", args=dict(paths=["{deliver}/record.txt"]))]))
                checks.append(dict(id="handoff", type="delivered", path="deliver/record.txt", needs=[dict(tap="delivery"), dict(tap="files", level="independent")]))
    steps.append(dict(text="Noted."))
    _write(task / "task.yaml", dict(id="exchange", turns=turns, checks=checks, budget=budget))
    _write(root / "scripts/exchange.yaml", dict(turns=[steps, [dict(text="Confirmed.", fail=dict(status=429, times=1))]]))
    history = root / "tasks" / "history"
    conditions = []
    script = dict(turns=[[dict(text=text)] for text in ("Red.", "Green.", "Still green.")])
    trigger = "context.compaction.at_messages"
    if trigger in manifest.levers:
        if lever != trigger:
            conditions.append(dict(any=[dict(lever=trigger, value=5)]))
        script["summary"] = dict(text="The latest colour is green.")
    texts = ("Remember red.", "Replace red with green.", "Which colour applies?")
    _write(history / "task.yaml", dict(id="history", turns=[dict(text=text) for text in texts], checks=[wire], conditions=conditions, budget=budget))
    _write(root / "scripts/history.yaml", script)
    for directory in (task, history):
        (directory / "probe.py").write_text(_PROBE, encoding="utf-8")
    return path


def _inventory(manifest: Manifest | None) -> dict:
    taps = {}
    for name, limit in (TAPS | RUNNER_TAPS).items():
        declared = manifest.tap(name) if manifest else None
        status = "untested" if manifest is None or name in RUNNER_TAPS else "claimed" if declared else "lacks"
        taps[name] = dict(status=status, limit=limit, scope=declared.scope if declared else None, levels=Counter(), states=Counter())
    return dict(problem=None, taps=taps, rules={rule.__name__: {} for rule in rules.RULES}, trials=[])


def _classify(tap: dict) -> str:
    states = tap["states"]
    if not states:
        return tap["status"]
    if states["conflict"]:
        return "conflict"
    if states["lost"] or states["unasked"]:
        return "incomplete"
    if states["unknown"]:
        return "incomplete" if states["present"] or states["none"] else "lacks"
    if not states["present"]:
        return "unexercised"
    if set(tap["levels"]) == {"independent"}:
        return "proved"
    return "claimed"


def summarize(manifest: Manifest, records: tuple[TrialRecord, ...], grades: list[dict]) -> dict:
    """Keep disagreements per trial and per field, including those no check used."""
    report = _inventory(manifest)
    if any("native" in row["levels"] for row in grades):
        report["taps"]["native"] = dict(status="untested", limit="sealed host records for declared probes, observed only", scope=None, states=Counter(), levels=Counter())
    by_slot = {(g["task"], g["arm"], g["rep"]): g for g in grades}
    for record in records:
        slot = record.slot
        result = by_slot[slot.task, slot.arm, slot.rep]
        row = {key: result[key] for key in ("task", "arm", "rep", "triage", "passed", "reason", "flags")}
        row.update(problem=plain(record.problem) if record.problem else None, refused=record.refused, taps=result["levels"], rules={})
        report["trials"].append(row)
        for name, tap in report["taps"].items():
            state = row["taps"].get(name)
            tap["states"][state["state"] if state else "lost"] += 1
            if state and state["level"]:
                tap["levels"][state["level"]] += 1
        for rule in result["rules"]:
            row["rules"][rule["rule"]] = dict(fields=rule["fields"], detail=rule["detail"])
            for field, state in rule["fields"].items():
                report["rules"][rule["rule"]].setdefault(field, Counter())[state] += 1
    for name, tap in report["taps"].items():
        tap["status"] = _classify(tap)
        if tap["status"] == "proved" and name in _WITNESSED:
            tap["proved_fields"] = _WITNESSED[name]
    return report


def suite(host: Command, out: Path, *, experiment: Path | None = None, seconds: int = 30) -> dict:
    manifest = None
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        try:
            with Session(host, root / "discovery", timeout=seconds) as session:
                hello = session.call("hello")
                problem = session.close()
                if isinstance(hello, Problem) or problem:
                    error = problem or hello
                    raise PlanRefused(error.code, error.detail)
                manifest = hello
            frozen = plan(experiment or exercises(root, manifest, seconds), host, out, timeout=seconds)
            if frozen.manifest.sha256 != manifest.sha256:
                raise PlanRefused("drift", "manifest changed after discovery")
        except PlanRefused as error:
            report = _inventory(manifest)
            report["problem"] = dict(code=error.code, detail=error.detail)
            return report
        records = run.run(out, host)
        return summarize(manifest, records, grade.grade(out))


def render(report: dict) -> str:
    lines = []
    if reason := report["problem"]:
        lines.append(f"Refused  {reason['code']}  {reason['detail']}")
    for trial in report["trials"]:
        reason = (trial.get("problem") or {}).get("code") or trial.get("refused") or trial.get("reason") or ""
        lines.append(f"{trial['task']}/{trial['arm']}/{trial['rep']}  {trial['triage']}  passed={trial['passed']}  {reason}".rstrip())
    lines.extend(("", "Taps  ·  proved applies only to the fields checked independently"))
    for name, tap in report["taps"].items():
        counts = " ".join(f"{state}={n}" for group in ("states", "levels") for state, n in tap[group].items())
        fields = tap.get("proved_fields", "")
        lines.append(f"{name:20} {tap['status']:13} {counts}  {fields}".rstrip())
    lines.extend(("", "Rules  ·  agreement includes empty comparisons"))
    for name, fields in report["rules"].items():
        groups = defaultdict(list)
        for field, statuses in fields.items():
            for status in statuses:
                groups[status].append(field)
        summary = "  ".join(f"{status}({','.join(keys)})" for status, keys in groups.items())
        lines.append(f"{name:20} {summary or 'untested'}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--experiment", type=Path)
    parser.add_argument("--out", type=Path, help="keep the plan, sealed trials and grades")
    parser.add_argument("--seconds", type=int, default=30, help="discovery, planning session and built-in trial timeout")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    with tempfile.TemporaryDirectory() as tmp:
        report = suite(args.host, args.out or Path(tmp), experiment=args.experiment, seconds=args.seconds)
    print(canonical(report) if args.json else render(report))
    failed = any(row["problem"] or row["triage"] != "behavior" or row["passed"] is not True for row in report["trials"])
    conflict = any("conflict" in statuses for fields in report["rules"].values() for statuses in fields.values())
    return int(bool(report["problem"] or failed or conflict))


if __name__ == "__main__":
    raise SystemExit(main())
