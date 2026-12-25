"""Read a Gateway journal and observer records without loading the subject.

Assemblies are synchronous. Other records settle at Gateway shutdown. Their
ordering is meaningful within a tap, not a clock across the two journals.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from candle.chp import schema as s
from candle.chp.dialects import Message as ChatMessage
from candle.chp.dialects import content_digest, digest

ROOTS = {"inputs": "/mnt/user-data/uploads", "work": "/mnt/user-data/workspace", "deliver": "/mnt/user-data/outputs"}
LEGACY_REQUEST = "deerflow.model_requests/1"
COUNTER = "langchain_core.messages.utils.count_tokens_approximately(args=(), kwargs={'use_usage_metadata_scaling': True})"
ROLES = {"human": "user", "ai": "assistant", "system": "system", "tool": "tool", "user": "user", "assistant": "assistant"}
STATUS = {"success": "completed", "error": "failed", "timeout": "failed", "waiting_for_input": "waiting", "interrupted": "cancelled"}
LIMITS = {"token_capped", "turn_capped", "loop_capped", "recursion_capped", "subagent_limit_capped", "model_length_capped"}
INFRA = {"worker_shutdown", "orphan_recovery", "scheduled_task_orphan_recovered", "model_stream_interrupted"}
TOOL_TAPS = {"tool_raw_results.v1": "tool.raw", "tool_visible_results.v1": "tool.visible"}
Row = dict[str, Any]


def logical(path: str) -> str:
    for key, prefix in ROOTS.items():
        if path.startswith(prefix + "/"):
            return s.logical(key + path[len(prefix) :])
    raise ValueError("unknown sandbox path")


def assembly(record: Row) -> s.Assembly:
    d = record["descriptor"]
    fields = ("namespace", "agent_name", "model_parameters", "thinking_enabled", "reasoning_effort", "deferred_tool_names")
    policies = {**d["effective_policies"], **{k: d[k] for k in fields}}
    if "catalog" in record:
        # The verified catalog's text digests are already in Assembly.skills.
        del policies["skill_catalog_hash"]
        policies["skill_catalog"] = record["catalog"]
    if "skill_trees" in record:
        policies["skill_trees"] = record["skill_trees"]
    return s.Assembly(
        level="effective",
        model=d["effective_model"],
        prompt_sha256=d["base_prompt_hash"],
        tools=tuple(s.ToolDef(name=t["name"], sha256=digest(t), origin=t["source"]) for t in d["tools"]),
        layers=tuple(s.Layer(name=f"{m['name']}@{m['extension']}" if m["extension"] else m["name"], origin=m["extension"] or m["module"], params=m["policy_parameters"]) for m in d["middlewares"]),
        skills=record.get("skills"),
        settings=record.get("settings", {}),
        policies=policies,
        native=d,
    )


def _stamp(meta: Row | None) -> s.Stamp | None:
    return None if meta is None else s.Stamp(status=meta["status"], source=meta.get("source"), error_type=meta.get("error_type"))


def _edits(trail: list[Row]) -> tuple[s.Edit, ...]:
    return tuple(s.Edit(kind=e["kind"], by=e.get("by"), version=e.get("version"), source_sha256=e.get("source_sha256")) for e in trail)


def message(row: Row) -> s.Message:
    content = row["content"]
    role = ROLES[row["type"]]
    extra = row.get("additional_kwargs") or {}
    edits = _edits(extra.get("deerflow_tool_transforms", []))
    if "framed_from" in row:
        edits += (s.Edit(kind="framed_user_input", by="InputSanitizationMiddleware", source_sha256=content_digest(row["framed_from"])),)
    return s.Message(
        role=role,
        sha256=content_digest(content),
        chars=len(ChatMessage(role, content).text),
        id=row.get("id"),
        name=row.get("name"),
        calls=tuple(s.CallRef(id=c["id"], name=c["name"], args_sha256=digest(c["args"]) if "args" in c else None) for c in row.get("tool_calls", [])),
        call_id=row.get("tool_call_id"),
        failed=row["status"] == "error" if row.get("status") is not None else None,
        stamp=_stamp(extra.get("deerflow_tool_meta")),
        edits=edits,
        hidden=extra.get("hide_from_ui", False),
    )


def _tool(row: Row) -> s.ToolBody:
    tool, data = row["tool"], row.get("facts")
    identity = dict(response=tool["response_id"], call=tool["tool_call_id"], attempt=tool["attempt"])
    if data is None:
        return s.ToolBody(edge="enter", **identity)
    results = tuple(
        s.Message(
            role="tool",
            id=m.get("message_id"),
            call_id=m["tool_call_id"],
            name=m.get("name"),
            chars=m["chars"],
            sha256=m["content_sha256"],
            failed=m["status"] == "error" if m.get("status") is not None else None,
            stamp=_stamp(m.get("stamp")),
            edits=_edits(m.get("transforms", [])),
        )
        for m in data.get("messages", [])
    )
    return s.ToolBody(edge="leave", **identity, outcome=data["outcome"], exception=data.get("exception"), results=results, others=data.get("other_messages", 0))


def _observation(row: Row) -> tuple[str, s.Shape]:
    evidence = row["evidence"]
    if evidence in TOOL_TAPS:
        return TOOL_TAPS[evidence], _tool(row)
    f = row["facts"]
    match evidence:
        case "loaded":
            return "loaded", s.Loaded(**{**f, "unloaded": tuple(f["unloaded"])})
        case "context_compaction.v1":
            if len(f["source_content_hashes"]) != f["compacted_message_count"]:
                raise ValueError("inconsistent number of compacted messages")
            return "context.rewrite", s.RewriteBody(transform=f["transform_kind"], version=f["transform_version"], removed=tuple(f["source_content_hashes"]), kept=f["kept_message_count"], inserted_sha256=f["output_content_hash"])
        case "model_requests.v1":
            # These hashes cover rendered text, not canonical JSON content.
            return "note", s.NoteBody(name=LEGACY_REQUEST, data={"call": row["call"], "facts": f})
        case "request":
            tokens = f.get("tokens", {})
            if tokens and f.get("counter") != COUNTER:
                raise ValueError("unknown budgeting counter")
            return "model.request", s.RequestBody(call=f["call"], n=f["n"], attempt=f["attempt"], messages=tuple(message(m) for m in f["messages"]), tools=tuple(f["tools"]), markers=f["markers"], tokens=tokens)
        case "decision":
            return "model.decision", s.DecisionBody(**f)
        case "actor":
            return "actor", s.ActorBody(**f)
        case "budget":
            return "context.budget", s.BudgetBody(**f)
        case "context_budget.v1":
            return "context.budget", s.BudgetBody(
                basis=f["source"],
                window=f.get("window_tokens"),
                reserve=f.get("output_reserve_tokens"),
                system=f.get("system_tokens"),
                budget=f.get("budget_tokens"),
                protected=f.get("protected_tokens"),
                before=f.get("messages_before"),
                after=f.get("messages_after"),
            )
        case _:
            raise ValueError(f"unknown observation {evidence}")


def _issue(meta: Row, *, where: str, retry: str = "unknown", fallback: bool = False) -> s.Issue:
    kind = meta.get("error_type")
    reason = meta.get("error_reason")
    status = meta.get("error_status_code")
    if kind == "ScriptFault" or meta.get("code") == "candle_script_fault":
        cause = "script"
    elif reason == "context_overflow":
        cause = "context"
    elif reason == "empty_response":
        cause = "empty"
    elif kind in {"APIConnectionError", "APITimeoutError", "TimeoutError", "ConnectError", "ReadTimeout"}:
        cause = "transport"
    elif (
        status in {401, 403, 408, 429, 500, 502, 503, 504, 529}
        or kind in {"ScriptedProviderError", "RateLimitError", "AuthenticationError", "InternalServerError"}
        or reason in {"auth", "quota", "burst_rate", "transient", "busy", "admission", "circuit_open"}
    ):
        cause = "provider"
    else:
        cause = "unknown"
    return s.Issue(where=where, cause=cause, code=reason or meta.get("code") or kind or "unknown", http=status, native_type=kind, retry=retry, fallback=fallback)


def run_end(row: Row) -> s.RunEndBody:
    stop = None
    if code := row.get("stop_reason"):
        kind = "limit" if code in LIMITS else "infrastructure" if code in INFRA else "safety" if code == "safety_capped" else "other"
        stop = s.Stop(kind=kind, code=code)
    usage = s.Usage(input=row.get("total_input_tokens"), output=row.get("total_output_tokens"), total=row.get("total_tokens"))
    by_actor = {k: row[v] for k, v in (("main", "lead_agent_tokens"), ("sub", "subagent_tokens"), ("system", "middleware_tokens")) if row.get(v) is not None}
    buckets = row.get("token_usage_by_model")
    missing = sum(b.get("missing_usage_calls", 0) for b in buckets.values()) if buckets else None
    return s.RunEndBody(
        status=STATUS[row["status"]],
        state_id=row.get("checkpoint_id"),
        stop=stop,
        calls=row.get("llm_call_count"),
        usage=usage if usage.model_dump(exclude_none=True) else None,
        by_actor=by_actor or None,
        unmetered=missing,
        issue=_issue(row, where="run") if row.get("error_type") else None,
    )


def _thread(values: Row, state_id: str | None) -> s.ThreadBody:
    messages = values["messages"]
    handles = None
    if "tool_artifacts" in values:
        handles = []
        for item in values["tool_artifacts"]:
            ref = item.get("real_ref")
            if ref and ref.startswith("/mnt/user-data/"):
                ref = logical(ref)
            elif ref and ref.startswith("/"):
                ref = None
            handles.append(s.Handle(handle=item["handle"], tool=item.get("tool_name"), ref=ref))
        handles = tuple(handles)
    summary = values.get("summary_text")
    extra = (messages[-1].get("additional_kwargs") or {}) if messages else {}
    fallback = _issue(extra, where="model", fallback=True) if extra.get("deerflow_error_fallback") is True else None
    return s.ThreadBody(messages=tuple(message(m) for m in messages), summary_sha256=digest(summary) if summary is not None else None, summary_known=True, handles=handles, fallback=fallback, state_id=state_id)


def _actor(caller: str) -> str:
    if caller == "middleware:summarize":
        return "system:compaction"
    if caller.startswith("middleware:"):
        return "system:" + caller.split(":", 1)[1]
    if caller in {"lead_agent", "lead"}:
        return "main"
    raise ValueError("no task identity for model caller")


def _answer(content: Row, meta: Row, request: Row) -> s.AnswerBody:
    numbers = meta.get("usage") or {}
    details = numbers.get("input_token_details") or {}
    usage = s.Usage(
        input=numbers.get("input_tokens", meta.get("input_tokens")),
        output=numbers.get("output_tokens", meta.get("output_tokens")),
        total=numbers.get("total_tokens", meta.get("total_tokens")),
        cache_read=details.get("cache_read", numbers.get("cache_read_input_tokens", meta.get("cache_read_tokens"))),
    )
    summary = (content.get("response_metadata") or {}).get("scripted_summary")
    if prompt := request.get("summary"):
        summary = {**prompt, "output_sha256": content_digest(content["content"])}
    return s.AnswerBody(
        message=message(content), call=request.get("call"), model=meta.get("model"), latency_ms=meta.get("latency_ms"), usage=usage if usage.model_dump(exclude_none=True) else None, summary=s.SummaryReceipt(**summary) if summary else None
    )


def _event(event: Row, request: Row, answered: set[str], calls: int | None) -> tuple[str, s.Shape, str] | None:
    meta = event.get("metadata") or {}
    c = event["content"]
    match event["event_type"]:
        case "llm.human.input" | "llm.tool.result" | "llm.system.input":
            return "conversation", s.ConversationBody(message=message(c)), "main"
        case "llm.ai.response" | "llm.error":
            actor = request.get("actor") or _actor(meta["caller"])
            if event["event_type"] == "llm.ai.response":
                return "model.answer", _answer(c, meta, request), actor
            retry = "recovered" if request.get("call") in answered else "unknown"
            return "issue", _issue({**meta, **request.get("failure", {})}, where="model", retry=retry), actor
        case "run.error":
            return "issue", _issue(meta, where="run"), "main"
        case "run.delivery":
            presented = c["presented_paths"] if "presented_paths" in c else c["paths"]
            produced = tuple(map(logical, c["produced_paths"])) if "produced_paths" in c else None
            return "delivery", s.DeliveryBody(presented=tuple(map(logical, presented)), produced=produced), "main"
        case "middleware:summarize" if c.get("action") == "summary_result":
            changes = c["changes"]
            if changes["summarized_message_count"] > 0:
                return "context.pass", s.PassBody(removed=changes["summarized_message_count"], cached=changes["llm_call_skipped"], calls=calls), "main"
        case "middleware:skill_activation" if c.get("action") == "activate":
            changes = c["changes"]
            return "skill.activation", s.ActivationBody(name=changes["skill_name"], category=changes["category"], sha256=changes.get("content_hash")), "main"
    return None


def _pass_calls(events: list[tuple[s.Src, Row]]) -> dict[int, int]:
    """The journal's call_count counts passes. Count answered chunks between results."""
    counts, pending, previous = {}, defaultdict(int), {}
    for src, event in events:
        run = event["run_id"]
        seq = event.get("seq")
        if type(seq) is not int or seq != previous.get(run, 0) + 1:
            pending[run] = None
        previous[run] = seq if type(seq) is int else 0
        kind = event["event_type"]
        if kind == "run.start" and type(seq) is int:
            pending[run] = 0
        elif kind == "llm.ai.response" and (event.get("metadata") or {}).get("caller") == "middleware:summarize" and pending[run] is not None:
            pending[run] += 1
        elif kind == "middleware:summarize" and event["content"].get("action") == "summary_result":
            if pending[run] and not event["content"]["changes"]["llm_call_skipped"]:
                counts[src.line] = pending[run]
            pending[run] = 0
    return counts


