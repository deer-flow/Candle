"""Evidence identifiers, requirements and provider descriptors.

An evidence id names what a record means and the major version of its shape,
``model_requests.v1``. Two ids with the same name and a different major version
are incompatible: a reader of ``v1`` cannot read ``v2``. The id never names the
code that produced the records; that is the provider.

A provider is native when the trial already writes the evidence
(``run_events.v1`` is ``events.jsonl``) and an observer when it has to be
loaded into the agent to see it. Observers come only from the descriptors the
runner approves; an experiment names an evidence id, never an executable class,
because loading an observer imports code with Gateway privileges.

Nothing here imports the Gateway, the harness or a model SDK, so ``plan``,
the trial worker and ``grade`` can all read it.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EVIDENCE_ID_PATTERN = r"^[a-z][a-z0-9_]*\.v[1-9][0-9]*$"
_EVIDENCE_ID = re.compile(EVIDENCE_ID_PATTERN)

# The callers an observation can be scoped to. A requirement says which
# callers it must see; a provider says which callers it can see.
Caller = Literal["lead", "subagent"]
CALLERS: tuple[Caller, ...] = ("lead", "subagent")

# Where an observer is mounted. The values are the extension API's
# ``Placement`` values, repeated so this module stays import-light; a test
# keeps the two in step.
ObserverPlacement = Literal["model_logical", "model_physical", "tool_visible", "tool_raw"]

# How an observer that sits in no middleware chain reaches the host: the name
# of the extension registry method it registers with. Such an observer has no
# placement, and its records identify a host event instead of a call.
ObserverRegistration = Literal["context_compaction_observer"]

# Evidence the trial already collects. They need no observer and add nothing
# to the evidence plan's observer list. The text says where each is taken and
# what it cannot prove; it is descriptive and enters no provider identity.
# The scope is what the file can show: the files any caller wrote, but only
# the lead agent's own events and thread.
NATIVE_EVIDENCE: dict[str, tuple[str, tuple[Caller, ...]]] = {
    "artifacts.v1": ("user-data/ and user-data.manifest.json, taken after the last run; not who wrote a file, when, or whether it was presented", ("lead", "subagent")),
    # The journal has no single position for a tool result. A tool that returns is
    # recorded by its callback, before any middleware. A result the tool never
    # returned (invalid arguments, an unknown tool, a refused write, an
    # exception) has no such callback. The journal takes it from the next model
    # request, where DeerFlow has wrapped it, or unwrapped from the final state
    # when no request follows.
    "run_events.v1": (
        "events.jsonl and runs.json, written while a run goes on; a tool result is the raw return, or what a later request or the final state held when the tool never returned; not its final status, nor the content the conversation kept",
        ("lead",),
    ),
    "conversation_state.v1": (
        "state.json, the thread after the last run, with tool results as middleware left them; a trial may lack it; not the raw return, and not a message a compaction removed",
        ("lead",),
    ),
}

# Evidence an approved observer can add. The value says what it can and cannot
# prove, so a reader does not take a request view for the provider payload.
OBSERVED_EVIDENCE: dict[str, str] = {
    "model_requests.v1": "the model request after every request-transforming middleware (MODEL_PHYSICAL); not the serialized HTTP body",
    "context_budget.v1": "the budget a trimming middleware applied, as the observer recorded it; calibration is recorded apart",
    # Invalid arguments and unknown tools are answered inside this position, so a record does not prove a run.
    "tool_raw_results.v1": "a tool call's result before any middleware works on it (TOOL_RAW); not its final status, nor proof that the tool ran, and no record of a call a middleware refused",
    "tool_visible_results.v1": "a tool result as it enters the conversation (TOOL_VISIBLE); not whether the tool ran, nor the request text, which may wrap it once more in a JSON envelope",
    "context_compaction.v1": "a completed compaction as the host reported it to a context-compaction observer: content hashes and counts; never the summary text or the summary model call",
}

# What one record of an observed evidence counts, for a report line such as
# "with zero compaction events (confirmed)". Report and CLI take the noun from
# here and never branch on an experiment. An id that is not listed is named
# by its records.
EVIDENCE_NOUNS: dict[str, str] = {
    "model_requests.v1": "calls",
    "context_budget.v1": "budget records",
    "tool_raw_results.v1": "tool results",
    "tool_visible_results.v1": "tool results",
    "context_compaction.v1": "compaction events",
}


def evidence_noun(evidence: str) -> str:
    return EVIDENCE_NOUNS.get(evidence, "records")


def parse_evidence_id(value: str) -> tuple[str, int]:
    """``("model_requests", 1)`` for ``model_requests.v1``; ``ValueError`` for any other shape."""
    if not isinstance(value, str) or not _EVIDENCE_ID.match(value):
        raise ValueError(f"an evidence id is <name>.v<major>, such as model_requests.v1; got {value!r}")
    name, _, version = value.rpartition(".v")
    return name, int(version)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def canonical_sha256(value: Any) -> str:
    """SHA-256 of ``value`` as sorted, compact JSON. Every digest in an evidence plan uses it."""
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class EvidenceRequirement(BaseModel):
    """One evidence id that an evaluator or the designer asks for.

    ``required`` evidence that cannot be provided stops the plan before any
    model call. Optional evidence that cannot be provided is recorded as
    unobservable with its reason, and a reader then gets that reason instead
    of an empty list.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: str
    required: bool = True
    scope: tuple[Caller, ...] = ("lead",)
    # Who asked: an evaluator id, or ``designer`` for exploratory evidence.
    requested_by: str
    # A provider name, when more than one approved provider offers the evidence.
    provider: str | None = None

    @field_validator("evidence")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        parse_evidence_id(value)
        return value

    @field_validator("scope")
    @classmethod
    def _sorted_scope(cls, value: tuple[Caller, ...]) -> tuple[Caller, ...]:
        if not value:
            raise ValueError("a requirement observes at least one caller")
        return tuple(sorted(set(value), key=CALLERS.index))


