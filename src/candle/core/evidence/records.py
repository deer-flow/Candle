"""The records observers write, one JSON line each.

Every record carries the trial's identity (execution, task, arm, repetition)
and the call's identity: the Gateway run, the turn, the caller, the logical
model call and the attempt within it. A tool-call id is never an identity on
its own: a provider can number every response's calls from ``call_0``. A
record of a tool call therefore also names the response that made the call.

A record holds facts, never conclusions and never raw content. A message is
its role, its position, its length and the SHA-256 of its content; the
system text is digested in block order with generated ids removed, so two
requests whose system text differs only in a fresh id get the same digest.
Raw prompts and model output stay in the Gateway's own evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contract import Caller, ObserverPlacement, canonical_sha256, parse_evidence_id

RECORD_VERSION = 1

# What a fresh id looks like in a system text: a UUID, or 16 or more hex digits.
# Removing them keeps a digest stable across trials and fails to remove
# nothing a test relies on; a system text whose meaning is an id is not a
# case this digest serves.
GENERATED_ID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b|\b[0-9a-fA-F]{16,}\b")
ID_PLACEHOLDER = "<id>"


class TrialIdentity(BaseModel):
    """The trial a record belongs to. ``run`` gives the observer this, never the record's own claim."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    arm: str = Field(min_length=1)
    rep: int = Field(ge=1)


def caller_kind(caller: str) -> Caller | None:
    """Identify a concrete caller before checking its scope against the plan."""
    if caller == "lead":
        return "lead"
    if caller.startswith("subagent:") and caller.removeprefix("subagent:").strip():
        return "subagent"
    return None


class CallIdentity(BaseModel):
    """Which model call a record observed.

    ``logical_call`` counts the caller's decisions in the trial, from 1.
    ``attempt`` counts physical calls within one decision, from 1: a retry of
    the same decision has the same ``logical_call`` and the next ``attempt``.
    ``turn`` is the 1-based position of ``run_id`` among the trial's runs; a
    collector that does not know it yet leaves it ``None`` and fills it in when
    it closes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str | None = None
    turn: int | None = Field(default=None, ge=1)
    caller: str = Field(min_length=1)
    logical_call: int = Field(ge=1)
    attempt: int = Field(ge=1)
    placement: ObserverPlacement

    @model_validator(mode="after")
    def _known_caller(self) -> CallIdentity:
        if caller_kind(self.caller) is None:
            raise ValueError(f"caller is lead or subagent:<name>; got {self.caller!r}")
        return self


class EventIdentity(BaseModel):
    """Which host event a record observed, for evidence that has no model call.

    The host names the task an event happened in. ``host_task_id`` is the
    host's own task id, never the benchmark's task slug; for the lead agent
    the host uses the run id. ``turn`` is the 1-based position of ``run_id``
    among the trial's runs and is filled in when the collector closes.
    Verification compares every field with the trial's runs and thread: a
    record is never attributed to a trial by its content hashes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1)
    turn: int | None = Field(default=None, ge=1)
    thread_id: str = Field(min_length=1)
    host_task_id: str = Field(min_length=1)
    caller: str = Field(min_length=1)

    @model_validator(mode="after")
    def _known_caller(self) -> EventIdentity:
        if caller_kind(self.caller) is None:
            raise ValueError(f"caller is lead or subagent:<name>; got {self.caller!r}")
        return self


ToolPlacement = Literal["tool_raw", "tool_visible"]
OpaqueId = Annotated[str, Field(min_length=1, max_length=512, pattern=r"^\S+$")]