def checkpoint(state: Row, run: Row) -> str | None:
    """Require the store's own ids to agree before attributing a final snapshot."""
    checkpoint_id = state.get("checkpoint_id")
    nested = (state.get("checkpoint") or {}).get("id")
    if nested is not None and checkpoint_id is not None and nested != checkpoint_id:
        raise ValueError("conflicting checkpoint identities")
    if any(value is not None and (not isinstance(value, str) or not value.strip()) for value in (nested, checkpoint_id)):
        raise ValueError("invalid checkpoint identity")
    if state.get("thread_id") is not None and state["thread_id"] != run.get("thread_id"):
        raise ValueError("foreign final thread")
    metadata = state.get("metadata") or {}
    trace = (run.get("metadata") or {}).get("deerflow_trace_id")
    if trace and metadata.get("deerflow_trace_id") not in (None, trace):
        raise ValueError("foreign final trace")
    actual = checkpoint_id or nested
    if actual is not None and run.get("checkpoint_id") not in (None, actual):
        raise ValueError("checkpoint differs from terminal run")
    return actual


def _lines(root: Path, name: str) -> Iterator[tuple[s.Src, Row]]:
    path = root / name
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("linked native record")
    if path.exists():
        with path.open("rb") as stream:
            for n, line in enumerate(stream, 1):
                yield s.Src(file=name, line=n), json.loads(line)


