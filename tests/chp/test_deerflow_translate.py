"""Small native records exercise both archive generations without a checkout."""

import json

import pytest

from candle.chp.dialects import canonical, digest
from candle.chp.measure import extract_metrics
from candle.chp.peer import plain
from candle.hosts.deerflow.translate import translate


def archive(root, *, runs=None, events=(), observations=(), values=None):
    (root / "runs.json").write_text(canonical(runs or [{"run_id": "r", "status": "success"}]))
    (root / "events.jsonl").write_text("".join(canonical({"run_id": "r", **event}) + "\n" for event in events))
    (root / "observations").mkdir()
    (root / "observations/records.jsonl").write_text("".join(canonical(row) + "\n" for row in observations))
    if values is not None:
        (root / "state.json").write_text(canonical({"values": values}))
    return translate(root)


def test_usage_and_missing_fields(tmp_path):
    event = {
        "event_type": "llm.ai.response",
        "metadata": {"caller": "lead_agent", "latency_ms": 12, "usage": {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10}},
        "content": {"type": "ai", "content": "hé", "tool_calls": [{"id": "x", "name": "ls", "args": {"path": "foo"}}]},
    }
    run = {"status": "success", "run_id": "r", "llm_call_count": 1, "total_input_tokens": 7, "total_output_tokens": 3, "total_tokens": 10, "lead_agent_tokens": 10, "middleware_tokens": 0, "subagent_tokens": 0}
    facts = archive(tmp_path, runs=[run], events=[event])
    assert facts == translate(tmp_path)
    assert facts[0].body.message.sha256 == digest("hé")
    assert facts[0].body.message.calls[0].args_sha256 == digest({"path": "foo"})
    assert facts[0].body.call is None and facts[1].body.unmetered is None
    assert extract_metrics(facts).model_dump() == dict(
        llm_calls=1,
        lead_turns=1,
        tool_calls=1,
        tool_errors=0,
        tool_error_types={},
        lead_input_tokens=7,
        cache_read_tokens=None,
        input_tokens=7,
        output_tokens=3,
        total_tokens=10,
        llm_latency_ms=12,
        wall_seconds=0,
        stop_reason=None,
        lead_agent_tokens=10,
        subagent_tokens=0,
        middleware_tokens=0,
        usage_complete=True,
    )


def test_old_observations_and_summary(tmp_path):
    hashes = [digest("a"), digest("b"), digest("a")]
    template = {"input_sha256": digest("prompt"), "output_sha256": digest("summary"), "markers": {"heading": 1}}
    rows = [
        {"evidence": "model_requests.v1", "call": {"run_id": "r", "caller": "lead", "logical_call": 2, "attempt": 2}, "facts": {"system_sha256": digest("normalized"), "tool_names": ["manage_current_work"]}},
        {
            "evidence": "context_compaction.v1",
            "event": {"run_id": "r", "turn": 2, "caller": "lead"},
            "facts": {"source_content_hashes": hashes, "compacted_message_count": 3, "kept_message_count": 2, "output_content_hash": digest("summary"), "transform_kind": "summarization", "transform_version": "2"},
        },
    ]
    events = [
        {"event_type": "llm.ai.response", "metadata": {"caller": "middleware:summarize"}, "content": {"type": "ai", "content": "summary", "response_metadata": {"scripted_summary": template}}},
        {"event_type": "middleware:summarize", "content": {"action": "summary_result", "changes": {"noop": True, "llm_call_skipped": False, "summarized_message_count": 3}}},
    ]
    facts = archive(tmp_path, runs=[{"run_id": "z", "status": "success"}, {"run_id": "r", "status": "success"}], events=events, observations=rows, values={"messages": [], "summary_text": "summary"})
    taps = {f.tap: f for f in facts}
    assert "model.request" not in taps
    assert taps["note"].body.data["facts"] == rows[0]["facts"]
    rewrite = taps["context.rewrite"]
    assert rewrite.turn == 2 and rewrite.src.line == 2 and rewrite.body.removed == tuple(hashes)
    assert taps["model.answer"].actor == "system:compaction"
    assert plain(taps["model.answer"].body.summary) == template
    assert taps["context.pass"].body.removed == 3 and not taps["context.pass"].body.cached
    assert taps["thread.final"].body.summary_sha256 == rewrite.body.inserted_sha256 == digest("summary")


