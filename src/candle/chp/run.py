"""Drive the frozen schedule serially. Only the runner writes the archive."""

from __future__ import annotations

import hashlib
import math
import os
import signal
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from candle.chp import define, place, progress, relay, seal
from candle.chp.archive import read_trial, trial_dir
from candle.chp.dialects import canonical, digest
from candle.chp.egress import Outside
from candle.chp.endpoint import MAIN, Attribution, Endpoint
from candle.chp.peer import Refused, plain
from candle.chp.plan import PlanRefused, bind, check_loaded, dialect, install, runner_sha256, schedule
from candle.chp.records import Attested, Cut, Plan, TrialRecord, TurnRecord, Upstream
from candle.chp.schema import ROOTS, Fact, Model, Problem, TurnEnd, logical
from candle.chp.session import GRACE, Command, Session, elapsed, problem


class _Interrupts:
    """Let the normal call loop cancel. Only a second signal bypasses it."""

    def __init__(self):
        self.requested = False
        self.session = None

    def __enter__(self):
        self.install = threading.current_thread() is threading.main_thread() and signal.getsignal(signal.SIGINT) == signal.default_int_handler
        if self.install:
            signal.signal(signal.SIGINT, self.interrupt)
        return self

    def __exit__(self, *_):
        if self.install:
            signal.signal(signal.SIGINT, signal.default_int_handler)

    def interrupt(self, *_):
        if self.requested and self.session is not None:
            proc = self.session._proc
            if proc is not None and proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                    self.session.killed = True
                except ProcessLookupError:
                    pass
        self.requested = True


def _place(expected: Attested | None, actual: Attested | None):
    if expected and (reason := place.weaker(expected, actual)):
        raise Refused("drift", reason)


def _expect(ok, code, reason):
    if not ok:
        raise Refused(code, reason)


def _call(session: Session, name: str, args: dict | None = None, **options):
    reply = session.call(name, args, **options)
    if isinstance(reply, Problem):
        raise Refused(reply.code, reply.detail)
    return reply


class _TrialEndpoint(Endpoint):
    """A daemon handler may still be writing after the server stops accepting."""

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.drained = threading.Condition()
        self.active = 0
        self.closing = False

    def serve(self, path, headers, body):
        with self.drained:
            if self.closing:
                return None
            self.active += 1
        try:
            return super().serve(path, headers, body)
        finally:
            with self.drained:
                self.active -= 1
                self.drained.notify_all()

    def __exit__(self, *args):
        with self.drained:
            self.closing = True
        super().__exit__(*args)
        with self.drained:
            _expect(self.drained.wait_for(lambda: self.active == 0, timeout=2), "isolation", "model handlers did not settle")


class Gate:
    """Admission can race the frame reader. Never hold the endpoint lock while waiting."""

    def __init__(self, fingerprint, clock, deadline):
        self.fingerprint, self.clock, self.deadline = fingerprint, clock, deadline
        self.changed = threading.Condition()
        self.refused = None
        self.turn = 0
        self.seen = False
        self.cancel_at = math.inf

    def _refuse(self, why):
        if not self.refused:
            self.refused = why
            self.cancel_at = self.clock() + 1
        self.changed.notify_all()
        return self.refused

    def begin(self, number):
        with self.changed:
            self.turn, self.seen = number, False

    def end(self, answered):
        with self.changed:
            if answered and not self.seen:
                self._refuse("missing assembly")
            self.turn = 0
            self.changed.notify_all()

    def observe(self, fact: Fact):
        if fact.tap != "assembly" or fact.actor != MAIN:
            return
        with self.changed:
            if not self.turn or fact.turn != self.turn or self.seen:
                self._refuse("unexpected assembly")
            elif fact.body.fingerprint != self.fingerprint:
                self._refuse("assembly differs from preview")
            self.seen = True
            self.changed.notify_all()

    def admit(self, actor):
        with self.changed:
            number = self.turn
            if not number:
                return self._refuse("request outside a turn")
            if actor == MAIN:
                until = min(self.deadline, self.clock() + 0.5)
                while not self.refused and self.turn == number and not self.seen:
                    remaining = until - self.clock()
                    if remaining <= 0:
                        return self._refuse("missing assembly")
                    self.changed.wait(timeout=remaining)
                if self.turn != number:
                    return self._refuse("turn already ended")
            if self.clock() >= self.deadline:
                return self._refuse("deadline")
            return self.refused

    def cancel(self):
        with self.changed:
            return self.clock() >= self.cancel_at

    def recorded(self, entry):
        if entry["outcome"] == "refused":
            # The host may close its socket in cancel. Let the 403 go out first.
            with self.changed:
                self.cancel_at = min(self.cancel_at, self.clock() + 0.025)


