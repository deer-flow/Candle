import json
import shutil

import pytest
from test_plan import host, library
from test_relay import provider as provider

from candle.chp.__main__ import main
from candle.chp.plan import plan
from candle.chp.records import Seal, TrialRecord
from candle.chp.run import run
from candle.chp.seal import tree


@pytest.fixture(scope="module")
def frozen(tmp_path_factory):
    root = tmp_path_factory.mktemp("experiment")
    plan(library(root), host(root), root / "archive", timeout=3)
    return root


def checked(root, record):
    path = root / "trials/a" / record.slot.arm / "1"
    assert TrialRecord.model_validate_json((path / "trial.json").read_bytes()) == record
    manifest = Seal.model_validate_json((path / "seal.json").read_bytes())
    assert manifest.files == {k: v for k, v in tree(path).items() if k != "seal.json"}
    assert manifest.slot == record.slot and manifest.plan_sha256 == record.plan_sha256
    return path


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_turns_share_wire_clock_and_seal_every_member(frozen, tmp_path):
    shutil.copytree(frozen / "archive", tmp_path / "copy")
    out = tmp_path / "copy"
    records = run(out, host(frozen), timeout=3)
    assert len(records) == 2
    for record in records:
        path = checked(out, record)
        assert record.outcome == "completed" and record.exit_code == 0
        assert [turn.run for turn in record.turns] == ["r1", "r2"]
        assert record.turns[0].missing == ("deliver/missing",)
        assert (path / "snapshots/1/work/draft").read_text() == "one /inputs"
        assert (path / "snapshots/2/work/draft").read_text() == "two"
        assert (path / "files/work/draft").read_text() == "two"
        assert (path / "native/journal").read_text() == "finished"
        assert [f["frame"]["call"] for f in lines(path / "translate.jsonl") if f["way"] == "out"] == ["hello", "translate"]
        cuts = [json.loads((path / f"cuts/{n}.json").read_bytes())["files"] for n in ("1-before", "1-after", "2-before", "2-after")]
        assert cuts == [{}, record.turns[0].released, record.turns[0].released, record.turns[0].released | record.turns[1].released]
        frames = lines(path / "frames.jsonl")
        arrivals = [row["at_ms"] for row in frames if row["frame"].get("tap") == "assembly"]
        for turn, wire, at in zip(record.turns, lines(path / "wire.jsonl"), arrivals, strict=True):
            assert turn.started_ms <= at <= turn.ended_ms <= record.wall_ms
            assert turn.started_ms <= wire["at"] * 1000 <= turn.ended_ms and wire["turn"] == turn.number
            assert wire["outcome"] == "answered" and not turn.unplayed
    with pytest.raises(ValueError, match="already started"):
        run(out, host(frozen))


@pytest.mark.parametrize("mode", ["missing", "wrong"])
def test_gate_refuses_before_serving(frozen, tmp_path, mode):
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    for record in run(out, host(frozen, mode), timeout=3):
        path = checked(out, record)
        wire = lines(path / "wire.jsonl")
        assert record.refused and record.outcome == "fault"
        assert len(wire) == (1 if mode == "missing" else 2)
        assert wire[-1]["status"] == 403 and "served" not in wire[-1]
        assert record.turns[-1].status == "cancelled"
        assert any(frame["frame"].get("call") == "cancel" for frame in lines(path / "frames.jsonl"))


def test_deadline_cancels_and_drains_both_replies(frozen, tmp_path):
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    for record in run(out, host(frozen, "stall"), timeout=0.65):
        path = checked(out, record)
        assert record.outcome == "wall" and not record.killed
        assert record.turns[0].status == "cancelled" and len(record.turns) == 1
        frames = lines(path / "frames.jsonl")
        assert [r["frame"]["call"] for r in frames if r["way"] == "out"] == ["hello", "open", "put", "turn", "cancel", "finish"]
        assert sorted(r["frame"]["q"] for r in frames if "ok" in r["frame"]) == list(range(1, 7))


@pytest.mark.parametrize(("mode", "code"), [("outside", "isolation"), ("late", "protocol"), ("die", "infrastructure"), ("early", "upload"), ("tamper", "upload"), ("link", "isolation"), ("drift", "drift")])
def test_host_faults_are_sealed(frozen, tmp_path, mode, code):
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    for record in run(out, host(frozen, mode), timeout=3):
        path = checked(out, record)
        assert record.outcome == "fault" and record.problem.code == code
        assert not any(item.is_symlink() for item in path.rglob("*"))
        if mode == "late":
            assert lines(path / "frames.jsonl")[-1]["frame"]["tap"] == "assembly"