def request(manager, call, n, attempt, messages):
    return {"evidence": "request", "manager": manager, "run_id": "r", "actor": "main", "facts": {"call": call, "n": n, "attempt": attempt, "messages": messages, "tools": ["ls"], "markers": {}}}


def test_retry_uses_callback_id_and_preserves_issue(tmp_path):
    rows = [request("m1", "same", 1, 1, []), {"evidence": "failure", "manager": "m1", "run_id": "r", "facts": {"error_type": "RateLimitError", "error_status_code": 429}}, request("m2", "same", 1, 2, [])]
    events = [
        {"event_type": "llm.error", "content": "ignored", "metadata": {"langchain_run_id": "m1", "caller": "lead_agent"}},
        {"event_type": "llm.ai.response", "content": {"type": "ai", "content": "ok"}, "metadata": {"langchain_run_id": "m2", "caller": "lead_agent"}},
    ]
    first, error, second, answer, end = archive(tmp_path, events=events, observations=rows)
    assert [first.body.attempt, second.body.attempt] == [1, 2]
    assert error.body.retry == "recovered" and error.body.cause == "provider" and error.body.http == 429
    assert first.body.call == second.body.call == answer.body.call == "same"
    assert end.body.usage is None and answer.body.usage is None


def test_tool_join_preserves_response_and_checks_edit_source(tmp_path):
    rows, events = [], []
    for n in (1, 2):
        response = f"answer{n}"
        ai = {"type": "ai", "id": response, "content": "", "tool_calls": [{"name": "ls", "id": "shared", "args": {}}]}
        tool = {"tool_call_id": "shared", "response_id": response, "attempt": 1, "run_id": "r"}
        result = {"message_id": "t", "tool_call_id": "shared", "content_sha256": digest("raw"), "chars": 3, "status": "success", "stamp": {"status": "partial_success"}}
        rows.extend([{"tool": tool, "evidence": "tool_visible_results.v1"}, {"tool": tool, "evidence": "tool_visible_results.v1", "facts": {"outcome": "returned", "messages": [result]}}])
        visible = {"type": "tool", "id": "t", "content": json.dumps({"content": "raw" if n == 1 else "different"}), "tool_call_id": "shared", "additional_kwargs": {"deerflow_tool_transforms": [{"kind": "structured_tool_result"}]}}
        rows.append(request(f"m{n}", f"c{n}", n, 1, [ai, visible]))
        events.append({"event_type": "llm.ai.response", "content": ai, "metadata": {"caller": "lead_agent"}})
    facts = archive(tmp_path, events=events, observations=rows)
    a, b = [f.body for f in facts if f.tap == "tool.visible" and f.body.edge == "leave"]
    assert a.response == "answer1" and b.response == "answer2"
    assert a.results[0].edits[0].source_sha256 == digest("raw") and not b.results[0].edits
    assert a.results[0].stamp.status == "partial_success"


def test_native_delivery_activation_and_state(tmp_path):
    path = "/mnt/user-data/outputs/file"
    events = [
        {"event_type": "run.delivery", "content": {"presented_paths": [path], "produced_paths": [path, path + "2"]}},
        {"event_type": "middleware:skill_activation", "content": {"action": "activate", "changes": {"category": "public", "skill_name": "x", "content_hash": digest("body")}}},
    ]
    state = {"messages": [{"type": "human", "content": [{"text": "a"}, {"text": "b"}], "additional_kwargs": {"hide_from_ui": True}}], "tool_artifacts": [{"handle": "art_123", "tool_name": "ls", "real_ref": "/mnt/user-data/uploads/file"}]}
    delivery, skill, _, thread = archive(tmp_path, events=events, values=state)
    assert delivery.body.presented == ("deliver/file",) and delivery.body.produced == ("deliver/file", "deliver/file2")
    assert skill.body.sha256 == digest("body")
    assert thread.body.summary_known and thread.body.summary_sha256 is None
    assert thread.body.handles[0].ref == "inputs/file"
    assert thread.body.messages[0].hidden and thread.body.messages[0].sha256 == digest("ab")


def test_foreign_turn_is_not_reassigned(tmp_path):
    with pytest.raises(ValueError, match="foreign observation"):
        archive(tmp_path, observations=[{"evidence": "model_requests.v1", "call": {"run_id": "r", "turn": 2}, "facts": {}}])


