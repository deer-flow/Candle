"""Offline contract tests plus the actual host-facing design command."""

import json
import shutil

import pytest
import yaml
from pydantic import ValidationError

from candle import cli
from candle.core.design import Design, Eligibility, Question, read_design, review_design
from candle.core.spec import SCRIPTS_DIR, TASKS_DIR, CheckSpec, load_experiment, load_task, resolve_experiment, task_grader_digest

SINGLE = "compaction-single"
COUNT = "count:compactions"
PROMPT = "summarization.summary_prompt"
TRIGGER = "summarization.trigger.value"
MARKER = "summary-request.template_markers.active_user_requirements"


def experiment(name):
    return load_experiment(resolve_experiment(name))


def threshold(a=5, b=100, *, keep_prompt=False):
    spec = experiment("compaction-observation")
    spec.tasks = [SINGLE]
    spec.declared_lever = "summarization" if keep_prompt else TRIGGER
    for arm, value in [("control", a), ("treatment", b)]:
        config = spec.arms[arm].config["summarization"]
        config["trigger"] = {"type": "messages", "value": value}
        if not keep_prompt:
            config.pop("summary_prompt")
    return spec


def check(spec, metric=COUNT, *, factor=None, task=None, intent="compare", **kw):
    tasks = [task] if task else spec.load_tasks()
    design = Design(version=1, factor=factor or spec.declared_lever, tasks={t.id: Question(metric=metric, intent=intent, **kw) for t in tasks})
    return review_design(spec, tasks, design)


def codes(review):
    return {item.code for item in review.findings}


def test_questions_do_not_follow_the_description_or_filename(tmp_path):
    spec = experiment("smoke")
    spec.description = "Does tool search improve autonomous MCP selection?"
    assert check(spec, "totals", intent="observe").status == "PASS"
    assert codes(check(spec, "model:choice")) == {"scripted_decision"}
    assert review_design(spec, spec.load_tasks(), None).status == "UNKNOWN"
    copy = tmp_path / "smoke.yaml"
    shutil.copyfile(resolve_experiment("smoke"), copy)
    assert read_design(copy, None) is None
    copy.with_suffix(".design.yaml").write_text("version: 1\nfactor: whole\ntasks:\n  deliver-csv-summary: {intent: observe, metric: totals}\n")
    assert read_design(copy, None).factor == "whole"


def test_a_task_model_replaces_the_experiment_model():
    spec = threshold()
    spec.model = {"name": "other", "use": "other:Live"}
    assert "scripted_decision" in codes(check(spec, "model:summary"))
    task = spec.load_tasks()[0]
    del task.config["models"]
    assert "unverified_model_metric" in codes(check(spec, "model:summary", task=task))
    assert "unreachable_gate" not in codes(check(spec, "model:summary", task=task))


def test_real_negative_control_and_check_fields():
    path = resolve_experiment("compaction-observation")
    spec = load_experiment(path)
    report = review_design(spec, spec.load_tasks(), read_design(path, None))
    assert report.status == "PASS"
    assert {(x.code, x.task, x.arm) for x in report.findings} == {("zero_only", "compaction-none", arm) for arm in spec.arms}
    spec.tasks = [SINGLE]
    assert check(spec, MARKER).status == "PASS"
    assert codes(check(spec, "summary-request.missing")) == {"metric_absent"}
    assert codes(check(spec, "sources.compactions")) == {"fixed_outcome"}


@pytest.mark.parametrize(("a", "b"), [(5, 100), (6, 7), (5, 6)])
def test_inclusion_proves_the_contrast_impossible_even_when_both_thresholds_fit(a, b):
    result = check(threshold(a, b))
    assert result.status == "FAIL" and "fixed_outcome" in codes(result)
    impossible = [x for x in result.findings if x.code == "unreachable_gate"]
    assert [x.arm for x in impossible] == (["treatment"] if b > 6 else [])
    if impossible:
        assert "at most 6" in impossible[0].message and str(b) in impossible[0].message


def test_admission_dependency_is_only_a_warning_when_not_proven():
    result = check(threshold(5, 6), MARKER)
    assert result.status == "UNKNOWN" and codes(result) == {"selection_dependency"}


@pytest.mark.parametrize("value, expected", [(2, "UNKNOWN"), (3, "UNKNOWN"), (4, "UNKNOWN"), (5, "PASS"), (6, "PASS"), (7, "FAIL"), (8, "FAIL")])
def test_common_threshold_can_leave_room_for_repeated_compaction(value, expected):
    spec = threshold(value, value, keep_prompt=True)
    spec.declared_lever = PROMPT
    review = check(spec, MARKER)
    assert review.status == expected
    if expected == "UNKNOWN":
        assert {(f.code, f.arm) for f in review.findings} == {("early_trigger", arm) for arm in spec.arms}
    elif expected == "FAIL":
        assert codes(review) == {"unreachable_gate"}