class ToolIdentity(BaseModel):
    """Which tool call a record observed, and from which side of the middleware.

    ``response_id`` is the id of the AI message that made the call, or ``None``
    when the observer could not find it. ``attempt`` counts, from 1, how often
    this same call reached this placement. A middleware that runs a tool again
    adds an attempt at TOOL_RAW only; a graph that resumes after an interrupt
    adds one at both. ``turn`` is filled in as for a model call.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str | None = Field(default=None, min_length=1)
    turn: int | None = Field(default=None, ge=1, strict=True)
    caller: str = Field(min_length=1)
    response_id: OpaqueId | None = None
    tool_call_id: OpaqueId
    attempt: int = Field(ge=1, strict=True)
    placement: ToolPlacement

    def attempt_key(self) -> ToolIdentity:
        """The same call before and after the collector fills its turn."""
        return self.model_copy(update={"turn": None, "attempt": 1})

    @model_validator(mode="after")
    def _known_caller(self) -> ToolIdentity:
        if caller_kind(self.caller) is None:
            raise ValueError(f"caller is lead or subagent:<name>; got {self.caller!r}")
        return self


class MessageFact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    index: int = Field(ge=0)
    role: str
    chars: int = Field(ge=0)
    sha256: str
    # Present on an AI message with tool calls and on a tool result, so a reader
    # can pair them within one request. Never a key across requests.
    tool_call_ids: tuple[str, ...] = ()


class ModelRequestFacts(BaseModel):
    """``model_requests.v1``: one physical model request as MODEL_PHYSICAL saw it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    messages: tuple[MessageFact, ...]
    # Ordered digest of the system blocks with generated ids replaced.
    system_sha256: str | None
    system_blocks: int = Field(ge=0)
    tools_sha256: str
    tool_names: tuple[str, ...]
    # Named protocol markers and how often each occurs in the request, as the
    # observer was asked to count them. Never a boolean conclusion.
    markers: dict[str, int] = Field(default_factory=dict)
    # The request's split as the observer counted it with ``token_counter``:
    # ``system`` (outside and leading system messages), ``history``,
    # ``protected`` (from the last user message to the end) and ``total``.
    # ``None`` when the observer was given no counter; never a zero.
    tokens: dict[str, int] | None = None


class ContextBudgetFacts(BaseModel):
    """``context_budget.v1``: the budget a trimming step applied, as observed.

    ``source`` says where the numbers come from. A calibrated target and an
    observed boundary are different facts and are never merged.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Literal["observed", "calibrated"]
    window_tokens: int | None = Field(default=None, ge=0)
    output_reserve_tokens: int | None = Field(default=None, ge=0)
    system_tokens: int | None = Field(default=None, ge=0)
    budget_tokens: int | None = Field(default=None, ge=0)
    protected_tokens: int | None = Field(default=None, ge=0)
    messages_before: int | None = Field(default=None, ge=0)
    messages_after: int | None = Field(default=None, ge=0)


SHA256_PATTERN = r"^[0-9a-f]{64}$"
Sha256 = Annotated[str, Field(pattern=SHA256_PATTERN)]


class CompactionFacts(BaseModel):
    """``context_compaction.v1``: one completed compaction as the host reported it.

    The fields of the extension API's ``CompactionEvent`` without its ids,
    which are the record's ``EventIdentity``. A hash is the host's
    ``canonical_hash`` of a message content or of the summary text, which is
    ``contract.canonical_sha256`` of the same value. No text is kept.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    transform_kind: str = Field(min_length=1)
    transform_version: str = Field(min_length=1)
    # In the order the messages left the conversation.
    source_content_hashes: tuple[Sha256, ...]
    output_content_hash: Sha256
    compacted_message_count: int = Field(ge=1)
    kept_message_count: int = Field(ge=0)

    @model_validator(mode="after")
    def _one_hash_per_message(self) -> CompactionFacts:
        if len(self.source_content_hashes) != self.compacted_message_count:
            raise ValueError("a compaction names one source hash for each compacted message")
        return self


# Tools and the host supply opaque labels. New labels need no schema change.
Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,80}$")]


class ToolStamp(BaseModel):
    """The host's own verdict on a result, ``additional_kwargs.deerflow_tool_meta``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Label
    error_type: Label | None = None
    source: Label | None = None


class ToolTransform(BaseModel):
    """One entry of ``additional_kwargs.deerflow_tool_transforms``.

    ``source_sha256`` is the host's own fingerprint of the content it replaced.
    It can differ from ``content_sha256`` of the same content, for example for
    text outside ASCII, so a difference between the two proves nothing.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Label
    by: Label | None = None
    version: Label | None = None
    source_sha256: Sha256 | None = None


class ToolMessageFact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # ``None`` when nobody had given the message an id yet, as for a refused
    # call, an exception, invalid arguments or an unknown tool. The conversation
    # gives it one later, so such a record is joined to the state by its
    # response and tool-call ids.
    message_id: OpaqueId | None
    tool_call_id: OpaqueId
    name: str | None
    chars: int = Field(ge=0)
    # ``contract.canonical_sha256`` of the content, as compaction records use.
    content_sha256: Sha256
    # The message's own field. A tool that returns an error text leaves it ``success``.
    status: Literal["success", "error"]
    # ``None`` is a result without a stamp. It is never a success.
    stamp: ToolStamp | None
    transforms: tuple[ToolTransform, ...] = ()


