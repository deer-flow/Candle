"""Outcome precedence. Only a behavior or budget trial enters a pair."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from candle.chp.archive import Trial
from candle.chp.evidence import assess
from candle.chp.measure import TrialMetrics, governing
from candle.chp.records import Check, Need
from candle.chp.rules import Result, before

SCORED = ("behavior", "budget")
_FAILURE = {"delivered": "no_delivery", "file_exists": "missing_file", "json_file": "invalid_json", "probe": "wrong_value", "note_count": "missing_event"}


@dataclass(frozen=True)
class Verdict:
    triage: str
    reason: str
    flags: tuple[str, ...]


def needs(check: Check) -> tuple[Need, ...]:
    implicit = {"delivered": "delivery", "file_exists": "files", "json_file": "files", "note_count": "note"}
    tap = implicit.get(check.type)
    if tap and not any(n.tap == tap for n in check.needs):
        return (*check.needs, Need(tap=tap))
    return check.needs


def _failure(trial: Trial) -> str | None:
    # Buffered taps can be flushed in either order. Only an ordered later
    # action clears an earlier issue. Terminal causes stand on their own.
    latest = {(f.run, f.actor): f for f in trial.tap("issue") if f.body.where in ("model", "run")}
    for f in trial.facts:
        key = f.run, f.actor
        if f.tap == "model.answer" or (f.tap == "conversation" and f.body.message.role == "tool"):
            if key in latest and before(latest[key], f):
                del latest[key]
    terminal = [f.body.issue for f in trial.tap("run.end") if f.body.issue]
    terminal.extend(f.body.fallback for f in trial.tap("thread.final") if f.body.fallback)
    terminal.extend(f.body for f in latest.values())
    for issue in terminal:
        if issue.retry == "recovered":
            continue
        if issue.cause in ("provider", "transport", "empty", "infrastructure"):
            if issue.retry == "pending" and trial.record.outcome == "wall":
                return "retry_pending"
            return "provider_error" if issue.cause != "infrastructure" else "infrastructure"
    # A failed attempt followed by an answer on this track was recovered.
    last = {(w.row["turn"], w.row["actor"]): w.row["outcome"] for w in trial.wire}
    if any(value in ("failed", "dropped") for value in last.values()):
        return "provider_error"
    return None


def decide(t: Trial, results: Sequence[Result], metrics: TrialMetrics, checks: Sequence[dict[str, Any]] = ()) -> Verdict:
    record = t.record
    conflicts = {r.rule for r in results if "conflict" in r.fields.values()}
    for rule in ("seal", "stream"):
        if rule in conflicts:
            return Verdict("eval_error", f"{rule} conflict", (f"{rule}_conflict",))
    for spec in t.task.checks:
        for need in needs(spec):
            claim = assess(t, results, need)
            if claim.conflicts:
                return Verdict("eval_error", ", ".join(claim.conflicts), ("evidence_conflict",))

    ends = t.tap("run.end")
    stop = governing([*(f.body.stop for f in ends), *(turn.stop for turn in record.turns)])
    blocked = None
    refusals = {w.row.get("refusal") for w in t.wire if w.row["outcome"] == "refused"}
    capped = t.plan.source == "live" and t.task.budget.max_tokens is not None and refusals == {"max_tokens"}
    if record.refused is not None or refusals and not capped:
        blocked = "gate"
    elif record.leftover or t.live.finish and not t.live.finish.quiescent:
        blocked = "isolation"
    elif record.outcome == "fault" or record.problem and record.problem.code != "deadline":
        blocked = record.problem.code if record.problem else "host_fault"
    elif t.live.malformed or t.live.errors or record.outcome != "wall" and (record.killed or record.exit_code not in (0, None) or not t.live.finish):
        blocked = "host_fault"
    elif not ends or "runs" in conflicts:
        blocked = "missing_run_end" if not ends else "run_mismatch"
    elif "cuts" in conflicts:
        blocked = "isolation"
    elif any(f.body.status == "waiting" for f in ends):
        blocked = "waiting"
    elif stop and stop.kind == "infrastructure":
        blocked = stop.code
    elif not capped:
        blocked = _failure(t)
    if blocked:
        return Verdict("blocked", blocked, (blocked,))
    access = next((r for r in results if r.rule == "access"), None)
    if access and ("conflict" in access.fields.values() or t.plan.experiment.tools is not None and access.fields["tools"] == "unknown"):
        return Verdict("eval_error", access.detail or "unverified catalog or tool access", ("access",))
    if "script" in conflicts or any(f.body.cause == "script" for f in t.tap("issue")) or any(f.body.issue and f.body.issue.cause == "script" for f in ends):
        return Verdict("eval_error", "script fault or unplayed step", ("script_fault",))

    # The provider's own reason for the last answer of a turn. A host that hides it has not avoided the limit.
    final = {w.row["turn"]: w.served.get("finish") for w in t.wire if w.row["actor"] == "main" and w.served}
    short = "length" in final.values()
    flags = []
    error = None
    for spec, check in zip(t.task.checks, checks):
        if check.get("error"):
            error = f"{spec.id} raised {check['error']}"
            flags.append("check_error")
        elif not check["passed"]:
            flags.append(_FAILURE[spec.type])
            if spec.precondition:
                error = f"precondition {spec.id} failed"
                flags.append("precondition")
    if metrics.tool_errors or metrics.tool_error_types:
        flags.append("tool_errors")
    if not metrics.usage_complete:
        flags.append("usage_incomplete")
    if stop:
        flags.append(stop.code)
    flags.extend(reason for reason in ("length", "content_filter") if reason in final.values())
    wall = record.outcome == "wall"
    if wall:
        flags.append("timeout")
    cap = t.task.budget.max_tokens
    exceeded = cap is not None and metrics.total_tokens > cap
    if exceeded:
        flags.append("token_budget_exceeded")
    unique = tuple(dict.fromkeys(flags))
    if error:
        return Verdict("eval_error", error, unique)
    if wall or (stop and stop.kind == "limit") or exceeded or capped or short:
        return Verdict("budget", "wall" if wall else stop.code if stop and stop.kind == "limit" else "length" if short and not (exceeded or capped) else "tokens", unique)
    return Verdict("behavior", "", unique)