def test_staged_drift_never_launches(frozen, tmp_path):
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    (out / "staged/scripts/a.yaml").write_text("changed")
    for record in run(out, host(frozen), timeout=2):
        path = checked(out, record)
        assert record.problem.code == "drift" and not (path / "frames.jsonl").read_bytes()


def test_cli_and_translation_refusal(tmp_path):
    import shlex

    out = tmp_path / "archive"
    command = shlex.join(host(tmp_path, "unsupported"))
    assert main(["plan", str(library(tmp_path)), "--host", command, "--out", str(out)]) == 0
    assert main(["run", str(out), "--host", command]) == 0
    frames = lines(out / "trials/a/control/1/translate.jsonl")
    assert frames[-1]["frame"]["error"]["code"] == "unsupported"


@pytest.mark.parametrize(("order", "expired"), [("reply", False), ("deadline", True), ("late_read", True)])
def test_deadline_race_uses_read_order(tmp_path, order, expired):
    import io
    import os
    from types import SimpleNamespace

    from candle.chp.peer import encode
    from candle.chp.session import Session

    now = 0.0
    session = Session([], tmp_path, clock=lambda: now, timeout=1)
    session.manifest = SimpleNamespace(cancel="soft")
    session._state = "live"
    session._journal = io.BytesIO()
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as stdout, os.fdopen(writer, "wb", buffering=0) as peer, (tmp_path / "sent").open("wb") as stdin:
        session._proc = SimpleNamespace(stdin=stdin, stdout=stdout, stderr=None)

        class Selector:
            writing = False

            def register(self, stream, _events):
                self.writing = True

            def unregister(self, stream):
                self.writing = False

            def select(self, _timeout):
                nonlocal now
                if self.writing:
                    return [(SimpleNamespace(fileobj=stdin), 0)]
                now = 1.001 if order == "late_read" else 1.0
                if order == "deadline" and session._q == 1:
                    return []
                peer.write(encode({"q": 1, "ok": {"status": "completed", "run": "r"}}))
                if session._q == 2:
                    peer.write(encode({"q": 2, "ok": {}}))
                return [(SimpleNamespace(fileobj=stdout, fd=reader), 0)]

        session._sel = Selector()
        reply = session.call("turn", {"turn": 1, "text": "question"})
        assert reply.status == "completed" and session.timed_out is expired
        assert session._pending == {}
    calls = [row["call"] for row in lines(tmp_path / "sent")]
    assert calls == (["turn", "cancel"] if order == "deadline" else ["turn"])


def test_weaker_place_and_uncertain_release_halt(frozen, tmp_path, monkeypatch):
    import tempfile

    from candle.chp import place, progress

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    enter, release = place.Held.enter, place.Held.release

    def weaker(self, *args):
        enter(self, *args)
        self.attested = self.attested.model_copy(update={"identity": {}})

    def uncertain(self):
        return release(self).model_copy(update={"clean": None})

    monkeypatch.setattr(place.Held, "enter", weaker)
    monkeypatch.setattr(place.Held, "release", uncertain)
    (record,) = run(out, host(frozen), timeout=3)
    assert record.outcome == "fault" and record.problem.code == "drift"
    assert record.released.clean is None and record.place.identity == {}
    assert not (checked(out, record) / "frames.jsonl").read_bytes()
    assert progress.progress(out)["state"] == "cleanup"
    with pytest.raises(ValueError, match="cleanup"):
        run(out, host(frozen), resume=True)


def test_resume_reads_translation_release_after_lost_end_marker(frozen, tmp_path, monkeypatch):
    import tempfile

    from candle.chp import place, progress

    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    clear, append = place._clear, progress.Journal.append
    seen = []

    def uncertain_translation(generation, home, kind):
        result = clear(generation, home, kind)
        assert result == (True, ())
        seen.append(generation)
        if len(seen) == 2:
            raise OSError("lost cleanup observation")
        return result

    def interrupted_end(journal, stream, event, slot=None, *, reason=None):
        if event == "ended":
            assert reason == "cleanup"
            raise OSError("interrupted before end marker")
        append(journal, stream, event, slot, reason=reason)

    with monkeypatch.context() as patch:
        patch.setattr(place, "_clear", uncertain_translation)
        patch.setattr(progress.Journal, "append", interrupted_end)
        with pytest.raises(OSError, match="before end marker"):
            run(out, host(frozen))
    first = out / "trials/a/control/1"
    assert [row["clean"] for row in lines(first / place.LEDGER) if row["state"] == "released"] == [True, None]
    assert json.loads((first / "trial.json").read_bytes())["released"]["clean"] is True
    saved = (first / "seal.json").read_bytes()
    with pytest.raises(ValueError, match="cleanup"):
        run(out, host(frozen), resume=True)
    assert progress.progress(out)["never_started_orders"] == [1]
    assert (first / "seal.json").read_bytes() == saved


