"""Cross-check the witnesses independently of which checks the task selected."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from typing import Literal

from candle.chp import evidence
from candle.chp.archive import Trial, sha
from candle.chp.dialects import canonical, digest
from candle.chp.measure import charges
from candle.chp.schema import Fact, Message, Shape

type Status = Literal["agree", "conflict", "unknown"]


class Result(Shape):
    rule: str
    fields: dict[str, Status]
    detail: str = ""


def _status(ok: bool | None) -> Status:
    return "unknown" if ok is None else "agree" if ok else "conflict"


def _result(rule: str, detail="", **fields) -> Result:
    return Result(rule=rule, fields={k: _status(v) for k, v in fields.items()}, detail=detail)


def _closed(t: Trial, tap: str) -> bool:
    finish = t.live.finish
    return bool(finish and tap in finish.taps and not finish.taps[tap].lost)


def seal(t: Trial) -> Result:
    members = {name: sha(data) for name, data in t.data.items()} == t.seal.files
    identity = t.seal.slot == t.record.slot and t.seal.slot in t.plan.schedule and t.seal.execution_id == t.plan.execution_id == t.record.execution_id and t.seal.plan_sha256 == t.plan.sha256 == t.record.plan_sha256
    changed = [name for name in t.record.redacted if name != "host.log"]
    return _result("seal", "graded bytes redacted" if changed else "", members=members, identity=identity, redacted=not changed)


def stream(t: Trial) -> Result:
    finish = t.live.finish
    counts = Counter(f.tap for f in t.facts)
    closures = None
    if finish:
        closures = set(finish.taps) == set(t.cell.job.taps) and not counts.keys() - finish.taps.keys()
        for name, receipt in finish.taps.items():
            closures &= receipt.opened == receipt.written + receipt.lost and receipt.written == counts[name]
    turns = {turn.number: turn for turn in t.record.turns}
    timed = True
    for w in t.wire:
        turn = turns.get(w.row["turn"])
        if turn and w.row["outcome"] != "refused":
            timed &= turn.started_ms <= 1000 * w.row["at"] <= turn.ended_ms
    return _result(
        "stream",
        clock=timed,
        k=all(i == f.k for i, f in enumerate(t.facts, 1)),
        facts=finish and finish.facts == len(t.facts),
        facts_sha256=finish and finish.facts_sha256 == t.live.fact_digest,
        closures=closures,
        wire=all(i == w.row["seq"] for i, w in enumerate(t.wire, 1)),
        order=all(a.at_ms <= b.at_ms for a, b in zip(t.frames, t.frames[1:])),
    )


def runs(t: Trial) -> Result:
    ends = t.tap("run.end")
    turns = t.record.turns
    replies = t.live.turns
    ids = tuple(turn.run for turn in turns)
    ownership = all(f.run is None or t.run(f.turn) == f.run for f in t.facts)
    ownership &= all(0 <= f.turn <= len(turns) for f in t.facts)
    ownership &= all(1 <= w.row["turn"] <= len(turns) for w in t.wire)
    finals = t.tap("thread.final", "main")
    ownership &= len(finals) <= 1 and all(f.turn == len(turns) and bool(ids) and f.run == ids[-1] for f in finals)
    same = len(ends) == len(turns) == len(replies) and len(set(ids)) == len(ids) and None not in ids
    if t.live.finish:
        same &= t.live.finish.runs == ids
    status = stop = True
    for i, (end, turn, (number, reply)) in enumerate(zip(ends, turns, replies), 1):
        same &= end.actor == "main" and end.turn == turn.number == number == i and end.run == turn.run == reply.run
        status &= end.body.status == turn.status == reply.status
        stop &= end.body.stop == turn.stop == reply.stop
    # Is the stop the host reports, or leaves out, the one its provider reported?
    cut = {w.row["turn"] for w in t.wire if w.served and w.served.get("finish") == "length"}
    told = t.plan.source == "scripted" or all(w.served.get("finish") for w in t.wire if w.served)
    finish = told and all(end.turn not in cut or end.body.stop is not None and end.body.stop.kind == "limit" for end in ends)
    state_id = None
    if ends and len(finals) == 1:
        terminal, final = ends[-1].body.state_id, finals[0].body.state_id
        if terminal is not None and final is not None:
            state_id = bool(terminal.strip()) and terminal == final and ends[-1].run == finals[0].run
    return _result("runs", runs=same and bool(turns), status=status if ends else None, stop=stop if ends else None, ownership=ownership, state_id=state_id, finish=finish if ends and finish else None)


def assembly(t: Trial) -> Result:
    built = t.tap("assembly", "main")
    fingerprint = [f.turn for f in built] == [turn.number for turn in t.record.turns] and all(f.body.fingerprint == t.cell.fingerprint for f in built)
    extra = set()
    tools = schemas = None
    sent = evidence.requests(t)
    for f in built:
        if f.body.tools is None:
            continue
        names = {tool.name: tool.sha256 for tool in f.body.tools}
        for r in sent:
            if r.actor == "main" and r.turn == f.turn:
                offered = dict(zip(r.tools, r.tool_sha256))
                extra.update(names.keys() - offered.keys())
                tools = tools is not False and offered.keys() <= names.keys()
                schemas = schemas is not False and names == offered
    # A host may describe a tool in its own form, so another digest proves no lie. It earns nothing either.
    return _result("assembly", f"assembled but not offered {sorted(extra)}" if extra else "", fingerprint=fingerprint, tools=tools, schemas=schemas or None)


def access(t: Trial) -> Result:
    """Check every offer, including retries and auxiliary requests, independently of assembly."""
    allowed = t.plan.experiment.tools
    tools = None
    outside = set()
    if allowed is not None:
        for entry in t.wire:
            if entry.request:
                outside.update(set(entry.request.tool_names) - set(allowed))
        if outside or t.wire and all(entry.tools_known for entry in t.wire):
            tools = not outside
    expected = t.cell.preview.assembly
    skills = None
    built = [f for f in t.tap("assembly") if f.actor == "main" or f.body.skills is not None]
    if expected.skills is not None and built:
        skills = all(f.body.skills == expected.skills and f.body.policies.get("skill_trees") == expected.policies.get("skill_trees") for f in built)
        skills &= all(f.body.name in expected.skills and f.body.sha256 == expected.skills[f.body.name] for f in t.tap("skill.activation"))
    return _result("access", f"unplanned offers {sorted(outside)}" if outside else "", tools=tools, skills=skills)


def _shape(m):
    return m.role, tuple(call.id for call in m.calls), m.call_id


def requests(t: Trial) -> Result:
    tap = "model.request"
    if tap not in t.cell.job.taps:
        return _result("requests", messages=None, tools=None, attempts=None)
    host = t.tap(tap)
    declared = t.plan.manifest.tap(tap)
    tracks, stamps = defaultdict(deque), defaultdict(deque)
    for f in host:
        tracks[f.turn, f.actor].append(f)
        stamps[f.turn, f.actor, f.body.call].append(f)
    consumed = set()
    attempts = messages = tools = content = True
    numbered = True
    positions = {r.seq: r for r in evidence.requests(t)}
    for w in t.wire:
        r = positions.get(w.row["seq"])
        if not r or (declared and r.actor.split(":")[0] not in declared.scope):
            continue
        stamp = w.row.get("claimed_call")
        candidates = stamps[r.turn, r.actor, stamp] if stamp else tracks[r.turn, r.actor]
        while candidates and candidates[0].k in consumed:
            candidates.popleft()
        if not candidates:
            attempts = False
            continue
        f = candidates.popleft()
        consumed.add(f.k)
        b = f.body
        numbered &= b.attempt is not None and b.n is not None
        attempts &= b.attempt in (None, r.attempt) and b.n in (None, r.decision)
        messages &= list(map(_shape, b.messages)) == list(map(_shape, w.request.messages))
        content &= [m.sha256 for m in b.messages] == [m.sha256 for m in w.request.messages]
        content &= all((x.name, x.args_sha256) in ((y.name, digest(y.args)), (y.name, None)) for m, n in zip(b.messages, w.request.messages) for x, y in zip(m.calls, n.calls))
        if b.tools is None:
            tools = None if tools is not False else False
        elif tuple(sorted(b.tools)) != r.tools:
            tools = False
    attempts &= len(consumed) == len(host)
    if not attempts and len(consumed) != max(len(host), len(positions)):
        messages = None if messages else False
        tools = None if tools is not False else False
    # A host may hold content in another form than it sends. A difference proves no lie, but then the text is only its own word.
    fields = {"content": True if content and messages and consumed else None}
    if any(f.body.tokens for f in host):
        counter = declared and declared.params.get("counter")
        fields["tokens"] = None if isinstance(counter, str) and counter.strip() else False
    return _result("requests", messages=messages, tools=tools, attempts=attempts if numbered or not attempts else None, **fields)


def answers(t: Trial) -> Result:
    reports = defaultdict(deque)
    for f in t.tap("model.answer"):
        if f.actor == "main" or f.actor.startswith("system:"):
            reports[f.turn, f.actor].append(f.body)
    messages = calls = True
    for w in t.wire:
        actor = w.row["actor"]
        if not w.served or (actor != "main" and not actor.startswith("system:")):
            continue
        queue = reports[w.row["turn"], actor]
        if not queue:
            messages = False
            continue
        answer = queue.popleft()
        m = answer.message
        messages &= m.role == "assistant" and m.sha256 == w.served["text_sha256"]
        if answer.call and w.row.get("claimed_call"):
            calls &= answer.call == w.row["claimed_call"]
        issued = w.served["calls"]
        calls &= len(m.calls) == len(issued) and all((a.id, a.name) == (b["id"], b["name"]) and a.args_sha256 in (None, b["args_sha256"]) for a, b in zip(m.calls, issued))
    return _result("answers", messages=messages and not any(reports.values()), calls=calls)


def before(a: Fact, b: Fact) -> bool | None:
    if a.turn != b.turn:
        return a.turn < b.turn
    if a.tap == b.tap:
        return a.k < b.k
    if a.src and b.src and a.src.file == b.src.file and a.src.line and b.src.line:
        # One native line can hold several facts. They were read from it in order.
        return (a.src.line, a.k) < (b.src.line, b.k)
    return None


def _issuers(t: Trial):
    """Match repeated ids by response, then occurrence within an actor and run."""
    issued = {}
    options = defaultdict(list)
    journal = defaultdict(list)
    for f in t.tap("model.answer"):
        msg = f.body.message
        for offset, call in enumerate(msg.calls):
            key = (f.run, f.actor, msg.id, call.id)
            options[f.run, f.actor, call.id].append((key, f))
            issued[key] = (f, offset) if key not in issued else None
    for f in t.tap("conversation"):
        m = f.body.message
        if m.role == "tool":
            choices = options[f.run, f.actor, m.call_id]
            prior = [key for key, answer in choices if before(answer, f)]
            possible = [key for key, answer in choices if before(answer, f) is not False]
            key = prior[-1] if prior else next((key for key in possible if key not in journal), possible[-1] if possible else None)
            journal[key].append(f)
    return issued, journal


def _edited(m: Message, original: str) -> bool:
    return any(e.source_sha256 == original for e in m.edits)


def _became(witnesses, old: str, new: str) -> bool:
    """Do these messages declare the edit, or the chain of edits, that turned one text into the other?

    The caller names the witnesses, because providers reuse call ids: an edit of a later result says nothing about an earlier one.
    """
    made = defaultdict(set)
    for m in witnesses:
        made[m.sha256].update(e.source_sha256 for e in m.edits if e.source_sha256)

    def reaches(start: str, goal: str) -> bool:
        pending, seen = [start], set()
        while pending:
            sha = pending.pop()
            if sha == goal:
                return True
            if sha not in seen:
                seen.add(sha)
                pending.extend(made[sha])
        return False

    return reaches(new, old) or reaches(old, new)


def _reported(t: Trial, w, call: str, sha: str) -> list[Message]:
    """The tool message of this one request as the host reported it, with the edits it declares."""
    stamp = w.row.get("claimed_call")
    reports = [f for f in t.tap("model.request", w.row["actor"]) if f.turn == w.row["turn"] and stamp in (None, f.body.call)]
    return [m for f in reports for m in f.body.messages if (m.call_id, m.sha256) == (call, sha)]


def _copied(t: Trial, m, seq: int, times: int) -> bool:
    """A summarizer reads the main agent's history. Is this tool result one that the main agent had by then?"""
    had = [f.body.message for f in t.tap("conversation", "main") if f.body.message.role == "tool" and f.body.message.call_id == m.call_id][:times]
    had += [r for f in t.tap("tool.visible", "main") for r in f.body.results if r.call_id == m.call_id][:times]
    known = {x.sha256 for x in had}
    known.update(x.sha256 for w in t.wire if w.row["actor"] == "main" and w.row["seq"] < seq and w.request for x in w.request.messages if x.role == "tool" and x.call_id == m.call_id)
    return m.sha256 in known or any(_became(had, sha, m.sha256) for sha in known)


