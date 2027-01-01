"""Host-agnostic SQLite web tool replay store, fixture builder, and sealed receipt verifier.

This module belongs in ``candle.core`` and imports neither DeerFlow nor
LangChain/LangGraph. Host-specific tool adapters (such as DeerFlow's
``tools[].use`` wrappers) live under ``candle.adapters.*``.

First-PR scope (aligned with Candle #20):
- Frozen ``replay_only`` execution under ``controls.web_replay``.
- :class:`WebReplayFixtureBuilder` for creating ``synthetic`` or ``sanitized``
  snapshots (live recording of real ``recorded`` traffic is intentionally left
  for a separate follow-up PR).
- Durable cross-process credential isolation via an opt-in external key ring
  (``CANDLE_WEB_REPLAY_BINDING_KEY`` or programmatic ``binding_key=...``),
  manifest ``payload_class`` mismatch rejection, supported tool/result-type
  checks, separate ``provider_config`` vs. ``call_args`` key namespaces, exact
  URL path/query preservation, and sealed ``web-replay.jsonl`` completeness
  verification for Candle's offline grader/triage layer.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import json
import os
import re
import sqlite3
import threading
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

__all__ = [
    "ENV_WEB_REPLAY_BINDING_KEY",
    "MIN_BINDING_KEY_BYTES",
    "SUPPORTED_WEB_REPLAY_TOOLS",
    "WEB_REPLAY_FORMAT_ID",
    "WEB_REPLAY_RECEIPT_FILE",
    "WEB_REPLAY_SCHEMA_VERSION",
    "FrozenWebReplay",
    "FrozenWebReplayTool",
    "WebReplayCacheMissError",
    "WebReplayFixtureBuilder",
    "WebReplayMode",
    "WebReplayOutcome",
    "WebReplayPayloadClass",
    "WebReplayReceiptEntry",
    "WebReplayReceiptSummary",
    "WebReplayReceiptWriter",
    "WebReplaySchemaMismatchError",
    "WebReplayUnsupportedResultError",
    "WebToolReplayStore",
    "canonicalize_url",
    "inspect_frozen_web_replay_snapshot",
    "is_error_tool_result",
    "normalize_web_replay_key",
    "resolve_web_replay_binding_keys",
    "sanitize_replay_params",
    "snapshot_file_sha256",
    "validate_replay_tool_name",
    "verify_web_replay_receipt",
]

WEB_REPLAY_SCHEMA_VERSION = 1
WEB_REPLAY_FORMAT_ID = "candle.web_replay.v1"
WEB_REPLAY_RECEIPT_FILE = "web-replay.jsonl"
ENV_WEB_REPLAY_BINDING_KEY = "CANDLE_WEB_REPLAY_BINDING_KEY"
MIN_BINDING_KEY_BYTES = 16

SUPPORTED_WEB_REPLAY_TOOLS: frozenset[str] = frozenset({"web_search", "web_fetch"})

_ENVELOPE_MARKER = "__candle_web_replay_type__"
_ENVELOPE_CONTENT_AND_ARTIFACT = "content_and_artifact"

_KEY_SEGMENT_SPLIT_RE = re.compile(r"[^a-z0-9]+")

_TRANSPORT_ONLY_KEYS = frozenset(
    {
        "config",
        "max_retries",
        "network_isolation_confirmed",
        "request_admission",
        "request_timeout",
        "retry_budget_seconds",
        "runtime",
        "state",
        "store",
        "timeout",
        "tool_call_id",
        "trust_env",
    }
)

_CREDENTIAL_AND_AUTH_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "api_token",
        "apikey",
        "auth_token",
        "authorization",
        "cookie",
        "cookies",
        "credential",
        "credentials",
        "passwd",
        "password",
        "private_key",
        "proxy",
        "proxy_authorization",
        "proxy_url",
        "secret",
        "secret_key",
        "token",
    }
)

_SENSITIVE_KEY_SEGMENTS = frozenset(
    {
        "apikey",
        "auth",
        "authorization",
        "cookie",
        "cookies",
        "credential",
        "credentials",
        "passwd",
        "password",
        "proxy",
        "secret",
        "secrets",
        "token",
        "tokens",
    }
)

_PER_REQUEST_AUTH_KEYS = frozenset(
    {
        "authorization",
        "cookie",
        "cookies",
        "proxy_authorization",
        "proxy-authorization",
    }
)

WebReplayOutcome = Literal[
    "hit",
    "miss",
    "recorded",
    "bypassed_isolation",
    "schema_mismatch",
    "error_skipped",
    "unsupported_result",
]


class WebReplayMode(StrEnum):
    """Persistence mode for :class:`WebToolReplayStore`."""

    RECORD = "record"
    RECORD_OR_REPLAY = "record_or_replay"
    REPLAY_ONLY = "replay_only"


class WebReplayPayloadClass(StrEnum):
    """Security classification stored in the snapshot manifest."""

    RECORDED = "recorded"
    SANITIZED = "sanitized"
    SYNTHETIC = "synthetic"

    @property
    def is_ci_shareable(self) -> bool:
        """Only synthetic or explicitly sanitized fixtures may be shared as CI artifacts."""
        return self in (WebReplayPayloadClass.SANITIZED, WebReplayPayloadClass.SYNTHETIC)


class WebReplayCacheMissError(KeyError):
    """Raised in ``replay_only`` mode when replay fails closed (miss, missing DB/scope/binding, or isolation conflict)."""


class WebReplaySchemaMismatchError(WebReplayCacheMissError):
    """Raised when an existing snapshot's manifest, schema, or ``payload_class`` is incompatible."""


class WebReplayUnsupportedResultError(TypeError):
    """Raised when a tool or its return value cannot be safely serialized for replay (e.g. side-effecting ``Command``)."""


class FrozenWebReplayTool(BaseModel):
    """One supported web tool bound to a frozen replay fixture."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Literal["web_search", "web_fetch"]
    provider: str = Field(min_length=1, max_length=128)
    config: dict[str, Any] = Field(default_factory=dict)


class FrozenWebReplay(BaseModel):
    """Frozen web replay snapshot metadata recorded in ``experiment.json`` by ``plan``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fixture_file: str = "web_replay.db"
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope: str = Field(min_length=1, max_length=128)
    payload_class: Literal["sanitized", "synthetic"]
    schema_version: int = WEB_REPLAY_SCHEMA_VERSION
    format_id: str = WEB_REPLAY_FORMAT_ID
    tools: tuple[FrozenWebReplayTool, ...] = Field(min_length=1)


