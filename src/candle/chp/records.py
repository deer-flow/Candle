"""What the runner writes: the experiment as defined, the frozen plan and one trial's archive.

``plan.json`` and ``trials/<task>/<arm>/<rep>/`` are the whole input of a grade.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from candle.chp.dialects import digest
from candle.chp.schema import Count, Files, Id, Job, Manifest, NativeCall, Nth, Preview, Problem, Sha, Shape, Stop

Arm = Literal["control", "treatment"]
Level = Literal["observed", "closed", "reconciled", "independent"]
LEVELS: tuple[Level, ...] = ("observed", "closed", "reconciled", "independent")

# ------------------------------------------------------------ definitions (YAML)


class Condition(Shape):
    """A common setting. The first alternative whose lever the host has is used; a host with none is refused."""

    any: Annotated[tuple[dict[str, Any], ...], Field(min_length=1)]  # each {"lever": ..., "value": ...}


class Need(Shape):
    tap: str  # a host tap, or one of the runner's
    level: Level = "closed"
    fields: tuple[str, ...] = ()  # only these fields must be free of conflict; empty is all
    claims: tuple[str, ...] = ()  # fields the check accepts on the host's word alone, where the level asks for more


class Check(Shape):
    id: str
    type: Literal["probe", "delivered", "file_exists", "json_file", "note_count"]
    run: str | None = None  # probe: "probe.py:function"
    path: str | None = None  # a logical path
    params: dict[str, Any] = Field(default_factory=dict)
    needs: tuple[Need, ...] = ()
    precondition: bool = False


class Turn(Shape):
    text: str
    files: tuple[str, ...] = ()  # below the task's ``files/``, released before this turn
    snapshots: tuple[str, ...] = ()  # logical paths copied when the turn has ended


class Budget(Shape):
    wall_seconds: Nth = 600
    steps: tuple[str, Nth] | None = None
    max_tokens: Count | None = None


class Task(Shape):
    """``tasks/<id>/task.yaml``; beside it ``files/``, ``hidden/`` and ``probe.py``. The host sees none of them but released files."""

    id: Id
    turns: Annotated[tuple[Turn, ...], Field(min_length=1)]
    checks: Annotated[tuple[Check, ...], Field(min_length=1)]
    conditions: tuple[Condition, ...] = ()
    markers: dict[str, str] = Field(default_factory=dict)
    requires: tuple[str, ...] = ()  # extensions and capabilities
    budget: Budget = Field(default_factory=Budget)


class Upstream(Shape):
    """A real model behind the runner's endpoint. The host is never told of it and never holds its key."""

    url: str
    model: str
    dialect: str
    key: str  # the name of an environment variable of the runner; never a value


class Limits(Shape):
    """Per trial. ``None`` is not limited."""

    memory_mb: Nth | None = None
    processes: Nth | None = None
    file_mb: Nth | None = None
    cpu_seconds: Nth | None = None


class Place(Shape):
    """Where the runner runs a host. One place and one set of limits for every task and both arms."""

    kind: Literal["process", "seatbelt", "docker"] = "process"
    image: str | None = None  # docker: by digest
    limits: Limits = Field(default_factory=Limits)
    read: tuple[str, ...] = ()  # absolute host paths that may be read besides the system and the session


class Experiment(Shape):
    chp: Literal[1]
    name: Id
    description: str = ""
    tasks: Annotated[tuple[str, ...], Field(min_length=1)]
    trials: Nth = 1
    # {"kind": "setting", "lever": ...} | {"kind": "source", "revision": ...} | {"kind": "skill", "name": ...}
    change: dict[str, Any]
    # arm -> {"value": ...} | {"absent": true} | {"patch": file or null} | {"revision": ...}
    arms: dict[Arm, dict[str, Any]]
    conditions: tuple[Condition, ...] = ()
    model: Upstream | None = None  # none: the endpoint plays the script
    place: Place = Field(default_factory=Place)
    skills: tuple[dict[str, str], ...] = ()  # {"name", "revision"}: the same catalog for both arms
    tools: tuple[str, ...] | None = None  # the only tools either arm may be offered, by the host's names; none: not checked


# ------------------------------------------------------------ plan


class Cell(Shape):
    """One arm of one task, exactly as every repetition runs it."""

    task: str
    arm: Arm
    job: Job
    preview: Preview
    fingerprint: Sha


