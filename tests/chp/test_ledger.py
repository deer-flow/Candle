"""Audit the ledger against the two inventories, implementation and executable tests."""

import csv
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from candle.chp import define, dialects, plan, records, rules, run, schema

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "lab"
VERDICTS = ("covered", "moved", "dropped", "open")
PROOFS = ("direct", "partial", "none")


@cache
def inventory():
    needs = {}
    for prefix, source, count in [("C", "core", 139), ("R", "runtime", 130)]:
        raw = (LAB / "round1" / f"needs-{source}.md").read_text()
        rows = re.findall(r"^\| ([CR]-\d+) \| (.*?) \| ", raw, re.MULTILINE)
        expected = {f"{prefix}-{i:02d}" for i in range(1, count + 1)}
        assert len(rows) == count and set(dict(rows)) == expected
        needs.update(rows)
    return needs


@cache
def _test_ids_in_tree():
    # Collection also checks parameter IDs, even when pytest runs this file alone.
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "--collect-only", "-q", "--color=no", "-p", "no:cacheprovider", "tests/chp"],
        cwd=ROOT,
        env=dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_ADDOPTS=""),
        timeout=25,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    cases = {line for line in result.stdout.splitlines() if line.startswith("tests/chp/") and "::" in line}
    return cases | {node.partition("[")[0] for node in cases}


def checks(row):
    value = row["check"]
    if value == "none":
        return []
    nodes = value if isinstance(value, list) else [value]
    assert nodes and all(isinstance(node, str) and node in _test_ids_in_tree() for node in nodes), row
    assert len(set(nodes)) == len(nodes), row
    return nodes


def test_proof_receipts():
    # A catch only supports the row and the test that were run together.
    rows = {row["id"]: row for row in json.loads((LAB / "ledger.json").read_bytes())}
    audit = (LAB / "round4/ledger/audit.md").read_text()
    prior = dict(re.findall(r"^\| \[([CR]-\d+)\]\(.*?\) \| \w+ \| (Direct|Partial|No proof|None) \|", audit, re.M))
    assert prior.keys() == rows.keys()
    caught, missed = set(), {}
    for path in (LAB / "round4/ledger/results").glob("*.json"):
        case = json.loads(path.read_bytes())
        if case["clean"]["status"] == 0 and case["mutant"]["status"] == 1:
            caught.update((key, case["node"]) for key in case["ids"])
        else:
            missed[case["key"]] = case["ids"]
    seen, retried = set(), set()
    with (LAB / "round5/ledger/results.tsv").open() as stream:
        for comparison in csv.DictReader(stream, delimiter="\t"):
            edit, node = comparison["edit"], comparison["node"]
            assert edit not in seen and node in _test_ids_in_tree(), comparison
            seen.add(edit)
            assert re.fullmatch(r"[1-9]\d* passed in [\d.]+s", comparison["clean"]), comparison
            assert re.fullmatch(r"[1-9]\d* failed(, \d+ passed)? in [\d.]+s", comparison["edited"]), comparison
            ids = comparison["rows"].split()
            assert ids and (edit not in missed or ids == missed[edit]), comparison
            retried.update(ids)
            for key in ids:
                names = checks(rows[key])
                assert node in names or node.partition("[")[0] in names, comparison
                caught.update((key, name) for name in (node, node.partition("[")[0]))
    assert len(missed) == 54 and missed.keys() <= seen
    for key, row in rows.items():
        before = {"Direct": 2, "Partial": 1, "None": 0, "No proof": 0}[prior[key]]
        if {"direct": 2, "partial": 1, "none": 0}[row["proof"]] > before:
            assert key in retried, row
        if row["proof"] == "direct":
            assert any((key, node) in caught for node in checks(row)), row


@cache
def elements():
    spec = (LAB / "SPEC.md").read_text()
    result = {f"SPEC §{n}" for n in re.findall(r"^## (\d+)\. ", spec, re.MULTILINE)}
    result.update(f"rule.{fn.__name__}" for fn in rules.RULES if f"| `{fn.__name__}` |" in spec)
    for module in (schema, records):
        for name, obj in vars(module).items():
            if isinstance(obj, type) and issubclass(obj, schema.Shape) and obj.__module__ == module.__name__:
                prefix = f"{module.__name__.split('.')[-1]}.{name}"
                result.add(prefix)
                result.update(f"{prefix}.{key}" for key in obj.model_fields)
                result.update(f"{prefix}.{key}" for key, val in vars(obj).items() if isinstance(val, property))
    return result


