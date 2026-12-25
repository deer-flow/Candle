"""Synthetic verifier fixtures. Control frames are illustrative, with no host process or network."""

from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from candle.chp import archive, endpoint, grade, peer, plan, seal
from candle.chp import records as r
from candle.chp import schema as s
from candle.chp.dialects import canonical, digest

HERE = Path(__file__).resolve().parent
ROOTS = {k: k for k in s.ROOTS}
MAIN = ("main",)
BOTH = ("main", "system")
DEFAULT = {"assembly": MAIN, "model.answer": BOTH, "conversation": MAIN, "run.end": MAIN}
COMPACT = {"context.rewrite": BOTH, "context.pass": BOTH, "thread.final": MAIN}
USER = {"role": "user", "content": "go"}
ANSWER = "done"
SUMMARY = "system:compaction"


def manifest(scopes=None, **overrides):
    taps = tuple(s.Tap(tap=name, scope=scope, digest=digest(name)) for name, scope in (DEFAULT | (scopes or {})).items())
    fields = dict(
        protocol="chp/1",
        host="unrelated",
        version="1",
        build={"probe": digest("fixture")},
        taps=taps,
        changes=("setting",),
        dialects=("openai.chat",),
        roots=ROOTS,
        assembly="launch",
    )
    return s.Manifest(**(fields | overrides))


def message(role, text, **kw):
    return s.Message(role=role, chars=len(text), sha256=digest(text), **kw)


def make_plan(man, spec, need, lever="hint"):
    check = r.Check(id="seen", type="probe", run="probe.py:seen", needs=(need,))
    task = r.Task(id="sample", turns=(r.Turn(text=USER["content"]),), checks=(check,))
    exp = r.Experiment(
        chp=1,
        name="probe",
        tasks=(task.id,),
        change={"kind": "setting", "lever": lever},
        arms={arm: {"value": i} for i, arm in enumerate(plan.ARMS)},
    )
    selected, unmet = plan.resolve_needs({task.id: task}, man, "setting")
    cells = []
    for i, arm in enumerate(plan.ARMS):
        change = s.Setting(lever=lever, path=(lever,), value=i)
        job = s.Job(
            task=task.id,
            taps=tuple(t.tap for t in man.taps),
            change=change,
            texts=("go",),
            script=(tuple(tuple(s.Intent(intent="file.read", args=a) for _, a in reply.calls) for reply in spec.turns[0]),),
        )
        built = s.Assembly(level=man.assembly, model="scripted", settings={lever: i}, skills={})
        calls = (tuple(tuple(s.NativeCall(name=n, args=a) for n, a in step.calls) for step in spec.turns[0]),)
        preview = s.Preview(assembly=built, calls=calls, summary=bool(spec.actors))
        plan._check_catalog(built, job, {})
        cells.append(r.Cell(task=task.id, arm=arm, job=job, preview=preview, fingerprint=built.fingerprint))
    changed = plan._setting(*(c.job.change for c in cells))
    plan._compare(cells, changed)
    body = b'def seen(view):\n    return {"passed": bool(view.requests())}\n' if need.tap == "model.wire" else (b'def seen(view):\n    return {"passed": view.count("context.rewrite", actor=None) == 1}\n')
    staged = {"tasks/sample/probe.py": body}
    hashes = {k: archive.sha(v) for k, v in staged.items()}
    return r.Plan(
        execution_id="synthetic",
        experiment=exp,
        tasks={task.id: task},
        manifest=man,
        runner_sha256=plan.runner_sha256(),
        staged=hashes,
        input_sha256={task.id: digest("go")},
        grader_sha256={task.id: grade.grader_digest(task, {}, hashes)},
        selected=selected,
        unmet=unmet,
        cells=tuple(cells),
        changed=changed,
        effect="launch",
        schedule=plan.schedule(exp),
    ), staged


