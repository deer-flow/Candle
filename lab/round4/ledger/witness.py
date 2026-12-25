"""Independent observations that distinguish some edits the nominated tests miss."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from probe import HERE, ROOT, cases


def observe(key, work):
    sys.path[:0] = [str(work / "src"), str(work / "tests/chp")]
    from trialkit import Kit

    from candle.chp import evidence, grade, measure, progress, rules, run
    from candle.chp import schema as s

    assert Path(run.__file__).is_relative_to(work)
    root = work / "fixture"
    root.mkdir()
    if key == "a13":
        build = s.Assembly(level="effective", model="agent")

        def try_gate(actor, expired):
            g = run.Gate(build.fingerprint, time.monotonic, 0 if expired else time.monotonic() + 3)
            g.begin(1)
            g.observe(s.Fact(k=1, tap="assembly", turn=1, actor=actor, body=build))
            return g.admit("main") or "admitted"

        return [try_gate("sub:helper#1", True), try_gate("sub:helper#1", False), try_gate("main", False)]
    if key in ("f02", "f01", "f09", "f04"):
        from test_plan import host, library

        from candle.chp.plan import plan

        out = root / "archive"
        frozen = plan(library(root), host(root), out, timeout=4)
        mode = {"f01": "stall", "f02": "ok", "f09": "die", "f04": "ok"}[key]
        record = run.run(out, host(root, mode), timeout=0.9 if mode == "stall" else 4)[0]
        path = out / "trials/a/control/1"
        frames = [x["frame"] for x in map(json.loads, (path / "frames.jsonl").read_text().splitlines())]
        if key == "f01":
            return [
                record.turns[0].status,
                record.turns[0].run,
                next(x["run"] for x in frames if x.get("tap") == "run.end"),
            ]
        if key == "f09":
            return [record.outcome, record.problem.code, record.exit_code]
        if key == "f04":
            ms = [x["ms"] for x in frames if x.get("call") == "turn"]
            assert len(ms) == 2 and record.outcome == "completed"
            return dict(turn_ms=ms, charged_prior_elapsed=ms[0] > ms[1])
        from candle.chp.archive import read_trial

        cut_status = rules.cuts(read_trial(out, record.slot)).fields["after"]
        opened = next(x for x in frames if x.get("call") == "open")
        return dict(
            planned=[t.files for t in frozen.tasks["a"].turns],
            sent=[x["args"]["names"] for x in frames if x.get("call") == "put"],
            inputs=sorted(p.name for p in (path / "files/inputs").glob("*")),
            outcome=record.outcome,
            after_cut_rule=cut_status,
            texts_at_open=opened["args"]["job"]["texts"],
        )
    if key == "c11":
        from test_deerflow_translate import archive

        path = "/mnt/user-data/outputs/file"
        event = {"event_type": "run.delivery", "content": {"presented_paths": [], "produced_paths": [path]}}
        return next(f.body.presented for f in archive(root, events=[event]) if f.tap == "delivery")
    if key == "d01":
        from candle.hosts.reference.__main__ import body

        row = dict(
            call="x",
            latency_ms=1,
            response=dict(
                choices=[dict(message=dict(role="assistant", content="ok"))],
                usage=dict(prompt_tokens=8, completion_tokens=5, total_tokens=13),
            ),
        )
        usage = body("model.answer", row).usage
        return usage.total if usage else "missing"
    if key == "i08":
        from test_report import sealed

        from candle.chp import report

        sealed(root)
        path = root / "report.json"
        path.write_bytes(path.read_bytes() + b" ")
        try:
            report.verify(root)
            return "accepted"
        except ValueError as exc:
            return str(exc)
    if key == "i01":
        from candle.hosts.deerflow.translate import translate

        (root / "runs.json").write_text(json.dumps([dict(run_id="r", status="success", thread_id="current", checkpoint_id="correct")]))
        (root / "events.jsonl").write_text("")
        (root / "state.json").write_text(json.dumps(dict(thread_id="prior", checkpoint_id="foreign", values={"messages": []})))
        try:
            return next(f.body.state_id for f in translate(root) if f.tap == "thread.final")
        except ValueError as exc:
            return str(exc)
    if key == "e10":
        from candle.chp import relay

        try:
            relay.replacements({"EXAMPLE": "seven77"})
            return "accepted"
        except ValueError as exc:
            return str(exc)
    k = Kit(root)
    if key == "i09":
        from candle.chp.records import Attested, Released

        place = Attested(kind="process", generation="trial", enforced=())
        k.plan = k.plan.model_copy(update={"place": place.model_copy(update={"generation": "preview"})})
        release = Released(generation="foreign", clean=True)
        k.record.update(plan_sha256=k.plan.sha256, place=place.model_dump(), released=release.model_dump())
        k.write()
        return grade.grade_trial(root, k.plan, k.slot)["triage"]
    if key == "f03":
        k.write()
        with progress.locked(root):
            try:
                with progress.locked(root):
                    return "second lock acquired"
            except BlockingIOError:
                return "second lock refused"
    if key == "c02":
        k.write()
        return [k.plan.execution_id, grade.grade(root)[0]["execution_id"]]
    if key in ("e01", "e02"):
        frames = k.frames()
        finish = frames[-1]["frame"]["ok"]
        if key == "e01":
            del finish["taps"]["note"]
        else:
            finish["runs"][-1] = "foreign"
        trial = k.write(frames)
        result = rules.stream(trial).fields["closures"] if key == "e01" else rules.runs(trial).fields["runs"]
        return [result, grade.grade_trial(root, k.plan, k.slot)["triage"]]
    if key == "e04":
        k.fact("model.answer")["body"]["message"]["calls"][0]["args_sha256"] = "0" * 64
        return rules.answers(k.write()).fields["calls"]
    if key in ("e05", "c19"):
        if key == "e05":
            k.facts = [f for f in k.facts if f["tap"] != "tool.visible"]
        else:
            for i in (0, 1):
                k.fact("tool.raw", i)["body"]["attempt"] = 3
        return rules.tools(k.write()).fields["attempts"]
    if key == "b10":
        return measure.measure(k.write()).lead_input_tokens
    if key == "b19":
        k.wire[1]["actor"] = "system:compaction"
        return [[r.actor, r.decision] for r in evidence.requests(k.write())[:2]]
    if key == "b20":
        return [m.role for m in evidence.requests(k.write())[1].messages]
    if key == "d02":
        k.fact("model.answer", 1)["actor"] = "system:compaction"
        return measure.measure(k.write()).lead_turns
    raise KeyError(key)


def compare():
    index = {x["key"]: x for x in cases()}
    keys = sys.argv[1:] or "a13 b10 b19 b20 c02 c11 c19 d01 d02 e01 e02 e04 e05 f01 f02 f03 f04 f09 i01 i08 i09 e10".split()
    with tempfile.TemporaryDirectory(dir=HERE, prefix="witness-") as parent:
        work = Path(parent)
        for directory in ("src", "tests"):
            shutil.copytree(ROOT / directory, work / directory, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for key in keys:
            edit = index[key]
            path = work / edit["src"]
            raw = path.read_text()
            pair = []
            try:
                for text in (raw, raw.replace(edit["old"], edit["new"])):
                    path.write_text(text)
                    proc = subprocess.run(
                        [sys.executable, "-B", __file__, "--observe", key, str(work)],
                        env=dict(os.environ, TMPDIR=parent, PYTHONDONTWRITEBYTECODE="1"),
                        capture_output=True,
                        text=True,
                        timeout=22,
                    )
                    if proc.returncode:
                        raise RuntimeError(proc.stderr)
                    pair.append(json.loads(proc.stdout))
                    shutil.rmtree(work / "fixture")
            finally:
                path.write_text(raw)
            assert pair[0] != pair[1], (key, pair)
            print(key, json.dumps(pair[0]), "=>", json.dumps(pair[1]), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--observe"]:
        print(json.dumps(observe(sys.argv[2], Path(sys.argv[3]))))
    else:
        compare()