def _journaled(t: Trial) -> bool:
    """Was every message of the journal sent as the journal has it? A host may hold another text; then the journal is only its word."""
    sent = defaultdict(set)
    for w in t.wire:
        for m in w.request.messages if w.request else ():
            sent[w.row["actor"], m.role, m.call_id].add(m.sha256)
    for f in t.tap("model.request"):
        for m in f.body.messages:
            if m.sha256 in sent[f.actor, m.role, m.call_id]:
                sent[f.actor, m.role, m.call_id].update(e.source_sha256 for e in m.edits if e.source_sha256)
    facts = t.tap("conversation")
    return bool(facts) and all(f.body.message.sha256 in sent[f.actor, f.body.message.role, f.body.message.call_id] for f in facts)


def tools(t: Trial) -> Result:
    issued, journal = _issuers(t)
    served = Counter((t.run(w.row["turn"]), w.row["actor"], c["id"]) for w in t.wire if w.served for c in w.served["calls"])
    calls = None not in issued.values() and None not in journal
    claimed = Counter((rid, actor, call) for rid, actor, _, call in issued)
    calls &= claimed <= served
    results = all(len(group) == 1 for group in journal.values())
    attempts = True
    visible, unproven = True, False
    leaves = defaultdict(dict)
    for tap in ("tool.raw", "tool.visible"):
        opened = set()
        numbers = Counter()
        for f in t.tap(tap):
            b = f.body
            key = (f.run, f.actor, b.response, b.call)
            calls &= key in issued and issued[key] is not None and before(issued[key][0], f) is not False
            if b.edge == "enter":
                numbers[key] += 1
                attempts &= b.attempt == numbers[key] and key not in opened
                opened.add(key)
                continue
            attempts &= key in opened and b.attempt == numbers[key]
            opened.discard(key)
            results &= len(b.results) <= 1 and all(m.role == "tool" and m.call_id == b.call for m in b.results)
            leaves[tap][key] = b
        attempts &= not opened
        if _closed(t, tap):
            attempts &= journal.keys() <= leaves[tap].keys()
    for key, b in leaves["tool.visible"].items():
        if b.results:
            results &= bool(journal.get(key))
            for f in journal.get(key, ()):
                m = f.body.message
                visible &= m.sha256 == b.results[0].sha256 or _edited(m, b.results[0].sha256) or _edited(b.results[0], m.sha256)
    # Compare the newest occurrence. An older turn can reuse the same call id.
    tracks = defaultdict(list)
    earlier = defaultdict(Counter)
    for w in t.wire:
        actor = w.row["actor"]
        if w.request:
            tracks[actor].append(w)
            carried = Counter(m.call_id for m in w.request.messages if m.role == "tool")
            foreign = carried - earlier[actor] if actor != "main" else Counter()
            if foreign:
                calls &= foreign.keys() <= earlier["main"].keys()
                results &= foreign <= earlier["main"] and all(_copied(t, m, w.row["seq"], earlier["main"][m.call_id]) for m in w.request.messages if m.role == "tool" and m.call_id in foreign)
            else:
                calls &= carried.keys() <= earlier[actor].keys()
                results &= carried <= earlier[actor]
        if w.served:
            earlier[actor].update(c["id"] for c in w.served["calls"])
    for actor, track in tracks.items():
        responses = defaultdict(deque)
        for f in t.tap("model.answer", actor):
            responses[f.run].append(f.body.message)
        for i, w in enumerate(track):
            if not w.served:
                continue
            rid = t.run(w.row["turn"])
            answer = responses[rid].popleft() if responses[rid] else None
            if i + 1 == len(track) or answer is None:
                continue
            following = track[i + 1].request
            for ref in w.served["calls"]:
                key = (rid, actor, answer.id, ref["id"])
                leave = leaves["tool.visible"].get(key)
                shown = leave.results if leave else tuple(f.body.message for f in journal.get(key, ()))
                matches = [m for m in following.messages if m.role == "tool" and m.call_id == ref["id"]]
                if not shown or not matches:
                    if matches and _closed(t, "conversation"):
                        results = False
                    if shown and not matches and not any(shown[0].sha256 in f.body.removed for f in t.tap("context.rewrite", actor)):
                        visible = False
                    continue
                m = matches[-1]
                sent = _reported(t, track[i + 1], ref["id"], m.sha256)
                if shown[0].sha256 != m.sha256 and not _became([*shown, *(f.body.message for f in journal.get(key, ())), *sent], shown[0].sha256, m.sha256):
                    # An edit of the sent text that does not name its source is declared, and still unproven.
                    if any(x.edits and all(e.source_sha256 is None for e in x.edits) for x in sent):
                        unproven = True
                    else:
                        visible = False
    return _result(
        "tools",
        calls=calls,
        results=results,
        attempts=attempts if t.tap("tool.raw") or t.tap("tool.visible") or not attempts else None,
        visible=False if not visible else True if journal and not unproven else None,
        journal=_journaled(t) or None,
    )


