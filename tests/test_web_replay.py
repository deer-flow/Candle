"""Tests for Candle's host-agnostic Web Replay core store and sealed receipt verification."""

from __future__ import annotations

import ast
import asyncio
import json
import os
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from candle.core import synthetic
from candle.core.bundle import TrialBundle
from candle.core.config import ALLOWED_USE, SCRIPTED_MODEL_USE, trial_config
from candle.core.grade import grade_trial
from candle.core.plan import PlanRefused, check_credentials, trial_references
from candle.core.spec import ExperimentSpec, load_task
from candle.core.web_replay import (
    ENV_WEB_REPLAY_BINDING_KEY,
    WEB_REPLAY_FORMAT_ID,
    WEB_REPLAY_RECEIPT_FILE,
    WEB_REPLAY_SCHEMA_VERSION,
    FrozenWebReplay,
    FrozenWebReplayTool,
    WebReplayCacheMissError,
    WebReplayFixtureBuilder,
    WebReplayMode,
    WebReplayPayloadClass,
    WebReplayReceiptWriter,
    WebReplaySchemaMismatchError,
    WebReplayUnsupportedResultError,
    WebToolReplayStore,
    canonicalize_url,
    inspect_frozen_web_replay_snapshot,
    is_error_tool_result,
    normalize_web_replay_key,
    resolve_web_replay_binding_keys,
    sanitize_replay_params,
    snapshot_file_sha256,
    validate_replay_tool_name,
    verify_web_replay_receipt,
)

_BINDING_KEY_1 = "candle-binding-key-v1-0123456789abcdef"
_BINDING_KEY_2 = "candle-binding-key-v2-fedcba9876543210"


def test_core_web_replay_has_no_host_or_framework_imports() -> None:
    """candle.core.web_replay must stay host-agnostic (Candle #17 boundary)."""
    module_path = Path(__file__).resolve().parents[1] / "src" / "candle" / "core" / "web_replay.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    banned = ("deerflow", "deerflow_extension_api", "langchain", "langchain_core", "langgraph", "app")
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in banned:
                    violations.append(f"line {node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in banned:
                violations.append(f"line {node.lineno}: from {node.module} import ...")
    assert not violations, "\n".join(violations)


def test_binding_key_ring_parsing_and_length_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_WEB_REPLAY_BINDING_KEY, raising=False)
    assert resolve_web_replay_binding_keys() == ()

    monkeypatch.setenv(ENV_WEB_REPLAY_BINDING_KEY, f"{_BINDING_KEY_2}, {_BINDING_KEY_1}")
    assert resolve_web_replay_binding_keys() == (_BINDING_KEY_2.encode(), _BINDING_KEY_1.encode())

    monkeypatch.setenv(ENV_WEB_REPLAY_BINDING_KEY, "short-secret")
    with pytest.raises(ValueError, match="at least 16 bytes") as exc_info:
        resolve_web_replay_binding_keys()
    assert "short-secret" not in str(exc_info.value)


def test_url_canonicalization_preserves_trailing_slashes_and_query_order() -> None:
    """Regression for #10191 P2: keep path trailing slashes and repeated query parameter precedence."""
    assert canonicalize_url("HTTPS://Example.COM:443/docs/guide#section") == "https://example.com/docs/guide"
    assert canonicalize_url("http://example.com:80") == "http://example.com/"
    assert canonicalize_url("http://example.com:80/") == "http://example.com/"
    assert canonicalize_url("https://www.example.com/page") != canonicalize_url("https://example.com/page")

    # Non-root trailing slashes must remain distinct.
    assert canonicalize_url("https://example.com/foo") == "https://example.com/foo"
    assert canonicalize_url("https://example.com/foo/") == "https://example.com/foo/"
    assert canonicalize_url("https://example.com/foo") != canonicalize_url("https://example.com/foo/")

    # Repeated query parameter order must remain distinct.
    q1 = canonicalize_url("https://example.com/items?sort=code&sort=label")
    q2 = canonicalize_url("https://example.com/items?sort=label&sort=code")
    assert q1 == "https://example.com/items?sort=code&sort=label"
    assert q2 == "https://example.com/items?sort=label&sort=code"
    assert q1 != q2


