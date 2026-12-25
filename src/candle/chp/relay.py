"""A runner-owned connection to one configured model. Neither peer chooses the other's headers."""

from __future__ import annotations

import http.client
import ipaddress
import json
import math
import os
import re
import socket
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import suppress
from typing import Any
from urllib.parse import unquote, urlsplit

from candle.chp import dialects
from candle.chp.records import Upstream
from candle.chp.schema import Job, Setting

_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_REFERENCE = re.compile(r"\$\{?[A-Za-z_]")
_ROUTES = {name: suffix for suffix, name in dialects.DIALECTS.items()}
_LIMIT = 32 * 1024 * 1024


def check_settings(job: Job) -> None:
    """Indirect settings could change between preview and run, including in an override."""

    def check(value: Any) -> None:
        if isinstance(value, str):
            if _REFERENCE.search(value):
                raise ValueError("environment references in settings are forbidden")
        elif isinstance(value, dict):
            for key, item in value.items():
                check(key)
                check(item)
        elif isinstance(value, list | tuple):
            for item in value:
                check(item)

    check(job.settings)
    if isinstance(job.change, Setting):
        check((job.change.path, job.change.lever, job.change.value))
    for provision in job.provisions:
        check(provision.env)


def _name(name: str) -> None:
    if not isinstance(name, str) or not _NAME.fullmatch(name) or name in ("CHP_KEY", "CHP_UPSTREAM_URL"):
        raise ValueError("expected an environment variable name for a private credential")


def _fragments(value: str) -> Iterator[str]:
    yield value
    # A URL can surface in a log as user information or just the password.
    if "://" in value:
        try:
            url = urlsplit(value)
        except ValueError:
            raise ValueError("invalid credential URL") from None
        if url.username is not None:
            info = url.netloc.rsplit("@", 1)[0]
            yield info
            yield unquote(info)
            if url.password is not None:
                yield url.password
                yield unquote(url.password)


def replacements(values: Mapping[str, str]) -> dict[bytes, str]:
    """Map plain and JSON spellings to unambiguous public names, including URL fragments."""
    forms: dict[bytes, str] = {}
    for name, value in values.items():
        if name != "CHP_KEY":
            _name(name)
        if not isinstance(value, str) or not value.isprintable() or value != value.strip() or re.fullmatch(r"\$[A-Za-z_]\w*|\$\{[A-Za-z_]\w*\}", value):
            raise ValueError("invalid credential")
        for part in _fragments(value):
            if len(part) < 8:
                raise ValueError("credential or credential fragment too short")
            for spelling in (part, dialects.canonical(part)[1:-1], json.dumps(part)[1:-1]):
                raw = spelling.encode()
                if any(raw in f"${label}".encode() for label in values) or any(owner != name and (raw in other or other in raw) for other, owner in forms.items()):
                    raise ValueError("ambiguous credentials")
                forms[raw] = name
    return forms


def resolve(names: Iterable[str]) -> dict[str, str]:
    """Read only explicit names, once at launch. Never include a value in a diagnostic."""
    if isinstance(names, str):
        names = (names,)
    values = {}
    for name in names:
        _name(name)
        value = os.environ.get(name)
        if value is None:
            raise ValueError("missing provider credential")
        values[name] = value
    replacements(values)
    return values


def check_upstream(upstream: Upstream) -> None:
    """Validate the private configuration without resolving names or making a request."""
    _name(upstream.key)
    if upstream.dialect not in _ROUTES or not upstream.model.strip() or not upstream.model.isprintable() or _REFERENCE.search(upstream.model):
        raise ValueError("invalid upstream model or dialect")
    try:
        url = urlsplit(upstream.url)
        host = url.hostname
        if not host or url.username is not None or url.port == 0 or any(c in upstream.url for c in "?#\\") or re.search(r"[\x00-\x20\x7f]", upstream.url):
            raise ValueError
        if url.scheme != "https" and not (url.scheme == "http" and (host == "localhost" or ipaddress.ip_address(host).is_loopback)):
            raise ValueError
        if any(url.path.rstrip("/").endswith(path) and name != upstream.dialect for path, name in dialects.DIALECTS.items()):
            raise ValueError
        if host.lower() in upstream.model.lower() or "://" in upstream.model:
            raise ValueError
    except ValueError:
        raise ValueError("invalid upstream address") from None


