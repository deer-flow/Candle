"""Compare the bundled definitions to their originals and challenge the probes offline."""

import json
import runpy
from dataclasses import replace
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from candle.chp import define, dialects, evidence, schema
from candle.chp.archive import Wire
from candle.chp.dialects import Call, Message, digest
from candle.chp.view import Missing

BASE = Path(__file__).resolve().parents[2] / "src/candle"
LIB = BASE / "chp/library"
ROOTS = {"inputs": "/mnt/user-data/uploads", "work": "/mnt/user-data/workspace", "deliver": "/mnt/user-data/outputs"}
CSV, SINGLE, NONE = "deliver-csv-summary", "compaction-single", "compaction-none"
READ, LIST = "system-stable-tool-result", "system-stable-first-durable"
ANY = ("output-long", "output-short", "compact-once", "compact-never")
SUMMARY = "system:compaction"


@cache
def task(name):
    return define.load_task(LIB / "tasks" / name / "task.yaml")


@cache
def script(name):
    return define.load_script(LIB / "scripts" / f"{name}.yaml")


@cache
def probes(name):
    return runpy.run_path(str(LIB / "tasks" / name / "probe.py"))


def test_catalog_and_frozen_inputs():
    experiments = {f.stem: define.load_experiment(f) for f in (LIB / "experiments").glob("*.yaml")}
    assert set(experiments) == {"smoke", "compaction-observation", "system-prompt-stability", "any-compaction-prompt", "any-tool-output-limit"}
    names = {n for exp in experiments.values() for n in exp.tasks}
    assert names == {CSV, SINGLE, NONE, READ, LIST, *ANY} == {p.stem for p in (LIB / "scripts").glob("*.yaml")}
    for key, exp in experiments.items():
        assert key == exp.name and exp.arms["control"] != exp.arms["treatment"]
        for name in exp.tasks:
            t = task(name)
            assert t.id == name and not t.requires and len(t.turns) == len(script(name).turns)
            for c in t.checks:
                assert c.needs and all(n.tap in schema.RUNNER_TAPS or n.tap in schema.TAPS for n in c.needs)
                if c.type == "probe":
                    assert callable(probes(name)[c.run.split(":")[1]])
            for turn in t.turns:
                for file in turn.files:
                    assert (LIB / "tasks" / name / "files" / file).is_file()
            for steps in script(name).turns:
                for step in steps:
                    for tool in step.tools:
                        assert tool.intent in {"file.list", "file.read", "file.write", "deliver"}


@pytest.mark.parametrize("name", [CSV, SINGLE, NONE, READ, LIST])
def test_original_turns_scripts_and_checks(name):
    old = BASE / "tasks" / name
    original = yaml.safe_load((old / "task.yaml").read_text())
    t = task(name)
    assert [define.substitute(turn.text, ROOTS).encode() for turn in t.turns] == [text.encode() for text in original["turns"]]
    assert [c.id for c in t.checks] == [c["id"] for c in original["checks"]]
    assert t.budget.model_dump(exclude_none=True) == original["budget"]
    assert sorted(file for turn in t.turns for file in turn.files) == sorted(p.name for p in (old / "seed/uploads").glob("*"))
    for src, dest in [("seed/uploads", "files"), ("hidden", "hidden")]:
        for p in (old / src).glob("*"):
            assert (LIB / "tasks" / name / dest / p.name).read_bytes() == p.read_bytes()
    old_script = yaml.safe_load((BASE / "scripted" / f"{name}.yaml").read_text())
    new = script(name)
    if new.summary:
        assert new.summary.model_dump() == old_script["summary"]
    for steps, before in zip(new.turns, old_script["turns"], strict=True):
        for step, previous in zip(steps, before, strict=True):
            assert step.text == previous.get("text", "")
            assert (step.fail.model_dump(include={"status", "times"}) if step.fail else None) == previous.get("raise")
            for intent, native in zip(step.tools, previous.get("tool_calls", []), strict=True):
                assert intent.intent == {"ls": "file.list", "write_file": "file.write", "read_file": "file.read", "present_files": "deliver"}[native["name"]]
                assert define.substitute(intent.args, ROOTS) == {("paths" if k == "filepaths" else k): v for k, v in native["args"].items() if k != "description"}


