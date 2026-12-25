"""Gateway extension and endpoint model. Loaded only after selecting the subject."""

from __future__ import annotations

import threading
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from deerflow_extension_api import EXTENSION_TASK_STORE_KEY, AgentScope, MiddlewarePlacement, Placement, TaskInfo
from langchain.agents.middleware import AgentMiddleware
from langchain_openai import ChatOpenAI

from candle.adapters.deerflow import compaction, tool_results
from candle.chp.dialects import Message, canonical, digest
from candle.chp.peer import Sender
from candle.runtime import collector
from candle.runtime.scripted_model import _summary_markers

from .translate import COUNTER, TOOL_TAPS

PLUGIN = "candle.hosts.deerflow.observe:install"
CURRENT: ContextVar[tuple[str, str, int] | None] = ContextVar("decision", default=None)
PARTITIONS: ContextVar[dict | None] = ContextVar("partitions", default=None)


class Capture:
    """The observer callbacks share one append-only journal across threads."""

    def __init__(self, native: Path, send: Sender, taps: tuple[str, ...], markers: dict[str, str]):
        self.send, self.taps, self.markers = send, taps, markers
        self.path = native / "observations" / "callbacks.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.decisions = Counter()
        self.attempts = Counter()
        self.pending = set()
        self.subtasks = set()
        self.run = None

    def lose(self, tap, reason):
        if tap in self.taps:
            self.send.watch(tap)
            self.send.lose(tap, reason)

    def append(self, evidence, **row):
        with self.lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(canonical({"evidence": evidence, **row}) + "\n")

    @contextmanager
    def decision(self, actor, run):
        with self.lock:
            self.decisions[run, actor] += 1
            n = self.decisions[run, actor]
            self.append("decision", actor=actor, run_id=run, facts={"n": n, "edge": "open"})
        token = CURRENT.set((run, actor, n))
        counter = PARTITIONS.set(None)
        try:
            yield
        finally:
            PARTITIONS.reset(counter)
            CURRENT.reset(token)
            self.append("decision", actor=actor, run_id=run, facts={"n": n, "edge": "close"})

    # The existing tool and compaction observers use this part of the collector interface.
    def register(self, identity):
        # Mounts are checked on the served app and the actual descriptor.
        pass

    def note_gap(self, evidence, reason):
        self.lose(TOOL_TAPS.get(evidence, "context.rewrite"), reason)

    def open_tool_call(self, evidence, tool):
        with self.lock:
            if not tool.run_id or not tool.response_id:
                raise ValueError("unidentified tool attempt")
            key = tool.attempt_key()
            self.attempts[key] += 1
            tool = tool.model_copy(update={"attempt": self.attempts[key]})
            self.append(evidence, tool=tool.model_dump())
            self.pending.add((evidence, tool))
            return tool

    def record_tool(self, evidence, provider, tool, facts):
        with self.lock:
            if facts.get("result") == "other":
                self.lose(TOOL_TAPS[evidence], "unrecognized tool result")
            else:
                self.append(evidence, tool=tool.model_dump(), facts=facts)
            self.pending.remove((evidence, tool))

    def record_event(self, evidence, provider, event, facts):
        self.append(evidence, event=event.model_dump(), facts=facts)

    async def on_task_start(self, app_store, task_store, info):
        if info.kind == "lead":
            self.run = info.run_id
        else:
            self.subtasks.add(info.task_id)
            self._actor(info, "start")

    async def on_task_stop(self, app_store, task_store, info, outcome):
        if info.kind == "subagent":
            self._actor(info, "end")
            self.subtasks.discard(info.task_id)

    def _actor(self, info, edge):
        self.append("actor", run_id=info.run_id, facts={"edge": edge, "who": _sub(info), "parent": "main", "task": info.task_id})

    def contribute_middlewares(self, app_store, ctx):
        return (MiddlewarePlacement(Boundary(self, ctx.scope), Placement.MODEL_LOGICAL),)


def _sub(info):
    return f"sub:{info.agent_name}#{info.task_id}"


class Boundary(AgentMiddleware):
    def __init__(self, capture, scope):
        self.capture, self.scope = capture, scope

    def enter(self, request):
        ctx = request.runtime.context
        if self.scope == AgentScope.SUBAGENT:
            info = ctx[EXTENSION_TASK_STORE_KEY].get(TaskInfo)
            return self.capture.decision(_sub(info), info.run_id)
        return self.capture.decision("main", ctx["run_id"])

    def wrap_model_call(self, request, handler):
        with self.enter(request):
            return handler(request)

    async def awrap_model_call(self, request, handler):
        with self.enter(request):
            return await handler(request)


def install(registry, config):
    capture = collector.active()
    registry.middlewares(capture)
    registry.task_lifecycle(capture)
    registry.context_compaction_observer(compaction.CompactionObserver(compaction.descriptor()))


def plugins():
    return [
        {"use": PLUGIN, "required": True},
        *(
            {"use": f"candle.adapters.deerflow.tool_results:install_{side}", "required": True, "config": {"identity": descriptor.identity()}}
            for side, descriptor in (("raw", tool_results.raw_descriptor()), ("visible", tool_results.visible_descriptor()))
        ),
    ]