@pytest.mark.parametrize("missing", [False, True])
def test_schedule_checks_translation_ledger_even_if_session_returned_clean(frozen, tmp_path, monkeypatch, missing):
    from candle.chp import place, progress

    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    append = place._append
    releases = []

    def lose_release(ledger, entry):
        if entry["state"] == "released":
            releases.append(entry)
            if len(releases) == 2:
                if missing:
                    return
                entry = {**entry, "clean": None}
        append(ledger, entry)

    monkeypatch.setattr(place, "_append", lose_release)
    records = run(out, host(frozen))
    assert [r.slot.order for r in records] == [0]
    assert records[0].outcome == "fault" and records[0].problem.code == "isolation"
    assert progress.progress(out)["state"] == "cleanup"


def test_schedule_checks_final_ledger_after_sealing(frozen, tmp_path, monkeypatch):
    from candle.chp import place, progress, seal

    out = shutil.copytree(frozen / "archive", tmp_path / "copy")
    close = seal.seal

    def lost_translation(directory, record, values):
        ledger = directory / place.LEDGER
        entries = ledger.read_bytes().splitlines(keepends=True)
        assert len(entries) == 4
        ledger.write_bytes(b"".join(entries[:2]))
        return close(directory, record, values)

    monkeypatch.setattr(seal, "seal", lost_translation)
    with pytest.raises(ValueError, match="cleanup unverified after sealing"):
        run(out, host(frozen))
    assert progress.progress(out)["state"] == "cleanup"
    assert progress.progress(out)["never_started_orders"] == [1]


def test_live_consent_required_each_time_and_private_url_is_bound(tmp_path, monkeypatch):
    from trialkit import Kit

    from candle.chp.dialects import digest
    from candle.chp.records import Upstream
    from candle.chp.run import _launch

    k = Kit(tmp_path)
    url = "http://127.0.0.1:10000/v1"
    model = Upstream(url="sha256:" + digest(url), model="remote", dialect="openai.chat", key="TEST_MODEL_KEY")
    k.plan = k.plan.model_copy(update={"source": "live", "experiment": k.plan.experiment.model_copy(update={"model": model})})
    from candle.chp.seal import write

    write(tmp_path / "plan.json", k.plan)
    for resume in (False, True):
        with pytest.raises(ValueError, match="--live"):
            run(tmp_path, [], resume=resume)
    assert not (tmp_path / "progress.jsonl").exists()
    with pytest.raises(ValueError, match="differs"):
        _launch(k.plan, True, url + "/other")
    monkeypatch.setenv("CHP_UPSTREAM_URL", url)
    monkeypatch.setenv("TEST_MODEL_KEY", "test-credential-123")
    upstream, values = _launch(k.plan, True, None)
    assert upstream.url == url and values == {"TEST_MODEL_KEY": "test-credential-123"}
    assert url not in (tmp_path / "plan.json").read_text()


def test_run_live_loopback_labels_usage_and_hides_provider(tmp_path, provider, monkeypatch):
    import shlex

    from test_relay import KEY, response

    from candle.chp import grade, report

    path = library(tmp_path)
    model = provider.upstream()
    path.write_text(json.dumps({**json.loads(path.read_text()), "model": model.model_dump()}))
    root = tmp_path / "live"
    command = shlex.join(host(tmp_path))
    assert main(["plan", str(path), "--host", command, "--out", str(root)]) == 0
    assert not provider.calls
    monkeypatch.setenv("CHP_UPSTREAM_URL", provider.url)
    args = ["run", str(root), "--host", command]
    assert main(args) == 1 and not (root / "progress.jsonl").exists()
    for _ in range(4):
        provider.reply(response())
    assert main([*args, "--live"]) == 0
    assert main([*args, "--resume"]) == 1 and len(provider.calls) == 4
    assert all(headers["authorization"] == "Bearer " + KEY and json.loads(data)["model"] == model.model for _, headers, data in provider.calls)
    assert not (root / "staged/scripts").exists()
    assert all(row["source"] == "live" and row["seal_sha256"] for row in grade.grade(root))
    summary = report.report(root)
    assert summary["operations"]["live"]["observed_tokens"] == 4 * 23
    assert summary["resources"]["preview_enforced"] == () and summary["resources"]["kind"] == "process"
    assert "scripted" not in summary["operations"] and report.verify(root)["source"] == "live"
    provider.root = root
    provider.private()