def _data_dirs(home: Path, data: dict[str, str]) -> dict[str, Path]:
    _expect(set(data) == set(ROOTS), "isolation", "missing data root")
    paths = {}
    reserved = [Path("in"), Path("native"), Path("material")]
    for key, raw in data.items():
        absolute = Path(raw)
        _expect(absolute.is_relative_to(home) and ".." not in absolute.parts, "isolation", "data outside grant")
        path = absolute.relative_to(home)
        _expect(not any(path.is_relative_to(p) or p.is_relative_to(path) for p in reserved), "isolation", "overlapping directories")
        reserved.append(path)
        paths[key] = path
    return paths


def _drop(home: Path, name: str, data: bytes | None) -> None:
    """Never give a live peer a chance to redirect an upload through a link."""
    path = Path(define.relative(name))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(home, flags)
    try:
        for part in ("in", *path.parent.parts):
            if data is not None:
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if data is None:
            os.unlink(path.name, dir_fd=fd)
        else:
            with os.fdopen(os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd), "wb") as stream:
                stream.write(data)
    finally:
        os.close(fd)


class _Trial:
    def __init__(self, root, host, plan, slot, timeout, interrupts, upstream, values):
        self.clock, self.utc = elapsed(), datetime.now(UTC).isoformat()
        self.root, self.host, self.plan, self.slot = root, host, plan, slot
        self.directory = root / "trials" / define.identifier(slot.task) / slot.arm / str(slot.rep)
        self.staged = root / "staged"
        self.phase = "hello"
        self.problem = self.thread = self.session = self.endpoint = self.gate = self.finish = None
        self.paths, self.released, self.turns = {}, {}, []
        self.interrupts, self.upstream, self.values = interrupts, upstream, dict(values)
        self.halt = False
        self.generations = set()
        self.deadline = timeout

    def fail(self, error):
        if self.problem:
            return
        if isinstance(error, Refused):
            self.problem = error.problem
        elif isinstance(error, Problem):
            self.problem = error
        elif isinstance(error, (ValueError, OSError)):
            self.problem = problem("isolation", error)
        else:
            self.problem = problem("infrastructure", error)

    def check_plan(self):
        expected = (canonical(plain(self.plan)) + "\n").encode()
        _expect(seal.read_file(self.root, "plan.sha256") == (self.plan.sha256 + "\n").encode(), "drift", "plan digest changed")
        _expect(seal.read_file(self.root, "plan.json") == expected, "drift", "plan changed")
        _expect(self.plan.runner_sha256 == runner_sha256(), "drift", "runner changed")
        _expect(seal.tree(self.staged) == self.plan.staged, "drift", "staged files changed")

    def observe(self, fact):
        self.gate.observe(fact)
        changed = self.plan.changed
        if fact.tap == "skill.activation" and changed["kind"] == "skill" and fact.body.name == changed["name"]:
            if fact.body.sha256 != changed["text_sha256"][self.slot.arm]:
                self.fail(problem("drift", "activated skill differs"))
        if fact.tap == "loaded" and changed["kind"] == "source":
            self.loaded(fact.body)

    def loaded(self, receipt):
        if self.plan.changed["kind"] != "source":
            return
        try:
            check_loaded(receipt, self.source, self.plan.changed)
            _expect(receipt.settings_sha256 == self.cell.preview.loaded.settings_sha256, "drift", "source settings changed")
        except PlanRefused as error:
            raise Refused("drift", error.detail) from error

    def cut(self, number, when):
        files = {}
        for key, path in self.paths.items():
            if when in ("before", "after") and key != "inputs":
                continue
            dest = self.directory / "files" / key if when == "final" else None
            inventory = seal.tree(self.session.home, dest, sub=path)
            files.update({logical(f"{key}/{name}"): sha for name, sha in inventory.items()})
        name = "final" if when == "final" else f"{number}-{when}"
        seal.write(self.directory / "cuts" / f"{name}.json", Cut(turn=number, when=when, files=files))
        _expect({k: v for k, v in files.items() if k.startswith("inputs/")} == self.released, "upload", f"unexpected inputs at {name}")

    def put(self, number, names):
        self.phase = "put"
        self.cut(number, "before")
        released = {}
        for name in names:
            staged = f"tasks/{self.slot.task}/files/{define.relative(name)}"
            data = seal.read_file(self.staged, staged)
            sha = hashlib.sha256(data).hexdigest()
            _expect(sha == self.plan.staged[staged], "drift", "upload changed")
            _drop(self.session.home, name, data)
            released[f"inputs/{name}"] = sha
        self.released.update(released)
        reply = self.session.call("put", {"turn": number, "names": list(names)})
        self.cut(number, "after")
        if isinstance(reply, Problem):
            raise Refused(reply.code, reply.detail)
        _expect(not reply.skipped and sorted(reply.accepted) == sorted(names), "upload", "upload not accepted")
        for name in names:
            try:
                _drop(self.session.home, name, None)
            except FileNotFoundError:
                pass  # A host may have moved the file.
        return released

    def turn(self, number, turn):
        released = self.put(number, turn.files)
        if self.interrupts.requested:
            self.fail(problem("infrastructure", "interrupted"))
            return False
        self.phase = "turn"
        start = int(self.clock() * 1000)
        self.endpoint.open_turn(number)
        self.gate.begin(number)
        reply = self.session.call("turn", {"turn": number, "text": self.cell.job.texts[number - 1]}, cancel=lambda: self.interrupts.requested or self.gate.cancel(), release=self.endpoint.release)
        self.gate.end(isinstance(reply, TurnEnd))
        end = math.ceil(self.clock() * 1000)
        snapshots, missing = {}, []
        answered = isinstance(reply, TurnEnd)
        if self.interrupts.requested and (not answered or reply.status == "cancelled"):
            self.fail(problem("infrastructure", "interrupted"))
        try:
            if not answered:
                raise Refused(reply.code, reply.detail)
            for name in turn.snapshots:
                key, path = logical(name).split("/", 1)
                try:
                    data = seal.read_file(self.session.home, str(self.paths[key] / path))
                except FileNotFoundError:
                    missing.append(name)
                    continue
                dest = self.directory / "snapshots" / str(number) / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as stream:
                    stream.write(data)
                snapshots[name] = hashlib.sha256(data).hexdigest()
            self.cut(number, "end")
        finally:
            self.turns.append(
                TurnRecord(
                    number=number,
                    run=reply.run if answered else None,
                    status=reply.status if answered else None,
                    stop=reply.stop if answered else None,
                    started_ms=start,
                    ended_ms=end,
                    released=released,
                    snapshots=snapshots,
                    missing=tuple(missing),
                    unplayed=self.endpoint.player.unplayed(),
                )
            )
        return reply.status == "completed" and not (reply.stop or self.session.timed_out or self.gate.refused or self.problem)

    def drive(self):
        session = self.session
        _place(self.plan.place, session.attested)
        manifest = _call(session, "hello")
        _expect(manifest.sha256 == self.plan.manifest.sha256, "drift", "manifest changed")
        self.phase = "open"
        # What a later turn says is nobody's business before that turn.
        private = bind(self.cell.job, session.home).model_copy(update={"script": (), "texts": self.cell.job.texts[:1]})
        if "source" in private.material:
            self.source = seal.tree(self.staged, sub=Path(self.cell.job.material["source"]))
        model = Model(base_url=self.endpoint.base_url, key=self.endpoint.key, dialect=self.upstream.dialect if self.upstream else dialect(manifest))
        opened = _call(session, "open", {"grant": plain(session.grant), "job": plain(private), "model": plain(model)})
        self.thread = opened.thread
        self.paths = _data_dirs(session.home, opened.data)
        if opened.loaded:
            self.loaded(opened.loaded)
        for number, turn in enumerate(self.task.turns, 1):
            if self.interrupts.requested:
                self.fail(problem("infrastructure", "interrupted"))
                break
            if not self.turn(number, turn):
                break
        self.phase = "finish"
        # A last reply can arrive just before expiry. Draining it is cleanup.
        session.deadline = max(session.deadline, self.clock() + GRACE)
        self.finish = _call(session, "finish")
        _expect(self.finish.quiescent, "isolation", "host did not settle")
        self.loaded(self.finish.loaded)
        self.phase = "exit"

    def harvest(self):
        if not hasattr(self.session, "home"):
            return
        try:
            native = seal.tree(self.session.home, self.directory / "native", sub=Path("native"))
            if self.finish:
                _expect(native == self.finish.native, "drift", "native inventory changed")
        except Exception as error:
            self.fail(error)
        if self.paths:
            try:
                self.cut(len(self.turns), "final")
            except Exception as error:
                self.fail(error)
        for key, path in bind(self.cell.job, self.session.home).material.items():
            files = seal.tree(self.session.home, sub=Path(path).relative_to(self.session.home))
            _expect(files == seal.tree(self.staged, sub=Path(self.cell.job.material[key])), "drift", "host modified staged materials")

    @contextmanager
    def visit(self, **options):
        session = Session(self.host, self.directory, place=self.plan.experiment.place, clock=self.clock, env=self.outside.env, **options)
        try:
            with session:
                self.interrupts.session = session
                yield session
        finally:
            self.interrupts.session = None
            # A failed launch can acquire a place that is released only on exit.
            self.released_place(session)

    def released_place(self, session):
        receipt = session.released
        if receipt:
            self.generations.add(receipt.generation)
        if session.attested is None and (receipt is None or receipt.clean is True):
            return
        if receipt is None or session.attested is None or receipt.generation != session.attested.generation or receipt.clean is not True:
            self.halt = True
            self.fail(problem("isolation", "place cleanup unverified"))

    def translate(self):
        def prepare(home):
            seal.tree(self.directory / "native", home / "native", readonly=True)

        with self.visit(timeout=10, journal="translate.jsonl", prepare=prepare) as replay:
            _place(self.plan.place, replay.attested)
            manifest = _call(replay, "hello")
            _expect(manifest.sha256 == self.plan.manifest.sha256, "drift", "translation manifest changed")
            native = Path(replay.grant.native)
            reply = replay.call("translate", {"native": str(native)})
            failure = replay.close()
            if failure and not (isinstance(reply, Problem) and reply.code == "unsupported"):
                self.fail(failure)
            _expect(seal.tree(self.directory / "native") == seal.tree(replay.home, sub=Path("native")), "drift", "translation modified native files")

    def execute(self):
        self.check_plan()
        self.task = self.plan.tasks[self.slot.task]
        self.cell = next(c for c in self.plan.cells if (c.task, c.arm) == (self.slot.task, self.slot.arm))
        _expect(self.cell.fingerprint == self.cell.preview.assembly.fingerprint, "drift", "invalid fingerprint")
        self.deadline = min(self.deadline if self.deadline is not None else math.inf, self.task.budget.wall_seconds)
        script, options = None, {}
        if self.upstream:
            options.update(upstream=self.upstream, values=self.values, max_tokens=self.task.budget.max_tokens, timeout=min(30.0, self.deadline))
        else:
            spec = define.load_script(self.staged / "scripts" / f"{self.slot.task}.yaml")
            script = spec.lower(self.plan.manifest.roots, self.cell.preview.calls)
        self.gate = Gate(self.cell.fingerprint, self.clock, self.deadline)
        self.endpoint = _TrialEndpoint(
            script, self.directory / "wire.jsonl", self.directory / "bodies", clock=self.clock, admit=self.gate.admit, on_request=self.gate.recorded, attribution=Attribution(list(self.plan.manifest.attribution)), **options
        )
        self.values["CHP_KEY"] = self.endpoint.key
        with Outside(self.directory / "egress.jsonl", clock=self.clock) as self.outside:
            self.sessions()
        self.check_plan()

    def sessions(self):
        with self.endpoint, self.visit(timeout=self.deadline - self.clock(), on_fact=self.observe, prepare=lambda home: install(self.cell.job, self.staged, home)) as self.session:
            self.session.deadline = self.deadline
            try:
                self.drive()
            except Exception as error:
                self.fail(error)
            finally:
                self.endpoint.release()
                if failure := self.session.close():
                    self.fail(failure)
                self.harvest()
        if self.finish and not self.problem and not self.interrupts.requested:
            self.translate()

    def run(self):
        self.directory.mkdir(parents=True, exist_ok=False, mode=0o700)
        try:
            self.execute()
        except Exception as error:
            self.fail(error)
        finally:
            session = self.session
            if not place.all_released(place.ledger_bytes(self.directory), self.generations):
                self.halt = True
                self.fail(problem("isolation", "place cleanup unverified"))
            for name in ("frames.jsonl", "wire.jsonl", "egress.jsonl", "host.log"):
                (self.directory / name).touch(exist_ok=True)
            refused = self.gate.refused if self.gate else None
            outcome = "fault" if self.problem or refused else "wall" if session and session.timed_out else "completed"
            record = TrialRecord(
                slot=self.slot,
                execution_id=self.plan.execution_id,
                plan_sha256=self.plan.sha256,
                outcome=outcome,
                phase=self.phase,
                problem=self.problem,
                refused=refused,
                thread=self.thread,
                turns=tuple(self.turns),
                script_faults=tuple(self.endpoint.player.faults) if self.endpoint else (),
                exit_code=session.exit_code if session else None,
                killed=session.killed if session else False,
                leftover=session.leftover if session else (),
                place=session.attested if session else None,
                home=str(session.home) if hasattr(session, "home") else None,
                released=session.released if session else None,
                started_utc=self.utc,
                wall_ms=math.ceil(self.clock() * 1000),
            )
            record = seal.seal(self.directory, record, self.values)
        return record


