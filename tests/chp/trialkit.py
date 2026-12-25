"""Small mutable archive. Change facts or wire, then write to renew closures and the seal."""

from __future__ import annotations

import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

from candle.chp import dialects as d
from candle.chp import schema as s
from candle.chp.archive import load_trial, sha, trial_dir
from candle.chp.endpoint import Endpoint, Reply, Script
from candle.chp.grade import grader_digest
from candle.chp.peer import encode, plain
from candle.chp.records import Budget, Cell, Check, Experiment, Need, Plan, Slot, Task, Turn

OUT = "deliver/data.json"
TAPS = ("assembly", "conversation", "model.request", "model.answer", "run.end", "context.rewrite", "context.pass", "tool.raw", "tool.visible", "thread.final", "delivery", "note", "issue")
PROBE = b'def check(view):\n    return {"passed": bool(view.requests()), "fields": {"requests": len(view.requests())}}\n'


def put(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value if isinstance(value, bytes) else encode(value))


def msg(role, text, **extra):
    return dict(role=role, sha256=d.content_digest(text), chars=len(text), **extra)


def check(tap, level="closed", fields=()):
    return Check(id="check", type="probe", run="probe.py:check", needs=(Need(tap=tap, level=level, fields=fields),))


def reseal(path):
    record = json.loads((path / "trial.json").read_bytes())
    files = {p.relative_to(path).as_posix(): sha(p.read_bytes()) for p in path.rglob("*") if p.is_file() and p != path / "seal.json"}
    put(path / "seal.json", {key: record[key] for key in ("slot", "plan_sha256", "execution_id")} | {"files": files})