_MAX_STEPS = 100_000


def _said(m) -> str:
    """What a message says. A text sent as a string and the same text sent as parts say the same."""
    return digest([m.role, m.sha256, [[call.name, call.args, call.id] for call in m.calls], m.call_id])


def _preserved(old, new, allowed: Counter, originals: dict[int, str]) -> bool | None:
    """Find an ordered embedding. Equal messages may compete for a deletion."""
    positions = defaultdict(list)
    for i, m in enumerate(new):
        positions[_said(m)].append(i)

    shapes = [(_said(m), m.sha256) for m in old]
    pending = [(0, 0, None, False)]
    steps = 0
    while pending:
        i, start, key, restore = pending.pop()
        if restore:
            allowed[key] += 1
            continue
        if key:
            if not allowed[key]:
                continue
            allowed[key] -= 1
            pending.append((0, 0, key, True))
        if i == len(old):
            return True
        steps += 1
        if steps > _MAX_STEPS:
            return None
        shape, content = shapes[i]
        candidates = positions[shape]
        pos = bisect_left(candidates, start)
        if pos < len(candidates):
            pending.append((i + 1, candidates[pos] + 1, None, False))
        for h in (content, originals.get(i)):
            if h and allowed[h]:
                pending.append((i + 1, start, h, False))
    return False


