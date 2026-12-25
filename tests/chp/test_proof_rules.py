"""Challenge field-level agreement while keeping the rest of the archive consistent."""

from copy import deepcopy

import pytest
from trialkit import Kit, check

from candle.chp import grade, rules
from candle.chp.dialects import digest


def test_empty_taps_still_need_a_receipt(tmp_path):
    k = Kit(tmp_path)
    frames = k.frames()
    taps = frames[-1]["frame"]["ok"]["taps"]
    assert taps["note"] == dict(opened=0, written=0)
    assert rules.stream(k.write(frames)).fields["closures"] == "agree"
    del taps["note"]
    stream = rules.stream(k.write(frames)).fields
    assert stream["facts"] == stream["facts_sha256"] == "agree"
    assert stream["closures"] == "conflict"
    assert grade.grade_trial(tmp_path, k.plan, k.slot)["triage"] == "eval_error"


@pytest.mark.parametrize("problem", ["foreign", "reordered", "delegate", "duplicate"])
def test_one_primary_terminal_per_run(tmp_path, problem):
    k = Kit(tmp_path)
    assert rules.runs(k.write()).fields["runs"] == "agree"
    if problem == "delegate":
        k.fact("run.end", 1)["actor"] = "sub:helper#1"
    if problem == "duplicate":
        k.facts.append(deepcopy(k.fact("run.end", 1)))
    frames = k.frames()
    if problem in ("foreign", "reordered"):
        frames[-1]["frame"]["ok"]["runs"] = ["r1", "foreign"] if problem == "foreign" else ["r2", "r1"]
    trial = k.write(frames)
    assert set(rules.stream(trial).fields.values()) == {"agree"}
    assert rules.runs(trial).fields["runs"] == "conflict"
    assert grade.grade_trial(tmp_path, k.plan, k.slot)["triage"] == "blocked"


def test_issued_arguments_match_the_served_call(tmp_path):
    k = Kit(tmp_path)
    call = k.fact("model.answer")["body"]["message"]["calls"][0]
    assert call["args_sha256"] == digest({})
    assert rules.answers(k.write()).fields["calls"] == "agree"
    call["args_sha256"] = digest({"path": "inputs/other"})
    result = rules.answers(k.write())
    assert result.fields["messages"] == "agree" and result.fields["calls"] == "conflict"


@pytest.mark.parametrize("tap", ["tool.raw", "tool.visible"])
@pytest.mark.parametrize("problem", ["missing", "gap"])
def test_each_tool_tap_accounts_for_its_attempts(tmp_path, tap, problem):
    k = Kit(tmp_path)
    assert rules.tools(k.write()).fields["attempts"] == "agree"
    if problem == "missing":
        k.facts = [f for f in k.facts if f["tap"] != tap]
    else:
        for i in (0, 1):
            k.fact(tap, i)["body"]["attempt"] = 2
    trial = k.write()
    assert rules.stream(trial).fields["closures"] == "agree"
    tools = rules.tools(trial).fields
    assert tools["calls"] == tools["results"] == "agree" and tools["attempts"] == "conflict"


@pytest.mark.parametrize("tap", ["model.request", "model.answer", "tool.visible"])
def test_an_observed_call_cannot_earn_a_zero_count(tmp_path, tap):
    probe = f'def check(view):\n    return {{"passed": view.count("{tap}") == 0}}\n'
    k = Kit(tmp_path, checks=(check(tap),), probe=probe.encode())
    k.write()
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == "behavior" and row["passed"] is False
    omitted = {"tool.raw", "tool.visible"} if tap == "tool.visible" else {tap}
    k.facts = [f for f in k.facts if f["tap"] not in omitted]
    trial = k.write()
    assert rules.stream(trial).fields["closures"] == "agree"
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["levels"][tap]["state"] == "conflict"
    assert row["triage"] == "eval_error" and row["passed"] is None


def test_rendered_tool_text_needs_a_matching_source(tmp_path):
    k = Kit(tmp_path)
    payload = k.body(1)
    tool = payload["messages"][-1]
    assert tool["role"] == "tool"
    original = digest(tool["content"])
    tool["content"] = "reformatted"
    k.replace_body(1, payload)
    sent = k.fact("model.request", 1)["body"]["messages"][-1]
    sent.update(sha256=digest(tool["content"]), chars=len(tool["content"]))
    for source, expected in [(original, "agree"), (digest("unrelated"), "conflict")]:
        sent["edits"] = [dict(kind="format", source_sha256=source)]
        fields = rules.tools(k.write()).fields
        assert fields["results"] == "agree" and fields["visible"] == expected


def test_pass_belongs_to_the_run_that_rewrote_history(tmp_path):
    k = Kit(tmp_path, compact=True)
    assert rules.rewrites(k.write()).fields["passes"] == "agree"
    k.fact("context.pass").update(turn=1, run="r1")
    trial = k.write()
    assert rules.runs(trial).fields["ownership"] == "agree"
    fields = rules.rewrites(trial).fields
    assert fields["calls"] == "agree" and fields["passes"] == "conflict"
