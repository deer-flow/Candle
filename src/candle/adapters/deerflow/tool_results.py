"""Test-only observers of tool results at both ends of the middleware chain.

One module gives two providers, so a plan can ask for either alone:

- ``TOOL_RAW`` records ``tool_raw_results.v1``, next to the tool;
- ``TOOL_VISIBLE`` records ``tool_visible_results.v1``, outside every middleware.

Both pass the request, the result and every exception on unchanged. A failure
while recording is noted as a gap and the call proceeds. Facts are taken
before the result is handed on, because middlewares outside TOOL_RAW stamp the
same message object in place.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from deerflow_extension_api import AgentScope, MiddlewarePlacement, Placement
from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage
from langgraph.errors import GraphBubbleUp

from candle.adapters.deerflow import tool_facts
from candle.core.evidence import ProviderDescriptor, ToolIdentity, ToolResultFacts
from candle.runtime import collector

RAW_EVIDENCE = "tool_raw_results.v1"
VISIBLE_EVIDENCE = "tool_visible_results.v1"
RAW_OBSERVER = "fixture:tool-raw-results"
VISIBLE_OBSERVER = "fixture:tool-visible-results"


def _descriptor(name: str, evidence: str, placement: Placement) -> ProviderDescriptor:
    return ProviderDescriptor(
        name=name,
        version="1",
        kind="observer",
        provides=(evidence,),
        scope=("lead",),
        digest=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        placement=placement.value,
        approved=True,
    )


def raw_descriptor() -> ProviderDescriptor:
    return _descriptor(RAW_OBSERVER, RAW_EVIDENCE, Placement.TOOL_RAW)


def visible_descriptor() -> ProviderDescriptor:
    return _descriptor(VISIBLE_OBSERVER, VISIBLE_EVIDENCE, Placement.TOOL_VISIBLE)


def _run_id(request: Any) -> str | None:
    context = getattr(getattr(request, "runtime", None), "context", None)
    value = context.get("run_id") if isinstance(context, Mapping) else getattr(context, "run_id", None)
    return str(value) if value else None


def _response(request: Any) -> tuple[str | None, bool]:
    """The issuing response and whether the call id is ambiguous within it."""
    state = request.state
    messages = state.get("messages") if isinstance(state, Mapping) else getattr(state, "messages", None)
    for message in reversed(messages or ()):
        if isinstance(message, AIMessage):
            matches = sum(call.get("id") == request.tool_call["id"] for call in message.tool_calls)
            if matches:
                return message.id or None, matches > 1
    return None, False


class ToolResultObserver(AgentMiddleware):
    def __init__(self, provider: ProviderDescriptor) -> None:
        super().__init__()
        self.provider = provider.name
        self.placement = provider.placement
        (self.evidence,) = provider.provides

    def _open(self, request: Any) -> tuple[collector.ObservationCollector, ToolIdentity] | None:
        active = collector.active()
        if active is None:
            return None
        try:
            run_id = _run_id(request)
            response_id, ambiguous = _response(request)
            if ambiguous:
                active.note_gap(self.evidence, "a tool call id occurs twice in one response")
            if run_id is None or response_id is None:
                # Without both, calls that share an id cannot be told apart.
                active.note_gap(self.evidence, "a tool call does not identify its run and response")
            tool = ToolIdentity(run_id=run_id, caller="lead", response_id=response_id, tool_call_id=request.tool_call["id"], attempt=1, placement=self.placement)
            return active, active.open_tool_call(self.evidence, tool)
        except Exception as error:  # noqa: BLE001 - an observer never fails the call it observes
            active.note_gap(self.evidence, f"tool observer failed: {type(error).__name__}")
            return None

    def _close(self, opened: tuple[collector.ObservationCollector, ToolIdentity] | None, *, result: Any = None, error: BaseException | None = None) -> None:
        if opened is None:
            return
        active, tool = opened
        try:
            if error is None:
                facts = tool_facts.tool_result_facts(result)
            elif isinstance(error, GraphBubbleUp) or not isinstance(error, Exception):
                # The graph paused or left the call, or the run was cancelled.
                facts = ToolResultFacts(outcome="interrupted")
            else:
                facts = ToolResultFacts(outcome="raised", exception=type(error).__name__)
            active.record_tool(self.evidence, self.provider, tool, facts.model_dump(mode="json"))
        except Exception as failure:  # noqa: BLE001 - as above
            active.note_gap(self.evidence, f"tool observer failed: {type(failure).__name__}")

    def wrap_tool_call(self, request, handler):
        opened = self._open(request)
        try:
            result = handler(request)
        except BaseException as error:
            self._close(opened, error=error)
            raise
        self._close(opened, result=result)
        return result

    async def awrap_tool_call(self, request, handler):
        opened = self._open(request)
        try:
            result = await handler(request)
        except BaseException as error:
            # Nothing is awaited here, so a cancelled call is recorded before the cancellation goes on.
            self._close(opened, error=error)
            raise
        self._close(opened, result=result)
        return result


class ToolObserverContributor:
    def __init__(self, provider: ProviderDescriptor) -> None:
        self.provider = provider

    def contribute_middlewares(self, app_store: Any, ctx: Any):
        if ctx.scope != AgentScope.LEAD:
            return ()
        active = collector.active()
        if active is not None:
            active.register(self.provider.identity())
        return (MiddlewarePlacement(ToolResultObserver(self.provider), Placement(self.provider.placement), scope=AgentScope.LEAD),)


def _install(registry: Any, config: Mapping[str, Any], provider: ProviderDescriptor) -> None:
    if config["identity"] != provider.identity():
        raise ValueError(f"the planned identity differs from {provider.name}")
    registry.middlewares(ToolObserverContributor(provider))


def install_raw(registry: Any, config: Mapping[str, Any]) -> None:
    _install(registry, config, raw_descriptor())


def install_visible(registry: Any, config: Mapping[str, Any]) -> None:
    _install(registry, config, visible_descriptor())