def _moved(old, new, allowed: Counter, originals: dict[int, str]) -> bool | None:
    """The same question without the order. Sorted by shape, equal messages are neighbours, so an ordered embedding is one of the whole set."""
    order = sorted(range(len(old)), key=lambda i: _said(old[i]))
    places = {i: originals[source] for i, source in enumerate(order) if source in originals}
    return _preserved([old[i] for i in order], sorted(new, key=_said), allowed, places)


def _windows(t: Trial):
    main = [w for w in t.wire if w.row["actor"] == "main" and w.request]
    # Some journals are sent at finish. Use journal order when it includes
    # request boundaries, else use the summary call or a matching disappearance.
    by_turn = defaultdict(list)
    for i, w in enumerate(main):
        by_turn[w.row["turn"]].append(i)
    requests = defaultdict(list)
    for f in t.tap("model.request", "main"):
        requests[f.turn].append(f)
    summaries = defaultdict(deque)
    for w in t.wire:
        if w.row["actor"] == "system:compaction" and w.served:
            summaries[w.row["turn"]].append(w.row["seq"])
    windows = defaultdict(list)
    for f in t.facts:
        if f.tap != "context.rewrite" and (f.actor != "main" or not any(m.edits for m in _edits(f))):
            continue
        candidates = by_turn[f.turn]
        if not candidates:
            continue
        if f.tap == "context.rewrite" and summaries[f.turn]:
            seq = summaries[f.turn].popleft()
            index = next((i for i in candidates if main[i].row["seq"] > seq), candidates[-1] + 1)
        elif len(requests[f.turn]) == len(candidates) and all(before(r, f) is not None for r in requests[f.turn]):
            index = candidates[0] + sum(before(r, f) for r in requests[f.turn])
        else:
            keys = set(f.body.removed) if f.tap == "context.rewrite" else {e.source_sha256 for m in _edits(f) for e in m.edits}
            index = candidates[0]
            for i in candidates:
                if i and keys.intersection(m.sha256 for m in main[i - 1].request.messages) - {m.sha256 for m in main[i].request.messages}:
                    index = i
                    break
        windows[index].append(f)
    offsets = Counter()
    for i, w in enumerate(main):
        turn = w.row["turn"]
        reports = requests[turn]
        originals = {}
        if len(reports) == len(by_turn[turn]):
            report = reports[offsets[turn]].body
            offsets[turn] += 1
            if w.row.get("claimed_call") in (None, report.call):
                sent = [m for m in w.request.messages if m.role != "system"]
                recorded = [m for m in report.messages if m.role != "system"]
                for j, (wire, claim) in enumerate(zip(sent, recorded)):
                    if _shape(wire) == _shape(claim) and wire.sha256 == claim.sha256 and claim.edits and claim.edits[0].source_sha256:
                        originals[j] = claim.edits[0].source_sha256
        yield originals, w, windows[i]


