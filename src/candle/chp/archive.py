"""Read only the plan and sealed bytes. A host failure can have an intact archive."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from candle.chp import dialects
from candle.chp.dialects import canonical, digest
from candle.chp.records import Arrival, Cell, Cut, Plan, Seal, Slot, Task, TrialRecord
from candle.chp.schema import Fact, Finished, Manifest, Problem, TurnEnd, logical


class ArchiveError(ValueError):
    """The runner's account cannot be read or verified."""

    def __init__(self, field: str, reason: str):
        super().__init__(reason)
        self.field = field


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _invalid(value):
    raise ValueError("nonfinite number")


def parse(data: bytes):
    return json.loads(data.decode(), object_pairs_hook=_unique, parse_constant=_invalid)


def _lines(data: bytes):
    if data and not data.endswith(b"\n"):
        raise ArchiveError("members", "torn record")
    return [parse(line) for line in data.splitlines()]


def _read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ArchiveError("members", f"missing or unsafe member {path.name}")
    return path.read_bytes()


def members(root: Path) -> dict[str, bytes]:
    """Never descend through a link, even one omitted from the seal."""
    data = {}
    if root.is_symlink() or not root.is_dir():
        raise ArchiveError("members", "missing or unsafe directory")
    for path in root.iterdir():
        if not path.is_symlink() and path.is_dir():
            data.update({f"{path.name}/{name}": value for name, value in members(path).items()})
        else:
            data[path.name] = _read(path)
    return data


def load_plan(path: Path) -> Plan:
    path = Path(path)
    try:
        file = path / "plan.json" if path.is_dir() else path
        plan = Plan.model_validate_json(canonical(parse(_read(file))))
        receipt = file.with_name("plan.sha256")
        if (receipt.exists() or receipt.is_symlink()) and _read(receipt) != (plan.sha256 + "\n").encode():
            raise ArchiveError("identity", "wrong plan digest")
        expected = ((task, arm, rep) for task in plan.experiment.tasks for rep in range(1, plan.experiment.trials + 1) for arm in (("control", "treatment") if rep % 2 else ("treatment", "control")))
        seen = set()
        for index, slot in enumerate(plan.schedule):
            key = slot.task, slot.arm, slot.rep
            if next(expected, None) != key or slot.order != index or key in seen or slot.task in (".", "..") or Path(slot.task).name != slot.task or slot.task not in plan.tasks:
                raise ArchiveError("schedule", "ambiguous schedule")
            seen.add(key)
        if next(expected, None) or not seen:
            raise ArchiveError("schedule", "incomplete schedule")
        return plan
    except ArchiveError:
        raise
    except (OSError, ValueError, IndexError, TypeError, RecursionError) as exc:
        raise ArchiveError("schedule", "invalid plan or schedule") from exc


@dataclass(frozen=True)
class Wire:
    row: dict[str, Any]
    request: dialects.Request | None
    tools_known: bool = False

    @property
    def served(self):
        return self.row.get("served")


@dataclass(frozen=True)
class Session:
    facts: tuple[Fact, ...]
    fact_digest: str
    turns: tuple[tuple[int, TurnEnd], ...]
    finish: Finished | None
    errors: tuple[str, ...]
    malformed: bool


@dataclass(frozen=True)
class Trial:
    plan: Plan
    cell: Cell
    record: TrialRecord
    seal: Seal
    seal_sha256: str
    data: dict[str, bytes]
    frames: tuple[Arrival, ...]
    live: Session
    translated: Session | None
    wire: tuple[Wire, ...]
    cuts: dict[str, Cut]

    @property
    def task(self) -> Task:
        return self.plan.tasks[self.cell.task]

    @property
    def facts(self) -> tuple[Fact, ...]:
        return self.live.facts

    def tap(self, tap: str, actor: str | None = None) -> tuple[Fact, ...]:
        return tuple(f for f in self.facts if f.tap == tap and (actor is None or f.actor == actor))

    def run(self, turn: int) -> str | None:
        return next((t.run for t in self.record.turns if t.number == turn), None)


