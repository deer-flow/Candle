"""Replay selected comparisons, one clean run and one private source edit per ID."""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
AUDIT = ROOT / "lab/round4/ledger/results"
ENTRY = """
import pathlib,sys
src = pathlib.Path.cwd() / 'src'
sys.path.insert(0, str(src))
import candle
assert pathlib.Path(candle.__file__).resolve() == src / 'candle/__init__.py'
import pytest
sys.exit(pytest.main(sys.argv[1:]))
"""


def check(work, node, status):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", TMPDIR=str(work), PYTHONPATH=str(work / "src"))
    cmd = [sys.executable, "-B", "-c", ENTRY, "-p", "no:cacheprovider", "-q", "--tb=short", "--color=no", node]
    result = subprocess.run(cmd, cwd=work, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=27)
    tail = result.stdout.strip().splitlines()[-1]
    if result.returncode != status or re.search(r"error|skipped|xfail", tail) or not re.search(r"\d+ " + ("failed" if status else "passed"), tail):
        raise RuntimeError(result.stdout)
    if status:
        print(result.stdout.replace(str(work), "<private>"), file=sys.stderr)
    return tail


def edit(key, work):
    if key == "z16":
        path = work / "src/candle/chp/place.py"
        lines = path.read_text().splitlines()
        n = next(i for i, line in enumerate(lines) if "_append(self._ledger," in line and '"owned"' in line)
        assert "MARK" in lines[n + 1]
        pair = lines[n : n + 2]
        return ["R-105"], path, "\n".join(pair), "\n".join(reversed(pair)), "Create generation marker before recording ownership"
    changes = {
        "z01": ("R-35", "run", ', "texts": self.cell.job.texts[:1]', "", "Hand over future text at open"),
        "z02": ("R-105", "place", "os.fsync(handle.fileno())", "pass", "Skip ownership sync"),
        "z03": ("R-105", "place", "uuid.uuid4().hex", '"a" * 32', "Reuse one generation"),
        "z04": ("R-103", "plan", "if names := rehearse.wanted(task.requires):", "if False:", "Skip capability rehearsal"),
        "z05": ("R-109", "place", "not receipt or receipt.generation != record.place.generation", "not receipt", "Allow another released generation to stand in for the live one"),
        "z06": ("C-11", "relay", "served_model=model", "served_model=self.model", "Replace served revision with requested selector"),
        "z07": ("C-21", "plan", 'inputs[name] = digest([plain(task)["turns"]', 'inputs[name] = digest([frozen, plain(task)["turns"]', "Include hidden grading bytes in stimulus identity"),
        "z08": ("C-27", "plan", "require(left.fingerprint != right.fingerprint", "require(True", "Accept identical effective setting previews"),
        "z09": ("C-104", "../hosts/reference/agent", "text=raw, error=failure", "text=raw[:self.settings.output_limit], error=failure", "Report truncated bytes at the raw boundary"),
        "z10": ("R-58", "run", "if not hasattr(self.session", "if self.interrupts.requested or not hasattr(self.session", "Skip harvesting interrupted trials"),
        "z11": ("R-65", "progress", '"pending_orders": sorted(pending)', '"pending_orders": sorted(never)', "Report never-started orders as pending"),
        "z12": ("R-67", "endpoint", "if reply.fails:", "if False:", "Ignore scripted model failures"),
        "z13": ("R-73", "endpoint", "if actor != MAIN:", "if False:", "Play system requests on the main track"),
        "z14": ("R-94", "../hosts/reference/__main__", 'for m in data["removed"]', 'for m in reversed(data["removed"])', "Reverse the history consumed by a rewrite"),
        "z15": ("R-104", "place", '"state": "released", "clean": result.clean', '"state": "released", "clean": None', "Leave cleanup unconfirmed in the durable log"),
        "z17": ("C-139", "rules", 'or t.tap("tool.visible") or not attempts else None', 'or t.tap("tool.visible") else None', "Discard a known coverage conflict when both tool taps are empty"),
    }
    if key in changes:
        row, module, old, new, why = changes[key]
        return [row], (work / f"src/candle/chp/{module}.py").resolve(), old, new, why
    case = json.loads((AUDIT / f"{key}.json").read_bytes())
    path = work / case["src"]
    old, new = case["old"], case["new"]
    if key == "i03":
        old = 'if shown[0].sha256 != m.sha256 and not _became(t, actor, ref["id"], shown[0].sha256, m.sha256):'
    if key == "i08":
        path = work / "src/candle/chp/grade.py"
        old = "stage.file_sha256 != archive.sha(data)"
        new = f'(kind != "report" and {old})'
    if key == "i09":
        old = "if place.weaker(t.plan.place, t.record.place) or not place.trial_released(t.record, t.data):"
    return case["ids"], path, old, new, case["change"]


def replay(key, node):
    with tempfile.TemporaryDirectory(dir=HERE) as directory:
        work = Path(directory)
        for folder in ("src", "tests"):
            shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copyfile(ROOT / "pyproject.toml", work / "pyproject.toml")
        ids, path, old, new, why = edit(key, work)
        raw = path.read_text()
        assert raw.count(old) == 1, (key, old, raw.count(old))
        line = raw[: raw.index(old)].count("\n") + 1
        changed = raw.replace(old, new)
        ast.parse(changed)
        clean = check(work, node, 0)
        path.write_text(changed)
        failed = check(work, node, 1)
        print(" ".join(ids), key, f"{path.relative_to(work)}:{line} {why}", node, clean, failed, sep="\t", flush=True)


if __name__ == "__main__":
    targets = {fields[1]: fields[3] for fields in (line.split("\t") for line in (HERE / "results.tsv").read_text().splitlines()[1:])}
    for case_id in sys.argv[1:]:
        replay(case_id, targets[case_id])