def test_original_interventions():
    def experiment(name):
        return define.load_experiment(LIB / "experiments" / f"{name}.yaml")

    smoke = experiment("smoke")
    assert smoke.change == {"kind": "setting", "lever": "tools.deferred"}
    assert [smoke.arms[k]["value"] for k in ("control", "treatment")] == [False, True]
    compaction = experiment("compaction-observation")
    original = yaml.safe_load((BASE / "experiments/compaction-observation.yaml").read_text())
    assert compaction.change["lever"] == "context.compaction.prompt"
    for arm in compaction.arms:
        assert compaction.arms[arm] == {"value": original["arms"][arm]["config"]["summarization"]["summary_prompt"]}
    assert [task(n).conditions[0].any for n in compaction.tasks] == [({"lever": "context.compaction.at_messages", "value": i},) for i in (5, 100)]
    assert script(SINGLE) == script(NONE) and task(SINGLE).turns == task(NONE).turns
    stability = experiment("system-prompt-stability")
    assert stability.change == {"kind": "source", "revision": "HEAD"} and stability.arms["treatment"] == {"patch": None}
    patch = stability.arms["control"]["patch"]
    # Two original hunks have a one-line offset in the pinned checkout.
    original_patch = (BASE / "experiments/patches/9171-revert.patch").read_bytes()
    exact = original_patch.replace(b"@@ -117,11 +117,7 @@", b"@@ -118,11 +118,7 @@").replace(b"@@ -129,6 +125,4 @@", b"@@ -130,6 +126,4 @@")
    assert (LIB / "experiments" / patch).read_bytes() == exact


class Capture:
    """Build actual wire views. Reject access to evidence outside a check's needs."""

    def __init__(self, name, *facts):
        self.task = task(name)
        self.hidden = LIB / "tasks" / name / "hidden"
        self.events = list(facts)
        self.files = {}
        self.wire = []

    def add(self, *messages, system="", turn=1, actor="main", outcome="answered", calls=(), text="", stamp=None):
        items = (Message("system", system), *messages) if system else messages
        served = {"text_sha256": digest(text), "calls": [{"id": c.id, "name": c.name} for c in calls]} if outcome == "answered" else None
        row = dict(seq=len(self.wire) + 1, actor=actor, turn=turn, outcome=outcome, status=200 if served else 429, served=served, claimed_call=stamp)
        self.wire.append(Wire(row, dialects.Request("openai.chat", "m", False, items)))

    def requests(self, *, actor="main"):
        assert "model.wire" in self.allowed
        return tuple(r for r in evidence.requests(SimpleNamespace(wire=self.wire, task=self.task, run=lambda n: f"r{n}")) if actor is None or r.actor == actor)

    def facts(self, tap, *, actor="main"):
        assert tap in self.allowed
        return tuple(f for f in self.events if f.tap == tap and (actor is None or f.actor == actor))

    def count(self, tap, *, actor="main"):
        return len(self.facts(tap, actor=actor))

    def file(self, path):
        assert "files" in self.allowed
        return self.files.get(path)

    def check(self, key):
        c = next(c for c in self.task.checks if c.id == key)
        self.params = c.params
        self.allowed = {n.tap for n in c.needs}
        return probes(self.task.id)[c.run.split(":")[1]](self)

    def passed(self, key):
        return self.check(key)["passed"]