def test_callback_id_is_local_to_run_and_framing_preserves_both_digests(tmp_path):
    framed = {"type": "human", "content": "<user>question</user>", "framed_from": "question"}
    events = [{"event_type": "llm.ai.response", "run_id": run, "metadata": {"langchain_run_id": "id", "caller": "lead_agent"}, "content": {"type": "ai", "content": "ok"}} for run in ("r", "s")]
    rows = [request("id", "r/1", 1, 1, [framed]), {**request("id", "s/1", 1, 1, []), "run_id": "s"}]
    facts = archive(tmp_path, runs=[{"run_id": run, "status": "success"} for run in ("r", "s")], events=events, observations=rows)
    assert [(f.run, f.body.call) for f in facts if f.tap == "model.answer"] == [("r", "r/1"), ("s", "s/1")]
    message = facts[0].body.messages[0]
    assert message.sha256 == digest(framed["content"]) and message.edits[0].source_sha256 == digest("question")


def test_stop_and_fallback_from_structured_fields(tmp_path):
    values = {"messages": [{"type": "ai", "content": "not parsed", "additional_kwargs": {"deerflow_error_fallback": True, "error_reason": "auth", "error_status_code": 401}}]}
    end, thread = archive(tmp_path, values=values, runs=[{"run_id": "r", "status": "interrupted", "stop_reason": "model_stream_interrupted"}])
    assert end.body.status == "cancelled" and end.body.stop.kind == "infrastructure"
    assert thread.body.fallback.cause == "provider" and thread.body.fallback.fallback


def test_loaded_receipt_survives_replay_and_tap_selection(tmp_path):
    receipt = {"tree_sha256": digest("tree"), "settings_sha256": digest("settings"), "files": {"a.py": digest("code")}, "unloaded": ["b.py"]}
    (tmp_path / "capture.json").write_text(canonical({"taps": ["loaded"]}))
    (fact,) = archive(tmp_path, observations=[{"evidence": "loaded", "run_id": "r", "actor": "main", "facts": receipt}])
    assert fact.tap == "loaded" and fact.src.line == 1 and plain(fact.body) == receipt


def test_summary_counts_use_journal_boundaries(tmp_path):
    answer = dict(event_type="llm.ai.response", content=dict(type="ai", content="short"), metadata=dict(caller="middleware:summarize"))
    failure = dict(event_type="llm.error", content={}, metadata=dict(caller="middleware:summarize"))
    summary = dict(event_type="middleware:summarize", content=dict(action="summary_result", changes=dict(call_count=20, llm_call_skipped=False, summarized_message_count=3)))
    cached = dict(event_type="middleware:summarize", content=dict(action="summary_result", changes=dict(llm_call_skipped=True, summarized_message_count=2)))
    events = [dict(e, seq=i) for i, e in enumerate([answer, failure, answer, summary, cached, answer, summary, summary], 1)]
    rows = archive(tmp_path, events=events)
    assert [f.body.calls for f in rows if f.tap == "context.pass"] == [2, None, 1, None]
    path = tmp_path / "events.jsonl"
    path.write_text(path.read_text().replace('"seq":2', '"seq":5'))
    assert [f.body.calls for f in translate(tmp_path) if f.tap == "context.pass"] == [None, None, 1, None]
    path.write_text("".join(canonical(dict(e, run_id="r")) + "\n" for e in events[2:]))
    assert [f.body.calls for f in translate(tmp_path) if f.tap == "context.pass"] == [None, None, 1, None]


def test_final_checkpoint_matches_last_run(tmp_path):
    runs = [dict(run_id=name, status="success", thread_id="thread", checkpoint_id=name) for name in ("first", "last")]
    archive(tmp_path, runs=runs)
    path = tmp_path / "state.json"
    snapshot = dict(thread_id="thread", values={"messages": []}, checkpoint_id="last")
    path.write_text(canonical(snapshot))
    final = translate(tmp_path)[-1]
    assert final.tap == "thread.final" and final.run == "last"
    assert final.body.state_id == translate(tmp_path)[-2].body.state_id == "last"
    path.write_text(canonical(snapshot | dict(checkpoint_id=None)))
    assert translate(tmp_path)[-1].body.state_id is None
    for change in [dict(checkpoint_id="first"), dict(checkpoint={"id": "different"}), dict(thread_id="other")]:
        path.write_text(canonical(snapshot | change))
        with pytest.raises(ValueError, match="checkpoint|thread"):
            translate(tmp_path)