class ToolResultFacts(BaseModel):
    """``tool_raw_results.v1`` and ``tool_visible_results.v1``: how one tool call ended at a placement.

    TOOL_RAW shows what came back before any middleware worked on it. It cannot
    show the final status or the content the conversation kept, and it does not
    prove that the tool ran: the agent's tool node answers invalid arguments
    and unknown tools itself, inside this placement, and so does the
    middleware that answers ``ask_clarification``. A call that a middleware
    refused has no record here.

    TOOL_VISIBLE shows the result after every middleware, on its way into the
    conversation. It cannot show whether the tool ran, nor the text of a later
    model request, which may wrap the result once more. An exception that a
    middleware turned into a message is a returned message here.

    ``interrupted`` is a call without a result: the graph paused or left it,
    or the run was cancelled. No content, argument or exception text is kept.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["returned", "raised", "interrupted"]
    # The class name, for ``raised`` only.
    exception: str | None = None
    # What was returned. A ``command`` can hold no message, and ``other`` is a
    # value that this shape cannot describe; neither reads as an empty result.
    result: Literal["message", "command", "list", "other"] | None = None
    messages: tuple[ToolMessageFact, ...] = ()
    # Returned messages that are not tool messages, counted and not described.
    other_messages: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _one_outcome(self) -> ToolResultFacts:
        if (self.outcome == "raised") != bool(self.exception):
            raise ValueError("a raised outcome, and no other, names its exception class")
        if (self.outcome == "returned") != (self.result is not None):
            raise ValueError("a returned outcome, and no other, says what was returned")
        if self.result == "message" and (len(self.messages) != 1 or self.other_messages):
            raise ValueError("a direct tool result holds exactly one tool message")
        if (self.messages or self.other_messages) and self.result in (None, "other"):
            raise ValueError("only a message, a command or a list holds messages")
        return self


_FACTS: dict[str, type[BaseModel]] = {
    "model_requests.v1": ModelRequestFacts,
    "context_budget.v1": ContextBudgetFacts,
    "context_compaction.v1": CompactionFacts,
    "tool_raw_results.v1": ToolResultFacts,
    "tool_visible_results.v1": ToolResultFacts,
}

# The placement is part of what each id means, so a record cannot name the other one.
TOOL_PLACEMENTS: dict[str, ToolPlacement] = {"tool_raw_results.v1": "tool_raw", "tool_visible_results.v1": "tool_visible"}

# The identity a record of each evidence carries, which is also the name of
# the record's field: a model call, a host event or a tool call. An id that is
# not listed observes model calls, as every id did before events existed.
IdentityKind = Literal["call", "event", "tool"]
_IDENTITY: dict[str, IdentityKind] = {"context_compaction.v1": "event", **dict.fromkeys(TOOL_PLACEMENTS, "tool")}
_IDENTITY_NOUNS: dict[IdentityKind, str] = {"call": "a model call", "event": "a host event", "tool": "a tool call"}


def identity_kind(evidence: str) -> IdentityKind:
    return _IDENTITY.get(evidence, "call")


class ObservationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    record_version: Literal[1] = RECORD_VERSION
    evidence: str
    provider: str
    seq: int = Field(ge=1)
    trial: TrialIdentity
    # Exactly one identity, chosen by the evidence id. The others are left out
    # of the dump, so a record of model calls is written as it always was.
    call: CallIdentity | None = Field(default=None, exclude_if=lambda value: value is None)
    event: EventIdentity | None = Field(default=None, exclude_if=lambda value: value is None)
    tool: ToolIdentity | None = Field(default=None, exclude_if=lambda value: value is None)
    facts: dict[str, Any]

    @model_validator(mode="after")
    def _facts_match(self) -> ObservationRecord:
        parse_evidence_id(self.evidence)
        kind = identity_kind(self.evidence)
        if [name for name in _IDENTITY_NOUNS if getattr(self, name) is not None] != [kind]:
            raise ValueError(f"a {self.evidence} record identifies {_IDENTITY_NOUNS[kind]} ({kind}) and nothing else")
        if self.tool is not None and self.tool.placement != TOOL_PLACEMENTS[self.evidence]:
            raise ValueError(f"a {self.evidence} record is taken at {TOOL_PLACEMENTS[self.evidence]}")
        shape = _FACTS.get(self.evidence)
        if shape is not None:
            shape.model_validate(self.facts)
        return self


def tool_records_error(records: Sequence[ObservationRecord], *, run_ids: Sequence[str] | None, complete: bool) -> str | None:
    """Check available run bindings even after salvage. Fixtures have no external run order."""
    turns = dict(enumerate(run_ids or (), 1))
    runs = {run: turn for turn, run in turns.items()}
    if len(turns) != len(runs):
        return "duplicate run in the run order"
    attempts: dict[ToolIdentity, list[int]] = {}
    for record in records:
        tool = record.tool
        assert tool is not None
        run, turn = tool.run_id, tool.turn
        if complete and (run is None or turn is None):
            return "a complete tool record must identify its run and turn"
        if run_ids is not None and ((run is not None and run not in runs) or (turn is not None and turn not in turns)):
            return "tool run and turn outside the trial"
        if run and turn and (runs.setdefault(run, turn) != turn or turns.setdefault(turn, run) != run):
            return "inconsistent tool run and turn"
        if not complete:
            continue
        if tool.response_id is None:
            return "a complete tool record must identify its response"
        if record.facts.get("result") == "message" and record.facts["messages"][0]["tool_call_id"] != tool.tool_call_id:
            return "the returned message has a different tool_call_id"
        attempts.setdefault(tool.attempt_key(), []).append(tool.attempt)
    # Attempts are assigned on entry, records are written on return.
    if any(sorted(group) != list(range(1, len(group) + 1)) for group in attempts.values()):
        return "tool attempts must start at 1 without gaps or duplicates"
    return None


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _content_text(content: Any) -> str:
    return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)


def _blocks(content: Any) -> list[str]:
    """The text blocks of a message content in order. A string is one block."""
    if isinstance(content, str):
        return [content]
    if isinstance(content, Sequence):
        return [item.get("text", "") if isinstance(item, Mapping) else str(item) for item in content]
    return [_content_text(content)]


def system_digest(contents: Iterable[Any]) -> tuple[str | None, int]:
    """Ordered digest of every system block with generated ids replaced, and the block count."""
    blocks = [GENERATED_ID.sub(ID_PLACEHOLDER, block) for content in contents for block in _blocks(content)]
    if not blocks:
        return None, 0
    return sha256_text(json.dumps(blocks, ensure_ascii=False)), len(blocks)


def _role(message: Any) -> str:
    return str(getattr(message, "type", None) or (message.get("role") if isinstance(message, Mapping) else "unknown"))


def _content(message: Any) -> Any:
    return getattr(message, "content", None) if not isinstance(message, Mapping) else message.get("content")


def _call_ids(message: Any) -> tuple[str, ...]:
    calls = getattr(message, "tool_calls", None) or []
    ids = [str(call.get("id")) for call in calls if isinstance(call, Mapping) and call.get("id")]
    tool_call_id = getattr(message, "tool_call_id", None)
    if tool_call_id:
        ids.append(str(tool_call_id))
    return tuple(ids)


def _token_split(messages: Sequence[Any], system: list[Any], counter: Callable[[list[Any]], int]) -> dict[str, int]:
    head = 0
    while head < len(messages) and _role(messages[head]) == "system":
        head += 1
    tail = next((index for index in range(len(messages) - 1, head - 1, -1) if _role(messages[index]) in ("human", "user")), len(messages))
    parts = {"system": [*system, *messages[:head]], "history": list(messages[head:tail]), "protected": list(messages[tail:])}
    split = {name: counter(part) if part else 0 for name, part in parts.items()}
    return {**split, "total": counter([*system, *messages]) if (system or messages) else 0}


def model_request_facts(
    messages: Sequence[Any],
    *,
    system: Iterable[Any] = (),
    tools: Sequence[Any] = (),
    markers: Mapping[str, str] | None = None,
    system_messages: Sequence[Any] = (),
    token_counter: Callable[[list[Any]], int] | None = None,
) -> ModelRequestFacts:
    """Digest a model request into ``model_requests.v1`` facts. No content leaves this function.

    ``system`` is the system content a request carries outside ``messages``
    (LangChain's ``ModelRequest.system_message``); system messages inside
    ``messages`` count too, in order. ``markers`` maps a marker name to a
    literal substring whose occurrences are counted over the whole request.
    ``token_counter`` (for example LangChain's ``count_tokens_approximately``)
    adds the token split; it is applied to ``system_messages`` (the system
    message objects) and ``messages``, so it counts what a trimming guard counts.
    """
    system_contents = [*system, *(_content(message) for message in messages if _role(message) == "system")]
    digest, blocks = system_digest(system_contents)
    facts = []
    texts = [_content_text(content) for content in system_contents]
    for index, message in enumerate(messages):
        text = _content_text(_content(message))
        texts.append(text)
        facts.append(MessageFact(index=index, role=_role(message), chars=len(text), sha256=sha256_text(text), tool_call_ids=_call_ids(message)))
    names = []
    for tool in tools:
        name = tool.get("name") if isinstance(tool, Mapping) else getattr(tool, "name", None)
        if isinstance(tool, Mapping) and name is None and isinstance(tool.get("function"), Mapping):
            name = tool["function"].get("name")
        names.append(str(name))
    counted = {name: sum(text.count(literal) for text in texts) for name, literal in sorted((markers or {}).items())}
    tokens = _token_split(messages, list(system_messages), token_counter) if token_counter is not None else None
    return ModelRequestFacts(messages=tuple(facts), system_sha256=digest, system_blocks=blocks, tools_sha256=sha256_text(json.dumps(sorted(names))), tool_names=tuple(sorted(names)), markers=counted, tokens=tokens)


def _tool_message_fact(message: Any) -> ToolMessageFact:
    if isinstance(message, Mapping):
        # LangGraph accepts message dictionaries inside Command updates.
        kwargs = {**message, **message.get("additional_kwargs", {})}
        message_id, call_id, name = message.get("id"), message["tool_call_id"], message.get("name")
        content, status = message["content"] or "", kwargs.get("status", "success")
    else:
        kwargs = message.additional_kwargs or {}
        message_id, call_id, name = message.id, message.tool_call_id, message.name
        content, status = message.content, message.status
    # Read as they are: a stamp or a trail of another shape fails validation
    # and becomes a gap. It must not read as a result without one.
    stamp = kwargs.get("deerflow_tool_meta")
    if stamp is not None:
        stamp = ToolStamp(status=stamp["status"], error_type=stamp.get("error_type"), source=stamp.get("source"))
    trail = kwargs.get("deerflow_tool_transforms", [])
    # Never consume an iterator belonging to the caller.
    if not isinstance(trail, list) or not all(isinstance(item, dict) for item in trail):
        raise ValueError("a tool transform trail must be a list of objects")
    transforms = tuple(ToolTransform(kind=item["kind"], by=item.get("by"), version=item.get("version"), source_sha256=item.get("source_sha256")) for item in trail)
    return ToolMessageFact(
        message_id=message_id,
        tool_call_id=call_id,
        name=name,
        chars=len(_content_text(content)),
        content_sha256=canonical_sha256(content),
        status=status,
        stamp=stamp,
        transforms=transforms,
    )


def _command_messages(command: Any) -> list[Any] | None:
    """The messages in a ``Command``'s update, or ``None`` when the update cannot be read."""
    update = command.update
    if update is None:
        return []
    if isinstance(update, Mapping):
        found = [update["messages"]] if "messages" in update else []
    elif isinstance(update, (list, tuple)) and all(isinstance(item, tuple) and len(item) == 2 for item in update):
        found = [value for key, value in update if key == "messages"]
    else:
        return None
    return [message for value in found for message in (value if isinstance(value, list) else [value])]


def tool_result_facts(result: Any) -> ToolResultFacts:
    """Digest what a tool call returned. No content leaves this function.

    A tool returns a ``ToolMessage``, or a ``Command`` whose update can hold
    several, or a list of both. Types are told apart by their shape, because
    this module imports no model SDK.
    """
    listed = isinstance(result, list)
    messages: list[Any] = []
    for item in result if listed else [result]:
        if _role(item) == "tool" and hasattr(item, "tool_call_id"):
            messages.append(item)
        elif hasattr(item, "update") and hasattr(item, "goto"):
            held = _command_messages(item)
            if held is None:
                return ToolResultFacts(outcome="returned", result="other")
            messages.extend(held)
        else:
            return ToolResultFacts(outcome="returned", result="other")
    kind = "list" if listed else "message" if messages and messages[0] is result else "command"
    tools = [message for message in messages if (message.get("role", message.get("type")) if isinstance(message, Mapping) else _role(message)) == "tool"]
    return ToolResultFacts(outcome="returned", result=kind, messages=tuple(_tool_message_fact(message) for message in tools), other_messages=len(messages) - len(tools))
