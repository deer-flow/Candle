"""Durable schedule transitions. No grade depends on this journal."""

from __future__ import annotations

import fcntl
import os
import stat
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from candle.chp import archive
from candle.chp.dialects import canonical
from candle.chp.records import Plan, Slot


@contextmanager
def locked(root: Path, *, exclusive: bool = True):
    """All archive writers lock the same regular file, including across resume."""
    with _open(root / "plan.json", os.O_RDONLY) as stream:
        fcntl.flock(stream, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        yield archive.load_plan(root)


def _open(path: Path, flags: int):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise ValueError(f"unsafe {path.name}")
    return os.fdopen(fd, "a+b" if flags & os.O_APPEND else "rb", buffering=0)


@dataclass
class Journal:
    plan: Plan
    started: set[int] = field(default_factory=set)
    recorded: set[int] = field(default_factory=set)
    end: str | None = None
    size: int = 0
    writable: bool = True

    @cached_property
    def plan_sha256(self) -> str:
        return self.plan.sha256

    def apply(self, row: dict):
        if not isinstance(row, dict) or row.get("plan_sha256") != self.plan_sha256:
            raise ValueError("foreign progress")
        event = row.get("event")
        if event == "ended" and row.get("reason") in ("completed", "interrupted", "cleanup", "error", "incomplete"):
            self.end = row["reason"]
            return
        slot = Slot.model_validate(row.get("slot"))
        order = slot.order
        if order >= len(self.plan.schedule) or slot != self.plan.schedule[order]:
            raise ValueError("unscheduled progress")
        if event == "started" and order == len(self.started):
            self.started.add(order)
        elif event == "recorded" and order in self.started and order not in self.recorded:
            self.recorded.add(order)
        else:
            raise ValueError("invalid progress transition")
        self.end = None

    def append(self, stream, event: str, slot: Slot | None = None, *, reason: str | None = None):
        row = {"event": event, "plan_sha256": self.plan_sha256, **({"slot": slot.model_dump()} if slot else {"reason": reason})}
        self.apply(row)
        data = (canonical(row) + "\n").encode()
        # Never append an end marker to a possibly torn line.
        self.writable = False
        if stream.write(data) != len(data):
            raise OSError("short progress write")
        os.fsync(stream.fileno())
        self.writable = True
        self.size += len(data)

    def recover(self, root: Path):
        # A kill between seal and notification leaves a complete trial.
        for order in self.started - self.recorded:
            slot = self.plan.schedule[order]
            if (archive.trial_dir(root, slot) / "seal.json").is_file():
                try:
                    trial = archive.read_trial(root, slot, self.plan)
                except archive.ArchiveError:
                    continue
                yield trial.record


def _read(stream, plan: Plan) -> Journal:
    state = Journal(plan)
    stream.seek(0)
    # Bound the snapshot even if a writer is appending concurrently.
    limit = os.fstat(stream.fileno()).st_size
    if limit > (len(plan.schedule) + 1) * 16384:
        raise ValueError("oversized progress journal")
    for line in stream.read(limit).splitlines(keepends=True):
        if not line.endswith(b"\n"):
            break
        state.apply(archive.parse(line))
        state.size += len(line)
    return state


@contextmanager
def writer(root: Path, plan: Plan, resume: bool):
    trials = root / "trials"
    path = root / "progress.jsonl"
    if not resume and (trials.exists() or path.exists()):
        raise ValueError("trials already started")
    if trials.is_symlink() or (trials.exists() and not trials.is_dir()):
        raise ValueError("unsafe trials directory")
    if resume and trials.exists() and not path.exists():
        raise ValueError("missing progress journal")
    with _open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT) as stream:
        state = _read(stream, plan)
        # Never infer permission to rerun from a missing line.
        for slot in plan.schedule:
            directory = archive.trial_dir(root, slot)
            if any(p.is_symlink() for p in (directory, *directory.parents[:2])):
                raise ValueError("unsafe trial path")
            if slot.order not in state.started and directory.exists():
                raise ValueError("trial exists without a start")
        trials.mkdir(mode=0o700, exist_ok=True)
        stream.truncate(state.size)  # discard only an incomplete final write
        for record in state.recover(root):
            state.append(stream, "recorded", record.slot)
        yield state, stream


def progress(root: Path) -> dict:
    root = Path(root)
    try:
        with locked(root, exclusive=False) as plan:
            running = False
    except BlockingIOError:
        plan = archive.load_plan(root)
        running = True
    try:
        with _open(root / "progress.jsonl", os.O_RDONLY) as stream:
            state = _read(stream, plan)
    except FileNotFoundError:
        if (root / "trials").exists():
            raise ValueError("missing progress journal") from None
        state = Journal(plan)
    state.recorded.update(record.slot.order for record in state.recover(root))
    pending = state.started - state.recorded
    never = set(range(len(plan.schedule))) - state.started
    active = len(state.started) - 1
    return {
        "execution_id": plan.execution_id,
        "planned": len(plan.schedule),
        "started": len(state.started),
        "recorded": len(state.recorded),
        "started_without_record": len(pending),
        "never_started": len(never),
        "pending_orders": sorted(pending),
        "never_started_orders": sorted(never),
        "active": plan.schedule[active].model_dump() if running and not state.end and active in pending else None,
        "state": state.end or ("running" if running else "incomplete" if state.started else "planned"),
    }