def _launch(plan: Plan, live: bool, url: str | None) -> tuple[Upstream | None, dict[str, str]]:
    upstream = plan.experiment.model
    if (plan.source == "live") != (upstream is not None):
        raise ValueError("model source differs from plan")
    if upstream and not live:
        raise ValueError("a live model requires --live on every run")
    for cell in plan.cells:
        relay.check_settings(cell.job)
    if not upstream:
        return None, {}
    if upstream.dialect not in plan.manifest.dialects:
        raise ValueError("unsupported upstream dialect")
    url = url or os.environ.get("CHP_UPSTREAM_URL")
    if not url or upstream.url != "sha256:" + digest(url):
        raise ValueError("CHP_UPSTREAM_URL missing or differs from plan")
    upstream = upstream.model_copy(update={"url": url})
    relay.check_upstream(upstream)
    return upstream, relay.resolve([upstream.key])


def _resume(root: Path, state: progress.Journal) -> None:
    if state.end == "cleanup":
        raise ValueError("place cleanup unverified")
    for order in state.recorded:
        trial = read_trial(root, state.plan.schedule[order], state.plan)
        if not place.trial_released(trial.record, trial.data):
            raise ValueError("place cleanup unverified")
    if any(receipt.clean is not True for receipt in place.reclaim(root)):
        raise ValueError("could not reclaim an earlier place")
    # A living owner is skipped by reclaim. That is no proof its place ended.
    recovered = place.reclaimed(root)
    for order in state.started - state.recorded:
        directory = trial_dir(root, state.plan.schedule[order])
        if not place.all_released(place.ledger_bytes(directory), recovered=recovered):
            raise ValueError("place cleanup unverified")


