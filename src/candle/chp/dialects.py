"""What a model request says, read from the bytes a host sent.

Two wire formats are read into one ``Request``: OpenAI Responses and OpenAI Chat
Completions. ``answer`` writes a scripted reply back in the format, and in the
transport (JSON or server-sent events), that the request asked for.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

CHARS_PER_TOKEN = 4
DIALECTS = {"/responses": "openai.responses", "/chat/completions": "openai.chat"}


class DialectError(ValueError):
    """The body is not a request this dialect can read."""


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: Any) -> str:
    """SHA-256 of the sorted, compact JSON of ``value``."""
    return hashlib.sha256(canonical(value).encode("utf-8", "surrogatepass")).hexdigest()


def content_digest(content: Any) -> str:
    """The digest of what a message says. A list of nothing but text parts says what its joined text says."""
    if isinstance(content, list) and content and all(isinstance(part, dict) and isinstance(part.get("text"), str) for part in content):
        content = "".join(part["text"] for part in content)
    return digest(content)


@dataclass(frozen=True)
class Call:
    """``name`` is ``<namespace>.<tool>`` for a tool the request offered inside a namespace."""

    id: str
    name: str
    args: Any


@dataclass(frozen=True)
class Message:
    role: str  # system | user | assistant | tool
    content: Any  # as sent: a string, or the list of its parts
    calls: tuple[Call, ...] = ()
    call_id: str | None = None  # the call a tool message answers
    item_id: str | None = None  # the id the host gave the message, when it sent one

    @property
    def text(self) -> str:
        if isinstance(self.content, str):
            return self.content
        if isinstance(self.content, list):
            return "".join(part.get("text", "") for part in self.content if isinstance(part, dict) and isinstance(part.get("text"), str))
        return "" if self.content is None else canonical(self.content)

    @property
    def sha256(self) -> str:
        return content_digest(self.content)

    @property
    def shape(self) -> list[Any]:
        """What the message says, without the ids a host may assign afresh."""
        return [self.role, self.content, [[call.name, call.args, call.id] for call in self.calls], self.call_id]


@dataclass(frozen=True)
class Request:
    dialect: str
    model: str | None
    stream: bool
    messages: tuple[Message, ...]
    tools: tuple[dict[str, Any], ...] = field(default=())

    @property
    def sha256(self) -> str:
        return digest([message.shape for message in self.messages])

    @property
    def system(self) -> tuple[Message, ...]:
        return tuple(message for message in self.messages if message.role == "system")

    @property
    def namespaces(self) -> dict[str, list[str]]:
        return {tool["name"]: [inner["name"] for inner in tool.get("tools") or [] if "name" in inner] for tool in self.tools if tool.get("type") == "namespace"}

    @property
    def tool_names(self) -> list[str]:
        """Every tool offered. A tool of a namespace is ``<namespace>.<tool>``; one the provider runs has only its type."""
        inner = [f"{space}.{name}" for space, names in self.namespaces.items() for name in names]
        flat = [name for tool in self.tools if tool.get("type") != "namespace" and isinstance(name := (tool.get("function") or tool).get("name") or tool.get("type"), str)]
        return sorted(inner + flat)


def _arguments(raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        return raw


_ROLES = {"system": "system", "developer": "system", "user": "user", "assistant": "assistant", "tool": "tool"}


def _role(value: Any) -> str:
    try:
        return _ROLES[value]
    except (KeyError, TypeError):
        raise DialectError(f"unknown message role {value!r}") from None


def _chat(body: dict[str, Any]) -> list[Message]:
    messages = []
    for item in body.get("messages") or []:
        calls = tuple(Call(call.get("id", ""), call["function"]["name"], _arguments(call["function"].get("arguments"))) for call in item.get("tool_calls") or [])
        messages.append(Message(_role(item.get("role")), item.get("content") if item.get("content") is not None else "", calls, item.get("tool_call_id"), item.get("id")))
    return messages


def _responses(body: dict[str, Any]) -> list[Message]:
    messages = [Message("system", body["instructions"])] if body.get("instructions") else []
    items = body.get("input") or []
    if isinstance(items, str):
        return [*messages, Message("user", items)]
    for item in items:
        kind = item.get("type", "message")
        if kind == "message":
            messages.append(Message(_role(item.get("role")), item.get("content"), item_id=item.get("id")))
        elif kind in ("function_call", "custom_tool_call"):
            arguments = _arguments(item.get("arguments")) if kind == "function_call" else item.get("input")
            messages.append(Message("assistant", "", (Call(item.get("call_id", ""), f"{item['namespace']}.{item['name']}" if item.get("namespace") else item["name"], arguments),), item_id=item.get("id")))
        elif kind in ("function_call_output", "custom_tool_call_output"):
            messages.append(Message("tool", item.get("output"), call_id=item.get("call_id"), item_id=item.get("id")))
        else:  # reasoning and other items stay visible, as what they are
            messages.append(Message("assistant", [item], item_id=item.get("id")))
    return messages


def read(path: str, body: bytes) -> Request:
    dialect = next((name for suffix, name in DIALECTS.items() if path.split("?")[0].endswith(suffix)), None)
    if dialect is None:
        raise DialectError(f"no dialect reads {path}")
    try:
        data = json.loads(body)
        messages = _chat(data) if dialect == "openai.chat" else _responses(data)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise DialectError(f"{dialect}: {type(error).__name__}") from error
    if not messages:
        raise DialectError(f"{dialect}: no messages")
    return Request(dialect, data.get("model"), data.get("stream") is True, tuple(messages), tuple(tool for tool in data.get("tools") or [] if isinstance(tool, dict)))


def _tokens(chars: int) -> int:
    return math.ceil(chars / CHARS_PER_TOKEN)


def _chars(content: Any, calls: tuple[Call, ...]) -> int:
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    listed = [{"name": call.name, "args": call.args, "id": call.id, "type": "tool_call"} for call in calls]
    return len(text) + (len(json.dumps(listed, ensure_ascii=False)) if listed else 0)


def estimate(request: Request, text: str, calls: tuple[Call, ...]) -> dict[str, int]:
    """Token counts by characters, so an arm that shrinks its prompt or tools counts lower."""
    asked = _tokens(sum(_chars(message.content, message.calls) for message in request.messages)) + _tokens(sum(len(json.dumps(tool, ensure_ascii=False)) for tool in request.tools))
    given = max(1, _tokens(_chars(text, calls)))
    return {"input_tokens": asked, "output_tokens": given, "total_tokens": asked + given}


def _events(events: list[tuple[str | None, Any]]) -> bytes:
    lines = [(f"event: {name}\n" if name else "") + f"data: {data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)}\n\n" for name, data in events]
    return "".join(lines).encode()


def _answer_chat(request: Request, reply_id: str, text: str, calls: tuple[Call, ...], usage: dict[str, int]) -> bytes:
    listed = [{"id": call.id, "type": "function", "function": {"name": call.name, "arguments": json.dumps(call.args, ensure_ascii=False)}} for call in calls]
    message: dict[str, Any] = {"role": "assistant", "content": text or (None if listed else "")}
    if listed:
        message["tool_calls"] = listed
    finish = "tool_calls" if listed else "stop"
    counts = {"prompt_tokens": usage["input_tokens"], "completion_tokens": usage["output_tokens"], "total_tokens": usage["total_tokens"]}
    base = {"id": reply_id, "created": 1, "model": request.model or "scripted"}
    if not request.stream:
        return json.dumps({**base, "object": "chat.completion", "choices": [{"index": 0, "message": message, "finish_reason": finish}], "usage": counts}, ensure_ascii=False).encode()
    base["object"] = "chat.completion.chunk"
    if listed:
        message["tool_calls"] = [{"index": index, **call} for index, call in enumerate(listed)]
    chunks = [{**base, "choices": [{"index": 0, "delta": message, "finish_reason": None}]}, {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}, {**base, "choices": [], "usage": counts}]
    return _events([*((None, chunk) for chunk in chunks), (None, "[DONE]")])


def _items(request: Request, reply_id: str, text: str, calls: tuple[Call, ...]) -> Iterator[dict[str, Any]]:
    if text:
        yield {"type": "message", "id": f"msg_{reply_id}", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": text, "annotations": []}]}
    for index, call in enumerate(calls):
        space, _, tool = call.name.partition(".")
        named = {"name": tool, "namespace": space} if space in request.namespaces else {"name": call.name}
        yield {"type": "function_call", "id": f"fc_{reply_id}_{index}", "call_id": call.id, **named, "arguments": json.dumps(call.args, ensure_ascii=False), "status": "completed"}


def _answer_responses(request: Request, reply_id: str, text: str, calls: tuple[Call, ...], usage: dict[str, int]) -> bytes:
    items = list(_items(request, reply_id, text, calls))
    counts = {**usage, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}
    final = {"id": reply_id, "object": "response", "created_at": 1, "model": request.model or "scripted", "status": "completed", "output": items, "usage": counts}
    final |= {"parallel_tool_calls": True, "tool_choice": "auto", "tools": [], "error": None, "incomplete_details": None, "instructions": None, "metadata": {}}
    if not request.stream:
        return json.dumps(final, ensure_ascii=False).encode()
    events: list[tuple[str | None, Any]] = [("response.created", {"type": "response.created", "response": {**final, "status": "in_progress", "output": [], "usage": None}})]
    for index, item in enumerate(items):
        events += [(f"response.output_item.{phase}", {"type": f"response.output_item.{phase}", "output_index": index, "item": item}) for phase in ("added", "done")]
    events.append(("response.completed", {"type": "response.completed", "response": final}))
    return _events([(name, {**data, "sequence_number": number}) for number, (name, data) in enumerate(events)])


def answer(request: Request, reply_id: str, text: str, calls: tuple[Call, ...], usage: dict[str, int]) -> tuple[str, bytes]:
    """The content type and the bytes of one successful reply."""
    write = _answer_chat if request.dialect == "openai.chat" else _answer_responses
    return ("text/event-stream" if request.stream else "application/json"), write(request, reply_id, text, calls, usage)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(pairs) != len(value):
        raise DialectError("duplicate JSON key")
    return value


def json_object(raw: bytes) -> dict[str, Any]:
    """The relay and the verifier must see the same object, including its model selector."""
    value = json.loads(raw.decode(), object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise DialectError("expected a JSON object")
    canonical(value).encode()  # Reject non-finite numbers and unpaired surrogates.
    return value


def events(lines: Iterable[bytes]) -> Iterator[tuple[bytes, dict[str, Any] | None]]:
    """Read complete SSE events. Leave comments, retry hints and provider event IDs behind."""
    data, fields = [], []
    event = None
    for wire in lines:
        if not wire.endswith(b"\n"):
            raise DialectError("torn event")
        line = wire.removesuffix(b"\n").removesuffix(b"\r")
        if line:
            name, _, value = line.partition(b":")
            if name == b"data":
                data.append(value.removeprefix(b" "))
                fields.append(wire)
            elif name == b"event":
                if event is not None:
                    raise DialectError("duplicate event type")
                event = value.strip().decode()
                fields.append(wire)
            continue
        if data:
            raw = b"\n".join(data)
            frame = None if raw == b"[DONE]" else json_object(raw)
            if event not in (None, "message", (frame or {}).get("type")):
                raise DialectError("event type mismatch")
            yield b"".join([*fields, wire]), frame
        data, fields, event = [], [], None
    if fields:
        raise DialectError("torn event")


def _string(value: Any) -> str:
    if not isinstance(value, str):
        raise DialectError("expected a string")
    return value


def _counts(raw: Any, chat: bool) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise DialectError("invalid usage")
    usage = raw.copy()
    if chat:
        for old, new in (("prompt_tokens", "input_tokens"), ("completion_tokens", "output_tokens")):
            if old in usage:
                if new in usage:
                    raise DialectError("ambiguous usage")
                usage[new] = usage.pop(old)
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        count = usage.get(key)
        if count is not None and (type(count) is not int or not 0 <= count < 2**63):
            raise DialectError("invalid usage count")
    return usage


def cached(usage: Any) -> int | None:
    """Input tokens the provider says it read from its cache."""
    for name in ("prompt_tokens_details", "input_tokens_details"):
        details = usage.get(name) if isinstance(usage, dict) else None
        count = details.get("cached_tokens") if isinstance(details, dict) else None
        if type(count) is int and count >= 0:
            return count
    return None


_CONTROLS = (
    "temperature",
    "top_p",
    "max_tokens",
    "max_completion_tokens",
    "max_output_tokens",
    "stop",
    "presence_penalty",
    "frequency_penalty",
    "reasoning",
    "reasoning_effort",
    "text",
    "verbosity",
    "tool_choice",
    "parallel_tool_calls",
    "response_format",
)


def _named(item: Any) -> Any:
    """An item without the ids that a host or a provider makes up."""
    if not isinstance(item, dict):
        return item
    rest = {k: v for k, v in item.items() if k not in ("id", "status", "call_id", "tool_call_id")}
    if isinstance(rest.get("tool_calls"), list):
        rest["tool_calls"] = [{k: v for k, v in call.items() if k != "id"} if isinstance(call, dict) else call for call in rest["tool_calls"]]
    return rest


def effect(body: bytes, home: str | None = None) -> str:
    """The digest of what one request asks of the model. Ids the host assigns are left out, and the trial's own directory has one name in every trial."""
    data = json.loads(body)
    items = data.get("messages") if "messages" in data else data.get("input")
    said = [_named(item) for item in items] if isinstance(items, list) else items
    text = canonical([data.get("instructions"), said, data.get("tools"), {name: data[name] for name in _CONTROLS if name in data}])
    if home:
        for name in (home, home.removeprefix("/private")):
            text = text.replace(json.dumps(name, ensure_ascii=False)[1:-1], "<home>")
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


