"""One process group and one deadline. No blocking pipe operations."""

from __future__ import annotations

import contextlib
import os
import selectors
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from candle.chp import peer
from candle.chp.dialects import canonical
from candle.chp.place import MARK, RULES, SCRATCH, Held, PlaceError
from candle.chp.records import Arrival, Place
from candle.chp.schema import Fact, Finished, Grant, Manifest, Opened, Preview, Problem, Put, Shape, Staged, TurnEnd

Command = str | Sequence[str]
_REPLIES = {"hello": Manifest, "stage": Staged, "preview": Preview, "open": Opened, "put": Put, "turn": TurnEnd, "finish": Finished, "translate": Finished, "cancel": Shape}
GRACE = 1.0
MAX_FRAMES = 50_000
MAX_BYTES = 64 * 1024 * 1024
MAX_LOG = 4 * 1024 * 1024


def elapsed() -> Callable[[], float]:
    origin = time.monotonic()
    return lambda: time.monotonic() - origin


def problem(code: str, detail: object) -> Problem:
    return Problem(code=code, detail=str(detail).encode("utf-8", "replace").decode()[:2000])


def _command(command: Command) -> list[str]:
    args = shlex.split(command) if isinstance(command, str) else list(command)
    if "/" in args[0]:
        args[0] = os.path.abspath(args[0])
    for i, arg in enumerate(args[1:], 1):
        if not arg.startswith("-") and (arg.startswith("./") or arg.endswith(".py")) and Path(arg).exists():
            args[i] = os.path.abspath(arg)
    return args


def _environment(home: Path) -> dict[str, str]:
    return {
        "HOME": str(home),
        "TMPDIR": str(home / "tmp"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.environ.get("PATH", os.defpath))),
        "LANG": "en_US.UTF-8",
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
        "NO_PROXY": "localhost,127.0.0.1",
        "UV_OFFLINE": "1",
    }