def _session(frames: tuple[Arrival, ...], plan: Plan) -> Session:
    pending = {}
    facts, turns, errors = [], [], []
    finished = None
    malformed = False
    checksum = hashlib.sha256()
    for arrival in frames:
        frame = arrival.frame
        try:
            if arrival.way == "out":
                q = frame["q"]
                if q in pending:
                    malformed = True
                pending[q] = frame["call"], frame["args"]
            elif "k" in frame or "tap" in frame:
                if finished is not None:
                    malformed = True
                line = canonical(frame)
                facts.append(Fact.model_validate_json(line))
                checksum.update((line + "\n").encode())
            else:
                call, args = pending.pop(frame["q"])
                if "error" in frame:
                    errors.append(Problem.model_validate_json(canonical(frame["error"])).code)
                    continue
                reply = canonical(frame["ok"])
                if call == "turn":
                    turns.append((args["turn"], TurnEnd.model_validate_json(reply)))
                elif call in ("finish", "translate"):
                    if finished is not None:
                        malformed = True
                    finished = Finished.model_validate_json(reply)
                elif call == "hello" and Manifest.model_validate_json(reply) != plan.manifest:
                    errors.append("drift")
        except (TypeError, KeyError, ValueError):
            # Arrival itself was valid. A bad reply is evidence against the peer.
            malformed = True
    return Session(tuple(facts), checksum.hexdigest(), tuple(turns), finished, tuple(errors), malformed)


def _served(request: dialects.Request, body: bytes) -> dict:
    """Read the last response or the chat deltas produced by the endpoint."""
    frames = [parse(line[6:]) for line in body.splitlines() if line.startswith(b"data: ") and line != b"data: [DONE]"] if request.stream else [parse(body)]
    if request.dialect == "openai.chat":
        msg = frames[0]["choices"][0]["delta" if request.stream else "message"]
        text = msg["content"] or ""
        calls = [(c["id"], c["function"]) for c in msg.get("tool_calls", ())]
        usage = frames[-1]["usage"]
        counts = {"input_tokens": usage["prompt_tokens"], "output_tokens": usage["completion_tokens"], "total_tokens": usage["total_tokens"]}
    else:
        response = frames[-1]["response"] if request.stream else frames[0]
        text = "".join(p["text"] for item in response["output"] if item["type"] == "message" for p in item["content"])
        calls = [(item["call_id"], item) for item in response["output"] if item["type"] == "function_call"]
        counts = {key: response["usage"][key] for key in ("input_tokens", "output_tokens", "total_tokens")}
    if any(type(v) is not int or not 0 <= v < 2**63 for v in counts.values()):
        raise ValueError("invalid usage")
    return {
        "body_sha256": sha(body),
        "text_sha256": digest(text),
        "calls": [{"id": key, "name": f"{call['namespace']}.{call['name']}" if call.get("namespace") else call["name"], "args_sha256": digest(json.loads(call["arguments"]))} for key, call in calls],
        "usage": counts,
    }


def _listed(request: dialects.Request, body: bytes) -> bool:
    # The dialect collapses omission and an empty list. Retain the distinction.
    tools = parse(body).get("tools")
    if not isinstance(tools, list) or len(tools) != len(request.tools):
        return False
    count = 0
    for tool in request.tools:
        if tool.get("type") == "namespace":
            if not tool.get("name") or not isinstance(tool.get("tools"), list):
                return False
            count += len(tool["tools"])
        else:
            count += 1
    return count == len(request.tool_names) and all(request.tool_names)


