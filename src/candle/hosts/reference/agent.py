"""A synchronous chat loop. Only a model response can cause a tool call."""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

type Row = dict[str, Any]
SUMMARY = "system:compaction"
PROMPT = "Use relative paths under inputs/ (read only), work/ and deliver/. Write final files to deliver/ and present them to the user."


class Model(Protocol):
    base_url: str
    key: str
    name: str


@dataclass(frozen=True)
class Settings:
    at_messages: int = 24
    prompt: str = "Summarize the conversation, retaining decisions and instructions."
    output_limit: int = 4096
    decisions: int | None = None


def _tool(name: str, description: str, **properties: Row) -> Row:
    parameters = {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


_STRING = {"type": "string"}
TOOLS = [
    _tool("read", "Read a UTF-8 text file.", path=_STRING),
    _tool("write", "Create or replace a UTF-8 text file.", path=_STRING, content=_STRING),
    _tool("list", "List names in a directory.", path=_STRING),
    _tool("present", "Hand existing deliver/ files to the user.", paths={"type": "array", "items": _STRING}),
]


def local_path(roots: dict[str, Path], name: str) -> Path:
    """Check each component before opening a file, including a dangling link."""
    if not isinstance(name, str) or "\\" in name or any(ord(c) < 32 for c in name):
        raise ValueError("invalid path")
    root, *parts = name.split("/")
    if root not in roots or any(part in ("", ".", "..") for part in parts):
        raise ValueError("invalid path")
    path = roots[root]
    for part in parts:
        path /= part
        if path.is_symlink():
            raise ValueError("linked path")
    return path


class Journal:
    """Keep the native observations, including the actual messages, before notifying the adapter."""

    def __init__(self, path: Path, taps: tuple[str, ...], observe: Callable[[int, Row], None], markers: dict[str, str]):
        self.path, self.taps, self.observe = path, taps, observe
        self.markers = markers
        self.turn, self.run, self.line = 0, None, 0
        path.touch(exist_ok=False)

    def record(self, tap: str, actor: str = "main", **data: Any) -> None:
        if tap not in self.taps:
            return
        if tap == "model.request" or data.get("summary_input"):
            data["markers"] = self.markers
        row = dict(turn=self.turn, run=self.run, actor=actor, tap=tap, data=data)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        self.line += 1
        self.observe(self.line, row)


class Failed(Exception):
    def __init__(self, issue: Row):
        self.issue = issue


class Cancelled(Exception):
    pass


def address(model: Model) -> tuple[str, int, str]:
    url = urlsplit(model.base_url)
    host = "127.0.0.1" if url.hostname == "localhost" else url.hostname
    if url.scheme != "http" or not host or not ipaddress.ip_address(host).is_loopback or url.username or url.query or url.fragment:
        raise ValueError("expected a loopback HTTP endpoint")
    return host, url.port or 80, url.path.rstrip("/") + "/chat/completions"


class Agent:
    def __init__(self, model: Model, settings: Settings, roots: dict[str, Path], skills: dict[str, str], journal: Journal):
        self.address = address(model)
        self.model, self.settings, self.roots, self.skills = model, settings, roots, skills
        self.log = journal
        self.system = [{"role": "system", "content": PROMPT}]
        self.history: list[Row] = []
        self.summary: str | None = None
        self.cancelled = False
        self.connection: http.client.HTTPConnection | None = None
        self.deadline = 0.0

    def cancel(self) -> None:
        self.cancelled = True
        connection = self.connection
        sock = connection.sock if connection else None
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # The reply won the race.

    def check(self) -> None:
        if self.cancelled or time.monotonic() >= self.deadline:
            raise Cancelled

    def post(self, payload: Row, actor: str, call: str) -> tuple[int, Row]:
        host, port, path = self.address
        headers = {"Authorization": f"Bearer {self.model.key}", "Content-Type": "application/json", "x-chp-call": call, "x-chp-actor": actor}
        self.check()
        connection = http.client.HTTPConnection(host, port, timeout=max(0.001, self.deadline - time.monotonic()))
        self.connection = connection
        try:
            connection.connect()
            self.check()
            connection.request("POST", path, json.dumps(payload, ensure_ascii=False).encode(), headers)
            response = connection.getresponse()
            raw = response.read()
            try:
                return response.status, json.loads(raw)
            except ValueError:
                return response.status, {}
        finally:
            self.connection = None
            connection.close()

    def ask(self, messages: list[Row], actor: str = "main") -> Row:
        self.check()
        self.decisions[actor] += 1
        n, call = self.decisions[actor], uuid.uuid4().hex
        payload = dict(model=self.model.name, messages=messages)
        if actor == "main":
            payload["tools"] = TOOLS
        self.log.record("model.decision", actor, n=n, edge="open")
        pending = None
        try:
            for attempt in (1, 2):
                self.check()
                self.log.record("model.request", actor, n=n, attempt=attempt, call=call, payload=payload)
                started = time.monotonic()
                try:
                    status, result = self.post(payload, actor, call)
                except (OSError, http.client.HTTPException) as error:
                    self.check()
                    raise Failed(dict(where="model", cause="transport", code=type(error).__name__, retry="none")) from error
                elapsed = int(1000 * (time.monotonic() - started))
                if status != 200:
                    details = result.get("error") if isinstance(result, dict) else None
                    code = details.get("code") if isinstance(details, dict) else None
                    retryable = status == 429 or 500 <= status < 600
                    problem = dict(where="model", cause="script" if code == "candle_script_fault" else "provider", code=str(code or status), http=status)
                    if not retryable or attempt == 2:
                        raise Failed(dict(problem, retry="exhausted" if attempt == 2 else "none"))
                    pending = problem
                    self.log.record("issue", actor, **problem, retry="pending")
                    continue
                if not isinstance(result, dict) or not result.get("choices"):
                    raise Failed(dict(where="model", cause="empty", code="no_choice", retry="none"))
                if pending:
                    self.log.record("issue", actor, **pending, retry="recovered")
                choice = result["choices"][0]
                message = choice["message"]
                self.usage.append(result.get("usage"))
                if (usage := result.get("usage")) and usage.get("total_tokens") is not None:
                    self.actors[actor.split(":")[0]] += usage["total_tokens"]
                self.log.record("model.answer", actor, call=call, response=result, latency_ms=elapsed, summary_input=payload if actor == SUMMARY else None)
                if choice.get("finish_reason") == "length":
                    self.stop = dict(kind="limit", code="model_length")
                if not message.get("content") and (actor == SUMMARY or not message.get("tool_calls")):
                    raise Failed(dict(where="model", cause="empty", code="empty_message", retry="none"))
                return result
        except Failed as error:
            self.log.record("issue", actor, **error.issue)
            raise
        finally:
            self.log.record("model.decision", actor, n=n, edge="close")
        raise AssertionError("retry loop exhausted")

    def tool(self, name: str, args: Row) -> str:
        if name == "present":
            paths = args["paths"]
            if not isinstance(paths, list) or not paths:
                raise ValueError("expected files")
            for item in paths:
                if not local_path({"deliver": self.roots["deliver"]}, item).is_file():
                    raise ValueError("missing delivery")
            self.presented.extend(paths)
            return json.dumps(paths)
        path = local_path(self.roots, args["path"].rstrip("/") if name == "list" else args["path"])
        if name == "list":
            return "\n".join(sorted(p.name for p in path.iterdir()))
        if name == "read":
            return path.read_text(encoding="utf-8")
        if name == "write" and args["path"].split("/")[0] in ("work", "deliver"):
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(args["content"], encoding="utf-8")
            if args["path"].startswith("deliver/"):
                self.produced.append(args["path"])
            return "written"
        raise ValueError("unknown tool or read-only path")

    def invoke(self, response: str, call: Row) -> None:
        self.check()
        fn = call["function"]
        ref = dict(response=response, call=call["id"], name=fn["name"])
        for tap in ("tool.visible", "tool.raw"):
            self.log.record(tap, edge="enter", **ref)
        failure = None
        try:
            raw = self.tool(fn["name"], json.loads(fn["arguments"]))
        except (OSError, KeyError, ValueError, TypeError, AttributeError) as error:
            failure = type(error).__name__
            raw = f"{failure} executing {fn['name']}"
            self.log.record("issue", where="tool", code=failure, cause="agent", retry="none")
        self.log.record("tool.raw", edge="leave", **ref, text=raw, error=failure)
        visible = raw[: self.settings.output_limit]
        result = dict(role="tool", tool_call_id=call["id"], content=visible)
        details = dict(error=failure, original=raw if raw != visible else None)
        self.log.record("tool.visible", edge="leave", **ref, text=visible, **details)
        self.history.append(result)
        self.log.record("conversation", message=result, name=fn["name"], **details)

    def context(self) -> list[Row]:
        return [] if self.summary is None else [{"role": "system", "content": self.summary}]

    def compact(self) -> None:
        # Preserve the current user request and the entire latest tool batch.
        before = len(self.history)
        user = max(i for i, m in enumerate(self.history) if m["role"] == "user")
        batch = max((i for i in range(user + 1, before) if self.history[i]["role"] == "assistant"), default=before)
        if before >= self.settings.at_messages and (user or batch > user + 1):
            removed = self.history[:user] + self.history[user + 1 : batch]
            prompt = {"role": "system", "content": self.settings.prompt.replace("{messages}", "See the following messages.")}
            reply = self.ask([prompt, *self.context(), *removed], SUMMARY)
            if self.stop:
                return
            self.summary = reply["choices"][0]["message"]["content"]
            self.history = [self.history[user], *self.history[batch:]]
            self.log.record("context.rewrite", removed=removed, kept=len(self.history), inserted=self.summary)
            self.log.record("context.pass", removed=len(removed))
            self.log.record("conversation", message=self.context()[0], hidden=True)
        self.log.record("context.budget", before=before, after=len(self.history), protected=1 + before - batch, budget=self.settings.at_messages)

    def turn(self, text: str, ms: int) -> Row:
        self.deadline = time.monotonic() + ms / 1000
        self.decisions: Counter[str] = Counter()
        self.usage: list[Row | None] = []
        self.actors: Counter[str] = Counter(main=0, system=0, sub=0)
        self.presented: list[str] = []
        self.produced: list[str] = []
        self.stop = issue = None
        status = "completed"
        if self.log.turn == 1:
            for name, content in self.skills.items():
                injected = {"role": "system", "content": content}
                self.system.append(injected)
                self.log.record("skill.activation", name=name, text=content)
                self.log.record("conversation", hidden=True, message=injected)
        user = {"role": "user", "content": text}
        self.history.append(user)
        self.log.record("conversation", message=user)
        try:
            count = 0
            while True:
                if self.settings.decisions and count >= self.settings.decisions:
                    self.stop = dict(kind="limit", code="decisions")
                    break
                self.compact()
                if self.stop:
                    break
                reply = self.ask(self.system + self.context() + self.history)
                count += 1
                message = reply["choices"][0]["message"]
                self.history.append(message)
                if self.stop or not message.get("tool_calls"):
                    break
                for call in message["tool_calls"]:
                    self.invoke(reply["id"], call)
        except Failed as error:
            status, issue = "failed", error.issue
        except Cancelled:
            status = "cancelled"
        self.log.record("delivery", presented=self.presented, produced=self.produced)
        metered = all(u and u.get("total_tokens") is not None for u in self.usage)
        return dict(status=status, stop=self.stop, issue=issue, usage=self.usage, by_actor=dict(self.actors) if metered else None)

    def finish(self) -> None:
        self.log.record("thread.final", messages=self.history, summary=self.summary)
