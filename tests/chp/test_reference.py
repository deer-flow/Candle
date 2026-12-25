"""No script is handed to a running agent. All decisions here go through HTTP."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

from candle.chp import dialects, peer
from candle.chp import schema as s
from candle.chp.endpoint import Endpoint, Reply, Script
from candle.chp.session import Session
from candle.hosts.reference import agent
from candle.hosts.reference.__main__ import Reference, body, settings

HOST = (sys.executable, "-m", "candle.hosts.reference")


def job_for(manifest, **overrides):
    options = dict(task="sample", change=s.Setting(lever="tools.output_limit", path=("output_limit",), value=8), texts=(), taps=tuple(t.tap for t in manifest.taps))
    return s.Job(**(options | overrides))


def bind(session, endpoint, job):
    return dict(job=peer.plain(job), model=dict(base_url=endpoint.base_url, key=endpoint.key, dialect="openai.chat"), grant=peer.plain(session.grant))


def test_preview_loop_and_exact_journal_replay(tmp_path):
    skill = s.SkillText(name="notes", revision="v1")
    with Session(HOST, tmp_path / "stage", timeout=5) as stage:
        manifest = stage.call("hello")
        assert {t.tap for t in manifest.taps} == set(s.TAPS) - {"actor", "note", "loaded"}
        staged = stage.call("stage", dict(change=peer.plain(skill), grant=peer.plain(stage.grant)))
        material = tmp_path / "material"
        shutil.copytree(stage.home / staged.root, material)
    skill_text = (material / "SKILL.md").read_text()
    calls = (
        s.Intent(intent="file.list", args={"path": "inputs"}),
        s.Intent(intent="file.read", args={"path": "inputs/a"}),
        s.Intent(intent="file.write", args={"path": "deliver/out", "content": "real bytes"}),
        s.Intent(intent="deliver", args={"paths": ["deliver/out"]}),
    )
    job = job_for(manifest, script=((calls, ()), ((),)), settings={"config": {"at_messages": 5, "prompt": "Keep BLUE."}}, markers={"blue": "BLUE"}, skills=(skill,), material={"skill:notes": str(material)})
    with Session(HOST, tmp_path / "preview", timeout=5) as session, Endpoint(Script(()), tmp_path / "spy", tmp_path / "preview-bodies") as spy:
        assert session.call("hello") == manifest
        preview = session.call("preview", bind(session, spy, job))
        assert not spy.records and preview.summary
        assert [c.name for c in preview.calls[0][0]] == ["list", "read", "write", "present"]
        assert preview.assembly.skills == {"notes": hashlib.sha256(skill_text.encode()).hexdigest()}
    first = Reply(calls=tuple((c.name, c.args) for c in preview.calls[0][0]), status=429, times=1)
    script = Script(((first, Reply(text="Done")), (Reply(text="Again"),)), {"system:compaction": Reply(text="A brief summary")})
    facts = []
    with Session(HOST, tmp_path / "live", timeout=6, on_fact=facts.append) as session, Endpoint(script, tmp_path / "ledger", tmp_path / "bodies") as endpoint:
        assert session.call("hello") == manifest
        opened = session.call("open", bind(session, endpoint, job.model_copy(update={"script": ()})))
        runs = []
        for number, name in enumerate(("a", "b"), 1):
            (Path(session.grant.drop) / name).write_text("éBLUE and a long record")
            assert session.call("put", dict(turn=number, names=[name])) == s.Put(accepted=(name,))
            endpoint.open_turn(number)
            reply = session.call("turn", dict(turn=number, text="BLUE" if number == 1 else "Next"))
            assert reply.status == "completed" and not endpoint.player.unplayed()
            runs.append(reply.run)
        end = session.call("finish")
        assert session.close() is None
        assert (Path(opened.data["deliver"]) / "out").read_text() == "real bytes"
        assert end.runs == tuple(runs) and len(set(runs)) == 2 and end.quiescent
        assert end.facts == len(facts) and all(c.lost == 0 and c.opened == c.written for c in end.taps.values())
        assert end.facts_sha256 == hashlib.sha256(b"".join(peer.encode(peer.plain(f)) for f in facts)).hexdigest()
        native = tmp_path / "sealed"
        shutil.copytree(session.grant.native, native)
        journal = (native / "journal.jsonl").read_bytes()
        assert end.native == {"journal.jsonl": hashlib.sha256(journal).hexdigest()} and endpoint.key.encode() not in journal
    assert [f.src.line for f in facts] == list(range(1, len(journal.splitlines()) + 1))
    assert all(f.src.file == "journal.jsonl" and f.run == runs[f.turn - 1] for f in facts)
    replay = []
    with Session(HOST, tmp_path / "replay", timeout=5, on_fact=replay.append) as session:
        assert session.call("hello") == manifest
        translated = session.call("translate", {"native": str(native)})
        assert translated.facts_sha256 == end.facts_sha256 and replay == facts

    def tap(name):
        return [f.body for f in facts if f.tap == name]

    ledger = endpoint.records
    assert [entry["actor"] for entry in ledger] == ["main", "main", "main", "system:compaction", "main"]
    assert ledger[0]["claimed_call"] == ledger[1]["claimed_call"] and ledger[0]["body_sha256"] == ledger[1]["body_sha256"]
    assert [i.retry for i in tap("issue")] == ["pending", "recovered"]
    assert tap("assembly") == [preview.assembly] * 2
    assert tap("skill.activation")[0].sha256 == preview.assembly.skills["notes"]
    assert [r.attempt for r in tap("model.request")] == [1, 2, 1, 1, 1]
    assert len(tap("model.decision")) == 8
    assert sum(r.usage.total for r in tap("run.end")) == sum(row["served"]["usage"]["total_tokens"] for row in ledger if row.get("served"))
    assert tap("run.end")[1].by_actor["system"] == ledger[3]["served"]["usage"]["total_tokens"]
    assert tap("delivery")[0].presented == tap("delivery")[0].produced == ("deliver/out",)
    requests = [json.loads((tmp_path / "bodies" / row["body_sha256"]).read_bytes())["messages"] for row in ledger]
    assert requests[0][1]["content"] == skill_text
    assert [m["content"] for m in requests[2] if m["role"] == "tool"] == ["a", "éBLUE an", "written", '["delive']
    raw, shown = (tap(name)[3].results[0] for name in ("tool.raw", "tool.visible"))
    assert raw.chars > shown.chars == 8 and shown.edits[0].source_sha256 == raw.sha256
    assert tap("model.answer")[2].summary.markers == {"blue": 1}
    assert tap("model.answer")[2].summary.input_sha256 == ledger[3]["input_sha256"]
    (rewrite,) = tap("context.rewrite")
    assert rewrite.removed == tuple(dialects.digest(m.get("content") or "") for m in requests[3][1:])
    assert tap("context.pass")[0].removed == len(rewrite.removed) == 7 and rewrite.kept == 1
    assert tap("thread.final")[0].summary_sha256 == rewrite.inserted_sha256 == dialects.digest("A brief summary")
    assert [m["content"] for m in requests[-1][-2:]] == ["A brief summary", "Next"]


@pytest.mark.parametrize(("status", "attempts"), [(403, 1), (429, 2), (503, 2)])
def test_provider_failure_is_bounded(tmp_path, status, attempts):
    facts = []
    with Session(HOST, tmp_path, timeout=5, on_fact=facts.append) as session, Endpoint(Script(((Reply(status=status),),)), tmp_path / "wire", tmp_path / "bodies") as ep:
        session.call("open", bind(session, ep, job_for(session.call("hello"))))
        session.call("put", {"turn": 1, "names": []})
        ep.open_turn(1)
        assert session.call("turn", {"turn": 1, "text": "go"}).status == "failed"
        assert session.call("finish").taps["model.answer"].written == 0
        assert len(ep.records) == attempts and len({row["claimed_call"] for row in ep.records}) == 1
        (end,) = [f.body for f in facts if f.tap == "run.end"]
        assert end.status == "failed" and end.issue.http == status and end.calls == 0
        assert end.issue.retry == ("exhausted" if attempts == 2 else "none")


def test_cancel_interrupts_a_blocked_model_without_endpoint_release(tmp_path):
    with Session(HOST, tmp_path, timeout=5) as session, Endpoint(Script(((Reply(block=True),),)), tmp_path / "wire", tmp_path / "bodies") as ep:
        session.call("open", bind(session, ep, job_for(session.call("hello"))))
        session.call("put", {"turn": 1, "names": []})
        ep.open_turn(1)
        reply = session.call("turn", {"turn": 1, "text": "go"}, cancel=lambda: bool(ep.records))
        assert reply.status == "cancelled" and not session.timed_out
        assert session.call("finish").runs == (reply.run,)


def test_failed_tools_and_step_limit(tmp_path):
    script = Script(((Reply(calls=(("read", {"path": "inputs/../secret"}), ("write", {"path": "inputs/a", "content": "bad"}), ("present", {"paths": ["deliver/missing"]}))),),))
    facts = []
    with Session(HOST, tmp_path, timeout=5, on_fact=facts.append) as session, Endpoint(script, tmp_path / "wire", tmp_path / "bodies") as ep:
        job = job_for(session.call("hello"), steps=("decisions", 1))
        opened = session.call("open", bind(session, ep, job))
        session.call("put", {"turn": 1, "names": []})
        ep.open_turn(1)
        end = session.call("turn", {"turn": 1, "text": "go"})
        assert end.stop.kind == "limit" and len(ep.records) == 1
        assert not (Path(opened.data["inputs"]) / "a").exists()
        assert session.call("finish").taps["issue"].written == 3
        raw = [f.body for f in facts if f.tap == "tool.raw" and f.body.edge == "leave"]
        assert len(raw) == 3 and all(r.outcome == "raised" and r.exception == "ValueError" and not r.results for r in raw)
        assert [f.body.message.stamp.status for f in facts if f.tap == "conversation" and f.body.message.role == "tool"] == ["error"] * 3
        assert next(f.body.presented for f in facts if f.tap == "delivery") == ()


def test_unsupported_settings_paths_and_missing_usage(tmp_path):
    host = Reference()
    job = job_for(host.hello())
    with pytest.raises(peer.Refused, match="unsupported"):
        settings(job.model_copy(update={"steps": ("nodes", 5)}))
    with pytest.raises(peer.Refused, match="invalid"):
        settings(job.model_copy(update={"change": job.change.model_copy(update={"value": False})}))
    (tmp_path / "link").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="linked"):
        agent.local_path({"work": tmp_path}, "work/link/name")
    with pytest.raises(ValueError, match="loopback"):
        agent.address(s.Model(base_url="http://192.0.2.1", key="unused", dialect="openai.chat"))
    answer = body("model.answer", dict(call="c", latency_ms=0, response={"choices": [{"message": {"role": "assistant", "content": "OK"}}]}))
    assert answer.usage is None and answer.message.id is None
    end = body("run.end", dict(status="completed", usage=[None]))
    assert end.unmetered == 1 and end.usage.total is None
