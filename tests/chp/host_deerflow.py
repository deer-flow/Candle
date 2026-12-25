"""Manual real-Gateway exercise. Run this file with --root CHECKOUT."""

import argparse
import json
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from candle.chp import define, run, seal
from candle.chp.dialects import canonical, read
from candle.chp.endpoint import Endpoint, Reply, Script
from candle.chp.measure import extract_metrics
from candle.chp.peer import plain
from candle.chp.schema import Job, Model, Problem, SkillText
from candle.chp.session import Session
from candle.core.bundle import TrialBundle
from candle.core.metrics import extract_metrics as original_metrics
from candle.hosts.deerflow.translate import translate

LIBRARY = Path(define.__file__).parent / "library"


def checked(session, call, **kwargs):
    result = session.call(call, kwargs)
    if isinstance(result, Problem):
        raise RuntimeError(f"{call}: {result}\n{(session.directory / 'host.log').read_text()[-6000:]}")
    print(call, result.host if call == "hello" else result.assembly.fingerprint if call == "preview" else result.facts if call == "finish" else result, flush=True)
    return result


def bind(session, job, endpoint):
    model = Model(base_url=endpoint.base_url, key=endpoint.key, dialect="openai.chat")
    return dict(job=plain(job), grant=plain(session.grant), model=plain(model))


def demo(host, directory, task_id, experiment):
    task_root = LIBRARY / "tasks" / task_id
    task = define.load_task(task_root / "task.yaml")
    script = define.load_script(LIBRARY / "scripts" / f"{task_id}.yaml")
    exp = define.load_experiment(LIBRARY / "experiments" / f"{experiment}.yaml")
    with Session(host, directory / "preview", timeout=60) as session, Endpoint(Script(()), directory / "preview/wire.jsonl", directory / "preview/bodies") as endpoint:
        manifest = checked(session, "hello")
        change = define.change(exp, "treatment", manifest)
        job = Job(
            task=task.id,
            change=change,
            settings=define.settings(exp.conditions + task.conditions, manifest, change),
            texts=tuple(define.substitute(turn.text, manifest.roots) for turn in task.turns),
            markers=task.markers,
            taps=tuple(t.tap for t in manifest.taps),
            script=script.intents(manifest.roots),
        )
        preview = checked(session, "preview", **bind(session, job, endpoint))
        assert not endpoint.records
        assert session.close() is None, session.problem
    facts = []
    gate = run.Gate(preview.assembly.fingerprint, time.monotonic, time.monotonic() + 60)

    def receive(fact):
        gate.observe(fact)
        facts.append(fact)
        print(canonical(plain(fact)))

    with Session(host, directory, timeout=60, on_fact=receive) as session, Endpoint(script.lower(manifest.roots, preview.calls), directory / "wire.jsonl", directory / "bodies", admit=gate.admit) as endpoint:
        assert checked(session, "hello") == manifest
        opened = checked(session, "open", **bind(session, job, endpoint))
        for number, turn in enumerate(task.turns, 1):
            for name in turn.files:
                shutil.copyfile(task_root / "files" / name, Path(session.grant.drop) / name)
            assert checked(session, "put", turn=number, names=list(turn.files)).accepted == turn.files
            endpoint.open_turn(number)
            gate.begin(number)
            end = checked(session, "turn", turn=number, text=job.texts[number - 1])
            gate.end(True)
            assert not gate.refused and end.status == "completed", (gate.refused, (session.directory / "host.log").read_text()[-4200:])
            assert endpoint.player.unplayed() == 0
        finished = checked(session, "finish")
        assert session.close() is None, session.problem
        assert not endpoint.player.faults and all(r["claimed_call"] and r["actor_basis"] == "stamped" for r in endpoint.records)
        assert all(not t.lost for t in finished.taps.values())
        assert tuple(facts) == translate(Path(session.grant.native))
        assert finished.facts == len(facts)
        for fact, record in zip((f for f in facts if f.tap == "model.request"), endpoint.records, strict=True):
            wire = read(record["path"], (directory / "bodies" / record["body_sha256"]).read_bytes())
            assert fact.body.call == record["claimed_call"] and fact.actor == record["actor"]
            assert list(fact.body.tools) == wire.tool_names
            assert [(m.role, m.sha256) for m in fact.body.messages] == [(m.role, m.sha256) for m in wire.messages]
        assert extract_metrics(facts).total_tokens == sum(r["served"]["usage"]["total_tokens"] for r in endpoint.records if r.get("served"))
        if task_id == "deliver-csv-summary":
            assert (Path(opened.data["deliver"]) / "summary.json").is_file()
            assert next(f.body.presented for f in facts if f.tap == "delivery") == ("deliver/summary.json",)
        if task_id == "compaction-single":
            assert [f.turn for f in facts if f.tap == "context.rewrite"] == [3]
            assert [r["actor"] for r in endpoint.records] == ["main", "main", "system:compaction", "main"]
        print(task_id, len(facts), "facts", len(endpoint.records), "requests", dict(Counter(f.tap for f in facts)))


