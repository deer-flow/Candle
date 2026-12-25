import json
import subprocess
import sys

import pytest
from trialkit import OUT, Kit

from candle.chp import grade
from candle.chp.records import Check, Need

CHECKS = (
    Check(id="handoff", type="delivered", path=OUT),
    Check(id="exists", type="file_exists", path=OUT),
    Check(id="json", type="json_file", path=OUT),
    Check(id="notes", type="note_count", params={"name": "a/1", "count": 1}, needs=(Need(tap="note"),)),
    Check(id="value", type="probe", run="probe.py:check", params={"count": 3}, needs=(Need(tap="model.wire", level="independent"), Need(tap="files"))),
)
PROBE = b"""def check(view):
    value = (view.hidden / "value").read_text()
    return {"passed": len(view.requests()) == view.params["count"] and value.encode() in view.file("deliver/data.json"), "fields": {"n": int(value)}}
"""


def example(tmp_path):
    k = Kit(tmp_path, checks=CHECKS, probe=PROBE)
    k.add(2, "note", name="a/1", data=100)
    k.add(2, "note", name="other/1")
    return k


def test_grade_all_checks_and_digests(tmp_path):
    k = example(tmp_path)
    t = k.write()
    assert grade.main([str(tmp_path)]) == 0
    first, missing = map(json.loads, (tmp_path / "grades.jsonl").read_bytes().splitlines())
    assert first["triage"] == "behavior" and first["passed"] is True and not first["flags"]
    assert [c["id"] for c in first["checks"] if c["passed"]] == ["handoff", "exists", "json", "notes", "value"]
    assert first["checks"][3]["fields"] == {"count": 1} and first["checks"][4]["fields"] == {"n": 2}
    assert all(n["met"] for n in first["needs"]) and first["levels"]["model.wire"]["level"] == "independent"
    assert first["seal_sha256"] == t.seal_sha256 and first["grader_sha256"] == k.plan.grader_sha256["case"]
    assert missing["triage"] == "eval_error" and missing["arm"] == "treatment" and missing["passed"] is None


def test_offline_import_and_io_guard(tmp_path):
    example(tmp_path).write()
    code = """
import socket, sys
class Guard:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith("candle.") and not fullname.startswith("candle.chp"):
            raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
def deny(*args,**kwargs):
    raise AssertionError("unexpected socket")
socket.socket=socket.create_connection=socket.getaddrinfo=deny
from candle.chp.grade import main
assert main([sys.argv[1]])==0
"""
    subprocess.run([sys.executable, "-I", "-c", code, str(tmp_path)], check=True, timeout=10)
    assert json.loads((tmp_path / "grades.jsonl").read_text().splitlines()[0])["passed"] is True


@pytest.mark.parametrize(
    ("expression", "precondition", "expected"),
    [
        ("False", False, "behavior"),
        ("False", True, "eval_error"),
        ("view.facts('delivery')", False, "eval_error"),
        ("1/0", False, "eval_error"),
        ("1", False, "eval_error"),
    ],
)
def test_probe_boundary(tmp_path, expression, precondition, expected):
    probe = ('def check(view):\n    return {"passed": ' + expression + "}\n").encode()
    spec = CHECKS[-1].model_copy(update={"precondition": precondition})
    k = Kit(tmp_path, checks=(spec,), probe=probe)
    k.write()
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == expected and row["passed"] is (False if expected == "behavior" else None)
    if precondition:
        assert "precondition" in row["flags"]


def test_delivery_and_bad_json_are_ordinary_failures(tmp_path):
    k = example(tmp_path)
    for i in range(2):
        k.fact("delivery", i)["body"].update(presented=[], produced=[OUT])
    k.write()
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == "behavior" and row["passed"] is False
    assert [c["id"] for c in row["checks"] if not c["passed"]] == ["handoff"]
    assert row["flags"] == ("no_delivery",)
    (tmp_path / "staged/tasks/case/probe.py").write_bytes(b"raise RuntimeError")
    assert grade.grade(tmp_path)[0]["flags"] == ["seal_conflict"]


