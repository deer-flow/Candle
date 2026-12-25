"""Focused CHP portability counterexamples. No external agent, model, git or test suite."""

import ast
import re
import sys
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from fixtures import ANSWER, COMPACT, ROOTS, SUMMARY, USER, Exchange, local, make_plan, manifest, message
from pydantic import ValidationError

from candle.chp import archive, conformance, define, evidence, grade, measure, plan, relay, report, rules, run
from candle.chp import dialects as d
from candle.chp import endpoint as e
from candle.chp import records as r
from candle.chp import schema as s
from candle.chp.peer import Refused, Sender

SRC = Path("src/candle")
CORE = SRC / "chp"
LIB = CORE / "library"
WIRE = r.Need(tap="model.wire", level="independent")
RW = r.Need(tap="context.rewrite", level="reconciled")


def attempt(action, *args):
    try:
        action(*args)
        return "ok"
    except ValidationError as ex:
        return ", ".join(str(x["loc"][0]) + "=" + x["type"] for x in ex.errors())
    except (ValueError, Refused) as ex:
        return str(ex)


def order():
    tools = [{"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}]
    spec = e.Script(
        (
            (
                e.Reply(calls=tuple(("read", {"path": "inputs/" + x}) for x in "AB")),
                e.Reply(text="ack"),
                e.Reply(text=ANSWER),
            ),
        ),
        {SUMMARY: e.Reply(text="short")},
    )
    for returned, who, replay in [
        ("AB", "main", False),
        ("BA", "main", False),
        ("AB", SUMMARY, False),
        ("AB", "main", True),
    ]:
        with local() as tmp:
            frozen, staged = make_plan(manifest(COMPACT, intents=("file.read",)), spec, RW)
            case = Exchange(Path(tmp), frozen, 0, spec)
            answer, issued = case.ask([USER], tools=tools)
            results, sources = [], [issued.sha256]
            ids = dict(zip("AB", issued.calls, strict=True))
            for x in returned:
                m = message("tool", x, call_id=ids[x].id, id="msg" + x, name="read")
                results.append({"role": "tool", "content": x, "tool_call_id": ids[x].id})
                case.emit("conversation", s.ConversationBody(message=m))
                sources.append(m.sha256)
            history = [USER, answer, *results]
            ack, m = case.ask(history, tools=tools)
            sources.append(m.sha256)
            transcript = [*history, ack]
            summary_input = transcript if replay else [{"role": "user", "content": d.canonical(transcript)}]
            _, summary = case.ask(summary_input, SUMMARY)
            case.emit(
                "context.rewrite",
                s.RewriteBody(
                    transform="summary",
                    version="1",
                    removed=tuple(sources),
                    kept=1,
                    inserted_sha256=summary.sha256,
                ),
                who,
            )
            case.emit("context.pass", s.PassBody(removed=len(sources), calls=1), who)
            _, last = case.ask([{"role": "system", "content": "short"}, USER], tools=tools)
            final = s.ThreadBody(summary_known=True, summary_sha256=summary.sha256, messages=(message("user", "go", id="u"), last))
            trial = case.end(final)
            row = grade._grade(Path(tmp), trial, staged)
            statuses = {q["rule"]: q["fields"] for q in row["rules"]}
            conflicts = [k + "." + f for k, v in statuses.items() for f, a in v.items() if a == "conflict"]
            print(f"AB->{returned} actor={who} summary={'roles' if replay else 'text'} tools.visible={statuses['tools']['visible']} history={statuses['history']['history']} conflicts={conflicts} triage={row['triage']}")
            if who == SUMMARY:
                view = evidence.View(trial, rules.evaluate(trial), trial.task.checks[0], Path(tmp))
                print(
                    "rewrite count default/main =",
                    view.count(RW.tap),
                    "all =",
                    view.count(RW.tap, actor=None),
                    "system =",
                    view.count(RW.tap, actor=SUMMARY),
                    "main level =",
                    view.state(RW.tap, "main").level,
                )


def launch():
    spec = e.Script(((e.Reply(text=ANSWER),),))
    for kind in ("temperature", "ephemeral cwd", "fixed cwd", "system vs developer"):
        with local() as tmp:
            lever = "temperature" if kind == "temperature" else "idle_timeout"
            frozen, staged = make_plan(manifest(), spec, WIRE, lever)
            rows, hashed = [], []
            for i in range(2):
                case = Exchange(Path(tmp), frozen, i, spec)
                role = "developer" if i and kind == "system vs developer" else "system"
                path = "session-" + str(i) if kind == "ephemeral cwd" else "fixed"
                msg = {"role": role, "content": "cwd=/workspace/" + path}
                case.ask([msg, USER], temperature=i if kind == "temperature" else 0)
                trial = case.end()
                row = grade._grade(Path(tmp), trial, staged)
                assert row["passed"] and row["triage"] == "behavior", row["reason"]
                rows.append(row)
                hashed.append(trial.wire[0].row["body_sha256"])
            pair = report.compare(rows, frozen)["included"][0]
            print(kind, "body_changed=" + str(hashed[0] != hashed[1]), "effect=" + pair["effect"])


def actors():
    rule = {
        "header": "x-claude-code-request-class",
        "map": {
            "main": "main",
            "compaction": SUMMARY,
            "auxiliary": "system:auxiliary",
            "subagent": "sub:worker#1",
        },
    }
    attrib = e.Attribution([rule])
    for who in ("main", "compaction", "auxiliary", "subagent"):
        print(who, [attrib.actor({rule["header"]: who, "x-claude-code-agent-id": i})[0] for i in ("id-a", "id-b")])
    print(
        "raw id =",
        e.Attribution([{"header": "x-claude-code-agent-id"}]).actor({"x-claude-code-agent-id": "id-a"}),
        "Fact =",
        attempt(s.Fact.model_validate, dict(k=1, tap="context.pass", actor="id-a", turn=1, body={})),
    )
    spec = define.ScriptSpec(turns=((define.Step(text=ANSWER),),), summary=define.Summary(text="short"))
    player = e.Player(spec.lower(ROOTS, (((),),)))
    player.open_turn(0)
    for actor in ("main", SUMMARY, "system:auxiliary", "sub:worker#1"):
        print("script", actor, attempt(player.choose, actor, "q"))
    task = r.Task(id="t", turns=(r.Turn(text="go"),), checks=(r.Check(id="c", type="probe", needs=(RW,)),))
    print(
        "system-only rewrite:",
        attempt(plan.resolve_needs, {"t": task}, manifest({"context.rewrite": ("system",)}), "setting"),
    )
    print("main+system rewrite:", attempt(plan.resolve_needs, {"t": task}, manifest(COMPACT), "setting"))


def scope():
    sub = "sub:worker#1"
    man = manifest({"model.answer": ("main", "sub")})
    # Endpoint supports programmatic actor replies beyond the YAML grammar.
    spec = e.Script(((e.Reply(text=ANSWER),),), {sub: e.Reply(text="child")})
    with local() as tmp:
        frozen, _ = make_plan(man, spec, WIRE)
        case = Exchange(Path(tmp), frozen, 0, spec)
        case.ask([USER])
        case.ask([USER], sub)
        t = case.end()
        need = r.Need(tap="model.answer", level="independent", fields=("message",))
        print(
            "honest pair:",
            rules.answers(t).fields,
            "child level =",
            evidence.assess(t, rules.evaluate(t), need, sub).level,
        )
        for remove in (sub, "main"):
            # Sensitivity check of the answers rule alone. No fabricated host or regrade.
            other = replace(t, wire=tuple(w for w in t.wire if w.row["actor"] != remove))
            print("withhold", remove, "wire from answers only:", rules.answers(other).fields)


def names():
    pattern = re.compile(
        r"deerflow|codex|langchain|langgraph|/mnt/user-data|exec_command|present_files|"
        r"deerflow_tool_meta|rollout|token_usage_record|recursion_limit|llm\.ai\.response|run\.terminal",
        re.I,
    )
    files = sorted(CORE.glob("*.py"))
    raw, hits, imports = [], [], []
    for path in files:
        text = path.read_text()
        raw += [f"{path.name}:{n}" for n, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
        tree = ast.parse(text)
        docs = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(node) is not None}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                value = ast.unparse(node)
                if re.search(r"candle\.(hosts|core|runtime|adapters)|deerflow|codex|langchain|langgraph", value, re.I):
                    imports.append(value)
            if id(node) not in docs and isinstance(node, ast.Constant) and isinstance(node.value, str) and pattern.search(node.value):
                hits.append((path.name, node.lineno))
    print(len(files), "modules; raw:", raw, "non-doc strings:", hits, "host imports:", imports)
    for label in ("codex-cli", "DeerFlow", "d9a722"):
        man = manifest(host=label)
        wants, _ = plan.resolve_needs({}, man, "setting")
        print(label, plan.dialect(man), len(wants), "selected")
    print(
        "legacy keys:",
        [name for name in ("runs.json", "events.jsonl", "assembly.json", "state.json", "observations") if name in (CORE / "legacy.py").read_text()],
    )
    for part in (
        "core/plan.py",
        "core/metrics.py",
        "core/triage.py",
        "chp/library/tasks/system-stable-tool-result/task.yaml",
    ):
        matches = [(i, line.strip()) for i, line in enumerate((SRC / part).read_text().splitlines(), 1) if re.search(r"from \.\.adapters\.deerflow|deerflow_(tool_meta|trace_id)", line)]
        if matches:
            i, line = matches[0]
            print(f"{part}:{i}", line)


def levers():
    exp = define.load_experiment(LIB / "experiments/any-tool-output-limit.yaml")
    print("Lever fields", list(s.Lever.model_fields))
    for host in ("deerflow/host", "codex/__main__"):
        tree = ast.parse((SRC / "hosts" / (host + ".py")).read_text())
        node = next(a.value for a in tree.body if isinstance(a, ast.Assign) and ast.unparse(a.targets[0]) == "LEVERS")
        levers = {ast.literal_eval(k): s.Lever(path=tuple(ast.literal_eval(v).split("."))) if isinstance(v, ast.Constant) else s.Lever(path=ast.literal_eval(v.keywords[0].value)) for k, v in zip(node.keys, node.values)}
        man = manifest(levers=levers)
        a, b = (define.change(exp, arm, man) for arm in plan.ARMS)
        _, info = plan._stage(None, man, None, {"control": a, "treatment": b}, None)
        print(host, ".".join(a.path), (a.value, b.value), "host_specific =", info["host_specific"])
        triggers = []
        for id_ in ("compact-once", "compact-never"):
            task = define.load_task(LIB / "tasks" / id_ / "task.yaml")
            triggers.append(define.settings(task.conditions, man, a)["config"])
        print("conditions:", triggers)
    task = define.load_task(LIB / "tasks/compact-once/task.yaml")
    spec = define.load_script(LIB / "scripts/compact-once.yaml")
    seq = []
    for i, turn in enumerate(task.turns):
        seq.append({"role": "user", "content": turn.text})
        request = d.read("/chat/completions", d.canonical({"messages": seq}).encode())
        text = spec.turns[i][0].text
        cost = d.estimate(request, text, ())
        print("minimal chat", i + 1, cost["input_tokens"], "in", cost["total_tokens"], "total")
        seq.append({"role": "assistant", "content": text})
    man = manifest(levers={"prompt.append": s.Lever(path=("suffix",))})
    with local() as tmp:
        print("unrelated lever:", attempt(conformance.exercises, Path(tmp), man, 30))
    with local() as tmp:
        man = manifest(levers={name: s.Lever(path=(name,)) for name in conformance._CHANGES})
        expr = define.load_experiment(conformance.exercises(Path(tmp), man, 30))
        print("all levers:", expr.change["lever"], expr.arms)


def gateway():
    print("routes", d.DIALECTS)
    for dialect in ("openai.chat", "openai.responses", "anthropic.messages"):
        upstream = r.Upstream(url="https://example.invalid/v1", model="fixed", dialect=dialect, key="TRIAL_SECRET")
        print(
            dialect,
            "script:",
            attempt(plan.dialect, manifest(dialects=(dialect,))),
            "live:",
            attempt(relay.check_upstream, upstream),
        )
    msg = {
        "model": "fixed",
        "system": "p",
        "messages": [
            USER,
            {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": "a", "name": "Read", "input": {"file_path": "x"}}],
            },
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "data"}]},
        ],
        "max_tokens": 10,
    }
    raw = d.canonical(msg).encode()
    print("POST:", attempt(d.read, "/v1/messages?beta=true", raw))
    chat = d.read("/chat/completions", raw)
    print(
        "path-only rename: system parts",
        len(chat.system),
        "roles/calls",
        [(m.role, len(m.calls), m.call_id) for m in chat.messages],
    )
    print(
        "stream:",
        attempt(
            d.LiveAnswer(replace(chat, dialect="anthropic.messages", stream=True)).accept,
            {"type": "message_start", "message": {"role": "assistant"}},
        ),
    )
    print("Model default name", s.Model(base_url="http://127.0.0.1:1/v1", key="test", dialect="openai.chat").name)