def _edits(f: Fact):
    if f.tap == "model.request":
        return f.body.messages
    if f.tap == "tool.visible":
        return f.body.results
    if f.tap in ("conversation", "model.answer"):
        return (f.body.message,)
    return ()


def _arrived(t: Trial, last, w, previous, current, originals) -> Counter:
    """What joined the history between two requests. The same words may leave with an old message and come back in a new one."""
    seen = {m.call_id for m in previous} | {call.id for m in previous for call in m.calls}
    new = Counter(originals.get(i, m.sha256) for i, m in enumerate(current) if m.call_id and m.call_id not in seen or m.calls and not any(call.id in seen for call in m.calls))
    new.update(x.served["text_sha256"] for x in t.wire if x.row["actor"] == "main" and x.served and not x.served["calls"] and last.row["seq"] <= x.row["seq"] < w.row["seq"])
    new.update(digest(text) for text in t.cell.job.texts[last.row["turn"] : w.row["turn"]])
    return new


def _history(t: Trial):
    previous = None
    retained = True
    intact = True
    detail = []
    prior_sources, prior_fixed, had, last = {}, Counter(), Counter(), None
    for originals, w, facts in _windows(t):
        current = tuple(m for m in w.request.messages if m.role != "system")
        fixed = Counter(m.sha256 for m in w.request.messages if m.role == "system")
        removed = Counter(h for f in facts if f.tap == "context.rewrite" for h in f.body.removed)
        if previous is not None:
            edited = Counter(e.source_sha256 for f in facts for m in _edits(f) for e in m.edits if e.source_sha256)
            ok = _preserved(previous, current, removed + edited, prior_sources)
            if ok is False:
                kept = _moved(previous, current, removed + edited, prior_sources)
                # A host that compacts may write its injected context anew in another place. Nothing left, and it said that it rewrote.
                if kept is not False and any(f.tap == "context.rewrite" for f in facts):
                    ok = kept
                detail.append(f"{'lost' if kept is False else 'moved' if kept else 'undecided'} before request {w.row['seq']}")
            elif ok is None:
                detail.append(f"too many choices before request {w.row['seq']}")
            if ok is not True:
                if intact is not False:
                    intact = ok
            had = prior_fixed + Counter(prior_sources.get(i, m.sha256) for i, m in enumerate(previous)) + _arrived(t, last, w, previous, current, originals)
        elif removed:
            # Nothing was sent before the rewrite. Only the journal says what there was.
            rewrites = [f for f in facts if f.tap == "context.rewrite"]
            had = Counter(f.body.message.sha256 for tap in ("conversation", "model.answer") for f in t.tap(tap, "main") if f.turn == w.row["turn"] or any(before(f, r) for r in rewrites))
        has = fixed + Counter(originals.get(i, m.sha256) for i, m in enumerate(current))
        if any(has[key] > max(0, had[key] - count) for key, count in removed.items()):
            retained = False
        previous, prior_sources, prior_fixed, last = current, originals, fixed, w
    return intact if previous is not None else None, retained, ", ".join(detail)


