"""Grade an archive locally. Only the frozen task's probe is executable."""

from __future__ import annotations

import argparse
import os
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from candle.chp import archive, evidence, place, rules, seal, verdict
from candle.chp.dialects import canonical, digest, effect
from candle.chp.measure import measure
from candle.chp.progress import locked
from candle.chp.records import Check, Plan, Slot, Task
from candle.chp.schema import Nth, Sha, Shape, logical
from candle.chp.view import Missing


def _probe(check: Check, view: evidence.View, source: bytes) -> dict:
    name, sep, function = (check.run or "").partition(":")
    if name != "probe.py" or not sep or not function.isidentifier():
        raise ValueError("invalid probe entry point")
    namespace = {"__name__": "probe", "__file__": str(view.hidden.parent / name)}
    exec(compile(source, namespace["__file__"], "exec"), namespace)
    answer = namespace[function](view)
    if not isinstance(answer, dict) or type(answer.get("passed")) is not bool:
        raise ValueError("probe must return a boolean passed")
    fields = answer.get("fields", {k: v for k, v in answer.items() if k not in ("passed", "detail")})
    if not isinstance(fields, dict):
        raise ValueError("probe fields must be an object")
    canonical(fields).encode()
    return {"passed": answer["passed"], "fields": fields}


def _builtin(check: Check, view: evidence.View) -> dict:
    if check.type == "note_count":
        name = check.params["name"]
        expected = check.params.get("count", 1)
        if type(expected) is not int or expected < 0:
            raise ValueError("invalid count")
        view.count("note", actor=None)
        count = sum(f.body.name == name for f in view.facts("note", actor=None))
        return {"passed": count == expected, "fields": {"count": count}}
    if check.type == "delivered":
        paths = [p for f in view.facts("delivery", actor=None) for p in f.body.presented]
        ok = logical(check.path) in paths if check.path else bool(paths)
        return {"passed": ok, "fields": {"presented": paths}}
    value = view.file(logical(check.path))
    ok = value is not None
    if ok and check.type == "json_file":
        try:
            archive.parse(value)
        except (ValueError, RecursionError):
            ok = False
    return {"passed": ok, "fields": {"exists": value is not None}}


def check_trial(t: archive.Trial, results: Sequence[rules.Result], check: Check, directory: Path, probe: bytes | None) -> dict:
    try:
        check = check.model_copy(update={"needs": verdict.needs(check)})
        view = evidence.View(t, results, check, directory / "hidden")
        view.validate()
        if check.type == "probe":
            if probe is None:
                raise Missing("probe.py")
            outcome = _probe(check, view, probe)
        else:
            outcome = _builtin(check, view)
        if any(need.tap == "native" for need in check.needs):
            outcome["level"] = "observed"
        return {"id": check.id, **outcome}
    except (Exception, SystemExit) as exc:
        return {"id": check.id, "passed": None, "fields": {}, "error": type(exc).__name__}


def grader_digest(task: Task, markers: dict[str, str], staged: dict[str, str]) -> str:
    """Match the planner, but measure the verifier that is actually grading."""
    names = ("grade", "verdict", "measure", "rules", "evidence", "view", "archive")
    offline = {f"{name}.py": archive.sha(Path(__file__).with_name(name + ".py").read_bytes()) for name in names}
    prefix = f"tasks/{task.id}/"
    files = {k: v for k, v in staged.items() if k.startswith(prefix + "hidden/") or k == prefix + "probe.py"}
    return digest([offline, task.model_dump(mode="json")["checks"], markers, files])


def _base(plan: Plan, slot: Slot) -> dict[str, Any]:
    return {
        **slot.model_dump(mode="json"),
        "execution_id": plan.execution_id,
        "source": plan.source,
        "plan_sha256": plan.sha256,
        "grader_sha256": plan.grader_sha256[slot.task],
        "seal_sha256": None,
        "triage": "eval_error",
        "passed": None,
        "checks": [],
        "metrics": None,
        "flags": [],
        "rules": [],
        "levels": {},
        "needs": [],
    }