def validate(rows):
    ids = inventory()
    assert len(rows) == len(ids) == 269
    assert {r["id"] for r in rows} == set(ids)
    for row in rows:
        assert set(row) == {"id", "need", "element", "check", "verdict", "proof", "note"}, row
        assert all(type(v) is str and v.strip() for k, v in row.items() if k != "check"), row
        assert row["need"] == ids[row["id"]] and row["verdict"] in VERDICTS, row
        assert row["proof"] in PROOFS, row
        if row["verdict"] == "covered":
            assert row["proof"] != "none", row
        if row["proof"] == "partial":
            assert re.search(r"\b(?:do not|does not|untested|unverified)\b .+", row["note"]), row
        element = row["element"]
        if element.startswith("src/candle/"):
            path = ROOT / element
            assert ".." not in path.parts and path.is_file() and path.resolve().is_relative_to(ROOT / "src/candle"), row
        else:
            assert element in elements(), row
        if not checks(row):
            assert row["proof"] == "none", row
            if row["verdict"] == "moved":
                assert re.search(r"\b(adapter|launcher|reader)\b", row["note"], re.I), row


def test_ledger():
    rows = json.loads((LAB / "ledger.json").read_bytes())
    validate(rows)
    report = (LAB / "ledger.md").read_text()
    counts = Counter(r["verdict"] for r in rows)
    unchecked = sum(r["check"] == "none" for r in rows)
    print(", ".join(["269 needs", *(f"{counts[v]} {v}" for v in VERDICTS), f"{unchecked} without a check"]))
    for verdict in (*VERDICTS, "Total"):
        by_proof = Counter(row["proof"] for row in rows if verdict in ("Total", row["verdict"]))
        values = [*(by_proof[p] for p in PROOFS), by_proof.total()]
        assert f"| {verdict} | " + " | ".join(map(str, values)) + " |" in report.splitlines()
    assert f"{unchecked} rows have no check" in report
    opened, hardest = report.split("## Open rows\n")[1].split("## Ten hardest calls\n")
    assert set(re.findall(r"^[|] ([CR]-\d+) ", opened, re.MULTILINE)) == {r["id"] for r in rows if r["verdict"] == "open"}
    hard = re.findall(r"^[|] ([CR]-\d+) ", hardest, re.MULTILINE)
    assert len(set(hard)) == len(hard) == 10 and set(hard) <= inventory().keys()


def test_missing_row_and_stale_references_are_rejected():
    rows = json.loads((LAB / "ledger.json").read_bytes())
    good = checks(rows[0])[0]
    with pytest.raises(AssertionError):
        validate(rows[:-1])
    for change in (
        dict(id=rows[1]["id"]),
        dict(need="replaced"),
        dict(element="SPEC §99"),
        dict(element="schema.Message.imaginary"),
        dict(element="rule.imaginary"),
        dict(element="src/candle/chp/missing.py"),
        dict(check="tests/chp/test_library.py::test_missing"),
        dict(check=[]),
        dict(check=[good, "none"]),
        dict(check=[good, good]),
        dict(check=[good, good + "[nonexistent]"]),
        dict(check=[good, "tests/chp/test_library.py::test_missing"]),
        dict(proof="unknown"),
        dict(proof="partial", note="All good."),
        dict(proof="none", verdict="covered", check=good),
        dict(proof="direct", verdict="open", check="none"),
        dict(proof="none", verdict="moved", check="none", note="Moved elsewhere."),
        dict(verdict="covered", check="none"),
    ):
        with pytest.raises(AssertionError):
            validate([rows[0] | change, *rows[1:]])


def test_typed_change_and_single_intervention(tmp_path):
    exp = define.load_experiment(ROOT / "src/candle/chp/library/experiments/smoke.yaml")
    path = tmp_path / "experiment.yaml"
    for invalid in ({"kind": "setting", "lever": "one", "other": "two"}, {"kind": "setting", "revision": "head", "lever": "a"}):
        path.write_text(exp.model_copy(update={"change": invalid}).model_dump_json())
        with pytest.raises(ValueError):
            define.load_experiment(path)
    base = schema.Setting(lever="x", path=("x",), present=False)
    for left, right in [(0, False), (None, False), ([1], [2]), ({"a.b": False}, {"a": {"b": False}})]:
        a, b = [base.model_copy(update={"present": True, "value": v}) for v in (left, right)]
        assert plan._setting(a, b)["leaves"] == ([["x", "a", "b"], ["x", "a.b"]] if isinstance(left, dict) else [["x"]])
    assert plan._setting(base, base.model_copy(update={"present": True}))["leaves"] == [["x"]]
    with pytest.raises(plan.PlanRefused):
        plan._setting(a, a)