def history(t: Trial) -> Result:
    intact, _, problem = _history(t)
    return _result("history", problem, history=intact)


@dataclass
class _Source:
    fact: Fact
    order: tuple[Fact, int]
    hashes: set[str]


def _sources(t: Trial):
    issued, journal = _issuers(t)
    order, alternatives = {}, defaultdict(list)
    for key, group in journal.items():
        if len(group) == 1 and issued.get(key):
            order[group[0].k] = issued[key]
    for f in t.tap("tool.visible", "main"):
        b = f.body
        group = journal.get((f.run, f.actor, b.response, b.call), ())
        if len(group) == 1 and len(b.results) == 1 and b.results[0].call_id == b.call:
            msg = group[0].body.message
            if not msg.id or b.results[0].id in (None, msg.id):
                alternatives[group[0].k].append(b.results[0].sha256)
    sources = []
    for f in t.facts:
        if f.actor == "main" and f.tap in ("conversation", "model.answer"):
            hashes = {f.body.message.sha256}
            if len(alternatives[f.k]) == 1:
                hashes.update(alternatives[f.k])
            sources.append(_Source(f, order.get(f.k, (f, -1)), hashes))
    return sources


def _either(sources: list[_Source], removed, remaining) -> bool | None:
    """Results of one answer are listed in the order they were asked for or in the order they came back, not in a mix of both."""
    answers = []
    for finished in (False, True):
        answers.append(_assign(sources, removed, remaining, finished))
        if answers[-1]:
            return True
    return None if None in answers else False


def _assign(sources: list[_Source], removed, remaining, finished: bool) -> bool | None:
    """Reserve unique survivors, then assign all other copies without reuse."""
    source_ids = Counter(s.fact.body.message.id for s in sources)
    final_ids = Counter(m.id for m in remaining)
    reserved = {key for key, count in final_ids.items() if key and count == source_ids[key] == 1}
    candidates = defaultdict(list)
    for i, source in enumerate(sources):
        if source.fact.body.message.id not in reserved:
            for h in source.hashes:
                candidates[h].append(i)
    # Retained copies can share a source through its alternative visible hash.
    linked = {h for _, h in removed}
    pending = list(linked)
    while pending:
        for pos in candidates[pending.pop()]:
            for h in sources[pos].hashes - linked:
                linked.add(h)
                pending.append(h)
    wanted = [*removed, *((None, m.sha256) for m in remaining if m.id not in reserved and m.sha256 in linked)]
    choices, selected, occupied = [], [], set()
    steps = 0
    while len(selected) < len(wanted):
        depth = len(selected)
        batch, h = wanted[depth]
        if len(choices) == depth:
            choices.append(iter(candidates[h]))
        for i in choices[-1]:
            steps += 1
            if steps > _MAX_STEPS:
                return None
            if i in occupied:
                continue
            if batch:
                f = sources[i].fact
                if before(f, batch) is False:
                    continue
                # Across taps, arrival order says nothing about event order.
                current, offset = sources[i].order
                valid = True
                for j in range(depth - 1, -1, -1):
                    if wanted[j][0] is not batch:
                        break
                    anchor, earlier = sources[selected[j]].order
                    swapped = before(sources[selected[j]].fact, f) is False if finished else earlier >= offset
                    if (anchor is current and swapped) or (anchor is not current and before(current, anchor)):
                        valid = False
                        break
                    if current.tap == anchor.tap:
                        break
                if not valid:
                    continue
            selected.append(i)
            occupied.add(i)
            break
        else:
            choices.pop()
            if not selected:
                return False
            occupied.remove(selected.pop())
    return True


