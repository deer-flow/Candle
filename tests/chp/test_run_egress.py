"""A host that calls outside during a trial: refused, recorded by the runner, and sealed."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from candle.chp import plan, run

CALLER = """
import sys, urllib.request
try:
    urllib.request.urlopen("https://outside.invalid/secret-path", timeout=5)
except OSError:
    pass
sys.argv = ["reference"]
from candle.hosts.reference.__main__ import main
main()
"""


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_outside_traffic_of_both_sessions_is_sealed(tmp_path):
    caller = tmp_path / "caller.py"
    caller.write_text(CALLER)
    host, out = [sys.executable, str(caller)], tmp_path / "out"
    plan.plan("any-tool-output-limit", host, out)
    records = run.run(out, host)
    assert {record.outcome for record in records} == {"completed"}
    for path in sorted(out.glob("trials/*/*/*")):
        found = rows(path / "egress.jsonl")
        assert [(row["method"], row["host"], row["port"]) for row in found] == [("CONNECT", "outside.invalid", 443)] * 2
        assert "secret-path" not in (path / "egress.jsonl").read_text()
        assert "egress.jsonl" in json.loads((path / "seal.json").read_text())["files"]
