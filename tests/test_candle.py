"""Distribution and cross-repository boundaries that have no in-tree DeerFlow equivalent."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from candle.adapters.deerflow.ci import _prompt
from candle.core import load_tasks, synthetic
from candle.core.bundle import RunnerIdentity
from candle.core.config import is_scripted
from candle.core.materials.harness import expected_origins
from candle.core.repository import HOST_ENV, git_env
from candle.core.spec import resolve_experiment, static_experiment_tasks


def command(tmp_path, *args, host=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GIT_")) and k != HOST_ENV}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    if host is not None:
        env[HOST_ENV] = str(host)
    return subprocess.run([sys.executable, "-P", "-s", "-B", "-m", "candle", *args], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)


def test_static_validation_and_bundled_patch_do_not_resolve_a_checkout(tmp_path):
    result = command(tmp_path, "validate-tasks")
    assert result.returncode == 0 and result.stdout.count(": ok") == 5
    assert "Static checks only" in result.stderr
    result = command(tmp_path, "validate-tasks", "--experiment", "system-prompt-stability")
    assert result.returncode == 0 and result.stdout.count(": ok") == 2
    assert {task.id for task in static_experiment_tasks(resolve_experiment("smoke"))} == {"deliver-csv-summary"}


def test_execution_does_not_guess_a_host_from_the_working_directory(tmp_path):
    result = command(tmp_path, "plan", "smoke")
    assert result.returncode == 2 and "--deerflow-root" in result.stderr
    result = command(tmp_path, "plan", "smoke", "--deerflow-root", str(tmp_path))
    assert result.returncode == 2 and "DeerFlow Git checkout" in result.stderr
    assert not list(tmp_path.iterdir())


def test_offline_grading_ignores_an_invalid_host_and_preserves_legacy_probes(tmp_path):
    (task,) = load_tasks(["deliver-csv-summary"])
    out = tmp_path / "run"
    plan = synthetic.write_plan(out, [task])
    assert "runner" not in plan.model_dump()
    files = {"outputs/summary.json": (task.reference_dir / "outputs/summary.json").read_text()}
    for order, arm in enumerate(("control", "treatment")):
        events = synthetic.delivery_events(task.turns[0], list(files))
        synthetic.write_trial(out, task_id=task.id, arm=arm, order=order, events=events, runs=[synthetic.run_record(events, status="success")], files=files, state=synthetic.thread_state(task.turns[0]))
    frozen = {file: file.read_bytes() for file in out.rglob("*") if file.is_file()}
    for stage in ("grade", "report"):
        result = command(tmp_path, stage, str(out), "--json", host=tmp_path / "missing")
        assert result.returncode == 0, result.stderr
        if stage == "report":
            paired = json.loads(result.stdout)["paired"]
            assert paired["pairs"] == paired["control_passes"] == paired["treatment_passes"] == 1
    assert all(file.read_bytes() == original for file, original in frozen.items())


def test_compatibility_stays_limited_to_scripted_models_and_known_receipt_versions():
    for package in ("candle", "scripts.benchmark.agent_tasks"):
        for module in ("scripted_model", "runtime.scripted_model"):
            assert is_scripted({"use": f"{package}.{module}:ScriptedChatModel"})
    assert not is_scripted({"use": "unknown.scripted_model:ScriptedChatModel"})
    assert "scripts.benchmark.agent_tasks" in expected_origins("control", 1)
    assert "candle" in expected_origins("control", 2)
    with pytest.raises(ValidationError):
        RunnerIdentity.model_validate({"version": "untrusted", "sha256": "missing"})


def test_git_hooks_cannot_redirect_repository_selection(monkeypatch):
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.setenv(key, "/other")
    env = git_env()
    assert not set(env).intersection({"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"})
    assert env["GIT_NO_LAZY_FETCH"] == env["GIT_NO_REPLACE_OBJECTS"] == "1"


def test_prompt_verification_requires_the_reversed_arm_and_the_scripted_retry():
    original = {"revision": "a" * 40, "baseline": "base", "tree": "base", "patch": None}
    subjects = {"control": original | {"patch": "reverse", "tree": "old"}, "treatment": original}
    checks = [{"task_id": task, "arm": arm, "rep": 1} for arm in subjects for task in ("system-stable-first-durable", "system-stable-tool-result")]
    observations = [row | {"evidence": "model_requests.v1", "records": 3 if row["task_id"].endswith("tool-result") else 2, "status": "observed"} for row in checks]
    report = {"experiment": {"subjects": subjects}, "observations": observations, "trial_checks": checks}
    _prompt(report, original["revision"])
    observations[-1]["records"] = 2
    with pytest.raises(ValueError, match="observations"):
        _prompt(report, original["revision"])
    subjects["control"] = original
    with pytest.raises(ValueError, match="reverse patch"):
        _prompt(report, original["revision"])