def parity(base):
    count = 0
    for experiment in ("smoke", "compaction-observation", "system-prompt-stability"):
        grade = base / experiment / "grades.jsonl"
        for line in grade.read_text().splitlines():
            old = json.loads(line)
            directory = grade.parent / "trials" / old["task_id"] / old["arm"] / str(old["rep"])
            bundle = TrialBundle(directory)
            metrics = extract_metrics(translate(directory), wall_ms=round(bundle.record.wall_seconds * 1000))
            assert metrics.model_dump() == original_metrics(bundle).model_dump() == old["metrics"], (directory, metrics, old["metrics"])
            count += 1
    assert count == 10
    print(count, "archived trials matched")


def exercise_skill(host, directory):
    skill = SkillText(name="data-analysis", revision="HEAD")
    material = directory / "skill"
    with Session(host, directory / "stage", timeout=30) as session:
        manifest = checked(session, "hello")
        staged = checked(session, "stage", change=plain(skill), grant=plain(session.grant))
        assert session.close() is None, session.problem
        files = seal.tree(session.home / staged.root, material)

    facts = []
    script = Script(((Reply(text="ok", status=429, times=1),), (Reply(block=True),)))
    with Session(host, directory / "live", timeout=60, on_fact=facts.append) as session, Endpoint(script, directory / "wire.jsonl", directory / "bodies") as endpoint:
        assert checked(session, "hello") == manifest
        seal.tree(material, session.home / "material", readonly=True)
        job = Job(
            task="activate",
            change=skill,
            texts=("/data-analysis Please acknowledge.", "Read second.csv."),
            taps=tuple(t.tap for t in manifest.taps),
            material={"skill:data-analysis": str(session.home / "material")},
        )
        opened = checked(session, "open", **bind(session, job, endpoint))
        checked(session, "put", turn=1, names=[])
        endpoint.open_turn(1)
        assert checked(session, "turn", turn=1, text=job.texts[0]).status == "completed"
        first, retry = endpoint.records
        assert [first["status"], retry["status"]] == [429, 200]
        assert first["claimed_call"] and first["claimed_call"] == retry["claimed_call"]
        upload = Path(opened.data["inputs"]) / "second.csv"
        assert not upload.exists()
        data = b"a,b\n1,2\n"
        (Path(session.grant.drop) / upload.name).write_bytes(data)
        checked(session, "put", turn=2, names=[upload.name])
        assert upload.read_bytes() == data
        endpoint.open_turn(2)
        end = session.call("turn", dict(turn=2, text=job.texts[1]), cancel=lambda: len(endpoint.records) > 2, release=endpoint.release)
        assert not isinstance(end, Problem) and end.status == "cancelled", end
        finished = checked(session, "finish")
        assert finished.quiescent and session.close() is None, session.problem
        assert next(f.body.sha256 for f in facts if f.tap == "skill.activation") == files["SKILL.md"]
        assert any(f.tap == "issue" and f.body.http == 429 and f.body.retry == "recovered" for f in facts)
        assert tuple(facts) == translate(Path(session.grant.native))
        print("skill activated, 429 retried with same stamp, turn 2 uploaded and cancelled")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--exercise-skill", action="store_true")
    args = parser.parse_args()
    if args.base:
        parity(args.base)
    with tempfile.TemporaryDirectory() as temp:
        host = [sys.executable, "-m", "candle.hosts.deerflow", "--root", str(args.root.resolve())]
        for task, experiment in (("deliver-csv-summary", "smoke"), ("compaction-single", "compaction-observation")):
            demo(host, Path(temp) / task, task, experiment)
        if args.exercise_skill:
            exercise_skill(host, Path(temp) / "skill")
