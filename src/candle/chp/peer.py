"""The host's side of the boundary: strict lines in, strict lines out.

An adapter subclasses ``Host`` and calls ``serve``. It runs in the host's own
environment, as its own process; the runner never imports it. Standard output
belongs to the protocol. ``serve`` moves everything else the process prints to
standard error, so a library that prints cannot corrupt the stream.

Lines, one JSON object each:

    runner -> host   {"q": 1, "call": "hello", "ms": 10000, "args": {...}}
    host -> runner   {"q": 1, "ok": {...}}  or  {"q": 1, "error": {"code": ..., "detail": ...}}
    host -> runner   {"k": 1, "tap": ..., "turn": ..., "body": {...}}      any time between ``open`` and the end of ``finish``

One call is open at a time. ``cancel`` is the exception: it arrives while ``turn`` is open.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import sys
import threading
import traceback
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

from pydantic import TypeAdapter

from candle.chp.dialects import canonical
from candle.chp.schema import Actor, Change, Closure, Fact, Finished, Grant, Job, Manifest, Model, Opened, Preview, Problem, Provision, Put, Shape, Src, Staged, TurnEnd

MAX_LINE = 16 * 1024 * 1024
MAX_DEPTH = 64


class Refused(Exception):
    """An operation the host will not or cannot do. ``code`` is one of ``schema.ERRORS``."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.problem = Problem(code=code, detail=detail[:2000])  # type: ignore[arg-type]


class ProtocolError(ValueError):
    """A line that is no frame. The stream cannot be trusted after it."""


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ProtocolError("a key is given twice")
    return found


def _constant(name: str) -> Any:
    raise ProtocolError(f"{name} is not JSON")


def _depth(value: Any, left: int = MAX_DEPTH) -> None:
    if left == 0:
        raise ProtocolError("nested too deeply")
    for item in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        _depth(item, left - 1)


