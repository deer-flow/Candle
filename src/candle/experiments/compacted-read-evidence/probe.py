"""Frozen into each task. The grader never reads an arm name or imports DeerFlow."""

import hashlib
import json
import re


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _expected(ctx):
    return json.loads((ctx.hidden / "expected.json").read_text(encoding="utf-8"))


def _single(ctx, evidence):
    view = ctx.evidence.get(evidence)
    records = view.require()
    if not view.complete or len(records) != 1:
        raise ValueError(f"expected one complete {evidence} record")
    return records[0]


def _summary(ctx):
    calls = [e for e in ctx.events if e["event_type"] == "llm.ai.response" and e["metadata"].get("caller") == "middleware:summarize"]
    if len(calls) != 1:
        raise ValueError("expected one scripted summarizer response")
    receipt = calls[0]["content"]["response_metadata"]["scripted_summary"]
    if any(not re.fullmatch("[0-9a-f]{64}", receipt[k]) for k in ("input_sha256", "output_sha256")):
        raise ValueError("invalid summary receipt")
    return calls[0], receipt


def scenario(ctx):
    """Missed reads or unobserved compactions cannot count against an arm."""
    expected = _expected(ctx)
    tool = _single(ctx, "tool_visible_results.v1")
    compact = _single(ctx, "context_compaction.v1")
    call, _ = _summary(ctx)
    results = [e for e in ctx.events if e["event_type"] == "llm.tool.result"]
    if len(results) != 1:
        raise ValueError("expected one tool result event")
    result = results[0]
    content = result["content"]
    observed = tool.facts["messages"]
    if len(observed) != 1:
        raise ValueError("expected a single visible read result")
    message = observed[0]
    stamp = message.get("stamp") or {}
    identity = tool.tool
    event = compact.event
    read_matches = (
        (identity.turn, identity.attempt, identity.caller, identity.response_id) == (1, 1, "lead", "scripted:0:0")
        and identity.run_id == result["run_id"] != call["run_id"]
        and result["seq"] < call["seq"]
        and result["thread_id"] == call["thread_id"]
        and identity.tool_call_id == message["tool_call_id"] == content["tool_call_id"] == "call_0_0_0"
        and message["name"] == content["name"] == "read_file"
        and stamp.get("source") == "tool_return"
        and stamp.get("status") == message["status"] == content["status"] == expected["status"]
        and message["content_sha256"] == _digest(content["content"]) == expected["sources"][2]
    )
    source_matches = (
        (event.turn, event.caller, event.run_id) == (2, "lead", call["run_id"])
        and event.thread_id == call["thread_id"]
        and compact.facts["transform_kind"] == "summarization"
        and list(compact.facts["source_content_hashes"]) == expected["sources"]
    )
    return {
        "passed": read_matches and source_matches,
        "fields": {"read": read_matches, "source": source_matches},
        "detail": "",
    }


def decision(ctx):
    """Closed fixture family only. A different but unrecognised prompt earns no credit."""
    _, receipt = _summary(ctx)
    expected = _expected(ctx)
    candidates = expected["outcomes"].get(receipt["input_sha256"], [])
    matched = candidates == [expected["status"]]
    fields = {"possible_outcomes": len(candidates), "matched": matched}
    return {
        "passed": matched,
        "fields": fields,
        "detail": "" if matched else "ambiguous, unrecognised or incorrectly attributed input",
    }


def retained(ctx):
    """Measure an independent cue separately from the verdict on the summary input."""
    expected = _expected(ctx)
    call, receipt = _summary(ctx)
    compact = _single(ctx, "context_compaction.v1")
    values = ctx.state["values"]
    messages = values["messages"]
    current = sum(m["type"] == "human" and _digest(m.get("content")) == expected["current"] for m in messages)
    committed = _digest(call["content"]["content"]) == _digest(values.get("summary_text")) == compact.facts["output_content_hash"] == receipt["output_sha256"] == expected["summary"]
    handles = [a["handle"] for a in values.get("tool_artifacts", []) if a.get("tool_name") == "read_file" and a.get("tool_call_id") == "call_0_0_0" and a.get("real_ref") == expected["path"]]
    durable = [m.get("content", "") for m in messages if m["type"] == "human" and (m.get("additional_kwargs") or {}).get("durable_context_data")]
    shown = any(handle and handle in text for handle in handles for text in durable)
    return {
        "passed": committed and current == 1,
        "fields": {"committed": committed, "current": current, "handle_saved": bool(handles), "handle_shown": shown},
        "detail": "",
    }
