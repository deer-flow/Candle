import pytest
from trialkit import Kit, msg

from candle.chp import measure, rules
from candle.chp.dialects import canonical
from candle.chp.schema import Fact


def facts(*items):
    return tuple(Fact.model_validate_json(canonical(dict(tap=tap, k=i, run=run, turn=1, body=body))) for i, (tap, run, body) in enumerate(items, 1))


def test_component_floors_are_per_run(tmp_path):
    rows = []
    for run, charged, observed in [("a", 5, 10), ("b", 100, 20)]:
        rows.append(("model.answer", run, dict(message=msg("assistant", "hi"), usage={"total": observed})))
        rows.append(("run.end", run, dict(status="completed", usage={"total": charged}, by_actor={"main": charged}, calls=1)))
    m = measure.extract_metrics(facts(*rows))
    assert m.total_tokens == m.lead_agent_tokens == 110 and not m.usage_complete
    assert m.cache_read_tokens is None and m.llm_calls == 2
    k = Kit(tmp_path)
    k.fact("model.answer")["body"]["usage"]["input"] = 0
    k.fact("run.end")["body"]["usage"]["input"] -= 1
    t = k.write()
    assert rules.usage(t).fields["input"] == "conflict"
    assert measure.measure(t).input_tokens == sum(w.served["usage"]["input_tokens"] for w in t.wire)


@pytest.mark.parametrize("problem", ["cache", "meter", "absent", "usage", "unkeyed"])
def test_unknown_costs(tmp_path, problem):
    k = Kit(tmp_path)
    base = measure.measure(k.write())
    assert base.usage_complete and base.cache_read_tokens == 0 and base.lead_turns == 3 and base.wall_seconds == 0.2 and base.llm_latency_ms == 6
    if problem == "cache":
        del k.fact("model.answer")["body"]["usage"]["cache_read"]
    if problem == "meter":
        k.fact("run.end")["body"]["unmetered"] = 1
    if problem == "absent":
        k.facts.remove(k.fact("run.end"))
    if problem == "usage":
        del k.fact("run.end")["body"]["usage"]
    if problem == "unkeyed":
        k.fact("model.answer")["run"] = None
    m = measure.measure(k.write())
    assert m.usage_complete == (problem == "cache")
    assert (m.cache_read_tokens is None) == (problem == "cache")
    assert m.total_tokens >= base.total_tokens


def test_reused_tool_ids_do_not_transfer_stamps():
    first = msg("tool", "1", id="m1", call_id="again")
    second = msg("tool", "2", id="m2", call_id="again")
    final = dict(second, stamp=dict(status="error", error_type="Bad"))
    journal = [("conversation", "run", {"message": m}) for m in (first, second)]
    data = facts(*journal, ("thread.final", "run", {"messages": [final]}))
    m = measure.extract_metrics(data)
    assert m.tool_errors is None and m.tool_error_types == {"Bad": 1}
    first["failed"] = True
    m = measure.extract_metrics(facts(*journal, ("thread.final", "run", {"messages": [final]})))
    assert m.tool_errors == 2 and m.tool_error_types == {"Bad": 1, "unknown": 1}


def test_unmetered_answer_is_not_a_zero_cost_ceiling(tmp_path):
    t = Kit(tmp_path).write()
    baseline = measure.measure(t)
    t.wire[0].served["usage"] = None
    assert rules.usage(t).fields["total"] == "unknown"
    result = measure.measure(t)
    assert not result.usage_complete and result.llm_calls == baseline.llm_calls
    assert result.total_tokens == baseline.total_tokens
