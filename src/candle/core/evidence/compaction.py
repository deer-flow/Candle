"""Whether a trial's compaction records are complete, judged by sources apart from the observer.

The host reports a compaction to an observer through a dispatch that it never
awaits. An observer that received nothing therefore proves nothing: the
dispatch can be late, lost or cancelled, and the trial still ends cleanly. The
count of records is confirmed only against what the trial keeps by other
means:

- the run journal writes one ``summary_result`` entry for each completed
  summarization pass, before the host dispatches the compaction;
- the conversation state holds the summary the last pass produced;
- the journal fixes each message's position. A complete visible tool record
  can give that same position a second content hash after middleware;
- the conversation state holds the messages that no compaction removed.

``compaction_sources`` reads them from a trial's events and state.
``reconcile_compactions`` compares the records with them and says what count
the sources establish and why the records are not confirmed, if they are not.
A record with the right count and wrong facts is unconfirmed too. Its source
hashes must match, in order, journal entries written before its pass or
its own run's requests. Across all records a journal message is
named once at most, and never while the state still holds it. This confirms
that each source is a message the conversation lost. It cannot confirm which
pass removed a message when a trial has several compactions, or when something
else removed messages too. The kept count and the transform fields have no
second source and are the observer's report.
The trial worker uses the result to write the manifest entry, and offline
verification derives it again from the sealed files, so a manifest cannot
claim more than its own trial supports.

The journal entry is telemetry that the host writes on a best-effort basis.
When it is absent, the count is unconfirmed. It is never read as zero while
the state holds a summary.

``event_ownership_problems`` binds each record to the trial by the host's own
identifiers. A record is never attributed by its content hashes.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict

from .contract import canonical_sha256
from .records import CompactionFacts, ObservationRecord

EVIDENCE = "context_compaction.v1"
VISIBLE = "tool_visible_results.v1"

# The sources a manifest entry can name in ``basis``. Each can be derived
# again from a sealed file of the trial.
SUMMARY_RESULT = "run_events.v1:summary_result"
SUMMARY_TEXT = "conversation_state.v1:summary_text"

_JOURNAL_EVENT = "middleware:summarize"
_JOURNAL_ACTION = "summary_result"
# The journal entries that hold one message of the conversation each.
_MESSAGE_EVENTS = frozenset({"llm.human.input", "llm.ai.response", "llm.tool.result"})
# A run's request can reach the journal after the pass that removed it.
_REQUEST_EVENT = "llm.human.input"


class CompactionPass(BaseModel):
    """One completed summarization pass as the run journal recorded it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    thread_id: str | None = None
    # ``None`` when the entry does not carry the count.
    summarized_message_count: int | None = None
    # The hashes of the journal messages this pass can have removed, in journal
    # order: each message written before it, then the later requests of its run.
    candidates: tuple[str, ...] = ()
    # Later requests appended to candidates cannot name tool results.
    before: int = 0


class _JournalTool(NamedTuple):
    position: int
    run_id: str
    response_id: str | None
    call_id: str
    message_id: str | None