def units():
    raw = {"input_tokens": 5, "cache_read_input_tokens": 80, "cache_creation_input_tokens": 15, "output_tokens": 7}
    print("unconverted counts", d._counts(raw, False))
    for corrected in (False, True):
        input_n = 100 if corrected else 5
        usage = s.Usage(input=input_n, output=7, cache_read=80, total=input_n + 7)
        facts = (
            s.Fact(
                k=1,
                tap="model.answer",
                turn=1,
                run="r",
                body=s.AnswerBody(message=message("assistant", "ok"), usage=usage),
            ),
            s.Fact(
                k=2,
                tap="run.end",
                turn=1,
                run="r",
                body=s.RunEndBody(status="completed", usage=usage, calls=1, by_actor={"main": usage.total}),
            ),
        )
        fields = dict(raw, input_tokens=100, total_tokens=107) if corrected else raw
        entry = archive.Wire({"turn": 1, "actor": "main", "served": {"usage": fields}}, None)
        metrics = measure.extract_metrics(facts, (entry,))
        bucket = report._coverage()
        report._cache(bucket, {"metrics": metrics.model_dump()})
        print(
            "normalized" if corrected else "literal",
            "total",
            metrics.total_tokens,
            "complete",
            metrics.usage_complete,
            "invalid cache",
            bucket["invalid"],
            "ratio",
            bucket["ratio"],
        )