def resolve_web_replay_binding_keys(environ: Mapping[str, str] | None = None) -> tuple[bytes, ...]:
    """Read optional cross-process binding keys from ``CANDLE_WEB_REPLAY_BINDING_KEY``.

    Supports comma-separated key rings (``current,previous``) for zero-downtime
    rotation and immediate revocation when an older key is removed. Raises
    ``ValueError`` without echoing key material when any entry is shorter than
    ``MIN_BINDING_KEY_BYTES``.
    """
    env = os.environ if environ is None else environ
    raw = env.get(ENV_WEB_REPLAY_BINDING_KEY)
    if raw is None or not raw.strip():
        return ()
    keys: list[bytes] = []
    for part in raw.split(","):
        stripped = part.strip()
        if not stripped:
            continue
        key_bytes = stripped.encode("utf-8")
        if len(key_bytes) < MIN_BINDING_KEY_BYTES:
            raise ValueError(f"{ENV_WEB_REPLAY_BINDING_KEY} entries must be at least {MIN_BINDING_KEY_BYTES} bytes long")
        keys.append(key_bytes)
    return tuple(keys)


def _normalize_binding_keys(binding_key: bytes | str | Sequence[bytes | str] | None) -> tuple[bytes, ...]:
    if binding_key is None:
        return ()
    raw_items: Sequence[bytes | str] = (binding_key,) if isinstance(binding_key, (bytes, str)) else tuple(binding_key)
    normalized: list[bytes] = []
    for item in raw_items:
        if isinstance(item, bytes):
            key_bytes = item
        elif isinstance(item, str):
            stripped = item.strip()
            if not stripped:
                continue
            key_bytes = stripped.encode("utf-8")
        else:
            raise TypeError("binding_key entries must be bytes or str")
        if len(key_bytes) < MIN_BINDING_KEY_BYTES:
            raise ValueError(f"binding_key must be at least {MIN_BINDING_KEY_BYTES} bytes long")
        normalized.append(key_bytes)
    return tuple(normalized)


def validate_replay_tool_name(tool_name: str, *, allowed_tools: frozenset[str] = SUPPORTED_WEB_REPLAY_TOOLS) -> str:
    """Validate that *tool_name* is an explicitly supported replayable web tool."""
    normalized = (tool_name or "").strip().lower()
    if normalized not in allowed_tools:
        raise WebReplayUnsupportedResultError(f"Tool {tool_name!r} is not supported for web replay (supported tools: {sorted(allowed_tools)})")
    return normalized


def _is_sensitive_key(key: str) -> bool:
    lower = key.strip().lower()
    if lower in _CREDENTIAL_AND_AUTH_KEYS:
        return True
    if "api_key" in lower or "api-key" in lower or "private_key" in lower or "private-key" in lower:
        return True
    segments = [seg for seg in _KEY_SEGMENT_SPLIT_RE.split(lower) if seg]
    return any(seg in _SENSITIVE_KEY_SEGMENTS for seg in segments)


def _is_transport_only_key(key: str) -> bool:
    return key.strip().lower() in _TRANSPORT_ONLY_KEYS


def _is_per_request_auth_key(key: str) -> bool:
    return key.strip().lower() in _PER_REQUEST_AUTH_KEYS


def _normalize_param_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): _normalize_param_value(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_normalize_param_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(
            (_normalize_param_value(item) for item in value),
            key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False, default=str),
        )
    return str(value)


