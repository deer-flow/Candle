"""Run charges and independent lower bounds, kept separate until each run is reconciled."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from candle.chp.archive import Trial, Wire
from candle.chp.dialects import cached
from candle.chp.schema import Fact, Message, RunEndBody, Shape, Stop, Usage


class TrialMetrics(Shape):
    llm_calls: int
    lead_turns: int
    tool_calls: int
    tool_errors: int | None
    tool_error_types: dict[str, int]
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cache_read_tokens: int | None
    lead_input_tokens: int
    llm_latency_ms: int
    wall_seconds: float
    stop_reason: str | None
    lead_agent_tokens: int
    subagent_tokens: int
    middleware_tokens: int
    usage_complete: bool


def governing(stops: Iterable[Stop | None]) -> Stop | None:
    found = [s for s in stops if s is not None]
    for kind in ("infrastructure", "limit"):
        for stop in found:
            if stop.kind == kind:
                return stop
    return found[-1] if found else None


def _unique(messages: list[Message], key: str):
    index = {}
    for m in messages:
        if value := getattr(m, key):
            index[value] = None if value in index else m
    return index


def _errors(facts: Sequence[Fact]) -> tuple[int | None, dict[str, int]]:
    journal = [f.body.message for f in facts if f.tap == "conversation" and f.body.message.role == "tool"]
    state = next(([m for m in f.body.messages if m.role == "tool"] for f in reversed(facts) if f.tap == "thread.final" and f.actor == "main"), [])
    by_id, by_call = _unique(state, "id"), _unique(state, "call_id")
    calls = _unique(journal, "call_id")
    known = True
    errors = Counter()
    for m in journal:
        final = by_id.get(m.id)
        if final is None and calls.get(m.call_id):
            candidate = by_call.get(m.call_id)
            if candidate and not (m.id and candidate.id):
                final = candidate
        stamp = (final and final.stamp) or m.stamp
        status = stamp.status if stamp else "error" if m.failed or (final and final.failed) else "unknown"
        if status == "error":
            errors[(stamp.error_type.strip() if stamp and stamp.error_type else "") or "unknown"] += 1
        elif status == "unknown":
            known = False
    return sum(errors.values()) if known else None, dict(sorted(errors.items()))


def _amounts(usage: Usage | None) -> dict[str, int | None]:
    usage = usage or Usage()
    total = usage.total
    if not total and (usage.input or usage.output or (usage.input == usage.output == 0)):
        total = (usage.input or 0) + (usage.output or 0)
    return {"input": usage.input, "output": usage.output, "total": total, "cache_read": usage.cache_read}


def _add(counts, actor: str, usage: Usage | None):
    amounts = _amounts(usage)
    counts.update({k: v for k, v in amounts.items() if v is not None})
    counts["calls"] += 1
    counts[actor.split(":")[0]] += amounts["total"] or 0


@dataclass
class Charges:
    totals: Counter[str]
    complete: bool
    conflicts: set[str]
    unknown: set[str]


def charges(facts: Sequence[Fact], wire: Sequence[Wire] | None, runs: dict[int, str | None]) -> Charges:
    answers, served = defaultdict(Counter), defaultdict(Counter)
    missing = defaultdict(set)
    # Run, actor and field -> what the host said of each answer, and what the endpoint served. A child's name differs on the two sides.
    parts = defaultdict(lambda: ([], []))
    exact = wire is not None  # an endpoint that answered nothing is a witness too

    def who(actor):
        return "sub" if actor.startswith("sub") else actor

    ends: dict[Any, RunEndBody] = {}
    complete = True
    for f in facts:
        if f.tap == "model.answer":
            _add(answers[f.run], f.actor, f.body.usage)
            amounts = _amounts(f.body.usage)
            for field in ("input", "output", "cache_read"):
                parts[f.run, who(f.actor), field][0].append(amounts.get(field))
        if f.tap == "run.end":
            if f.run in ends or f.run is None:
                complete = False
            ends.setdefault(f.run, f.body)
    for entry in wire or ():
        if entry.row.get("unsettled"):
            complete = False  # the provider was asked and may have charged; no answer says how much
        if entry.served:
            run = runs.get(entry.row["turn"])
            actor, name = entry.row["actor"].split(":")[0], who(entry.row["actor"])
            usage = entry.served["usage"] or {}
            served[run]["calls"] += 1
            for field in ("input", "output", "total"):
                value = usage.get(f"{field}_tokens")
                if value is None:
                    missing[run].add(field)
                    if field == "total":
                        missing[run].add(actor)
                    complete = False
                else:
                    served[run][field] += value
                    if field == "total":
                        served[run][actor] += value
                if field != "total":
                    parts[run, name, field][1].append(value)
            hits = cached(entry.served["usage"])
            parts[run, name, "cache_read"][1].append(hits)
            if hits is None:
                missing[run].add("cache_read")
            else:
                served[run]["cache_read"] += hits
    totals = Counter()
    conflicts, unknown = set(), set()
    turns = set(runs.values()) - {None}
    for (run, _, field), (told, sent) in parts.items():
        # The same answers, so the same amounts, one by one. A shift between two of them leaves every sum alone.
        if exact and run in turns and len(told) == len(sent):
            if field == "cache_read":
                sent = [hits or 0 for hits in sent]  # a hit the provider did not report is invented
            if any(None not in (a, b) and a != b for a, b in zip(told, sent)):
                conflicts.add(field)
    for run in dict.fromkeys([*runs.values(), *ends, *answers, *served]):
        end = ends.get(run)
        usage = end and end.usage
        if not end or end.unmetered or usage is None or (usage.total is None and (usage.input is None or usage.output is None)):
            complete = False
        actual = _amounts(usage) | {"calls": end and end.calls} | ((end and end.by_actor) or {})
        unknown.update(missing[run])
        for name in ("input", "output", "total", "calls", "main", "sub", "system", "cache_read"):
            floor = max(answers[run][name], served[run][name])
            reported = actual.get(name)
            if name == "total" and usage and usage.total is not None and usage.total < floor:
                conflicts.add(name)
            if reported is None:
                unknown.add(name)
                if floor and name != "cache_read":
                    complete = False
            elif reported < floor:
                conflicts.add(name)
            # The endpoint is the only source of answers, so what it served in the turn is also the most a run can have cost.
            if exact and run in turns and name != "calls" and reported is not None and reported > served[run][name] and (name not in missing[run] or name == "cache_read"):
                conflicts.add(name)
            totals[name] += max(reported or 0, floor)
    return Charges(totals, bool(ends) and complete and not conflicts, conflicts, unknown)


def extract_metrics(facts: Sequence[Fact], wire: Sequence[Wire] | None = None, *, runs: dict[int, str | None] | None = None, wall_ms: int = 0) -> TrialMetrics:
    runs = runs if runs is not None else {f.turn: f.run for f in facts if f.tap == "run.end"}
    costs = charges(facts, wire, runs)
    totals = costs.totals
    answers = [f for f in facts if f.tap == "model.answer"]
    lead = [f.body for f in answers if f.actor == "main"]
    cache = [cached(w.served["usage"]) for w in wire or () if w.served and w.row["actor"] == "main"]
    if not cache or None in cache:
        # The provider did not say. The host's word can only be zero here, any other is a conflict.
        cache = [a.usage and a.usage.cache_read for a in lead]
    errors, types = _errors(facts)
    stop = governing(f.body.stop for f in facts if f.tap == "run.end")
    return TrialMetrics(
        llm_calls=totals["calls"],
        lead_turns=len(lead),
        tool_calls=sum(len(f.body.message.calls) for f in answers),
        tool_errors=errors,
        tool_error_types=types,
        input_tokens=totals["input"],
        output_tokens=totals["output"],
        total_tokens=totals["total"],
        cache_read_tokens=sum(cache) if cache and None not in cache else None,
        lead_input_tokens=sum((a.usage and a.usage.input) or 0 for a in lead),
        llm_latency_ms=sum(a.latency_ms or 0 for a in lead),
        wall_seconds=wall_ms / 1000,
        stop_reason=stop and stop.code,
        lead_agent_tokens=totals["main"],
        subagent_tokens=totals["sub"],
        middleware_tokens=totals["system"],
        usage_complete=costs.complete,
    )


def measure(trial: Trial) -> TrialMetrics:
    return extract_metrics(trial.facts, trial.wire, runs={t.number: t.run for t in trial.record.turns}, wall_ms=trial.record.wall_ms)
