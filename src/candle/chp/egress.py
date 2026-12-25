"""Outside traffic, as far as the runner can see it without a sandbox.

``Outside`` is a proxy that records where a program wants to go and refuses. The
runner names it in the proxy variables of a session. A program that ignores those
variables is not seen, so an entry proves an attempt, and no entry proves nothing.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from candle.chp.dialects import canonical

LOOPBACK = "127.0.0.1,localhost,::1"


class Outside:
    """Use as a context manager. Each attempt is one line of ``egress.jsonl``: when, method, host, port. Never a path or a header."""

    def __init__(self, ledger: Path, *, clock: Callable[[], float] = time.monotonic):
        self._ledger, self._clock, self._lock = ledger, clock, threading.Lock()
        self.records: list[dict[str, Any]] = []
        self._server: ThreadingHTTPServer | None = None

    def __enter__(self) -> Outside:
        self._ledger.touch(exist_ok=False)
        outside = self

        class Handler(_Handler):
            owner = outside

        self._server = _Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    @property
    def env(self) -> dict[str, str]:
        """The variables that send a program's traffic here. Loopback stays direct, or the model endpoint would be cut off."""
        if self._server is None:
            raise RuntimeError("the proxy is not open")
        url = f"http://127.0.0.1:{self._server.server_address[1]}"
        names = {"HTTP_PROXY": url, "HTTPS_PROXY": url, "ALL_PROXY": url, "NO_PROXY": LOOPBACK}
        return names | {name.lower(): value for name, value in names.items()}

    def record(self, method: str, host: str, port: int | None) -> None:
        with self._lock:
            entry = {"seq": len(self.records) + 1, "at": self._clock(), "method": method, "host": host, "port": port}
            self.records.append(entry)
            with self._ledger.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(canonical(entry) + "\n")


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that went away has already been recorded."""


class _Handler(BaseHTTPRequestHandler):
    owner: Outside
    timeout = 10

    def log_message(self, *_: Any) -> None:
        pass

    def _refuse(self) -> None:
        try:
            target = urlsplit(f"//{self.path}" if self.command == "CONNECT" else self.path)
            host, port = target.hostname, target.port
        except ValueError:
            host, port = None, None
        self.owner.record(self.command, host or "unreadable", port)
        self.close_connection = True
        self.send_response(403)
        self.send_header("content-length", "0")
        self.send_header("connection", "close")
        self.end_headers()
        try:
            self.connection.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    do_CONNECT = do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = do_OPTIONS = _refuse  # noqa: N815