class Attested(Shape):
    """What a place says of itself, read from the running place and not from the request."""

    kind: str
    generation: Id  # fresh for each session
    enforced: tuple[str, ...]  # of "writes", "reads", "network", "processes", "memory", "file_size", "cpu"
    identity: dict[str, str] = Field(default_factory=dict)  # digests or versions of what enforces it
    limits: Limits = Field(default_factory=Limits)
    mounts: tuple[tuple[str, str, Literal["ro", "rw"]], ...] = ()


class Released(Shape):
    """The end of a place, checked by looking for what it owned."""

    generation: Id
    clean: bool | None  # None: could not be checked, and the schedule stops
    found: tuple[str, ...] = ()  # what was still there and was ended
    by: Literal["sandbox", "marks"] = "marks"  # how it was looked for; a program can drop a mark, but not its sandbox


class Slot(Shape):
    task: str
    arm: Arm
    rep: Nth
    order: Count


class Plan(Shape):
    chp: Literal[1] = 1
    execution_id: Id
    experiment: Experiment
    tasks: dict[str, Task]
    manifest: Manifest
    runner_sha256: Sha
    staged: Files  # every file below ``staged/``
    input_sha256: dict[str, Sha]  # per task: what the agent is given
    grader_sha256: dict[str, Sha]  # per task: what judges it
    selected: tuple[Need, ...]  # merged over tasks and checks; both arms alike
    unmet: dict[str, str] = Field(default_factory=dict)  # optional taps this host lacks, with the reason
    cells: tuple[Cell, ...]
    changed: dict[str, Any]  # what differs between the arms, as the runner computed it
    effect: Literal["assembly", "launch", "source"]  # how the difference is known before a run
    schedule: tuple[Slot, ...]
    place: Attested | None = None  # as previewed; a trial whose place enforces less is a fault
    rehearsed: dict[str, dict[str, str]] = Field(default_factory=dict)  # task/arm -> what the agent's own shell showed it has, with versions
    source: Literal["scripted", "live"] = "scripted"  # whose usage it is: the endpoint's estimate or a provider's count

    @property
    def sha256(self) -> str:
        # A field added later with a default leaves the digest of an older plan alone. So a default is never changed.
        return digest(self.model_dump(mode="json", exclude_defaults=True))


# ------------------------------------------------------------ one trial


class Cut(Shape):
    """``cuts/<turn>-before.json``, ``-after.json`` around the upload (inputs only), ``-end.json`` when the turn has ended, and ``final.json``: the runner's inventory, by logical path."""

    turn: Count
    when: Literal["before", "after", "end", "final"]
    files: Files


class TurnRecord(Shape):
    number: Nth
    run: str | None
    status: Literal["completed", "failed", "cancelled", "waiting"] | None  # None: no reply came
    stop: Stop | None = None
    released: Files  # logical path -> digest of the staged file
    snapshots: Files = Field(default_factory=dict)  # stored below ``snapshots/<turn>/``
    missing: tuple[str, ...] = ()  # asked for and not there: observed, not lost
    unplayed: Count = 0
    started_ms: Count
    ended_ms: Count


class TrialRecord(Shape):
    """``trial.json``. The runner's own account; nothing in it was said by the host except ``thread`` and run ids."""

    chp: Literal[1] = 1
    slot: Slot
    execution_id: Id
    plan_sha256: Sha
    outcome: Literal["completed", "wall", "fault"]
    phase: Literal["hello", "open", "put", "turn", "finish", "exit", "cleanup"]  # the last one entered
    problem: Problem | None = None
    refused: str | None = None  # the gate's reason, when it refused a run its model
    thread: str | None = None
    turns: tuple[TurnRecord, ...] = ()
    script_faults: tuple[str, ...] = ()
    exit_code: int | None = None
    killed: bool = False
    leftover: tuple[str, ...] = ()  # processes of the session that outlived it and were reaped
    redacted: tuple[str, ...] = ()  # members the redaction changed
    place: Attested | None = None
    home: str | None = None  # the session's directory, which some agents tell their model
    released: Released | None = None
    started_utc: str
    wall_ms: Count


class Arrival(Shape):
    """One line of ``frames.jsonl``: every frame as it crossed, both ways."""

    at_ms: Count  # since the trial began, on the runner's monotonic clock
    way: Literal["out", "in"]
    frame: dict[str, Any]


class Seal(Shape):
    chp: Literal[1] = 1
    execution_id: Id
    plan_sha256: Sha
    slot: Slot
    files: Files  # every member but the seal itself


# One line of ``wire.jsonl`` is ``Endpoint``'s record, a dict. See ``endpoint.Endpoint.serve``.

NativeStep = tuple[NativeCall, ...]
