"""DeerFlow ``tools[].use`` adapter for Candle frozen Web Replay fixtures.

Loaded by an unmodified DeerFlow Gateway via ``resolve_variable(cfg.use, BaseTool)``
when Candle's runner injects ``controls.web_replay`` tools into a trial config.

Design invariants:
- Strictly ``replay_only``: never performs live network requests.
- Supports only serializable ``web_search`` and ``web_fetch`` tools (preserving
  ``(content, artifact)`` tuples for ``web_fetch`` via ``response_format="content_and_artifact"``).
- Separates ``provider_config`` (from ``controls.web_replay`` + DeerFlow's
  resolved ``ToolConfig.model_extra``) from ``call_args`` (only explicit
  non-``None`` tool arguments), so defaulted parameters never mask provider
  settings such as ``max_results``.
- Records every lookup (including misses before raising :class:`WebReplayCacheMissError`)
  into the trial's sealed ``web-replay.jsonl`` receipt.
"""

from __future__ import annotations

import asyncio
import atexit
import json
import os
import threading
from typing import Any

from langchain.tools import tool

from candle.core.web_replay import (
    WebReplayCacheMissError,
    WebReplayMode,
    WebReplayReceiptWriter,
    WebToolReplayStore,
    resolve_web_replay_binding_keys,
)

ENV_WEB_REPLAY_DB = "CANDLE_WEB_REPLAY_DB"
ENV_WEB_REPLAY_SCOPE = "CANDLE_WEB_REPLAY_SCOPE"
ENV_WEB_REPLAY_SNAPSHOT_SHA256 = "CANDLE_WEB_REPLAY_SNAPSHOT_SHA256"
ENV_WEB_REPLAY_RECEIPT_PATH = "CANDLE_WEB_REPLAY_RECEIPT_PATH"
ENV_WEB_REPLAY_TOOLS = "CANDLE_WEB_REPLAY_TOOLS"

_STORE_LOCK = threading.Lock()
_STORES: dict[tuple[str, str, str, str, tuple[bytes, ...]], WebToolReplayStore] = {}


def reset_replay_runtime() -> None:
    """Close and clear process-cached replay stores (used by tests and process exit)."""
    with _STORE_LOCK:
        stores = list(_STORES.values())
        _STORES.clear()
    for store in stores:
        try:
            store.close()
        except Exception:
            pass


atexit.register(reset_replay_runtime)


def _load_tool_specs() -> dict[str, dict[str, Any]]:
    raw = os.environ.get(ENV_WEB_REPLAY_TOOLS, "").strip()
    if not raw:
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError(f"{ENV_WEB_REPLAY_TOOLS} must be a JSON object")
    return parsed


def _resolve_provider_and_config(tool_name: str) -> tuple[str, dict[str, Any]]:
    """Return ``(provider_id, provider_config)`` separately from tool call arguments."""
    specs = _load_tool_specs()
    declared = specs.get(tool_name)
    provider = str(declared.get("provider") or "").strip() if isinstance(declared, dict) else ""
    cfg: dict[str, Any] = dict(declared.get("config") or {}) if isinstance(declared, dict) and isinstance(declared.get("config"), dict) else {}

    # Overlay DeerFlow's resolved ToolConfig extras (so $VAR credentials and
    # configured options like max_results reflect the Gateway's active config).
    try:
        from deerflow.config import get_app_config

        tool_cfg = get_app_config().get_tool_config(tool_name)
        if tool_cfg is not None and tool_cfg.model_extra:
            for key, value in tool_cfg.model_extra.items():
                if key == "replay_provider" and not provider and isinstance(value, str):
                    provider = value.strip()
                else:
                    cfg[key] = value
    except Exception:
        pass

    if not provider:
        provider = f"candle.replay.{tool_name}"
    return provider, cfg


def _get_store() -> WebToolReplayStore:
    db_path = os.environ.get(ENV_WEB_REPLAY_DB, "").strip()
    if not db_path:
        raise WebReplayCacheMissError(f"Frozen web replay snapshot path is not configured ({ENV_WEB_REPLAY_DB})")
    scope = os.environ.get(ENV_WEB_REPLAY_SCOPE, "").strip() or None
    snapshot_sha = os.environ.get(ENV_WEB_REPLAY_SNAPSHOT_SHA256, "").strip() or None
    receipt_path = os.environ.get(ENV_WEB_REPLAY_RECEIPT_PATH, "").strip()
    binding_keys = resolve_web_replay_binding_keys()

    cache_key = (db_path, scope or "", snapshot_sha or "", receipt_path, binding_keys)
    with _STORE_LOCK:
        store = _STORES.get(cache_key)
        if store is None:
            writer = WebReplayReceiptWriter(receipt_path, snapshot_sha256=snapshot_sha) if receipt_path else None
            store = WebToolReplayStore(
                db_path=db_path,
                mode=WebReplayMode.REPLAY_ONLY,
                scope=scope,
                binding_key=binding_keys or None,
                receipt_writer=writer,
            )
            _STORES[cache_key] = store
        return store


@tool("web_search", parse_docstring=True)
def web_search_tool(
    query: str,
    max_results: int | None = None,
    time_range: str | None = None,
) -> str:
    """Search the web using a frozen Candle replay snapshot.

    Args:
        query: Search keywords describing what to find.
        max_results: Optional maximum number of results to return.
        time_range: Optional relative publication/update window.
    """
    provider, provider_config = _resolve_provider_and_config("web_search")
    call_args: dict[str, Any] = {}
    if max_results is not None:
        call_args["max_results"] = max_results
    if time_range is not None:
        call_args["time_range"] = time_range
    store = _get_store()
    result, _hit = store.replay_or_fetch_sync(
        "web_search",
        provider,
        query,
        call_args=call_args,
        provider_config=provider_config,
    )
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False)


@tool("web_fetch", parse_docstring=True, response_format="content_and_artifact")
async def web_fetch_tool(url: str) -> tuple[str, dict[str, Any] | None]:
    """Fetch web page content and artifacts from a frozen Candle replay snapshot.

    Args:
        url: The exact URL to fetch.
    """
    provider, provider_config = await asyncio.to_thread(_resolve_provider_and_config, "web_fetch")
    store = _get_store()
    result, _hit = await store.replay_or_fetch_async(
        "web_fetch",
        provider,
        url,
        call_args={},
        provider_config=provider_config,
    )
    if isinstance(result, tuple) and len(result) == 2:
        content, artifact = result
        return (content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)), artifact
    return (result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)), None
