"""Optional checks on a declared question, before staging materials or starting a Gateway.

The question belongs to the experiment. Only a matching task grader can
supply a reviewed admission rule. Neither file changes a plan or a grade.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, computed_field

from . import config, plan
from .evidence import EvidenceResolutionError, canonical_sha256
from .evidence.compaction import EVIDENCE
from .interventions.base import check_lever
from .interventions.config.rules import arm_differences
from .spec import EXPERIMENTS_DIR, ArmSpec, ExperimentSpec, PlanRefused, TaskSpec, script_path, task_grader_digest


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Question(_Contract):
    intent: Literal["compare", "observe"]
    metric: str = Field(pattern=r"^([a-z0-9][a-z0-9_-]*(\.[a-z][a-z0-9_]*)*|count:compactions|model:(choice|answer|summary|provider))$")
    conditions: list[Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")]] = Field(default_factory=list)
    events: list[Annotated[str, Field(min_length=1)]] = Field(default_factory=list)
    # Numeric settings that must agree with a task's independently saved calibration.
    match_calibration: dict[Literal["context_window", "max_tokens"], Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]] = Field(default_factory=dict)


class Design(_Contract):
    version: int = Field(ge=1, le=1)
    # A precise effective setting path, or an explicit comparison of the entire change.
    factor: str = Field(pattern=r"^[a-zA-Z0-9_-]+(\.[a-zA-Z0-9_-]+)*$")
    tasks: dict[str, Question] = Field(min_length=1)


class Eligibility(_Contract):
    grader_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    compactions: Annotated[int, Field(ge=0)] | Literal["any"]
    count_field: str | None = None
    message_model: Literal["plain-chat-v1"] | None = None


Severity = Literal["FAIL", "UNKNOWN", "INFO"]


class Finding(BaseModel):
    status: Severity
    code: str
    message: str
    task: str | None = None
    arm: str | None = None


class Review(BaseModel):
    version: Literal[1] = 1
    experiment: str
    design_sha256: str | None = None
    findings: list[Finding] = Field(default_factory=list)
    graders: dict[str, str] = Field(default_factory=dict)

    def add(self, status: Severity, code: str, message: str, task: TaskSpec | None = None, arm: str | None = None) -> None:
        self.findings.append(Finding(status=status, code=code, message=message, task=task.id if task else None, arm=arm))

    @computed_field
    @property
    def status(self) -> str:
        levels = {item.status for item in self.findings}
        return "FAIL" if "FAIL" in levels else "UNKNOWN" if "UNKNOWN" in levels else "PASS"


class _UniqueKeys(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("duplicate key in design or eligibility file")
        return result


def _document(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular design, eligibility or script file")
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeys)
    except yaml.YAMLError as exc:
        raise ValueError("invalid design, eligibility or script YAML") from exc
    if not isinstance(data, dict):
        raise ValueError("a design, eligibility or script file must hold a mapping")
    return data


def read_design(experiment: Path, override: Path | None) -> Design | None:
    """Never inherit a bundled question from an unrelated definition with the same name."""
    if override is None:
        if experiment.is_dir():
            override = experiment / "design.yaml"
        elif experiment.absolute().parent == EXPERIMENTS_DIR:
            override = EXPERIMENTS_DIR / "designs" / experiment.name
        else:
            override = experiment.with_suffix(".design.yaml")
        if not override.exists():
            return None
    return Design.model_validate(_document(override))


def _effective(spec: ExperimentSpec, task: TaskSpec) -> dict[str, ArmSpec]:
    return {arm: ArmSpec(config=config.merged_settings(spec, task, patch, Path("home")), context=config.trial_context(task, patch)) for arm, patch in spec.arms.items()}


def _plain_bound(spec: ExperimentSpec, task: TaskSpec, settings: ArmSpec, script: dict) -> int | None:
    """One initial system message at most. Before reply t, 1 + t users + (t-1) replies.

    An explicit model assumption excludes extra messages, replays and forced
    compaction. Never extend it to tool loops, source patches or other triggers.
    """
    if spec.intervention or spec.controls.skills or settings.context or task.seed_uploads() or task.material_uploads():
        return None
    if any(set(patch) - {"models", "summarization"} for patch in (task.config, *(arm.config for arm in spec.arms.values()))):
        return None
    if any(not isinstance(turn, str) or turn.lstrip().startswith("/") for turn in task.turns):
        return None
    turns = script.get("turns", [])
    if not isinstance(turns, list) or len(turns) != len(task.turns):
        return None
    if not all(isinstance(steps, list) and len(steps) == 1 and isinstance(steps[0], dict) and set(steps[0]) == {"text"} for steps in turns):
        return None
    return len(turns) * 2


def _compactions(review: Review, spec: ExperimentSpec, task: TaskSpec, question: Question, arms: dict[str, ArmSpec], script: dict, changes: list[str]) -> None:
    assert task.root is not None
    path = task.root / "eligibility.yaml"
    if not path.exists():
        review.add("UNKNOWN", "unknown_eligibility", "Declare how this grader treats confirmed compaction counts.", task)
        return
    rule = Eligibility.model_validate(_document(path))
    if rule.grader_sha256 != review.graders[task.id]:
        review.add("UNKNOWN", "grader_changed", "Review eligibility against the current grader digest.", task)
        return
    count = rule.compactions
    if rule.count_field and not any(f"{check.id}.{field}" == rule.count_field for check in task.checks for field in check.report_fields):
        raise ValueError("eligibility count_field must name an existing report field")
    comparing = question.intent == "compare" and question.metric in {"count:compactions", rule.count_field}
    if comparing and count != "any":
        review.add("FAIL", "fixed_outcome", f"Every eligible pair has the same count ({count}) in both arms. Score all confirmed counts, including zero.", task)
    zeros = 0
    for arm, settings in arms.items():
        bound = _plain_bound(spec, task, settings, script) if rule.message_model else None
        summary = settings.config.get("summarization")
        trigger = summary.get("trigger") if isinstance(summary, dict) else None
        if bound is None or not isinstance(trigger, dict) or summary.get("enabled") is not True or trigger.get("type") != "messages" or type(trigger.get("value")) is not int or trigger["value"] < 1:
            review.add("UNKNOWN", "no_message_bound", "No applicable first-compaction bound. Check this arm in a pilot.", task, arm)
            continue
        threshold = trigger["value"]
        if threshold > bound:
            zeros += 1
            impossible = count not in (0, "any")
            review.add(
                "FAIL" if impossible else "INFO",
                "unreachable_gate" if impossible else "zero_only",
                f"plain-chat-v1 allows at most {bound} messages before the first compaction. Threshold {threshold} cannot fire. The admission rule for the count is {count}.",
                task,
                arm,
            )
        elif count == 1 and threshold <= bound - 2:
            # The first event can be early. We do not model message retention or a second event.
            review.add("UNKNOWN", "early_trigger", "The threshold fits before the last turn. Repeated compaction could exclude this trial. Check for exactly one event in a pilot.", task, arm)
        elif count not in (1, "any"):
            review.add("UNKNOWN", "verify_count", f"The first-event bound cannot establish the required count of {count}. Check the count in a pilot.", task, arm)
    if comparing and count == "any" and zeros == 2:
        review.add("FAIL", "both_zero", "Neither arm can trigger. The count difference is fixed at zero.", task)
    admission_settings = {"summarization.trigger", "summarization.keep", "summarization.enabled"}
    if count != "any" and any(".".join(key.split(".")[:2]) in admission_settings for key in changes):
        if not any(item.status == "FAIL" and item.task == task.id for item in review.findings):
            review.add("UNKNOWN", "selection_dependency", "The intervention can change admission. Check exclusions and counts on both arms.", task)


def _calibration(review: Review, task: TaskSpec, question: Question, arms: dict[str, ArmSpec]) -> None:
    from .checks import parse_strict_json

    path = task.hidden_dir / "calibration.json"
    try:
        saved = parse_strict_json(path.read_text(encoding="utf-8")) if path.is_file() and not path.is_symlink() else None
    except (ValueError, OSError):
        saved = None
    if not isinstance(saved, dict) or any(type(saved.get(key)) is not int for key in question.match_calibration.values()):
        review.add("UNKNOWN", "calibration_unavailable", "Check the declared integer fields in hidden/calibration.json.", task)
        return
    for arm, settings in arms.items():
        models = settings.config.get("models")
        if not isinstance(models, list) or len(models) != 1 or not isinstance(models[0], dict):
            review.add("UNKNOWN", "ambiguous_model", "A calibration needs one identifiable model per arm.", task, arm)
            continue
        for setting, field in question.match_calibration.items():
            value = models[0].get(setting)
            if type(value) is not int:
                review.add("UNKNOWN", "unresolved_setting", f"Supply an explicit integer for the calibrated model setting {setting}.", task, arm)
            elif value != saved[field]:
                review.add("FAIL", "calibration_mismatch", f"The merged model setting {setting} differs from hidden/calibration.json. Restore the setting or recalibrate.", task, arm)


def _question(review: Review, spec: ExperimentSpec, task: TaskSpec, question: Question, arms: dict[str, ArmSpec], changes: list[str]) -> None:
    if question.match_calibration:
        _calibration(review, task, question, arms)
    elif task.type == "request_budget" and (task.hidden_dir / "calibration.json").is_file():
        review.add("UNKNOWN", "unbound_calibration", "Declare which model settings must match the saved calibration.", task)
    checks = {check.id: check for check in task.checks}
    for name in question.conditions:
        if name not in checks:
            review.add("FAIL", "missing_condition", "A declared admission check is absent from the task.", task)
        elif not checks[name].precondition:
            review.add("UNKNOWN", "scored_condition", f"{name} is graded as behavior. Verify separate acceptance or mark a genuine scenario gate as precondition.", task)
    for index, event in enumerate(question.events, 1):
        if not any(check.kind == "event" and check.params.get("type") == event for check in task.checks):
            review.add("UNKNOWN", "event_unchecked", f"No event check requires declared event #{index}. Inspect the probe, journal or external acceptance policy.", task)

    metric = question.metric
    scripted = all(settings.config.get("models") for settings in arms.values()) and config.model_info(spec, [task])[1] == "scripted"
    if metric.startswith("model:"):
        if scripted:
            review.add("FAIL", "scripted_decision", "A scripted model fixes its responses and tool choices. It cannot measure a live decision, summary quality or provider behavior.", task)
        else:
            review.add("UNKNOWN", "unverified_model_metric", "Review the live model, outcome rubric and evidence.", task)
    elif metric != "count:compactions":
        name, _, field = metric.partition(".")
        check = checks.get(name)
        if check is None or (field and field not in check.report_fields):
            review.add("FAIL", "metric_absent", "The selected check or report field is absent from this task.", task)
        elif check.precondition and not field and question.intent == "compare":
            review.add("FAIL", "fixed_outcome", "Only passes of the selected precondition can enter a pair. Use a separate behavioral check.", task)

    counted = any(EVIDENCE in check.requires for check in task.checks)
    if metric == "count:compactions" and not counted:
        review.add("UNKNOWN", "count_not_required", "Require complete compaction evidence in the grader before using counts from eligible pairs.", task)
    if counted:
        script = _document(script_path(task, spec.scripts_dir)) if scripted else {}
        _compactions(review, spec, task, question, arms, script, changes)


def review_design(spec: ExperimentSpec, tasks: list[TaskSpec], design: Design | None, *, check_plan: bool = False) -> Review:
    """Check selected inputs and optionally the process-free Plan rules in a prepared host."""
    review = Review(experiment=spec.name, graders={task.id: task_grader_digest(task) for task in tasks})
    if design is not None:
        review.design_sha256 = canonical_sha256(design.model_dump(mode="json"))
        if set(design.tasks) != set(review.graders):
            raise ValueError("design tasks must match the experiment selection exactly")
    try:
        check_lever(spec)
    except PlanRefused:
        review.add("FAIL", "invalid_lever", "Plan rejects the intervention. Check that the declared lever changes and no other scope changes.")
        return review
    if check_plan:
        _plan_checks(review, spec, tasks)
    if design is None:
        review.add("UNKNOWN", "undeclared", "Supply a design file. The description is not a structured question.")
        return review
    for task in tasks:
        arms = _effective(spec, task)
        changes = arm_differences(arms)
        if spec.intervention is None and not changes:
            review.add("FAIL", "no_effective_change", "Both arms have identical settings after task overrides.", task)
        if design.factor != "whole" and (spec.intervention is not None or changes != [design.factor]):
            review.add("FAIL", "factor_mismatch", f"Expected one named setting. Found {len(changes)} effective setting differences. Isolate the factor or explicitly compare the whole change.", task)
        _question(review, spec, task, design.tasks[task.id], arms, changes)
    return review


def _plan_checks(review: Review, spec: ExperimentSpec, tasks: list[TaskSpec]) -> None:
    """Reuse process-free Plan checks. Never load a task probe or prepare a source or Skill tree."""
    plan.check_experiment(spec, tasks)
    plan.check_scripts(spec, tasks, spec.scripts_dir)
    try:
        evidence = plan.plan_evidence(spec, tasks)
    except EvidenceResolutionError as exc:
        for problem in exc.problems:
            review.add("FAIL", "missing_evidence", f"Required evidence unavailable ({problem.code}). Check providers and --offline-observers.")
    else:
        for entry in evidence.entries:
            if entry.status == "unavailable":
                review.add("INFO", "optional_unavailable", "Optional evidence is unavailable. Do not interpret it as zero.")
