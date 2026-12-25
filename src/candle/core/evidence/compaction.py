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

from bisect import bisect_right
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
_MAX_ASSIGNMENT_STEPS = 100_000


class _Issuer(NamedTuple):
    response_id: str | None
    order: tuple[int, int]
    lead: bool


class _Message(NamedTuple):
    run_id: str
    kind: str
    digest: str
    message_id: str | None
    order: tuple[int, int]
    call_id: str | None
    response_id: str | None
    lead: bool
    can_link: bool


class _Journal(BaseModel):
    """The same immutable positions are shared by all passes."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    messages: tuple[_Message, ...] = ()


class CompactionPass(BaseModel):
    """One completed summarization pass as the run journal recorded it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    thread_id: str | None = None
    # ``None`` when the entry does not carry the count.
    summarized_message_count: int | None = None
    before: int = 0
    journal: _Journal = _Journal()

    def eligible(self, position: int) -> bool:
        message = self.journal.messages[position]
        return position < self.before or (message.kind == _REQUEST_EVENT and message.run_id == self.run_id)

    @property
    def candidates(self) -> tuple[str, ...]:
        """Journal order, including later requests of this run. Only legacy checks need this list."""
        return tuple(message.digest for i, message in enumerate(self.journal.messages) if self.eligible(i))