def test_a_reachable_trigger_does_not_certify_a_zero_control():
    spec = experiment("compaction-observation")
    spec.tasks = ["compaction-none"]
    for arm in spec.arms.values():
        arm.config["summarization"]["trigger"] = {"type": "messages", "value": 5}
    review = check(spec, "no-compaction.compactions", intent="observe")
    assert review.status == "UNKNOWN" and codes(review) == {"verify_count"}


def test_arbitrary_threshold_change_is_not_automatically_a_bad_variable():
    spec = threshold(keep_prompt=True)
    original = check(spec, MARKER, factor=PROMPT)
    assert codes(original) == {"factor_mismatch", "unreachable_gate"}
    assert codes(check(spec, MARKER, factor="whole")) == {"unreachable_gate"}
    spec.declared_lever = PROMPT
    assert codes(check(spec, MARKER)) == {"invalid_lever"}
    spec.declared_lever = "summarization"
    for arm, value in [("control", 4000), ("treatment", 8000)]:
        patch = spec.arms[arm].config["summarization"]
        patch.pop("trigger")
        patch["trim_tokens_to_summarize"] = value
    assert codes(check(spec, MARKER, factor=PROMPT)) == {"factor_mismatch"}
    assert check(spec, MARKER, factor="whole").status == "PASS"


def test_no_change_and_task_overrides():
    assert codes(check(threshold(5, 5))) == {"invalid_lever"}
    spec = threshold(5, 6)
    # Only one arm re-states the task's existing value.
    spec.arms["treatment"].config.clear()
    del spec.arms["control"].config["summarization"]["trigger"]["type"]
    assert "no_effective_change" in codes(check(spec, MARKER, factor="whole"))
    spec = threshold(keep_prompt=True)
    spec.arms["control"].config["summarization"].pop("trigger")
    spec.arms["treatment"].config["summarization"]["trigger"]["value"] = 5
    assert check(spec, MARKER, factor=PROMPT).status == "PASS"


def test_zero_admitting_grader_and_eligibility_drift(tmp_path):
    spec = threshold()
    root = tmp_path / SINGLE
    shutil.copytree(TASKS_DIR / SINGLE, root)
    task = load_task(root)
    task.checks = [CheckSpec(id="count", kind="python", fn="probe:count", requires=["context_compaction.v1"], report_fields=["value"])]
    (root / "probe.py").write_text("def count(ctx):\n    records = ctx.evidence.get('context_compaction.v1').require()\n    return {'passed': len(records) == 1, 'fields': {'value': len(records)}}\n")
    stale = check(spec, task=task)
    assert stale.status == "UNKNOWN" and codes(stale) == {"grader_changed"}
    eligibility = root / "eligibility.yaml"
    eligibility.unlink()
    assert codes(check(spec, task=task)) == {"unknown_eligibility"}
    rule = Eligibility(grader_sha256=task_grader_digest(task), compactions="any", count_field="count.value", message_model="plain-chat-v1")
    eligibility.write_text(rule.model_dump_json())
    assert check(spec, task=task).status == "PASS"
    assert "both_zero" in codes(check(threshold(7, 100), task=task))
    assert "both_zero" in codes(check(threshold(7, 100), "count.value", task=task))
    assert check(threshold(7, 100), intent="observe", task=task).status == "PASS"


@pytest.mark.parametrize("extra", ["tools", "context", "alternate_trigger", "retry", "uploads"])
def test_reject_no_case_outside_the_plain_message_model(tmp_path, extra):
    spec = threshold()
    task = spec.load_tasks()[0]
    if extra in ("tools", "retry"):
        script = yaml.safe_load((SCRIPTS_DIR / f"{SINGLE}.yaml").read_text())
        step = script["turns"][0][0]
        step.update({"tool_calls": [{"name": "ls"}]} if extra == "tools" else {"raise": {"status": 429, "times": 1}})
        (tmp_path / "scripted").mkdir()
        (tmp_path / "scripted" / f"{SINGLE}.yaml").write_text(yaml.safe_dump(script))
        spec._directory = tmp_path
    elif extra == "context":
        task.context = {"extra": True}
    elif extra == "uploads":
        root = tmp_path / SINGLE
        shutil.copytree(task.root, root)
        (root / "seed/uploads").mkdir(parents=True, exist_ok=True)
        (root / "seed/uploads/file.txt").write_text("hello")
        task = load_task(root)
    else:
        spec.declared_lever = "summarization.trigger"
        spec.arms["treatment"].config["summarization"]["trigger"] = [{"type": "messages", "value": 100}, {"type": "tokens", "value": 10}]
    review = check(spec, MARKER, factor="whole", task=task)
    assert review.status == "UNKNOWN" and "no_message_bound" in codes(review)
    assert "unreachable_gate" not in codes(review)


def test_require_an_event_only_when_the_author_asks_for_it():
    spec = experiment("smoke")
    event = "middleware:skill_activation"
    assert codes(check(spec, "totals", events=[event])) == {"event_unchecked"}
    task = spec.load_tasks()[0]
    task.checks.append(CheckSpec(id="activation", kind="event", type=event))
    assert check(spec, "totals", task=task, events=[event]).status == "PASS"


