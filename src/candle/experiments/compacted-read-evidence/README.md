# Can the summary input still tell whether to retry?

[简体中文](README.zh-CN.md) · [Experiment guide](../../docs/en/experiments.md)

Read a missing log. Then, in a separate trial, successfully read a log
containing the exact missing-file diagnostic. A follow-up asks for a retry
only after a failed read. The first trial needs a retry and the second
does not. An ordinary successful read is the neighboring case.

The [patch](project.patch) uses DeerFlow's existing request-local tool
projection before the normal redaction and serialization steps. It is an
experimental contrast on a pinned revision. Both arms use native file reads
and compaction with the same scripted assistant replies and fixed summary.
This tests the information available **to** the summarizer. It cannot
establish that a model preserves that information or chooses a good action.

## Run from a Candle source checkout

Complete [setup](../../docs/en/quick-start.md) with a clean DeerFlow checkout
at `bb78b6d65010565d93c09bc05d86e3e5fdd68116`. Export its absolute path as
`CANDLE_DEERFLOW_ROOT`. Review the plan for all six tasks before running
the pipeline. Keep the temporary directory private.

```sh
EX=src/candle/experiments/compacted-read-evidence
OUT=$(mktemp -d)
"$CANDLE_DEERFLOW_ROOT/backend/.venv/bin/python" "$EX/prepare.py" "$OUT/case"
uv run --locked candle validate-tasks --experiment "$OUT/case"
uv run --locked candle plan --offline-observers "$OUT/case"
uv run --locked candle pipeline --offline-observers "$OUT/case" --batch pilot --archive "$OUT/archive" --json > "$OUT/pipeline.json"
uv run --locked python "$EX/check.py" "$OUT/archive" "$OUT/pipeline.json"
```

## Read the result

Expect 24 trials, 12 valid pairs, 12 cost pairs and no exclusions. Only
the eight control trials with identical diagnostics should fail, only on
`decision`. The ordinary reads pass in both arms. A failed check or a different
denominator warrants inspection even if the aggregate improves.

- `scenario` checks the actual tool result, thread, source messages and
  compaction. A missed scenario cannot count against either arm.
- `decision` checks the scripted summarizer's input digest against an
  independently constructed table of possible statuses for this closed
  fixture family. The request must match the body and identify the correct
  status uniquely. An unknown serialization fails closed. Review the table
  when changing the pinned template or testing a new encoding.
- `retained` checks the committed summary and current request. Both arms
  save a file handle for the successful literal diagnostic. Only the default
  display case includes it in durable context. The `-hidden` cases disable
  display alone. This additional cue can distinguish histories downstream.

[Preparation](prepare.py) generates self-contained tasks, scripts and
positive and negative fixtures in a new directory. [The probe](probe.py)
never branches on arm. [The policy](check.py) verifies the archived pipeline
and tests the predicted direction separately.
