"""Every shape that crosses the boundary, and nothing else.

A field that is ``None`` was not measured. It never means zero, empty or false.
Shapes are closed: an unknown key is a protocol error, so a host cannot smuggle a
requirement past the runner in a field no one reads. Host-specific data has two
places, both opaque to every verdict: ``native`` in an assembly and the files in
the trial's ``native`` directory.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from candle.chp.dialects import canonical, digest

PROTOCOL = "chp/1"


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Id = Annotated[str, Field(min_length=1, max_length=512, pattern=r"^\S+$")]
Count = Annotated[int, Field(ge=0, le=2**63 - 1)]
Nth = Annotated[int, Field(ge=1, le=2**31 - 1)]
# main | sub:<name>#<instance> | system:<role>. Two sub-agents of one name differ by instance.
Actor = Annotated[str, Field(pattern=r"^(main|sub:[^#\s]+#\S+|system:\S+)$")]
Files = dict[str, Sha]
ROOTS = ("inputs", "work", "deliver")

# --------------------------------------------------------------- taps

# What a tap sees, and what it cannot show. The names are the protocol's; a host declares which it has.
TAPS: dict[str, str] = {
    "assembly": "what the host built for one run, before its first model request; not that any part was used",
    "loaded": "which files of the subject's source were loaded, and from where; not that a changed line ran",
    "conversation": "a user, tool or injected message as the host's journal holds it, in journal order",
    "model.decision": "the host began or ended one decision; only the host knows this, a retry looks the same on the wire",
    "model.request": "a request inside the host, at the declared position; not what was sent",
    "model.answer": "an answer as the host recorded it, with the usage the host charged",
    "tool.raw": "a tool's outcome nearest the tool; not that the tool had an effect",
    "tool.visible": "a tool's outcome as it enters the conversation; not that a later request carried it",
    "context.rewrite": "one completed removal of messages from the history, reported by the code that did it",
    "context.pass": "one completed rewrite as the host's journal counts it: a second report by the same host",
    "context.budget": "the limit a trimming step applied, or was calibrated to",
    "skill.activation": "the host reported that it gave a skill's text to the agent",
    "actor": "a sub-agent began or ended",
    "delivery": "what was handed to the user, separately from what was written",
    "issue": "a failure as the host classified it",
    "note": "a native event with a name and no protocol meaning; only a check that names it may read it",
    "thread.final": "the conversation the host would continue from",
    "run.end": "how the run ended and what it was charged",
}
# Seen by the runner itself. A host never declares or sends these.
RUNNER_TAPS: dict[str, str] = {
    "model.wire": "a request that reached the runner's endpoint and what was served; not why it was asked",
    "files": "the bytes in the trial's directories at one cut; not who wrote them",
    "process": "how the host process ended",
}


class Tap(Shape):
    """A host's promise about one tap. ``digest`` pins the code that watches."""

    tap: str
    scope: tuple[Literal["main", "sub", "system"], ...] = ("main",)
    digest: Sha
    position: str | None = None  # where in the host, in the host's own words
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _known(self) -> Tap:
        if self.tap not in TAPS:
            raise ValueError(f"no host tap is named {self.tap!r}")
        return self


# --------------------------------------------------------------- manifest


class Lever(Shape):
    """A setting under a name that means the same on every host that has it."""

    path: tuple[str, ...]
    section: Literal["config", "context"] = "config"
    unit: str | None = None  # of a number, and what it applies to: "tokens of any tool result". The same value means the same only under the same unit.


class Manifest(Shape):
    protocol: Literal["chp/1"]
    host: str  # a label for people. No runner code reads it.
    version: str
    build: dict[str, Sha]  # each part that must not change between plan and run
    taps: tuple[Tap, ...]
    changes: tuple[Literal["setting", "source", "skill"], ...]
    levers: dict[str, Lever] = Field(default_factory=dict)
    intents: tuple[str, ...] = ()  # the tool intents ``lower`` can express
    roots: dict[Literal["inputs", "work", "deliver"], str]  # how the agent names each directory
    dialects: tuple[str, ...]
    attribution: tuple[dict[str, Any], ...] = ()  # see endpoint.Attribution
    assembly: Literal["effective", "launch"]
    interactions: tuple[str, ...] = ("interactive",)
    sandbox: tuple[str, ...] = ("local",)
    capabilities: tuple[str, ...] = ("files",)
    step_units: tuple[str, ...] = ()
    cancel: Literal["soft", "kill"] = "kill"
    delivery: Literal["native", "provision", "none"] = "none"
    extensions: tuple[str, ...] = ()  # namespaced and versioned: "deerflow.artifacts/1"

    @model_validator(mode="after")
    def _once(self) -> Manifest:
        names = [tap.tap for tap in self.taps]
        if len(names) != len(set(names)):
            raise ValueError("a tap is declared twice")
        return self

    def tap(self, name: str) -> Tap | None:
        return next((tap for tap in self.taps if tap.tap == name), None)

    @property
    def sha256(self) -> str:
        # A field added later with a default leaves older digests alone. So a default is never changed.
        return digest(self.model_dump(mode="json", exclude_defaults=True))


