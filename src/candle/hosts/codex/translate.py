"""From the files a Codex session leaves to the protocol's facts.

``facts(native)`` is a pure function of three files, used live after each turn
and offline on the sealed copies:

- ``rollout.jsonl``: the agent's own session log, one record per line
- ``receipts.jsonl``: one line per call of the lent delivery tool
- ``turns.jsonl``: one line per started process: ``{"turn", "exit", "cancelled"}``

It says nothing it did not read. The log has no line for a retried request, so no
fact claims one; only the endpoint sees retries.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from candle.chp.dialects import content_digest, digest
from candle.chp.schema import (
    ActivationBody,
    Actor,
    AnswerBody,
    CallRef,
    ConversationBody,
    DeliveryBody,
    Edit,
    Issue,
    Message,
    PassBody,
    RewriteBody,
    RunEndBody,
    Shape,
    Src,
    Stamp,
    ThreadBody,
    ToolBody,
    Usage,
)

ROLLOUT, RECEIPTS, TURNS = "rollout.jsonl", "receipts.jsonl", "turns.jsonl"
COMPACTION = "system:compaction"
PRESENT = "present_files"
# ``codex_error_info`` of a failed turn. An unknown one stays unknown.
CAUSES = {
    "usage_limit_exceeded": "provider",
    "server_overloaded": "provider",
    "internal_server_error": "provider",
    "unauthorized": "provider",
    "http_connection_failed": "transport",
    "response_stream_connection_failed": "transport",
    "response_stream_disconnected": "transport",
    "response_too_many_failed_attempts": "transport",
    "context_window_exceeded": "context",
    "bad_request": "agent",
    "sandbox_error": "infrastructure",
}
SKILL_KIND = "skills.selected_skill_instructions"
SKILL = re.compile(r"<skill>\n<name>([^<]*)</name>\n<path>[^<]*</path>\n(.*)\n</skill>", re.DOTALL)
ROLES = {"developer": "system", "system": "system", "user": "user", "assistant": "assistant"}


@dataclass(frozen=True)
class Found:
    tap: str
    body: Shape
    turn: int
    run: str | None
    src: Src
    actor: Actor = "main"


def lines(path: Path) -> list[dict[str, Any]]:
    """The complete lines of a log. A torn last line, which a killed process leaves, is not a record."""
    if not path.is_file():
        return []
    data = path.read_bytes()
    return [json.loads(line) for line in data[: data.rfind(b"\n") + 1].splitlines() if line.strip()]


def text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content or [] if isinstance(part, dict))


def _usage(record: dict[str, Any]) -> Usage:
    used = record["usage"]
    return Usage(input=used.get("input_tokens"), output=used.get("output_tokens"), total=used.get("total_tokens"), cache_read=used.get("cached_input_tokens"))


def _add(totals: list[Usage]) -> Usage:
    def total(name: str) -> int | None:
        values = [getattr(usage, name) for usage in totals]
        return None if None in values else sum(values)

    return Usage(input=total("input"), output=total("output"), total=total("total"), cache_read=total("cache_read"))


def _name(item: dict[str, Any]) -> str:
    return f"{item['namespace']}.{item['name']}" if item.get("namespace") else item["name"]


def _args(item: dict[str, Any]) -> str:
    raw = item.get("arguments", item.get("input"))
    try:
        return digest(json.loads(raw))
    except (TypeError, ValueError):
        return digest(raw)


def _kinds(item: dict[str, Any]) -> list[str]:
    return (item.get("internal_chat_message_metadata_passthrough") or {}).get("content_item_kinds") or []


def _activated(item: dict[str, Any]) -> Iterator[ActivationBody]:
    """The skills whose text this message gives to the agent. The digest is of the text as it was given."""
    for kind, part in zip(_kinds(item), item["content"], strict=False):
        if kind == SKILL_KIND and (found := SKILL.fullmatch(part.get("text", ""))):
            yield ActivationBody(name=found[1], category="user", sha256=hashlib.sha256(found[2].encode()).hexdigest())


def _input(item: dict[str, Any]) -> Message:
    """A user, developer or injected message. Only text the user typed is marked as such by the log."""
    kinds = _kinds(item)
    return Message(role=ROLES[item["role"]], sha256=content_digest(item["content"]), chars=len(text_of(item["content"])), id=item.get("id"), hidden=kinds != ["user.text"])  # type: ignore[arg-type]


@dataclass
class _Outcome:
    """What the log says about a tool's own end, before the text was wrapped for the model."""

    status: str
    exit_code: int | None
    text: str