def decode(line: bytes) -> dict[str, Any]:
    """One frame. Strict: a repeated key, NaN, a torn or an oversized line is an error."""
    if len(line) > MAX_LINE or not line.endswith(b"\n"):
        raise ProtocolError("a line is too long" if len(line) > MAX_LINE else "the last line is torn")
    try:
        value = json.loads(line.decode("utf-8"), object_pairs_hook=_once, parse_constant=_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ProtocolError(type(error).__name__) from error
    if not isinstance(value, dict):
        raise ProtocolError("a frame is an object")
    _depth(value)
    return value


def encode(frame: dict[str, Any]) -> bytes:
    data = canonical(frame).encode("utf-8") + b"\n"
    if len(data) > MAX_LINE:
        raise ProtocolError("a line is too long")
    return data


def plain(shape: Shape) -> dict[str, Any]:
    return shape.model_dump(mode="json")


class Sender:
    """Numbers the facts, keeps each tap's account and commits to the whole stream."""

    def __init__(self, out: IO[bytes]):
        self._out, self._lock = out, threading.Lock()
        self._sha, self._k = hashlib.sha256(), 0
        self._opened: Counter[str] = Counter()
        self._written: Counter[str] = Counter()
        self._lost: dict[str, tuple[int, str]] = {}

    def frame(self, frame: dict[str, Any]) -> None:
        with self._lock:
            self._out.write(encode(frame))
            self._out.flush()

    def watch(self, tap: str) -> None:
        """An occasion the tap must report. Count it before trying to observe it."""
        with self._lock:
            self._opened[tap] += 1

    def lose(self, tap: str, reason: str) -> None:
        with self._lock:
            count, first = self._lost.get(tap, (0, reason))
            self._lost[tap] = (count + 1, first)

    def fact(self, tap: str, body: Shape, *, turn: int, run: str | None = None, actor: Actor = "main", src: Src | None = None, watched: bool = False) -> None:
        """Send one fact. ``watched`` says that ``watch`` already counted the occasion."""
        with self._lock:
            line = encode(plain(Fact(k=self._k + 1, tap=tap, turn=turn, run=run, actor=actor, body=body, src=src)))
            self._k += 1
            self._opened[tap] += not watched
            self._written[tap] += 1
            self._sha.update(line)
            self._out.write(line)
            self._out.flush()

    def closures(self, taps: tuple[str, ...]) -> dict[str, Closure]:
        with self._lock:
            return {tap: Closure(opened=self._opened[tap], written=self._written[tap], lost=self._lost.get(tap, (0, ""))[0], reason=self._lost.get(tap, (0, None))[1]) for tap in taps}

    @property
    def total(self) -> tuple[int, str]:
        with self._lock:
            return self._k, self._sha.hexdigest()


class Host:
    """What an adapter implements. Raise ``Refused`` for what the host cannot do; never approximate it."""

    send: Sender

    def hello(self) -> Manifest:
        raise NotImplementedError

    def stage(self, change: Change, grant: Grant) -> Staged:
        raise Refused("unsupported", "this host has no source or skill to export")

    def preview(self, job: Job, model: Model, grant: Grant) -> Preview:
        """Build what a run would build and call no model. ``model`` answers nothing here."""
        raise NotImplementedError

    def open(self, job: Job, model: Model, grant: Grant) -> Opened:
        raise NotImplementedError

    def put(self, turn: int, names: tuple[str, ...]) -> Put:
        """Give the agent the files that are now in ``Grant.drop``, and only those."""
        raise NotImplementedError

    def turn(self, number: int, text: str, ms: int) -> TurnEnd:
        """Run one turn to its end. Send the run's ``assembly`` fact before its first model request."""
        raise NotImplementedError

    def cancel(self) -> None:
        """Called on another thread while ``turn`` runs. ``turn`` must still return."""

    def finish(self) -> tuple[tuple[str, ...], bool, Shape | None]:
        """Settle everything, write ``Grant.native``, send the last facts. Returns the runs, quiescence and ``Loaded``."""
        raise NotImplementedError

    def translate(self, native: Path) -> None:
        """Send again, from sealed native files alone, the facts that carry a ``src``."""
        raise Refused("unsupported", "this host cannot translate its files offline")


def _tree(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(root.rglob("*")) if path.is_file() and not path.is_symlink()}


_CHANGE: TypeAdapter[Any] = TypeAdapter(Change)


class _Server:
    def __init__(self, host: Host, sender: Sender):
        self.host, self.send, self.manifest, self.grant = host, sender, None, None
        host.send = sender

    def _load(self, shape: type[Shape], value: Any) -> Any:
        return shape.model_validate_json(canonical(value))

    def _bind(self, args: dict[str, Any]) -> tuple[Job, Model, Grant]:
        self.job, self.grant = self._load(Job, args["job"]), self._load(Grant, args["grant"])
        return self.job, self._load(Model, args["model"]), self.grant

    def call(self, name: str, args: dict[str, Any], ms: int) -> Any:
        host = self.host
        match name:
            case "hello":
                self.manifest = host.hello()
                return self.manifest
            case "stage":
                return host.stage(_CHANGE.validate_json(canonical(args["change"])), self._load(Grant, args["grant"]))
            case "preview":
                return host.preview(*self._bind(args))
            case "open":
                return host.open(*self._bind(args))
            case "put":
                return host.put(args["turn"], tuple(args["names"]))
            case "turn":
                return host.turn(args["turn"], args["text"], ms)
            case "finish":
                runs, quiescent, loaded = host.finish()
                facts, sha = self.send.total
                return Finished(runs=runs, facts=facts, facts_sha256=sha, taps=self.send.closures(self.job.taps), native=_tree(Path(self.grant.native)), loaded=loaded, quiescent=quiescent)  # type: ignore[union-attr,arg-type]
            case "translate":
                host.translate(Path(args["native"]))
                facts, sha = self.send.total
                return Finished(runs=(), facts=facts, facts_sha256=sha, taps={}, native={}, quiescent=True)
            case _:
                raise Refused("protocol", f"no call is named {name!r}")

    def answer(self, frame: dict[str, Any]) -> None:
        try:
            self.send.frame({"q": frame["q"], "ok": plain(self.call(frame["call"], frame["args"], frame["ms"]))})
        except Refused as refused:
            self.send.frame({"q": frame["q"], "error": plain(refused.problem)})
        except Exception as error:  # noqa: BLE001 - the runner must hear of any failure
            traceback.print_exc()
            self.send.frame({"q": frame["q"], "error": plain(Problem(code="internal", detail=f"{type(error).__name__}: {error}"[:2000]))})


def serve(make: Callable[[], Host]) -> None:
    """Answer calls until standard input closes."""
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    server = _Server(make(), Sender(out))
    calls: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def read() -> None:
        try:
            while line := sys.stdin.buffer.readline(MAX_LINE + 1):
                frame = decode(line)
                if set(frame) != {"q", "call", "ms", "args"}:
                    raise ProtocolError("a call has q, call, ms and args")
                if frame["call"] == "cancel":
                    server.host.cancel()
                    server.send.frame({"q": frame["q"], "ok": {}})
                else:
                    calls.put(frame)
        except ProtocolError:
            traceback.print_exc()
        calls.put(None)

    threading.Thread(target=read, daemon=True).start()
    while (frame := calls.get()) is not None:
        server.answer(frame)


__all__ = ["Host", "Provision", "ProtocolError", "Refused", "Sender", "decode", "encode", "plain", "serve"]
