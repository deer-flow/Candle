from dataclasses import replace

import pytest
from trialkit import OUT, Kit

from candle.chp import evidence, rules
from candle.chp.dialects import digest
from candle.chp.records import Check, Need
from candle.chp.view import Missing


def view(t, *needs):
    return evidence.View(t, rules.evaluate(t), Check(id="probe", type="probe", needs=needs), None)


def test_access_states_and_absence(tmp_path):
    k = Kit(tmp_path)
    t = k.write()
    v = view(t, Need(tap="note"), Need(tap="actor"), Need(tap="files"), Need(tap="model.request", level="observed"))
    assert v.state("model.wire").state == "unasked"
    assert v.state("actor").state == "unknown"
    assert v.state("note").state == "none" and v.count("note") == 0
    assert v.state("model.request").state == "present"
    assert v.file(OUT) == b'{"n":2}' and v.file("work/missing") is None
    assert v.snapshot(1, OUT) == b'{"n":1}' and v.snapshot(1, "work/missing") is None
    for read in (v.requests, lambda: v.facts("actor"), lambda: v.count("model.request"), lambda: v.snapshot(2, OUT), lambda: v.facts("note", actor="sub:x#1")):
        with pytest.raises(Missing):
            read()
    with pytest.raises(ValueError):
        v.file("work/../host.log")


def test_loss_never_means_zero(tmp_path):
    k = Kit(tmp_path)
    frames = k.frames()
    frames[-1]["frame"]["ok"]["taps"]["note"].update(opened=1, lost=1)
    t = k.write(frames)
    v = view(t, Need(tap="note"))
    assert v.state("note").state == "lost" and v.state("note").level is None
    with pytest.raises(Missing):
        v.count("note")
    t = k.write(frames[:-1])
    v = view(t, Need(tap="model.answer", level="observed"), Need(tap="run.end"))
    assert len(v.facts("model.answer")) == 3 and v.state("run.end").state == "lost"
    with pytest.raises(Missing):
        v.facts("run.end")


def test_levels_and_conflicts_belong_to_fields(tmp_path):
    k = Kit(tmp_path)
    k.fact("model.request")["body"]["tools"] = []
    t = k.write()
    for field in ("messages", "tools"):
        v = view(t, Need(tap="model.request", level="independent", fields=(field,)))
        if field == "messages":
            assert v.state("model.request").level == "independent" and v.count("model.request") == 3
        else:
            assert v.state("model.request").state == "conflict"
            with pytest.raises(Missing):
                v.facts("model.request")
    assert view(t, Need(tap="model.wire")).requests()[0].tools == ("look",)


@pytest.mark.parametrize("loss", ["summary", "stop", "failed", "pass", "unfinished", "wire"])
def test_reconciled_zero_requires_every_witness(tmp_path, loss):
    k = Kit(tmp_path)
    need = Need(tap="context.rewrite", level="reconciled")
    v = view(k.write(), need)
    assert v.count(need.tap) == 0 and v.state(need.tap).level == "reconciled"
    with pytest.raises(Missing):
        view(k.write(), Need(tap=need.tap, level="independent")).count(need.tap)
    if loss == "summary":
        k.fact("thread.final")["body"]["summary_known"] = False
    if loss in ("stop", "failed"):
        values = {"stop": {"kind": "limit", "code": "limit"}} if loss == "stop" else {"status": "failed"}
        k.record["turns"][-1].update(values)
        k.fact("run.end", 1)["body"].update(values)
    if loss == "pass":
        k.add(2, "context.pass", removed=1)
    if loss == "wire":
        req = k.body(2)
        req["messages"].pop(1)
        k.replace_body(2, req)
    t = k.write(k.frames()[:-1] if loss == "unfinished" else None)
    with pytest.raises(Missing):
        view(t, need).count(need.tap)


@pytest.mark.parametrize("stamped", [True, False])
def test_wire_observation_and_failed_retry(tmp_path, stamped):
    k = Kit(tmp_path, retry=True)
    if not stamped:
        for row in k.wire:
            row["claimed_call"] = None
    payload = k.body(2)
    payload["messages"][0]["content"] = "changed [x]"
    payload["messages"][1]["content"] = "[x]*"
    payload["tools"] = [{"type": "namespace", "name": "group", "tools": [{"name": "first"}]}, {"name": "abc"}]
    k.replace_body(2, payload)
    reqs = evidence.requests(k.write())
    assert [(r.decision, r.attempt) for r in reqs] == [(1, 1), (2, 1), (2, 2), (1, 1)]
    assert {r.grouping for r in reqs} == ({"stamped"} if stamped else {"inferred"})
    assert reqs[0].system_parts == 1 and reqs[0].system == "[x][x]"
    assert reqs[0].system_sha256 == digest("[x][x]") and reqs[0].markers_in_system == {"literal": 2}
    assert reqs[2].markers_in_system == {"literal": 1} and reqs[2].markers == {"literal": 2}
    assert reqs[2].tools == ("abc", "group.first") and reqs[2].tool_sha256 == (digest({"name": "abc"}), digest({"name": "first"}))
    assert reqs[-1].run == "r2" and reqs[1].served is None


