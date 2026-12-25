"""Test whether nearby assertions catch the identical edits missed by the ledger."""

import json
import shutil
import sys
import tempfile
from pathlib import Path

from probe import HERE, OUT, ROOT, cases, check

others = {
    "i01": "deerflow_translate.py::test_final_checkpoint_matches_last_run",
    "i08": "report.py::test_verify_rejects_substitutions",
    "i09": "grade.py::test_regrade_cannot_score_unverified_place",
    "e10": "relay.py::test_short_and_unsafe_values_fail_at_launch",
    "c07": "report.py::test_operations_include_unscored_attempts_and_separate_sources",
    "f09": "ledger.py::test_partial_trial_harvests_all_three_roots",
    "h03": "session.py::test_clock_bounds_write_to_host_that_stops_reading",
}
if __name__ == "__main__":
    index = {e["key"]: e for e in cases()}
    directory = HERE / "alternates"
    directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=HERE, prefix="alternate-") as parent:
        work = Path(parent)
        for name in ("src", "tests"):
            shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copyfile(ROOT / "pyproject.toml", work / "pyproject.toml")
        for key in sys.argv[1:] or others:
            e = index[key]
            assert json.loads((OUT / f"{key}.json").read_text())["mutant"]["status"] == 0
            node = "tests/chp/test_" + others[key]
            path = work / e["src"]
            clean = check(work, node)
            assert clean["status"] == 0
            raw = path.read_text()
            try:
                path.write_text(raw.replace(e["old"], e["new"]))
                mutant = check(work, node)
            finally:
                path.write_text(raw)
            (directory / f"{key}.json").write_text(json.dumps(dict(case=key, node=node, clean=clean, mutant=mutant), indent=2) + "\n")
            print(key, node, clean["summary"], "=>", mutant["summary"], flush=True)