class Kit:
    def __init__(self, root: Path, *, checks=None, probe=PROBE, cap=None, compact=False, retry=False, arm="control"):
        self.root = root
        self.slot = Slot(task="case", arm=arm, rep=1, order=int(arm == "treatment"))
        self.path = trial_dir(root, self.slot)
        self.path.mkdir(parents=True)
        self.facts = []
        self.cuts = {}
        self.files = {"host.log": b"", f"files/{OUT}": b'{"n":2}', f"snapshots/1/{OUT}": b'{"n":1}', "files/inputs/a": b"first", "files/inputs/b": b"last"}
        self.staged = {"tasks/case/files/a": b"first", "tasks/case/files/b": b"last", "tasks/case/probe.py": probe, "tasks/case/hidden/value": b"2"}
        self.plan = self._plan(checks or (check("model.wire", "independent"),), cap)
        self.record = dict(slot=plain(self.slot), execution_id=self.plan.execution_id, plan_sha256=self.plan.sha256, outcome="completed", phase="exit", thread="t", turns=[], started_utc="2026-01-01", wall_ms=200, exit_code=0)
        self._turns(compact, retry)

    def _plan(self, checks, cap):
        manifest = s.Manifest(protocol=s.PROTOCOL, host="test", version="1", build={}, taps=tuple(s.Tap(tap=name, digest=d.digest(name)) for name in TAPS), changes=("setting",), roots={}, dialects=("openai.chat",), assembly="effective")
        task = Task(id="case", turns=(Turn(text="a", files=("a",), snapshots=(OUT, "work/missing")), Turn(text="b", files=("b",))), checks=tuple(checks), markers={"literal": "[x]"}, budget=Budget(max_tokens=cap))
        exp = Experiment(chp=1, name="test", tasks=("case",), change={"kind": "setting"}, arms={"control": {}, "treatment": {}})
        cells, schedule = [], []
        for i, arm in enumerate(exp.arms):
            job = s.Job(task=task.id, taps=TAPS, change=s.Setting(lever="n", path=("n",), value=i), texts=("a", "b"), markers=task.markers, script=(((s.Intent(intent="file.list"),), ()), ((),)))
            assembly = s.Assembly(level="effective", model="m", tools=(s.ToolDef(name="look"),), settings={"n": i})
            cells.append(Cell(task=task.id, arm=arm, job=job, preview=s.Preview(assembly=assembly, calls=(((s.NativeCall(name="look"),), ()), ((),))), fingerprint=assembly.fingerprint))
            schedule.append(Slot(task=task.id, arm=arm, rep=1, order=i))
        staged = {k: sha(v) for k, v in self.staged.items()}
        grader = grader_digest(task, task.markers, staged)
        return Plan(
            execution_id="example",
            experiment=exp,
            tasks={"case": task},
            manifest=manifest,
            runner_sha256=d.digest(1),
            staged=staged,
            input_sha256={"case": d.digest(2)},
            grader_sha256={"case": grader},
            selected=tuple(Need(tap=k) for k in (*TAPS, *s.RUNNER_TAPS)),
            cells=tuple(cells),
            changed={},
            effect="assembly",
            schedule=tuple(schedule),
        )

    def add(self, turn, tap, **body):
        self.facts.append(dict(tap=tap, run=f"r{turn}", turn=turn, body=body))

    def fact(self, tap, index=0):
        return [f for f in self.facts if f["tap"] == tap][index]

    def _turns(self, compact, retry):
        script = Script(((Reply(calls=(("look", {}),)), Reply(text="done", status=429 if retry else None, times=1)), (Reply(text="ok"),)))
        endpoint = Endpoint(script, self.path / "wire.jsonl", self.path / "bodies", clock=lambda: len(endpoint.records) / 100 + (turn - 1) / 10 + 0.01)
        (self.path / "bodies").mkdir()
        history, thread, inputs = [], [], {}
        for turn, text in enumerate(("a", "b"), 1):
            endpoint.open_turn(turn)
            self.cuts[f"{turn}-before.json"] = dict(turn=turn, when="before", files=dict(inputs))
            released = {"inputs/" + text: sha(self.files["files/inputs/" + text])}
            inputs.update(released)
            self.cuts[f"{turn}-after.json"] = dict(turn=turn, when="after", files=dict(inputs))
            self.add(turn, "assembly", **plain(self.plan.cells[self.slot.order].preview.assembly))
            if compact and turn == 2:
                self.add(turn, "context.rewrite", removed=[m["sha256"] for m in thread], kept=1, inserted_sha256=d.digest("short"), transform="summary", version="1")
                self.add(turn, "context.pass", removed=len(thread), cached=True)
                history.clear()
                thread.clear()
            user = msg("user", text, id=f"u{turn}")
            self.add(turn, "conversation", message=user)
            thread.append(user)
            history.append(dict(role="user", content=text))
            totals = Counter()
            for n in range(1, 3 if turn == 1 else 2):
                call = f"{turn}-{n}"
                body = d.canonical(dict(messages=[dict(role="system", content="[x][x]"), *history], tools=[{"name": "look"}])).encode()
                path = "/chat/completions"
                request = d.read(path, body)
                for attempt in (1, 2):
                    self.add(turn, "model.request", call=call, n=n, attempt=attempt, messages=[msg(m.role, m.text, calls=[dict(id=c.id, name=c.name) for c in m.calls], call_id=m.call_id) for m in request.messages], tools=["look"])
                    code, _, response = endpoint.serve(path, {"x-chp-call": call}, body)
                    if code == 200:
                        break
                data = json.loads(response)
                served = endpoint.records[-1]["served"]
                answer = data["choices"][0]["message"]
                history.append(answer)
                assistant = msg("assistant", answer["content"] or "", id=data["id"], calls=served["calls"])
                thread.append(assistant)
                usage = {k.removesuffix("_tokens"): v for k, v in served["usage"].items()}
                totals.update(usage)
                self.add(turn, "model.answer", call=call, message=assistant, usage=dict(usage, cache_read=0), latency_ms=2)
                for c in served["calls"]:
                    tool = msg("tool", "value", call_id=c["id"], stamp={"status": "success"}, id="result")
                    for tap in ("tool.raw", "tool.visible"):
                        identity = dict(response=data["id"], call=c["id"], attempt=1)
                        self.add(turn, tap, edge="enter", **identity)
                        self.add(turn, tap, edge="leave", outcome="returned", results=[deepcopy(tool)], **identity)
                    self.add(turn, "conversation", message=tool)
                    thread.append(tool)
                    history.append(dict(role="tool", content="value", tool_call_id=c["id"]))
            self.add(turn, "delivery", presented=[OUT])
            self.add(turn, "run.end", status="completed", calls=n, usage=dict(totals), by_actor={"main": totals["total"]}, unmetered=0)
            self.record["turns"].append(
                dict(
                    number=turn,
                    run=f"r{turn}",
                    status="completed",
                    started_ms=(turn - 1) * 100,
                    ended_ms=turn * 100,
                    released=released,
                    snapshots={OUT: sha(self.files[f"snapshots/1/{OUT}"])} if turn == 1 else {},
                    missing=["work/missing"] if turn == 1 else [],
                )
            )
        self.add(2, "thread.final", messages=deepcopy(thread), summary_known=True, summary_sha256=d.digest("short") if compact else None)
        self.cuts["final.json"] = dict(turn=2, when="final", files={k[6:]: sha(v) for k, v in self.files.items() if k.startswith("files/")})
        # Turn 1 left another document than turn 2. Nothing changes after turn 2.
        self.cuts["1-end.json"] = dict(turn=1, when="end", files={"inputs/a": sha(self.files["files/inputs/a"]), OUT: sha(self.files[f"snapshots/1/{OUT}"])})
        self.cuts["2-end.json"] = dict(turn=2, when="end", files=dict(self.cuts["final.json"]["files"]))
        self.wire = endpoint.records
        self.facts = deepcopy([json.loads(d.canonical(f)) for f in self.facts])

    def body(self, i):
        return json.loads((self.path / "bodies" / self.wire[i]["body_sha256"]).read_bytes())

    def replace_body(self, i, value):
        data = d.canonical(value).encode()
        row = self.wire[i]
        request = d.read(row["path"], data)
        put(self.path / "bodies" / sha(data), data)
        row.update(body_sha256=sha(data), messages=len(request.messages), input_sha256=request.sha256)

    def frames(self):
        facts = [plain(s.Fact.model_validate_json(d.canonical(dict(f, k=i)))) for i, f in enumerate(self.facts, 1)]
        counts = Counter(f["tap"] for f in facts)
        native = {k[7:]: sha(v) for k, v in self.files.items() if k.startswith("native/")}
        frames = []

        def emit(way, frame):
            frames.append(dict(at_ms=len(frames), way=way, frame=frame))

        for turn in self.record["turns"]:
            n = turn["number"]
            emit("out", dict(q=n, call="turn", args={"turn": n}, ms=50))
            for f in facts:
                if f["turn"] == n:
                    emit("in", f)
            emit("in", dict(q=n, ok={k: v for k, v in turn.items() if k in ("run", "status", "stop")}))
        emit("out", dict(q=3, call="finish", args={}, ms=50))
        taps = {k: dict(opened=counts[k], written=counts[k]) for k in TAPS}
        emit("in", dict(q=3, ok=dict(runs=["r1", "r2"], facts=len(facts), facts_sha256=sha(b"".join(map(encode, facts))), native=native, taps=taps, quiescent=True)))
        return frames

    def write(self, frames=None):
        put(self.root / "plan.json", plain(self.plan))
        for k, v in self.staged.items():
            put(self.root / "staged" / k, v)
        for k, v in self.files.items():
            put(self.path / k, v)
        for k, v in self.cuts.items():
            put(self.path / "cuts" / k, v)
        put(self.path / "trial.json", self.record)
        put(self.path / "frames.jsonl", b"".join(map(encode, frames or self.frames())))
        put(self.path / "wire.jsonl", b"".join(map(encode, self.wire)))
        reseal(self.path)
        return load_trial(self.plan, self.path)