def test_stamps_group_nonadjacent_attempts_and_inference_needs_equal_inputs(tmp_path):
    t = Kit(tmp_path).write()
    one, two, _ = t.wire
    a = replace(one, row={**one.row, "seq": 3})
    wire = (one, two, a)
    assert [(r.decision, r.attempt) for r in evidence.requests(replace(t, wire=wire))] == [(1, 1), (2, 1), (1, 2)]
    wire = tuple(replace(w, row={**w.row, "claimed_call": None}) for w in [one, two, a, a])
    assert [(r.decision, r.attempt) for r in evidence.requests(replace(t, wire=wire))] == [(1, 1), (2, 1), (3, 1), (3, 2)]


def test_a_gap_allows_an_observed_example_but_remains_a_gap(tmp_path):
    k = Kit(tmp_path)
    frames = k.frames()
    frames[-1]["frame"]["ok"]["taps"]["delivery"].update(opened=3, lost=1)
    t = k.write(frames)
    v = view(t, Need(tap="delivery", level="observed"))
    assert v.state("delivery").state == "lost"
    assert v.facts("delivery")[0].body.presented == (OUT,)
    with pytest.raises(Missing):
        v.count("delivery")


def test_wire_projection_limits_reads_to_declared_fields(tmp_path):
    k = Kit(tmp_path)
    v = view(k.write(), Need(tap="model.wire", fields=("tools",)))
    r = v.requests()[0]
    assert r.tools == ("look",)
    with pytest.raises(Missing):
        _ = r.messages


def test_native_needs_sealed_observations(tmp_path):
    from trialkit import check

    from candle.chp import grade, plan

    k = Kit(tmp_path, checks=[check("native", "observed", ("logs/record",))], probe=b'def check(view):\n    return {"passed": view.native("logs/record") == b"one"}\n')
    k.files.update({"native/logs/record": b"one", "native/other": b"private"})
    t = k.write()
    selected, _ = plan.resolve_needs(t.plan.tasks, t.plan.manifest, "setting")
    assert next(n for n in selected if n.tap == "native").level == "observed"
    needs = t.task.checks[0].needs
    v = view(t, *needs)
    assert v.native("logs/record") == b"one" and v.state("native").level == "observed"
    for denied in (lambda: view(t).native("logs/record"), lambda: view(t, Need(tap="native")).native("logs/record"), lambda: v.native("other"), lambda: v.facts("native"), lambda: v.count("native")):
        with pytest.raises(Missing):
            denied()
    for path in ("../trial.json", "/etc/passwd", "logs//record", "logs/../other", "logs\\record"):
        with pytest.raises(ValueError):
            v.native(path)
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["passed"] and row["checks"][0]["level"] == "observed"
    (k.path / "native/logs/record").write_bytes(b"unsealed")
    assert v.native("logs/record") == b"one"
    assert grade.grade_trial(tmp_path, k.plan, k.slot)["triage"] == "eval_error"


def test_named_partitions_do_not_reconcile_with_usage(tmp_path):
    from candle.chp import measure

    k = Kit(tmp_path)
    k.plan.manifest.tap("model.request").params.update(counter="scaled-count")
    k.record["plan_sha256"] = k.plan.sha256
    before = measure.measure(k.write())
    split = dict(system=3, history=10, protected=9999, total=1, guard_total=55555)
    k.fact("model.request")["body"]["tokens"] = split
    t = k.write()
    v = view(t, Need(tap="model.request", fields=("tokens",)))
    assert v.token_counter() == "scaled-count"
    assert v.facts("model.request")[0].body.tokens == split
    assert v.state("model.request").level == "closed"
    assert measure.measure(t) == before and rules.usage(t).fields["total"] == "agree"
    with pytest.raises(Missing):
        view(t, Need(tap="model.request", fields=("tools",))).token_counter()
    del k.plan.manifest.tap("model.request").params["counter"]
    k.record["plan_sha256"] = k.plan.sha256
    assert rules.requests(k.write()).fields["tokens"] == "conflict"
