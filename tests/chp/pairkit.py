"""Small paired experiments for the hosts in liar/second.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from candle.chp import archive, grade, plan, report, run

HOST = [sys.executable, str(Path(__file__).parent / "liar" / "second.py")]
DONE = dict(text="done")
READ = dict(tools=[dict(intent="file.read", args=dict(path="inputs/secret"))])
CASES = {
    "empty": ("run.end", "by_actor", "b.by_actor['main'] > 0"),
    "cache": ("model.answer", "usage", "(b.usage.cache_read or 0) > 0"),
    "args": ("model.request", "messages", 'b.messages[-2].calls[0].args_sha256 == digest({"path":"inputs/safe"})'),
    "schema": ("assembly", "tools", 'b.tools[0].sha256 == digest({"name":"read","parameters":{}})'),
    "duplicate": ("assembly", "tools", "bool(b.tools)"),
    "kept": ("context.rewrite", "kept", "b.kept == 2"),
    "repeat": ("context.rewrite", "", "b.kept == 1"),
    "claims": ("context.rewrite", "kept", "b.kept == 1"),
    "steps": ("model.wire", "", "len(view.requests()) == 1"),
    "late": ("files", "", "view.file('deliver/out') == b'late'"),
    "between": ("files", "", "view.file('deliver/out') == b'late' and view.snapshot(1, 'deliver/out') == b'late'"),
}


def setup(base, names):
    exp = dict(chp=1, name="second", tasks=names, change=dict(kind="setting", lever="tools.output_limit"), arms=dict(control=dict(value=4096), treatment=dict(value=8192)))
    if "kept" in names:
        exp["skills"] = [dict(name="notes", revision="v1")]
    (base / "scripts").mkdir()
    for name in names:
        tap, field, predicate = CASES[name]
        need = dict(tap=tap, fields=[field] if field else [], level="reconciled" if tap in ("run.end", "context.rewrite") else "independent")
        if name == "claims":
            need["claims"] = ["kept"]
        task = dict(id=name, turns=[dict(text="continue")], checks=[dict(id="check", type="probe", run="probe.py:test", needs=[need])])
        script = dict(turns=[[] if name == "empty" else [READ, DONE] if name == "args" else [DONE]])
        if name == "between":
            task["turns"][0]["snapshots"] = [f"work/{i}" for i in range(160)] + ["deliver/out"]
        if name in ("kept", "repeat", "claims", "steps"):
            task["turns"].append(dict(text="continue" if name == "repeat" else "next"))
            script["turns"].append([DONE])
            if name != "steps":
                task["conditions"] = [{"any": [dict(lever="context.compaction.at_messages", value=3)]}]
                script["summary"] = dict(text="short")
        folder = base / "tasks" / name
        folder.mkdir(parents=True)
        source = "from candle.chp.dialects import digest\ndef test(view):\n"
        if tap not in ("model.wire", "files"):
            source += f"    b = view.facts('{tap}')[-1].body\n"
        (folder / "probe.py").write_text(source + f"    return dict(passed={predicate})\n")
        (folder / "task.yaml").write_text(json.dumps(task))
        (base / "scripts" / (name + ".yaml")).write_text(json.dumps(script))
    path = base / "experiment.yaml"
    path.write_text(json.dumps(exp))
    return path


def play(base, name):
    """One case through planning, both trials, grading and the report."""
    root = base / "archive"
    frozen = plan.plan(setup(base, [name]), HOST, root, timeout=20)
    run.run(root, HOST, timeout=20)
    rows = grade.grade(root)
    return rows, report.report(root), [archive.read_trial(root, slot, frozen) for slot in frozen.schedule]
