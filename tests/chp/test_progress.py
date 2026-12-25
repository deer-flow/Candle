import json
import os
import shlex
import signal
import subprocess
import sys
import time
from contextlib import contextmanager

import pytest
from test_plan import FAKE, host, library
from trialkit import Kit

from candle.chp import archive, grade, progress
from candle.chp.__main__ import main
from candle.chp.plan import plan


def test_progress_is_durable_and_never_grades(tmp_path, monkeypatch, capsys):
    k = Kit(tmp_path)
    k.write()
    calls = []
    sync = os.fsync

    def fsync(fd):
        calls.append(os.fstat(fd).st_size)
        sync(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    journal = tmp_path / "progress.jsonl"
    state = progress.Journal(k.plan)
    with journal.open("xb", buffering=0) as stream:
        state.append(stream, "started", k.slot)
        state.append(stream, "recorded", k.slot)
        state.append(stream, "ended", reason="interrupted")
    assert len(calls) == 3 and 0 < calls[0] < calls[1] < calls[2] == journal.stat().st_size
    assert main(["progress", str(tmp_path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "interrupted" and result["recorded"] == 1 and result["never_started_orders"] == [1]
    before = grade.grade(tmp_path)
    journal.write_bytes(b"not JSON\n")
    assert grade.grade(tmp_path) == before
    with pytest.raises(ValueError):
        progress.progress(tmp_path)


def test_recover_sealed_before_recorded_and_torn_tail(tmp_path):
    k = Kit(tmp_path)
    k.write()
    path = tmp_path / "progress.jsonl"
    with path.open("xb", buffering=0) as stream:
        progress.Journal(k.plan).append(stream, "started", k.slot)
        stream.write(b'{"event":"rec')
    assert progress.progress(tmp_path)["recorded"] == 1
    with progress.writer(tmp_path, k.plan, True) as (state, _):
        assert state.started == state.recorded == {0}
    assert [json.loads(line)["event"] for line in path.read_bytes().splitlines()] == ["started", "recorded"]
    path.write_bytes(b"")
    with pytest.raises(ValueError, match="without a start"), progress.writer(tmp_path, k.plan, True):
        pytest.fail("ambiguous slot admitted")


@pytest.mark.parametrize("kind", ["symlink", "fifo", "foreign"])
def test_unsafe_progress_cannot_authorize_a_retry(tmp_path, kind):
    k = Kit(tmp_path)
    k.write()
    path = tmp_path / "progress.jsonl"
    if kind == "symlink":
        path.symlink_to(tmp_path / "plan.json")
    elif kind == "fifo":
        os.mkfifo(path)
    else:
        path.write_bytes(b'{"plan_sha256":"another"}\n')
    with pytest.raises((ValueError, OSError)):
        progress.progress(tmp_path)
    with pytest.raises((ValueError, OSError)), progress.writer(tmp_path, k.plan, True):
        pytest.fail("unsafe journal admitted")


def wait_for(proc, path, text):
    until = time.monotonic() + 10
    while time.monotonic() < until:
        if path.exists() and text in path.read_bytes():
            return
        if proc.poll() is not None:
            pytest.fail(f"runner stopped early, exit {proc.returncode}")
        time.sleep(0.01)
    pytest.fail(f"did not observe {text!r}")


@contextmanager
def blocked(root, *, twice=False, crash=False):
    source = library(root, reps=2 if crash else 1)
    # Make the first slot finish before crashing in the second.
    fake = FAKE.replace('if mode=="stall":', 'if mode=="stall" and self.assembly.settings["x"] is False:') if crash else FAKE
    fake = fake.replace("assert self.cancelled.wait(4)", "print(os.getpid(), file=sys.stderr, flush=True)\n            assert self.cancelled.wait(8)")
    if twice:
        fake = fake.replace("self.cancelled.set()", "time.sleep(4)")
    (root / "fake.py").write_text(fake)
    out = root / "archive"
    plan(source, host(root), out, timeout=4)
    assert progress.progress(out)["state"] == "planned"
    trial = out / "trials/a" / ("treatment" if crash else "control") / "1"
    cmd = [sys.executable, "-m", "candle.chp", "run", str(out), "--host", shlex.join(host(root, "stall"))]
    proc = subprocess.Popen(cmd, start_new_session=True)
    pid = None
    try:
        wait_for(proc, trial / "host.log", b"\n")
        pid = int((trial / "host.log").read_bytes().splitlines()[0])
        assert pid != proc.pid and os.getpgid(pid) == pid
        state = progress.progress(out)
        assert state["state"] == "running" and state["active"]["order"] == int(crash)
        yield proc, out, trial, pid
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
        if pid is not None:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


@pytest.mark.parametrize("twice", [False, True])
def test_sigint_group_preserves_trial_and_second_kills(tmp_path, twice):
    with blocked(tmp_path, twice=twice) as (proc, root, trial, pid):
        os.killpg(proc.pid, signal.SIGINT)
        wait_for(proc, trial / "frames.jsonl", b'"call":"cancel"')
        if twice:
            os.killpg(proc.pid, signal.SIGINT)
            # An ignored cancel would also be killed after the full second of grace.
            until = time.monotonic() + 0.75
            while time.monotonic() < until:
                try:
                    os.killpg(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.01)
            else:
                pytest.fail("second interrupt did not end the host before grace expired")
        assert proc.wait(timeout=6) == 130
        with pytest.raises(ProcessLookupError):
            os.killpg(pid, 0)
        info = progress.progress(root)
        assert info["state"] == "interrupted" and info["started"] == info["recorded"] == info["never_started"] == 1
        t = archive.read_trial(root, archive.load_plan(root).schedule[0])
        assert t.record.released.clean and t.record.released.generation == t.record.place.generation
        assert t.record.outcome == "fault" and t.record.problem.detail == "interrupted"
        if twice:
            assert t.record.killed and t.record.exit_code == -signal.SIGKILL
        else:
            assert t.record.turns[0].status == "cancelled" and t.live.finish.quiescent
            assert not t.record.killed and t.data["native/journal"] == b"finished"
            assert [a.frame["call"] for a in t.frames if a.way == "out"][-2:] == ["cancel", "finish"]


def test_sigkill_and_resume_never_repeat_a_started_slot(tmp_path):
    with blocked(tmp_path, crash=True) as (proc, root, trial, pid):
        proc.kill()
        assert proc.wait(timeout=4) == -signal.SIGKILL
        info = progress.progress(root)
        assert info["state"] == "incomplete"
        assert (info["planned"], info["started"], info["recorded"], info["never_started"]) == (4, 2, 1, 2)
        assert info["pending_orders"] == [1] and info["never_started_orders"] == [2, 3]
        frames = (trial / "frames.jsonl").read_bytes()
        args = ["run", str(root), "--host", shlex.join(host(tmp_path)), "--resume"]
        assert main(args) == 0
        with pytest.raises(ProcessLookupError):
            os.killpg(pid, 0)
        assert main(args) == 0
        assert not (trial / "seal.json").exists() and (trial / "frames.jsonl").read_bytes() == frames
        events = [json.loads(line) for line in (root / "progress.jsonl").read_bytes().splitlines()]
        assert [e["slot"]["order"] for e in events if e["event"] == "started"] == [0, 1, 2, 3]
        info = progress.progress(root)
        assert (info["recorded"], info["started_without_record"], info["never_started"]) == (3, 1, 0)


def test_seal_failure_leaves_started_and_unstarted_apart(tmp_path, monkeypatch):
    from candle.chp import run, seal

    root = tmp_path / "archive"
    plan(library(tmp_path), host(tmp_path), root)
    started = []

    def cannot_record(directory, record, values):
        started.append(record.slot.order)
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(seal, "seal", cannot_record)
        with pytest.raises(OSError, match="disk full"):
            run.run(root, host(tmp_path))
    info = progress.progress(root)
    assert info["state"] == "error" and info["pending_orders"] == started == [0]
    assert info["recorded"] == 0 and info["never_started_orders"] == [1]
    assert [r.slot.order for r in run.run(root, host(tmp_path), resume=True)] == [1]


def test_resume_checks_unsealed_sessions_even_with_a_living_owner(tmp_path):
    from candle.chp import place, run
    from candle.chp.records import Place

    root = tmp_path / "archive"
    frozen = plan(library(tmp_path), host(tmp_path), root)
    first = frozen.schedule[0]
    with progress.writer(root, frozen, False) as (state, stream):
        state.append(stream, "started", first)
    directory = archive.trial_dir(root, first)
    directory.mkdir(parents=True)
    home = tmp_path / "chp-lost/home"
    home.mkdir(parents=True)
    held = place.Held(Place(), directory, home, ())
    with pytest.raises(ValueError, match="cleanup"):
        run.run(root, host(tmp_path), resume=True)
    assert progress.progress(root)["never_started_orders"] == [1]
    assert held.release().clean
    assert [r.slot.order for r in run.run(root, host(tmp_path), resume=True)] == [1]
