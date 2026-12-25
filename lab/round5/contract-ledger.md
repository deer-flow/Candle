# C-139 · Both selected tool streams can disappear

**Resolved during round 5.** Replaying this example after the source change gives `conflict eval_error None` for both omissions. The regression check is `tests/chp/test_proof_rules.py::test_an_observed_call_cannot_earn_a_zero_count`.

In the earlier `src/candle/chp/rules.py`, `tools()` detected a journal entry with no corresponding leave, then returned `attempts=unknown` when both tool streams were empty. The grader accepted a count of zero at closed level even though the journal and the next wire request contained the result. The fix preserves the conflict when the selected, closed taps contradict the journal. A genuinely unobserved boundary can still be unknown.

Run from the repository root.

```sh
PYTHONPATH=src:tests/chp .venv/bin/python -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from trialkit import Kit, check
from candle.chp import grade, rules

with TemporaryDirectory() as directory:
    probe = b'def check(view):\n    return {"passed": view.count("tool.visible") == 0}\n'
    k = Kit(Path(directory), checks=(check("tool.visible"),), probe=probe)
    for omit in [(), ("tool.visible",), ("tool.raw", "tool.visible")]:
        k.facts = [f for f in k.facts if f["tap"] not in omit]
        trial = k.write()
        row = grade.grade_trial(k.root, k.plan, k.slot)
        print(omit, rules.tools(trial).fields["attempts"], row["triage"], row["passed"])
    assert row["triage"] == "eval_error" and row["passed"] is None
PY
```

Observed before the fix, followed by an AssertionError.

```text
() agree behavior False
('tool.visible',) conflict eval_error None
('tool.raw', 'tool.visible') unknown behavior True
```
