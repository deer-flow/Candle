"""The model endpoint that Candle owns, and the ledger of what reached it.

A host is given a base URL and a key and nothing else, so every request it makes
is seen here whatever the host reports. The ledger is therefore a witness that
does not depend on the host. It proves what arrived and what was served. It does
not prove why the host asked: whether two equal requests are a retry or two
decisions is the host's claim, which it can stamp on the request before it knows
the answer (``x-chp-call``, ``x-chp-actor``).

In script mode the endpoint answers from a script. A script has one track per
actor: ``turns`` for the main agent, and ``actors`` for any other, such as
``system:compaction``. A track of turns advances with the turn the runner
opened, so a host that asks for more than the turn holds is a fault of the
script and never of the agent.

``admit`` is the gate of the protocol. The runner decides there whether a run may
have a model at all, so an assembly that was never shown, or is not the planned
one, costs no request.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import socket
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from candle.chp import dialects, relay
from candle.chp.dialects import Call, DialectError, Request
from candle.chp.records import Upstream

MAIN = "main"
FAULT = "candle_script_fault"
MAX_BODY = 32 * 1024 * 1024
CALL_HEADER, ACTOR_HEADER = "x-chp-call", "x-chp-actor"


class ScriptFault(ValueError):
    """The script cannot answer the call. The test double is wrong, not the agent."""


@dataclass(frozen=True)
class Reply:
    """One step of a track, already in the host's own tool names."""

    text: str = ""
    calls: tuple[tuple[str, dict[str, Any]], ...] = ()
    block: bool = False
    status: int | None = None  # fail with this HTTP status
    drop: bool = False  # close the connection without an answer
    code: str | None = None
    message: str = "scripted provider failure"
    times: int | None = None  # how many calls of the step fail; None is all of them

    @property
    def fails(self) -> bool:
        return self.status is not None or self.drop


@dataclass(frozen=True)
class Script:
    turns: tuple[tuple[Reply, ...], ...]
    # One answer for every call of an actor that has no turns of its own.
    actors: dict[str, Reply] = field(default_factory=dict)


@dataclass
class _Step:
    turn: int
    step: int
    key: str
    attempts: int = 0
    answered: bool = False


class Attribution:
    """Who asked, read from the request by rules the host declared before the run.

    A rule is data, so it is sealed with the plan and replayed offline:
    ``{"header": "x-codex-turn-metadata", "json": "request_kind", "map": {"compaction": "system:compaction"}}``.
    The first rule that yields an actor wins. A request no rule names is the main agent's.
    """

    def __init__(self, rules: list[dict[str, Any]] | None = None):
        self.rules = [{"header": ACTOR_HEADER}, *(rules or [])]

    def actor(self, headers: dict[str, str]) -> tuple[str, str]:
        """The actor, and ``stamped`` or ``default``."""
        for rule in self.rules:
            value: Any = headers.get(rule["header"].lower())
            if value is None:
                continue
            if "json" in rule:
                try:
                    value = json.loads(value).get(rule["json"])
                except (ValueError, AttributeError):
                    continue
            if "map" in rule:
                value = rule["map"].get(value) if isinstance(value, str) else None
            if isinstance(value, str) and value:
                return value, "stamped"
        return MAIN, "default"


class Player:
    """Chooses the step that answers a request. One lock serializes every choice."""

    def __init__(self, script: Script):
        self.script = script
        self.turn = -1
        self.last: _Step | None = None
        self.faults: list[str] = []

    def open_turn(self, turn: int) -> None:
        self.turn, self.last = turn, None

    def unplayed(self) -> int:
        """How many steps of the open turn were never answered."""
        if not 0 <= self.turn < len(self.script.turns):
            return 0
        done = 0 if self.last is None else self.last.step + self.last.answered
        return len(self.script.turns[self.turn]) - done

    def choose(self, actor: str, key: str) -> tuple[Reply, dict[str, Any]]:
        if actor != MAIN:
            reply = self.script.actors.get(actor)
            if reply is None:
                raise ScriptFault(f"the script has no answer for {actor}")
            return reply, {"track": actor}
        if not 0 <= self.turn < len(self.script.turns):
            raise ScriptFault("a call arrived with no turn open" if self.turn < 0 else f"the script has no turn {self.turn + 1}")
        steps, last = self.script.turns[self.turn], self.last
        if last is None:
            last = _Step(self.turn, 0, key)
        elif last.answered and last.key != key:
            last = _Step(self.turn, last.step + 1, key)
        # An unanswered step, or the same request again, is played again.
        if last.step >= len(steps):
            raise ScriptFault(f"turn {self.turn + 1} of the script has {len(steps)} steps, and the host asked for another")
        last.attempts, last.key, self.last = last.attempts + 1, key, last
        reply = steps[last.step]
        if reply.fails and reply.times is not None and last.attempts > reply.times:
            reply = Reply(reply.text, reply.calls)
        last.answered = not (reply.fails or reply.block)
        return reply, {"track": MAIN, "turn": last.turn + 1, "step": last.step + 1, "attempt": last.attempts}


