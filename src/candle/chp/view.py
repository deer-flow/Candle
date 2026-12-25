"""What a check may read. The verifier builds one ``View`` per trial and check.

A check never sees the arm, the plan or a tap it did not declare. It cannot tell
itself that evidence is good enough: a read below the declared level raises
``Missing``, which makes the trial an evaluation error and never a pass or a
failure of the agent.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from candle.chp.dialects import Message as WireMessage
from candle.chp.schema import Fact


class Missing(Exception):
    """The trial does not hold the evidence the check needs."""


@dataclass(frozen=True)
class WireRequest:
    """One request of record: what reached the runner's endpoint."""

    seq: int
    turn: int
    run: str | None
    actor: str
    decision: int  # within the actor's track, from 1
    attempt: int  # within the decision, from 1
    grouping: str  # "stamped" when the host named its decisions, else "inferred"
    system: str  # the system text as sent, parts joined
    system_sha256: str
    messages: tuple[WireMessage, ...]  # without the system messages
    tools: tuple[str, ...]
    markers: Mapping[str, int]  # the task's literals, counted in system and message text
    outcome: str  # answered | failed | dropped | blocked | refused | fault
    status: int | None
    served: Mapping[str, Any] | None
    markers_in_system: Mapping[str, int] = field(default_factory=dict)
    system_parts: int = 0  # how many system messages ``system`` was joined from
    tool_sha256: tuple[str, ...] = ()  # digest of each offered schema, aligned with ``tools``
    tools_known: bool = False  # only an explicit, readable list establishes an empty offer


class View(Protocol):
    """Given to ``probe.py:function(view) -> dict`` with ``passed`` and any fields worth reporting."""

    hidden: Path  # the task's ``hidden/`` directory
    params: Mapping[str, Any]
    turns: int  # how many turns the task has
    runs: tuple[str, ...]  # the host's run ids in turn order

    def facts(self, tap: str, *, actor: str | None = "main") -> tuple[Fact, ...]:
        """The tap's facts in order. ``actor=None`` is every actor. Raises ``Missing`` below the declared level."""

    def count(self, tap: str, *, actor: str | None = "") -> int:
        """An exact count, zero included. Raises ``Missing`` unless the declared level supports one.

        Without an actor it counts the main one's records, and refuses when a ``context`` tap has records of others."""

    def requests(self, *, actor: str | None = "main") -> tuple[WireRequest, ...]:
        """Needs ``model.wire``."""

    def file(self, path: str) -> bytes | None:
        """A final file by logical path, or ``None`` when the frozen inventory has none. Needs ``files``."""

    def native(self, path: str) -> bytes:
        """One sealed record by relative path. Needs ``native`` at observed level."""

    def token_counter(self) -> str | None:
        """Counter used for model.request.tokens. Needs that field."""

    def snapshot(self, turn: int, path: str) -> bytes | None:
        """A file as it was when ``turn`` ended. Needs ``files``."""