def _wire(row, data, plan: Plan) -> Wire:
    try:
        outcome = row["outcome"]
        if outcome not in ("answered", "failed", "dropped", "blocked", "fault", "refused") or type(row["turn"]) is not int or type(row["seq"]) is not int or not math.isfinite(row["at"]):
            raise ValueError
        if not isinstance(row["actor"], str) or not isinstance(row.get("claimed_call"), str | None) or type(row["status"]) not in (int, type(None)):
            raise ValueError
        body = data["bodies/" + row["body_sha256"]]
        try:
            request = dialects.read(row["path"], body)
        except dialects.DialectError:
            if outcome not in ("fault", "refused"):
                raise
            request = None
        listed = False
        if request:
            if outcome not in ("fault", "refused") and (request.sha256 != row["input_sha256"] or len(request.messages) != row["messages"] or request.dialect != row["dialect"]):
                raise ValueError
            if any(not isinstance(m.call_id, str | None) or any(not isinstance(c.id, str) or not isinstance(c.name, str) for c in m.calls) for m in request.messages):
                raise ValueError
            listed = _listed(request, body)
        if outcome == "answered":
            served = row["served"]
            reply = data["bodies/" + served["body_sha256"]]
            if plan.source == "live":
                expected, model = dialects.live_served(request, reply)
                if not plan.experiment.model or row["requested_model"] != plan.experiment.model.model or row["served_model"] != model or row["upstream_status"] != 200 or request.dialect != plan.experiment.model.dialect:
                    raise ValueError
            else:
                expected = _served(request, reply)
            if canonical(expected) != canonical(served) or row["status"] != 200:
                raise ValueError
        elif "served" in row:
            raise ValueError
        return Wire(row, request, listed)
    except (TypeError, ValueError, KeyError, IndexError, AttributeError, OverflowError) as exc:
        raise ArchiveError("wire", "ledger and bodies disagree") from exc


def _load(plan: Plan, directory: Path, slot: Slot | None) -> Trial:
    if any(parent.is_symlink() for parent in directory.parents[:3]):
        raise ArchiveError("members", "unsafe trial path")
    data = members(directory)
    raw = data.pop("seal.json")
    if "host.log" not in data:
        raise ArchiveError("members", "missing host log")
    seal = Seal.model_validate_json(canonical(parse(raw)))
    if data.keys() != seal.files.keys():
        raise ArchiveError("members", "membership differs from seal")
    for name, value in data.items():
        if sha(value) != seal.files[name]:
            raise ArchiveError("digest", f"digest differs for {name}")
        if name.startswith("bodies/") and name != "bodies/" + seal.files[name]:
            raise ArchiveError("bodies", "body is not stored under its digest")
    record = TrialRecord.model_validate_json(canonical(parse(data["trial.json"])))
    slot = slot or seal.slot
    if slot not in plan.schedule or (directory.parent.parent.name, directory.parent.name, directory.name) != (slot.task, slot.arm, str(slot.rep)):
        raise ArchiveError("schedule", "wrong trial position")
    if any(item.slot != slot or item.execution_id != plan.execution_id or item.plan_sha256 != plan.sha256 for item in (record, seal)):
        raise ArchiveError("identity", "trial does not belong to plan and slot")
    cells = [c for c in plan.cells if (c.task, c.arm) == (slot.task, slot.arm)]
    if len(cells) != 1 or cells[0].job.task != slot.task or plan.tasks[slot.task].id != slot.task or cells[0].preview.assembly.fingerprint != cells[0].fingerprint:
        raise ArchiveError("identity", "missing or inconsistent cell")
    frames = tuple(Arrival.model_validate_json(canonical(line)) for line in _lines(data["frames.jsonl"]))
    replay = tuple(Arrival.model_validate_json(canonical(line)) for line in _lines(data.get("translate.jsonl", b"")))
    live = _session(frames, plan)
    cuts = {}
    for name, value in data.items():
        if name.startswith("cuts/"):
            cut = Cut.model_validate_json(canonical(parse(value)))
            for path in cut.files:
                logical(path)
            cuts[name[5:]] = cut
    wire = tuple(_wire(row, data, plan) for row in _lines(data["wire.jsonl"]))
    return Trial(plan, cells[0], record, seal, sha(raw), data, frames, live, _session(replay, plan) if replay else None, wire, cuts)


def load_trial(plan: Plan, directory: Path, slot: Slot | None = None) -> Trial:
    try:
        return _load(plan, Path(directory), slot)
    except ArchiveError:
        raise
    except (OSError, KeyError, TypeError, ValueError, RecursionError, AttributeError, IndexError) as exc:
        raise ArchiveError("members", "missing or malformed trial member") from exc


def trial_dir(root: Path, slot: Slot) -> Path:
    return root / "trials" / slot.task / slot.arm / str(slot.rep)


def read_trial(root: Path, slot: Slot, plan: Plan | None = None) -> Trial:
    return load_trial(plan or load_plan(root), trial_dir(root, slot), slot)