def test_provider_config_and_call_args_are_namespaced_separately(tmp_path: Path) -> None:
    """Regression for #10191 P2: defaulted call_args cannot overwrite provider_config (e.g. max_results)."""
    k_cfg3 = normalize_web_replay_key(
        "web_search",
        "ddg",
        "candle replay",
        provider_config={"max_results": 3},
        call_args={"max_results": 5},
        scope="exp-1",
    )
    k_cfg1 = normalize_web_replay_key(
        "web_search",
        "ddg",
        "candle replay",
        provider_config={"max_results": 1},
        call_args={"max_results": 5},
        scope="exp-1",
    )
    assert k_cfg3 != k_cfg1

    db_path = tmp_path / "provider_cfg.db"
    with WebToolReplayStore(db_path, mode=WebReplayMode.RECORD_OR_REPLAY, scope="exp-1", payload_class=WebReplayPayloadClass.SYNTHETIC) as store:
        r3, hit3 = store.replay_or_fetch_sync(
            "web_search",
            "ddg",
            "candle replay",
            lambda: '{"results":[1,2,3]}',
            provider_config={"max_results": 3},
            call_args={"max_results": None},
        )
        assert (r3, hit3) == ('{"results":[1,2,3]}', False)

        # Changing provider_config max_results=3 -> 1 must miss and fetch the 1-item result.
        r1, hit1 = store.replay_or_fetch_sync(
            "web_search",
            "ddg",
            "candle replay",
            lambda: '{"results":[1]}',
            provider_config={"max_results": 1},
            call_args={"max_results": None},
        )
        assert (r1, hit1) == ('{"results":[1]}', False)

        # Original max_results=3 entry still hits cleanly.
        r3_again, hit3_again = store.replay_or_fetch_sync(
            "web_search",
            "ddg",
            "candle replay",
            lambda: "unexpected",
            provider_config={"max_results": 3},
            call_args={"max_results": None},
        )
        assert (r3_again, hit3_again) == ('{"results":[1,2,3]}', True)


def test_incompatible_payload_class_rejected_before_appending(tmp_path: Path) -> None:
    """Regression for #10191 P1: real recorded responses must never inherit a synthetic/sanitized manifest."""
    db_path = tmp_path / "synthetic_fixture.db"

    with WebToolReplayStore(
        db_path,
        mode=WebReplayMode.RECORD,
        scope="exp-1",
        payload_class=WebReplayPayloadClass.SYNTHETIC,
        experiment_id="candle-syn-1",
    ) as writer:
        writer.put_sync("web_search", "ddg", "synthetic query", '{"results":[{"title":"Fake"}]}')
        assert writer.manifest()["is_ci_shareable"] is True

    # Reopening the synthetic snapshot with payload_class="recorded" must fail closed before writing.
    with WebToolReplayStore(
        db_path,
        mode=WebReplayMode.RECORD,
        scope="exp-1",
        payload_class=WebReplayPayloadClass.RECORDED,
    ) as bad_writer:
        with pytest.raises(WebReplaySchemaMismatchError, match="incompatible writer payload_class"):
            bad_writer.replay_or_fetch_sync("web_search", "ddg", "live private query", lambda: '{"results":[{"title":"Real PII"}]}')

    # Reopening with sanitized on a synthetic snapshot is also rejected; existing row count stays 1.
    with WebToolReplayStore(
        db_path,
        mode=WebReplayMode.RECORD_OR_REPLAY,
        scope="exp-1",
        payload_class=WebReplayPayloadClass.SANITIZED,
    ) as mismatched_rw:
        with pytest.raises(WebReplaySchemaMismatchError, match="incompatible writer payload_class"):
            mismatched_rw.put_sync("web_search", "ddg", "q2", '{"results":[]}')

    # Verify the synthetic DB still has only the original entry and unchanged manifest.
    with WebToolReplayStore(db_path, mode=WebReplayMode.REPLAY_ONLY, scope="exp-1") as reader:
        res, hit = reader.replay_or_fetch_sync("web_search", "ddg", "synthetic query")
        assert hit is True
        assert res == '{"results":[{"title":"Fake"}]}'
        assert reader.manifest()["payload_class"] == "synthetic"
        assert reader.manifest()["is_ci_shareable"] is True
        assert reader.stats()["stored_entries"] == 1

    # Reverse check: a recorded snapshot cannot be reopened as synthetic either.
    rec_db = tmp_path / "recorded_fixture.db"
    with WebToolReplayStore(rec_db, mode=WebReplayMode.RECORD, scope="exp-1", payload_class=WebReplayPayloadClass.RECORDED) as rec_writer:
        rec_writer.put_sync("web_search", "ddg", "q-real", '{"results":[]}')
        assert rec_writer.manifest()["is_ci_shareable"] is False

    with WebToolReplayStore(rec_db, mode=WebReplayMode.RECORD, scope="exp-1", payload_class=WebReplayPayloadClass.SYNTHETIC) as spoof_writer:
        with pytest.raises(WebReplaySchemaMismatchError, match="incompatible writer payload_class"):
            spoof_writer.put_sync("web_search", "ddg", "q-fake", '{"results":[]}')