def _staged(root: Path, plan: Plan) -> dict[str, bytes]:
    try:
        data = archive.members(root / "staged") if plan.staged or (root / "staged").exists() else {}
        if {name: archive.sha(value) for name, value in data.items()} != plan.staged:
            raise archive.ArchiveError("staged", "staged files differ from plan")
        return data
    except OSError as exc:
        raise archive.ArchiveError("staged", "cannot read staged files") from exc


def _operations(t: archive.Trial) -> dict:
    built = t.tap("assembly", "main")
    assignment = "unavailable"
    if any(f.body.fingerprint != t.cell.fingerprint for f in built):
        assignment = "mismatched"
    elif built and [f.turn for f in built] == [turn.number for turn in t.record.turns]:
        assignment = "matched"
    served = [(w.served.get("usage") or {}).get("total_tokens") for w in t.wire if w.served]
    issues = [f.body for f in t.tap("issue")]
    terminal = [f.body.issue for f in t.tap("run.end") if f.body.issue]
    fallback = [f.body.fallback for f in t.tap("thread.final") if f.body.fallback]
    lead = [f.body.usage for f in t.tap("model.answer", "main")]
    return {
        "outcome": t.record.outcome,
        "phase": t.record.phase,
        "problem": t.record.problem.code if t.record.problem else None,
        "assignment": assignment,
        "attempts": dict(Counter(w.row["outcome"] for w in t.wire)),
        "issues": dict(Counter(issue.cause for issue in issues)),
        "terminal_issues": dict(Counter(issue.cause for issue in terminal)),
        "fallbacks": dict(Counter(issue.cause for issue in fallback)),
        "served_tokens": sum(n for n in served if n is not None) if any(n is not None for n in served) else None,
        "unknown_usage": served.count(None) + sum(w.row.get("unsettled") is True for w in t.wire),
        "lead_input_complete": bool(lead) and all(u is not None and u.input is not None for u in lead),
    }


def _grade(root: Path, t: archive.Trial, staged: dict[str, bytes]) -> dict:
    row = _base(t.plan, t.record.slot)
    row["graded_with_sha256"] = grader_digest(t.task, t.cell.job.markers, t.plan.staged)
    results = rules.evaluate(t)
    metrics = measure(t)
    checks = []
    prefix = f"tasks/{t.task.id}/"
    decision = verdict.decide(t, results, metrics)
    if decision.triage in verdict.SCORED and t.plan.place:
        if place.weaker(t.plan.place, t.record.place) or not place.trial_released(t.record, t.data):
            decision = verdict.Verdict("blocked", "isolation", ("isolation",))
    if decision.triage in verdict.SCORED:
        checks = [check_trial(t, results, check, root / "staged" / prefix, staged.get(prefix + "probe.py")) for check in t.task.checks]
        decision = verdict.decide(t, results, metrics, checks)
    levels = {}
    needs = []
    for spec in t.task.checks:
        for need in verdict.needs(spec):
            claim = evidence.assess(t, results, need)
            needs.append({"check": spec.id, "tap": need.tap, "fields": need.fields, "claims": need.claims, "required": need.level, "met": claim.supports(need), **asdict(claim)})
    for need in t.plan.selected:
        levels[need.tap] = asdict(evidence.assess(t, results, need))
    for name in t.plan.unmet:
        levels[name] = {"state": "unknown", "level": None}
    # A launch-only change needs an observable difference on the endpoint.
    if t.plan.effect == "launch":
        asked = [w for w in t.wire if w.request]
        if t.plan.source == "live":
            asked = asked[:1]  # after its first answer a real model takes its own way in each trial
        row["wire_sha256"] = digest([[w.row["actor"], w.row["turn"], effect(t.data["bodies/" + w.row["body_sha256"]], t.record.home)] for w in asked]) if asked else None
    row.update(
        seal_sha256=t.seal_sha256,
        operations=_operations(t),
        **asdict(decision),
        passed=all(r["passed"] for r in checks) if decision.triage in verdict.SCORED else None,
        checks=checks,
        metrics=metrics.model_dump(mode="json"),
        rules=[result.model_dump(mode="json") for result in results],
        levels=levels,
        needs=needs,
    )
    return row