# --------------------------------------------------------------- the arm


class Setting(Shape):
    kind: Literal["setting"] = "setting"
    lever: str  # a semantic name from Manifest.levers, or a dotted path of the host
    section: Literal["config", "context"] = "config"
    path: tuple[str, ...]
    value: Any = None
    present: bool = True  # False leaves the host's own value


class SourcePatch(Shape):
    kind: Literal["source"] = "source"
    revision: str
    patch: str | None = None  # a file in the granted ``in`` directory; None is the revision itself


class SkillText(Shape):
    kind: Literal["skill"] = "skill"
    name: str
    revision: str


Change = Annotated[Setting | SourcePatch | SkillText, Field(discriminator="kind")]


class Intent(Shape):
    """A tool call a script asks for, in words every host can answer or refuse."""

    intent: str
    args: dict[str, Any] = Field(default_factory=dict)


class NativeCall(Shape):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)


class Provision(Shape):
    """A tool the runner owns and lends to a host that lacks its own: an MCP server over stdio."""

    name: str
    command: tuple[str, ...]
    env: dict[str, str] = Field(default_factory=dict)


class Job(Shape):
    """What one arm of one task runs with. The host never learns which arm it is."""

    task: Id
    settings: dict[str, dict[str, Any]] = Field(default_factory=dict)  # section -> values common to both arms
    change: Change
    skills: tuple[SkillText, ...] = ()
    taps: tuple[str, ...]  # the taps the plan selected
    markers: dict[str, str] = Field(default_factory=dict)  # literals whose occurrences are counted
    interaction: str = "interactive"
    steps: tuple[str, Nth] | None = None  # a step limit with its unit
    texts: tuple[str, ...]
    # Read-only copies the runner made of what ``stage`` exported: "source", "skill:<name>".
    material: dict[str, str] = Field(default_factory=dict)
    script: tuple[tuple[tuple[Intent, ...], ...], ...] = ()  # turn -> step -> intents, for ``preview`` to lower
    provisions: tuple[Provision, ...] = ()


class Staged(Shape):
    """What ``stage`` exported below ``Grant.home``. The runner hashes it itself."""

    root: str  # relative to Grant.home
    base: str | None = None  # a source patch: the unpatched tree, beside it


class Model(Shape):
    base_url: str
    key: str
    dialect: str
    name: str = "scripted"


class Grant(Shape):
    """The only directories a session may use. All are absolute and private to it."""

    home: str
    drop: str  # the runner puts released files here, just before ``put``
    native: str  # the host leaves its own records here, before ``finish`` returns


# --------------------------------------------------------------- assembly


class ToolDef(Shape):
    name: str
    sha256: Sha | None = None
    origin: str | None = None


class Layer(Shape):
    name: str
    origin: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class Assembly(Shape):
    """What a host built. ``None`` is a part this host cannot show."""

    level: Literal["effective", "launch"]
    model: str
    prompt_sha256: Sha | None = None
    tools: tuple[ToolDef, ...] | None = None
    layers: tuple[Layer, ...] | None = None  # order matters
    skills: dict[str, Sha] | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    policies: dict[str, Any] = Field(default_factory=dict)
    native: dict[str, Any] = Field(default_factory=dict)  # shown to people, outside the fingerprint

    @property
    def fingerprint(self) -> str:
        """Computed here, never accepted from a host."""
        body = self.model_dump(mode="json", exclude={"native"}, exclude_defaults=True)
        if "tools" in body:
            body["tools"] = sorted(body["tools"], key=lambda tool: tool["name"])
        return digest(body)


class Loaded(Shape):
    """The source a host runs from. Paths are relative to the tree."""

    tree_sha256: Sha  # ``dialects.digest`` of path -> file digest over the whole tree
    settings_sha256: Sha
    files: Files
    unloaded: tuple[str, ...] = ()  # changed files that no import reached


