"""The Codex session log, read as facts. The records are synthetic and keep only the keys the reader uses."""

from __future__ import annotations

import hashlib
import json

import pytest

from candle.chp.dialects import digest
from candle.hosts.codex.translate import ROLLOUT, TURNS, facts


def event(kind, **more):
    return {"type": "event_msg", "payload": {"type": kind, **more}}


def item(kind, **more):
    return {"type": "response_item", "payload": {"type": kind, **more}}


def said(role, text, ident, typed=False):
    part = {"type": "output_text" if role == "assistant" else "input_text", "text": text}
    return item("message", role=role, id=ident, content=[part], internal_chat_message_metadata_passthrough={"content_item_kinds": ["user.text" if typed else "unknown"]})


def used(response, total=10):
    return {"type": "token_usage_record", "payload": {"response_id": response, "model": "m", "usage": {"input_tokens": total - 1, "output_tokens": 1, "total_tokens": total, "cached_input_tokens": 0}}}


def turn(run, *records, error=None):
    return [event("task_started", turn_id=run), *records, event("task_complete", turn_id=run, **({"error": error} if error else {}))]


@pytest.fixture
def read(tmp_path):
    def run(records, *, final=False, turns=(), tail=""):
        (tmp_path / ROLLOUT).write_text("".join(json.dumps(record) + "\n" for record in records) + tail)
        (tmp_path / TURNS).write_text("".join(json.dumps(line) + "\n" for line in turns))
        return facts(tmp_path, final=final)

    return run


def taps(found):
    return [fact.tap for fact in found]


CALL = item("function_call", name="exec_command", arguments='{"cmd": "x"}', call_id="c1", id="f1")


def ran(text, status="completed", code=0):
    return event("item_completed", item={"type": "CommandExecution", "id": "c1", "status": status, "exit_code": code, "aggregated_output": text})


def test_an_answer_is_named_by_the_usage_record_that_follows_its_items(read):
    found = read(turn("t1", said("user", "hi", "u1", typed=True), CALL, used("r1"), ran("out"), item("function_call_output", call_id="c1", id="o1", output="Output:\nout"), said("assistant", "ok", "a1"), used("r2")))
    answers = [fact.body for fact in found if fact.tap == "model.answer"]
    assert [(answer.message.id, len(answer.message.calls)) for answer in answers] == [("r1", 1), ("r2", 0)]
    visible = [fact.body for fact in found if fact.tap == "tool.visible"]
    assert [(body.edge, body.response) for body in visible] == [("enter", "r1"), ("leave", "r1")]


@pytest.mark.parametrize(("shown", "edit"), [("out", None), ("Output:\nout", "wrapped"), ("Output:\no", "truncated")])
def test_a_cut_is_measured_against_the_raw_output(read, shown, edit):
    found = read(turn("t1", CALL, used("r1"), ran("out"), item("function_call_output", call_id="c1", id="o1", output=shown)))
    result = next(fact.body.message for fact in found if fact.tap == "conversation")
    assert [entry.kind for entry in result.edits] == ([edit] if edit else [])
    assert all(entry.source_sha256 == digest("out") for entry in result.edits)


@pytest.mark.parametrize(("status", "code", "stamp"), [("completed", 0, "success"), ("completed", 2, "error"), ("failed", None, "error"), ("new", 0, "unknown")])
def test_the_stamp_is_the_agents_own_verdict(read, status, code, stamp):
    found = read(turn("t1", CALL, used("r1"), ran("Error: looks bad", status, code), item("function_call_output", call_id="c1", id="o1", output="Error: looks bad")))
    assert next(fact.body.message.stamp.status for fact in found if fact.tap == "conversation") == stamp


def test_a_result_without_a_verdict_has_no_stamp(read):
    found = read(turn("t1", CALL, used("r1"), item("function_call_output", call_id="c1", id="o1", output="fine")))
    assert next(fact.body.message.stamp for fact in found if fact.tap == "conversation") is None


def compacted(*kept, response="r2"):
    return {"type": "compacted", "payload": {"compaction_response_id": response, "replacement_history": [record["payload"] for record in kept]}}


def test_a_compaction_names_what_left_and_whose_answer_it_was(read):
    user, context = said("user", "ask", "u1", typed=True), said("developer", "rules", "d1")
    summary, again = said("user", "SUMMARY", "s1"), said("developer", "rules", "d2")
    found = read(turn("t1", context, user, said("assistant", "answer", "a1"), used("r1"), said("assistant", "SUM", "a2"), used("r2"), compacted(user, again, summary)), final=True)
    rewrite = next(fact.body for fact in found if fact.tap == "context.rewrite")
    assert rewrite.removed == (digest("answer"),)  # the context written anew under another id did not leave
    assert (rewrite.kept, rewrite.inserted_sha256) == (2, digest("SUMMARY"))
    assert [fact.actor for fact in found if fact.tap == "model.answer"] == ["main", "system:compaction"]
    end = next(fact.body for fact in found if fact.tap == "run.end")
    assert end.by_actor == {"main": 10, "system": 10}
    thread = found[-1].body
    assert (thread.summary_known, thread.summary_sha256, len(thread.messages)) == (True, digest("SUMMARY"), 3)


def test_no_compaction_is_a_known_absence(read):
    thread = read(turn("t1", said("user", "a", "u1", typed=True)), final=True)[-1].body
    assert (thread.summary_known, thread.summary_sha256) == (True, None)


@pytest.mark.parametrize(("info", "cause"), [("usage_limit_exceeded", "provider"), ({"response_stream_disconnected": {"http_status_code": 500}}, "transport"), ("brand_new", "unknown"), (None, "unknown")])
def test_a_failed_turn_keeps_the_agents_reason(read, info, cause):
    found = read(turn("t1", error={"message": "words that are never read", "codex_error_info": info}))
    end = next(fact.body for fact in found if fact.tap == "run.end")
    assert (end.status, end.issue.cause) == ("failed", cause)


@pytest.mark.parametrize(("cancelled", "status"), [(True, "cancelled"), (False, "failed")])
def test_a_killed_process_ends_the_way_the_adapter_saw(read, cancelled, status):
    records = [event("task_started", turn_id="t1"), said("user", "a", "u1", typed=True)]
    found = read(records, turns=[{"turn": 1, "exit": -9, "cancelled": cancelled}], tail='{"type": "event_msg", "payl')
    assert [(fact.body.status, fact.src.file) for fact in found if fact.tap == "run.end"] == [(status, TURNS)]


def test_a_longer_log_only_adds_facts(read):
    first = turn("t1", said("user", "a", "u1", typed=True), said("assistant", "b", "a1"), used("r1"))
    before = read(first)
    after = read([*first, *turn("t2", said("user", "c", "u2", typed=True))])
    assert after[: len(before)] == before and len(after) > len(before)


def test_a_skill_given_to_the_agent_carries_the_digest_of_its_text(read):
    text = "---\nname: tables\n---\n\nbody </skill> body\n"
    given = said("user", f"<skill>\n<name>tables</name>\n<path>/x/SKILL.md</path>\n{text}\n</skill>", "s1")
    typed = said("user", given["payload"]["content"][0]["text"], "u1", typed=True)
    given["payload"]["internal_chat_message_metadata_passthrough"]["content_item_kinds"] = ["skills.selected_skill_instructions"]
    found = [fact.body for fact in read(turn("t1", typed, given)) if fact.tap == "skill.activation"]
    assert [(body.name, body.sha256) for body in found] == [("tables", hashlib.sha256(text.encode()).hexdigest())]