class CompactionSources(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # In journal order.
    passes: tuple[CompactionPass, ...] = ()
    # The canonical hash of each conversation message the journal holds, in journal order.
    message_hashes: tuple[str, ...] = ()
    tools: tuple[_JournalTool, ...] = ()
    remaining_ids: frozenset[str] = frozenset()
    # Journal position and state hash for a tool message with a unique id on both sides.
    linked_tools: tuple[tuple[int, str], ...] = ()
    # The canonical hash of each message the conversation state still holds.
    remaining_hashes: tuple[str, ...] = ()
    # The canonical hash of the state's ``summary_text``; ``None`` when the state holds none.
    summary_sha256: str | None = None
    # Why the sources cannot establish a count. Empty when they can.
    unreadable: tuple[str, ...] = ()


class CompactionReconciliation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # The record count the sources establish; ``None`` when they cannot.
    expected: int | None
    basis: tuple[str, ...] = ()
    # Why the records are not confirmed complete. Empty when they are.
    unconfirmed: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return self.expected is not None and not self.unconfirmed


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def compaction_sources(events: Iterable[Mapping[str, Any]] | None, state: Mapping[str, Any] | None) -> CompactionSources:
    """What the trial's run events and conversation state say about its compactions.

    ``events`` is the content of ``events.jsonl`` in order and ``state`` the
    content of ``state.json``; pass ``None`` for a file the trial lacks.
    """
    unreadable = []
    found: list[dict[str, Any]] = []
    # ``(run, event type, hash)`` of each conversation message, in journal order.
    messages: list[tuple[str, str, str]] = []
    tools = []
    # A call id belongs to its most recent issuing response within the run.
    issuers: dict[tuple[str, str], str | None] = {}
    if events is None:
        unreadable.append("the run events are missing")
    else:
        for event in events:
            kind = event.get("event_type")
            if not isinstance(kind, str) or not kind:
                unreadable.append("the run journal contains an invalid event type")
                break
            content = event.get("content")
            if not isinstance(content, Mapping):
                continue
            run_id = str(event.get("run_id") or "")
            caller = (event.get("metadata") or {}).get("caller") if isinstance(event.get("metadata"), Mapping) else None
            if kind in _MESSAGE_EVENTS and not str(caller or "").startswith("middleware:"):
                identifier = content.get("id")
                identifier = identifier if isinstance(identifier, str) and identifier else None
                if kind == "llm.ai.response" and isinstance(calls := content.get("tool_calls"), list):
                    ids = Counter(call["id"] for call in calls if isinstance(call, Mapping) and isinstance(call.get("id"), str))
                    for call_id, count in ids.items():
                        issuers[run_id, call_id] = identifier if count == 1 else None
                if "content" not in content:
                    continue
                if kind == "llm.tool.result" and isinstance(call_id := content.get("tool_call_id"), str):
                    tools.append(_JournalTool(len(messages), run_id, issuers.get((run_id, call_id)), call_id, identifier))
                messages.append((run_id, kind, canonical_sha256(content["content"])))
            if kind != _JOURNAL_EVENT or content.get("action") != _JOURNAL_ACTION:
                continue
            changes = content.get("changes")
            thread = event.get("thread_id")
            count = _count(changes.get("summarized_message_count")) if isinstance(changes, Mapping) else None
            found.append({"run_id": run_id, "thread_id": str(thread) if thread else None, "summarized_message_count": count, "before": len(messages)})
    passes = []
    for item in found:
        before = item["before"]
        own_requests = [digest for run_id, kind, digest in messages[before:] if run_id == item["run_id"] and kind == _REQUEST_EVENT]
        passes.append(CompactionPass(**item, candidates=(*(digest for _, _, digest in messages[:before]), *own_requests)))
    summary = None
    remaining: list[str] = []
    remaining_ids = frozenset()
    linked_tools = ()
    if state is None:
        unreadable.append("the conversation state is missing")
    else:
        values = state.get("values")
        values = values if isinstance(values, Mapping) else state
        text = values.get("summary_text")
        summary = canonical_sha256(text) if isinstance(text, str) else None
        held = values.get("messages")
        if not isinstance(held, list) or not all(isinstance(message, Mapping) and "content" in message for message in held):
            unreadable.append("the conversation state has missing or malformed messages")
        else:
            remaining = [canonical_sha256(message["content"]) for message in held]
            ids = [message.get("id") if isinstance(message.get("id"), str) else None for message in held]
            held_ids = Counter(ids)
            tool_ids = Counter(tool.message_id for tool in tools if tool.message_id)
            remaining_ids = frozenset(key for key in held_ids if key)
            positions = {tool.message_id: tool.position for tool in tools if held_ids[tool.message_id] == tool_ids[tool.message_id] == 1}
            linked_tools = tuple((positions[key], digest) for key, digest in zip(ids, remaining, strict=True) if key in positions)
    return CompactionSources(
        passes=tuple(passes),
        message_hashes=tuple(digest for _, _, digest in messages),
        tools=tuple(tools),
        remaining_ids=remaining_ids,
        linked_tools=linked_tools,
        remaining_hashes=tuple(remaining),
        summary_sha256=summary,
        unreadable=tuple(unreadable),
    )


def _visible_hashes(sources: CompactionSources, records: Sequence[ObservationRecord]) -> dict[int, str]:
    """One alternative per journal position. A command can return messages for several calls."""
    by_id = {}
    by_call = {}
    for tool in sources.tools:
        if tool.message_id:
            by_id.setdefault((tool.run_id, tool.message_id), []).append(tool)
        if tool.response_id:
            by_call.setdefault((tool.run_id, tool.response_id, tool.call_id), []).append(tool)
    matches: dict[int, list[str]] = {}
    for record in records:
        identity = record.tool
        if record.evidence != VISIBLE or identity is None or identity.caller != "lead":
            continue
        for message in record.facts.get("messages", ()):
            call_id, message_id = message["tool_call_id"], message["message_id"]
            if message_id is not None:
                found = by_id.get((identity.run_id, message_id), [])
            else:
                found = by_call.get((identity.run_id, identity.response_id, call_id), [])
            if len(found) != 1:
                continue
            tool = found[0]
            if tool.call_id != call_id or (tool.response_id and tool.response_id != identity.response_id):
                continue
            matches.setdefault(tool.position, []).append(message["content_sha256"])
    return {position: hashes[0] for position, hashes in matches.items() if len(hashes) == 1 and hashes[0] != sources.message_hashes[position]}


def reconcile_compactions(records: Sequence[ObservationRecord], sources: CompactionSources, *, visible: Sequence[ObservationRecord] = ()) -> CompactionReconciliation:
    """Compare the observer's records, in order, with what the sources establish."""
    if sources.unreadable:
        return CompactionReconciliation(expected=None, unconfirmed=sources.unreadable)
    expected = len(sources.passes)
    reasons = []
    named: Counter[str] = Counter()
    alternatives = _visible_hashes(sources, visible) if visible else {}
    remaining = Counter(sources.remaining_hashes)
    # A retained tool result with a unique id rules out only its own position.
    # An unlinked copy still makes every matching visible hash ambiguous.
    unlinked = remaining - Counter(digest for _, digest in sources.linked_tools)
    # Count a linked preview or refusal under its journal hash, just as for removed messages.
    for position, digest in sources.linked_tools:
        if alternatives.get(position) == digest:
            remaining[digest] -= 1
            remaining[sources.message_hashes[position]] += 1
    used = {tool.position for tool in sources.tools if tool.message_id in sources.remaining_ids or alternatives.get(tool.position) in unlinked}
    visible_hashes = set(alternatives.values())
    if len(records) != expected:
        reasons.append(f"the run journal reports {expected} completed compaction passes and the observer recorded {len(records)}")
    for index, (record, journal) in enumerate(zip(records, sources.passes), start=1):
        if record.event is None or record.event.run_id != journal.run_id:
            reasons.append(f"record {index} names another run than compaction pass {index} of the run journal")
            continue
        facts = CompactionFacts.model_validate(record.facts)
        counted = facts.compacted_message_count
        if journal.summarized_message_count is not None and counted != journal.summarized_message_count:
            reasons.append(f"record {index} counts {counted} compacted messages and the run journal counts {journal.summarized_message_count}")
        rest = enumerate(journal.candidates)
        for digest in facts.source_content_hashes:
            for position, original in rest:
                # A plain result can have the same hash as another result's visible text.
                if position < journal.before and (position in alternatives or original in visible_hashes):
                    if position in used or digest not in (original, alternatives.get(position)):
                        continue
                    used.add(position)
                elif digest != original:
                    continue
                named[original] += 1
                break
            else:
                reasons.append(f"record {index} names sources that are not, in order, messages the run journal holds before its pass")
                break
    # A removed message is gone from the state, and one journal message is removed once.
    # A state message the journal never recorded counts too, so its twin among the sources is unconfirmed.
    held = Counter(sources.message_hashes)
    surplus = sum(max(0, count + remaining[digest] - held[digest]) for digest, count in named.items() if held[digest])
    if surplus:
        reasons.append(f"the records name {surplus} sources that the conversation state still holds or that are named twice")
    if expected == 0:
        if sources.summary_sha256 is not None:
            reasons.append("the conversation state holds a summary and the run journal reports no compaction pass")
    elif sources.summary_sha256 is None:
        reasons.append("the run journal reports a compaction pass and the conversation state holds no summary")
    elif len(records) == expected and CompactionFacts.model_validate(records[-1].facts).output_content_hash != sources.summary_sha256:
        reasons.append("the last record's output hash is not the hash of the summary in the conversation state")
    return CompactionReconciliation(expected=expected, basis=(SUMMARY_RESULT, SUMMARY_TEXT), unconfirmed=tuple(reasons))


def event_ownership_problems(records: Sequence[ObservationRecord], *, run_ids: Sequence[str], thread_id: str | None, turns_required: bool = True) -> list[str]:
    """Why event records do not belong to the trial with these runs and this thread, or ``[]``.

    ``run_ids`` is the trial's runs in turn order. ``turns_required`` is false
    for records of a collector that never closed, which filled in no turn.
    """
    problems = []
    position = 0
    for index, record in enumerate(records, start=1):
        event = record.event
        if event is None:
            problems.append(f"record {index} identifies no host event")
            continue
        if event.run_id not in run_ids:
            problems.append(f"record {index} names a run that is not one of the trial's")
            continue
        turn = list(run_ids).index(event.run_id) + 1
        if event.turn is not None and event.turn != turn or event.turn is None and turns_required:
            problems.append(f"record {index} does not place its run at turn {turn}")
        if thread_id is not None and event.thread_id != thread_id:
            problems.append(f"record {index} names another thread than the trial's")
        if event.caller == "lead" and event.host_task_id != event.run_id:
            problems.append(f"record {index} names a host task that is not its lead run")
        if turn < position:
            problems.append(f"record {index} is out of run order")
        position = max(position, turn)
    return problems