def test_supported_tools_and_result_types_reject_command_and_web_capture(tmp_path: Path) -> None:
    """Regression for #10191 P2: reject unsupported tools (web_capture) and non-JSON results (Command)."""
    assert validate_replay_tool_name("web_search") == "web_search"
    assert validate_replay_tool_name("WEB_FETCH") == "web_fetch"
    with pytest.raises(WebReplayUnsupportedResultError, match="web_capture"):
        validate_replay_tool_name("web_capture")

    class FakeCommand:
        def __init__(self, update: dict[str, str]) -> None:
            self.update = update

    db_path = tmp_path / "types.db"
    receipt_path = tmp_path / WEB_REPLAY_RECEIPT_FILE
    writer = WebReplayReceiptWriter(receipt_path)
    with WebToolReplayStore(
        db_path,
        mode=WebReplayMode.RECORD_OR_REPLAY,
        scope="exp-1",
        payload_class=WebReplayPayloadClass.SYNTHETIC,
        receipt_writer=writer,
    ) as store:
        with pytest.raises(WebReplayUnsupportedResultError):
            store.replay_or_fetch_sync("web_capture", "browserless", "https://example.com", lambda: FakeCommand({"file": "/tmp/a.png"}))
        with pytest.raises(WebReplayUnsupportedResultError, match="FakeCommand"):
            store.replay_or_fetch_sync("web_fetch", "custom", "https://example.com", lambda: FakeCommand({"file": "/tmp/a.png"}))
        with pytest.raises(WebReplayUnsupportedResultError, match="2-tuple"):
            store.put_sync("web_fetch", "jina", "https://example.com", ("a", "b", "c"))
        assert not db_path.exists()

    summary = verify_web_replay_receipt(receipt_path, require_replay_only_completeness=True, require_exists=True)
    assert summary.unsupported_results == 2
    assert summary.complete is False


def test_secret_redaction_permissions_and_response_header_preservation(tmp_path: Path) -> None:
    cfg_with_cred = {
        "max_results": 5,
        "api_key": "sk-secret-111",
        "proxy": "http://user:pass@proxy.local:8080",
        "timeout": 10,
    }
    args_with_headers = {
        "author": "alice",
        "headers": {"Accept-Language": "en-US"},
        "nested": {"access_token": "tok-abc", "region": "us-en"},
    }
    args_with_auth_header = {
        **args_with_headers,
        "headers": {"Authorization": "Bearer top-secret", "Accept-Language": "en-US"},
    }

    assert sanitize_replay_params(args_with_auth_header) == {
        "author": "alice",
        "headers": {"accept-language": "en-US"},
        "nested": {"region": "us-en"},
    }

    db_path = tmp_path / "redacted.db"
    with WebToolReplayStore(db_path, mode=WebReplayMode.RECORD, scope="exp-redact") as unbound:
        with pytest.raises(ValueError, match="binding_key"):
            unbound.put_sync("web_search", "p", "q", '{"results":[]}', provider_config=cfg_with_cred, call_args=args_with_headers)
        assert not db_path.exists()

    with WebToolReplayStore(db_path, mode=WebReplayMode.RECORD, scope="exp-redact", binding_key=_BINDING_KEY_1) as bound:
        with pytest.raises(ValueError, match="binding_key"):
            bound.put_sync("web_search", "p", "q", '{"results":[]}', provider_config=cfg_with_cred, call_args=args_with_auth_header)
        bound.put_sync("web_search", "p", "q", '{"results":[]}', provider_config=cfg_with_cred, call_args=args_with_headers)

    if os.name == "posix" and os.geteuid() != 0:
        assert stat.S_IMODE(db_path.stat().st_mode) == 0o600

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT scope, provider_config_json, call_args_json, credential_bound FROM web_replay_entries").fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "exp-redact"
    assert '"max_results":5' in rows[0][1]
    assert '"accept-language":"en-US"' in rows[0][2]
    assert rows[0][3] == 1

    raw_db_bytes = db_path.read_bytes()
    for forbidden in (b"sk-secret-111", b"proxy.local", b"tok-abc", _BINDING_KEY_1.encode()):
        assert forbidden not in raw_db_bytes


