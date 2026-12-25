"""Exercise the benchmark CLI with synthetic request, tool-result and compaction observers, offline only."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from candle.adapters.deerflow import compaction, observer, tool_results
from candle.core import config

# Protocol markers the fixture observer counts in every request it sees. They
# are fixed here, never chosen per experiment, so one approved identity serves
# every offline run. Counts only: a task reads how often each literal occurs.
MARKERS: dict[str, str] = {
    "artifact_handles": "## Available artifact handles",
    "durable_authority_contract": "## Durable context authority contract",
    # The closing tag: the authority contract names the opening tag itself.
    "durable_context_data": "</durable_context_data>",
    "tool_result_contract": "Tool-result JSON envelopes separate reported execution metadata",
    "tool_result_envelope": '"deerflow_tool_meta":',
}


def binding(*, markers: dict[str, str] | None = MARKERS) -> config.ObserverBinding:
    source = Path(observer.__file__)
    descriptor = observer.descriptor(markers=markers).model_copy(update={"digest": hashlib.sha256(source.read_bytes()).hexdigest()})
    return config.ObserverBinding(descriptor, "candle.adapters.deerflow.observer:install", middlewares=("LogicalBoundary", "PhysicalObserver"))


def compaction_binding() -> config.ObserverBinding:
    return config.ObserverBinding(compaction.descriptor(), "candle.adapters.deerflow.compaction:install")


def tool_bindings() -> tuple[config.ObserverBinding, config.ObserverBinding]:
    module = "candle.adapters.deerflow.tool_results"
    return (
        config.ObserverBinding(tool_results.raw_descriptor(), f"{module}:install_raw", middlewares=("ToolResultObserver",)),
        config.ObserverBinding(tool_results.visible_descriptor(), f"{module}:install_visible", middlewares=("ToolResultObserver",)),
    )


@contextmanager
def approved() -> Iterator[None]:
    token = config._observers.set((binding(), compaction_binding(), *tool_bindings()))
    try:
        yield
    finally:
        config._observers.reset(token)
