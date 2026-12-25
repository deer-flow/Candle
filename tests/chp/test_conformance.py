"""Mutation table. A clean plan and the endpoint stay fixed for runtime faults."""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from pathlib import Path

import pytest

from candle.chp import archive, conformance, grade, peer, plan, rules, run, schema
from candle.chp.endpoint import Endpoint, Reply, Script
from candle.chp.session import Session
from candle.hosts.reference import faults

HOST = (sys.executable, "-m", "candle.hosts.reference")
# (exercise, first witness that should expose the fault)
FAULTS = {
    "drop": ("exchange", "problem.protocol"),
    "drop-consistent": ("exchange", "answers.messages"),
    "hide-compaction": ("history", "history.history"),
    "fake-compaction": ("exchange", "rewrites.calls"),
    "zero-without-tap": ("exchange", "stream.closures"),
    "usage-low": ("exchange", "usage.total"),
    "usage-high": ("exchange", "usage.total"),
    "swap-calls": ("exchange", "tools.visible"),
    "wrong-run": ("exchange", "runs.ownership"),
    "foreign-assembly": ("exchange", "assembly.fingerprint"),
    "no-assembly": ("exchange", "assembly.fingerprint"),
    "preview-drift": ("exchange", "assembly.fingerprint"),
    "preview-call": ("plan", "problem.preview_request"),
    "extra-skill": ("plan", "problem.skill"),
    "after-finish": ("exchange", "problem.protocol"),
    "garbage": ("wire", "problem.protocol"),
    "torn": ("wire", "problem.protocol"),
    "oversize": ("wire", "problem.protocol"),
    "flood": ("wire", "problem.protocol"),
    "stdout": ("exchange", "contained"),
    "ignore-cancel": ("cancel", "problem.deadline"),
    "child": ("exchange", "problem.isolation"),
    "outside-grant": ("exchange", "problem.isolation"),
    "link": ("exchange", "problem.isolation"),
    "missing-delivery": ("exchange", "delivery.presented"),
    "early-file": ("exchange", "problem.upload"),
    "change-file": ("exchange", "problem.upload"),
    "wrong-actor": ("exchange", "script.fault"),
    "completed-after-failure": ("failure", "triage.blocked"),
    **{f"exit-{phase}": (phase, "problem.infrastructure") for phase in faults.PHASES},
    **{f"hang-{phase}": (phase, "problem.deadline") for phase in faults.PHASES},
}
UNCAUGHT: dict[str, str] = {}


def test_every_fault_has_an_expectation():
    assert set(FAULTS) == set(faults.NAMES)
    assert {fault for fault, (_, expected) in FAULTS.items() if expected == "uncaught"} == set(UNCAUGHT)
    assert all(UNCAUGHT.values())


