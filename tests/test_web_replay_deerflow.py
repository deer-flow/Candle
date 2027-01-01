"""End-to-end real Gateway integration tests for Candle Web Replay against unmodified DeerFlow.

Run via:
    CANDLE_DEERFLOW_ROOT=/path/to/deer-flow uv run --locked python scripts/test_deerflow.py -q tests/test_web_replay_deerflow.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
import yaml

from candle.core.bundle import (
    EVENTS_FILE,
    STATE_FILE,
    read_experiment,
    read_json,
    read_jsonl,
    trial_dir,
    verify_seal,
)
from candle.core.config import SCRIPTED_MODEL_USE
from candle.core.grade import grade_experiment
from candle.core.report import build_report
from candle.core.run import run_experiment
from candle.core.spec import load_experiment
from candle.core.web_replay import (
    ENV_WEB_REPLAY_BINDING_KEY,
    WEB_REPLAY_RECEIPT_FILE,
    WebReplayCacheMissError,
    WebReplayFixtureBuilder,
    snapshot_file_sha256,
    verify_web_replay_receipt,
)

pytestmark = [pytest.mark.benchmark, pytest.mark.deerflow]

_BINDING_KEY = "candle-deerflow-binding-key-0123456789"


def _write_web_replay_experiment(
    exp_dir: Path,
    *,
    script_turns: list,
    fixture_scope: str = "candle-e2e-scope",
    search_payload: str,
    fetch_content: str,
    fetch_artifact: dict,
) -> Path:
    exp_dir.mkdir(parents=True, exist_ok=True)
    fixture_path = exp_dir / "fixtures" / "web_replay.db"
    with WebReplayFixtureBuilder(fixture_path, scope=fixture_scope, payload_class="synthetic", experiment_id="candle-e2e") as builder:
        builder.add_search("ddg", "DeerFlow Candle web replay", search_payload, provider_config={"max_results": 3})
        builder.add_fetch(
            "jina",
            "https://example.org/spec?sort=code&sort=label",
            fetch_content,
            artifact=fetch_artifact,
        )

    task_dir = exp_dir / "tasks" / "web-replay-smoke"
    task_dir.mkdir(parents=True)
    (task_dir / "task.yaml").write_text(
        yaml.safe_dump(
            {
                "type": "artifact_delivery",
                "turns": ["Search for the Candle web replay spec, fetch it, and write outputs/summary.json."],
                "checks": [
                    {"id": "delivered", "kind": "delivered", "path": "outputs/summary.json"},
                    {"id": "json_ok", "kind": "json_file", "path": "outputs/summary.json"},
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
        newline="\n",
    )

    script_dir = exp_dir / "scripted"
    script_dir.mkdir(parents=True)
    (script_dir / "web-replay-smoke.yaml").write_text(yaml.safe_dump({"turns": script_turns}, sort_keys=False), encoding="utf-8", newline="\n")

    (exp_dir / "experiment.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "web-replay-e2e",
                "description": "Paired offline web replay smoke test through the real DeerFlow Gateway.",
                "declared_lever": "tool_search.enabled",
                "model": {
                    "name": "scripted",
                    "display_name": "Scripted",
                    "use": SCRIPTED_MODEL_USE,
                    "model": "scripted",
                },
                "trials": 1,
                "tasks": ["web-replay-smoke"],
                "controls": {
                    "web_replay": {
                        "fixture": "fixtures/web_replay.db",
                        "scope": fixture_scope,
                        "tools": [
                            {"name": "web_search", "provider": "ddg", "config": {"max_results": 3}},
                            {"name": "web_fetch", "provider": "jina"},
                        ],
                    }
                },
                "arms": {
                    "control": {"config": {"tool_search": {"enabled": False}}},
                    "treatment": {"config": {"tool_search": {"enabled": True}}},
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
        newline="\n",
    )
    return fixture_path


def _extract_tool_messages(state: dict) -> dict[str, dict]:
    messages = (state.get("values") or {}).get("messages") or []
    return {msg["name"]: msg for msg in messages if isinstance(msg, dict) and msg.get("type") == "tool" and msg.get("name")}


def test_real_gateway_paired_web_replay_end_to_end(tmp_path: Path) -> None:
    """Both arms run through unmodified DeerFlow Gateway via tools[].use and replay identical search + fetch artifacts."""
    search_payload = json.dumps(
        {
            "query": "DeerFlow Candle web replay",
            "total_results": 1,
            "results": [{"title": "Candle Spec", "url": "https://example.org/spec?sort=code&sort=label", "content": "Frozen snippet."}],
        },
        ensure_ascii=False,
    )
    fetch_content = "# Candle Spec\nDeterministic replay works across both arms."
    fetch_artifact = {"deerflow_fetch_signals": {"truncated": True, "should_escalate": False}}

    exp_dir = tmp_path / "exp_hit"
    _write_web_replay_experiment(
        exp_dir,
        search_payload=search_payload,
        fetch_content=fetch_content,
        fetch_artifact=fetch_artifact,
        script_turns=[
            [
                {"tool_calls": [{"name": "web_search", "args": {"query": "  deerflow candle web replay  "}}]},
                {"tool_calls": [{"name": "web_fetch", "args": {"url": "https://EXAMPLE.ORG:443/spec?sort=code&sort=label#top"}}]},
                {
                    "tool_calls": [
                        {
                            "name": "write_file",
                            "args": {
                                "description": "Write summary",
                                "path": "/mnt/user-data/outputs/summary.json",
                                "content": '{"source": "frozen", "status": "ok"}',
                            },
                        }
                    ]
                },
                {"tool_calls": [{"name": "present_files", "args": {"filepaths": ["/mnt/user-data/outputs/summary.json"]}}]},
                {"text": "Summary written from frozen web replay fixture."},
            ]
        ],
    )

    out_dir = tmp_path / "out_hit"
    spec = load_experiment(exp_dir)
    tasks = spec.load_tasks()
    records = run_experiment(spec, tasks, out=out_dir)
    assert len(records) == 2
    assert all(rec.status == "completed" for rec in records)

    experiment = read_experiment(out_dir)
    assert experiment is not None and experiment.web_replay is not None

    arm_tool_msgs: dict[str, dict[str, dict]] = {}
    for arm in ("control", "treatment"):
        tdir = trial_dir(out_dir, "web-replay-smoke", arm, 1)
        assert verify_seal(out_dir, tdir, experiment) is None
        receipt_summary = verify_web_replay_receipt(
            tdir / WEB_REPLAY_RECEIPT_FILE,
            expected_snapshot_sha256=experiment.web_replay.snapshot_sha256,
            require_exists=True,
        )
        assert receipt_summary.complete is True
        assert receipt_summary.hits == 2
        assert receipt_summary.misses == 0

        state = read_json(tdir / STATE_FILE)
        msgs = _extract_tool_messages(state)
        assert msgs["web_search"]["content"] == search_payload
        assert msgs["web_fetch"]["content"] == fetch_content
        assert msgs["web_fetch"]["artifact"] == fetch_artifact
        arm_tool_msgs[arm] = msgs

        # Events stream also captured both tool calls without errors.
        events = read_jsonl(tdir / EVENTS_FILE)
        assert any(ev.get("event_type") == "run.delivery" for ev in events)

    assert arm_tool_msgs["control"]["web_search"]["content"] == arm_tool_msgs["treatment"]["web_search"]["content"]
    assert arm_tool_msgs["control"]["web_fetch"]["content"] == arm_tool_msgs["treatment"]["web_fetch"]["content"]
    assert arm_tool_msgs["control"]["web_fetch"]["artifact"] == arm_tool_msgs["treatment"]["web_fetch"]["artifact"]

    grades = grade_experiment(out_dir)
    assert len(grades) == 2
    for grade in grades:
        assert grade.triage == "behavior"
        assert grade.passed is True
        assert grade.metrics.web_replay_hits == 2
        assert grade.metrics.web_replay_misses == 0
        assert grade.metrics.web_replay_elapsed_ms is not None and grade.metrics.web_replay_elapsed_ms >= 0.0

    report = build_report(out_dir)
    assert report["paired"]["pairs"] == 1
    assert report["arms"]["control"]["included_pairs"] == 1
    assert report["arms"]["control"]["pass_rate"] == 1.0
    assert report["arms"]["treatment"]["pass_rate"] == 1.0
    assert report["web_replay"]["total_hits"] == 4
    assert report["web_replay"]["total_misses"] == 0
    assert report["web_replay"]["blocked_trials"] == 0


def test_real_gateway_swallowed_replay_miss_is_blocked_at_experiment_level(tmp_path: Path) -> None:
    """Even when a replay miss becomes a routine tool error and the agent finishes passing checks, grade blocks the trial."""
    exp_dir = tmp_path / "exp_miss"
    _write_web_replay_experiment(
        exp_dir,
        search_payload='{"results": []}',
        fetch_content="# Unused",
        fetch_artifact={"deerflow_fetch_signals": {"truncated": False}},
        script_turns=[
            [
                # Triggers WebReplayCacheMissError inside DeerFlow ToolNode; agent ignores the tool error and delivers output anyway.
                {"tool_calls": [{"name": "web_search", "args": {"query": "unrecorded query missing from snapshot"}}]},
                {
                    "tool_calls": [
                        {
                            "name": "write_file",
                            "args": {
                                "description": "Write fallback summary despite replay miss",
                                "path": "/mnt/user-data/outputs/summary.json",
                                "content": '{"source": "hallucinated_after_miss"}',
                            },
                        }
                    ]
                },
                {"tool_calls": [{"name": "present_files", "args": {"filepaths": ["/mnt/user-data/outputs/summary.json"]}}]},
                {"text": "Delivered output after ignoring the search error."},
            ]
        ],
    )

    out_dir = tmp_path / "out_miss"
    spec = load_experiment(exp_dir)
    tasks = spec.load_tasks()
    records = run_experiment(spec, tasks, out=out_dir)
    # Real Gateway completes the trial normally because ToolNode converts the miss exception to a tool error message.
    assert len(records) == 2
    assert all(rec.status == "completed" for rec in records)

    # Candle's offline grader inspects the sealed web-replay.jsonl receipt and blocks both arms (excluded from pass rates).
    grades = grade_experiment(out_dir)
    assert len(grades) == 2
    for grade in grades:
        assert grade.triage == "blocked"
        assert grade.passed is None
        assert "web_replay_incomplete" in grade.flags
        assert "web_replay_miss" in grade.flags
        assert grade.metrics.web_replay_misses == 1
        assert grade.metrics.web_replay_hits == 0

    report = build_report(out_dir)
    assert report["paired"]["pairs"] == 0
    assert len(report["paired"]["excluded_pairs"]) == 1
    assert report["web_replay"]["total_hits"] == 0
    assert report["web_replay"]["total_misses"] == 2
    assert report["web_replay"]["blocked_trials"] == 2
    assert any("frozen web replay inputs were incomplete" in c for c in report["caveats"])


def test_deerflow_adapter_separates_provider_config_preserves_urls_and_isolates_credentials(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Adapter-level check on unmodified DeerFlow: max_results config, URL path/query fidelity, and keyed credential isolation."""
    from candle.adapters.deerflow.web_replay import (
        ENV_WEB_REPLAY_DB,
        ENV_WEB_REPLAY_RECEIPT_PATH,
        ENV_WEB_REPLAY_SCOPE,
        ENV_WEB_REPLAY_SNAPSHOT_SHA256,
        ENV_WEB_REPLAY_TOOLS,
        reset_replay_runtime,
        web_fetch_tool,
        web_search_tool,
    )

    reset_replay_runtime()
    db_path = tmp_path / "adapter_fixture.db"
    receipt = tmp_path / WEB_REPLAY_RECEIPT_FILE

    with WebReplayFixtureBuilder(db_path, scope="adapter-scope", payload_class="synthetic", binding_key=_BINDING_KEY) as builder:
        builder.add_search("ddg", "alpha", '{"count": 3}', provider_config={"max_results": 3})
        builder.add_search("ddg", "alpha", '{"count": 1}', provider_config={"max_results": 1})
        builder.add_search("tavily", "secret-q", '{"tenant": "A"}', provider_config={"api_key": "cred-A"})
        builder.add_fetch("jina", "https://example.org/foo", "no-slash", artifact=None)
        builder.add_fetch("jina", "https://example.org/foo/", "with-slash", artifact={"tag": "slash"})
        builder.add_fetch("jina", "https://example.org/q?sort=code&sort=label", "code-first", artifact=None)
        builder.add_fetch("jina", "https://example.org/q?sort=label&sort=code", "label-first", artifact=None)

    snap_sha = snapshot_file_sha256(db_path)
    monkeypatch.setenv(ENV_WEB_REPLAY_DB, str(db_path))
    monkeypatch.setenv(ENV_WEB_REPLAY_SCOPE, "adapter-scope")
    monkeypatch.setenv(ENV_WEB_REPLAY_SNAPSHOT_SHA256, snap_sha)
    monkeypatch.setenv(ENV_WEB_REPLAY_RECEIPT_PATH, str(receipt))
    monkeypatch.setenv(ENV_WEB_REPLAY_BINDING_KEY, _BINDING_KEY)

    try:
        # 1. max_results=3 vs max_results=1 in provider_config never collide when call omits max_results.
        monkeypatch.setenv(ENV_WEB_REPLAY_TOOLS, json.dumps({"web_search": {"provider": "ddg", "config": {"max_results": 3}}}))
        assert web_search_tool.invoke({"query": "alpha"}) == '{"count": 3}'
        monkeypatch.setenv(ENV_WEB_REPLAY_TOOLS, json.dumps({"web_search": {"provider": "ddg", "config": {"max_results": 1}}}))
        assert web_search_tool.invoke({"query": "alpha"}) == '{"count": 1}'

        # 2. Trailing slashes and repeated query parameter order remain distinct on web_fetch.
        monkeypatch.setenv(ENV_WEB_REPLAY_TOOLS, json.dumps({"web_fetch": {"provider": "jina", "config": {}}}))

        async def _check_fetch() -> None:
            assert await web_fetch_tool.coroutine(url="https://example.org/foo") == ("no-slash", None)
            assert await web_fetch_tool.coroutine(url="https://example.org/foo/") == ("with-slash", {"tag": "slash"})
            assert await web_fetch_tool.coroutine(url="https://example.org/q?sort=code&sort=label") == ("code-first", None)
            assert await web_fetch_tool.coroutine(url="https://example.org/q?sort=label&sort=code") == ("label-first", None)

        asyncio.run(_check_fetch())

        # 3. Credential-bound entry hits with cred-A and fails closed with cred-B.
        monkeypatch.setenv(ENV_WEB_REPLAY_TOOLS, json.dumps({"web_search": {"provider": "tavily", "config": {"api_key": "cred-A"}}}))
        assert web_search_tool.invoke({"query": "secret-q"}) == '{"tenant": "A"}'
        monkeypatch.setenv(ENV_WEB_REPLAY_TOOLS, json.dumps({"web_search": {"provider": "tavily", "config": {"api_key": "cred-B"}}}))
        with pytest.raises(WebReplayCacheMissError):
            web_search_tool.invoke({"query": "secret-q"})
    finally:
        reset_replay_runtime()
