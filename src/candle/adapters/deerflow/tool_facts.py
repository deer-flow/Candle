"""Read what a DeerFlow tool call returned into the neutral ``ToolResultFacts``.

The names of DeerFlow's message fields, and the LangGraph values a tool can
return, stay in this module. It imports neither the host nor a model SDK, so
the shapes can be tested offline.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from candle.core.evidence import ToolResultFacts, canonical_sha256
from candle.core.evidence.records import ToolMessageFact, ToolStamp, ToolTransform, content_text, message_role

STAMP_KEY = "deerflow_tool_meta"
TRANSFORMS_KEY = "deerflow_tool_transforms"


def _tool_message_fact(message: Any) -> ToolMessageFact:
    if isinstance(message, Mapping):
        # LangGraph accepts message dictionaries inside Command updates.
        kwargs = {**message, **message.get("additional_kwargs", {})}
        message_id, call_id, name = message.get("id"), message["tool_call_id"], message.get("name")
        content, status = message["content"] or "", kwargs.get("status", "success")
    else:
        kwargs = message.additional_kwargs or {}
        message_id, call_id, name = message.id, message.tool_call_id, message.name
        content, status = message.content, message.status
    # Read as they are: a stamp or a trail of another shape fails validation
    # and becomes a gap. It must not read as a result without one.
    stamp = kwargs.get(STAMP_KEY)
    if stamp is not None:
        stamp = ToolStamp(status=stamp["status"], error_type=stamp.get("error_type"), source=stamp.get("source"))
    trail = kwargs.get(TRANSFORMS_KEY, [])
    # Never consume an iterator belonging to the caller.
    if not isinstance(trail, list) or not all(isinstance(item, dict) for item in trail):
        raise ValueError("a tool transform trail must be a list of objects")
    transforms = tuple(ToolTransform(kind=item["kind"], by=item.get("by"), version=item.get("version"), source_sha256=item.get("source_sha256")) for item in trail)
    return ToolMessageFact(
        message_id=message_id,
        tool_call_id=call_id,
        name=name,
        chars=len(content_text(content)),
        content_sha256=canonical_sha256(content),
        status=status,
        stamp=stamp,
        transforms=transforms,
    )


def _command_messages(command: Any) -> list[Any] | None:
    """The messages in a ``Command``'s update, or ``None`` when the update cannot be read."""
    update = command.update
    if update is None:
        return []
    if isinstance(update, Mapping):
        found = [update["messages"]] if "messages" in update else []
    elif isinstance(update, (list, tuple)) and all(isinstance(item, tuple) and len(item) == 2 for item in update):
        found = [value for key, value in update if key == "messages"]
    else:
        return None
    return [message for value in found for message in (value if isinstance(value, list) else [value])]


def _is_tool_message(message: Any) -> bool:
    # A dictionary inside a Command names its role under either key.
    role = message.get("role", message.get("type")) if isinstance(message, Mapping) else message_role(message)
    return role == "tool"


def tool_result_facts(result: Any) -> ToolResultFacts:
    """Digest what a tool call returned. No content leaves this function.

    A tool returns a ``ToolMessage``, or a ``Command`` whose update can hold
    several, or a list of both. Types are told apart by their shape, because
    this module imports no model SDK.
    """
    listed = isinstance(result, list)
    messages: list[Any] = []
    for item in result if listed else [result]:
        if message_role(item) == "tool" and hasattr(item, "tool_call_id"):
            messages.append(item)
        elif hasattr(item, "update") and hasattr(item, "goto"):
            held = _command_messages(item)
            if held is None:
                return ToolResultFacts(outcome="returned", result="other")
            messages.extend(held)
        else:
            return ToolResultFacts(outcome="returned", result="other")
    kind = "list" if listed else "message" if messages and messages[0] is result else "command"
    tools = [message for message in messages if _is_tool_message(message)]
    return ToolResultFacts(outcome="returned", result=kind, messages=tuple(_tool_message_fact(message) for message in tools), other_messages=len(messages) - len(tools))