def _lines(response: http.client.HTTPResponse) -> Iterator[bytes]:
    left = _LIMIT
    while line := response.readline(left + 1):
        left -= len(line)
        if left < 0:
            raise ValueError("oversized response")
        yield line


def _chunks(frame: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Fields a client concatenates across events, including streamed tool arguments."""
    if isinstance(frame.get("delta"), str):
        yield frame["type"] + str(frame.get("output_index", 0)), frame["delta"]
    for choice in frame.get("choices", ()):
        delta = choice.get("delta", {})
        if isinstance(delta.get("content"), str):
            yield "content", delta["content"]
        for index, call in enumerate(delta.get("tool_calls") or ()):
            slot = str(call.get("index", index))
            if isinstance(call.get("id"), str):
                yield "id" + slot, call["id"]
            for key, text in (call.get("function") or {}).items():
                if isinstance(text, str):
                    yield key + slot, text


class _Privacy:
    """Drop an unsafe answer. Hold events ending in a possible credential prefix until it is disambiguated."""

    def __init__(self, private: set[str], response: http.client.HTTPResponse):
        # A short or ordinary word, such as an organization called "default", is also a word a model may write.
        accounts = {v for k, v in response.getheaders() if len(v) >= 12 and not v.isalpha() and re.search("account|organization|project|authorization|api-key|cookie|tenant", k, re.I)}
        self.private = private | accounts
        self.spellings = self.private | {dialects.canonical(value)[1:-1] for value in self.private}
        self.pending: dict[str, str] = {}

    def check(self, raw: bytes, frame: dict[str, Any]) -> None:
        data = raw.decode() + "\n" + dialects.canonical(frame)
        response = frame.get("response") or frame
        if "output" in response:
            data += "\n" + "".join(part.get("text", "") for item in response["output"] if item.get("type") == "message" for part in item["content"])
        if any(term in data for term in self.spellings):
            raise ValueError("private response")
        for name, text in _chunks(frame):
            text = self.pending.pop(name, "") + text
            for term in self.private:
                if term in text:
                    raise ValueError("private response")
                for size in range(min(len(term) - 1, len(text)), len(self.pending.get(name, "")), -1):
                    if text.endswith(term[:size]):
                        self.pending[name] = term[:size]
                        break


def _receive(request: dialects.Request, response: http.client.HTTPResponse, private: set[str], emit: Callable[[bytes], None] | None) -> tuple[bytes, dict[str, Any], str | None]:
    kind = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
    if kind != ("text/event-stream" if request.stream else "application/json") or response.getheader("Content-Encoding", "identity").lower() != "identity":
        raise ValueError("unexpected transport")
    guard = _Privacy(private, response)
    answer = dialects.LiveAnswer(request)
    if not request.stream:
        length = response.length
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT or length is not None and length != len(raw):
            raise ValueError("invalid response size")
        frame = dialects.json_object(raw)
        answer.accept(frame)
        guard.check(raw, frame)
        return raw, answer.served(raw), answer.model

    body = bytearray()
    sent = 0
    for event, frame in dialects.events(_lines(response)):
        answer.accept(frame)
        guard.check(event, frame or {})
        body.extend(event)
        if answer.done:
            break
        if emit and not guard.pending:
            emit(bytes(body[sent:]))
            sent = len(body)
    raw = bytes(body)
    # The handler sends the terminal event only after the ledger commit.
    return raw, answer.served(raw), answer.model


class Relay:
    """One live trial, serialized by Endpoint so concurrent calls cannot outrun a token stop."""

    def __init__(self, upstream: Upstream, values: Mapping[str, str], timeout: float, max_tokens: int | None):
        check_upstream(upstream)
        if not math.isfinite(timeout) or timeout <= 0 or max_tokens is not None and max_tokens < 0:
            raise ValueError("invalid relay limit")
        replacements(values)
        key = values.get(upstream.key)
        if not key or not key.isascii() or any(c.isspace() for c in key) or "://" in key or key in upstream.model or key in upstream.url:
            raise ValueError("invalid upstream credential")
        self._key, self._timeout = key, timeout
        self._url = urlsplit(upstream.url)
        # The address is not among them: headers and errors of the provider never cross, and a model may well write
        # a public address in its answer. Refusing that would make a sound answer look like a broken provider.
        self._private = {key}
        self.model, self.dialect = upstream.model, upstream.dialect
        self._suffix = _ROUTES[self.dialect]
        base = self._url.path.rstrip("/") or "/v1"
        self._path = base if base.endswith(self._suffix) else base + self._suffix
        self._cap, self._spent = max_tokens, 0
        self._unknown = False
        self._closed = threading.Event()
        self._socket: socket.socket | None = None

    def stop(self) -> str | None:
        if self._closed.is_set():
            return "endpoint closed"
        if self._cap is not None:
            if self._spent >= self._cap:
                return "max_tokens"
            if self._unknown:
                return "usage unknown"
        return None

    def prepare(self, request: dialects.Request, path: str, body: bytes) -> bytes:
        if request.dialect != self.dialect or path.partition("?")[0] not in (self._suffix, "/v1" + self._suffix):
            raise ValueError("wrong route")
        value = dialects.json_object(body)
        choices = value.get("n", 1)
        if type(value.get("stream", False)) is not bool or type(choices) is not int or choices != 1:
            raise ValueError("unsupported request")
        value["model"] = self.model
        return dialects.canonical(value).encode()

    def close(self) -> None:
        self._closed.set()
        self._interrupt()

    def forward(self, request: dialects.Request, body: bytes, entry: dict[str, Any], emit: Callable[[bytes], None] | None) -> tuple[int, bytes]:
        """One attempt only. Never retain a provider error, reason phrase, header or exception."""
        connection = http.client.HTTPSConnection if self._url.scheme == "https" else http.client.HTTPConnection
        client = connection(self._url.hostname, self._url.port, timeout=self._timeout)
        timed_out = threading.Event()
        deadline = time.monotonic() + self._timeout

        def expire() -> None:
            timed_out.set()
            self._interrupt()

        timer = threading.Timer(self._timeout, expire)
        timer.start()
        asked = False
        try:
            client.connect()
            self._socket = client.sock
            if self._closed.is_set() or timed_out.is_set():
                raise TimeoutError
            asked = True
            client.request("POST", self._path, body, {"Authorization": "Bearer " + self._key, "Content-Type": "application/json", "Connection": "close"})
            with client.getresponse() as response:
                entry["upstream_status"] = response.status
                if response.status != 200:
                    return (response.status if 400 <= response.status < 600 else 502), b""
                raw, served, model = _receive(request, response, self._private, emit)
            if timed_out.is_set() or time.monotonic() > deadline:
                raise TimeoutError
            entry.update(served=served, served_model=model)
            total = (served["usage"] or {}).get("total_tokens")
            if total is None:
                self._unknown = True
            else:
                self._spent += total
            return 200, raw
        except TimeoutError:
            return 504, b""
        except (http.client.HTTPException, OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError, OverflowError):
            return (504 if timed_out.is_set() else 502), b""
        finally:
            timer.cancel()
            timer.join(timeout=0.5)
            self._socket = None
            client.close()
            if asked and "served" not in entry and entry.get("upstream_status") in (None, 200):
                # The provider may have worked, and charged, for an answer that never arrived whole.
                self._unknown = True
                entry["unsettled"] = True

    def _interrupt(self) -> None:
        active = self._socket
        if active is not None:
            with suppress(OSError):
                active.shutdown(socket.SHUT_RDWR)