class LiveAnswer:
    """Read the same units before forwarding and on replay. Only a complete answer earns a receipt."""

    def __init__(self, request: Request):
        self.chat = request.dialect == "openai.chat"
        self.stream = request.stream
        self.done = False
        self.model: str | None = None
        self.usage: dict[str, Any] | None = None
        self.text: list[str] = []
        self.calls: dict[int, dict[str, str]] = {}
        self.finish: str | None = None  # why the provider stopped: "stop", "tool_calls", "length", "content_filter"
        self._choice = False

    def _metadata(self, value: dict[str, Any]) -> None:
        if value.get("model") is not None:
            model = _string(value["model"])
            if self.model is not None and model != self.model:
                raise DialectError("model changed during answer")
            self.model = model
        if value.get("usage") is not None:
            self.usage = _counts(value["usage"], self.chat)

    def _chat(self, value: dict[str, Any]) -> None:
        if value.get("object") not in (None, "chat.completion.chunk" if self.stream else "chat.completion") or "output" in value:
            raise DialectError("expected chat")
        self._metadata(value)
        choices = value["choices"]
        if self.stream and choices == [] and "usage" in value:
            return
        if not isinstance(choices, list) or len(choices) != 1 or choices[0].get("index", 0) != 0:
            raise DialectError("expected one choice")
        self._choice = True
        if choices[0].get("finish_reason") is not None:
            self.finish = _string(choices[0]["finish_reason"])
        message = choices[0]["delta" if self.stream else "message"]
        if message.get("role", "assistant") != "assistant":
            raise DialectError("expected assistant")
        if message.get("content") is not None:
            self.text.append(_string(message["content"]))
        for position, call in enumerate(message.get("tool_calls") or ()):
            index = call.get("index", position)
            if type(index) is not int or index < 0:
                raise DialectError("invalid tool index")
            parts = self.calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
            function = call.get("function", {})
            parts["id"] += _string(call.get("id") or "")
            for key in ("name", "arguments"):
                parts[key] += _string(function.get(key) or "")

    def _response(self, value: dict[str, Any]) -> None:
        status = value.get("status", "completed")
        if status == "incomplete":
            # The answer is whole as far as it goes. The provider stopped it, and says why.
            reason = (value.get("incomplete_details") or {}).get("reason")
            self.finish = {"max_output_tokens": "length", "content_filter": "content_filter"}.get(reason)
        if value.get("object") not in (None, "response") or value.get("error") is not None or status != "completed" and self.finish is None or "choices" in value or not isinstance(value["output"], list):
            raise DialectError("expected a completed response")
        self._metadata(value)
        for item in value["output"]:
            kind = item["type"]
            if kind == "message":
                if item.get("role", "assistant") != "assistant" or not isinstance(item["content"], list):
                    raise DialectError("expected assistant output")
                for part in item["content"]:
                    if part.get("type", "output_text") == "output_text":
                        self.text.append(_string(part["text"]))
            elif kind in ("function_call", "custom_tool_call"):
                name = _string(item["name"])
                if item.get("namespace"):
                    name = _string(item["namespace"]) + "." + name
                raw = item["arguments" if kind == "function_call" else "input"]
                self.calls[len(self.calls)] = {"id": _string(item["call_id"]), "name": name, "arguments": _string(raw) if kind == "function_call" else canonical(raw)}

    def accept(self, value: dict[str, Any] | None) -> None:
        if self.done or (value is not None and value.get("error") is not None):
            raise DialectError("unexpected event")
        if value is None:
            if not self.stream or not self.chat or not self._choice:
                raise DialectError("unexpected terminator")
            self.done = True
        elif self.chat:
            self._chat(value)
            self.done = not self.stream
        elif not self.stream:
            self._response(value)
            self.done = True
        else:
            kind = _string(value["type"])
            response = value.get("response") or {}
            if not kind.startswith("response.") or kind in ("response.error", "response.failed") or response.get("error") is not None:
                raise DialectError("unexpected response event")
            if "model" in response:
                self._metadata({"model": response["model"]})
            if kind in ("response.completed", "response.incomplete"):
                self._response(value["response"])
                self.done = True

    def served(self, body: bytes) -> dict[str, Any]:
        if not self.done:
            raise DialectError("incomplete answer")
        calls = []
        for index in range(len(self.calls)):
            call = self.calls.get(index)
            if not call or not call["id"] or not call["name"]:
                raise DialectError("incomplete tool call")
            calls.append({"id": call["id"], "name": call["name"], "args_sha256": digest(_arguments(call["arguments"]))})
        return {"body_sha256": hashlib.sha256(body).hexdigest(), "text_sha256": digest("".join(self.text)), "calls": calls, "usage": self.usage, "finish": self.finish}


def live_served(request: Request, body: bytes) -> tuple[dict[str, Any], str | None]:
    """Recompute a live row from exactly the bytes served, without any provider settings."""
    answer = LiveAnswer(request)
    try:
        if request.stream:
            for _, frame in events(io.BytesIO(body)):
                answer.accept(frame)
        else:
            answer.accept(json_object(body))
        return answer.served(body), answer.model
    except (AttributeError, KeyError, TypeError, ValueError, IndexError, RecursionError, OverflowError):
        raise DialectError("invalid live answer") from None