class Translation:
    def __init__(self, native: Path):
        self.records = lines(native / ROLLOUT)
        self.receipts = lines(native / RECEIPTS)
        self.processes = {line["turn"]: line for line in lines(native / TURNS)}
        self.turns: dict[str, int] = {}
        self.history: list[Message] = []
        self.summary: str | None = None
        self.outcomes: dict[str, _Outcome] = {}
        self.issued: dict[str, tuple[str, str]] = {}  # call -> (answer, tool name)
        self.pending: list[tuple[int, dict[str, Any]]] = []  # items of the answer that is still being read
        self.used: dict[str, list[tuple[Actor, Usage]]] = {}
        self.presented = 0
        self.closed: set[str] = set()
        # The record of a compaction names the answer that wrote its summary, and comes after it.
        self.summaries = {record["payload"].get("compaction_response_id") for record in self.records if record["type"] == "compacted"}

    def facts(self) -> Iterator[Found]:
        run: str | None = None
        for number, record in enumerate(self.records, start=1):
            payload, src = record["payload"], Src(file=ROLLOUT, line=number)
            kind = payload.get("type") if record["type"] in ("response_item", "event_msg") else record["type"]
            if kind == "task_started":
                run = payload["turn_id"]
                self.turns.setdefault(run, len(self.turns) + 1)
                self.used.setdefault(run, [])
            if run is None:
                if kind == "message":  # context the agent wrote before the first turn began
                    self.history.append(_input(payload))
                    yield Found("conversation", ConversationBody(message=self.history[-1]), 0, None, src)
                continue
            for tap, body, actor in self._read(kind, payload, run, number):
                yield Found(tap, body, self.turns[run], run, src, actor)
        for run, turn in self.turns.items():
            # A killed process writes no end. The end is then what the adapter saw of the process.
            if run not in self.closed and turn in self.processes:
                line = next(index for index, entry in enumerate(self.processes.values(), start=1) if entry["turn"] == turn)
                cancelled = self.processes[turn]["cancelled"]
                yield Found("run.end", self._end(run, "cancelled" if cancelled else "failed", None if cancelled else Issue(where="run", cause="unknown", code="no_end_in_log")), turn, run, Src(file=TURNS, line=line))

    def _read(self, kind: str, payload: dict[str, Any], run: str, number: int) -> Iterator[tuple[str, Shape, Actor]]:
        match kind:
            case "message" if payload["role"] != "assistant":
                self.history.append(_input(payload))
                yield "conversation", ConversationBody(message=self.history[-1]), "main"
                for activation in _activated(payload):
                    yield "skill.activation", activation, "main"
            case "message" | "function_call" | "custom_tool_call" | "reasoning":
                self.pending.append((number, payload))
            case "token_usage_record":
                yield from self._answer(payload, run)
            case "item_completed":
                yield from self._item(payload["item"])
            case "function_call_output" | "custom_tool_call_output":
                yield from self._result(payload)
            case "compacted":
                yield "context.rewrite", self._rewrite(payload), COMPACTION
            case "task_complete":
                error = payload.get("error")
                issue = None
                if error:
                    code = error.get("codex_error_info")
                    code = code if isinstance(code, str) else next(iter(code or {}), "unknown")
                    issue = Issue(where="model", cause=CAUSES.get(code, "unknown"), code=code, retry="exhausted" if code in CAUSES else "unknown")  # type: ignore[arg-type]
                    yield "issue", issue, "main"
                self.closed.add(run)
                yield "run.end", self._end(run, "failed" if error else "completed", issue), "main"
            case "turn_aborted":
                self.closed.add(run)
                yield "run.end", self._end(run, "cancelled", None), "main"

    def _answer(self, record: dict[str, Any], run: str) -> Iterator[tuple[str, Shape, Actor]]:
        """One answer of the model: its items, then the usage record that names the response."""
        items, self.pending = [item for _, item in self.pending], []
        response = record["response_id"]
        actor: Actor = COMPACTION if response in self.summaries else "main"
        usage = _usage(record)
        self.used[run].append((actor, usage))
        text = "".join(text_of(item["content"]) for item in items if item["type"] == "message")
        calls = tuple(CallRef(id=item["call_id"], name=_name(item), args_sha256=_args(item)) for item in items if item["type"] in ("function_call", "custom_tool_call"))
        message = Message(role="assistant", sha256=digest(text), chars=len(text), id=response, calls=calls)
        if actor == "main":
            self.history.append(message)
            self.issued.update({call.id: (response, call.name) for call in calls})
        # No ``summary`` receipt: the log does not hold the prompt that asked for the summary. The endpoint does.
        yield "model.answer", AnswerBody(message=message, model=record.get("model"), usage=usage), actor
        for call in calls if actor == "main" else ():
            yield "tool.visible", ToolBody(edge="enter", response=response, call=call.id, attempt=1), "main"

    def _item(self, item: dict[str, Any]) -> Iterator[tuple[str, Shape, Actor]]:
        match item["type"]:
            case "ContextCompaction":
                yield "context.pass", PassBody(), COMPACTION
            case "CommandExecution":
                self.outcomes[item["id"]] = _Outcome(item["status"], item.get("exit_code"), item.get("aggregated_output") or "")
                yield from self._raw(item["id"])
            case "McpToolCall":
                result = item.get("result") or {}
                self.outcomes[item["id"]] = _Outcome("failed" if result.get("isError") else item["status"], None, text_of(result.get("content")))
                yield from self._raw(item["id"])
                if item["tool"] == PRESENT and self.presented < len(self.receipts):
                    receipt = self.receipts[self.presented]
                    self.presented += 1
                    if receipt["problem"] is None:
                        yield "delivery", DeliveryBody(presented=tuple(receipt["presented"])), "main"

    def _stamp(self, call: str) -> Stamp | None:
        outcome = self.outcomes.get(call)
        if outcome is None:
            return None
        status = {"completed": "success", "failed": "error", "declined": "error"}.get(outcome.status, "unknown")
        if outcome.exit_code:
            status = "error"
        return Stamp(status=status, error_type=f"exit_{outcome.exit_code}" if outcome.exit_code else None, source="item.status")  # type: ignore[arg-type]

    def _raw(self, call: str) -> Iterator[tuple[str, Shape, Actor]]:
        """The log writes one record when a tool ends. It holds the start as a time, so both edges come from it."""
        if call not in self.issued:
            return
        response, name = self.issued[call]
        text = self.outcomes[call].text
        message = Message(role="tool", sha256=digest(text), chars=len(text), call_id=call, name=name, stamp=self._stamp(call))
        yield "tool.raw", ToolBody(edge="enter", response=response, call=call, attempt=1), "main"
        yield "tool.raw", ToolBody(edge="leave", response=response, call=call, attempt=1, outcome="returned", results=(message,)), "main"

    def _result(self, item: dict[str, Any]) -> Iterator[tuple[str, Shape, Actor]]:
        call, text = item["call_id"], text_of(item["output"])
        response, name = self.issued.get(call, ("unknown", ""))
        edits: tuple[Edit, ...] = ()
        if (outcome := self.outcomes.get(call)) is not None and outcome.text != text:
            # The tool's text is wrapped for the model. Whether it is also cut is measured, not read from the wrapper.
            edits = (Edit(kind="wrapped" if outcome.text in text else "truncated", by="codex", source_sha256=digest(outcome.text)),)
        message = Message(role="tool", sha256=content_digest(item["output"]), chars=len(text), id=item.get("id"), call_id=call, name=name or None, stamp=self._stamp(call), edits=edits)
        self.history.append(message)
        if name:
            yield "tool.visible", ToolBody(edge="leave", response=response, call=call, attempt=1, outcome="returned", results=(message,)), "main"
        yield "conversation", ConversationBody(message=message), "main"

    def _rewrite(self, payload: dict[str, Any]) -> RewriteBody:
        """Compare the history with the one that replaces it. A message kept its place if its id did; injected context that is written anew counts as kept."""
        kept_items = payload["replacement_history"]
        ids = {item.get("id") for item in kept_items}
        anew = Counter(content_digest(item.get("content")) for item in kept_items if item.get("role") != "assistant")
        removed, kept = [], []
        for message in self.history:
            if message.id in ids or (message.hidden and anew[message.sha256] > 0):
                kept.append(message)
            else:
                removed.append(message)
        last = kept_items[-1]
        self.summary = content_digest(last["content"])
        self.history = [_input(item) if item.get("role") in ("user", "developer") else Message(role="assistant", sha256=content_digest(item.get("content")), chars=len(text_of(item.get("content"))), id=item.get("id")) for item in kept_items]
        return RewriteBody(transform="summary", version="1", removed=tuple(message.sha256 for message in removed), kept=len(kept), inserted_sha256=self.summary)

    def _end(self, run: str, status: str, issue: Issue | None) -> RunEndBody:
        used = self.used[run]
        by = {name: sum(usage.total or 0 for actor, usage in used if actor.split(":")[0] == name) for name in ("main", "system")}
        return RunEndBody(status=status, issue=issue, calls=len(used), usage=_add([usage for _, usage in used]), by_actor=by)  # type: ignore[arg-type]

    def thread(self) -> Found | None:
        """The conversation the agent would resume from: the log, replayed."""
        if not self.turns:
            return None
        run, turn = next(reversed(self.turns.items()))
        body = ThreadBody(messages=tuple(self.history), summary_sha256=self.summary, summary_known=True)
        return Found("thread.final", body, turn, run, Src(file=ROLLOUT, line=len(self.records)))


def facts(native: Path, *, final: bool) -> list[Found]:
    translation = Translation(native)
    found = list(translation.facts())
    thread = translation.thread() if final else None
    return found + ([thread] if thread else [])