def _partition_params(params: Mapping[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Split *params* into ``(sanitized_semantic_params, sensitive_material, has_per_request_auth)``."""
    if not params:
        return {}, {}, False

    sanitized: dict[str, Any] = {}
    sensitive: dict[str, Any] = {}
    has_per_request_auth = False

    for raw_key, value in params.items():
        key = str(raw_key)
        lower = key.strip().lower()
        if value is None or _is_transport_only_key(key):
            continue

        if lower == "headers" and isinstance(value, Mapping):
            safe_headers: dict[str, Any] = {}
            secret_headers: dict[str, Any] = {}
            for h_key, h_val in value.items():
                if h_val is None:
                    continue
                h_name = str(h_key).strip().lower()
                if _is_per_request_auth_key(h_name) or _is_sensitive_key(h_name):
                    secret_headers[h_name] = _normalize_param_value(h_val)
                    has_per_request_auth = True
                else:
                    safe_headers[h_name] = _normalize_param_value(h_val)
            if safe_headers:
                sanitized["headers"] = safe_headers
            if secret_headers:
                sensitive["headers"] = secret_headers
            continue

        if _is_per_request_auth_key(key):
            sensitive[lower] = _normalize_param_value(value)
            has_per_request_auth = True
            continue

        if _is_sensitive_key(key):
            sensitive[lower] = _normalize_param_value(value)
            continue

        if isinstance(value, Mapping):
            sub_safe, sub_sens, sub_auth = _partition_params(value)
            if sub_safe:
                sanitized[key] = sub_safe
            if sub_sens:
                sensitive[key] = sub_sens
            if sub_auth:
                has_per_request_auth = True
        else:
            sanitized[key] = _normalize_param_value(value)

    return sanitized, sensitive, has_per_request_auth


def sanitize_replay_params(params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return a JSON-safe copy of *params* with secrets and transport knobs stripped."""
    sanitized, _sensitive, _has_auth = _partition_params(params)
    return sanitized


def _keyed_sensitive_hmac(secret_key: bytes, sensitive: Mapping[str, Any]) -> str:
    if not sensitive:
        return ""
    encoded = json.dumps(sensitive, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hmac.new(secret_key, encoded, hashlib.sha256).hexdigest()


def _normalize_scope_value(scope: str | None) -> str | None:
    if scope is None:
        return None
    stripped = scope.strip()
    if not stripped:
        return None
    if len(stripped) > 128 or any(ord(ch) < 32 for ch in stripped):
        raise ValueError("scope must be a printable non-secret identifier of at most 128 characters")
    return stripped


def canonicalize_url(url: str) -> str:
    """Normalize HTTP(S) scheme/host case, default port, and fragment while preserving path and query order.

    Non-root trailing slashes (``/foo`` vs ``/foo/``) and repeated query
    parameter order (``?sort=code&sort=label`` vs ``?sort=label&sort=code``)
    are preserved verbatim.
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.hostname:
        return raw

    hostname = parts.hostname.lower()
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    try:
        port = parts.port
    except ValueError:
        return raw
    default_port = 80 if scheme == "http" else 443
    netloc = hostname if (port is None or port == default_port) else f"{hostname}:{port}"
    path = parts.path if parts.path else "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def normalize_web_replay_key(
    tool_name: str,
    provider: str,
    primary: str,
    *,
    call_args: Mapping[str, Any] | None = None,
    provider_config: Mapping[str, Any] | None = None,
    scope: str = "default",
    credential_mac: str = "",
) -> str:
    """Compute a deterministic SHA-256 replay key with ``provider_config`` and ``call_args`` namespaced separately."""
    normalized_scope = _normalize_scope_value(scope)
    if normalized_scope is None:
        raise ValueError("A non-empty isolation scope is required to build a web replay key")
    normalized_tool = (tool_name or "").strip().lower()
    normalized_provider = (provider or "").strip()
    normalized_primary = canonicalize_url(primary) if normalized_tool == "web_fetch" else " ".join((primary or "").strip().lower().split())

    payload = {
        "schema_version": WEB_REPLAY_SCHEMA_VERSION,
        "scope": normalized_scope,
        "tool": normalized_tool,
        "provider": normalized_provider,
        "primary": normalized_primary,
        "provider_config": sanitize_replay_params(provider_config),
        "call_args": sanitize_replay_params(call_args),
        "credential_bound": bool(credential_mac),
        "credential_mac": credential_mac,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def is_error_tool_result(result: Any) -> bool:
    """Return True if *result* represents an upstream tool failure that must not be stored."""
    if isinstance(result, tuple) and len(result) == 2:
        content, artifact = result
        if isinstance(artifact, Mapping):
            http_resp = artifact.get("deerflow_http_response")
            if isinstance(http_resp, Mapping):
                status = http_resp.get("status_code")
                if isinstance(status, int) and not isinstance(status, bool) and status >= 400:
                    return True
        return is_error_tool_result(content)

    if isinstance(result, str):
        stripped = result.lstrip()
        if stripped.startswith("Error:"):
            return True
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
            except ValueError:
                return False
            return isinstance(parsed, dict) and bool(parsed.get("error"))
        return False

    if isinstance(result, Mapping):
        return bool(result.get("error"))

    return False


def _ensure_json_compatible(value: Any) -> None:
    """Reject unsupported non-JSON objects (e.g. LangGraph ``Command``) without coercing them."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return
    if isinstance(value, list):
        for item in value:
            _ensure_json_compatible(item)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise WebReplayUnsupportedResultError(f"Unsupported non-string mapping key type for web replay: {type(k).__name__}")
            _ensure_json_compatible(v)
        return
    raise WebReplayUnsupportedResultError(f"Object of type {type(value).__name__} is not supported for deterministic web replay")


def _encode_result(result: Any) -> str:
    if isinstance(result, tuple):
        if len(result) != 2:
            raise WebReplayUnsupportedResultError(f"Only 2-tuple (content, artifact) results are supported for web replay, got tuple of length {len(result)}")
        content, artifact = result
        _ensure_json_compatible(content)
        _ensure_json_compatible(artifact)
        envelope = {
            _ENVELOPE_MARKER: _ENVELOPE_CONTENT_AND_ARTIFACT,
            "content": content,
            "artifact": artifact,
        }
        return json.dumps(envelope, ensure_ascii=False, allow_nan=False)
    _ensure_json_compatible(result)
    try:
        return json.dumps(result, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise WebReplayUnsupportedResultError(f"Result of type {type(result).__name__} cannot be serialized for web replay") from exc


def _decode_result(raw_json: str) -> Any:
    decoded = json.loads(raw_json)
    if isinstance(decoded, dict) and decoded.get(_ENVELOPE_MARKER) == _ENVELOPE_CONTENT_AND_ARTIFACT:
        return (decoded.get("content"), decoded.get("artifact"))
    return decoded


def _sqlite_ro_uri(path: str) -> str:
    resolved = Path(path).resolve()
    return f"file:{quote(resolved.as_posix(), safe='/:')}?mode=ro"


def snapshot_file_sha256(path: str | Path) -> str:
    """Compute SHA-256 of an on-disk replay snapshot file."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class WebReplayReceiptEntry(BaseModel):
    """One sealed per-call replay receipt line in ``web-replay.jsonl`` (non-secret metadata only)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seq: int = Field(ge=1)
    tool_name: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    scope: str | None = None
    cache_key: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")
    outcome: WebReplayOutcome
    elapsed_ms: float = Field(ge=0.0)
    snapshot_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class WebReplayReceiptSummary(BaseModel):
    """Offline completeness verdict and metrics derived from a trial's ``web-replay.jsonl``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    total_calls: int = Field(ge=0)
    hits: int = Field(ge=0)
    misses: int = Field(ge=0)
    recorded: int = Field(ge=0)
    bypassed_isolation: int = Field(ge=0)
    schema_mismatches: int = Field(ge=0)
    errors_skipped: int = Field(ge=0)
    unsupported_results: int = Field(ge=0)
    total_elapsed_ms: float = Field(ge=0.0)
    complete: bool
    problems: tuple[str, ...] = ()


class WebReplayReceiptWriter:
    """Thread-safe append-only writer for a trial's ``web-replay.jsonl`` receipt."""

    def __init__(self, path: str | Path, *, snapshot_sha256: str | None = None) -> None:
        self.path = Path(path)
        self.snapshot_sha256 = snapshot_sha256
        self._lock = threading.Lock()
        self._seq = self._existing_line_count()

    def _existing_line_count(self) -> int:
        if not self.path.is_file():
            return 0
        try:
            with self.path.open(encoding="utf-8") as handle:
                return sum(1 for line in handle if line.strip())
        except OSError:
            return 0

    def append(
        self,
        *,
        tool_name: str,
        provider: str,
        scope: str | None,
        cache_key: str,
        outcome: WebReplayOutcome,
        elapsed_ms: float,
    ) -> WebReplayReceiptEntry:
        with self._lock:
            self._seq += 1
            entry = WebReplayReceiptEntry(
                seq=self._seq,
                tool_name=tool_name.strip().lower() or "unknown",
                provider=provider.strip() or "unknown",
                scope=scope,
                cache_key=cache_key,
                outcome=outcome,
                elapsed_ms=round(max(0.0, float(elapsed_ms)), 3),
                snapshot_sha256=self.snapshot_sha256,
            )
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(entry.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")) + "\n")
                handle.flush()
            return entry


def _unreadable_receipt_error(error: Exception) -> str:
    """Describe receipt schema failures without quoting raw line content."""
    if isinstance(error, ValidationError):
        parts = [f"{'.'.join(str(p) for p in item['loc']) or 'entry'}: {item['type']}" for item in error.errors(include_url=False, include_context=False, include_input=False)]
        return ", ".join(parts[:5])
    if isinstance(error, json.JSONDecodeError):
        return "not JSON"
    return type(error).__name__


def verify_web_replay_receipt(
    path: str | Path,
    *,
    expected_snapshot_sha256: str | None = None,
    require_replay_only_completeness: bool = True,
    require_exists: bool = False,
) -> WebReplayReceiptSummary:
    """Verify a trial's sealed ``web-replay.jsonl`` offline without running any host code."""
    receipt_path = Path(path)
    problems: list[str] = []

    if not receipt_path.is_file():
        if require_exists:
            problems.append(f"missing {WEB_REPLAY_RECEIPT_FILE}")
        return WebReplayReceiptSummary(
            total_calls=0,
            hits=0,
            misses=0,
            recorded=0,
            bypassed_isolation=0,
            schema_mismatches=0,
            errors_skipped=0,
            unsupported_results=0,
            total_elapsed_ms=0.0,
            complete=not problems,
            problems=tuple(problems),
        )

    entries: list[WebReplayReceiptEntry] = []
    try:
        with receipt_path.open(encoding="utf-8") as handle:
            for line_no, raw_line in enumerate(handle, start=1):
                if not raw_line.strip():
                    continue
                try:
                    entry = WebReplayReceiptEntry.model_validate(json.loads(raw_line))
                except (ValueError, ValidationError) as exc:
                    problems.append(f"{WEB_REPLAY_RECEIPT_FILE} line {line_no} is invalid ({_unreadable_receipt_error(exc)})")
                    continue
                entries.append(entry)
    except OSError as exc:
        problems.append(f"unreadable {WEB_REPLAY_RECEIPT_FILE}: {type(exc).__name__}")

    counts: dict[str, int] = dict.fromkeys(("hit", "miss", "recorded", "bypassed_isolation", "schema_mismatch", "error_skipped", "unsupported_result"), 0)
    total_elapsed = 0.0
    seq_mismatch = False
    snapshot_mismatch = False

    for expected_seq, entry in enumerate(entries, start=1):
        if entry.seq != expected_seq:
            seq_mismatch = True
        if expected_snapshot_sha256 is not None and entry.snapshot_sha256 != expected_snapshot_sha256:
            snapshot_mismatch = True
        counts[entry.outcome] += 1
        total_elapsed += entry.elapsed_ms

    if seq_mismatch:
        problems.append(f"{WEB_REPLAY_RECEIPT_FILE} has non-sequential entry numbers")
    if snapshot_mismatch:
        problems.append(f"{WEB_REPLAY_RECEIPT_FILE} snapshot_sha256 does not match the frozen snapshot")

    if require_replay_only_completeness:
        if counts["miss"] > 0:
            problems.append(f"replay incomplete: {counts['miss']} web replay miss(es)")
        if counts["bypassed_isolation"] > 0:
            problems.append(f"replay incomplete: {counts['bypassed_isolation']} isolation bypass(es)")
        if counts["schema_mismatch"] > 0:
            problems.append(f"replay incomplete: {counts['schema_mismatch']} schema/classification mismatch(es)")
        if counts["unsupported_result"] > 0:
            problems.append(f"replay incomplete: {counts['unsupported_result']} unsupported tool/result error(s)")
        if counts["recorded"] > 0:
            problems.append(f"replay_only receipt unexpectedly recorded {counts['recorded']} live entry(ies)")

    return WebReplayReceiptSummary(
        total_calls=len(entries),
        hits=counts["hit"],
        misses=counts["miss"],
        recorded=counts["recorded"],
        bypassed_isolation=counts["bypassed_isolation"],
        schema_mismatches=counts["schema_mismatch"],
        errors_skipped=counts["error_skipped"],
        unsupported_results=counts["unsupported_result"],
        total_elapsed_ms=round(total_elapsed, 3),
        complete=not problems,
        problems=tuple(problems),
    )


@dataclass(frozen=True)
class _ResolvedIsolation:
    scope: str
    write_key: str
    lookup_keys: tuple[str, ...]
    credential_bound: bool
    clean_provider_config: dict[str, Any]
    clean_call_args: dict[str, Any]


class WebToolReplayStore:
    """SQLite-backed deterministic replay store with durable cross-process isolation."""

    def __init__(
        self,
        db_path: str | Path,
        mode: WebReplayMode | str = WebReplayMode.REPLAY_ONLY,
        *,
        scope: str | None = None,
        binding_key: bytes | str | Sequence[bytes | str] | None = None,
        payload_class: WebReplayPayloadClass | str = WebReplayPayloadClass.RECORDED,
        experiment_id: str | None = None,
        ttl_seconds: float | None = None,
        allowed_tools: frozenset[str] = SUPPORTED_WEB_REPLAY_TOOLS,
        receipt_writer: WebReplayReceiptWriter | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.db_path: str = str(db_path)
        self.mode: WebReplayMode = mode if isinstance(mode, WebReplayMode) else WebReplayMode(mode)
        self.default_scope: str | None = _normalize_scope_value(scope)
        self._binding_keys: tuple[bytes, ...] = _normalize_binding_keys(binding_key)
        self.payload_class: WebReplayPayloadClass = payload_class if isinstance(payload_class, WebReplayPayloadClass) else WebReplayPayloadClass(payload_class)
        self.experiment_id: str | None = experiment_id.strip() if isinstance(experiment_id, str) and experiment_id.strip() else None
        self.ttl_seconds: float | None = ttl_seconds
        self.allowed_tools: frozenset[str] = frozenset(allowed_tools)
        self.receipt_writer: WebReplayReceiptWriter | None = receipt_writer
        self._clock: Callable[[], float] = clock or time.time

        self._db_lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._manifest_snapshot: dict[str, Any] = {
            "schema_version": WEB_REPLAY_SCHEMA_VERSION,
            "format_id": WEB_REPLAY_FORMAT_ID,
            "payload_class": self.payload_class.value,
            "is_ci_shareable": self.payload_class.is_ci_shareable,
            "experiment_id": self.experiment_id,
            "created_at": None,
        }

        self._stats_lock = threading.Lock()
        self._stored_entries: int = 0
        self.hits: int = 0
        self.misses: int = 0
        self.errors_skipped: int = 0
        self.expired: int = 0
        self.bypassed_isolation: int = 0

    def _inc_stat(self, name: str) -> None:
        with self._stats_lock:
            setattr(self, name, getattr(self, name) + 1)

    def _record_receipt(
        self,
        *,
        tool_name: str,
        provider: str,
        scope: str | None,
        cache_key: str,
        outcome: WebReplayOutcome,
        started_monotonic: float,
    ) -> None:
        if self.receipt_writer is None:
            return
        self.receipt_writer.append(
            tool_name=tool_name,
            provider=provider,
            scope=scope,
            cache_key=cache_key,
            outcome=outcome,
            elapsed_ms=(time.monotonic() - started_monotonic) * 1000.0,
        )

    def _resolve_scope(self, scope: str | None) -> str | None:
        return _normalize_scope_value(scope) or self.default_scope

    def _read_and_validate_manifest_locked(self, conn: sqlite3.Connection) -> dict[str, Any] | None:
        table_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'web_replay_manifest'").fetchone()
        if table_exists is None:
            entries_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'web_replay_entries'").fetchone()
            if entries_exists is not None:
                raise WebReplaySchemaMismatchError(f"Existing web replay snapshot is missing web_replay_manifest (expected {WEB_REPLAY_FORMAT_ID}, schema_version={WEB_REPLAY_SCHEMA_VERSION})")
            return None

        row = conn.execute("SELECT schema_version, format_id, payload_class, experiment_id, created_at FROM web_replay_manifest WHERE id = 1").fetchone()
        if row is None:
            raise WebReplaySchemaMismatchError("Existing web replay snapshot has an empty web_replay_manifest table")

        schema_version, format_id, payload_class, experiment_id, created_at = row
        if int(schema_version) != WEB_REPLAY_SCHEMA_VERSION or format_id != WEB_REPLAY_FORMAT_ID:
            raise WebReplaySchemaMismatchError(f"Incompatible web replay snapshot schema: found format={format_id!r} version={schema_version!r}, expected format={WEB_REPLAY_FORMAT_ID!r} version={WEB_REPLAY_SCHEMA_VERSION}")
        if payload_class not in {c.value for c in WebReplayPayloadClass}:
            raise WebReplaySchemaMismatchError(f"Unknown payload_class in web_replay_manifest: {payload_class!r}")
        resolved_class = WebReplayPayloadClass(payload_class)
        return {
            "schema_version": int(schema_version),
            "format_id": str(format_id),
            "payload_class": resolved_class.value,
            "is_ci_shareable": resolved_class.is_ci_shareable,
            "experiment_id": experiment_id,
            "created_at": float(created_at),
        }

    def _validate_entries_schema_locked(self, conn: sqlite3.Connection) -> None:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(web_replay_entries)").fetchall()}
        required = {
            "cache_key",
            "scope",
            "tool_name",
            "provider",
            "primary_arg",
            "provider_config_json",
            "call_args_json",
            "response_json",
            "credential_bound",
            "created_at",
        }
        if not required.issubset(cols):
            raise WebReplaySchemaMismatchError(f"Existing web_replay_entries schema is missing required columns: {sorted(required - cols)}")

    def _ensure_db_locked(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn

        if self.mode == WebReplayMode.REPLAY_ONLY:
            if self.db_path == ":memory:":
                raise WebReplayCacheMissError("Cannot open an unpopulated ':memory:' database in replay_only mode")
            if not Path(self.db_path).is_file():
                raise WebReplayCacheMissError(f"Frozen web replay snapshot not found at {self.db_path!r}")
            conn = sqlite3.connect(_sqlite_ro_uri(self.db_path), uri=True, check_same_thread=False, timeout=5.0)
            try:
                manifest = self._read_and_validate_manifest_locked(conn)
                if manifest is None:
                    raise WebReplaySchemaMismatchError(f"Snapshot {self.db_path!r} contains no web_replay_manifest")
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'web_replay_entries'").fetchone() is None:
                    raise WebReplaySchemaMismatchError(f"Snapshot {self.db_path!r} contains no web_replay_entries table")
                self._validate_entries_schema_locked(conn)
                row = conn.execute("SELECT COUNT(*) FROM web_replay_entries").fetchone()
            except Exception:
                conn.close()
                raise
            with self._stats_lock:
                self._manifest_snapshot = manifest
                self._stored_entries = int(row[0]) if row is not None else 0
            self._conn = conn
            return conn

        existed_before = self.db_path != ":memory:" and os.path.exists(self.db_path)
        if self.db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=5.0)
        try:
            if self.db_path != ":memory:":
                if not existed_before and os.name == "posix":
                    try:
                        os.chmod(self.db_path, 0o600)
                    except OSError:
                        pass
                conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")

            existing_manifest = self._read_and_validate_manifest_locked(conn)
            if existing_manifest is not None and existing_manifest["payload_class"] != self.payload_class.value:
                raise WebReplaySchemaMismatchError(f"Cannot open existing {existing_manifest['payload_class']!r} snapshot with incompatible writer payload_class={self.payload_class.value!r}")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS web_replay_manifest (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    schema_version INTEGER NOT NULL,
                    format_id TEXT NOT NULL,
                    payload_class TEXT NOT NULL,
                    experiment_id TEXT,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS web_replay_entries (
                    cache_key TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    primary_arg TEXT NOT NULL,
                    provider_config_json TEXT NOT NULL,
                    call_args_json TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    credential_bound INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                )
                """
            )
            self._validate_entries_schema_locked(conn)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_web_replay_lookup ON web_replay_entries(scope, tool_name, provider, primary_arg)")
            if existing_manifest is None:
                now = float(self._clock())
                conn.execute(
                    "INSERT INTO web_replay_manifest (id, schema_version, format_id, payload_class, experiment_id, created_at) VALUES (1, ?, ?, ?, ?, ?)",
                    (WEB_REPLAY_SCHEMA_VERSION, WEB_REPLAY_FORMAT_ID, self.payload_class.value, self.experiment_id, now),
                )
                existing_manifest = {
                    "schema_version": WEB_REPLAY_SCHEMA_VERSION,
                    "format_id": WEB_REPLAY_FORMAT_ID,
                    "payload_class": self.payload_class.value,
                    "is_ci_shareable": self.payload_class.is_ci_shareable,
                    "experiment_id": self.experiment_id,
                    "created_at": now,
                }
            conn.commit()
            row = conn.execute("SELECT COUNT(*) FROM web_replay_entries").fetchone()
        except Exception:
            conn.close()
            raise

        with self._stats_lock:
            self._manifest_snapshot = existing_manifest
            self._stored_entries = int(row[0]) if row is not None else 0
        self._conn = conn
        return conn

    def open_and_validate_sync(self) -> dict[str, Any]:
        """Open SQLite, validate manifest/schema, and return the validated manifest."""
        with self._db_lock:
            self._ensure_db_locked()
        return self.manifest()

    def _resolve_isolation(
        self,
        tool_name: str,
        provider: str,
        primary: str,
        *,
        call_args: Mapping[str, Any] | None,
        provider_config: Mapping[str, Any] | None,
        scope: str | None,
    ) -> _ResolvedIsolation | None:
        effective_scope = self._resolve_scope(scope)
        clean_cfg, sens_cfg, auth_cfg = _partition_params(provider_config)
        clean_args, sens_args, auth_args = _partition_params(call_args)

        sensitive: dict[str, Any] = {}
        if sens_cfg:
            sensitive["provider_config"] = sens_cfg
        if sens_args:
            sensitive["call_args"] = sens_args

        if effective_scope is None:
            self._inc_stat("bypassed_isolation")
            if self.mode == WebReplayMode.REPLAY_ONLY:
                raise WebReplayCacheMissError(f"Web replay failed closed: no explicit isolation scope for tool={tool_name!r}, provider={provider!r}")
            return None

        if auth_cfg or auth_args:
            self._inc_stat("bypassed_isolation")
            if self.mode == WebReplayMode.REPLAY_ONLY:
                raise WebReplayCacheMissError(f"Web replay failed closed: per-request auth headers/cookies cannot share replay entries (tool={tool_name!r})")
            return None

        if not sensitive:
            base_key = normalize_web_replay_key(tool_name, provider, primary, call_args=clean_args, provider_config=clean_cfg, scope=effective_scope)
            return _ResolvedIsolation(scope=effective_scope, write_key=base_key, lookup_keys=(base_key,), credential_bound=False, clean_provider_config=clean_cfg, clean_call_args=clean_args)

        if not self._binding_keys:
            self._inc_stat("bypassed_isolation")
            if self.mode == WebReplayMode.REPLAY_ONLY:
                raise WebReplayCacheMissError(f"Web replay failed closed: credential-dependent calls require an external binding_key ({ENV_WEB_REPLAY_BINDING_KEY} or binding_key=...) for durable cross-process isolation")
            return None

        lookup_keys = tuple(
            normalize_web_replay_key(
                tool_name,
                provider,
                primary,
                call_args=clean_args,
                provider_config=clean_cfg,
                scope=effective_scope,
                credential_mac=_keyed_sensitive_hmac(key_bytes, sensitive),
            )
            for key_bytes in self._binding_keys
        )
        return _ResolvedIsolation(scope=effective_scope, write_key=lookup_keys[0], lookup_keys=lookup_keys, credential_bound=True, clean_provider_config=clean_cfg, clean_call_args=clean_args)

    def _lookup_isolated_sync(self, isolation: _ResolvedIsolation) -> tuple[bool, Any, str]:
        cred_flag = 1 if isolation.credential_bound else 0
        with self._db_lock:
            if self.mode == WebReplayMode.RECORD_OR_REPLAY and self._conn is None and self.db_path != ":memory:" and not Path(self.db_path).is_file():
                return False, None, isolation.write_key
            conn = self._ensure_db_locked()
            for candidate_key in isolation.lookup_keys:
                row = conn.execute(
                    "SELECT response_json, created_at FROM web_replay_entries WHERE cache_key = ? AND scope = ? AND credential_bound = ?",
                    (candidate_key, isolation.scope, cred_flag),
                ).fetchone()
                if row is None:
                    continue
                response_json, created_at = row
                if self.ttl_seconds is not None and (self._clock() - float(created_at)) > self.ttl_seconds:
                    self._inc_stat("expired")
                    continue
                return True, _decode_result(response_json), candidate_key
        return False, None, isolation.write_key

    def _store_isolated_sync(self, isolation: _ResolvedIsolation, tool_name: str, provider: str, primary: str, response: Any) -> str:
        provider_config_json = json.dumps(isolation.clean_provider_config, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        call_args_json = json.dumps(isolation.clean_call_args, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        response_json = _encode_result(response)
        now = float(self._clock())
        cred_flag = 1 if isolation.credential_bound else 0
        with self._db_lock:
            conn = self._ensure_db_locked()
            conn.execute(
                """
                INSERT OR REPLACE INTO web_replay_entries
                    (cache_key, scope, tool_name, provider, primary_arg, provider_config_json, call_args_json, response_json, credential_bound, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (isolation.write_key, isolation.scope, tool_name, provider.strip(), primary, provider_config_json, call_args_json, response_json, cred_flag, now),
            )
            conn.commit()
            row = conn.execute("SELECT COUNT(*) FROM web_replay_entries").fetchone()
            with self._stats_lock:
                self._stored_entries = int(row[0]) if row is not None else 0
        return isolation.write_key

    def get_sync(
        self,
        tool_name: str,
        provider: str,
        primary: str,
        *,
        call_args: Mapping[str, Any] | None = None,
        provider_config: Mapping[str, Any] | None = None,
        scope: str | None = None,
    ) -> tuple[bool, Any]:
        """Synchronously look up a scoped, credential-isolated replay entry."""
        normalized_tool = validate_replay_tool_name(tool_name, allowed_tools=self.allowed_tools)
        isolation = self._resolve_isolation(normalized_tool, provider, primary, call_args=call_args, provider_config=provider_config, scope=scope)
        if isolation is None:
            return False, None
        found, value, _matched_key = self._lookup_isolated_sync(isolation)
        return found, value

    def put_sync(
        self,
        tool_name: str,
        provider: str,
        primary: str,
        response: Any,
        *,
        call_args: Mapping[str, Any] | None = None,
        provider_config: Mapping[str, Any] | None = None,
        scope: str | None = None,
    ) -> str:
        """Synchronously persist *response* under an explicit isolation *scope* with secrets redacted."""
        if self.mode == WebReplayMode.REPLAY_ONLY:
            raise RuntimeError("Cannot write to a frozen web replay snapshot in replay_only mode")
        normalized_tool = validate_replay_tool_name(tool_name, allowed_tools=self.allowed_tools)
        _encode_result(response)
        isolation = self._resolve_isolation(normalized_tool, provider, primary, call_args=call_args, provider_config=provider_config, scope=scope)
        if isolation is None:
            raise ValueError("Cannot persist a web replay entry without an established scope and (for credential-dependent calls) a binding_key")
        return self._store_isolated_sync(isolation, normalized_tool, provider, primary, response)

    def _prepare_and_lookup_sync(
        self,
        tool_name: str,
        provider: str,
        primary: str,
        *,
        call_args: Mapping[str, Any] | None,
        provider_config: Mapping[str, Any] | None,
        scope: str | None,
        started: float,
    ) -> tuple[str, _ResolvedIsolation | None, bool, Any]:
        effective_scope = self._resolve_scope(scope)
        try:
            normalized_tool = validate_replay_tool_name(tool_name, allowed_tools=self.allowed_tools)
        except WebReplayUnsupportedResultError:
            self._record_receipt(tool_name=tool_name, provider=provider, scope=effective_scope, cache_key="", outcome="unsupported_result", started_monotonic=started)
            raise

        try:
            isolation = self._resolve_isolation(normalized_tool, provider, primary, call_args=call_args, provider_config=provider_config, scope=scope)
        except WebReplayCacheMissError:
            self._inc_stat("misses")
            self._record_receipt(tool_name=normalized_tool, provider=provider, scope=effective_scope, cache_key="", outcome="bypassed_isolation", started_monotonic=started)
            raise

        if isolation is None:
            self._inc_stat("misses")
            self._record_receipt(tool_name=normalized_tool, provider=provider, scope=effective_scope, cache_key="", outcome="bypassed_isolation", started_monotonic=started)
            return normalized_tool, None, False, None

        if self.mode in (WebReplayMode.RECORD_OR_REPLAY, WebReplayMode.REPLAY_ONLY):
            try:
                found, cached, matched_key = self._lookup_isolated_sync(isolation)
            except WebReplaySchemaMismatchError:
                self._inc_stat("misses")
                self._record_receipt(tool_name=normalized_tool, provider=provider, scope=isolation.scope, cache_key=isolation.write_key, outcome="schema_mismatch", started_monotonic=started)
                raise
            except WebReplayCacheMissError:
                self._inc_stat("misses")
                self._record_receipt(tool_name=normalized_tool, provider=provider, scope=isolation.scope, cache_key=isolation.write_key, outcome="miss", started_monotonic=started)
                raise
            if found:
                self._inc_stat("hits")
                self._record_receipt(tool_name=normalized_tool, provider=provider, scope=isolation.scope, cache_key=matched_key, outcome="hit", started_monotonic=started)
                return normalized_tool, isolation, True, copy.deepcopy(cached)
            if self.mode == WebReplayMode.REPLAY_ONLY:
                self._inc_stat("misses")
                self._record_receipt(tool_name=normalized_tool, provider=provider, scope=isolation.scope, cache_key=isolation.write_key, outcome="miss", started_monotonic=started)
                raise WebReplayCacheMissError(f"Web replay cache miss for scope={isolation.scope!r}, tool={normalized_tool!r}, provider={provider!r}, primary={primary!r}")

        self._inc_stat("misses")
        return normalized_tool, isolation, False, None

    def _finalize_fetched_sync(self, isolation: _ResolvedIsolation, normalized_tool: str, provider: str, primary: str, result: Any, started: float) -> Any:
        if is_error_tool_result(result):
            self._inc_stat("errors_skipped")
            self._record_receipt(tool_name=normalized_tool, provider=provider, scope=isolation.scope, cache_key=isolation.write_key, outcome="error_skipped", started_monotonic=started)
            return copy.deepcopy(result)
        try:
            stored_key = self._store_isolated_sync(isolation, normalized_tool, provider, primary, result)
        except WebReplayUnsupportedResultError:
            self._record_receipt(tool_name=normalized_tool, provider=provider, scope=isolation.scope, cache_key=isolation.write_key, outcome="unsupported_result", started_monotonic=started)
            raise
        except WebReplaySchemaMismatchError:
            self._record_receipt(tool_name=normalized_tool, provider=provider, scope=isolation.scope, cache_key=isolation.write_key, outcome="schema_mismatch", started_monotonic=started)
            raise
        self._record_receipt(tool_name=normalized_tool, provider=provider, scope=isolation.scope, cache_key=stored_key, outcome="recorded", started_monotonic=started)
        return copy.deepcopy(result)

    def replay_or_fetch_sync(
        self,
        tool_name: str,
        provider: str,
        primary: str,
        fetcher: Callable[[], Any] | None = None,
        *,
        call_args: Mapping[str, Any] | None = None,
        provider_config: Mapping[str, Any] | None = None,
        scope: str | None = None,
    ) -> tuple[Any, bool]:
        """Replay from SQLite or invoke *fetcher*, recording every outcome to any attached receipt writer."""
        started = time.monotonic()
        normalized_tool, isolation, hit, cached = self._prepare_and_lookup_sync(
            tool_name,
            provider,
            primary,
            call_args=call_args,
            provider_config=provider_config,
            scope=scope,
            started=started,
        )
        if hit:
            return cached, True
        if fetcher is None:
            raise RuntimeError(f"A live fetcher is required when replay does not hit in {self.mode.value!r} mode")
        result = fetcher()
        if isolation is None:
            return copy.deepcopy(result), False
        return self._finalize_fetched_sync(isolation, normalized_tool, provider, primary, result, started), False

    async def replay_or_fetch_async(
        self,
        tool_name: str,
        provider: str,
        primary: str,
        fetcher: Callable[[], Awaitable[Any]] | None = None,
        *,
        call_args: Mapping[str, Any] | None = None,
        provider_config: Mapping[str, Any] | None = None,
        scope: str | None = None,
    ) -> tuple[Any, bool]:
        """Off-loop async counterpart to :meth:`replay_or_fetch_sync`."""
        started = time.monotonic()
        normalized_tool, isolation, hit, cached = await asyncio.to_thread(
            self._prepare_and_lookup_sync,
            tool_name,
            provider,
            primary,
            call_args=call_args,
            provider_config=provider_config,
            scope=scope,
            started=started,
        )
        if hit:
            return cached, True
        if fetcher is None:
            raise RuntimeError(f"A live fetcher is required when replay does not hit in {self.mode.value!r} mode")
        result = await fetcher()
        if isolation is None:
            return copy.deepcopy(result), False
        return await asyncio.to_thread(self._finalize_fetched_sync, isolation, normalized_tool, provider, primary, result, started), False

    def purge_expired_sync(self) -> int:
        if self.ttl_seconds is None or self.mode == WebReplayMode.REPLAY_ONLY:
            return 0
        cutoff = float(self._clock()) - self.ttl_seconds
        with self._db_lock:
            conn = self._ensure_db_locked()
            cursor = conn.execute("DELETE FROM web_replay_entries WHERE created_at < ?", (cutoff,))
            deleted = int(cursor.rowcount or 0)
            conn.commit()
            row = conn.execute("SELECT COUNT(*) FROM web_replay_entries").fetchone()
            with self._stats_lock:
                self._stored_entries = int(row[0]) if row is not None else 0
        return deleted

    def manifest(self) -> dict[str, Any]:
        with self._stats_lock:
            return dict(self._manifest_snapshot)

    def stats(self) -> dict[str, Any]:
        with self._stats_lock:
            stored_entries = self._stored_entries
            hits = self.hits
            misses = self.misses
            errors_skipped = self.errors_skipped
            expired = self.expired
            bypassed_isolation = self.bypassed_isolation
        total = hits + misses
        return {
            "mode": self.mode.value,
            "scope": self.default_scope,
            "payload_class": self.payload_class.value,
            "credential_binding_configured": bool(self._binding_keys),
            "binding_key_count": len(self._binding_keys),
            "db_path": self.db_path,
            "stored_entries": stored_entries,
            "hits": hits,
            "misses": misses,
            "errors_skipped": errors_skipped,
            "expired": expired,
            "bypassed_isolation": bypassed_isolation,
            "hit_rate": round(hits / total, 4) if total else 0.0,
        }

    def close(self) -> None:
        with self._db_lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    async def aclose(self) -> None:
        await asyncio.to_thread(self.close)

    def __enter__(self) -> WebToolReplayStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class WebReplayFixtureBuilder:
    """Builder for creating frozen ``synthetic`` or ``sanitized`` web replay snapshots.

    Live recording of ``recorded`` snapshots is intentionally excluded here
    (Candle #20); attempting to build a ``recorded`` fixture raises ``ValueError``.
    """

    def __init__(
        self,
        db_path: str | Path,
        *,
        scope: str,
        payload_class: Literal["synthetic", "sanitized"] | WebReplayPayloadClass = WebReplayPayloadClass.SYNTHETIC,
        experiment_id: str | None = None,
        binding_key: bytes | str | Sequence[bytes | str] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        resolved_class = payload_class if isinstance(payload_class, WebReplayPayloadClass) else WebReplayPayloadClass(payload_class)
        if not resolved_class.is_ci_shareable:
            raise ValueError("WebReplayFixtureBuilder only accepts 'synthetic' or 'sanitized' snapshots; live 'recorded' fixtures are out of scope")
        if _normalize_scope_value(scope) is None:
            raise ValueError("WebReplayFixtureBuilder requires a non-empty isolation scope")
        self._store = WebToolReplayStore(
            db_path=db_path,
            mode=WebReplayMode.RECORD,
            scope=scope,
            binding_key=binding_key,
            payload_class=resolved_class,
            experiment_id=experiment_id,
            clock=clock,
        )

    def add_entry(
        self,
        tool_name: str,
        provider: str,
        primary: str,
        response: Any,
        *,
        provider_config: Mapping[str, Any] | None = None,
        call_args: Mapping[str, Any] | None = None,
        scope: str | None = None,
    ) -> str:
        """Add one supported ``web_search`` or ``web_fetch`` response to the fixture."""
        return self._store.put_sync(
            tool_name,
            provider,
            primary,
            response,
            provider_config=provider_config,
            call_args=call_args,
            scope=scope,
        )

    def add_search(
        self,
        provider: str,
        query: str,
        response: Any,
        *,
        provider_config: Mapping[str, Any] | None = None,
        call_args: Mapping[str, Any] | None = None,
        scope: str | None = None,
    ) -> str:
        """Add one ``web_search`` fixture response."""
        return self.add_entry("web_search", provider, query, response, provider_config=provider_config, call_args=call_args, scope=scope)

    def add_fetch(
        self,
        provider: str,
        url: str,
        content: str,
        *,
        artifact: dict[str, Any] | None = None,
        provider_config: Mapping[str, Any] | None = None,
        call_args: Mapping[str, Any] | None = None,
        scope: str | None = None,
    ) -> str:
        """Add one ``web_fetch`` ``(content, artifact)`` fixture response."""
        return self.add_entry("web_fetch", provider, url, (content, artifact), provider_config=provider_config, call_args=call_args, scope=scope)

    def manifest(self) -> dict[str, Any]:
        return self._store.open_and_validate_sync()

    def close(self) -> None:
        self._store.close()

    def __enter__(self) -> WebReplayFixtureBuilder:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def inspect_frozen_web_replay_snapshot(path: str | Path, *, allow_recorded: bool = False) -> dict[str, Any]:
    """Validate an on-disk frozen snapshot read-only and return its manifest, entry count, and SHA-256."""
    snapshot = Path(path)
    if snapshot.is_symlink() or not snapshot.is_file():
        raise WebReplayCacheMissError(f"Frozen web replay snapshot must be a regular file: {path!r}")
    with WebToolReplayStore(snapshot, mode=WebReplayMode.REPLAY_ONLY) as store:
        manifest = store.open_and_validate_sync()
        entries = store.stats()["stored_entries"]
    if not allow_recorded and manifest["payload_class"] == WebReplayPayloadClass.RECORDED.value:
        raise WebReplaySchemaMismatchError("Frozen replay_only experiments require 'synthetic' or 'sanitized' snapshots; 'recorded' snapshots are not supported")
    return {
        "snapshot_sha256": snapshot_file_sha256(snapshot),
        "manifest": manifest,
        "stored_entries": entries,
    }
