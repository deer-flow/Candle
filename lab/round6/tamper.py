"""Tamper with copies of one finished archive and see which step objects.

python lab/round6/tamper.py <empty folder> [case...]
"""

import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TREE = Path(__file__).resolve().parents[2]
PY = str(TREE / ".venv/bin/python")
HOST = ["--host", f"{PY} -m candle.hosts.reference"]
ENV = os.environ | {"PYTHONPATH": str(TREE / "src"), "PYTHONDONTWRITEBYTECODE": "1"}


def cli(step, source, *args):
    done = subprocess.run([PY, "-m", "candle.chp", step, str(source), *args], cwd=TREE, env=ENV, capture_output=True, text=True, timeout=100)
    return done.returncode, "".join((done.stdout + done.stderr).strip().splitlines()[-1:])


def make(out):
    for step in ("plan", "run", "grade", "report", "verify"):
        source = "any-tool-output-limit" if step == "plan" else out
        code, said = cli(step, source, *(HOST if step in ("plan", "run") else []), *(["--out", str(out)] if step == "plan" else []))
        assert code == 0, (step, said)


def trials(root):
    return sorted(p.parent for p in root.glob("trials/**/trial.json"))


def rewrite(path, old, new):
    data = path.read_bytes()
    assert old in data, path
    path.unlink()  # a public name can be a link to the sealed file
    path.write_bytes(data.replace(old, new, 1))


def failing(path):
    row = next(line for line in path.read_bytes().splitlines() if json.loads(line)["passed"] is False)
    rewrite(path, row, row.replace(b"false", b"true"))


def drop(root):
    shutil.rmtree(trials(root)[0])


def forget(root):
    drop(root)
    journal = root / "progress.jsonl"
    journal.write_bytes(b"".join(journal.read_bytes().splitlines(True)[:-3]))


def swap(root):
    first, second = trials(root)[:2]
    first.rename(root / "aside")
    second.rename(first)
    (root / "aside").rename(second)


def other(root):
    shutil.rmtree(root / "grades")
    shutil.copytree(root.parent / "base2" / "grades", root / "grades", symlinks=True)


CASES = {
    "clean": lambda root: None,
    "drop": drop,
    "forget": forget,
    "swap": swap,
    "wire": lambda root: rewrite(next(trials(root)[0].glob("**/wire.jsonl")), b'"turn":1', b'"turn":2'),
    "extra": lambda root: (trials(root)[0] / "note.txt").write_text("x"),
    "public": lambda root: failing(root / "grades.jsonl"),
    "inner": lambda root: failing(next(root.glob("grades/**/*.jsonl"))),
    "other": other,
    "report": lambda root: rewrite(root / "report.json", b"0", b"1"),
}


def attempt(base, name):
    damaged = base / name
    shutil.copytree(base / "base", damaged, symlinks=True)
    CASES[name](damaged)
    lines = [name]
    for step in ("verify", "report", "grade", "resume"):
        copy = base / f"{name}-{step}"
        shutil.copytree(damaged, copy, symlinks=True)
        code, said = cli("run", copy, *HOST, "--resume") if step == "resume" else cli(step, copy)
        lines.append(f"  {step}: exit {code} {said[:110]}")
        if step == "resume" and code == 0:
            code, said = cli("verify", copy)
            lines.append(f"  verify after resume: exit {code} {said[:110]}")
    return "\n".join(lines)


if __name__ == "__main__":
    base = Path(sys.argv[1]).resolve()
    base.mkdir(exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(make, [base / "base", base / "base2"]))
        print(*pool.map(lambda name: attempt(base, name), sys.argv[2:] or CASES), sep="\n")
