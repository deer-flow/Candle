"""Run one fresh two-arm experiment at a time. No existing archive is opened."""

import argparse
import copy
import json
import os
import shutil
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from witness import witness

from candle.chp import archive, define, dialects, grade, plan, report, run
from candle.hosts.reference import __main__ as ref
from candle.hosts.reference import agent

HERE = Path(__file__).resolve().parent
tempfile.tempdir = str(HERE)
LIB = Path(plan.__file__).parent / "library"
LIVE = ("length", "cache", "retry")
COMPACT = ("split", "removed", "kept", "retained", "catalog", "sibling", "activation")
GROUPS = {
    "claims": ("short", "request", "schema", "cross", "edit", "noedit", "src", "src-unused"),
    "counts": ("actor", "transfer", "split", "removed", "retained", "kept"),
    "files": ("input", "persistent", "late", "catalog", "sibling", "activation"),
    "relay": LIVE,
}
ALL = tuple(c for group in GROUPS.values() for c in group)


def command(case):
    return [sys.executable, str(HERE / "host.py"), case]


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
        shutil.copyfile(HERE / "probes.py", d / "probe.py")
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
    root = base / "archive"
    host = command(case)
    with model(case) as upstream:
        planned = plan.plan(setup(base, case, upstream), host, root)
        run.run(root, host, live=bool(upstream), upstream_url=upstream and upstream["url"])
    rows = grade.grade(root)
    summary = report.report(root)
    verified = report.verify(root)
    trials = [archive.read_trial(root, slot, planned) for slot in planned.schedule]
    return rows, trials, summary, verified


def show(case, rows, trials, summary, verified):
    c, t = trials
    row = rows[1]
    result = {r["rule"]: r["fields"] for r in row["rules"]}
    conflicts = [f"{name}.{key}" for name, fields in result.items() for key, value in fields.items() if value == "conflict"]
    same = [w.row["body_sha256"] for w in c.wire] == [w.row["body_sha256"] for w in t.wire]
    labels = [r["triage"] + "/" + str(r["passed"]) for r in rows]
    levels = ",".join(dict.fromkeys(n["level"] or n["state"] for n in row["needs"]))
    print(f"{case} {' -> '.join(labels)} pairs={verified['quality_pairs']}/{verified['cost_pairs']} same_requests={same} levels={levels} conflicts={','.join(conflicts) or '-'}")
    print(" ", witness(case, t, row, summary))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("cases", nargs="+", choices=[*GROUPS, *ALL])
    for arg in parser.parse_args().cases:
        for case in GROUPS.get(arg, (arg,)):
            with tempfile.TemporaryDirectory(dir=HERE) as tmp:
                try:
                    result = experiment(Path(tmp), case)
                except plan.PlanRefused as e:
                    if case != "sibling":
                        raise
                    print(case, str(e))
                else:
                    show(case, *result)


if __name__ == "__main__":
    main()