# --------------------------------------------------------------- facts


class Usage(Shape):
    input: Count | None = None
    output: Count | None = None
    total: Count | None = None
    cache_read: Count | None = None


class Stamp(Shape):
    """The host's own verdict on a tool result. Text that looks like an error is no stamp."""

    status: Literal["success", "partial_success", "error", "unknown"]
    error_type: str | None = None
    source: str | None = None


class Edit(Shape):
    kind: str
    by: str | None = None
    version: str | None = None
    source_sha256: str | None = None


class CallRef(Shape):
    id: str
    name: str
    args_sha256: Sha | None = None


class Message(Shape):
    role: Literal["system", "user", "assistant", "tool"]
    sha256: Sha  # ``dialects.digest`` of the content as the host holds it
    chars: Count
    id: str | None = None
    calls: tuple[CallRef, ...] = ()
    call_id: str | None = None
    name: str | None = None
    failed: bool | None = None  # the message's own error flag
    stamp: Stamp | None = None
    edits: tuple[Edit, ...] = ()
    hidden: bool = False  # injected by the host and not said by anyone


class SummaryReceipt(Shape):
    input_sha256: Sha
    output_sha256: Sha
    markers: dict[str, Count] = Field(default_factory=dict)


class Issue(Shape):
    where: Literal["model", "tool", "run"]
    cause: Literal["provider", "transport", "empty", "script", "context", "agent", "infrastructure", "unknown"]
    code: str
    http: int | None = None
    native_type: str | None = None
    retry: Literal["none", "pending", "recovered", "exhausted", "unknown"] = "unknown"
    fallback: bool = False  # the host answered in the model's place


class Stop(Shape):
    kind: Literal["limit", "safety", "infrastructure", "other"]
    code: str


class ConversationBody(Shape):
    message: Message


class DecisionBody(Shape):
    n: Nth
    edge: Literal["open", "close"]


class RequestBody(Shape):
    call: Id  # the value the host stamps on the wire as ``x-chp-call``
    n: Nth | None = None
    attempt: Nth | None = None
    messages: tuple[Message, ...]
    tools: tuple[str, ...] | None = None
    markers: dict[str, Count] = Field(default_factory=dict)
    tokens: dict[str, Count] = Field(default_factory=dict)


class AnswerBody(Shape):
    message: Message
    call: Id | None = None
    model: str | None = None
    usage: Usage | None = None
    latency_ms: Count | None = None
    summary: SummaryReceipt | None = None


class ToolBody(Shape):
    edge: Literal["enter", "leave"]
    response: Id  # the answer that issued the call. Providers reuse call ids across answers.
    call: Id
    attempt: Nth
    outcome: Literal["returned", "raised", "interrupted"] | None = None
    exception: str | None = None
    results: tuple[Message, ...] = ()
    others: Count = 0

    @model_validator(mode="after")
    def _outcome(self) -> ToolBody:
        if (self.outcome is not None) != (self.edge == "leave"):
            raise ValueError("a leave has an outcome and an enter has none")
        if (self.exception is not None) != (self.outcome == "raised"):
            raise ValueError("exactly a raise names its exception")
        if self.outcome != "returned" and (self.results or self.others):
            raise ValueError("only a return carries results")
        return self


class RewriteBody(Shape):
    transform: str
    version: str
    removed: tuple[Sha, ...] = Field(min_length=1)  # in order
    kept: Count
    inserted_sha256: Sha


class PassBody(Shape):
    removed: Nth | None = None
    cached: bool = False  # reused an earlier summary, so no model call belongs to it
    calls: Nth | None = None  # answered model calls this pass took, when the host counts them; a long history may need several


class BudgetBody(Shape):
    basis: Literal["observed", "calibrated"]
    window: Count | None = None
    reserve: Count | None = None
    system: Count | None = None
    budget: Count | None = None
    protected: Count | None = None
    before: Count | None = None
    after: Count | None = None


class ActivationBody(Shape):
    name: str
    category: str
    sha256: Sha | None = None


class ActorBody(Shape):
    edge: Literal["start", "end"]
    who: Actor
    parent: Actor
    task: Id


class DeliveryBody(Shape):
    presented: tuple[str, ...]  # logical paths: deliver/summary.json
    produced: tuple[str, ...] | None = None


class NoteBody(Shape):
    name: str
    data: Any = None


class Handle(Shape):
    handle: str
    tool: str | None = None
    ref: str | None = None  # a logical path when it is a file


