import pytest
from trialkit import Kit, check

from candle.chp import grade, measure


def outcome(k):
    k.write()
    return grade.grade_trial(k.root, k.plan, k.slot)


@pytest.mark.parametrize(
    ("cause", "retry", "wall", "expected"),
    [
        ("provider", "recovered", False, "behavior"),
        ("provider", "exhausted", False, "blocked"),
        ("provider", "pending", True, "blocked"),
        ("transport", "none", False, "blocked"),
        ("infrastructure", "none", False, "blocked"),
        ("agent", "none", False, "behavior"),
        ("context", "none", True, "budget"),
        ("script", "none", True, "eval_error"),
    ],
)
def test_provider_precedence(tmp_path, cause, retry, wall, expected):
    k = Kit(tmp_path)
    if wall:
        k.record["outcome"] = "wall"
    k.add(2, "issue", where="model", cause=cause, code="failure", retry=retry)
    row = outcome(k)
    assert row["triage"] == expected
    assert (row["passed"] is None) == (expected in ("blocked", "eval_error"))
    if retry == "pending":
        assert "retry_pending" in row["flags"]


@pytest.mark.parametrize(("issue_line", "expected"), [(1, "budget"), (3, "blocked")])
def test_pending_issue_followed_by_a_success_cannot_block_later_wall(tmp_path, issue_line, expected):
    k = Kit(tmp_path, retry=True)
    k.record["outcome"] = "wall"
    k.add(2, "issue", where="model", cause="provider", code="429", retry="pending")
    k.facts.insert(k.facts.index(k.fact("model.answer", 2)), k.facts.pop())
    k.files["native/events"] = b"one\ntwo\nthree\n"
    k.fact("issue")["src"] = dict(file="events", line=issue_line)
    k.fact("model.answer", 2)["src"] = dict(file="events", line=2)
    assert outcome(k)["triage"] == expected


@pytest.mark.parametrize(
    ("status", "kind", "expected"),
    [
        ("completed", "limit", "budget"),
        ("completed", "safety", "behavior"),
        ("waiting", None, "blocked"),
        ("cancelled", "infrastructure", "blocked"),
        ("failed", "other", "behavior"),
    ],
)
def test_stop_even_on_success(tmp_path, status, kind, expected):
    k = Kit(tmp_path)
    values = dict(status=status, stop={"kind": kind, "code": "code"} if kind else None)
    k.fact("run.end")["body"].update(values)
    k.record["turns"][0].update(values)
    row = outcome(k)
    assert row["triage"] == expected and row["metrics"]["stop_reason"] == ("code" if kind else None)


def test_strict_cap_includes_lower_bound(tmp_path):
    total = measure.measure(Kit(tmp_path / "base").write()).total_tokens
    for cap, expected in [(total, "behavior"), (total - 1, "budget")]:
        k = Kit(tmp_path / str(cap), cap=cap)
        k.fact("run.end")["body"]["usage"]["total"] = 1
        row = outcome(k)
        assert row["triage"] == expected and row["passed"] and "usage_incomplete" in row["flags"]
        assert ("token_budget_exceeded" in row["flags"]) == (cap < total)


def test_conflict_then_block_then_script_then_budget(tmp_path):
    k = Kit(tmp_path, checks=[check("delivery")])
    k.record.update(outcome="wall", script_faults=["fault"], refused="gate")
    k.fact("delivery")["body"]["presented"] = ["deliver/missing"]
    assert outcome(k)["reason"] == "delivery.presented"
    k.fact("delivery")["body"]["presented"] = []
    assert outcome(k)["triage"] == "blocked"
    k.record["refused"] = None
    assert outcome(k)["triage"] == "eval_error"
    k.record["script_faults"] = []
    # This particular probe asks for wire without declaring it.
    assert outcome(k)["flags"] == ("check_error", "timeout")


def test_live_token_stop_differs_from_an_unmetered_refusal(tmp_path):
    from candle.chp import rules, verdict

    t = Kit(tmp_path, cap=0).write()
    live = t.plan.model_copy(update={"source": "live"})
    from dataclasses import replace

    t = replace(t, plan=live)
    t.wire[-1].row.update(outcome="refused", refusal="max_tokens", status=403)
    assert verdict.decide(t, (rules.script(t),), measure.measure(t)).triage == "budget"
    t.wire[-1].row["refusal"] = "usage unknown"
    assert verdict.decide(t, (rules.script(t),), measure.measure(t)).triage == "blocked"
