import json
import os

import pytest
from trialkit import OUT, Kit, put, reseal

from candle.chp import archive, grade
from candle.chp.dialects import digest


@pytest.mark.parametrize(
    ("damage", "field"),
    [
        ("change", "digest"),
        ("add", "members"),
        ("drop", "members"),
        ("link", "members"),
        ("hardlink", "members"),
        ("body", "bodies"),
        ("reply", "wire"),
        ("request", "wire"),
        ("execution", "identity"),
        ("plan", "identity"),
        ("position", "schedule"),
        ("duplicate", "members"),
        ("torn", "members"),
    ],
)
def test_broken_archive(tmp_path, damage, field):
    k = Kit(tmp_path)
    t = k.write()
    assert archive.read_trial(tmp_path, k.slot).seal_sha256 == t.seal_sha256
    path = k.path
    target = path / "files" / OUT
    if damage == "change":
        target.write_bytes(b"other")
    if damage == "drop":
        target.unlink()
    if damage == "add":
        put(path / "unsealed", b"!")
    if damage == "link":
        target.unlink()
        target.symlink_to(path / "host.log")
    if damage == "hardlink":
        other = tmp_path / "linked"
        target.rename(other)
        os.link(other, target)
    if damage == "body":
        put(path / "bodies" / k.wire[0]["body_sha256"], b"{}")
        reseal(path)
    if damage in ("reply", "request"):
        if damage == "reply":
            k.wire[0]["served"]["text_sha256"] = digest("fake")
        else:
            k.wire[0]["messages"] += 1
        put(path / "wire.jsonl", b"".join(json.dumps(w).encode() + b"\n" for w in k.wire))
        reseal(path)
    if damage in ("execution", "plan"):
        k.record.update({"execution_id": "other"} if damage == "execution" else {"plan_sha256": digest("other")})
        put(path / "trial.json", k.record)
        reseal(path)
    if damage == "position":
        put(path / "seal.json", t.seal.model_dump(mode="json") | {"slot": k.plan.schedule[1].model_dump(mode="json")})
        with pytest.raises(archive.ArchiveError, match="position"):
            archive.load_trial(k.plan, path)
        return
    if damage in ("duplicate", "torn"):
        put(path / "frames.jsonl", b'{"a":1,"a":2}\n' if damage == "duplicate" else b"{}")
        reseal(path)
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == "eval_error" and row["passed"] is None and not row["checks"]
    assert row["rules"][0]["rule"] == "seal" and row["rules"][0]["fields"][field] == "conflict"


def test_schedule_rejects_duplicate_or_reordered_positions(tmp_path):
    k = Kit(tmp_path)
    k.write()
    p = k.plan.model_dump(mode="json")
    p["schedule"].reverse()
    put(tmp_path / "plan.json", p)
    with pytest.raises(archive.ArchiveError, match="schedule"):
        archive.load_plan(tmp_path)


def test_faithfully_archived_host_failure(tmp_path):
    k = Kit(tmp_path)
    k.record.update(outcome="fault", problem={"code": "protocol"})
    t = k.write(k.frames()[:-1])
    assert t.live.finish is None and t.record.problem.code == "protocol"
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == "blocked" and row["reason"] == "protocol" and row["seal_sha256"]


@pytest.mark.parametrize("dialect", ["/chat/completions", "/responses"])
@pytest.mark.parametrize("stream", [True, False])
def test_body_reader_checks_both_transports(dialect, stream):
    from candle.chp import dialects as d

    payload = d.canonical(dict(stream=stream, messages=[{"role": "user", "content": "hi"}], input="hi")).encode()
    req = d.read(dialect, payload)
    calls = (d.Call("id", "fn", {"x": 1}),)
    usage = d.estimate(req, "hi", calls)
    body = d.answer(req, "reply", "hi", calls, usage)[1]
    assert archive._served(req, body) == dict(body_sha256=archive.sha(body), text_sha256=digest("hi"), calls=[dict(id="id", name="fn", args_sha256=digest({"x": 1}))], usage=usage)


def test_namespaced_response_roundtrip():
    from candle.chp import dialects as d

    payload = d.canonical(dict(input="hi", stream=True, tools=[{"type": "namespace", "name": "ns", "tools": [{"name": "fn"}]}])).encode()
    req = d.read("/responses", payload)
    calls = (d.Call("item", "ns.fn", {}),)
    body = d.answer(req, "reply", "", calls, d.estimate(req, "", calls))[1]
    assert archive._served(req, body)["calls"] == [dict(name="ns.fn", id="item", args_sha256=digest({}))]


def test_plan_receipt_when_present(tmp_path):
    k = Kit(tmp_path)
    k.write()
    put(tmp_path / "plan.sha256", b"changed\n")
    with pytest.raises(archive.ArchiveError):
        archive.load_plan(tmp_path)
