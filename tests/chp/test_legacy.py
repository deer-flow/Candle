import json
from dataclasses import fields

import pytest
from trialkit import Kit

from candle.chp import archive, legacy
from candle.hosts.deerflow.translate import translate


@pytest.mark.parametrize("environment", [None, {"contract": 1, "provider": "old/1", "capabilities": ["b", "a"]}])
def test_diagnosis_preserves_old_records_without_a_grade(tmp_path, environment):
    metadata = b'{"schema_version":2,"task_id":"task","status":"completed","arm":"control","rep":1,"model_name":"old-alias"}\n'
    (tmp_path / "trial.json").write_bytes(metadata)
    (tmp_path / "runs.json").write_text('[{"run_id":"r","status":"success"}]')
    (tmp_path / "events.jsonl").write_text('{"run_id":"r","event_type":"llm.ai.response","metadata":{"caller":"lead_agent"},"content":{"type":"ai","content":"ok"}}\n')
    if environment:
        (tmp_path / "environment.json").write_text(json.dumps(environment))
    before = archive.members(tmp_path)
    diagnosis = legacy.read(tmp_path, translate)
    assert archive.members(tmp_path) == before == diagnosis.records
    assert diagnosis.provenance == "unplanned" and {f.name for f in fields(diagnosis)} == {"records", "facts", "provenance"}
    assert [f.tap for f in diagnosis.facts] == ["model.answer", "run.end"]
    assert all(f.body.usage is None for f in diagnosis.facts)
    with pytest.raises(archive.ArchiveError):
        archive.load_plan(tmp_path)


def test_stripped_protocol_trials_never_become_legacy(tmp_path):
    k = Kit(tmp_path)
    k.write()
    (tmp_path / "plan.json").unlink()
    with pytest.raises(archive.ArchiveError):
        archive.read_trial(tmp_path, k.slot)
    with pytest.raises(ValueError, match="requires its plan"):
        legacy.read(k.path, translate)
    old = tmp_path / "old"
    old.mkdir()
    (old / "trial.json").write_text('{"task_id":"x","arm":"control","rep":1,"status":"completed"}')
    (old / "seal.json").write_bytes((k.path / "seal.json").read_bytes())
    with pytest.raises(ValueError, match="historical seal"):
        legacy.read(old, translate)
    (old / "seal.json").unlink()
    (old / "runs.json").symlink_to(k.path / "trial.json")
    with pytest.raises(ValueError, match="linked"):
        legacy.read(old, translate)