def test_redaction_of_log_and_graded_bytes(tmp_path):
    k = Kit(tmp_path)
    k.record["redacted"] = ["host.log"]
    k.write()
    assert grade.grade(tmp_path)[0]["passed"]
    k.record["redacted"].append("files/" + OUT)
    k.write()
    assert grade.grade(tmp_path)[0]["triage"] == "eval_error"


def test_invalid_json_fails_even_when_file_exists(tmp_path):
    from candle.chp.archive import sha

    k = Kit(tmp_path, checks=CHECKS[1:3])
    k.files["files/" + OUT] = bad = b'{"field": NaN}'
    for cut in ("2-end.json", "final.json"):
        k.cuts[cut]["files"][OUT] = sha(bad)
    k.write()
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == "behavior" and [c["passed"] for c in row["checks"]] == [True, False]
    assert "invalid_json" in row["flags"]


def test_undeclared_conflicting_field_is_unreadable(tmp_path):
    spec = Check(type="probe", id="test", run="probe.py:check", needs=(Need(tap="model.request", fields=("messages",)),))
    k = Kit(tmp_path, checks=(spec,), probe=b'def check(view):\n    return {"passed": not view.facts("model.request")[0].body.tools}\n')
    k.fact("model.request")["body"]["tools"] = []
    k.write()
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == "eval_error" and row["checks"][0]["error"] == "Missing"


def test_regrade_preserves_prior_bytes_and_links_trial_seals(tmp_path):
    from candle.chp.archive import sha
    from candle.chp.dialects import digest

    k = example(tmp_path)
    a = k.write()
    treatment = Kit(tmp_path, arm="treatment", checks=CHECKS, probe=PROBE)
    b = treatment.write()
    grade.grade(tmp_path)
    stage = tmp_path / "grades.jsonl"
    receipt = tmp_path / "grades.seal.json"
    before = stage.read_bytes(), receipt.read_bytes()
    meta = json.loads(before[1])
    assert meta["version"] == 1 and meta["file_sha256"] == sha(before[0])
    assert meta["code_sha256"] == grade.code_digest("grades")
    assert meta["previous_sha256"] == digest({"plan_sha256": k.plan.sha256, "trials": [a.seal_sha256, b.seal_sha256]})
    grade.grade(tmp_path)
    assert (stage.read_bytes(), receipt.read_bytes()) == before
    new = tmp_path / "stages/00000002"
    assert json.loads((new / "grades.seal.json").read_bytes()) == {**meta, "version": 2, "history": [sha(before[1])]}
    assert (new / "grades.jsonl").read_bytes() == before[0]


@pytest.mark.parametrize("fault", ["weaker", "unknown", "generation"])
def test_regrade_cannot_score_unverified_place(tmp_path, fault):
    from candle.chp.records import Attested, Released

    k = Kit(tmp_path)
    preview = Attested(kind="process", generation="preview", enforced=("cpu",))
    k.plan = k.plan.model_copy(update={"place": preview})
    actual = preview.model_copy(update={"generation": "trial", "enforced": () if fault == "weaker" else preview.enforced})
    released = Released(generation="foreign" if fault == "generation" else "trial", clean=None if fault == "unknown" else True)
    k.record.update(plan_sha256=k.plan.sha256, place=actual.model_dump(), released=released.model_dump())
    k.write()
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == "blocked" and row["reason"] == "isolation" and not row["checks"]


def test_regrade_counts_the_translation_place(tmp_path):
    from candle.chp.peer import encode
    from candle.chp.records import Attested, Released

    k = Kit(tmp_path)
    preview = Attested(kind="process", generation="preview", enforced=())
    k.plan = k.plan.model_copy(update={"place": preview})
    k.record.update(plan_sha256=k.plan.sha256, place={**preview.model_dump(), "generation": "live"}, released=Released(generation="live", clean=True).model_dump())
    for clean in (None, False, True):
        k.files["places.jsonl"] = b"".join(
            encode({"state": "owned", "generation": name, "owner": 1, "home": "/unused", "kind": "process"}) + encode({"state": "released", "generation": name, "clean": end, "found": []})
            for name, end in (("live", True), ("translation", clean))
        )
        k.write()
        row = grade.grade_trial(tmp_path, k.plan, k.slot)
        assert row["triage"] == ("behavior" if clean else "blocked")