def run(archive: str | Path, host: Command, *, timeout: float | None = None, resume: bool = False, live: bool = False, upstream_url: str | None = None) -> tuple[TrialRecord, ...]:
    """Reserve a slot durably before any work. A started slot is never retried."""
    root = Path(archive)
    if root.is_file():
        root = root.parent
    records = []
    with progress.locked(root) as plan, _Interrupts() as interrupts:
        if schedule(plan.experiment) != plan.schedule:
            raise ValueError("invalid schedule")
        upstream, values = _launch(plan, live, upstream_url)
        with progress.writer(root, plan, resume) as (state, stream):
            if resume:
                _resume(root, state)
            if len(state.started) == len(plan.schedule) and state.end:
                return ()
            reason = "error"
            try:
                for slot in plan.schedule:
                    if slot.order in state.started:
                        continue
                    if interrupts.requested:
                        break
                    state.append(stream, "started", slot)
                    trial = _Trial(root, host, plan, slot, timeout, interrupts, upstream, values)
                    record = trial.run()
                    records.append(record)
                    state.append(stream, "recorded", slot)
                    if trial.halt:
                        reason = "cleanup"
                        break
                    if not place.all_released(place.ledger_bytes(trial.directory), trial.generations):
                        reason = "cleanup"
                        raise ValueError("place cleanup unverified after sealing")
                else:
                    reason = "completed" if state.started == state.recorded else "incomplete"
            finally:
                if interrupts.requested and reason != "cleanup":
                    reason = "interrupted"
                if state.writable:
                    state.append(stream, "ended", reason=reason)
        if interrupts.requested:
            raise KeyboardInterrupt
    return tuple(records)
