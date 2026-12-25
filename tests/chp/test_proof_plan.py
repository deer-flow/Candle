"""Planning and launch must agree on what the host will build."""

import json
from types import SimpleNamespace

import pytest
from test_plan import host, library

from candle.chp import plan, run, schema


def test_observer_change_between_previews_is_drift(tmp_path):
    definition = library(tmp_path)
    fake = tmp_path / "fake.py"
    # Only the second preview uses a different observer. Keep the same host and agent.
    fake.write_text(
        fake.read_text()
        .replace(
            "taps = (",
            """
        counter=Path(__file__).with_suffix(".count")
        number=int(counter.read_text())+1 if counter.exists() else 1
        counter.write_text(str(number))
        taps = (""",
        )
        .replace('digest="0"*64', 'digest=("1" if number==3 and name=="conversation" else "0")*64')
    )
    out = tmp_path / "archive"
    with pytest.raises(plan.PlanRefused, match="drift: manifest changed"):
        plan.plan(definition, host(tmp_path), out, timeout=5)
    assert not (out / "plan.json").exists()


def test_interactive_mode_is_required(tmp_path):
    definition = library(tmp_path)
    fake = tmp_path / "fake.py"
    fake.write_text(fake.read_text().replace('host="test"', 'host="test",interactions=("batch",)'))
    with pytest.raises(plan.PlanRefused, match="interaction: interactive"):
        plan.plan(definition, host(tmp_path), tmp_path / "archive", timeout=5)


def test_indirect_treatment_is_refused_before_preview(tmp_path):
    definition = library(tmp_path)
    config = json.loads(definition.read_bytes())
    config["arms"]["treatment"]["value"] = {"nested": ["$CHANGEABLE"]}
    definition.write_text(json.dumps(config))
    out = tmp_path / "archive"
    with pytest.raises(plan.PlanRefused, match="environment references") as error:
        plan.plan(definition, host(tmp_path), out, timeout=5)
    assert "CHANGEABLE" not in str(error.value) and not (out / "plan.json").exists()


def test_activation_must_match_the_selected_revision(tmp_path):
    revisions = {"control": "a" * 64, "treatment": "b" * 64}
    changed = dict(kind="skill", name="notes", text_sha256=revisions)
    slot = SimpleNamespace(task="a", arm="treatment", rep=1)
    trial = run._Trial(tmp_path, [], SimpleNamespace(changed=changed), slot, 5, None, None, {})
    trial.gate = run.Gate("x", lambda: 0, 5)
    for sha in (revisions["treatment"], revisions["control"], None):
        trial.problem = None
        activation = schema.ActivationBody(name="notes", category="public", sha256=sha)
        trial.observe(schema.Fact(k=1, turn=1, tap="skill.activation", body=activation))
        if sha == revisions["treatment"]:
            assert trial.problem is None
        else:
            assert trial.problem.code == "drift" and "activated skill" in trial.problem.detail