def shapes():
    built = s.Assembly(level="launch", model="scripted")
    job = s.Job(task="t", change=s.Setting(lever="k", path=("k",)), taps=(), texts=("go",))
    for data in (None, {}, {"x": d.digest("text")}):
        print(
            "empty plan; skills",
            list(data) if data is not None else None,
            attempt(plan._check_catalog, built.model_copy(update={"skills": data}), job, {}),
        )
    with local() as tmp:
        skill = Path(tmp) / "review"
        skill.mkdir()
        for fields in ("description: Review", "name: review", "name: review\r"):
            sep = "\r\n" if "\r" in fields else "\n"
            (skill / "SKILL.md").write_bytes(sep.join(["---", fields.strip(), "---", "Read it."]).encode())
            print("header", repr(fields), attempt(plan._skill_header, skill, "review"))
    source = job.model_copy(update={"material": {"skill:review": "p"}})
    hashes = {"p/SKILL.md": d.digest("text")}
    installed = built.model_copy(update={"skills": {"review": hashes["p/SKILL.md"]}})
    print("text only", attempt(plan._check_catalog, installed, source, hashes))
    tree = {"review": d.digest({"SKILL.md": hashes["p/SKILL.md"]})}
    print(
        "with policy",
        attempt(plan._check_catalog, installed.model_copy(update={"policies": {"skill_trees": tree}}), source, hashes),
    )
    print(
        "provisions in Job/Experiment =",
        "provisions" in s.Job.model_fields,
        "provisions" in r.Experiment.model_fields,
    )
    print(
        "deletion only",
        attempt(s.RewriteBody.model_validate, dict(transform="trim", version="1", kept=1, removed=(d.digest("a"),))),
    )
    print("local pass", attempt(s.PassBody.model_validate, dict(removed=1, calls=0)))
    print(
        "layer name repeated",
        attempt(plan.assembly_diff, built, built.model_copy(update={"layers": (s.Layer(name="x"), s.Layer(name="x"))})),
    )
    tools = (s.ToolDef(name="A"), s.ToolDef(name="B"))
    a, b = [built.model_copy(update={"tools": v}) for v in (tools, tools[::-1])]
    print("reordered tools", a.fingerprint == b.fingerprint, plan.assembly_diff(a, b))
    with local() as tmp:
        root = Path(tmp)
        (root / "a.txt").write_bytes(b"old\n")
        files = {"a.txt": archive.sha(b"old\n")}
        for label, patch in [
            ("edit", b"--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-old\n+new\n"),
            ("add", b"--- /dev/null\n+++ b/b.txt\n@@ -0,0 +1 @@\n+new\n"),
        ]:
            print("patch", label, attempt(plan._replay, root, files, patch))