def _partitions(guard, request):
    messages = list(request.messages)
    system = [request.system_message] if request.system_message is not None else []
    head = 0
    while head < len(messages) and messages[head].type == "system":
        head += 1
    tail = next((i for i in range(len(messages) - 1, head - 1, -1) if messages[i].type in ("human", "user")), len(messages))

    def count(part):
        return guard._token_counter(part) if part else 0

    tools = guard._count_tools(list(request.tools or []))
    # Scaling depends on the messages counted together. Never add the partitions to infer a total.
    return {
        "system": count(system + messages[:head]),
        "history": count(messages[head:tail]),
        "protected": count(messages[tail:]),
        "total": count(system + messages),
        "tools": tools,
        "guard_total": count(system) + count(messages) + tools,
    }


def observe_budget(capture):
    from deerflow.agents.middlewares.context_budget_middleware import ContextBudgetMiddleware

    bound = ContextBudgetMiddleware.bound_request

    def measured(self, request):
        result = bound(self, request)
        try:
            ctx = request.runtime.context
            current = CURRENT.get()
            if current and current[1] == "main" and self.release_policy_parameters()["token_counter"] == COUNTER:
                PARTITIONS.set(_partitions(self, request))
            if not ctx.get("is_subagent") and (budget := self._budget_for(request)) is not None:
                window = self._max_input_tokens or request.model.profile["max_input_tokens"]
                capture.append("budget", run_id=ctx["run_id"], facts={"basis": "observed", "budget": budget, "window": window, "reserve": self._output_reserve_tokens, "before": len(request.messages), "after": len(result.messages)})
        except Exception as error:
            capture.lose("context.budget", type(error).__name__)
        return result

    ContextBudgetMiddleware.bound_request = measured


def _record(message):
    from deerflow.utils.messages import FramedUserText

    # Keep the native transform trail even when ChatOpenAI drops additional_kwargs.
    data = message.model_dump(mode="json", include={"id", "type", "content", "tool_calls", "tool_call_id", "name", "status"})
    data["additional_kwargs"] = {k: v for k, v in message.additional_kwargs.items() if k in {"deerflow_tool_transforms", "deerflow_tool_meta", "hide_from_ui"}}
    if isinstance(message.content, FramedUserText):
        data["framed_from"] = message.content.original
    return data


@contextmanager
def _stamp(messages, manager, kwargs):
    capture = collector.active()
    tags = manager.tags or ()
    system = next((tag for tag in tags if tag.startswith("middleware:")), None)
    sub = next((tag for tag in tags if tag.startswith("subagent:")), None)
    if system:
        actor = "system:compaction" if system == "middleware:summarize" else "system:" + system.split(":", 1)[1]
        with capture.decision(actor, capture.run):
            yield from _request(capture, messages, manager, kwargs)
    else:
        current = CURRENT.get()
        if not current or (sub and not current[1].startswith("sub:" + sub.split(":", 1)[1] + "#")):
            raise RuntimeError("missing matching logical decision")
        yield from _request(capture, messages, manager, kwargs)


def _request(capture, messages, manager, kwargs):
    run, actor, n = CURRENT.get()
    call = f"{run}/{actor}/{n}"
    with capture.lock:
        capture.attempts[call] += 1
        attempt = capture.attempts[call]
    kwargs["extra_headers"] = {**kwargs.get("extra_headers", {}), "x-chp-actor": actor, "x-chp-call": call}
    tools = sorted((tool.get("function") or tool)["name"] for tool in kwargs.get("tools", []))
    texts = [Message(m.type, m.content).text for m in messages]
    facts = {"n": n, "attempt": attempt, "call": call, "tools": tools, "messages": [_record(m) for m in messages], "markers": {k: sum(t.count(v) for t in texts) for k, v in capture.markers.items()}}
    if tokens := PARTITIONS.get():
        facts.update(tokens=tokens, counter=COUNTER)
    if actor == "system:compaction" and len(messages) == 1 and isinstance(messages[0].content, str):
        facts["summary"] = {"input_sha256": digest(texts[0]), "markers": _summary_markers(texts[0], capture.markers)}
    manager_id = str(manager.run_id)
    capture.append("request", run_id=run, actor=actor, manager=manager_id, facts=facts)
    try:
        yield
    except Exception as error:
        capture.append("failure", run_id=run, actor=actor, manager=manager_id, facts={"error_type": type(error).__name__, "error_status_code": getattr(error, "status_code", None), "code": getattr(error, "code", None)})
        raise


class EndpointChat(ChatOpenAI):
    """Both streaming and ordinary generation pass here with their run manager."""

    def _generate_with_cache(self, messages, stop=None, run_manager=None, **kwargs: Any):
        with _stamp(messages, run_manager, kwargs):
            return super()._generate_with_cache(messages, stop=stop, run_manager=run_manager, **kwargs)

    async def _agenerate_with_cache(self, messages, stop=None, run_manager=None, **kwargs: Any):
        with _stamp(messages, run_manager, kwargs):
            return await super()._agenerate_with_cache(messages, stop=stop, run_manager=run_manager, **kwargs)
