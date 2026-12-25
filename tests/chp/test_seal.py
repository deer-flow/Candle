import hashlib
import os

import pytest

from candle.chp.records import Seal, Slot, TrialRecord
from candle.chp.seal import seal, tree


def test_byte_hashes_and_redaction_before_seal(tmp_path):
    value = 'quoted"canary'
    (tmp_path / "host.log").write_text(value)
    (tmp_path / "data").write_bytes(b"\x00" + value.encode())
    record = TrialRecord(slot=Slot(task="a", arm="control", rep=1, order=0), execution_id="id", plan_sha256="0" * 64, phase="exit", outcome="completed", thread=value, wall_ms=2, started_utc="a")
    updated = seal(tmp_path, record, {"TOKEN": value})
    assert updated.redacted == ("data", "host.log", "trial.json") and updated.thread == "$TOKEN"
    assert (tmp_path / "data").read_bytes() == b"\x00$TOKEN"
    manifest = Seal.model_validate_json((tmp_path / "seal.json").read_bytes())
    assert manifest.files == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir() if p.name != "seal.json"}
    assert manifest.slot == record.slot
    with pytest.raises(FileExistsError):
        seal(tmp_path, record)


@pytest.mark.parametrize("kind", ["file", "dir", "fifo", "hard"])
def test_unsafe_members(tmp_path, kind):
    src = tmp_path / "src"
    src.mkdir()
    secret = tmp_path / "secret"
    secret.write_bytes(b"never copy")
    path = src / "link"
    if kind == "fifo":
        os.mkfifo(path)
    elif kind == "hard":
        path.hardlink_to(secret)
    else:
        path.symlink_to(secret if kind == "file" else tmp_path)
    with pytest.raises((ValueError, OSError)):
        tree(src, tmp_path / "dest")
    assert not (tmp_path / "dest/link").exists()