def _projections(run: str, request: Row, edits: dict) -> None:
    # The visible hook sees the unwrapped return. A later middleware wraps
    # it only on the request copy. Require its trail and the original bytes.
    response = None
    for m in request["messages"]:
        if m["type"] == "ai":
            response = m.get("id")
        if m["type"] != "tool" or not response or not m.get("id"):
            continue
        trail = _edits(m.get("additional_kwargs", {}).get("deerflow_tool_transforms", []))
        if not trail or trail[-1].kind != "structured_tool_result":
            continue
        envelope = json.loads(m["content"])
        source = content_digest(envelope["content"])
        if trail[-1].source_sha256 not in (None, source):
            raise ValueError("conflicting tool transform source")
        key = run, response, m["tool_call_id"], m["id"], source
        edits.setdefault(key, trail[-1].model_copy(update={"source_sha256": source}))


def _blocks(rows: Iterator[Row]) -> tuple[dict[str, str], dict[str, str]]:
    """Messages stored as a list of parts.

    DeerFlow and the collector digest the list, the endpoint and the journal compare its text. The first map leads from
    one digest to the other. The second names the stored text of each tool message by its id.
    """
    said, stored = {}, {}
    for m in rows:
        if isinstance(m.get("content"), list):
            said[digest(m["content"])] = content_digest(m["content"])
            if m.get("type") == "tool" and m.get("id"):
                stored[m["id"]] = content_digest(m["content"])
    return said, stored