class ThreadBody(Shape):
    messages: tuple[Message, ...]
    summary_sha256: Sha | None = None  # known to hold none when ``summary_known``
    summary_known: bool = False
    handles: tuple[Handle, ...] | None = None
    fallback: Issue | None = None
    state_id: str | None = None  # the host's own name of the stored state this was read from, such as a checkpoint


class RunEndBody(Shape):
    status: Literal["completed", "failed", "cancelled", "waiting"]
    stop: Stop | None = None
    issue: Issue | None = None
    calls: Count | None = None
    usage: Usage | None = None
    by_actor: dict[Literal["main", "sub", "system", "unknown"], Count] | None = None
    unmetered: Count | None = None  # answers whose usage the provider did not report
    state_id: str | None = None  # the stored state this run ended in; the last run's equals ``thread.final``'s


BODIES: dict[str, type[Shape]] = {
    "assembly": Assembly,
    "loaded": Loaded,
    "conversation": ConversationBody,
    "model.decision": DecisionBody,
    "model.request": RequestBody,
    "model.answer": AnswerBody,
    "tool.raw": ToolBody,
    "tool.visible": ToolBody,
    "context.rewrite": RewriteBody,
    "context.pass": PassBody,
    "context.budget": BudgetBody,
    "skill.activation": ActivationBody,
    "actor": ActorBody,
    "delivery": DeliveryBody,
    "issue": Issue,
    "note": NoteBody,
    "thread.final": ThreadBody,
    "run.end": RunEndBody,
}
assert set(BODIES) == set(TAPS)


class Src(Shape):
    """Where in the sealed native files the fact comes from."""

    file: str
    line: Nth | None = None


class Fact(Shape):
    k: Nth  # over the whole session, without a hole
    tap: str
    turn: Count  # 0 is before the first turn
    run: Id | None = None
    actor: Actor = "main"
    body: Shape
    src: Src | None = None

    @model_validator(mode="before")
    @classmethod
    def _body(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        shape = BODIES.get(data.get("tap", ""))
        if shape is None:
            raise ValueError(f"no host tap is named {data.get('tap')!r}")
        body = data.get("body")
        return data if isinstance(body, shape) else {**data, "body": shape.model_validate_json(canonical(body))}

    def model_dump(self, **options: Any) -> dict[str, Any]:  # keep the body's own fields
        return {**super().model_dump(**options, exclude={"body"}), "body": self.body.model_dump(**options)}


# --------------------------------------------------------------- replies


class Preview(Shape):
    assembly: Assembly
    loaded: Loaded | None = None
    calls: tuple[tuple[tuple[NativeCall, ...], ...], ...]  # turn -> step -> the calls in the host's tools
    summary: bool = False  # a script may answer this host's own summary call


class Opened(Shape):
    thread: Id
    data: dict[Literal["inputs", "work", "deliver"], str]  # absolute, inside the granted home
    loaded: Loaded | None = None


class Put(Shape):
    accepted: tuple[str, ...]
    skipped: tuple[str, ...] = ()


class TurnEnd(Shape):
    run: Id
    status: Literal["completed", "failed", "cancelled", "waiting"]
    stop: Stop | None = None


class Closure(Shape):
    """A tap's own account. The runner compares it with what arrived."""

    opened: Count  # occasions the tap was asked to watch
    written: Count
    lost: Count = 0
    reason: str | None = None


class Finished(Shape):
    runs: tuple[Id, ...]
    facts: Count
    facts_sha256: Sha  # over the canonical lines of every fact sent, in order
    taps: dict[str, Closure]
    native: Files  # what was left in Grant.native
    loaded: Loaded | None = None
    quiescent: bool


ERRORS = ("protocol", "unsupported", "invalid", "drift", "isolation", "upload", "deadline", "infrastructure", "internal")


class Problem(Shape):
    code: Literal["protocol", "unsupported", "invalid", "drift", "isolation", "upload", "deadline", "infrastructure", "internal"]
    detail: Annotated[str, Field(max_length=2000)] = ""


LOGICAL_PATH = re.compile(r"^(inputs|work|deliver)/[^/\s][^\\\x00-\x1f]*$")


def logical(path: str) -> str:
    """A path as the protocol names it, or ``ValueError``."""
    parts = path.split("/")
    if not LOGICAL_PATH.match(path) or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"{path!r} is not a logical path; it starts with one of {', '.join(ROOTS)}")
    return path
