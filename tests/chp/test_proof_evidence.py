"""Compare each caller's evidence against its own messages and charges."""

from dataclasses import replace

import pytest
from trialkit import Kit

from candle.chp import evidence, measure, schema
from candle.chp.dialects import digest


@pytest.mark.parametrize("stamped", [True, False])
def test_retries_keep_each_callers_messages(tmp_path, stamped):
    k = Kit(tmp_path, retry=True)
    retry = k.body(2)
    retry["messages"][0]["content"] = "retry instructions"
    retry["messages"][-1]["content"] = "reframed tool result"
    k.replace_body(2, retry)
    trial = k.write()
    first, failed, again, last = trial.wire
    # A helper reuses the main decision's stamp between its attempts.
    helper = replace(again, row=dict(again.row, actor="system:compaction"))
    wire = []
    for n, entry in enumerate((first, failed, helper, again, last), 1):
        row = dict(entry.row, seq=n)
        if not stamped:
            row["claimed_call"] = None
        wire.append(replace(entry, row=row))
    viewed = evidence.requests(replace(trial, wire=tuple(wire)))
    assert [(r.actor, r.decision, r.attempt) for r in viewed] == [("main", 1, 1), ("main", 2, 1), ("system:compaction", 1, 1), ("main", 2, 2), ("main", 1, 1)]
    assert viewed[1].status == 429 and viewed[3].status == 200
    for request, entry in zip(viewed, wire, strict=True):
        messages = entry.request.messages
        assert request.system == messages[0].text and request.system_sha256 == digest(messages[0].text)
        assert request.messages == messages[1:]
        assert request.grouping == ("stamped" if stamped else "inferred")


def test_only_primary_replies_contribute_to_primary_metrics():
    answers = []
    for n, (actor, tokens, cached, latency, tools) in enumerate([("main", 13, 3, 7, 1), ("sub:worker#1", 23, 5, 11, 2), ("system:compaction", 31, None, 19, 0), ("main", 17, 2, 13, 0)], 1):
        calls = tuple(schema.CallRef(id=f"{n}-{i}", name="read") for i in range(tools))
        message = schema.Message(role="assistant", sha256=digest("reply"), chars=5, calls=calls)
        usage = schema.Usage(input=tokens - 3, output=3, total=tokens, cache_read=cached)
        answer = schema.AnswerBody(message=message, usage=usage, latency_ms=latency)
        answers.append(schema.Fact(k=n, tap="model.answer", turn=1, run="r", actor=actor, body=answer))
    end = schema.RunEndBody(status="completed", calls=4, usage=schema.Usage(input=72, output=12, total=84), by_actor={"main": 30, "sub": 23, "system": 31})
    receipt = schema.Fact(k=5, tap="run.end", turn=1, run="r", body=end)
    measured = measure.extract_metrics([*answers, receipt])
    assert measured.usage_complete and measured.total_tokens == 84
    assert (measured.lead_agent_tokens, measured.subagent_tokens, measured.middleware_tokens) == (30, 23, 31)
    assert (measured.llm_calls, measured.lead_turns, measured.llm_latency_ms, measured.tool_calls) == (4, 2, 20, 3)
    assert (measured.cache_read_tokens, measured.lead_input_tokens) == (5, 24)
    # A missing run receipt leaves each answer's own charge as a floor.
    floor = measure.extract_metrics(answers)
    assert not floor.usage_complete and (floor.lead_agent_tokens, floor.subagent_tokens, floor.middleware_tokens) == (30, 23, 31)