def replay():
    def wire(i, req, key=None, outcome="answered"):
        return archive.Wire(dict(seq=i, turn=1, actor="main", status=200, outcome=outcome, claimed_call=key), req)

    def trial(entries):
        return SimpleNamespace(wire=entries, run=lambda turn: "r", task=SimpleNamespace(markers={}), facts=(), tap=lambda *a: ())

    def read(**fields):
        return d.read("/chat/completions", d.canonical({"messages": [USER], **fields}).encode())

    def play(items):
        player = e.Player(e.Script((tuple(e.Reply(text=x) for x in ("a", "b", "c")),)))
        player.open_turn(0)
        online = [player.choose("main", w.row["claimed_call"] or w.request.sha256)[1] for w in items]
        offline = evidence.requests(trial(items))
        print(
            "script",
            [(p["step"], p["attempt"]) for p in online],
            "view",
            [(w.decision, w.attempt) for w in offline],
        )

    print("stamps a,b,a")
    play([wire(i, read(), key) for i, key in enumerate(("a", "b", "a"), 1)])
    print("unstamped, offer changes")
    play([wire(i, read(tools=[{"type": "function", "function": {"name": name}}])) for i, name in enumerate("AB", 1)])
    print("unstamped, same body")
    play([wire(i, read()) for i in (1, 2)])
    a = read()
    b = read(messages=[{"role": "user", "content": [{"type": "text", "text": "go"}]}])
    print(
        "scalar -> text part; digest equal",
        a.messages[0].sha256 == b.messages[0].sha256,
        rules.history(trial([wire(1, a), wire(2, b)])).detail,
    )
    dev = read(messages=[{"role": "developer", "content": "remember"}, USER])
    print("developer disappears", rules.history(trial([wire(1, dev), wire(2, a)])).fields)
    for req in (a, b):
        print("estimate", d.estimate(req, "ok", ()))
    print(
        "no tools field / explicit []:",
        archive._listed(a, d.canonical({"messages": [USER]}).encode()),
        archive._listed(a, d.canonical({"messages": [USER], "tools": []}).encode()),
    )


