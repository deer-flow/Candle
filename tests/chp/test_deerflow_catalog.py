"""Optional real Gateway test. Only the runner's loopback endpoint answers."""

import json
import os
import sys
from pathlib import Path

import pytest

from candle.chp import peer, schema, seal
from candle.chp.dialects import digest
from candle.chp.endpoint import Endpoint, Reply, Script
from candle.chp.session import Session
from candle.hosts.deerflow import translate


@pytest.mark.skipif(not os.environ.get("CHP_DEERFLOW_ROOT"), reason="requires a local Gateway checkout and its backend environment")
@pytest.mark.parametrize("mutation", ["extra", "helper", "clean"])
def test_deerflow_installed_catalog(tmp_path, mutation):
    root = Path(os.environ["CHP_DEERFLOW_ROOT"]).resolve()
    host = [sys.executable, "-m", "candle.hosts.deerflow", "--root", str(root)]
    expected = {}
    skills = tuple(schema.SkillText(name=name, revision="HEAD") for name in ("code-documentation", "data-analysis"))

    def prepare(home):
        for skill in skills:
            files = seal.tree(root / "skills/public" / skill.name, home / "material" / skill.name, readonly=True)
            expected[skill.name] = digest(files)

    facts = []
    script = Script(((Reply(text="OK"),), (Reply(text="Long. " * 3500),), (Reply(text="Done"),)), {"system:compaction": Reply(text="Short.")})
    with Session(host, tmp_path, prepare=prepare, timeout=60, on_fact=facts.append) as session, Endpoint(script, tmp_path / "wire", tmp_path / "bodies") as endpoint:
        manifest = session.call("hello")
        assert isinstance(manifest, schema.Manifest), manifest
        job = schema.Job(
            task="catalog",
            texts=("Note this.", "Explain.", "Confirm."),
            taps=tuple(t.tap for t in manifest.taps),
            change=schema.Setting(lever="context.compaction.at_messages", path=manifest.levers["context.compaction.at_messages"].path, value=5),
            skills=skills,
            material={f"skill:{s.name}": str(session.home / "material" / s.name) for s in skills},
        )
        model = schema.Model(base_url=endpoint.base_url, key=endpoint.key, dialect="openai.chat")
        opened = session.call("open", dict(job=peer.plain(job), model=peer.plain(model), grant=peer.plain(session.grant)))
        assert isinstance(opened, schema.Opened), opened
        installed = session.home / "skills/public"
        if mutation == "extra":
            (installed / "bonus").mkdir()
            (installed / "bonus/SKILL.md").write_text("---\nname: bonus\ndescription: More.\n---\nMore.\n")
        elif mutation == "helper":
            helper = installed / "data-analysis/scripts/analyze.py"
            helper.chmod(0o600)
            helper.write_bytes(b"changed")
        for number, text in enumerate(job.texts, 1):
            assert session.call("put", dict(turn=number, names=[])) == schema.Put(accepted=())
            endpoint.open_turn(number)
            end = session.call("turn", dict(turn=number, text=text))
            if mutation != "clean":
                assert isinstance(end, schema.Problem) and end.code == "drift" and "catalog" in end.detail, end
                assert not endpoint.records
                return
            assert isinstance(end, schema.TurnEnd) and end.status == "completed", end
        finished = session.call("finish")
        assert isinstance(finished, schema.Finished), finished
        native = Path(session.grant.native)
        assert translate.translate(native) == tuple(facts)
        assemblies = [f.body for f in facts if f.tap == "assembly"]
        assert len(assemblies) == 3 and all(a.policies["skill_trees"] == expected for a in assemblies)
        rows = json.loads((native / "runs.json").read_bytes())
        final = next(f for f in facts if f.tap == "thread.final")
        end = [f for f in facts if f.tap == "run.end"][-1]
        assert final.run == end.run and end.body.state_id == final.body.state_id == rows[-1]["checkpoint_id"] == json.loads((native / "state.json").read_bytes())["checkpoint_id"]
        chunks = sum(row["actor"] == "system:compaction" and row["outcome"] == "answered" for row in endpoint.records)
        assert chunks > 1 and [f.body.calls for f in facts if f.tap == "context.pass"] == [chunks]
        assert manifest.tap("model.request").params["counter"] == translate.COUNTER
        requests = [f.body for f in facts if f.tap == "model.request" and f.actor == "main"]
        assert len(requests) == 3
        assert all(r.tokens["guard_total"] >= r.tokens["tools"] > 0 and r.tokens["protected"] > 0 for r in requests)
        assert requests[0].tokens["history"] == 0 and requests[1].tokens["history"] > 0


