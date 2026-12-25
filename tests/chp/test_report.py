import json
from copy import deepcopy

import pytest
from trialkit import OUT, Kit

from candle.chp import grade, report
from candle.chp.peer import encode


def pair(path):
    a = Kit(path)
    b = Kit(path, arm="treatment")
    a.write()
    b.write()
    (path / "plan.sha256").write_text(a.plan.sha256 + "\n")
    return a, b


def test_text_and_json_scores_and_costs(tmp_path, capsys):
    a, b = pair(tmp_path)
    rows = grade.grade(tmp_path)
    assert report.main([str(tmp_path), "--out", str(tmp_path / "reports"), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["arms"] == {arm: {"passed": 1, "scored": 1} for arm in ("control", "treatment")}
    assert result["included"] == [dict(task="case", rep=1, control=True, treatment=True)]
    assert len(result["cost_pairs"]) == 1 and result["cost_pairs"][0]["delta"] == 0
    assert result["coverage"]["model.wire"]["levels"] == {"independent": 2}
    assert (tmp_path / "reports/report.txt").read_text().startswith("control 1/1 passed")
    assert json.loads((tmp_path / "reports/report.json").read_bytes()) == result
    rows[0]["passed"] = False
    rows[1]["triage"] = "budget"
    assert report.compare(rows)["delta_pp"] == 100


def test_output_directories_may_be_the_committed_stages(tmp_path):
    pair(tmp_path)
    grade.grade(tmp_path, tmp_path / "grades")
    report.report(tmp_path, tmp_path / "report")
    assert (tmp_path / "report/report.txt").is_file()
    assert report.verify(tmp_path)["version"] == 1


@pytest.mark.parametrize(
    ("cause", "reason"), [("duplicate", "duplicate grade"), ("drop", "missing grade"), ("execution", "foreign trial"), ("seal", "seal mismatch"), ("grader", "grader mismatch"), ("file", "broken seal"), ("blocked", "blocked")]
)
def test_pair_exclusions(tmp_path, cause, reason):
    a, b = pair(tmp_path)
    rows = grade.grade(tmp_path)
    if cause == "duplicate":
        rows.append(deepcopy(rows[-1]))
    if cause == "drop":
        rows.pop()
    if cause == "execution":
        rows[1]["execution_id"] = "other"
    if cause == "seal":
        rows[1]["seal_sha256"] = "fake"
    if cause == "grader":
        rows[1]["grader_sha256"] = "other"
    if cause == "file":
        (b.path / "files" / OUT).write_text("changed")
    if cause == "blocked":
        rows[1].update(triage="blocked", passed=None)
    (tmp_path / "grades.jsonl").write_bytes(b"".join(map(encode, rows)))
    with pytest.raises(ValueError):
        report.report(tmp_path)
    assert not (tmp_path / "report.json").exists()
    result = report.compare(rows, a.plan, tmp_path)
    assert result["excluded"][0]["reasons"]["treatment"] == reason
    assert not result["included"] and not result["cost_pairs"] and result["delta_pp"] is None
    assert result["arms"]["control"]["scored"] == 0


def test_usage_changes_the_cost_denominator_only(tmp_path):
    a, b = pair(tmp_path)
    b.fact("run.end")["body"]["usage"]["total"] = 1
    b.write()
    rows = grade.grade(tmp_path)
    result = report.report(tmp_path)
    assert len(result["included"]) == 1 and not result["cost_pairs"]
    assert result["cost_excluded"][0]["reasons"] == {"treatment": "incomplete usage"}
    rows[1]["metrics"]["usage_complete"] = True
    assert report.compare(rows)["cost_excluded"][0]["reasons"] == {"treatment": "usage conflict"}


def test_launch_effect_requires_a_wire_difference(tmp_path):
    a, b = pair(tmp_path)
    rows = grade.grade(tmp_path)
    plan = a.plan.model_copy(update={"effect": "launch"})
    for row in rows:
        row.update(plan_sha256=plan.sha256, wire_sha256="same")
    assert report.compare(rows, plan)["included"][0]["effect"] == "not shown"
    rows[1]["wire_sha256"] = "changed"
    assert report.compare(rows, plan)["included"][0]["effect"] == "shown"


def test_different_verifier_versions_cannot_share_a_pair(tmp_path):
    pair(tmp_path)
    rows = grade.grade(tmp_path)
    rows[1]["graded_with_sha256"] = "another"
    result = report.compare(rows)
    assert not result["included"] and result["excluded"][0]["reasons"] == {"pair": "different graded_with_sha256"}


def test_cache_position_coverage_and_ratio_of_sums(tmp_path):
    pair(tmp_path)
    base = grade.grade(tmp_path)
    rows = []
    for rep, order, read, total in [(1, 0, 3, 10), (2, 1, 0, 5), (3, 0, 6, 50), (4, 1, None, 15), (5, 1, 20, 15), (6, 1, 0, 0)]:
        for i, sample in enumerate(base):
            row = deepcopy(sample)
            row.update(rep=rep, order=order if i == 0 else 1 - order)
            row["metrics"].update(cache_read_tokens=read, lead_input_tokens=total)
            rows.append(row)
    cache = report.compare(rows)["cache"]["scripted"]
    assert cache["control"]["first"] == cache["treatment"]["second"] == dict(measured=2, unreported=0, invalid=0, cache_read_tokens=9, lead_input_tokens=60, ratio=0.15)
    assert cache["control"]["second"] == cache["treatment"]["first"] == dict(measured=1, unreported=2, invalid=1, cache_read_tokens=0, lead_input_tokens=5, ratio=0)
    rows[1]["order"] = rows[0]["order"]
    rows[3]["metrics"]["usage_complete"] = False
    buckets = report.compare(rows)["cache"]["scripted"]["control"]
    assert buckets["unknown"]["measured"] == 1 and buckets["first"]["measured"] == 1
    assert buckets["second"]["measured"] == 0 and buckets["second"]["ratio"] is None


def test_operations_include_unscored_attempts_and_separate_sources(tmp_path):
    a = Kit(tmp_path, retry=True)
    a.add(2, "issue", where="model", cause="provider", code="opaque", retry="recovered")
    a.write()
    b = Kit(tmp_path, arm="treatment")
    b.record.update(outcome="fault", problem={"code": "infrastructure"})
    b.write()
    (tmp_path / "plan.sha256").write_text(a.plan.sha256 + "\n")
    rows = grade.grade(tmp_path)
    summary = report.report(tmp_path)
    assert not summary["included"] and not summary["cost_pairs"]
    counts = summary["operations"]["scripted"]
    assert counts["records"] == 2 and counts["outcomes"] == {"completed": 1, "fault": 1}
    assert counts["attempts"] == {"answered": 6, "failed": 1} and counts["issues"] == {"provider": 1}
    assert counts["assignments"] == {"matched": 2} and counts["problems"] == {"infrastructure": 1}
    other = deepcopy(rows[0])
    other.update(source="live", rep=2)
    other["operations"].update(served_tokens=19, unknown_usage=2)
    mixed = report.compare([*rows, other])
    assert mixed["operations"]["scripted"] == counts and counts["unit"] == "estimated tokens"
    assert mixed["operations"]["live"]["observed_tokens"] == 19 and "at least 19 provider tokens" in report.render(mixed)
    other["operations"].update(served_tokens=0, unknown_usage=3)
    assert report.compare([other])["operations"]["live"]["observed_tokens"] is None
    rows[1].update(source="live", triage="behavior", passed=True)
    assert report.compare(rows)["excluded"][0]["reasons"] == {"pair": "different source"}


def test_probe_projection_publishes_only_selected_numeric_leaves(tmp_path):
    from trialkit import check

    spec = check("model.wire", "independent").model_copy(update={"params": {"publish": ["safe.n", "safe.flag", "text", "absent"]}})
    probe = b'def check(view):\n    return {"passed": False, "fields": {"safe":{"n":7, "flag":False, "secret":99999}, "text":"private-text", "sensitive":42}}\n'
    for arm in ("control", "treatment"):
        trial = Kit(tmp_path, arm=arm, checks=(spec,), probe=probe).write()
    (tmp_path / "plan.sha256").write_text(trial.plan.sha256 + "\n")
    grade.grade(tmp_path)
    summary = report.report(tmp_path)
    assert summary["probes"][0]["fields"] == {"safe.n": 7, "safe.flag": False, "text": None, "absent": None}
    assert summary["probes"][0]["field_count"] == 3 and summary["failures"][1]["failed_checks"] == ["check"]
    published = (tmp_path / "report.json").read_text() + report.render(summary)
    assert not any(text in published for text in ("private-text", "sensitive", "secret"))


def sealed(path):
    a, b = pair(path)
    grade.grade(path)
    report.report(path)
    return a, b


@pytest.mark.parametrize("stage", ["grades", "report"])
@pytest.mark.parametrize("version", [1, 2])
def test_interrupted_publication_is_not_history(tmp_path, monkeypatch, stage, version):
    if version == 1:
        pair(tmp_path)
    else:
        sealed(tmp_path)
    if stage == "report":
        grade.grade(tmp_path)
    write = grade.write_new

    def before_seal(path, data):
        if path.name == stage + ".seal.json":
            assert (path.parent / ("grades.jsonl" if stage == "grades" else "report.json")).is_file()
            raise OSError("interrupted publication")
        write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(grade, "write_new", before_seal)
        with pytest.raises(OSError, match="interrupted publication"):
            (grade.grade if stage == "grades" else report.report)(tmp_path)
    if stage == "grades":
        assert len(grade.versions(tmp_path)) == version - 1
        if version == 2:
            assert report.verify(tmp_path)["version"] == 1
        grade.grade(tmp_path)
    else:
        assert not (grade.versions(tmp_path)[-1] / "report.json").exists()
        with pytest.raises((OSError, ValueError)):
            report.verify(tmp_path)
    assert report.report(tmp_path)["version"] == report.verify(tmp_path)["version"] == version


def test_disappeared_earlier_report_breaks_history(tmp_path):
    import shutil

    root = tmp_path / "archive"
    sealed(root)
    grade.grade(root)
    report.report(root)
    assert report.verify(root)["version"] == 2
    copy = shutil.copytree(root, tmp_path / "copy")
    for name in ("report.json", "report.seal.json"):
        (copy / name).unlink()
    for check in (report.verify, report.report):
        with pytest.raises((ValueError, OSError)):
            check(copy)


def test_abandoned_temporary_stage_with_both_files_is_unpublished(tmp_path, monkeypatch):
    import os
    import shutil

    sealed(tmp_path)

    def before_rename(src, dst):
        assert src.parent == dst.parent
        assert {p.name for p in src.iterdir()} == {"grades.jsonl", "grades.seal.json"}
        shutil.copytree(src, src.with_name(src.name + "-abandoned"))
        raise OSError("stopped before rename")

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", before_rename)
        with pytest.raises(OSError, match="stopped before rename"):
            grade.grade(tmp_path)
    assert report.verify(tmp_path)["version"] == 1
    grade.grade(tmp_path)
    assert report.report(tmp_path)["version"] == report.verify(tmp_path)["version"] == 2


def test_kill_before_report_rename_allows_regrade_and_archive_copy(tmp_path):
    import shutil
    import subprocess
    import sys

    root = tmp_path / "archive"
    pair(root)
    grade.grade(root)
    code = """
import os, sys
from pathlib import Path
from candle.chp import report
def crash(src, dst):
    assert src.parent == dst.parent and (src / "report.seal.json").exists()
    os._exit(42)
os.rename = crash
report.report(Path(sys.argv[1]))
"""
    assert subprocess.run([sys.executable, "-c", code, str(root)], timeout=10).returncode == 42
    assert not (root / "report.json").exists()
    grade.grade(root)
    assert report.report(root)["version"] == 2
    assert report.verify(shutil.copytree(root, tmp_path / "copy"))["version"] == 2


def test_grade_receipts_bind_every_previous_publication_in_order(tmp_path):
    from candle.chp.archive import sha

    pair(tmp_path)
    grade.grade(tmp_path)
    grade.grade(tmp_path)
    first, second = grade.versions(tmp_path)
    report.report(tmp_path / "grades.jsonl")
    report.report(tmp_path)
    assert report.verify(tmp_path)["version"] == 2
    grade.grade(tmp_path)
    third = grade.versions(tmp_path)[-1]
    receipt = json.loads((third / "grades.seal.json").read_bytes())
    assert receipt["history"] == [sha((directory / f"{kind}.seal.json").read_bytes()) for kind in ("grades", "report") for directory in (first, second)]
    report.report(tmp_path)
    assert report.verify(tmp_path)["version"] == 3
    for name in ("report.json", "report.seal.json"):
        (first / name).unlink()
    if (first / "report").is_dir():
        (first / "report").rename(tmp_path / "removed")
    with pytest.raises(ValueError, match="history"):
        report.verify(tmp_path)


@pytest.mark.parametrize("published", [False, True])
def test_report_rejects_changed_staged_probe(tmp_path, published):
    pair(tmp_path)
    grade.grade(tmp_path)
    if published:
        report.report(tmp_path)
    with (tmp_path / "staged/tasks/case/probe.py").open("ab") as stream:
        stream.write(b"\n")
    for check in (report.verify, report.report):
        with pytest.raises(ValueError, match="staged files"):
            check(tmp_path)
    assert (tmp_path / "report.json").exists() == published


def test_verify_invocation_and_regrade_chain(tmp_path, capsys):
    from candle.chp.__main__ import main
    from candle.chp.archive import sha

    a, _ = sealed(tmp_path)
    first = (tmp_path / "report.json").read_bytes()
    receipt = json.loads((tmp_path / "report.seal.json").read_bytes())
    assert receipt["file_sha256"] == sha(first)
    assert receipt["previous_sha256"] == sha((tmp_path / "grades.seal.json").read_bytes())
    assert receipt["code_sha256"] == grade.code_digest("report") != grade.code_digest("grades")
    assert main(["verify", str(tmp_path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["execution_id"] == a.plan.execution_id and result["plan_sha256"] == a.plan.sha256
    assert result["slots"] == 2 and result["quality_pairs"] == result["cost_pairs"] == result["version"] == 1
    (tmp_path / "progress.jsonl").write_bytes(b"irrelevant")
    grade.grade(tmp_path)
    assert main(["verify", str(tmp_path)]) == 1
    assert report.report(tmp_path)["version"] == report.verify(tmp_path)["version"] == 2
    assert (tmp_path / "report.json").read_bytes() == first
    (tmp_path / "grades.jsonl").write_bytes(b"changed\n")
    assert main(["verify", str(tmp_path)]) == 1


@pytest.mark.parametrize("what", ["plan", "staged", "trial", "missing", "extra", "grades", "grade_code", "parent", "report", "report_code", "report_link"])
def test_verify_rejects_substitutions(tmp_path, what):
    from candle.chp.__main__ import main

    a, b = sealed(tmp_path)
    if what in ("plan", "staged", "trial", "grades", "report"):
        path = {"plan": tmp_path / "plan.json", "staged": tmp_path / "staged/tasks/case/probe.py", "trial": a.path / "trial.json", "grades": tmp_path / "grades.jsonl", "report": tmp_path / "report.json"}[what]
        path.write_bytes(path.read_bytes() + b" ")
    elif what == "missing":
        b.path.rename(tmp_path / "removed")
    elif what == "extra":
        (b.path.parent / "2").mkdir()
    elif what == "report_link":
        path = tmp_path / "report.json"
        path.rename(tmp_path / "other")
        path.symlink_to(tmp_path / "other")
    else:
        path = tmp_path / ("report.seal.json" if what == "report_code" else "grades.seal.json")
        receipt = json.loads(path.read_bytes())
        receipt["previous_sha256" if what == "parent" else "code_sha256"] = "0" * 64
        path.write_bytes(encode(receipt))
    assert main(["verify", str(tmp_path)]) == 1
    assert main(["report", str(tmp_path)]) == 1


def test_verify_five_pairs_and_expected_execution(tmp_path, capsys):
    import shutil

    from candle.chp import archive
    from candle.chp.__main__ import main
    from candle.chp.plan import schedule

    a, b = pair(tmp_path)
    experiment = a.plan.experiment.model_copy(update={"trials": 5})
    plan = a.plan.model_copy(update={"experiment": experiment, "schedule": schedule(experiment)})
    for slot in plan.schedule:
        sample = a if slot.arm == "control" else b
        path = archive.trial_dir(tmp_path, slot)
        if path != sample.path:
            shutil.copytree(sample.path / "bodies", path / "bodies")
        sample.path = path
        sample.record.update(slot=slot.model_dump(), plan_sha256=plan.sha256)
        sample.plan = plan
        sample.write()
    (tmp_path / "plan.sha256").write_text(plan.sha256 + "\n")
    grade.grade(tmp_path)
    report.report(tmp_path)
    args = ["verify", str(tmp_path), "--execution-id", plan.execution_id, "--plan-sha256", plan.sha256]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["slots"] == 10 and result["cost_pairs"] == result["quality_pairs"] == 5
    assert result["excluded_pairs"] == result["usage_incomplete_pairs"] == 0
    assert result["runner_sha256"] == plan.runner_sha256 and result["source"] == "scripted"
    assert main([*args, "--report-seal-sha256", result["report_seal_sha256"]]) == 0
    assert main([*args, "--report-seal-sha256", "0" * 64]) == 1
    assert main(["verify", str(tmp_path), "--execution-id", "foreign"]) == 1


def test_diagnostic_report_before_resume_cannot_certify_missing_slots(tmp_path):
    first = Kit(tmp_path)
    first.write()
    (tmp_path / "plan.sha256").write_text(first.plan.sha256 + "\n")
    grade.grade(tmp_path)
    summary = report.report(tmp_path)
    assert summary["excluded"] and "could not be verified" in summary["warning"]
    assert report.render(summary).startswith(summary["warning"])
    before = (tmp_path / "report.json").read_bytes()
    with pytest.raises(ValueError):
        report.verify(tmp_path)
    Kit(tmp_path, arm="treatment").write()
    with pytest.raises(ValueError):
        report.verify(tmp_path)
    grade.grade(tmp_path)
    report.report(tmp_path)
    assert report.verify(tmp_path)["quality_pairs"] == 1
    assert (tmp_path / "report.json").read_bytes() == before
