"""The standalone read experiment must stay runnable without changing the installed task catalog."""

import json
import runpy
from types import SimpleNamespace

import pytest

from candle.core.checks import validate_task
from candle.core.spec import EXPERIMENTS_DIR, load_experiment, static_experiment_tasks

EXAMPLE = EXPERIMENTS_DIR / "compacted-read-evidence"
case = SimpleNamespace(**runpy.run_path(str(EXAMPLE / "prepare.py")))
probe = SimpleNamespace(**runpy.run_path(str(EXAMPLE / "probe.py")))


def test_standalone_tasks_and_counterexamples(tmp_path):
    out = tmp_path / "case"
    case.prepare(out, "Summary\n{messages}\n")
    tasks = static_experiment_tasks(out)
    assert len(tasks) == 6 and load_experiment(out).trials == 2
    for task in tasks:
        assert task.root.parent == out / "tasks"
        assert validate_task(task) == []
        assert [c.id for c in task.checks if c.precondition] == ["scenario"]
        assert (task.root / "probe.py").read_bytes() == (EXAMPLE / "probe.py").read_bytes()
    with pytest.raises(FileExistsError):
        case.prepare(out, "{messages}")


def test_a_signature_must_match_the_correct_status_and_body(tmp_path):
    case.prepare(tmp_path / "case", "{messages}")
    keys, outcomes = case.signatures("{messages}")
    plain, stamped = keys["literal"]
    assert plain == keys["absent"][0] and outcomes[plain] == ["error", "success"]
    assert stamped != keys["absent"][1] and outcomes[stamped] == ["success"]
    root = tmp_path / "case/tasks/read-literal"
    events = json.loads((root / "reference/evidence.json").read_text())[case.EVENTS]
    ctx = SimpleNamespace(hidden=root / "hidden", events=events)
    assert probe.decision(ctx)["passed"]
    receipt = events[-1]["content"]["response_metadata"]["scripted_summary"]
    for key, size in [(plain, 2), (keys["absent"][1], 0), (keys["ordinary"][1], 0), ("0" * 64, 0)]:
        receipt["input_sha256"] = key
        result = probe.decision(ctx)
        assert not result["passed"] and result["fields"]["possible_outcomes"] == size
    for invalid in ([], [events[1], events[1]]):
        with pytest.raises(ValueError, match="one scripted"):
            probe._summary(SimpleNamespace(events=invalid))
    receipt["input_sha256"] = "broken"
    with pytest.raises(ValueError, match="invalid summary receipt"):
        probe._summary(ctx)


def test_saved_handle_only_counts_as_shown_in_durable_context(tmp_path):
    case.prepare(tmp_path / "case", "{messages}")
    root = tmp_path / "case/tasks/read-literal"
    data = json.loads((root / "reference/evidence.json").read_text())
    compact = SimpleNamespace(facts=data[case.COMPACT][0]["facts"])
    ctx = SimpleNamespace(
        hidden=root / "hidden",
        state=data[case.STATE],
        events=data[case.EVENTS],
        evidence={
            case.COMPACT: SimpleNamespace(require=lambda: [compact], complete=True),
        },
    )
    state = ctx.state["values"]
    state["tool_artifacts"] = [{"tool_name": "read_file", "tool_call_id": "call_0_0_0", "real_ref": case.PATH, "handle": "ref_1"}]
    msg = {"type": "human", "content": "ref_1"}
    state["messages"].append(msg)
    facts = probe.retained(ctx)["fields"]
    assert facts["handle_saved"] and not facts["handle_shown"]
    msg["additional_kwargs"] = {"durable_context_data": True}
    assert probe.retained(ctx)["fields"]["handle_shown"]
    state["tool_artifacts"][0]["tool_call_id"] = "another-call"
    assert not probe.retained(ctx)["fields"]["handle_shown"]


def test_incomplete_observations_are_not_scored():
    for available, records in [(False, [1]), (True, []), (True, [1, 2])]:
        ctx = SimpleNamespace(evidence={case.TOOL: SimpleNamespace(require=lambda: records, complete=available)})
        with pytest.raises(ValueError, match="one complete"):
            probe._single(ctx, case.TOOL)


@pytest.mark.deerflow
def test_oracle_matches_real_deerflow_renderer():
    from deerflow.agents.middlewares.summarization_middleware import (
        _DEERFLOW_SUMMARY_PROMPT,
        DeerFlowSummarizationMiddleware,
    )
    from deerflow.agents.middlewares.tool_result_meta import TOOL_META_KEY, tool_result_for_model
    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    middleware = DeerFlowSummarizationMiddleware(model=FakeListChatModel(responses=["unused"]), summary_prompt=_DEERFLOW_SUMMARY_PROMPT)
    keys, _ = case.signatures(_DEERFLOW_SUMMARY_PROMPT)
    call = {"name": "read_file", "args": case.ARGS, "id": "call_0_0_0"}
    for name, (status, body) in case.CASES.items():
        tool = ToolMessage(
            content=body,
            name=call["name"],
            status=status,
            tool_call_id=call["id"],
            additional_kwargs={TOOL_META_KEY: {"source": "tool_return", "status": status}},
        )
        for i, rendered in enumerate((tool, tool_result_for_model(tool))):
            history = [
                HumanMessage(content=case.FIRST),
                AIMessage(content="", tool_calls=[call]),
                rendered,
                AIMessage(content=case.ACK),
            ]
            assert case.digest(middleware._build_summary_prompt(history)) == keys[name][i]
        assert tool.content == body