class Exchange:
    """Exercise the real scripted encoder, ledger and archive reader without opening a socket."""

    def __init__(self, root, frozen, arm, spec):
        self.plan, self.slot, self.cell = frozen, frozen.schedule[arm], frozen.cells[arm]
        self.path = archive.trial_dir(root, self.slot)
        self.path.mkdir(parents=True)
        (self.path / "host.log").touch()
        (self.path / "bodies").mkdir()
        self.ep = endpoint.Endpoint(spec, self.path / "wire.jsonl", self.path / "bodies", clock=lambda: 0.001)
        self.ep.open_turn(1)
        self.pipe = BytesIO()
        self.sender = peer.Sender(self.pipe)
        self.frame("hello", 1, frozen.manifest)
        home = root / ("home-" + str(arm))
        for name in (*ROOTS, "native", "in"):
            (home / name).mkdir(parents=True)
        grant = s.Grant(home=str(home), drop=str(home / "in"), native=str(home / "native"))
        model = s.Model(base_url="http://127.0.0.1:1/v1", key="$CHP_KEY", dialect="openai.chat")
        job = self.cell.job.model_copy(update={"script": ()})
        self.frame(
            "open",
            2,
            s.Opened(thread="t", data={k: str(home / k) for k in ROOTS}),
            {"job": peer.plain(job), "grant": peer.plain(grant), "model": peer.plain(model)},
        )
        self.frame("put", 3, s.Put(accepted=()), {"turn": 1, "names": []})
        self.sender.frame({"q": 4, "call": "turn", "args": {"turn": 1, "text": "go"}, "ms": 100})
        self.emit("assembly", self.cell.preview.assembly)
        self.emit("conversation", s.ConversationBody(message=message("user", "go", id="u")))
        self.by_actor, self.usage = Counter(), Counter()

    def frame(self, name, q, reply, args=None):
        self.sender.frame({"q": q, "call": name, "args": args or {}, "ms": 100})
        self.sender.frame({"q": q, "ok": peer.plain(reply)})

    def emit(self, tap, body, actor="main"):
        self.sender.fact(tap, body, actor=actor, turn=1, run="r")

    def ask(self, messages, actor="main", **values):
        key = f"d{len(self.ep.records) + 1}"
        headers = {"x-chp-call": key, "x-chp-actor": actor}
        payload = {"model": "scripted", "messages": messages, **values}
        status, _, data = self.ep.serve("/v1/chat/completions", headers, canonical(payload).encode())
        assert status == 200
        answer = archive.parse(data)
        reply = answer["choices"][0]["message"]
        served = self.ep.records[-1]["served"]
        amounts = served["usage"]
        self.usage.update(amounts)
        self.by_actor[actor.split(":")[0]] += amounts["total_tokens"]
        calls = tuple(s.CallRef(**call) for call in served["calls"])
        msg = message("assistant", reply["content"] or "", calls=calls, id=answer["id"])
        usage = s.Usage(**{k.removesuffix("_tokens"): v for k, v in amounts.items()})
        self.emit("model.answer", s.AnswerBody(call=key, message=msg, usage=usage), actor)
        return reply, msg

    def end(self, final=None):
        usage = s.Usage(**{k.removesuffix("_tokens"): v for k, v in self.usage.items()})
        self.emit(
            "run.end",
            s.RunEndBody(status="completed", usage=usage, calls=len(self.ep.records), by_actor=dict(self.by_actor)),
        )
        self.sender.frame({"q": 4, "ok": peer.plain(s.TurnEnd(run="r", status="completed"))})
        if final is not None:
            self.emit("thread.final", final)
        n, sha = self.sender.total
        self.frame(
            "finish",
            5,
            s.Finished(
                runs=("r",),
                facts=n,
                facts_sha256=sha,
                taps=self.sender.closures(self.cell.job.taps),
                native={},
                quiescent=True,
            ),
        )
        with (self.path / "frames.jsonl").open("wb") as stream:
            for line in self.pipe.getvalue().splitlines(keepends=True):
                obj = peer.decode(line)
                item = r.Arrival(at_ms=1, way="out" if "call" in obj else "in", frame=obj)
                stream.write(peer.encode(peer.plain(item)))
        for when in ("before", "after", "final"):
            label = "final" if when == "final" else "1-" + when
            seal.write(self.path / "cuts" / (label + ".json"), r.Cut(turn=1, when=when, files={}))
        record = r.TrialRecord(
            slot=self.slot,
            execution_id=self.plan.execution_id,
            plan_sha256=self.plan.sha256,
            outcome="completed",
            phase="exit",
            started_utc="2026-01-01T00:00:00Z",
            wall_ms=2,
            exit_code=0,
            thread="t",
            turns=(
                r.TurnRecord(
                    number=1,
                    run="r",
                    status="completed",
                    released={},
                    started_ms=0,
                    ended_ms=2,
                    unplayed=self.ep.player.unplayed(),
                ),
            ),
        )
        seal.seal(self.path, record)
        return archive.load_trial(self.plan, self.path, self.slot)


def local():
    return TemporaryDirectory(dir=HERE)