def test_effective_assembly_and_primary_gate():
    t, u = schema.ToolDef(name="one"), schema.ToolDef(name="two")
    a, b = schema.Layer(name="a"), schema.Layer(name="b")
    build = schema.Assembly(level="effective", model="agent", tools=(t, u), layers=(a, b))
    other = build.model_copy(update={"native": {"debug": 1}, "tools": (u, t)})
    assert build.fingerprint == other.fingerprint != build.model_copy(update={"layers": (b, a)}).fingerprint
    for actor, expected in (("sub:helper#1", "missing assembly"), ("main", None)):
        gate = run.Gate(build.fingerprint, time.monotonic, time.monotonic() + 3)
        gate.begin(1)
        gate.observe(schema.Fact(k=1, tap="assembly", turn=1, actor=actor, body=other))
        assert gate.admit("main") == expected


def test_unloaded_files_and_settings_receipt():
    files = {"module.py": "1" * 64, "unused.py": "2" * 64}
    changed = {"kind": "source", "files": list(files), "base_sha256": "3" * 64}
    receipt = schema.Loaded(tree_sha256=dialects.digest(files), settings_sha256="4" * 64, files={"module.py": "1" * 64}, unloaded=("unused.py",))
    plan.check_loaded(receipt, files, changed)
    for drift in ({"unloaded": ()}, {"files": {"module.py": "5" * 64}}, {"tree_sha256": "6" * 64}):
        with pytest.raises(plan.PlanRefused):
            plan.check_loaded(receipt.model_copy(update=drift), files, changed)
    preview = schema.Preview(assembly=schema.Assembly(level="effective", model="agent"), loaded=receipt, calls=())
    mismatch = receipt.model_copy(update={"settings_sha256": "7" * 64})
    planned = SimpleNamespace(preview=preview)
    with pytest.raises(plan.PlanRefused, match="settings"):
        plan._compare([planned, SimpleNamespace(preview=preview.model_copy(update={"loaded": mismatch}))], changed)
    trial = SimpleNamespace(plan=SimpleNamespace(changed=changed), source=files, cell=planned)
    run._Trial.loaded(trial, receipt)
    with pytest.raises(run.Refused, match="settings"):
        run._Trial.loaded(trial, mismatch)


def test_version_scope_and_observer_pins():
    tap = schema.Tap(tap="conversation", digest="1" * 64, position="first")
    taps = tuple(schema.Tap(tap=k, digest="0" * 64) for k in ("run.end", "model.answer", "assembly"))
    manifest = schema.Manifest(protocol="chp/1", host="test", version="1", build={}, taps=(*taps, tap), changes=("setting",), roots={}, dialects=(), assembly="effective")
    for delta in ({"params": {"width": 3}}, {"digest": "2" * 64}, {"position": "second"}):
        assert manifest.sha256 != manifest.model_copy(update={"taps": (*taps, tap.model_copy(update=delta))}).sha256
    for delta in ({"protocol": "chp/2"}, {"taps": (*taps, tap, tap)}):
        with pytest.raises(ValidationError):
            schema.Manifest.model_validate_json(manifest.model_copy(update=delta).model_dump_json())
    task = records.Task(id="test", turns=(records.Turn(text="test"),), checks=(records.Check(id="file", type="file_exists", path="work/f"),))
    for extra in ("capability", "extension/1"):
        required = task.model_copy(update={"requires": (extra,)})
        with pytest.raises(plan.PlanRefused, match="requirement"):
            plan.resolve_needs({"test": required}, manifest, "setting")
    without_main = tap.model_copy(update={"scope": ("sub",)})
    with pytest.raises(plan.PlanRefused, match="scope"):
        plan.resolve_needs({"test": task}, manifest.model_copy(update={"taps": (*taps, without_main)}), "setting")


def test_tool_exit_variants_and_omitted_measurements():
    common = dict(edge="leave", response="r", call="c", attempt=1)
    for status in ("returned", "interrupted", "raised"):
        data = schema.ToolBody(**common, outcome=status, exception="ValueError" if status == "raised" else None)
        assert schema.ToolBody.model_validate_json(data.model_dump_json()) == data
    for invalid in (dict(outcome="returned", exception="ValueError"), dict(outcome="raised"), dict(outcome="interrupted", others=1), dict(outcome="raised", exception="Error", arguments=["private"])):
        with pytest.raises(ValidationError):
            schema.ToolBody(**common, **invalid)
    assert schema.Usage().total is None and schema.Usage(total=0).total == 0
    for bad in (-1, True, 0.1, "0", 2**63):
        with pytest.raises(ValidationError):
            schema.Usage(input=bad)