class Session:
    """Use as a context manager. Call close before harvesting the private home."""

    def __init__(
        self,
        host: Command,
        directory: Path,
        *,
        timeout: float = 30,
        clock: Callable[[], float] | None = None,
        journal: str = "frames.jsonl",
        on_fact: Callable[[Fact], None] | None = None,
        prepare: Callable[[Path], None] | None = None,
        env: dict[str, str] | None = None,
        place: Place | None = None,
        owners: Path | None = None,  # where ``places.jsonl`` goes, when ``directory`` does not outlive the runner
    ):
        self.clock = clock or elapsed()
        self.deadline = self.clock() + timeout
        self.host, self.directory, self.journal, self.on_fact = host, directory, journal, on_fact
        self.prepare, self.env = prepare, env or {}
        self.problem: Problem | None = None
        self.manifest: Manifest | None = None
        self.exit_code: int | None = None
        self.leftover: tuple[str, ...] = ()
        self.killed = self.timed_out = False
        self.place, self.attested, self.released, self._held = place or Place(), None, None, None
        self.owners, self._arrived = owners or directory, {}
        self._stack = contextlib.ExitStack()
        self._tmp = None
        self._proc = None
        self._state = "initial"
        self._buffer = bytearray()
        self._closed = False
        self._q = self._k = self._size = self._logs = self._lines = 0
        self._pending = {}
        self._replies = {}

    def __enter__(self):
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            self._journal = self._stack.enter_context((self.directory / self.journal).open("xb", buffering=0))
            self._log = self._stack.enter_context((self.directory / "host.log").open("ab", buffering=0))
            # Reclaim needs the generation and sandbox profile even after this process exits.
            self._tmp = tempfile.TemporaryDirectory(prefix=SCRATCH, delete=False, ignore_cleanup_errors=True)
            self.home = Path(self._tmp.name).resolve() / "home"
            for name in ("tmp", "in", "native"):
                (self.home / name).mkdir(parents=True)
            self.grant = Grant(home=str(self.home), drop=str(self.home / "in"), native=str(self.home / "native"))
            if self.prepare:
                self.prepare(self.home)
            if self.clock() >= self.deadline:
                self.problem = problem("deadline", "session setup")
                return self
            self._sel = self._stack.enter_context(selectors.DefaultSelector())
            command = _command(self.host)
            self._held = Held(self.place, self.owners, self.home, command)
            self._held.enter(self.directory, self.owners)
            self.attested = self._held.attested
            self._proc = subprocess.Popen(
                self._held.command(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, start_new_session=True, cwd=self.home, env={**_environment(self.home), **self.env, **self._held.env}, umask=0o077
            )
            for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                os.set_blocking(stream.fileno(), False)
                if stream is not self._proc.stdin:
                    self._sel.register(stream, selectors.EVENT_READ)
        except PlaceError as error:
            self.problem = problem(error.code, error)
        except Exception as error:
            self.problem = problem("infrastructure", error)
        return self

    def __exit__(self, *_):
        try:
            self.close()
            if self._held and self.released is None:  # the host never started
                self.released = self._held.release()
        finally:
            self._stack.close()
            if self._tmp and (self._held is None or self.released and self.released.clean is True):
                self._tmp.cleanup()

    def _journal_frame(self, way: str, frame: dict, at: float) -> None:
        if way == "out" and "model" in frame["args"]:
            args = frame["args"]
            frame = {**frame, "args": {**args, "model": {**args["model"], "key": "$CHP_KEY"}}}
        arrival = Arrival(way=way, frame=frame, at_ms=int(at * 1000))
        self._journal.write((canonical(peer.plain(arrival)) + "\n").encode())
        self._lines += 1
        if self._lines > MAX_FRAMES:
            raise peer.ProtocolError("frame flood")

    def _receive(self, frame: dict, at: float) -> None:
        if "q" not in frame:
            if self._state not in ("live", "translate"):
                raise peer.ProtocolError("fact outside an open session")
            fact = Fact.model_validate_json(canonical(frame))
            if fact.k != self._k + 1 or not self.manifest.tap(fact.tap):
                raise peer.ProtocolError("out of order or undeclared fact")
            self._k = fact.k
            if self.on_fact:
                self.on_fact(fact)
            return
        q = frame["q"]
        if type(q) is not int or q not in self._pending or set(frame) not in ({"q", "ok"}, {"q", "error"}):
            raise peer.ProtocolError("unexpected or duplicate reply")
        name = self._pending.pop(q)
        self._arrived[q] = at
        if name in ("finish", "translate", "stage", "preview"):
            self._state = "done"
        if "error" in frame:
            self.problem = Problem.model_validate_json(canonical(frame["error"]))
            return
        reply = _REPLIES[name].model_validate_json(canonical(frame["ok"]))
        if name == "hello":
            self.manifest, self._state = reply, "ready"
        self._replies[q] = reply

    def _pump(self, until: float) -> bool:
        """Drain both streams fairly, including while a large call is being written."""
        now = self.clock()
        if now >= until:
            raise TimeoutError("host deadline")
        writable = False
        for key, _ in self._sel.select(min(0.025, until - now)):
            if key.fileobj is self._proc.stdin:
                writable = True
                continue
            try:
                data = os.read(key.fd, 65536)
            except BlockingIOError:
                continue
            at = self.clock()
            if not data:
                self._sel.unregister(key.fileobj)
            if key.fileobj is self._proc.stderr:
                self._logs += len(data)
                if self._logs > MAX_LOG:
                    raise peer.ProtocolError("stderr flood")
                self._log.write(data)
                continue
            self._size += len(data)
            if self._size > MAX_BYTES:
                raise peer.ProtocolError("stdout flood")
            if not data:
                if self._buffer:
                    raise peer.ProtocolError("torn frame")
                if self._pending:
                    raise BrokenPipeError("host exited during a call")
                continue
            search_from = len(self._buffer)
            self._buffer.extend(data)
            start = 0
            while (end := self._buffer.find(b"\n", search_from)) >= 0:
                frame = peer.decode(bytes(self._buffer[start : end + 1]))
                self._journal_frame("in", frame, at)
                self._receive(frame, at)
                search_from = start = end + 1
            del self._buffer[:start]
            if len(self._buffer) > peer.MAX_LINE:
                raise peer.ProtocolError("oversized frame")
        return writable

    def _send(self, name: str, args: dict[str, Any]) -> int:
        now = self.clock()
        if now >= self.deadline:
            raise TimeoutError(name)
        self._q += 1
        frame = {"q": self._q, "call": name, "args": args, "ms": max(1, int((self.deadline - now) * 1000))}
        data = memoryview(peer.encode(frame))
        peer.decode(data.tobytes())
        self._journal_frame("out", frame, now)
        stream = self._proc.stdin
        self._sel.register(stream, selectors.EVENT_WRITE)
        try:
            while data:
                if self._pump(self.deadline):
                    with contextlib.suppress(BlockingIOError):
                        data = data[os.write(stream.fileno(), data) :]
        finally:
            self._sel.unregister(stream)
        self._pending[self._q] = name
        return self._q

    def call(self, name: str, args: dict | None = None, *, cancel: Callable[[], bool] | None = None, release: Callable[[], None] | None = None) -> Shape:
        """Returns a typed reply or a sticky Problem. A soft stop still needs both replies."""
        if self.problem:
            return self.problem
        try:
            allowed = {"initial": ("hello",), "ready": ("stage", "preview", "open", "translate"), "live": ("put", "turn", "finish")}
            if self._closed or name not in allowed.get(self._state, ()):
                raise peer.ProtocolError(f"unexpected call {name}")
            if name in ("open", "translate"):
                self._state = "live" if name == "open" else "translate"
            q = self._send(name, args or {})
            stopping = False
            while self._pending and not self.problem:
                if name == "turn" and not stopping and q in self._pending and (self.clock() >= self.deadline or (cancel and cancel())):
                    self.timed_out = self.clock() >= self.deadline
                    if self.manifest.cancel == "kill":
                        if self.timed_out:
                            raise TimeoutError("turn")
                        self.problem = problem("drift", "gate refused the turn")
                        break
                    stopping = True
                    self.deadline = self.clock() + GRACE
                    self._send("cancel", {})
                    if release:
                        release()
                try:
                    self._pump(self.deadline)
                except TimeoutError:
                    if name != "turn" or stopping:
                        raise
            if not self.problem:
                # A turn's end and the deadline can fall together. The moment the reply was read decides, not the moment somebody looks.
                self.timed_out |= name == "turn" and not stopping and self._arrived[q] > self.deadline
                return self._replies.pop(q)
        except TimeoutError as error:
            self.problem = problem("deadline", error)
        except OSError as error:
            self.problem = problem("infrastructure", error)
        except Exception as error:
            self.problem = problem("protocol", error)
        return self.problem

    def _kill(self) -> None:
        proc = self._proc
        running = proc.poll() is None
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            # Nobody is there, or on macOS only the host itself, exited and not reaped. What else is left is looked for by the place.
            pass
        else:
            self.killed = True
            if not running:
                self.leftover = (f"pgid:{proc.pid}",)
                self.problem = self.problem or problem("isolation", "a child outlived the host")
        try:
            self.exit_code = proc.wait(timeout=GRACE)
        except subprocess.TimeoutExpired:
            self.problem = problem("isolation", "host could not be reaped")

    def close(self) -> Problem | None:
        if self._closed or self._proc is None:
            return self.problem
        self._closed = True
        proc = self._proc
        try:
            proc.stdin.close()
            until = min(self.deadline, self.clock() + GRACE)
            while not self.problem and (self._sel.get_map() or proc.poll() is None):
                if proc.poll() is not None and self._sel.get_map():
                    # A child may hold a pipe open after the parent exits.
                    self._kill()
                self._pump(until)
            if proc.returncode and not self.problem:
                self.problem = problem("infrastructure", f"host exited {proc.returncode}")
        except TimeoutError:
            self.problem = problem("deadline", "host did not exit")
        except Exception as error:
            self.problem = problem("protocol", error)
        finally:
            try:
                self._kill()
            except OSError as error:
                self.problem = problem("isolation", error)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()
            self.released = self._held.release()
            if self.released.clean is not True:
                self.problem = problem("isolation", "it is not known that everything of this session has ended")
            elif self.released.found and not self.killed:
                self.leftover = self.released.found
                self.problem = self.problem or problem("isolation", "a child outlived the host")
            try:
                if any(p.name not in (self.home.name, MARK, RULES) for p in self.home.parent.iterdir()) or self.home.is_symlink() or not self.home.is_dir():
                    self.problem = problem("isolation", "invalid grant or write outside the grant")
            except OSError as error:
                self.problem = problem("isolation", error)
        return self.problem