def test_exact_totals_and_private_reference():
    root = BASE / "tasks" / CSV
    view = Capture(CSV)
    for case in [root / "reference", *(root / "positive").iterdir(), *(root / "negative").iterdir()]:
        path = case / "outputs/summary.json"
        view.files["deliver/summary.json"] = path.read_bytes() if path.exists() else None
        expected = case / "expect.json"
        fails = json.loads(expected.read_bytes())["fails"] if expected.exists() else []
        presented = () if "delivered" in fails else ("deliver/summary.json",)
        view.events = [fact("delivery", schema.DeliveryBody(presented=presented, produced=("deliver/summary.json",) if path.exists() else ()))]
        assert {c.id for c in view.task.checks if not view.passed(c.id)} == set(fails), case.name
        assert set(view.check("parses")["fields"]) == {"path", "exists", "valid_json", "root_type"}
        assert set(view.check("delivered")["fields"]) == {"expected_path", "delivered_paths", "produced_paths"}
    raw = (root / "reference/outputs/summary.json").read_bytes()
    for data in (raw + b" " * 65536, raw.replace(b"350", b"true"), b"\xff", b"[" * 65 + b"]" * 65):
        view.files["deliver/summary.json"] = data
        assert not view.passed("totals")


def fact(tap, body, **kwargs):
    return schema.Fact(k=1, tap=tap, body=body, turn=3, run="r3", **kwargs)


def msg(role, content, **kwargs):
    return schema.Message(role=role, sha256=digest(content), chars=len(content), **kwargs)


def thread(*messages, summary=None, known=True, handles=None):
    return fact("thread.final", schema.ThreadBody(messages=tuple(messages), summary_sha256=digest(summary) if summary is not None else None, summary_known=known, handles=handles))


def rewrite(**changes):
    t, s = task(SINGLE), script(SINGLE)
    removed = tuple(digest(text) for i in (0, 1) for text in (t.turns[i].text, s.turns[i][0].text))
    body = schema.RewriteBody(transform="summarization", version="2", removed=removed, kept=2, inserted_sha256=digest(s.summary.text))
    return fact("context.rewrite", body.model_copy(update=changes))


def test_sources_order_count_actor_and_kind():
    assert Capture(SINGLE, rewrite()).check("sources") == {
        "passed": True,
        "fields": {"compactions": 1, "turn": 3, "caller": "lead", "transform_kind": "summarization", "transform_version": "2", "compacted": 4, "kept": 2, "sources_in_order": True},
    }
    for wrong in (rewrite(kept=1), rewrite(removed=rewrite().body.removed[::-1]), rewrite(transform="drop"), rewrite().model_copy(update={"actor": "system:other"}), rewrite().model_copy(update={"turn": 2})):
        assert not Capture(SINGLE, wrong).passed("sources")
    for count in (0, 2):
        for check in task(SINGLE).checks:
            with pytest.raises(Missing):
                Capture(SINGLE, *[rewrite()] * count).check(check.id)


def test_committed_output_and_expected_summary():
    expected = script(SINGLE).summary.text
    assert Capture(SINGLE, rewrite(), thread(summary=expected)).passed("summary-committed")
    for output, state in [(expected, None), (expected, "other"), ("other", "other")]:
        assert not Capture(SINGLE, rewrite(inserted_sha256=digest(output)), thread(summary=state)).passed("summary-committed")
    with pytest.raises(Missing):
        Capture(SINGLE, rewrite(), thread(known=False)).check("summary-committed")


def test_current_survives_once_without_removed_sources():
    current = msg("user", task(SINGLE).turns[-1].text)
    assert Capture(SINGLE, rewrite(), thread(current)).passed("current-kept")
    for history in ([], [current, current], [current, msg("assistant", task(SINGLE).turns[0].text)]):
        assert not Capture(SINGLE, rewrite(), thread(*history)).passed("current-kept")


def test_summary_instruction_excludes_quoted_heading():
    heading = task(SINGLE).markers["active_user_requirements"]
    for n in (0, 1, 2):
        view = Capture(SINGLE, rewrite())
        prompt = (heading + "\n") * n + "<messages>\n" + task(SINGLE).turns[0].text
        view.add(Message("user", prompt), turn=3, actor=SUMMARY, text=script(SINGLE).summary.text)
        result = view.check("summary-request")
        assert result["passed"] and result["fields"] == {"summary_calls": 1, "summary_calls_in_other_runs": 0, "receipt_names_output": True, "summary_input_sha256": digest(prompt), "template_markers": {"active_user_requirements": n}}
        view.add(Message("user", "foreign"), turn=2, actor=SUMMARY)
        assert not view.passed("summary-request")
    view = Capture(SINGLE, rewrite())
    view.add(Message("user", "<messages>\n"), turn=3, actor=SUMMARY, text="wrong")
    assert not view.passed("summary-request")
    view = Capture(SINGLE, rewrite())
    view.add(Message("user", heading), turn=3, actor=SUMMARY)
    with pytest.raises(Missing):
        view.check("summary-request")