class CompactionSources(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # In journal order.
    passes: tuple[CompactionPass, ...] = ()
    journal: _Journal = _Journal()
    # Message id and canonical content hash of each message still in state.
    remaining: tuple[tuple[str | None, str], ...] = ()
    # The canonical hash of the state's ``summary_text``; ``None`` when the state holds none.
    summary_sha256: str | None = None
    # Why the sources cannot establish a count. Empty when they can.
    unreadable: tuple[str, ...] = ()

    @property
    def message_hashes(self) -> tuple[str, ...]:
        return tuple(message.digest for message in self.journal.messages)

    @property
    def remaining_hashes(self) -> tuple[str, ...]:
        return tuple(digest for _, digest in self.remaining)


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


def _message_id(message: Mapping[str, Any]) -> str | None:
    value = message.get("id")
    return value if isinstance(value, str) and value else None


def compaction_sources(events: Iterable[Mapping[str, Any]] | None, state: Mapping[str, Any] | None) -> CompactionSources:
    """What the trial's run events and conversation state say about its compactions.

    ``events`` is the content of ``events.jsonl`` in order and ``state`` the
    content of ``state.json``; pass ``None`` for a file the trial lacks.
    """
    unreadable = []
    found: list[dict[str, Any]] = []
    messages: list[_Message] = []
    # A call id belongs to its most recent issuing response within the run.
    issuers: dict[tuple[str, str], _Issuer | None] = {}
    if events is None:
        unreadable.append("the run events are missing")
    else:
        for index, event in enumerate(events):
            kind = event.get("event_type")
            if not isinstance(kind, str) or not kind:
                unreadable.append("the run journal contains an invalid event type")
                break
            content = event.get("content")
            if not isinstance(content, Mapping):
                continue
            run_id = str(event.get("run_id") or "")
            if kind in _MESSAGE_EVENTS:
                metadata = event["metadata"] if isinstance(event.get("metadata"), Mapping) else {}
                lead = all(metadata.get(key) in (None, "lead_agent") for key in ("caller", "caller_category"))
                identifier = _message_id(content)
                if kind == "llm.ai.response" and isinstance(calls := content.get("tool_calls"), list):
                    ids = [_message_id(call) if isinstance(call, Mapping) else None for call in calls]
                    counts = Counter(ids)
                    for offset, key in enumerate(ids):
                        if key:
                            issuers[run_id, key] = _Issuer(identifier, (index, offset), lead) if counts[key] == 1 else None
                if "content" not in content or str(metadata.get("caller") or "").startswith("middleware:"):
                    continue
                call_id = content["tool_call_id"] if kind == "llm.tool.result" and isinstance(content.get("tool_call_id"), str) else None
                issuer = issuers.get((run_id, call_id)) if call_id else None
                # A response comes before its results, even when the journal writes those out of order.
                can_link = lead and issuer is not None and issuer.lead
                order = issuer.order if can_link else (index, -1)
                messages.append(_Message(run_id, kind, canonical_sha256(content["content"]), identifier, order, call_id, issuer.response_id if issuer else None, lead, can_link))
            if kind != _JOURNAL_EVENT or content.get("action") != _JOURNAL_ACTION:
                continue
            changes = content.get("changes")
            thread = event.get("thread_id")
            count = _count(changes.get("summarized_message_count")) if isinstance(changes, Mapping) else None
            found.append({"run_id": run_id, "thread_id": str(thread) if thread else None, "summarized_message_count": count, "before": len(messages)})
    journal = _Journal(messages=tuple(messages))
    passes = tuple(CompactionPass(**item, journal=journal) for item in found)
    summary = None
    remaining = ()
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
            remaining = tuple((_message_id(message), canonical_sha256(message["content"])) for message in held)
    return CompactionSources(passes=passes, journal=journal, remaining=remaining, summary_sha256=summary, unreadable=tuple(unreadable))


def _visible_hashes(sources: CompactionSources, records: Sequence[ObservationRecord]) -> dict[int, str]:
    """One alternative per journal position. A command can return messages for several calls."""
    by_id = {}
    by_call = {}
    for position, tool in enumerate(sources.journal.messages):
        if tool.call_id is None:
            continue
        if tool.message_id:
            by_id.setdefault((tool.run_id, tool.message_id), []).append(position)
        if tool.response_id:
            by_call.setdefault((tool.run_id, tool.response_id, tool.call_id), []).append(position)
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
            position = found[0]
            tool = sources.journal.messages[position]
            if not tool.can_link or tool.call_id != call_id or (tool.response_id and tool.response_id != identity.response_id):
                continue
            matches.setdefault(position, []).append(message["content_sha256"])
    return {position: hashes[0] for position, hashes in matches.items() if len(hashes) == 1}


def _assignment_problem(sources: CompactionSources, alternatives: dict[int, str], removed: list[tuple[int, str]]) -> str | None:
    """Assign distinct journal positions to the sources of every pass and the retained messages."""
    messages = sources.journal.messages
    candidates: dict[str, list[int]] = {}
    journal_ids = Counter(m.message_id for m in messages)
    state_ids = Counter(key for key, _ in sources.remaining)
    reserved = {key for key, count in state_ids.items() if key and count == journal_ids[key] == 1}
    # Sources arrive in pass order. Keep the last deadline for each hash and every
    # run whose own request may arrive after that deadline.
    deadlines = {digest: sources.passes[batch].before for batch, digest in removed}
    requests = {(sources.passes[batch].run_id, digest) for batch, digest in removed}
    competing = set()
    for i, message in enumerate(messages):
        if not message.lead or message.message_id in reserved:
            continue
        hashes = {message.digest, alternatives.get(i, message.digest)}
        for digest in hashes:
            candidates.setdefault(digest, []).append(i)
            if i < deadlines.get(digest, 0) or (message.kind == _REQUEST_EVENT and (message.run_id, digest) in requests):
                competing.update(hashes)
    # An injected state copy matters only if it could occupy a source's position,
    # or push another copy onto one. Follow the hashes that share a position.
    copies = [digest for key, digest in sources.remaining if key not in reserved]
    pending = competing.intersection(copies)
    linked = set(pending)
    while pending:
        shared = {digest for i in candidates[pending.pop()] for digest in (messages[i].digest, alternatives.get(i, messages[i].digest))}
        pending |= shared.intersection(copies) - linked
        linked |= pending
    wanted: list[tuple[int | None, str]] = [*removed, *((None, digest) for digest in copies if digest in linked)]

    def order(position: int) -> tuple[int, int]:
        return messages[position].order

    # Try equal parallel results in call order first, even if they finished in reverse.
    for positions in candidates.values():
        if len(positions) > 1:
            positions.sort(key=order)
    occupied = set()
    selected: list[int] = []
    choices = []
    steps = 0
    # Keep an iterator at each depth so a later conflict can undo an earlier choice.
    while len(selected) < len(wanted):
        depth = len(selected)
        batch, digest = wanted[depth]
        positions = candidates.get(digest, ())
        if len(choices) == depth:
            start = 0
            if batch is not None and depth and wanted[depth - 1][0] == batch:
                start = bisect_right(positions, order(selected[-1]), key=order)
            choices.append(iter(range(start, len(positions))))
        for index in choices[-1]:
            position = positions[index]
            steps += 1
            if steps > _MAX_ASSIGNMENT_STEPS:
                return "too many equal messages to tell apart"
            if position in occupied or (batch is not None and not sources.passes[batch].eligible(position)):
                continue
            selected.append(position)
            occupied.add(position)
            break
        else:
            choices.pop()
            if not selected:
                return "the journal cannot match every source in order before its pass without reusing a message or taking one still in state"
            occupied.remove(selected.pop())
    return None


def reconcile_compactions(records: Sequence[ObservationRecord], sources: CompactionSources, *, visible: Sequence[ObservationRecord] = ()) -> CompactionReconciliation:
    """Compare the observer's records, in order, with what the sources establish."""
    if sources.unreadable:
        return CompactionReconciliation(expected=None, unconfirmed=sources.unreadable)
    expected = len(sources.passes)
    reasons = []
    alternatives = _visible_hashes(sources, visible) if visible else {}
    wanted: list[tuple[int, str]] = []
    named: Counter[str] = Counter()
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
        if alternatives:
            wanted.extend((index - 1, digest) for digest in facts.source_content_hashes)
            continue
        # Keep the journal-only order and count checks for seals without visible results.
        rest = iter(journal.candidates)
        for digest in facts.source_content_hashes:
            if digest not in rest:
                reasons.append(f"record {index} names sources that are not, in order, messages the run journal holds before its pass")
                break
            named[digest] += 1
    if wanted:
        if problem := _assignment_problem(sources, alternatives, wanted):
            reasons.append(problem)
    elif named:
        held = Counter(sources.message_hashes)
        remaining = Counter(sources.remaining_hashes)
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