def _named(messages: tuple[s.Message, ...], said: dict[str, str]) -> tuple[s.Message, ...]:
    return tuple(m.model_copy(update={"sha256": said.get(m.sha256, m.sha256)}) for m in messages)


def _compatible(m: s.Message, stored: dict[str, str]) -> s.Message:
    """ModelContentCompatibilityMiddleware rewrites stored parts in the request view and leaves no trail. The two native records show it."""
    source = stored.get(m.id) if m.role == "tool" and not m.edits else None
    if source in (None, m.sha256):
        return m
    return m.model_copy(update={"edits": (s.Edit(kind="content_compatibility", by="ModelContentCompatibilityMiddleware", source_sha256=source),)})


def _link_edits(run: str, body: s.ToolBody, edits: dict) -> s.ToolBody:
    results = []
    for m in body.results:
        edit = edits.get((run, body.response, body.call, m.id, m.sha256))
        results.append(m.model_copy(update={"edits": (*m.edits, edit)}) if edit else m)
    return body.model_copy(update={"results": tuple(results)})


def translate(native: Path) -> tuple[s.Fact, ...]:
    """Translate live or archived records. No checkout, script or expected values are inputs."""
    if native.is_symlink() or any((native / name).is_symlink() for name in ("runs.json", "assembly.json", "capture.json", "observations", "state.json")):
        raise ValueError("linked native records")
    runs = json.loads((native / "runs.json").read_bytes())
    turns = {r["run_id"]: i for i, r in enumerate(runs, 1)}
    if len(turns) != len(runs):
        raise ValueError("duplicate run")
    config = native / "capture.json"
    selected = set(json.loads(config.read_bytes())["taps"]) if config.exists() else None
    facts = []

    def add(src: s.Src, run: str, tap: str, body: s.Shape, actor: str = "main") -> None:
        if selected is None or tap in selected:
            facts.append(s.Fact(k=len(facts) + 1, tap=tap, body=body, run=run, actor=actor, turn=turns[run], src=src))

    for src, row in _lines(native, "observations/assemblies.jsonl"):
        add(src, row["run_id"], "assembly", assembly(row))
    old = native / "assembly.json"
    if old.exists():
        for run, descriptor in zip(turns, json.loads(old.read_bytes())["descriptors"], strict=True):
            add(s.Src(file=old.name), run, "assembly", assembly({"descriptor": descriptor}))
    events = list(_lines(native, "events.jsonl"))
    said, stored = _blocks(e["content"] for _, e in events if isinstance(e.get("content"), dict))
    requests = defaultdict(dict)
    observations = defaultdict(list)
    edits = {}
    journal = defaultdict(list)
    for path in sorted((native / "observations").glob("*.jsonl")):
        if path.name == "assemblies.jsonl":
            continue
        for src, row in _lines(native, "observations/" + path.name):
            who = row.get("tool") or row.get("event") or row.get("call") or row
            run = who["run_id"]
            if run not in turns or who.get("turn") is not None and who["turn"] != turns[run]:
                raise ValueError("foreign observation turn")
            actor = row.get("actor") or _actor(who.get("caller", "lead"))
            if row["evidence"] == "request":
                if row["manager"] in requests[run]:
                    raise ValueError("duplicate model callback")
                requests[run][row["manager"]] = {**row["facts"], "actor": actor}
                said.update(_blocks(row["facts"]["messages"])[0])
                _projections(run, row["facts"], edits)
            elif row["evidence"] == "failure":
                requests[run][row["manager"]]["failure"] = row["facts"]
                continue
            observations[run].append((src, row, actor))
    # Only a later answer to the same decision can establish recovery.
    answered = defaultdict(set)
    counts = _pass_calls(events)
    for src, event in reversed(events):
        run = event["run_id"]
        if run not in turns:
            raise ValueError("foreign journal run")
        manager = (event.get("metadata") or {}).get("langchain_run_id")
        request = requests[run].get(manager, {})
        if data := _event(event, request, answered[run], counts.get(src.line)):
            journal[run].append((src, data, manager))
            if data[0] == "model.answer" and request:
                answered[run].add(request["call"])

    for row in runs:
        run = row["run_id"]
        # Join the two native streams at LangChain callback ids. Journal
        # order stays intact even when a model failure preceded a retry.
        entries = journal[run]
        entries.reverse()
        positions = {manager: i for i, (_, _, manager) in enumerate(entries) if manager}
        cursor = 0
        for src, obs, actor in observations[run]:
            tap, body = _observation(obs)
            if tap in ("tool.raw", "tool.visible") and body.results:
                body = body.model_copy(update={"results": _named(body.results, said)})
            if tap == "tool.visible":
                body = _link_edits(run, body, edits)
            if tap == "context.rewrite":
                body = body.model_copy(update={"removed": tuple(said.get(sha, sha) for sha in body.removed)})
            if tap == "model.request":
                body = body.model_copy(update={"messages": tuple(_compatible(m, stored) for m in body.messages)})
            add(src, run, tap, body, actor)
            if tap == "model.request":
                while cursor <= positions.get(obs["manager"], -1):
                    origin, event_data, _ = entries[cursor]
                    add(origin, run, *event_data)
                    cursor += 1
        for origin, event_data, _ in entries[cursor:]:
            add(origin, run, *event_data)
        add(s.Src(file="runs.json"), run, "run.end", run_end(row))
    state = native / "state.json"
    if runs and state.exists():
        snapshot = json.loads(state.read_bytes())
        last = runs[-1]
        actual = checkpoint(snapshot, last)
        values = snapshot["values"]
        if values.get("messages") is not None:
            add(s.Src(file="state.json"), last["run_id"], "thread.final", _thread(values, actual))
    return tuple(facts)