class Endpoint:
    """One trial's model endpoint. Use as a context manager."""

    def __init__(
        self,
        script: Script | None,
        ledger: Path,
        bodies: Path,
        *,
        attribution: Attribution | None = None,
        admit: Callable[[str], str | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        on_request: Callable[[dict[str, Any]], None] | None = None,
        upstream: Upstream | None = None,
        values: Mapping[str, str] | None = None,
        max_tokens: int | None = None,
        timeout: float = 30.0,
    ):
        if (script is None) == (upstream is None):
            raise ValueError("select exactly one model source")
        self._relay = relay.Relay(upstream, values if values is not None else relay.resolve([upstream.key]), timeout, max_tokens) if upstream else None
        self._stream = threading.local()
        self.player, self.attribution = Player(script or Script(())), attribution or Attribution()
        self.key = f"chp-{secrets.token_hex(16)}"
        self._ledger, self._bodies, self._clock, self._on_request = ledger, bodies, clock, on_request
        self._admit = admit
        self._lock, self._released = threading.Lock(), threading.Event()
        self.records: list[dict[str, Any]] = []
        self._server: ThreadingHTTPServer | None = None

    def __enter__(self) -> Endpoint:
        self._bodies.mkdir(parents=True, exist_ok=True)
        self._ledger.touch(exist_ok=False)
        endpoint = self

        class Handler(_Handler):
            owner = endpoint

        self._server = _Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("the endpoint is not open")
        return f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    def open_turn(self, number: int) -> None:
        with self._lock:
            self.player.open_turn(number - 1)

    def release(self) -> None:
        """End every blocked call, once the runner has cancelled the turn."""
        self._released.set()
        if self._relay is not None:
            self._relay.close()

    def _store(self, data: bytes) -> str:
        name = hashlib.sha256(data).hexdigest()
        path = self._bodies / name
        if not path.exists():
            path.write_bytes(data)
        return name

    def _record(self, entry: dict[str, Any]) -> None:
        """Append one line. The caller holds the lock."""
        entry = {"seq": len(self.records) + 1, **entry}
        self.records.append(entry)
        with self._ledger.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(dialects.canonical(entry) + "\n")
        if self._on_request is not None:
            self._on_request(entry)

    def serve(self, path: str, headers: dict[str, str], body: bytes) -> tuple[int, str, bytes] | None:
        """Answer one request, or ``None`` to close the connection without an answer."""
        at = self._clock()
        actor, basis = self.attribution.actor(headers)
        # May wait, so it runs outside the lock: the runner holds a run's first request until it has the run's assembly.
        refusal = self._admit(actor) if self._admit is not None else None
        with self._lock:
            entry: dict[str, Any] = {"at": at, "path": path, "turn": self.player.turn + 1, "actor": actor, "actor_basis": basis, "claimed_call": headers.get(CALL_HEADER), "body_sha256": self._store(body)}
            if self._relay is not None:
                entry.update(requested_model=self._relay.model, upstream_status=None, served_model=None)
                if refusal is None:
                    refusal = self._relay.stop() if entry["turn"] else "request outside a turn"
            if refusal is not None:
                self._record({**entry, "outcome": "refused", "refusal": refusal, "status": 403})
                return 403, "application/json", _error(refusal, "candle_refused")
            if self._relay is not None:
                return self._forward(self._relay, body, entry)
            try:
                request = dialects.read(path, body)
                entry |= {"dialect": request.dialect, "messages": len(request.messages), "input_sha256": request.sha256}
                reply, position = self.player.choose(actor, entry["claimed_call"] or request.sha256)
            except (DialectError, ScriptFault) as error:
                self.player.faults.append(str(error))
                self._record({**entry, "outcome": "fault", "fault": str(error), "status": 400})
                return 400, "application/json", _error(str(error), FAULT)
            entry["script"] = position
            if reply.fails:
                self._record({**entry, "outcome": "dropped" if reply.drop else "failed", "status": reply.status})
                return None if reply.drop else (reply.status or 500, "application/json", _error(reply.message, reply.code or "scripted_failure"))
            if reply.block:
                self._record({**entry, "outcome": "blocked", "status": None})
            else:
                return self._answer(request, reply, entry)
        self._released.wait()
        return None

    def _forward(self, live: relay.Relay, body: bytes, entry: dict[str, Any]) -> tuple[int, str, bytes] | None:
        try:
            request = dialects.read(entry["path"], body)
            prepared = live.prepare(request, entry["path"], body)
            entry.update(dialect=request.dialect, messages=len(request.messages), input_sha256=request.sha256)
        except (ValueError, KeyError, AttributeError, TypeError, RecursionError, OverflowError):
            self._record({**entry, "outcome": "fault", "fault": "invalid model request", "status": 400})
            return 400, "application/json", _error("invalid model request", "invalid_request")

        status, raw = live.forward(request, prepared, entry, getattr(self._stream, "emit", None))
        if status == 200:
            self._store(raw)
            self._record({**entry, "outcome": "answered", "status": 200})
            return 200, "text/event-stream" if request.stream else "application/json", raw
        if getattr(self._stream, "sent", 0):
            # Headers have already gone out. Leave the chunked transfer visibly incomplete.
            self._record({**entry, "outcome": "dropped", "status": None})
            return None
        self._record({**entry, "outcome": "failed", "status": status})
        return status, "application/json", _error("model request failed", "provider_error")

    def _answer(self, request: Request, reply: Reply, entry: dict[str, Any]) -> tuple[int, str, bytes]:
        number = len(self.records) + 1
        position = entry["script"]
        # The same step answers a retry with the same call ids.
        stem = f"{position['turn'] - 1}_{position['step'] - 1}" if "step" in position else f"s{number}"
        calls = tuple(Call(f"call_{stem}_{index}", name, args) for index, (name, args) in enumerate(reply.calls))
        usage = dialects.estimate(request, reply.text, calls)
        kind, data = dialects.answer(request, f"resp_{number}", reply.text, calls, usage)
        served = {"text_sha256": dialects.digest(reply.text), "calls": [{"id": call.id, "name": call.name, "args_sha256": dialects.digest(call.args)} for call in calls], "usage": usage, "body_sha256": self._store(data)}
        self._record({**entry, "outcome": "answered", "status": 200, "served": served})
        return 200, kind, data


def _error(message: str, code: str) -> bytes:
    return json.dumps({"error": {"message": message, "type": code, "code": code}}).encode()


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that went away is the host's business; the ledger already has its request."""


class _Handler(BaseHTTPRequestHandler):
    owner: Endpoint
    protocol_version = "HTTP/1.1"
    timeout = 10

    def log_message(self, *_: Any) -> None:
        pass

    def _send(self, status: int, kind: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _event(self, data: bytes) -> None:
        if not self.owner._stream.sent:
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("transfer-encoding", "chunked")
            self.end_headers()
        self.owner._stream.sent += len(data)
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")

    def _authorized(self) -> bool:
        given = self.headers.get("authorization", "")
        if hmac.compare_digest(given.encode(), f"Bearer {self.owner.key}".encode()):
            return True
        self.close_connection = True
        self._send(401, "application/json", _error("unknown key", "unauthorized"))
        return False

    def do_GET(self) -> None:  # noqa: N802
        if self._authorized():
            self._send(200, "application/json", b'{"object":"list","data":[],"models":[]}')

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            return
        length = self.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 9 or int(length) > MAX_BODY or self.headers.get("content-encoding", "identity") != "identity" or "transfer-encoding" in self.headers or len(self.headers.get_all("content-length")) != 1:
            self.close_connection = True
            self._send(400, "application/json", _error("the endpoint reads plain bodies with a length", FAULT))
            return
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            self.close_connection = True
            return
        stream = self.owner._stream
        stream.emit, stream.sent = self._event, 0
        try:
            answer = self.owner.serve(self.path, {name.lower(): value for name, value in self.headers.items()}, body)
        finally:
            del stream.emit
        if answer is None:
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        if stream.sent:
            self._event(answer[2][stream.sent :])
            self.wfile.write(b"0\r\n\r\n")
            return
        self._send(*answer)