def test_budget_calibration_is_distinct_from_request_estimates():
    measured = schema.BudgetBody(basis="observed", budget=120, protected=0)
    calibrated = schema.BudgetBody(basis="calibrated", budget=120)
    assert measured.basis != calibrated.basis and measured.protected == 0 and calibrated.protected is None
    with pytest.raises(ValidationError):
        schema.BudgetBody(basis="estimated", budget=120)
    request = dialects.Request("openai.chat", "agent", False, (dialects.Message("user", "a"),))
    large = dialects.Request("openai.chat", "agent", False, (dialects.Message("user", "a" * 101),))
    tools = dialects.Request("openai.chat", "agent", False, request.messages, ({"name": "look", "description": "long" * 30},))
    base = dialects.estimate(request, "", ())
    assert base["total_tokens"] == base["input_tokens"] + base["output_tokens"]
    assert base["input_tokens"] < min(dialects.estimate(r, "", ())["input_tokens"] for r in (large, tools))
    assert base["output_tokens"] < dialects.estimate(request, "word" * 50, ())["output_tokens"]
    assert base["output_tokens"] < dialects.estimate(request, "", (dialects.Call("id", "look", {}),))["output_tokens"]


def test_private_grader_change_does_not_change_the_stimulus(tmp_path):
    from test_plan import host, library

    ordered = define.load_experiment(ROOT / "src/candle/chp/library/experiments/compaction-observation.yaml")
    assert [slot.task for slot in plan.schedule(ordered)] == [name for name in ordered.tasks for _ in range(2)]

    definition = library(tmp_path)
    hidden = tmp_path / "tasks/a/hidden"
    hidden.mkdir()
    answer = hidden / "expected"
    answer.write_text("private-one")
    first = plan.plan(definition, host(tmp_path), tmp_path / "first", timeout=4)
    answer.write_text("private-two")
    second = plan.plan(definition, host(tmp_path), tmp_path / "second", timeout=4)
    assert first.input_sha256 == second.input_sha256
    assert first.grader_sha256 != second.grader_sha256
    assert first.cells == second.cells
    assert (tmp_path / "first/staged/tasks/a/hidden/expected").read_text() == "private-one"
    assert first.tasks["a"].turns[0].files == ("now",)
    for cell in first.cells:
        assert "private-one" not in cell.job.model_dump_json()


def test_partial_trial_harvests_all_three_roots(tmp_path):
    from test_plan import host, library

    definition = library(tmp_path)
    fake = tmp_path / "fake.py"
    fake.write_text(
        fake.read_text().replace(
            'if mode=="die": os._exit(5)',
            """if mode=="die":
            Path("work/unfinished").write_text("draft")
            Path("deliver/out").write_text("partial")
            os._exit(5)""",
        )
    )
    root = tmp_path / "archive"
    plan.plan(definition, host(tmp_path), root, timeout=4)
    for record in run.run(root, host(tmp_path, "die"), timeout=4):
        assert record.outcome == "fault" and record.exit_code == 5
        assert record.phase == "turn" and record.problem.code == "infrastructure"
        files = root / "trials/a" / record.slot.arm / "1/files"
        assert (files / "work/unfinished").read_text() == "draft"
        assert (files / "deliver/out").read_text() == "partial"
        assert (files / "inputs/now").read_text() == "A"
        assert not (files / "inputs/later").exists()


def test_quiescence_and_optional_snapshot(tmp_path):
    from trialkit import Kit

    from candle.chp import grade

    k = Kit(tmp_path)
    k.facts.remove(k.fact("thread.final"))
    frames = k.frames()
    finish = frames[-1]["frame"]["ok"]
    finish["taps"]["thread.final"].update(opened=1, lost=1)
    k.write(frames)
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["levels"]["thread.final"]["state"] == "lost" and row["passed"]
    finish["quiescent"] = False
    k.write(frames)
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == "blocked" and row["passed"] is None


def test_transformed_results_share_one_source_occurrence(tmp_path):
    from copy import deepcopy

    from trialkit import Kit

    k = Kit(tmp_path, compact=True)
    actual = k.fact("conversation", 1)
    # Two results from one answer complete in reverse order. One has a
    # different visible digest. Both of its digests still consume one slot.
    parallel = deepcopy(actual)
    other = dialects.digest("second")
    parallel["body"]["message"].update(id="p", call_id="other", sha256=other)
    k.facts.insert(k.facts.index(actual), parallel)
    k.fact("model.answer")["body"]["message"]["calls"].append(dict(id="other", name="look"))
    original = actual["body"]["message"]["sha256"]
    visible = dialects.digest("processed")
    k.fact("tool.visible", 1)["body"]["results"][0]["sha256"] = visible
    removed = k.fact("context.rewrite")["body"]["removed"]
    removed[2:3] = [visible, other]
    k.fact("context.pass")["body"]["removed"] = len(removed)
    assert rules.rewrites(k.write()).fields["sources"] == "agree"
    removed[3] = original
    assert rules.rewrites(k.write()).fields["sources"] == "conflict"