def rewrites(t: Trial) -> Result:
    rewrites = t.tap("context.rewrite")
    passes = t.tap("context.pass")
    finals = t.tap("thread.final", "main")
    final = finals[0].body if len(finals) == 1 else None
    counts = len(rewrites) == len(passes) and all((r.turn, r.run) == (p.turn, p.run) and p.body.removed in (None, len(r.body.removed)) for r, p in zip(rewrites, passes))
    expected, uncertain = Counter(), set()
    for p in passes:
        if not p.body.cached:
            expected[p.turn] += p.body.calls or 1
            if p.body.calls is None:
                uncertain.add(p.turn)
    served = Counter(w.row["turn"] for w in t.wire if w.row["actor"] == "system:compaction" and w.served)
    closed = all(_closed(t, tap) for tap in ("context.pass", "context.rewrite"))
    calls = expected == served if _closed(t, "context.pass") else None
    if calls is False and not (expected - served) and (served - expected).keys() <= uncertain:
        calls = None  # a pass was made and took more calls than one; the host does not say how many
    summary = None
    if final and final.summary_known:
        summary = final.summary_sha256 == (rewrites[-1].body.inserted_sha256 if rewrites else None)
    elif len(finals) > 1 or not finals and _closed(t, "thread.final"):
        summary = False
    sources = _sources(t)
    removed = [(p, h) for r, p in zip(rewrites, passes) for h in r.body.removed]
    intact, wire_ok, _ = _history(t)
    found = _either(sources, removed, ())
    retained = _either(sources, removed, final.messages) if final and found else None
    if not wire_ok:
        retained = False
    if not rewrites and not passes:
        clean = len(t.tap("run.end")) == len(t.task.turns) and t.record.outcome == "completed" and all(f.body.status == "completed" and not f.body.stop for f in t.tap("run.end"))
        if not clean or intact is not True or not _closed(t, "run.end") or runs(t).fields["runs"] != "agree":
            found = None
    if not _closed(t, "thread.final") and summary is True:
        summary = None
    budgets = {}
    for f in t.tap("context.budget"):
        if None not in (f.body.before, f.body.after):
            budgets.setdefault((f.turn, f.run), []).append(f.body)
    kept, gone = bool(rewrites) and counts, 0
    for r in rewrites:
        # Either the host counted the messages around the pass elsewhere, or every message before it is in the journal, in a known order.
        gone += len(r.body.removed)
        prior = [before(source.fact, r) for source in sources]
        counts_around = budgets.get((r.turn, r.run))
        if counts_around:
            kept &= any(b.before - len(r.body.removed) == r.body.kept and b.after - r.body.kept in (0, 1) for b in counts_around)
        else:
            kept &= None not in prior and sum(prior) - gone == r.body.kept
    return _result("rewrites", passes=counts if closed else None, calls=calls, sources=found if closed else None, retained=retained if closed else None, summary=summary if _closed(t, "context.rewrite") else None, kept=kept or None)


def usage(t: Trial) -> Result:
    costs = charges(t.facts, t.wire, {turn.number: turn.run for turn in t.record.turns})
    fields = {}
    for name in ("input", "output", "total", "calls", "main", "sub", "system", "cache_read"):
        fields[name] = False if name in costs.conflicts else None if name in costs.unknown or not t.tap("run.end") else True
    return _result("usage", **fields)


def delivery(t: Trial) -> Result:
    final = t.cuts.get("final.json")
    if not final or "delivery" not in t.cell.job.taps:
        return _result("delivery", presented=None)
    return _result("delivery", presented=all(path in final.files for f in t.tap("delivery") for path in f.body.presented))


def script(t: Trial) -> Result:
    faults = bool(t.record.script_faults)
    if t.plan.source == "live":
        return _result("script", fault=not faults and not any(w.row["outcome"] == "fault" for w in t.wire), unplayed=None)
    steps = Counter()
    attempts = Counter()
    last = {}
    answered = Counter()
    for w in t.wire:
        row = w.row
        turn, actor = row["turn"], row["actor"]
        if row["outcome"] in ("refused", "fault"):
            faults |= row["outcome"] == "fault"
            continue
        position = {"track": actor}
        if actor == "main":
            key = row.get("claimed_call") or row["input_sha256"]
            if turn not in last or last[turn] != key and answered[turn] == steps[turn]:
                steps[turn] += 1
            attempts[turn, steps[turn]] += 1
            last[turn] = key
            position.update(turn=turn, step=steps[turn], attempt=attempts[turn, steps[turn]])
            if row["outcome"] == "answered":
                answered[turn] = steps[turn]
        faults |= position != row.get("script")
    unplayed = any(turn.unplayed for turn in t.record.turns)
    # Every planned turn, also one that never came.
    for number, planned in enumerate(t.cell.job.script, 1):
        unplayed |= answered[number] < len(planned)
        faults |= steps[number] > len(planned)
    return _result("script", fault=not faults, unplayed=not unplayed)


