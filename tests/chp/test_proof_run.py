"""Check the runner against the task, the peer and the session's own clock."""

import hashlib
import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_place import BELT, seatbelt
from test_place import _nested as _nested
from test_plan import host, library
from test_run import checked, lines
from test_run import frozen as frozen
from test_session import HELLO
from trialkit import Kit

from candle.chp import place, plan, progress, run, schema
from candle.chp.records import Place
from candle.chp.session import Session


def test_each_message_waits_for_its_own_files(tmp_path):
    definition = library(tmp_path)
    task_file = tmp_path / "tasks/a/task.yaml"
    task_file.write_text(task_file.read_text().replace("text: two", "text: withheld second question"))
    hidden = tmp_path / "tasks/a/hidden"
    hidden.mkdir()
    (hidden / "answer").write_text("private-grader-value")
    # Have the recipient inventory its entire grant, including the drop directory.
    fake = tmp_path / "fake.py"
    fake.write_text(
        fake.read_text().replace(
            "fake=Fake()",
            """
class Recipient(Fake):
    def observe(self, when):
        files = {str(p): p.read_text() for p in Path(".").rglob("*") if p.is_file()}
        print(json.dumps([when, files]))
    def open(self, job, model, grant):
        self.observe("open")
        return super().open(job, model, grant)
    def put(self, turn, names):
        self.observe(f"put{turn}")
        return super().put(turn, names)
    def turn(self, number, text, ms):
        self.observe(f"turn{number}")
        return super().turn(number, text, ms)
fake=Recipient()""",
        )
    )
    out = tmp_path / "archive"
    frozen_plan = plan.plan(definition, host(tmp_path), out, timeout=5)
    task = frozen_plan.tasks["a"]
    expected = [{f"inputs/{name}": (tmp_path / "tasks/a/files" / name).read_text() for name in turn.files} for turn in task.turns]
    first, second = expected
    hashes = [{name: hashlib.sha256(text.encode()).hexdigest() for name, text in group.items()} for group in expected]
    records = run.run(out, host(tmp_path), timeout=4)
    assert len(records) == 2
    for record in records:
        assert record.outcome == "completed"
        path = checked(out, record)
        frames = [line["frame"] for line in lines(path / "frames.jsonl")]
        calls = [f for f in frames if "call" in f]
        assert [f["call"] for f in calls] == ["hello", "open", "put", "turn", "put", "turn", "finish"]
        assert task.turns[1].text not in json.dumps(calls[:4])
        assert "later" not in json.dumps([f["args"].get("job", f["args"]) for f in calls[:4]])
        assert "private-grader-value" not in json.dumps(calls)
        assert lines(path / "host.log") == [
            ["open", {}],
            ["put1", {"in/now": "A"}],
            ["turn1", first],
            ["put2", first | {"in/later": "B", "work/draft": "one /inputs"}],
            ["turn2", first | second | {"work/draft": "one /inputs"}],
        ]
        visible = {}
        for n, (turn, receipt, released) in enumerate(zip(task.turns, record.turns, hashes, strict=True), 1):
            put, message = calls[2 * n : 2 * n + 2]
            assert put["args"] == {"turn": n, "names": list(turn.files)}
            accepted = next(f for f in frames if f.get("q") == put["q"] and "ok" in f)
            assert accepted["ok"] == {"accepted": list(turn.files), "skipped": []} and frames.index(accepted) < frames.index(message)
            assert message["args"] == {"turn": n, "text": turn.text.format(**frozen_plan.manifest.roots)}
            assert (receipt.number, receipt.run, receipt.released) == (n, f"r{n}", released)
            assert json.loads((path / f"cuts/{n}-before.json").read_bytes())["files"] == visible
            visible.update(released)
            assert json.loads((path / f"cuts/{n}-after.json").read_bytes())["files"] == visible


def test_calls_spend_one_trial_budget(frozen, tmp_path, monkeypatch):
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    # Charge setup and both uploads even on a fast machine. Keep real time advancing for IO.
    original = Session.call
    offset = 0

    def elapsed():
        clock = real_elapsed()
        start = offset
        return lambda: clock() + offset - start

    def call(session, name, *args, **kwargs):
        nonlocal offset
        if name in ("hello", "put"):
            offset += 0.25
        return original(session, name, *args, **kwargs)

    real_elapsed = run.elapsed
    monkeypatch.setattr(run, "elapsed", elapsed)
    monkeypatch.setattr(Session, "call", call)
    start = datetime.now(UTC)
    records = run.run(out, host(frozen), timeout=4)
    assert len(records) == 2
    for record in records:
        assert record.outcome == "completed"
        label = datetime.fromisoformat(record.started_utc)
        assert label.utcoffset().total_seconds() == 0 and start <= label <= datetime.now(UTC)
        sent = [r for r in lines(checked(out, record) / "frames.jsonl") if r["way"] == "out" and r["frame"]["call"] != "finish"]
        assert [r["frame"]["call"] for r in sent] == ["hello", "open", "put", "turn", "put", "turn"]
        for r in sent:
            assert 3999 <= r["at_ms"] + r["frame"]["ms"] <= 4000
        assert sent[3]["at_ms"] >= 500 and sent[5]["at_ms"] >= sent[3]["at_ms"] + 250