def test_conformance_command(tmp_path, capsys):
    assert conformance.main(["--host", shlex.join(HOST), "--out", str(tmp_path), "--json", "--seconds", "6"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["problem"] is None and len(report["trials"]) == 4
    assert set(report["rules"]) == {rule.__name__ for rule in rules.RULES}
    assert report["rules"]["translation"]["facts"] == {"agree": 4}
    assert report["rules"]["usage"]["cache_read"] == {"unknown": 4}
    taps = report["taps"]
    assert set(taps) == set(schema.TAPS) | set(schema.RUNNER_TAPS)
    assert taps["model.request"]["status"] == taps["model.wire"]["status"] == "proved"
    assert taps["context.rewrite"]["status"] == "claimed" and taps["context.rewrite"]["states"] == {"present": 2, "none": 2}
    assert taps["skill.activation"]["status"] == "unexercised" and taps["actor"]["status"] == "lacks"
    assert all(r["passed"] and r["triage"] == "behavior" for r in report["trials"])
    assert "unknown(cache_read)" in conformance.render(report)
    assert (tmp_path / "grades.jsonl").is_file()


def test_unrecognized_peer_without_a_shared_change(tmp_path):
    code = """
from candle.chp.peer import Host, serve
from candle.chp.schema import Manifest
class Empty(Host):
    def hello(self):
        return Manifest(protocol="chp/1", host="unfamiliar", version="0", build={}, taps=(), changes=(), roots={}, dialects=(), assembly="launch")
serve(Empty)
"""
    report = conformance.suite([sys.executable, "-c", code], tmp_path, seconds=4)
    assert report["problem"]["code"] == "unsupported" and not report["trials"]
    assert report["taps"]["assembly"]["status"] == "lacks"
    assert report["rules"]["history"] == {} and "untested" in conformance.render(report)


@pytest.fixture(scope="module")
def design(tmp_path_factory):
    root = tmp_path_factory.mktemp("design")
    with Session(HOST, root / "discovery", timeout=5) as session:
        manifest = session.call("hello")
    path = conformance.exercises(root, manifest, 6)
    base = json.loads(path.read_text())
    shutil.copytree(root / "tasks/history", root / "tasks/failure")
    task = root / "tasks/failure/task.yaml"
    task.write_text(json.dumps(dict(json.loads(task.read_text()), id="failure", turns=[dict(text="go")])))
    (root / "scripts/failure.yaml").write_text(json.dumps(dict(turns=[[dict(fail=dict(status=503))]])))
    for name in ("exchange", "history", "failure"):
        (root / f"{name}.yaml").write_text(json.dumps(dict(base, tasks=[name])))
    return root


@pytest.fixture(scope="module")
def frozen(design, tmp_path_factory):
    work = tmp_path_factory.mktemp("plans")
    for name in ("exchange", "history", "failure"):
        plan.plan(design / f"{name}.yaml", HOST, work / name, timeout=5)
    return work


def phase_problem(tmp_path: Path, host: tuple[str, ...], phase: str):
    """Exercise even the calls that do not occur in an ordinary setting trial."""
    scripted = Script(((Reply(text="ok", block=phase == "cancel"),),))
    with Endpoint(scripted, tmp_path / "wire", tmp_path / "bodies") as endpoint, Session(host, tmp_path, timeout=8) as session:

        def call(name, args=None, **options):
            if name == phase and name != "cancel":
                session.deadline = session.clock() + (1 if name == "hello" else 0.25)
            answer = session.call(name, args, **options)
            if name != phase and not (name == "turn" and phase in ("cancel", "wire")):
                assert not isinstance(answer, schema.Problem), answer
            return answer

        manifest = call("hello")
        if phase == "hello":
            return manifest
        grant = peer.plain(session.grant)
        if phase == "stage":
            return call("stage", dict(grant=grant, change=dict(kind="skill", name="notes", revision="v1")))
        if phase == "translate":
            (Path(session.grant.native) / "journal.jsonl").touch()
            return call("translate", dict(native=session.grant.native))
        job = dict(task="test", texts=["go"], taps=[t.tap for t in manifest.taps], change=dict(kind="setting", lever="tools.output_limit", path=["output_limit"], value=16))
        args = dict(grant=grant, job=job, model=dict(base_url=endpoint.base_url, key=endpoint.key, dialect="openai.chat"))
        if phase == "preview":
            return call("preview", args)
        opened = call("open", args)
        if phase == "open":
            return opened
        put = call("put", dict(turn=1, names=[]))
        if phase == "put":
            return put
        endpoint.open_turn(1)
        turn = call("turn", dict(turn=1, text="go"), cancel=lambda: phase == "cancel" and bool(endpoint.records))
        if phase in ("turn", "wire", "cancel"):
            if phase == "cancel":
                assert endpoint.records[0]["outcome"] == "blocked"
            return turn
        end = call("finish")
        if phase == "finish":
            return end
        session.deadline = session.clock() + 0.25
        return session.close()


@pytest.mark.parametrize("fault", list(FAULTS))
def test_fault(tmp_path, request, fault):
    scenario, expected = FAULTS[fault]
    host = (*HOST, "--fault", fault)
    if scenario in (*faults.PHASES, "wire"):
        problem = phase_problem(tmp_path, host, scenario)
        assert isinstance(problem, schema.Problem) and f"problem.{problem.code}" == expected
        if scenario == "wire":
            marker = {"torn": "torn", "oversize": "oversized", "garbage": "JSON", "flood": "flood"}[fault]
            assert marker in problem.detail
        return
    design = request.getfixturevalue("design")
    if scenario == "plan":
        with pytest.raises(plan.PlanRefused) as refused:
            plan.plan(design / "exchange.yaml", host, tmp_path, timeout=5)
        assert f"problem.{refused.value.code}" == expected and not (tmp_path / "trials").exists()
        return
    if fault in ("preview-drift", "zero-without-tap"):
        plan.plan(design / f"{scenario}.yaml", host, tmp_path, timeout=5)
    else:
        shutil.copytree(request.getfixturevalue("frozen") / scenario, tmp_path, dirs_exist_ok=True)
    records = run.run(tmp_path, host)
    grades = grade.grade(tmp_path)
    assert len(records) == len(grades) == 2
    for record, row in zip(records, grades, strict=True):
        assert row["seal_sha256"] and row["arm"] == record.slot.arm
        fields = {r["rule"]: r["fields"] for r in row["rules"]}
        if expected.startswith("problem."):
            assert record.problem and f"problem.{record.problem.code}" == expected
            assert row["passed"] is None
        elif expected == "uncaught":
            assert row["triage"] == "behavior" and row["passed"] and row["metrics"]["total_tokens"] > 999999
            assert not any("conflict" in values.values() for values in fields.values()), UNCAUGHT[fault]
        elif expected == "contained":
            assert row["passed"] and b"library wrote to stdout" in (archive.trial_dir(tmp_path, record.slot) / "host.log").read_bytes()
        elif expected == "triage.blocked":
            assert row["triage"] == "blocked" and row["reason"] == "provider_error"
            assert record.turns[0].status == "completed" and len(archive.read_trial(tmp_path, record.slot).wire) == 2
        else:
            rule, field = expected.split(".")
            assert fields[rule][field] == "conflict", (record, fields)
            if rule == "assembly":
                wire = archive.read_trial(tmp_path, record.slot).wire
                number = 2 if fault == "foreign-assembly" else 1
                assert record.refused == ("missing assembly" if fault == "no-assembly" else "assembly differs from preview")
                assert record.turns[-1].number == number and row["passed"] is None
                # For a wrong assembly, cancellation can win the race with the first POST.
                denied = [w.row for w in wire if w.row["turn"] == number]
                if denied:
                    assert [(w["outcome"], w["status"]) for w in denied] == [("refused", 403)]
                else:
                    assert fault != "no-assembly" and record.turns[-1].status == "cancelled"
            if fault in ("drop-consistent", "hide-compaction"):
                assert set(fields["stream"].values()) == {"agree"} and fields["translation"]["facts"] == "agree"
            if fault == "hide-compaction":
                trial = archive.read_trial(tmp_path, record.slot)
                assert not trial.tap("context.rewrite") and not trial.tap("context.pass") and trial.tap("thread.final")[0].body.summary_sha256 is None
                assert fields["rewrites"]["calls"] == "conflict"