def test_zero_needs_known_thread_and_reconciled_count():
    assert Capture(NONE, thread()).check("no-compaction")["fields"] == {"compactions": 0, "state_holds_summary": False}
    assert not Capture(NONE, thread(summary="")).passed("no-compaction")
    with pytest.raises(Missing):
        Capture(NONE, thread(known=False)).check("no-compaction")
    for c in task(NONE).checks:
        assert any(n.tap == "context.rewrite" and n.level == "reconciled" for n in c.needs)
        with pytest.raises(Missing):
            Capture(NONE, rewrite(), thread()).check(c.id)


def test_history_retains_each_request_in_order():
    history = [msg("user", t.text) for t in task(NONE).turns]
    assert Capture(NONE, thread(*history)).passed("history-intact")
    for wrong in (history[1:], history[::-1], history + history[-1:]):
        assert not Capture(NONE, thread(*wrong)).passed("history-intact")


def test_abandoned_summary_attempt_and_pass():
    view = Capture(NONE)
    assert view.passed("no-summary-call")
    view.add(Message("user", "attempt"), actor=SUMMARY, outcome="failed")
    assert not view.passed("no-summary-call")
    assert not Capture(NONE, fact("context.pass", schema.PassBody(cached=True))).passed("no-summary-call")


def scenario(name=READ, *, status="success", ref="inputs/note.txt", call_id="call", order=True, retry=True, control=False):
    call = Call("call", "fixture", {})
    args = (schema.CallRef(id=call.id, name=call.name),)
    stamp = schema.Stamp(status=status) if status else None
    messages = [msg("assistant", "", calls=args), msg("tool", "Error: quoted data", name=call.name, call_id=call.id, stamp=stamp)]
    handles = (schema.Handle(handle="item", tool=call.name, ref=ref),) if name == LIST else ()
    view = Capture(name, thread(*messages, handles=handles))
    marks = view.task.markers
    user = Message("user", "turn")
    contracts = marks["tool_result_contract"] + "\n" + marks["durable_authority_contract"]
    view.add(user, system="old" if control else contracts, calls=[call])
    answer = (Message("assistant", "", calls=(call,)), Message("tool", marks["tool_result_envelope"], call_id=call_id))
    if not order:
        answer = answer[::-1]
    more = (Message("user", marks["artifact_handles"] + marks["durable_context_data"]),) if name == LIST else ()
    if retry:
        view.add(user, *answer, *more, system=contracts, outcome="failed")
    view.add(user, *answer, *more, system=contracts)
    return view


@pytest.mark.parametrize("name", [READ, LIST])
def test_only_stability_fails_in_control(name):
    for control in (True, False):
        view = scenario(name, control=control, retry=name == READ)
        results = {c.id: view.check(c.id) for c in task(name).checks}
        assert [k for k, v in results.items() if not v["passed"]] == (["system-stable"] if control else [])
        assert results["system-stable"]["fields"]["distinct_prompts"] == 1 + control
        assert results["tool-result-seen"]["fields"]["ok_results"] == 1
        assert results["tool-result-seen"]["fields"]["requests_with_result"] == ([2, 2] if name == READ else [2])
        for c in yaml.safe_load((BASE / "tasks" / name / "task.yaml").read_text())["checks"]:
            assert set(c.get("report_fields", [])) <= results[c["id"]]["fields"].keys()


def test_result_needs_stamp_and_ordered_call_ids():
    for status in ("success", "partial_success"):
        assert scenario(status=status).passed("tool-result-seen")
    for status in ("error", "unknown", None):
        assert not scenario(status=status).passed("tool-result-seen")
    assert not scenario(call_id="other").passed("tool-result-seen")
    assert not scenario(order=False).passed("tool-result-seen")
    view = scenario()
    view.events = [thread()]
    assert not view.passed("tool-result-seen")