def grade_trial(root: Path, plan: Plan, slot: Slot, staged: dict[str, bytes] | None = None) -> dict:
    try:
        t = archive.read_trial(root, slot, plan)
        return _grade(root, t, staged if staged is not None else _staged(root, plan))
    except archive.ArchiveError as exc:
        return _broken(plan, slot, exc)


def _broken(plan: Plan, slot: Slot, exc: archive.ArchiveError) -> dict:
    result = rules.Result(rule="seal", fields={exc.field: "conflict"}, detail=str(exc))
    return {**_base(plan, slot), "rules": [result.model_dump(mode="json")], "flags": ["seal_conflict"], "reason": str(exc)}


class Stage(Shape):
    chp: Literal[1] = 1
    stage: Literal["grades", "report"]
    version: Nth
    execution_id: str
    plan_sha256: Sha
    previous_sha256: Sha
    history: tuple[Sha, ...] = ()
    code_sha256: Sha
    file_sha256: Sha

    def encoded(self) -> bytes:
        return (canonical(self.model_dump()) + "\n").encode()

    @property
    def sha256(self) -> str:
        return archive.sha(self.encoded())


def code_digest(stage: str) -> str:
    names = ["grade", "archive", "rules", "evidence", "view", "verdict", "measure", "schema", "records", "dialects", "seal", "place", "peer"]
    if stage == "report":
        names.append("report")
    return digest({name: archive.sha(Path(__file__).with_name(name + ".py").read_bytes()) for name in names})


_TEMP = ".chp-stage-"
_DATA = {"grades": "grades.jsonl", "report": "report.json"}


def stage_path(directory: Path, kind: str, version: int) -> Path:
    # A regrade owns its numbered directory. The other publications need
    # their own directory beside files that already exist.
    return directory if kind == "grades" and version > 1 else directory / kind


def versions(root: Path) -> list[Path]:
    directory = root / "stages"
    first = stage_path(root, "grades", 1)
    if directory.is_symlink() or first.is_symlink():
        raise ValueError("unsafe stages directory")
    paths = [root] if first.is_dir() else []
    if directory.exists():
        for entry in sorted(directory.iterdir()):
            if entry.is_symlink() or not entry.is_dir():
                raise ValueError("unsafe stage")
            if entry.name.startswith(_TEMP):
                continue
            if not paths or entry.name != f"{len(paths) + 1:08}":
                raise ValueError("unexpected stage")
            paths.append(entry)
    return paths


