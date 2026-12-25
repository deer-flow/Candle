"""Run only a row's nominated pytest node, on clean and single-edit private trees."""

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
ROWS = {r["id"]: r for r in json.loads((ROOT / "lab/ledger.json").read_bytes())}
OUT = HERE / "results"
OUT.mkdir(exist_ok=True)
ENTRY = """
import pathlib,sys
src=pathlib.Path(sys.argv.pop(1))
sys.path.insert(0,str(src))
import candle
assert pathlib.Path(candle.__file__).resolve() == src / "candle/__init__.py"
import pytest
sys.exit(pytest.main(sys.argv[1:]))
"""


def check(work, node):
    env = dict(
        os.environ,
        PYTHONDONTWRITEBYTECODE="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        TMPDIR=str(work),
        PYTHONPATH=str(ROOT / "src"),
    )
    args = [
        sys.executable,
        "-B",
        "-c",
        ENTRY,
        str(work / "src"),
        "-p",
        "no:cacheprovider",
        "-q",
        "--tb=short",
        "--color=no",
        "--disable-warnings",
        str(work / node),
    ]
    p = subprocess.run(
        args,
        cwd=work / "src" if "test_progress.py" in node else work,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=43,
    )
    output = p.stdout.replace(str(work), "<private>")
    tail = output.strip().splitlines()[-1]
    if not re.search(r"\d+ (passed|failed)", tail) or re.search("error|skipped|xfailed", tail) or p.returncode not in (0, 1):
        raise RuntimeError(output)
    return {"status": p.returncode, "summary": tail, "output": output}


def cases():
    for path in sorted(HERE.glob("*.tsv")):
        for line in path.read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            key, names, unit, old, new, why = line.split("\t")
            ids = names.split()
            (node,) = {ROWS[i]["check"] for i in ids}
            unit = unit if "/" in unit else "chp/" + unit
            loc = "src/candle/" + unit + ".py"
            raw = (ROOT / loc).read_text()
            if raw.count(old) != 1:
                raise ValueError((key, old, raw.count(old)))
            changed = raw.replace(old, new)
            ast.parse(changed)
            yield dict(
                key=key,
                ids=ids,
                node=node,
                src=loc,
                line=1 + raw[: raw.index(old)].count("\n"),
                old=old,
                new=new,
                change=why,
            )


def main():
    edits = {item["key"]: item for item in cases()}
    if not sys.argv[1:]:
        print("Pass one or more case IDs or a batch prefix ending in *.")
        print(" ".join(edits))
        return
    assert Path.cwd() == ROOT and os.environ["PYTHONPATH"] == str(ROOT / "src")
    assert sys.executable == str(ROOT / ".venv/bin/python")
    keys = [k for arg in sys.argv[1:] for k in edits if (k.startswith(arg[:-1]) if arg.endswith("*") else k == arg)]
    assert keys
    with tempfile.TemporaryDirectory(dir=HERE, prefix="copy-") as tmp:
        work = Path(tmp)
        for directory in ("src", "tests"):
            shutil.copytree(ROOT / directory, work / directory, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copyfile(ROOT / "pyproject.toml", work / "pyproject.toml")
        clean = {}
        for key in keys:
            item = edits[key]
            node = item["node"]
            if node not in clean:
                clean[node] = check(work, node)
                assert clean[node]["status"] == 0, clean[node]
            path = work / item["src"]
            raw = path.read_text()
            try:
                path.write_text(raw.replace(item["old"], item["new"]))
                result = check(work, node)
            finally:
                path.write_text(raw)
            item.update(clean=clean[node], mutant=result)
            (OUT / (key + ".json")).write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n")
            print(key, *item["ids"], clean[node]["summary"], "=>", result["summary"], flush=True)


if __name__ == "__main__":
    main()