def test_cancelled_run_matches_terminal_and_reply(frozen, tmp_path):
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    records = run.run(out, host(frozen, "stall"), timeout=1.2)
    assert len(records) == 2
    for record in records:
        assert record.outcome == "wall" and not record.killed
        (turn,) = record.turns
        frames = [line["frame"] for line in lines(checked(out, record) / "frames.jsonl")]
        (terminal,) = [f for f in frames if f.get("tap") == "run.end"]
        (q,) = [f["q"] for f in frames if f.get("call") == "turn"]
        (reply,) = [f["ok"] for f in frames if f.get("q") == q and "ok" in f]
        assert (turn.number, turn.run, turn.status) == (1, "r1", "cancelled")
        assert (terminal["turn"], terminal["run"], terminal["body"]["status"]) == (turn.number, turn.run, turn.status)
        assert (reply["run"], reply["status"]) == (turn.run, turn.status)


def test_archive_excludes_a_second_writer(tmp_path):
    k = Kit(tmp_path)
    k.write()
    with progress.locked(tmp_path) as plan_a:
        with pytest.raises(BlockingIOError), progress.locked(tmp_path):
            pytest.fail("second writer acquired the archive")
    with progress.locked(tmp_path) as plan_b:
        assert plan_a.execution_id == plan_b.execution_id == k.plan.execution_id


def test_changed_input_stops_before_launch(frozen, tmp_path):
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    (out / "staged/tasks/a/files/later").write_bytes(b"unexpected")
    records = run.run(out, host(frozen), timeout=4)
    assert len(records) == 2
    for record in records:
        assert record.problem.code == "drift" and "staged" in record.problem.detail
        assert not (checked(out, record) / "frames.jsonl").read_bytes()


def test_unpinned_host_gets_no_job(frozen, tmp_path):
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    records = run.run(out, host(frozen, "drift"), timeout=4)
    assert len(records) == 2
    for record in records:
        assert record.outcome == "fault" and record.problem.code == "drift" and record.phase == "hello"
        calls = [r["frame"]["call"] for r in lines(checked(out, record) / "frames.jsonl") if r["way"] == "out"]
        assert calls == ["hello"]


def test_private_stores_and_native_output(tmp_path):
    keys = ["HOME", "TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"]
    code = HELLO.replace("print(os.environ", f"import json; os.write(1, json.dumps([os.environ[k] for k in {keys}]).encode()+b'\\n'); print(os.environ")
    previous = set()
    for n in range(2):
        root = tmp_path / str(n)
        with Session([sys.executable, "-c", code], root, timeout=4) as session:
            assert isinstance(session.call("hello"), schema.Manifest)
            assert session.close() is None
            paths = [Path(p) for p in json.loads((root / "host.log").read_text().splitlines()[0])]
            assert paths[0] == session.home and paths[1].is_dir()
            assert len(set(paths)) == len(keys) and previous.isdisjoint(paths)
            assert all(p.resolve().is_relative_to(session.home) for p in paths)
            assert [r["way"] for r in lines(root / "frames.jsonl")] == ["out", "in"]
            previous.update(paths)
        assert not session.home.exists()


@pytest.mark.parametrize("profile", [Place(), pytest.param(BELT, marks=seatbelt)], ids=["process", "seatbelt"])
def test_each_generation_is_owned_before_creation(tmp_path, monkeypatch, profile):
    ledger = tmp_path / place.LEDGER
    synced = []
    fsync = os.fsync

    def sync(fd):
        fsync(fd)
        if ledger.exists() and os.path.samestat(os.fstat(fd), ledger.stat()):
            row = lines(ledger)[-1]
            if row["state"] == "owned":
                marker = Path(row["home"]).parent / place.MARK
                synced.append((row, marker.exists()))

    monkeypatch.setattr(os, "fsync", sync)
    generations = set()
    for n in range(2):
        with Session([sys.executable, "-c", HELLO], tmp_path / str(n), owners=tmp_path, timeout=4, place=profile) as session:
            assert isinstance(session.call("hello"), schema.Manifest)
            generation = session.attested.generation
            assert generation not in generations
            generations.add(generation)
            assert len(synced) == n + 1
            assert synced[n] == (dict(state="owned", generation=generation, owner=os.getpid(), kind=profile.kind, home=str(session.home)), False)
            assert (session.home.parent / place.MARK).read_text() == generation
        assert session.released.clean and session.released.generation == generation
    assert [row["state"] for row in lines(ledger)] == ["owned", "released", "owned", "released"]