def write_new(path: Path, data: bytes):
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _sync(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(directory: Path, stage: Stage, data: bytes, *, export: str | None = None):
    name = export or _DATA[stage.stage]
    receipt = Path(name).with_suffix(".seal.json").name
    target = directory / f".{name}.stage" if export else stage_path(directory, stage.stage, stage.version)
    if target.exists() or target.is_symlink():
        raise ValueError("stage already sealed")
    if not target.parent.exists():
        target.parent.mkdir(parents=True)
        _sync(target.parent.parent)
    with tempfile.TemporaryDirectory(prefix=_TEMP, dir=target.parent) as temp:
        pending = Path(temp)
        write_new(pending / name, data)
        write_new(pending / receipt, stage.encoded())
        _sync(pending)
        if target != directory:
            # These relative names become readable together at rename. A kill
            # before then can leave either link in place for the retry.
            for member in (name, receipt):
                alias = directory / member
                relative = Path(target.name) / member
                if not alias.is_symlink() or alias.readlink() != relative:
                    alias.symlink_to(relative)
            _sync(directory)
        os.rename(pending, target)
        _sync(target.parent)


def _read_stage(directory: Path, kind: str, version: int) -> Stage | None:
    target = stage_path(directory, kind, version)
    name, receipt = _DATA[kind], f"{kind}.seal.json"
    if target.is_symlink():
        raise ValueError("unsafe stage")
    if kind == "report" and not target.exists():
        for member in (name, receipt):
            alias = directory / member
            if alias.is_symlink() and alias.readlink() == Path(kind) / member:
                continue
            if alias.is_symlink() or alias.exists():
                raise ValueError("unexpected report outside a stage")
        return None
    raw = seal.read_file(target, receipt)
    data = seal.read_file(target, name)
    stage = Stage.model_validate_json(raw)
    if stage.version != version or stage.stage != kind or stage.encoded() != raw or stage.file_sha256 != archive.sha(data):
        raise ValueError(f"invalid {kind} seal")
    if target != directory:
        # Read only the committed directory. A copy may have materialized the
        # two public names as regular files, which must match byte for byte.
        for member, content in ((name, data), (receipt, raw)):
            alias = directory / member
            if alias.is_symlink() and alias.readlink() == Path(target.name) / member:
                continue
            if not alias.exists():
                raise ValueError(f"missing {kind} stage member {member}")
            if seal.read_file(directory, member) != content:
                raise ValueError(f"invalid {kind} copy")
    return stage


def history(paths: list[Path]) -> dict[tuple[int, str], Stage]:
    """Recover publication order, including a report made later for an older grade."""
    stages = []
    for version, directory in enumerate(paths, 1):
        for kind in _DATA:
            if stage := _read_stage(directory, kind, version):
                stages.append(stage)
    ordered = {}
    prior = []
    for stage in sorted(stages, key=lambda s: len(s.history)):
        if stage.history != tuple(prior) or (stage.stage == "report" and (stage.version, "grades") not in ordered):
            raise ValueError("invalid stage history")
        ordered[stage.version, stage.stage] = stage
        prior.append(stage.sha256)
    return ordered


def evidence_digest(plan: Plan, rows: list[dict]) -> str:
    return digest({"plan_sha256": plan.sha256, "trials": [r["seal_sha256"] for r in rows]})


def grade(root: Path, out: Path | None = None) -> list[dict]:
    root = Path(root)
    with locked(root) as plan:
        code = code_digest("grades")
        try:
            staged = _staged(root, plan)
        except archive.ArchiveError as exc:
            rows = [_broken(plan, slot, exc) for slot in plan.schedule]
        else:
            rows = [grade_trial(root, plan, slot, staged) for slot in plan.schedule]
            if _staged(root, plan) != staged:
                raise ValueError("staged inputs changed during grading")
            for slot, row in zip(plan.schedule, rows, strict=True):
                if row["seal_sha256"] and archive.read_trial(root, slot, plan).seal_sha256 != row["seal_sha256"]:
                    raise ValueError("evidence changed during grading")
        if archive.load_plan(root) != plan or code != code_digest("grades"):
            raise ValueError("plan or grader changed during grading")
        data = b"".join((canonical(row) + "\n").encode() for row in rows)
        paths = versions(root)
        chain = history(paths)
        # A kill just before a report rename can leave dangling public names.
        # Remove only the unpublished links checked above, under the writer lock.
        for number, path in enumerate(paths, 1):
            if (number, "report") not in chain:
                for name in ("report.json", "report.seal.json"):
                    alias = path / name
                    if alias.is_symlink() and alias.readlink() == Path("report") / name:
                        alias.unlink()
        prior = tuple(s.sha256 for s in chain.values())
        version = len(paths) + 1
        directory = root if version == 1 else root / "stages" / f"{version:08}"
        receipt = Stage(stage="grades", version=version, execution_id=plan.execution_id, plan_sha256=plan.sha256, previous_sha256=evidence_digest(plan, rows), history=prior, code_sha256=code, file_sha256=archive.sha(data))
        publish(directory, receipt, data)
        if out is not None:
            path = Path(out)
            if path.suffix != ".jsonl" or path.is_dir():
                path /= "grades.jsonl"
            if path.resolve() not in {(root / "grades.jsonl").resolve(), (directory / "grades.jsonl").resolve()}:
                publish(path.parent, receipt, data, export=path.name)
        return rows


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    rows = grade(args.archive, args.out)
    print(f"Graded {len(rows)} trials, {sum(r['passed'] is not None for r in rows)} scored")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
