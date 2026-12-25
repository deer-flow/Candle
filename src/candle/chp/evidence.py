"""Reconstruct the request of record and restrict each check to its own evidence."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from candle.chp.archive import Trial
from candle.chp.dialects import digest
from candle.chp.records import LEVELS, Check, Level, Need
from candle.chp.schema import RUNNER_TAPS, Fact, logical
from candle.chp.view import Missing, WireRequest

if TYPE_CHECKING:
    from candle.chp.rules import Result


def requests(trial: Trial) -> tuple[WireRequest, ...]:
    decisions, attempts = Counter(), Counter()
    stamps = {}
    previous = {}
    result = []
    for entry in trial.wire:
        row, req = entry.row, entry.request
        if req is None:
            continue
        actor, turn, stamp = row["actor"], row["turn"], row.get("claimed_call")
        track = turn, actor
        last = previous.get(track)
        key = track, stamp
        if stamp and key in stamps:
            decision = stamps[key]
        elif not stamp and last and not last[1] and (last[0] == req.sha256 or last[2] in ("failed", "dropped")):
            decision = last[3]
        else:
            decisions[track] += 1
            decision = decisions[track]
            if stamp:
                stamps[key] = decision
        previous[track] = req.sha256, stamp, row["outcome"], decision
        attempts[track, decision] += 1
        system = "\n".join(m.text for m in req.system)
        messages = tuple(m for m in req.messages if m.role != "system")
        markers = trial.task.markers
        schemas = []
        for tool in req.tools:
            if tool.get("type") == "namespace":
                schemas.extend((f"{tool['name']}.{inner['name']}", digest(inner)) for inner in tool.get("tools") or () if "name" in inner)
                continue
            name = (tool.get("function") or tool).get("name") or tool.get("type")
            if isinstance(name, str):
                schemas.append((name, digest(tool)))
        schemas.sort(key=lambda pair: pair[0])
        result.append(
            WireRequest(
                seq=row["seq"],
                turn=turn,
                run=trial.run(turn),
                actor=actor,
                decision=decision,
                attempt=attempts[track, decision],
                grouping="stamped" if stamp else "inferred",
                system=system,
                system_sha256=digest(system),
                system_parts=len(req.system),
                messages=messages,
                tools=tuple(name for name, _ in schemas),
                tools_known=entry.tools_known,
                tool_sha256=tuple(sha for _, sha in schemas),
                markers={k: sum(m.text.count(v) for m in req.messages) for k, v in markers.items()},
                markers_in_system={k: sum(m.text.count(v) for m in req.system) for k, v in markers.items()},
                outcome=row["outcome"],
                status=row["status"],
                served=entry.served,
            )
        )
    return tuple(result)


@dataclass(frozen=True)
class Evidence:
    state: str
    level: Level | None
    conflicts: tuple[str, ...] = ()

    def supports(self, need: Need) -> bool:
        if self.state == "lost":
            return self.level == need.level == "observed"
        return self.state in ("present", "none") and self.level is not None and LEVELS.index(self.level) >= LEVELS.index(need.level)


# Only the claim being tested inherits a contradiction. Wire bytes stay readable
# when the host's description of those bytes was wrong.
_RULES = {
    "run.end": ("runs", "usage"),
    "assembly": ("assembly",),
    "model.request": ("requests",),
    "model.answer": ("answers", "usage"),
    "conversation": ("tools",),
    "tool.visible": ("tools",),
    "tool.raw": ("tools",),
    "context.pass": ("rewrites",),
    "context.rewrite": ("rewrites", "history"),
    "thread.final": ("rewrites", "runs"),
    "delivery": ("delivery",),
    "files": ("cuts",),
    "model.wire": ("history",),
}
_ALIASES = {
    "message": {"messages", "calls", "results", "visible"},
    "results": {"visible", "calls", "attempts"},
    "usage": {"input", "output", "total", "cache_read"},
    "by_actor": {"main", "sub", "system"},
    "attempt": {"attempts"},
    "n": {"attempts"},
    "call": {"attempts", "calls"},
    "run": {"runs"},
    "summary_sha256": {"summary"},
    "inserted_sha256": {"summary"},
    "removed": {"sources", "history", "retained", "passes"},
    "count": {"passes", "history", "summary", "attempts", "runs", "messages", "results"},
    "messages": {"content"},
    "tools": {"schemas"},
}
# Tap -> body field -> the rule field that proves what it says. Unproven, it stays the host's word,
# whatever the rest of the record earned: agreement on names proves no schema, and on roles no text.
_PROOF = {
    "context.rewrite": {"kept": "kept"},
    "model.request": {"messages": "content"},
    "assembly": {"tools": "schemas"},
    "conversation": {"message": "journal"},
    "run.end": {"stop": "finish"},
}
# Whose records a rule compares, where it does not compare everyone's.
_COMPARED = {"assembly": ("main",), "model.answer": ("main", "system"), "context.rewrite": ("main", "system"), "context.pass": ("main", "system")}


def claimable(tap: str) -> set[str]:
    return set(_PROOF.get(tap, ()))


def unproven(results: Sequence[Result], need: Need) -> tuple[str, ...]:
    """Fields of this tap that a check at this level may not read, because nothing but the host says them."""
    if LEVELS.index(need.level) < LEVELS.index("reconciled"):
        return ()
    proof = _PROOF.get(need.tap, {})
    agreed = {field for result in results if result.rule in _RULES.get(need.tap, ()) for field, status in result.fields.items() if status == "agree"}
    return tuple(name for name, field in proof.items() if field not in agreed and name not in need.claims)


def _comparisons(results: Sequence[Result], need: Need):
    wanted = set(need.fields)
    for key in need.fields:
        wanted.update(_ALIASES.get(key, ()))
    for result in results:
        if result.rule == "translation" and result.fields.get(need.tap) == "conflict":
            yield result.rule, need.tap, "conflict"
        if result.rule not in _RULES.get(need.tap, ()):
            continue
        for field, status in result.fields.items():
            if need.tap == "thread.final" and field not in ("summary", "retained", "ownership", "state_id"):
                continue
            if need.tap == "tool.raw" and field == "visible":
                continue
            if need.tap == "context.pass" and field not in ("passes", "calls"):
                continue
            if need.tap == "model.answer" and result.rule == "usage" and status != "conflict" and ("usage" not in need.fields or field not in ("input", "output", "total")):
                continue  # what a run cost in all; a contradiction in it is one about its answers
            named = [name for name, proof in _PROOF.get(need.tap, {}).items() if proof == field]
            if named and status != "conflict" and (named[0] not in need.fields or named[0] in need.claims):
                continue
            if not wanted or field in wanted or (result.rule == "assembly" and field == "fingerprint") or field == "ownership" or (need.tap == "thread.final" and field == "state_id" and status == "conflict"):
                yield result.rule, field, status


def assess(trial: Trial, results: Sequence[Result], need: Need, actor: str | None = None) -> Evidence:
    tap = need.tap
    runner = tap in RUNNER_TAPS or tap == "native"
    declared = trial.plan.manifest.tap(tap)
    if not runner and (not declared or tap in trial.plan.unmet):
        return Evidence("unknown", None)
    if not runner and tap not in trial.cell.job.taps:
        return Evidence("unasked", None)
    if declared and actor and actor.split(":")[0] not in declared.scope:
        return Evidence("unknown", None)
    comparisons = list(_comparisons(results, need))
    conflicts = tuple(f"{rule}.{field}" for rule, field, state in comparisons if state == "conflict")
    if any(r.rule in ("seal", "stream") and "conflict" in r.fields.values() for r in results):
        conflicts += ("integrity",)
    if conflicts:
        return Evidence("conflict", None, conflicts)
    if tap == "native":
        if not any(key.startswith("native/") for key in trial.seal.files):
            return Evidence("unknown", None)
        return Evidence("present", "observed")
    if runner:
        if tap == "files" and "final.json" not in trial.cuts:
            return Evidence("lost", None)
        if tap == "model.wire" and any(w.request is None for w in trial.wire):
            return Evidence("lost", None)
        empty = (tap == "model.wire" and not any(actor is None or w.row["actor"] == actor for w in trial.wire)) or (tap == "files" and not trial.cuts["final.json"].files)
        return Evidence("none" if empty else "present", "independent")
    observed = bool(trial.tap(tap, actor))
    finish = trial.live.finish
    closure = finish and finish.taps.get(tap)
    if not closure or closure.lost:
        return Evidence("lost", "observed" if observed else None)
    level: Level = "closed"
    if tap == "context.rewrite" and not observed:
        # Even a field-specific count of zero needs all the witnesses.
        comparisons = list(_comparisons(results, Need(tap=tap)))
    if comparisons and all(state == "agree" for _, _, state in comparisons):
        if actor and actor.split(":")[0] not in _COMPARED.get(tap, (actor.split(":")[0],)):
            pass  # nothing compared the records of this actor
        elif tap in ("assembly", "model.request", "model.answer", "delivery"):
            level = "independent"
        else:
            level = "reconciled"
    return Evidence("present" if observed else "none", level)


class _Fields:
    """What a check may read of a fact body: the fields it named, without those only the host vouches for."""

    def __init__(self, body, names, unproven=()):
        self.__values = {name: value for name, value in vars(body).items() if (not names or name in names) and name not in unproven}
        self.__unproven = unproven

    def __getattr__(self, name):
        if name in self.__unproven:
            raise Missing(f"{name} is only the host's word here. A need can accept it under claims.")
        if name not in self.__values:
            raise Missing(f"undeclared field {name}")
        return self.__values[name]


class View:
    def __init__(self, trial: Trial, results: Sequence[Result], check: Check, hidden: Path):
        self.__trial = trial
        self.__results = results
        self.__needs = {n.tap: n for n in check.needs}
        self.hidden = hidden
        self.params: Mapping[str, Any] = deepcopy(check.params)
        self.turns = len(trial.task.turns)
        self.runs = tuple(t.run for t in trial.record.turns if t.run is not None)

    def state(self, tap: str, actor: str | None = None) -> Evidence:
        need = self.__needs.get(tap)
        return assess(self.__trial, self.__results, need, actor) if need else Evidence("unasked", None)

    def _require(self, tap: str, actor: str | None = None, *, exact=False):
        state = self.state(tap, actor)
        need = self.__needs.get(tap)
        if not need or not state.supports(need) or (exact and need.level == "observed"):
            raise Missing(f"{tap} is {state.state} at {state.level or 'no level'}")

    def validate(self):
        for tap in self.__needs:
            self._require(tap)

    def facts(self, tap: str, *, actor: str | None = "main") -> tuple[Fact, ...]:
        if tap in RUNNER_TAPS or tap == "native":
            raise Missing("runner observations are not host facts")
        self._require(tap, actor)
        facts = deepcopy(self.__trial.tap(tap, actor))
        for other in {f.actor for f in facts} if actor is None else ():
            self._require(tap, other)
        need = self.__needs[tap]
        hidden = unproven(self.__results, need)
        if not need.fields and not hidden:
            return facts
        return tuple(f.model_copy(update={"body": _Fields(f.body, need.fields, hidden)}) for f in facts)

    def count(self, tap: str, *, actor: str | None = "") -> int:
        if actor == "":
            # Hosts differ in whom they name for work on the main history. A zero for one actor must not pass for a zero.
            actor = "main"
            if tap.startswith("context.") and any(f.actor != actor for f in self.__trial.tap(tap)):
                raise Missing(f"{tap} has records of other actors: name one, or None for all")
        self._require(tap, actor, exact=True)
        return len(self.requests(actor=actor)) if tap == "model.wire" else len(self.facts(tap, actor=actor))

    def requests(self, *, actor: str | None = "main") -> tuple[WireRequest, ...]:
        self._require("model.wire", actor)
        records = deepcopy(tuple(r for r in requests(self.__trial) if actor is None or r.actor == actor))
        fields = self.__needs["model.wire"].fields
        return tuple(_Fields(r, fields) for r in records) if fields else records

    def file(self, path: str) -> bytes | None:
        self._require("files")
        return self.__trial.data.get("files/" + logical(path))

    def native(self, path: str) -> bytes:
        self._require("native")
        logical("inputs/" + path)
        fields = self.__needs["native"].fields
        key = "native/" + path
        if fields and path not in fields or key not in self.__trial.seal.files:
            raise Missing("undeclared or missing native record")
        return self.__trial.data[key]

    def token_counter(self) -> str | None:
        self._require("model.request")
        fields = self.__needs["model.request"].fields
        if fields and "tokens" not in fields:
            raise Missing("undeclared token partitions")
        return self.__trial.plan.manifest.tap("model.request").params.get("counter")

    def snapshot(self, turn: int, path: str) -> bytes | None:
        self._require("files")
        logical(path)
        record = next((t for t in self.__trial.record.turns if t.number == turn), None)
        if not record or path not in record.snapshots and path not in record.missing:
            raise Missing("snapshot not taken")
        return self.__trial.data.get(f"snapshots/{turn}/{path}")