class ProviderDescriptor(BaseModel):
    """What the runner knows about one provider before it loads anything.

    ``digest`` identifies the implementation (for an observer, the SHA-256 of
    its source or wheel). Two arms must load providers with the same name,
    version, digest, placement, scope, order and parameters; the evidence plan
    digest covers all of them.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    kind: Literal["native", "observer"]
    provides: tuple[str, ...]
    scope: tuple[Caller, ...] = ("lead",)
    digest: str | None = None
    placement: ObserverPlacement | None = None
    # Left out of every dump when unset, so the identity and the plan digest
    # of an observer that is mounted in the middleware chain stay what they were.
    registration: ObserverRegistration | None = Field(default=None, exclude_if=lambda value: value is None)
    order: int = 0
    params: dict[str, Any] = Field(default_factory=dict)
    # Set by the runner for an observer it allows evaluators to request. An
    # observer without approval is never selected.
    approved: bool = False

    @field_validator("provides")
    @classmethod
    def _valid_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("a provider provides at least one evidence id")
        for item in value:
            parse_evidence_id(item)
        return tuple(sorted(set(value)))

    @field_validator("scope")
    @classmethod
    def _sorted_scope(cls, value: tuple[Caller, ...]) -> tuple[Caller, ...]:
        return tuple(sorted(set(value), key=CALLERS.index))

    @model_validator(mode="after")
    def _observer_is_mounted(self) -> ProviderDescriptor:
        mounted = (self.placement is not None) + (self.registration is not None)
        if self.kind == "observer" and (mounted != 1 or not self.digest):
            raise ValueError(f"observer {self.name!r} needs an implementation digest and either a placement or a registration")
        if self.kind == "native" and mounted:
            raise ValueError(f"native provider {self.name!r} is not mounted and has no placement or registration")
        return self

    def identity(self) -> dict[str, Any]:
        """The fields both arms must load identically."""
        return self.model_dump(mode="json", exclude={"approved"})


def native_providers() -> list[ProviderDescriptor]:
    """The evidence every trial already collects, one native provider per id."""
    return [ProviderDescriptor(name=f"native:{evidence}", version="1", kind="native", provides=(evidence,), scope=scope, approved=True) for evidence, (_, scope) in NATIVE_EVIDENCE.items()]
