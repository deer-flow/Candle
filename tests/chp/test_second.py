"""The second attack (lab/round6/second.md): lies that passed after the first repair, and honest hosts that were refused by it."""

from __future__ import annotations

import pairkit
import pytest
import wirekit
from test_deerflow_translate import archive

from candle.chp import rules
from candle.chp.dialects import canonical, content_digest, digest
from candle.chp.plan import PlanRefused


def conflicts(row):
    return {f"{rule['rule']}.{field}" for rule in row["rules"] for field, state in rule["fields"].items() if state == "conflict"}


def scored(row):
    return row["passed"] if row["triage"] != "eval_error" else None


# A lie is a conflict where a witness contradicts it, and at least never enough for a check that asks for proof.
LIES = {
    "edit": {"tools.visible"},  # an edit of a later result with the same call id
    "noedit": {"tools.visible"},
    "copy": {"tools.results"},  # a summarizer reads a result that did not exist yet
    "nocopy": {"tools.results"},
    "actors": {"usage.input", "usage.output"},  # tokens moved from one system actor to another
    "partial": {"usage.input"},  # one missing amount does not excuse the other
    "aux": set(),  # the provider cut the answer short, the host does not say so
    "length": set(),
    "order": {"rewrites.sources"},  # neither the order of the calls nor that of the results
    "first": {"rewrites.retained"},  # "removed" before the first main request, and still there
}


@pytest.mark.parametrize("name", LIES)
def test_a_lie_about_the_wire_is_not_scored(tmp_path, name):
    _, (honest, lying) = wirekit.play(tmp_path, name)
    assert conflicts(honest) == set() and scored(honest) is False
    assert conflicts(lying) == LIES[name] and scored(lying) is None


def test_ids_are_not_an_effect(tmp_path):
    # The provider made up another id. That is no sign that the setting reached the model.
    _, (first, second) = wirekit.play(tmp_path, "ids")
    assert first["wire_sha256"] == second["wire_sha256"]


@pytest.mark.parametrize("name", ["parts", "blocks", "mcp", "retry"])
def test_the_same_words_as_parts_or_after_a_retry(tmp_path, name):
    _, rows = wirekit.play(tmp_path, name)
    assert [(conflicts(row), scored(row)) for row in rows] == [(set(), True)] * 2
    assert rows[1]["operations"]["unknown_usage"] == (name == "retry")


HOSTS = {
    "empty": {"usage.input", "usage.output", "usage.total", "usage.main"},  # 1000 tokens and no request
    "cache": {"usage.cache_read"},  # a hit the provider did not report
    "args": set(),  # another argument than the one that was sent
    "kept": set(),  # a count that the budget contradicts
    "steps": {"script.unplayed"},
    "between": {"cuts.settled"},
    "late": {"cuts.settled"},
}


@pytest.mark.parametrize("name", HOSTS)
def test_a_lying_host_is_not_scored(tmp_path, name):
    (honest, lying), result, _ = pairkit.play(tmp_path, name)
    assert conflicts(honest) == set() and scored(honest) is False
    assert conflicts(lying) == HOSTS[name] and scored(lying) is None
    assert not result["cost_pairs"]


def test_a_tool_that_was_never_offered_has_no_proven_schema(tmp_path):
    rows, _, trials = pairkit.play(tmp_path, "schema")
    assert [scored(row) for row in rows] == [None, None]
    assert [rules.assembly(trial).fields["schemas"] for trial in trials] == ["unknown", "unknown"]


def test_the_user_may_say_the_same_thing_twice(tmp_path):
    # Compaction removes the first "continue"; the second one is new.
    rows, _, _ = pairkit.play(tmp_path, "repeat")
    assert [(conflicts(row), scored(row)) for row in rows] == [(set(), True)] * 2


@pytest.mark.parametrize("name", ["duplicate", "claims"])
def test_the_plan_refuses_it(tmp_path, name):
    with pytest.raises(PlanRefused, match="unique" if name == "duplicate" else "asks for it at closed"):
        pairkit.play(tmp_path, name)


NOTE = "[The tool completed without returning any text content.]"
PARTS = [{"type": "text", "text": "one "}, {"type": "text", "text": "two"}]


@pytest.mark.parametrize(("stored", "sent", "edited"), [(PARTS, PARTS, False), (PARTS, "one two", False), ([], NOTE, True), ("plain", "plain", False)])
def test_deerflow_stores_parts_and_sends_text(tmp_path, stored, sent, edited):
    """DeerFlow's own records digest the list. The adapter names one text by one digest, and declares the edit that leaves no trail."""

    def tool(content):
        return {"type": "tool", "id": "out", "name": "read", "tool_call_id": "c", "status": "success", "content": content}

    issued = {"type": "ai", "id": "a", "content": "", "tool_calls": [{"id": "c", "name": "read", "args": {}}]}
    identity = {"response_id": "a", "tool_call_id": "c", "attempt": 1, "run_id": "r", "caller": "lead"}
    result = {"message_id": "out", "tool_call_id": "c", "name": "read", "chars": 1, "content_sha256": digest(stored), "status": "success"}
    facts = archive(
        tmp_path,
        events=[
            {"event_type": "llm.ai.response", "metadata": {"caller": "lead_agent", "usage": {}}, "content": issued},
            {"event_type": "llm.tool.result", "content": tool(stored)},
        ],
        observations=[
            {"evidence": "tool_visible_results.v1", "tool": identity, "facts": {"outcome": "returned", "messages": [result]}},
            {"evidence": "request", "run_id": "r", "manager": "m", "facts": {"n": 1, "attempt": 1, "call": "x", "tools": [], "messages": [issued, tool(sent)], "markers": {}}},
            {
                "evidence": "context_compaction.v1",
                "event": {"run_id": "r", "turn": 1, "caller": "lead"},
                "facts": {"source_content_hashes": [digest(stored)], "compacted_message_count": 1, "kept_message_count": 1, "output_content_hash": digest("s"), "transform_kind": "summarization", "transform_version": "2"},
            },
        ],
    )
    taps = {f.tap: f.body for f in facts}
    kept = content_digest(stored)
    assert taps["conversation"].message.sha256 == taps["tool.visible"].results[0].sha256 == kept
    assert taps["context.rewrite"].removed == (kept,)
    shown = taps["model.request"].messages[-1]
    assert shown.sha256 == digest(sent if isinstance(sent, str) else "one two")
    assert [e.source_sha256 for e in shown.edits] == ([kept] if edited else [])
    assert canonical(shown.model_dump()).count("content_compatibility") == edited