def gate():
    a = s.Assembly(level="effective", model="scripted", skills={}, prompt_sha256=d.digest("p1"))
    g = run.Gate(a.fingerprint, lambda: 0, 10)
    for i, body in enumerate((a, a.model_copy(update={"prompt_sha256": d.digest("p2")})), 1):
        g.begin(i)
        g.observe(s.Fact(k=i, tap="assembly", turn=i, body=body))
        print("turn", i, "gate", g.admit("main") or "ok")
        g.end(True)
    blank = manifest()
    print("manifest defaults", blank.interactions, blank.sandbox, blank.capabilities, blank.cancel, blank.delivery)
    print(
        "job default",
        s.Job.model_fields["interaction"].default,
        "lever sections",
        s.Lever.model_fields["section"].annotation,
    )
    print(
        "three roots",
        attempt(run._data_dirs, Path("/grant"), {k: "/grant/" + k for k in ROOTS}),
        "one root",
        attempt(run._data_dirs, Path("/grant"), {"work": "/grant/w"}),
    )
    g = run.Gate(a.fingerprint, lambda: 0, 10)
    g.begin(1)
    print("gate before assembly (auxiliary)", g.admit("system:auxiliary") or "ok")
    # No wall-clock wait. The condition first samples 0, then sees 0.51 seconds.
    clock = iter((0, 0.51, 0.51))
    gate = run.Gate(a.fingerprint, lambda: next(clock), 10)
    gate.begin(1)
    print("main at 0.51s of 10s without assembly", gate.admit("main"))