def test_retry_observed_including_failed_attempt():
    view = scenario()
    assert view.check("retry-observed") == {"passed": True, "fields": {"attempts": [[1, 1], [2, 1], [2, 2]]}}
    assert not scenario(retry=False).passed("retry-observed")
    assert script(READ).turns[0][1].fail.status == 429


def test_no_durable_field_in_state_or_retry():
    view = scenario()
    assert view.passed("no-durable-field")
    view.add(Message("user", view.task.markers["artifact_handles"]))
    assert not view.passed("no-durable-field")
    view = scenario()
    view.events = [thread(handles=(schema.Handle(handle="x"),))]
    assert not view.passed("no-durable-field")
    view.events = [thread(handles=None)]
    with pytest.raises(Missing):
        view.check("no-durable-field")


def test_first_handle_after_listing_only():
    view = scenario(LIST)
    assert view.check("durable-first-appears") == {"passed": True, "fields": {"artifact_handles": [0, 1], "durable_context_data": [0, 1], "tool_artifacts": [["fixture", "inputs/note.txt"]]}}
    assert not scenario(LIST, ref="work/note.txt").passed("durable-first-appears")
    view.wire[0] = replace(view.wire[0], request=view.wire[-1].request)
    assert not view.passed("durable-first-appears")
    view = scenario(LIST)
    view.wire = view.wire[:1]
    assert not view.passed("durable-first-appears")


def test_prompt_requires_distinct_decisions_and_real_system_text():
    view = scenario()
    assert view.passed("system-stable")
    view.wire = view.wire[1:]
    assert not view.passed("system-stable")
    view = scenario()
    view.wire = [replace(w, request=replace(w.request, messages=(Message("user", w.request.system[0].text), *w.request.messages[1:]))) for w in view.wire]
    assert not view.passed("system-stable")
    view = scenario()
    w = view.wire[-1]
    view.wire[-1] = replace(w, request=replace(w.request, messages=(*w.request.messages, Message("system", "drift"))))
    assert not view.passed("system-stable")


def test_optional_contract_duplicated_only_on_retry():
    view = scenario()
    assert view.passed("no-duplicate-contract")
    w = view.wire[-1]
    view.wire[-1] = replace(w, request=replace(w.request, messages=(*w.request.messages, Message("system", view.task.markers["durable_authority_contract"]))))
    assert not view.passed("no-duplicate-contract")


@pytest.mark.parametrize("name", ANY[:2])
def test_visible_output_is_bound_to_served_call(name):
    data = (LIB / "tasks" / name / "files/records.txt").read_bytes()
    limits = define.load_experiment(LIB / "experiments/any-tool-output-limit.yaml").arms
    for arm in limits:
        view = Capture(name)
        view.files["inputs/records.txt"] = data
        call = Call("one", "fixture", {})
        view.add(Message("user", "read"), calls=[call])
        content = data.decode()[: limits[arm]["value"]]
        view.add(Message("assistant", "", calls=(call,)), Message("tool", content, call_id="one"))
        result = view.check("records-visible")
        complete = arm == "control" or name == "output-short"
        assert result["passed"] == complete and result["fields"]["middle"] == complete
        assert (result["fields"]["visible_records"] == result["fields"]["source_records"]) == complete
        view.wire.pop()
        view.add(Message("user", data.decode()), Message("tool", content, call_id="other"))
        with pytest.raises(Missing):
            view.check("records-visible")