def test_fresh_reader_cross_credential_isolation_rotation_and_revocation(tmp_path: Path) -> None:
    """Regression for #10191 P1 (@zhfeng): fresh instance reopening SQLite enforces durable credential isolation."""
    db_path = tmp_path / "durable_cred.db"

    with WebToolReplayStore(db_path, mode=WebReplayMode.RECORD_OR_REPLAY, scope="experiment-1", binding_key=_BINDING_KEY_1) as writer:
        out_a, hit_a = writer.replay_or_fetch_sync("web_search", "p", "same-q", lambda: "response-for-A", provider_config={"api_key": "key-A"})
        assert (out_a, hit_a) == ("response-for-A", False)

    # Fresh replay_only reader with api_key=B fails closed.
    with WebToolReplayStore(db_path, mode=WebReplayMode.REPLAY_ONLY, scope="experiment-1", binding_key=_BINDING_KEY_1) as reader_b:
        with pytest.raises(WebReplayCacheMissError):
            reader_b.replay_or_fetch_sync("web_search", "p", "same-q", provider_config={"api_key": "key-B"})

    # Fresh record_or_replay reader with api_key=B misses and fetches B's own response.
    with WebToolReplayStore(db_path, mode=WebReplayMode.RECORD_OR_REPLAY, scope="experiment-1", binding_key=_BINDING_KEY_1) as rw_b:
        out_b, hit_b = rw_b.replay_or_fetch_sync("web_search", "p", "same-q", lambda: "response-for-B", provider_config={"api_key": "key-B"})
        assert (out_b, hit_b) == ("response-for-B", False)
        assert rw_b.replay_or_fetch_sync("web_search", "p", "same-q", lambda: "unexpected", provider_config={"api_key": "key-B"}) == ("response-for-B", True)
        assert rw_b.replay_or_fetch_sync("web_search", "p", "same-q", lambda: "unexpected", provider_config={"api_key": "key-A"}) == ("response-for-A", True)

    # Unauthenticated reader cannot read credential-bound rows.
    with WebToolReplayStore(db_path, mode=WebReplayMode.REPLAY_ONLY, scope="experiment-1", binding_key=_BINDING_KEY_1) as reader_no_cred:
        with pytest.raises(WebReplayCacheMissError):
            reader_no_cred.replay_or_fetch_sync("web_search", "p", "same-q")

    # Reader without binding_key fails closed in replay_only and bypasses in record_or_replay.
    with WebToolReplayStore(db_path, mode=WebReplayMode.REPLAY_ONLY, scope="experiment-1") as no_key_replay:
        with pytest.raises(WebReplayCacheMissError, match="binding_key"):
            no_key_replay.replay_or_fetch_sync("web_search", "p", "same-q", provider_config={"api_key": "key-A"})

    with WebToolReplayStore(db_path, mode=WebReplayMode.RECORD_OR_REPLAY, scope="experiment-1") as no_key_rw:
        live_out, live_hit = no_key_rw.replay_or_fetch_sync("web_search", "p", "same-q", lambda: "bypassed-live", provider_config={"api_key": "key-A"})
        assert (live_out, live_hit) == ("bypassed-live", False)
        assert no_key_rw.stats()["bypassed_isolation"] == 1

    # Key-ring rotation [K2, K1] reads K1 seamlessly and writes new entries under K2.
    with WebToolReplayStore(db_path, mode=WebReplayMode.RECORD_OR_REPLAY, scope="experiment-1", binding_key=(_BINDING_KEY_2, _BINDING_KEY_1)) as rot_rw:
        assert rot_rw.replay_or_fetch_sync("web_search", "p", "same-q", lambda: "unexpected", provider_config={"api_key": "key-A"}) == ("response-for-A", True)
        assert rot_rw.replay_or_fetch_sync("web_search", "p", "new-q", lambda: "written-under-K2", provider_config={"api_key": "key-A"}) == ("written-under-K2", False)

    # Revoking K1 ([K2] only) invalidates K1-only rows immediately while K2 rows still hit.
    with WebToolReplayStore(db_path, mode=WebReplayMode.REPLAY_ONLY, scope="experiment-1", binding_key=_BINDING_KEY_2) as revoked:
        with pytest.raises(WebReplayCacheMissError):
            revoked.replay_or_fetch_sync("web_search", "p", "same-q", provider_config={"api_key": "key-A"})
        assert revoked.replay_or_fetch_sync("web_search", "p", "new-q", provider_config={"api_key": "key-A"}) == ("written-under-K2", True)