@pytest.mark.skipif(not os.environ.get("CHP_DEERFLOW_ROOT"), reason="requires a local Gateway checkout and its backend environment")
def test_deerflow_fixed_plan(tmp_path):
    from candle.chp import archive, grade, plan, rules, run

    host = [sys.executable, "-m", "candle.hosts.deerflow", "--root", str(Path(os.environ["CHP_DEERFLOW_ROOT"]).resolve())]
    task = tmp_path / "tasks/a"
    task.mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/a.yaml").write_text("turns: [[{text: done}]]")
    (task / "task.yaml").write_text("""
id: a
turns: [{text: '/data-analysis Acknowledge.'}]
checks:
  - id: installed
    type: probe
    run: probe.py:verify
    needs: [{tap: native}, {tap: thread.final, fields: [state_id], level: reconciled}, {tap: skill.activation}]
""")
    (task / "probe.py").write_text("""
import json
def verify(view):
    stored = json.loads(view.native('state.json'))
    return {'passed': view.facts('thread.final')[0].body.state_id == stored['checkpoint_id'] and view.facts('skill.activation')[0].body.name == 'data-analysis'}
""")
    path = tmp_path / "experiment.yaml"
    path.write_text("""
chp: 1
name: example
tasks: [a]
skills: [{name: data-analysis, revision: HEAD}, {name: code-documentation, revision: HEAD}]
change: {kind: setting, lever: tools.output_limit}
arms: {control: {value: 4096}, treatment: {value: 256}}
""")
    out = tmp_path / "out"
    frozen = plan.plan(path, host, out, timeout=60)
    for cell in frozen.cells:
        assert sorted(cell.preview.assembly.skills) == ["code-documentation", "data-analysis"]
        assert cell.preview.assembly.policies["skill_trees"]["data-analysis"] == digest(seal.tree(out / "staged" / cell.job.material["skill:data-analysis"]))
    trials = run.run(out, host, timeout=60)
    assert len(trials) == len(frozen.cells) == 2
    for trial in trials:
        assert trial.outcome == "completed", trial.problem
        archived = archive.read_trial(out, trial.slot, frozen)
        assert rules.access(archived).fields["skills"] == rules.runs(archived).fields["state_id"] == "agree"
        assert rules.translation(archived).fields["facts"] == "agree"
        result = grade.grade_trial(out, frozen, trial.slot)
        assert result["passed"] and result["checks"][0]["level"] == "observed", result["reason"]


@pytest.mark.skipif(not os.environ.get("CHP_DEERFLOW_ROOT"), reason="requires a local Gateway checkout and its backend environment")
def test_deerflow_budget_partitions_use_the_named_counter(tmp_path):
    """Replay the split with the installed counter and separately constructed lists."""
    import subprocess

    backend = Path(os.environ["CHP_DEERFLOW_ROOT"]).resolve() / "backend"
    source = Path(__file__).resolve().parents[2] / "src"
    program = """
from types import SimpleNamespace
from deerflow.agents.middlewares.context_budget_middleware import ContextBudgetMiddleware
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langchain_core.messages.utils import count_tokens_approximately
from candle.hosts.deerflow.observe import _partitions, COUNTER

guard = ContextBudgetMiddleware(max_input_tokens=20000)
assert guard.release_policy_parameters()['token_counter'] == COUNTER
def count(items):
    return count_tokens_approximately(items, use_usage_metadata_scaling=True) if items else 0

external = SystemMessage('first')
internal = SystemMessage('second')
prior = HumanMessage('then')
reply = AIMessage('earlier', usage_metadata=dict(input_tokens=120, output_tokens=3, total_tokens=123))
latest = HumanMessage('now')
tools = [{'name':'sample', 'description':'exercise', 'parameters':{'type':'object','properties':{}}}]
for history, protected in [([prior,reply],[latest]), ([reply],[]), ([],[latest])]:
    messages = [internal, *history, *protected]
    request = SimpleNamespace(messages=messages, system_message=external, tools=tools)
    tool_tokens = count_tokens_approximately([], tools=tools)
    assert _partitions(guard,request) == {
        'system':count([external,internal]), 'history':count(history), 'protected':count(protected),
        'total':count([external,*messages]), 'tools':tool_tokens,
        'guard_total':count([external])+count(messages)+tool_tokens,
    }
"""
    roots = [source, backend / "packages/harness", backend / "packages/extension-api", backend]
    env = {"CANDLE_DEERFLOW_ROOT": str(backend.parent), "PYTHONPATH": os.pathsep.join(map(str, roots)), "HOME": str(tmp_path), "PATH": os.defpath}
    subprocess.run([backend / ".venv/bin/python", "-BPs", "-c", program], cwd=tmp_path, env=env, timeout=30, check=True)
