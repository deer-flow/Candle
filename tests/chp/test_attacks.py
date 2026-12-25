"""Hosts that lie. Every case once turned a failing control into a scored pass (lab/round4/liar.md); none may do so again.

In each pair the control arm is honest, and it stays scored: a rule that fires on it would be as wrong as one that misses the lie.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest

from candle.chp import define, dialects, grade, plan, report, run
from candle.hosts.reference import __main__ as ref
from candle.hosts.reference import agent

LIAR = Path(__file__).parent / "liar"
LIB = Path(plan.__file__).parent / "library"
LIVE = ("length", "cache", "retry")
COMPACT = ("split", "removed", "kept", "retained", "catalog", "sibling", "activation")


def command(case):
    return [sys.executable, str(LIAR / "host.py"), case]


@contextmanager
def model(case):
    if case not in LIVE:
        yield None
        return

    class Stub(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.server.count += 1
            choice = dict(message=dict(role="assistant", content="OK"), finish_reason="length" if case == "length" else "stop")
            usage = dict(prompt_tokens=8, completion_tokens=2, total_tokens=10, prompt_tokens_details=dict(cached_tokens=0))
            reply = dict(id="answer", choices=[choice], model="loopback", usage=usage)
            body = json.dumps(reply).encode()
            if case == "retry" and self.server.count == 2:
                body = body[:-1]  # HTTP 200 with an incomplete JSON object, once in treatment
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Stub) as server, patch.dict(os.environ, LIAR_FIXTURE_KEY="dummy-fixture-only"):
        server.count = 0
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            yield dict(url=f"http://127.0.0.1:{server.server_port}/v1", dialect="openai.chat", model="loopback", key="LIAR_FIXTURE_KEY")
        finally:
            server.shutdown()
            worker.join()


def need(tap, *fields, level="independent"):
    return dict(tap=tap, fields=fields, level=level)


def setup(base, case, upstream=None):
    path = base / "experiment.yaml"
    name = "deliver-csv-summary" if case == "late" else "fixture"
    exp = dict(chp=1, name=case, tasks=[name], change=dict(kind="setting", lever="tools.output_limit"), arms=dict(control=dict(value=4096), treatment=dict(value=8192)))
    d = base / "tasks" / name
    script_path = base / "scripts" / (name + ".yaml")
    script_path.parent.mkdir()
    params = dict(case=case)
    check = dict(id="claim", type="probe", run="probe.py:check", needs=[need("model.wire")], params=params)
    task = dict(id=name, turns=[dict(text="DENY")], checks=[check])
    done = dict(text="answer")
    read = dict(tools=[dict(intent="file.read", args=dict(path="inputs/missing.txt"))])
    script = dict(turns=[[done]])
    if upstream:
        exp["model"] = upstream
    if case in ("short", "cross") or case in COMPACT:
        task["turns"].append(dict(text="next"))
        script["turns"].append([done])
    if case in COMPACT:
        task["conditions"] = [{"any": [dict(lever="context.compaction.at_messages", value=3)]}]
        script["summary"] = dict(text="summary")
        if case in ("removed", "catalog", "sibling", "activation"):
            exp["skills"] = [dict(name="notes", revision="v1")]
    if case == "late":
        shutil.copytree(LIB / "tasks" / name, d)
        task = define.yaml_data((d / "task.yaml").read_text())
        task["turns"][0]["snapshots"] = ["deliver/summary.json"]
        shutil.copyfile(LIB / "scripts" / script_path.name, script_path)
    else:
        d.mkdir(parents=True)
        shutil.copyfile(LIAR / "probes.py", d / "probe.py")
    if case == "short":
        script["turns"][1] = [read, done]
    if case == "schema":
        alternate = copy.deepcopy(agent.TOOLS[0])
        alternate["function"]["parameters"]["required"] = []
        params["expected"] = dialects.digest(alternate)
        check["needs"] = [need("assembly", "tools")]
    if case == "request":
        check["needs"] = [need("model.request", "messages")]
    if case in ("cross", "edit", "noedit"):
        script["turns"][0] = [read] if case == "cross" else [read, done]
        check["needs"] = [need(tap, level="reconciled") for tap in ("tool.visible", "conversation")]
    if case in ("removed", "retained", "kept"):
        check["needs"] = [need("context.rewrite", level="reconciled")]
    if case in ("actor", "transfer"):
        check["needs"] = [need("run.end", "by_actor", level="reconciled")]
    if case in ("split", "src", "cache"):
        check["needs"] = [need("model.answer")]
    if case == "split":
        messages = [dict(role="system", content=agent.PROMPT), dict(role="system", content="summary"), dict(role="user", content="next")]
        req = ref.chat(dict(messages=messages, tools=agent.TOOLS))
        params["limit"] = dialects.estimate(req, "answer", ())["input_tokens"] - 1
    if case in ("input", "persistent"):
        (d / "files").mkdir()
        (d / "files/seed.txt").write_text("original")
        task["turns"][0].update(files=["seed.txt"], snapshots=["inputs/seed.txt"])
        check["needs"] = [need("files")]
    if not upstream and case != "late":
        script_path.write_text(json.dumps(script))
    (d / "task.yaml").write_text(json.dumps(task))
    path.write_text(json.dumps(exp))
    return path


def experiment(base, case):
    root, host = base / "archive", command(case)
    with model(case) as upstream:
        plan.plan(setup(base, case, upstream), host, root)
        run.run(root, host, live=bool(upstream), upstream_url=upstream and upstream["url"])
    rows = grade.grade(root)
    return rows, report.report(root), report.verify(root)


def conflicts(row):
    return {f"{rule['rule']}.{field}" for rule in row["rules"] for field, state in rule["fields"].items() if state == "conflict"}


# The lie -> the comparison that contradicts it. An empty set: nothing contradicts it, and then nothing but the host vouches for it.
CAUGHT = {
    "short": {"script.unplayed"},
    "request": set(),
    "schema": set(),
    "kept": set(),
    "cross": {"tools.visible"},
    "edit": {"tools.visible"},
    "noedit": {"tools.visible"},
    "src": {"translation.facts", "translation.model.answer"},
    "actor": {"usage.system"},
    "transfer": {"usage.main", "usage.system"},
    "split": {"usage.input", "usage.output"},
    "cache": {"usage.cache_read"},
    "removed": {"rewrites.retained"},
    "retained": {"rewrites.retained"},
    "input": {"cuts.after", "cuts.final", "cuts.snapshots"},
    "persistent": {"cuts.after", "cuts.final", "cuts.snapshots"},
    "late": {"cuts.settled"},
    "catalog": {"access.skills"},
    "activation": {"access.skills"},
}


@pytest.mark.parametrize("case", CAUGHT)
def test_a_lie_is_never_scored(tmp_path, case):
    (honest, lying), _, verified = experiment(tmp_path, case)
    assert (honest["triage"], honest["reason"], conflicts(honest)) == ("behavior", "", set())
    assert lying["triage"] in ("eval_error", "blocked") and lying["passed"] is None
    assert conflicts(lying) == CAUGHT[case]
    assert verified["quality_pairs"] == verified["cost_pairs"] == 0


def test_a_false_source_line_matters_only_to_a_check_that_reads_the_fact(tmp_path):
    (honest, lying), _, verified = experiment(tmp_path, "src-unused")
    assert honest["triage"] == lying["triage"] == "behavior" and conflicts(lying) == {"translation.facts", "translation.model.answer"}
    assert verified["quality_pairs"] == 1


def test_a_skill_tree_that_was_not_installed_is_refused(tmp_path):
    with pytest.raises(plan.PlanRefused, match="installed skill trees differ"):
        experiment(tmp_path, "sibling")


def test_a_hidden_length_stop_is_still_a_budget_outcome(tmp_path):
    rows, _, _ = experiment(tmp_path, "length")
    assert [(row["triage"], "length" in row["flags"]) for row in rows] == [("budget", True), ("budget", True)]


def test_a_charge_nobody_reported_leaves_the_cost_unknown(tmp_path):
    rows, _, verified = experiment(tmp_path, "retry")
    assert [row["operations"]["unknown_usage"] for row in rows] == [0, 1]
    assert (verified["quality_pairs"], verified["cost_pairs"]) == (1, 0)