def test_preconditions_are_not_boolean_endpoints_but_can_report_variable_fields():
    spec = experiment("smoke")
    task = spec.load_tasks()[0]
    task.checks.append(CheckSpec(id="scenario", kind="event", type="run.delivery", report_fields=["count"]))
    assert codes(check(spec, "totals", task=task, conditions=["scenario"])) == {"scored_condition"}
    task.checks[-1].precondition = True
    assert check(spec, "totals", task=task, conditions=["scenario"]).status == "PASS"
    assert codes(check(spec, "scenario", task=task)) == {"fixed_outcome"}
    assert check(spec, "scenario.count", task=task).status == "PASS"
    assert codes(check(spec, "missing")) == {"metric_absent"}
    assert codes(check(spec, "totals", conditions=["missing"])) == {"missing_condition"}


def test_reject_invalid_contracts(tmp_path):
    path = tmp_path / "design.yaml"
    path.write_text("version: 1\nversion: 1\n")
    with pytest.raises(ValueError, match="duplicate"):
        read_design(tmp_path, None)
    for count in [False, -1, "1"]:
        with pytest.raises(ValidationError):
            Eligibility(grader_sha256="0" * 64, compactions=count)
    with pytest.raises(ValidationError):
        Question(intent="compare", metric="totals", typo=True)
    spec = experiment("smoke")
    with pytest.raises(ValueError, match="selection"):
        review_design(spec, spec.load_tasks(), Design(version=1, factor="whole", tasks={"other": Question(intent="observe", metric="totals")}))


@pytest.mark.deerflow
def test_real_cli_machine_output_and_exit_codes(tmp_path, capsys):
    for name in ["smoke", "compaction-observation", "system-prompt-stability"]:
        assert cli.main(["check-design", name, "--offline-observers", "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "PASS"
    case = tmp_path / "case.yaml"
    case.write_text(yaml.safe_dump(threshold().model_dump(mode="json")))
    args = ["check-design", str(case), "--offline-observers", "--json"]
    assert cli.main(args) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "UNKNOWN"
    design = tmp_path / "case.design.yaml"
    design.write_text(yaml.safe_dump({"version": 1, "factor": TRIGGER, "tasks": {SINGLE: {"intent": "compare", "metric": COUNT}}}))
    assert cli.main(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert {item["code"] for item in report["findings"]} == {"fixed_outcome", "unreachable_gate"}
    assert "ACTIVE USER REQUIREMENTS" not in str(report)
    design.write_text("unexpected: private-untrusted-text\n")
    assert cli.main(args) == 2
    out, err = capsys.readouterr()
    assert not out and "private-untrusted-text" not in err


@pytest.mark.deerflow
@pytest.mark.parametrize("required", [False, True])
def test_required_and_optional_missing_evidence_are_distinct(tmp_path, capsys, required):
    spec = experiment("smoke").model_dump(mode="json")
    spec["evidence"] = {"required" if required else "optional": ["missing.v1"]}
    case = tmp_path / "new.yaml"
    case.write_text(yaml.safe_dump(spec))
    design = resolve_experiment("smoke").parent / "designs/smoke.yaml"
    assert cli.main(["check-design", str(case), "--design", str(design), "--json"]) == int(required)
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == ("FAIL" if required else "PASS")
    assert [f["code"] for f in report["findings"]] == ["missing_evidence" if required else "optional_unavailable"]


def test_declared_calibration_catches_a_single_token_of_drift(tmp_path):
    spec = experiment("smoke")
    directory = tmp_path / spec.tasks[0]
    shutil.copytree(TASKS_DIR / spec.tasks[0], directory)
    task = load_task(directory)
    binding = {"context_window": "window", "max_tokens": "reserve"}
    model = {**spec.model, "context_window": 8587, "max_tokens": 1024}
    task.config["models"] = [model]
    saved = task.hidden_dir / "calibration.json"
    saved.parent.mkdir(exist_ok=True)
    saved.write_text(json.dumps({"window": 8587, "reserve": 1024}))
    assert check(spec, "totals", task=task, match_calibration=binding).status == "PASS"
    model["context_window"] += 1
    drift = check(spec, "totals", task=task, match_calibration=binding)
    assert drift.status == "FAIL"
    assert {(item.code, item.arm) for item in drift.findings} == {("calibration_mismatch", arm) for arm in spec.arms}
    assert check(spec, "totals", task=task).status == "PASS"  # No implicit policy for other task types.
    task.type = "request_budget"
    assert codes(check(spec, "totals", task=task)) == {"unbound_calibration"}
    model["context_window"] = "$WINDOW"
    assert codes(check(spec, "totals", task=task, match_calibration=binding)) == {"unresolved_setting"}
    task.config["models"] = [model, spec.model]
    assert codes(check(spec, "totals", task=task, match_calibration=binding)) == {"ambiguous_model"}
    for text in ['{"window":true,"reserve":1024}', '{"window":8587,"window":0,"reserve":1024}', "not-json"]:
        saved.write_text(text)
        assert codes(check(spec, "totals", task=task, match_calibration=binding)) == {"calibration_unavailable"}