def reference():
    """Run the bundled synchronous agent. Replace HTTP transport only, with the same Endpoint.serve."""
    from candle.hosts.reference.__main__ import Reference

    for threshold in (100, 5):
        with local() as tmp:
            root = Path(tmp)
            for name in ("in", "native", "bodies"):
                (root / name).mkdir()
            host = Reference()
            pipe = BytesIO()
            host.send = Sender(pipe)
            man = host.hello()
            spec = e.Script(
                ((e.Reply(calls=(("list", {"path": "inputs"}),)), e.Reply(text="ok")), (e.Reply(text="done"),)),
                {SUMMARY: e.Reply(text="short")},
            )
            ep = e.Endpoint(spec, root / "wire.jsonl", root / "bodies")
            grant = s.Grant(home=str(root), drop=str(root / "in"), native=str(root / "native"))
            job = s.Job(
                task="test",
                taps=tuple(t.tap for t in man.taps),
                texts=("list", "continue"),
                change=s.Setting(lever="context.compaction.at_messages", path=("at_messages",), value=threshold),
            )
            host.open(job, s.Model(base_url="http://127.0.0.1:1/v1", key=ep.key, dialect=plan.dialect(man)), grant)

            def send(payload, actor, call):
                status, _, raw = ep.serve(
                    "/v1/chat/completions",
                    {"x-chp-call": call, "x-chp-actor": actor},
                    d.canonical(payload).encode(),
                )
                return status, archive.parse(raw)

            host.agent.post = send
            for turn, text in enumerate(job.texts, 1):
                ep.open_turn(turn)
                host.put(turn, ())
                assert host.turn(turn, text, 5000).status == "completed" and ep.player.unplayed() == 0
            runs, settled, _ = host.finish()
            n, sha = host.send.total
            finish = s.Finished(
                runs=runs,
                facts=n,
                facts_sha256=sha,
                taps=host.send.closures(job.taps),
                native={},
                quiescent=settled,
            )
            facts = tuple(s.Fact.model_validate_json(line) for line in pipe.getvalue().splitlines())
            live = archive.Session(facts, sha, (), finish, (), False)
            data = archive.members(root)
            wire = tuple(archive._wire(row, data, SimpleNamespace(source="scripted")) for row in ep.records)
            ends = tuple(SimpleNamespace(number=i, run=rid) for i, rid in enumerate(runs, 1))
            t = archive.Trial(None, None, SimpleNamespace(turns=ends), None, "", data, (), live, None, wire, {})
            tracks = [w.row["actor"] for w in wire if any(m.role == "tool" for m in w.request.messages)]
            print("threshold", threshold, "tool carried by", tracks, "tools", rules.tools(t).fields)


PROBES = (names, gateway, order, reference, launch, actors, scope, levers, units, shapes, replay, gate)
if __name__ == "__main__":
    choices = {func.__name__: func for func in PROBES}
    for name in sys.argv[1:] or choices:
        print("==", name, "==")
        choices[name]()