def test_separate_process_cross_credential_isolation_and_revocation(tmp_path: Path) -> None:
    """Regression for #10191 P1 (@zhfeng): separate OS processes enforce durable credential isolation & revocation."""
    db_path = tmp_path / "cross_process.db"
    src_root = str(Path(__file__).resolve().parents[1] / "src")

    with WebToolReplayStore(db_path, mode=WebReplayMode.RECORD_OR_REPLAY, scope="experiment-1", binding_key=_BINDING_KEY_1) as writer:
        assert writer.replay_or_fetch_sync("web_search", "p", "same-q", lambda: "parent-A-response", provider_config={"api_key": "key-A"}) == ("parent-A-response", False)

    child_code = """
import json, sys
from candle.core.web_replay import WebReplayCacheMissError, WebReplayMode, WebToolReplayStore, resolve_web_replay_binding_keys

db_path, mode, api_key = sys.argv[1], sys.argv[2], sys.argv[3]
keys = resolve_web_replay_binding_keys()
cfg = {"api_key": api_key} if api_key else {}
with WebToolReplayStore(db_path, mode=WebReplayMode(mode), scope="experiment-1", binding_key=keys or None) as store:
    try:
        res, hit = store.replay_or_fetch_sync("web_search", "p", "same-q", lambda: f"child-live-{api_key}", provider_config=cfg)
        print(json.dumps({"status": "ok", "res": res, "hit": hit, "bypassed": store.stats()["bypassed_isolation"]}))
    except WebReplayCacheMissError:
        print(json.dumps({"status": "miss"}))
"""

    def _run_child(mode: str, api_key: str, binding_env: str | None) -> dict:
        env = {k: v for k, v in os.environ.items() if k != ENV_WEB_REPLAY_BINDING_KEY}
        env["PYTHONPATH"] = src_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        if binding_env is not None:
            env[ENV_WEB_REPLAY_BINDING_KEY] = binding_env
        proc = subprocess.run(
            [sys.executable, "-c", child_code, str(db_path), mode, api_key],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        return json.loads(proc.stdout.strip())

    assert _run_child("replay_only", "key-B", _BINDING_KEY_1) == {"status": "miss"}
    assert _run_child("record_or_replay", "key-B", _BINDING_KEY_1) == {"status": "ok", "res": "child-live-key-B", "hit": False, "bypassed": 0}
    assert _run_child("replay_only", "key-A", _BINDING_KEY_2) == {"status": "miss"}
    assert _run_child("replay_only", "key-A", None) == {"status": "miss"}
    assert _run_child("record_or_replay", "key-A", None) == {"status": "ok", "res": "child-live-key-A", "hit": False, "bypassed": 1}
    assert _run_child("replay_only", "key-A", _BINDING_KEY_1) == {"status": "ok", "res": "parent-A-response", "hit": True, "bypassed": 0}


def test_sealed_receipt_catches_swallowed_replay_miss_and_tampering(tmp_path: Path) -> None:
    """Experiment-level completeness check (@ggnnggez): swallowed runtime misses must still fail verification."""
    db_path = tmp_path / "frozen.db"
    with WebToolReplayStore(
        db_path,
        mode=WebReplayMode.RECORD,
        scope="exp-candle",
        payload_class=WebReplayPayloadClass.SYNTHETIC,
        experiment_id="pair-01",
    ) as recorder:
        recorder.put_sync("web_search", "ddg", "known query", '{"results":[{"title":"OK"}]}')
        recorder.put_sync("web_fetch", "jina", "https://example.org/doc", ("# Doc", {"deerflow_fetch_signals": {"truncated": False}}))
        assert recorder.manifest()["format_id"] == WEB_REPLAY_FORMAT_ID
        assert recorder.manifest()["schema_version"] == WEB_REPLAY_SCHEMA_VERSION

    snap_sha = snapshot_file_sha256(db_path)

    # 1. Clean replay_only trial: all hits, complete=True, zero body/secret leakage in receipt.
    clean_receipt = tmp_path / "trial_clean" / WEB_REPLAY_RECEIPT_FILE
    with WebToolReplayStore(
        db_path,
        mode=WebReplayMode.REPLAY_ONLY,
        scope="exp-candle",
        receipt_writer=WebReplayReceiptWriter(clean_receipt, snapshot_sha256=snap_sha),
    ) as clean_store:
        r_search, hit1 = clean_store.replay_or_fetch_sync("web_search", "ddg", "known query")
        r_fetch, hit2 = clean_store.replay_or_fetch_sync("web_fetch", "jina", "https://example.org/doc")
        assert (hit1, hit2) == (True, True)
        assert r_search == '{"results":[{"title":"OK"}]}'
        assert isinstance(r_fetch, tuple) and r_fetch == ("# Doc", {"deerflow_fetch_signals": {"truncated": False}})

    clean_summary = verify_web_replay_receipt(clean_receipt, expected_snapshot_sha256=snap_sha, require_exists=True)
    assert clean_summary.complete is True
    assert clean_summary.total_calls == 2
    assert clean_summary.hits == 2
    assert clean_summary.misses == 0
    assert clean_summary.problems == ()
    receipt_text = clean_receipt.read_text(encoding="utf-8")
    assert "# Doc" not in receipt_text and "known query" not in receipt_text

    # 2. Swallowed miss trial: even if the runtime/agent catches WebReplayCacheMissError and keeps going,
    #    the offline receipt verifier MUST mark complete=False with misses=1.
    swallowed_receipt = tmp_path / "trial_swallowed" / WEB_REPLAY_RECEIPT_FILE
    with WebToolReplayStore(
        db_path,
        mode=WebReplayMode.REPLAY_ONLY,
        scope="exp-candle",
        receipt_writer=WebReplayReceiptWriter(swallowed_receipt, snapshot_sha256=snap_sha),
    ) as swallow_store:
        swallow_store.replay_or_fetch_sync("web_search", "ddg", "known query")
        try:
            swallow_store.replay_or_fetch_sync("web_search", "ddg", "unrecorded query")
        except WebReplayCacheMissError:
            pass  # Simulates tool runtime turning the exception into an error string and continuing.

    swallowed_summary = verify_web_replay_receipt(swallowed_receipt, expected_snapshot_sha256=snap_sha, require_exists=True)
    assert swallowed_summary.complete is False
    assert swallowed_summary.hits == 1
    assert swallowed_summary.misses == 1
    assert any("1 web replay miss" in p for p in swallowed_summary.problems)

    # 3. Snapshot digest mismatch, corrupt JSON line (without echoing raw text), and missing receipt.
    wrong_sha = verify_web_replay_receipt(clean_receipt, expected_snapshot_sha256="0" * 64, require_exists=True)
    assert wrong_sha.complete is False
    assert any("snapshot_sha256" in p for p in wrong_sha.problems)

    corrupt_receipt = tmp_path / "corrupt.jsonl"
    corrupt_receipt.write_text('{"seq": 1, "secret_payload": "DO_NOT_ECHO"}\nnot-json-secret\n', encoding="utf-8")
    corrupt_summary = verify_web_replay_receipt(corrupt_receipt, require_exists=True)
    assert corrupt_summary.complete is False
    assert all("DO_NOT_ECHO" not in p and "not-json-secret" not in p for p in corrupt_summary.problems)

    missing_summary = verify_web_replay_receipt(tmp_path / "absent.jsonl", require_exists=True)
    assert missing_summary.complete is False
    assert any("missing" in p for p in missing_summary.problems)


def test_async_replay_and_error_skipping(tmp_path: Path) -> None:
    db_path = tmp_path / "async.db"
    receipt = tmp_path / WEB_REPLAY_RECEIPT_FILE

    async def _run() -> None:
        store = WebToolReplayStore(
            db_path,
            mode=WebReplayMode.RECORD_OR_REPLAY,
            scope="exp-async",
            payload_class=WebReplayPayloadClass.SYNTHETIC,
            receipt_writer=WebReplayReceiptWriter(receipt),
        )
        try:
            assert is_error_tool_result(("HTTP 503", {"deerflow_http_response": {"status_code": 503}})) is True
            err_res, err_hit = await store.replay_or_fetch_async(
                "web_fetch",
                "jina",
                "https://example.org/err",
                lambda: asyncio.sleep(0, result=("HTTP 503", {"deerflow_http_response": {"status_code": 503}})),
            )
            assert err_hit is False and err_res[0] == "HTTP 503"
            assert store.stats()["errors_skipped"] == 1
            assert store.stats()["stored_entries"] == 0

            ok_res, ok_hit = await store.replay_or_fetch_async(
                "web_fetch",
                "jina",
                "https://example.org/ok/",
                lambda: asyncio.sleep(0, result=("# OK", {"source": "jina"})),
            )
            assert ok_hit is False and ok_res == ("# OK", {"source": "jina"})
            # Trailing slash distinguishes /ok from /ok/.
            assert store.get_sync("web_fetch", "jina", "https://example.org/ok") == (False, None)
            replay_res, replay_hit = await store.replay_or_fetch_async("web_fetch", "jina", "https://example.org/ok/")
            assert replay_hit is True and replay_res == ("# OK", {"source": "jina"})
        finally:
            await store.aclose()

    asyncio.run(_run())
    summary = verify_web_replay_receipt(receipt, require_replay_only_completeness=False, require_exists=True)
    assert summary.errors_skipped == 1
    assert summary.recorded == 1
    assert summary.hits == 1


def test_fixture_builder_and_frozen_snapshot_inspector_enforce_synthetic_or_sanitized(tmp_path: Path) -> None:
    """Candle #20 scope: fixture builder supports synthetic/sanitized only and rejects recorded."""
    with pytest.raises(ValueError, match="synthetic.*sanitized"):
        WebReplayFixtureBuilder(tmp_path / "nope.db", scope="exp-1", payload_class=WebReplayPayloadClass.RECORDED)

    syn_db = tmp_path / "syn.db"
    with WebReplayFixtureBuilder(syn_db, scope="exp-builder", payload_class="synthetic", experiment_id="exp-01") as builder:
        builder.add_search("ddg", "candle", '{"results":[{"title":"Candle"}]}', provider_config={"max_results": 3})
        builder.add_fetch("jina", "https://example.org/spec", "# Spec", artifact={"deerflow_fetch_signals": {"truncated": False}})
        manifest = builder.manifest()
        assert manifest["payload_class"] == "synthetic"
        assert manifest["is_ci_shareable"] is True

    info = inspect_frozen_web_replay_snapshot(syn_db)
    assert info["stored_entries"] == 2
    assert info["manifest"]["payload_class"] == "synthetic"
    assert info["snapshot_sha256"] == snapshot_file_sha256(syn_db)

    # A 'recorded' snapshot is refused by default in frozen replay_only experiments.
    rec_db = tmp_path / "recorded.db"
    with WebToolReplayStore(rec_db, mode=WebReplayMode.RECORD, scope="exp-1", payload_class=WebReplayPayloadClass.RECORDED) as rec:
        rec.put_sync("web_search", "ddg", "q", '{"results":[]}')
    with pytest.raises(WebReplaySchemaMismatchError, match="recorded"):
        inspect_frozen_web_replay_snapshot(rec_db)


def test_controls_web_replay_schema_pins_and_credential_guards(tmp_path: Path) -> None:
    task_dir = tmp_path / "task-a"
    task_dir.mkdir()
    (task_dir / "task.yaml").write_text(
        "type: artifact_delivery\nturns: ['Hi']\nchecks:\n  - id: ok\n    kind: event\n    type: run.terminal\n",
        encoding="utf-8",
    )
    task = load_task(task_dir)

    spec = ExperimentSpec.model_validate(
        {
            "name": "web-replay-check",
            "declared_lever": "tool_search.enabled",
            "model": {"name": "scripted", "use": SCRIPTED_MODEL_USE, "model": "scripted"},
            "trials": 1,
            "tasks": ["task-a"],
            "controls": {
                "web_replay": {
                    "fixture": "fixtures/web_replay.db",
                    "scope": "exp-control",
                    "tools": [
                        {"name": "web_fetch", "provider": "jina"},
                        {"name": "web_search", "provider": "ddg", "config": {"max_results": 3}},
                    ],
                }
            },
            "arms": {
                "control": {"config": {"tool_search": {"enabled": False}}},
                "treatment": {"config": {"tool_search": {"enabled": True}}},
            },
        }
    )
    assert [t.name for t in spec.controls.web_replay.tools] == ["web_fetch", "web_search"]
    assert "candle.adapters.deerflow.web_replay:web_search_tool" not in ALLOWED_USE

    cfg = trial_config(spec, task, spec.arms["control"], tmp_path / "home")
    assert any(g["name"] == "web" for g in cfg["tool_groups"])
    web_tools = {t["name"]: t for t in cfg["tools"] if t.get("group") == "web"}
    assert web_tools["web_search"]["use"] == "candle.adapters.deerflow.web_replay:web_search_tool"
    assert web_tools["web_search"]["max_results"] == 3
    assert web_tools["web_fetch"]["use"] == "candle.adapters.deerflow.web_replay:web_fetch_tool"

    # Literal credentials inside controls.web_replay.tools[].config are refused by check_credentials.
    bad_cred_spec = ExperimentSpec.model_validate(
        {
            **spec.model_dump(mode="json"),
            "controls": {
                "web_replay": {
                    "fixture": "fixtures/web_replay.db",
                    "scope": "exp-control",
                    "tools": [{"name": "web_search", "provider": "tavily", "config": {"api_key": "tvly-literal-secret"}}],
                }
            },
        }
    )
    with pytest.raises(PlanRefused, match="controls.web_replay.tools\\[0\\].config.api_key"):
        check_credentials(bad_cred_spec, [task])

    # Runner env prefix CANDLE_WEB_REPLAY_* cannot be smuggled via $VAR references.
    bad_env_spec = ExperimentSpec.model_validate(
        {
            **spec.model_dump(mode="json"),
            "controls": {
                "web_replay": {
                    "fixture": "fixtures/web_replay.db",
                    "scope": "exp-control",
                    "tools": [{"name": "web_search", "provider": "tavily", "config": {"api_key": "$CANDLE_WEB_REPLAY_DB"}}],
                }
            },
        }
    )
    with pytest.raises(PlanRefused, match="runner environment variable"):
        trial_references(bad_env_spec, [task])


def test_offline_grade_trial_blocks_swallowed_web_replay_miss(tmp_path: Path) -> None:
    """Candle #20 triage contract: a replay miss marks the trial triage='blocked' (passed=None) even when checks pass."""
    task_dir = tmp_path / "tasks" / "web-check"
    task_dir.mkdir(parents=True)
    (task_dir / "task.yaml").write_text(
        "type: artifact_delivery\nturns: ['Check']\nchecks:\n  - id: out\n    kind: file_exists\n    path: outputs/result.txt\n",
        encoding="utf-8",
    )
    task = load_task(task_dir)

    snap_sha = "a" * 64
    frozen = FrozenWebReplay(
        fixture_file="web_replay.db",
        snapshot_sha256=snap_sha,
        scope="exp-grade",
        payload_class="synthetic",
        tools=(FrozenWebReplayTool(name="web_search", provider="ddg"),),
    )

    def _make_passing_trial(name: str) -> TrialBundle:
        out = tmp_path / f"out_{name}"
        events = synthetic.delivery_events("Check", ["outputs/result.txt"])
        directory = synthetic.write_trial(
            out,
            task_id=task.id,
            arm="control",
            rep=1,
            events=events,
            runs=[synthetic.run_record(events)],
            files={"outputs/result.txt": "ok"},
        )
        return TrialBundle(directory)

    # 1. Clean replay receipt (2 hits, 0 misses) -> behavior + passed=True + replay metrics populated.
    clean_bundle = _make_passing_trial("clean")
    clean_writer = WebReplayReceiptWriter(clean_bundle.directory / WEB_REPLAY_RECEIPT_FILE, snapshot_sha256=snap_sha)
    clean_writer.append(tool_name="web_search", provider="ddg", scope="exp-grade", cache_key="b" * 64, outcome="hit", elapsed_ms=0.8)
    clean_writer.append(tool_name="web_search", provider="ddg", scope="exp-grade", cache_key="c" * 64, outcome="hit", elapsed_ms=1.2)
    clean_grade = grade_trial(clean_bundle, task, _web_replay=frozen)
    assert clean_grade.triage == "behavior"
    assert clean_grade.passed is True
    assert clean_grade.metrics.web_replay_hits == 2
    assert clean_grade.metrics.web_replay_misses == 0
    assert clean_grade.metrics.web_replay_elapsed_ms == pytest.approx(2.0)

    # 2. Swallowed replay miss (1 hit, 1 miss) on the SAME otherwise-passing trial -> triage='blocked', passed=None.
    miss_bundle = _make_passing_trial("swallowed-miss")
    miss_writer = WebReplayReceiptWriter(miss_bundle.directory / WEB_REPLAY_RECEIPT_FILE, snapshot_sha256=snap_sha)
    miss_writer.append(tool_name="web_search", provider="ddg", scope="exp-grade", cache_key="b" * 64, outcome="hit", elapsed_ms=0.5)
    miss_writer.append(tool_name="web_search", provider="ddg", scope="exp-grade", cache_key="d" * 64, outcome="miss", elapsed_ms=0.4)
    miss_grade = grade_trial(miss_bundle, task, _web_replay=frozen)
    assert miss_grade.triage == "blocked"
    assert miss_grade.passed is None
    assert "web_replay_incomplete" in miss_grade.flags
    assert "web_replay_miss" in miss_grade.flags
    assert "misses=1" in miss_grade.triage_reason
    assert miss_grade.metrics.web_replay_hits == 1
    assert miss_grade.metrics.web_replay_misses == 1

    # 3. Missing receipt file -> triage='blocked', passed=None.
    missing_bundle = _make_passing_trial("missing-receipt")
    missing_grade = grade_trial(missing_bundle, task, _web_replay=frozen)
    assert missing_grade.triage == "blocked"
    assert missing_grade.passed is None
    assert "web_replay_incomplete" in missing_grade.flags