@pytest.mark.parametrize("name", ANY[2:])
def test_compaction_prompt_exposure_and_neighbour(name):
    assert {a["lever"] for a in task(name).conditions[0].any} == {"context.compaction.at_messages", "context.compaction.at_tokens"}
    exp = define.load_experiment(LIB / "experiments/any-compaction-prompt.yaml")
    for arm, key in (("control", "copper"), ("treatment", "silver")):
        summary = script(name).summary.text
        view = Capture(name)
        history = [Message("user", task(name).turns[0].text)]
        for i in (1, 2):
            view.add(*history, turn=i)
            history += [Message("assistant", script(name).turns[i - 1][0].text), Message("user", task(name).turns[i].text)]
        if name == "compact-once":
            view.add(*history[:-1], system=exp.arms[arm]["value"], turn=3, actor=SUMMARY, text=summary)
            view.add(history[-1], system=summary, turn=3)
        else:
            view.add(*history, turn=3)
        result = view.check("summary-exposure")
        assert result["passed"] and result["fields"]["template_markers"][key] == int(name == "compact-once")
        view.wire.pop()
        view.add(history[-1], turn=3)
        assert not view.passed("summary-exposure")
        view.add(*history, turn=3, actor=SUMMARY, text=summary)
        with pytest.raises(Missing):
            view.check("summary-exposure")


def captured(name):
    """Opt in with paths to trusted, already captured trials. Never launch a host in pytest."""
    import os

    from candle.chp import archive, grade, report

    key = "CHP_" + name.upper().replace("-", "_") + "_ARCHIVE"
    if not os.environ.get(key):
        pytest.skip(f"set {key} to a trusted CHP archive to check parity")
    root = Path(os.environ[key])
    plan = archive.load_plan(root)
    expected = define.load_experiment(LIB / "experiments" / f"{name}.yaml")
    assert plan.experiment == expected
    assert plan.tasks == {name: task(name) for name in expected.tasks}
    for tid in plan.tasks:
        for relative in (f"tasks/{tid}/probe.py", f"scripts/{tid}.yaml"):
            assert (root / "staged" / relative).read_bytes() == (LIB / relative).read_bytes()
    rows = [grade.grade_trial(root, plan, slot) for slot in plan.schedule]
    assert all(r["triage"] == "behavior" for r in rows), [(r["task"], r["arm"], r.get("reason")) for r in rows]
    summary = report.compare(rows, plan, root)
    assert len(summary["included"]) == len(summary["cost_pairs"]) == len(plan.tasks)
    assert not summary["excluded"] and not summary["cost_excluded"]
    for slot, row in zip(plan.schedule, rows, strict=True):
        assert [r["id"] for r in row["checks"]] == [c.id for c in plan.tasks[row["task"]].checks]
        trial = archive.read_trial(root, slot, plan)
        assert row["metrics"]["total_tokens"] == sum(w.served["usage"]["total_tokens"] for w in trial.wire if w.served)
    return rows, summary


def test_captured_smoke():
    rows, summary = captured("smoke")
    assert summary["cost_pairs"][0]["delta"] == 0
    for row in rows:
        assert row["passed"] and not row["flags"]
        m = row["metrics"]
        assert (m["llm_calls"], m["lead_turns"], m["tool_calls"], m["tool_errors"]) == (4, 4, 3, 0)


def test_captured_compaction():
    rows, summary = captured("compaction-observation")
    assert summary["delta_pp"] == 0
    for row in rows:
        assert row["passed"] and not row["flags"]
        fields = {c["id"]: c["fields"] for c in row["checks"]}
        if row["task"] == SINGLE:
            assert (fields["sources"]["compactions"], fields["sources"]["turn"]) == (1, 3)
            assert fields["summary-request"]["summary_calls"] == 1
            assert fields["summary-request"]["template_markers"] == {"active_user_requirements": int(row["arm"] == "treatment")}
        else:
            assert fields["no-compaction"]["compactions"] == fields["no-summary-call"]["summary_calls"] == 0
            assert row["levels"]["context.rewrite"]["state"] == "none"


def test_captured_stability():
    rows, summary = captured("system-prompt-stability")
    assert summary["delta_pp"] == 100
    for row in rows:
        control = row["arm"] == "control"
        assert row["passed"] != control
        assert [c["id"] for c in row["checks"] if not c["passed"]] == (["system-stable"] if control else [])
        assert list(row["flags"]) == (["wrong_value"] if control else [])
        fields = {c["id"]: c["fields"] for c in row["checks"]}
        assert len(fields["system-stable"]["system_sha256"]) == (3 if row["task"] == READ else 2)
        assert fields["system-stable"]["distinct_prompts"] == 1 + control
