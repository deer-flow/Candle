"""A needed command or package is shown by the agent's own shell, in the planned place, before a plan exists."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest
import yaml

from candle.chp import plan, rehearse
from candle.chp.records import Plan

LIBRARY = Path(plan.__file__).parent / "library"
CODEX = shutil.which("codex")
REFERENCE = [sys.executable, "-m", "candle.hosts.reference"]
HOST = [sys.executable, "-m", "candle.hosts.codex", "--binary", os.path.realpath(CODEX or "")]
codex = pytest.mark.skipif(CODEX is None, reason="no codex executable")


def library(root: Path, requires: list[str]) -> Path:
    for kind in ("tasks", "scripts"):
        shutil.copytree(LIBRARY / kind, root / kind)
    (root / "experiments").mkdir()
    experiment = yaml.safe_load((LIBRARY / "experiments/any-tool-output-limit.yaml").read_text()) | {"tasks": ["output-short"]}
    (root / "experiments/one.yaml").write_text(yaml.safe_dump(experiment))
    task = root / "tasks/output-short/task.yaml"
    task.write_text(yaml.safe_dump(yaml.safe_load(task.read_text()) | {"requires": requires}))
    return root / "experiments/one.yaml"


@codex
def test_what_the_agent_has_is_in_the_plan(tmp_path):
    result: Plan = plan.plan(library(tmp_path / "lib", ["command:ls", "python:json"]), HOST, tmp_path / "out")
    assert set(result.rehearsed) == {"output-short/control", "output-short/treatment"}
    assert set(result.rehearsed["output-short/control"]) == {"command:ls", "python:json"} and result.rehearsed["output-short/control"]["python:json"][:1].isdigit()
    assert Plan.model_validate_json((tmp_path / "out/plan.json").read_text()).rehearsed == result.rehearsed


@codex
@pytest.mark.parametrize("name", ["command:no-such-program", "python:no_such_package"])
def test_what_the_agent_lacks_refuses_the_plan_by_name(tmp_path, name):
    with pytest.raises(plan.PlanRefused, match=f"does not have {name}") as refused:
        plan.plan(library(tmp_path / "lib", ["command:ls", name]), HOST, tmp_path / "out")
    assert "Traceback" not in str(refused.value) and not (tmp_path / "out/plan.json").exists()


def test_a_host_without_a_shell_cannot_show_anything(tmp_path):
    with pytest.raises(plan.PlanRefused, match="no shell to show command:ls"):
        plan.plan(library(tmp_path / "lib", ["command:ls"]), REFERENCE, tmp_path / "out")


def test_only_plain_names_reach_a_shell():
    assert rehearse.wanted(("python:json", "command:ls; rm x", "python:a'b", "files", "command:")) == ("python:json",)


def test_an_echo_of_the_command_is_not_an_answer():
    command = rehearse._command("command:ls", "0123abcd")
    assert "dcba3210" not in command and "dcba3210" not in rehearse._command("python:json", "0123abcd")