def cuts(t: Trial) -> Result:
    final = t.cuts.get("final.json")
    inventory = {name[6:]: sha for name, sha in t.seal.files.items() if name.startswith("files/")}
    snapshots = {name: sha for name, sha in t.seal.files.items() if name.startswith("snapshots/")}
    observed = {}
    released = {}
    before_ok = after_ok = snapshots_ok = True
    expected_cuts = {"final.json"}
    for turn, task_turn in zip(t.record.turns, t.task.turns):
        before, after = (f"{turn.number}-{when}.json" for when in ("before", "after"))
        expected_cuts.update((before, after))
        for name, when in ((before, "before"), (after, "after")):
            cut = t.cuts.get(name)
            if when == "after":
                staged = {f"inputs/{p}": t.plan.staged.get(f"tasks/{t.cell.task}/files/{p}") for p in task_turn.files}
                after_ok &= staged == turn.released
                released.update(staged)
            inputs = {p: h for p, h in cut.files.items() if p.startswith("inputs/")} if cut else {}
            good = bool(cut and cut.turn == turn.number and cut.when == when and inputs == released)
            if when == "before":
                before_ok &= good
            else:
                after_ok &= good
        observed.update({f"snapshots/{turn.number}/{path}": sha for path, sha in turn.snapshots.items()})
        snapshots_ok &= all(released.get(path, sha) == sha for path, sha in turn.snapshots.items()) and not released.keys() & set(turn.missing)
        snapshots_ok &= set(task_turn.snapshots) == set(turn.snapshots) | set(turn.missing) and not turn.snapshots.keys() & set(turn.missing)
        end = t.cuts.get(f"{turn.number}-end.json")
        if turn.status is not None:
            expected_cuts.add(f"{turn.number}-end.json")
            after_ok &= bool(end and end.turn == turn.number and end.when == "end" and {p: h for p, h in end.files.items() if p.startswith("inputs/")} == released)
            snapshots_ok &= bool(end) and all(end.files.get(path) == sha for path, sha in turn.snapshots.items()) and not end.files.keys() & set(turn.missing)
    # What the agent left is what gets graded. A file that appears or changes after its last turn was put there by someone else.
    last = t.cuts.get(f"{len(t.record.turns)}-end.json")
    settled = final.files == last.files if final and last else None
    if t.record.outcome == "fault" and not final and not inventory:
        return _result("cuts", before=before_ok, after=after_ok, final=None, inventory=None, snapshots=None, settled=None)
    final_ok = final is not None and final.turn == len(t.record.turns) and final.when == "final" and final.files == inventory and {p: h for p, h in inventory.items() if p.startswith("inputs/")} == released
    return _result("cuts", before=before_ok, after=after_ok, final=final_ok, snapshots=snapshots_ok and snapshots == observed, inventory=expected_cuts == t.cuts.keys(), settled=settled)


def translation(t: Trial) -> Result:
    live = [f for f in t.facts if f.src]
    replay = t.translated
    native = {name[7:]: h for name, h in t.seal.files.items() if name.startswith("native/")}
    files = t.live.finish and t.live.finish.native == native
    if any(f.src.file not in native for f in live):
        files = False
    if not replay or "unsupported" in replay.errors:
        return _result("translation", native=files, facts=None)
    finish = replay.finish
    ok = bool(finish and finish.facts == len(replay.facts) and finish.facts_sha256 == replay.fact_digest and not replay.malformed and not replay.errors)
    ok &= all(i == f.k for i, f in enumerate(replay.facts, 1))

    def rows(facts):
        return [canonical({k: v for k, v in f.model_dump(mode="json").items() if k != "k"}) for f in facts]

    same = rows(live) == rows(replay.facts)
    fields = {"native": files, "facts": same, "stream": ok}
    for tap in sorted({f.tap for f in [*live, *replay.facts]}):
        fields[tap] = ok and files and rows(f for f in live if f.tap == tap) == rows(f for f in replay.facts if f.tap == tap)
    return _result("translation", **fields)


RULES = (seal, stream, runs, assembly, access, requests, answers, tools, history, rewrites, usage, delivery, script, cuts, translation)


def evaluate(trial: Trial) -> tuple[Result, ...]:
    return tuple(rule(trial) for rule in RULES)
