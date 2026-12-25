"""Read native receipts and compare the reference peer with its HTTP exchanges."""

from pathlib import Path

import pytest
from test_deerflow_translate import archive
from test_reference import HOST, bind, job_for

from candle.chp import dialects, schema
from candle.chp.endpoint import Endpoint, Reply, Script
from candle.chp.session import Session


def test_produced_file_without_presentation(tmp_path):
    paths = dict(presented_paths=[], produced_paths=["/mnt/user-data/outputs/file"])
    facts = archive(tmp_path, events=[dict(event_type="run.delivery", content=paths)])
    (receipt,) = [f.body for f in facts if f.tap == "delivery"]
    assert receipt.presented == () and receipt.produced == ("deliver/file",)


@pytest.mark.parametrize(("reason", "status", "cause"), [("auth", 401, "provider"), ("context_overflow", 503, "context")])
def test_last_reply_supplies_the_fallback(tmp_path, reason, status, cause):
    messages = [
        dict(type="human", content="first"),
        dict(type="ai", content="earlier"),
        dict(type="human", content="again"),
        dict(type="ai", content="last", additional_kwargs=dict(deerflow_error_fallback=True, error_reason=reason, error_status_code=status)),
    ]
    thread = archive(tmp_path, values=dict(messages=messages))[-1].body
    assert [(m.role, m.sha256) for m in thread.messages] == [(role, dialects.digest(m["content"])) for role, m in zip(("user", "assistant", "user", "assistant"), messages, strict=True)]
    issue = thread.fallback
    assert issue.fallback and (issue.cause, issue.code, issue.http) == (cause, reason, status)


def test_parallel_completions_keep_their_attempt(tmp_path):
    def observation(response, call, attempt, outcome=None):
        row = dict(evidence="tool_raw_results.v1", tool=dict(run_id="r", response_id=response, tool_call_id=call, attempt=attempt))
        if outcome:
            row["facts"] = dict(outcome=outcome, messages=[])
        return row

    a, b, retry, later = ("first", "shared", 1), ("first", "other", 1), ("first", "shared", 2), ("next", "shared", 1)
    rows = [observation(*a), observation(*b), observation(*b, "returned"), observation(*a, "interrupted"), observation(*retry), observation(*retry, "returned"), observation(*later), observation(*later, "returned")]
    attempts = [f.body for f in archive(tmp_path, observations=rows) if f.tap == "tool.raw"]
    assert [(t.response, t.call, t.attempt) for t in attempts if t.edge == "enter"] == [a, b, retry, later]
    assert [(t.response, t.call, t.attempt, t.outcome) for t in attempts if t.edge == "leave"] == [(*b, "returned"), (*a, "interrupted"), (*retry, "returned"), (*later, "returned")]


def test_requests_and_charges_match_each_exchange(tmp_path):
    first = Reply(calls=(("read", {"path": "inputs/a"}),), status=429, times=1)
    script = Script(((first, Reply(text="read")), (Reply(text="done"),)), {"system:compaction": Reply(text="summary")})
    facts, runs = [], {}
    bodies = tmp_path / "bodies"
    with Session(HOST, tmp_path, timeout=6, on_fact=facts.append) as session, Endpoint(script, tmp_path / "wire", bodies) as endpoint:
        job = job_for(session.call("hello"), settings={"config": {"at_messages": 4}})
        assert isinstance(session.call("open", bind(session, endpoint, job)), schema.Opened)
        (Path(session.grant.drop) / "a").write_text("private file content")
        for turn, names in [(1, ["a"]), (2, [])]:
            assert session.call("put", dict(turn=turn, names=names)) == schema.Put(accepted=tuple(names))
            endpoint.open_turn(turn)
            reply = session.call("turn", dict(turn=turn, text=f"private question {turn}"))
            assert reply.status == "completed"
            runs[turn] = reply.run
        assert session.call("finish").runs == tuple(runs.values())

    assert [row["actor"] for row in endpoint.records] == ["main", "main", "main", "system:compaction", "main"]
    requests = [f for f in facts if f.tap == "model.request"]
    for f, row in zip(requests, endpoint.records, strict=True):
        assert (f.run, f.actor, f.body.call) == (runs[row["turn"]], row["actor"], row["claimed_call"])
        wire = dialects.read(row["path"], (bodies / row["body_sha256"]).read_bytes())
        for m, raw in zip(f.body.messages, wire.messages, strict=True):
            assert (m.role, m.chars, m.sha256, m.call_id) == (raw.role, len(raw.text), raw.sha256, raw.call_id)
            assert [(c.id, c.name, c.args_sha256) for c in m.calls] == [(c.id, c.name, dialects.digest(c.args)) for c in raw.calls]
        assert "private question" not in f.body.model_dump_json()

    answered = [row for row in endpoint.records if row.get("served")]
    assert len(answered) == 4
    answers = [f for f in facts if f.tap == "model.answer"]
    for f, row in zip(answers, answered, strict=True):
        assert (f.run, f.actor, f.body.call) == (runs[row["turn"]], row["actor"], row["claimed_call"])
        charge = row["served"]["usage"]
        assert f.body.usage == schema.Usage(input=charge["input_tokens"], output=charge["output_tokens"], total=charge["total_tokens"])
