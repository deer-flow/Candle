"""Keep the receipts for verification and the diagnostics for private use."""

import json
import shlex

import pytest
from test_plan import host, library
from test_report import pair, sealed
from trialkit import Kit

from candle.chp import archive, grade, legacy, plan
from candle.chp.__main__ import main
from candle.chp.peer import encode
from candle.chp.records import Attested, Released, TrialRecord


def test_usable_grades_name_their_inputs(tmp_path):
    arms = pair(tmp_path)
    rows = grade.grade(tmp_path)
    for row, k in zip(rows, arms, strict=True):
        assert row["passed"] is True
        assert (row["execution_id"], row["plan_sha256"], row["grader_sha256"]) == (k.plan.execution_id, k.plan.sha256, k.plan.grader_sha256[k.slot.task])
        assert (row["task"], row["arm"], row["rep"]) == (k.slot.task, k.slot.arm, k.slot.rep)
        assert row["seal_sha256"] == archive.sha((k.path / "seal.json").read_bytes())


def test_verification_requires_the_expected_plan(tmp_path, capsys):
    k, _ = sealed(tmp_path)
    args = ["verify", str(tmp_path), "--execution-id", k.plan.execution_id, "--plan-sha256"]
    assert main([*args, k.plan.sha256]) == 0
    assert json.loads(capsys.readouterr().out)["plan_sha256"] == k.plan.sha256
    assert main([*args, "0" * 64]) == 1
    output = capsys.readouterr()
    assert not output.out and "unexpected plan_sha256" in output.err


def test_public_failure_summary_omits_private_details(tmp_path, capsys):
    root = tmp_path / "archive"
    definition = library(tmp_path)
    fake = tmp_path / "fake.py"
    fake.write_text(fake.read_text().replace('thread="one"', 'thread="private-thread"').replace("self.grant=grant", 'self.grant=grant; print("private-log")'))
    plan.plan(definition, host(tmp_path), root, timeout=5)
    assert main(["run", str(root), "--host", shlex.join(host(tmp_path, "tamper"))]) == 1
    public = capsys.readouterr()
    assert public.out.splitlines() == [f"a/{arm}/1 fault upload" for arm in ("control", "treatment")]
    for arm in ("control", "treatment"):
        path = root / "trials/a" / arm / "1"
        record = TrialRecord.model_validate_json((path / "trial.json").read_bytes())
        assert record.thread == "private-thread" and record.phase == "put" and record.problem.detail
        assert "private-log" in (path / "host.log").read_text()
        for value in (record.thread, record.problem.detail, "private-log"):
            assert value not in public.err + public.out + (root / "progress.jsonl").read_text()


def test_historical_seal_needs_experiment_identity(tmp_path):
    (tmp_path / "trial.json").write_bytes(encode(dict(task_id="x", arm="control", rep=1, status="completed")))
    seal = tmp_path / "seal.json"
    seal.write_bytes(encode({"experiment_sha256": "1" * 64}))
    assert legacy.read(tmp_path, lambda _: ()).provenance == "unplanned"
    seal.write_bytes(encode({}))
    with pytest.raises(ValueError, match="historical seal"):
        legacy.read(tmp_path, lambda _: ())


def test_translation_receipt_cannot_release_the_trial(tmp_path):
    k = Kit(tmp_path)
    preview = Attested(kind="process", generation="preview", enforced=())
    k.plan = k.plan.model_copy(update={"place": preview})
    k.record.update(plan_sha256=k.plan.sha256, place={**preview.model_dump(), "generation": "live"})
    # Both generations really were released. Only one belongs to the live trial.
    k.files["places.jsonl"] = b"".join(encode(dict(state="owned", generation=name, home="/unused", kind="process", owner=1)) + encode(dict(state="released", generation=name, clean=True, found=[])) for name in ("live", "translation"))
    for name in ("live", "translation"):
        k.record["released"] = Released(generation=name, clean=True).model_dump()
        k.write()
        row = grade.grade_trial(tmp_path, k.plan, k.slot)
        if name == "live":
            assert row["triage"] == "behavior" and row["passed"]
        else:
            assert row["triage"] == "blocked" and row["reason"] == "isolation" and not row["checks"]
