# Verify a scripted comparison

[All guides](../../README.md) · [简体中文](../cn/ci.md)

After [setup](quick-start.md), run this in the activated Candle environment. Keep `WORK` private and outside both checkouts. Pin the expected DeerFlow revision independently. The Candle checkout has a different commit ID.

```sh
EXPECTED_HEAD=51d2fd814627161c9a26dc97cc9ebc6af4f3fdc1
WORK=$(mktemp -d)
python -I -m candle.adapters.deerflow.ci --deerflow-root "$CANDLE_DEERFLOW_ROOT" --expected-head "$EXPECTED_HEAD" --include-prompt --archive "$WORK/archive" > "$WORK/summary.json"
cat "$WORK/summary.json"
```

The [verification command](../../adapters/deerflow/ci.py) defaults to CSV delivery and compaction. `--include-prompt` adds a source comparison tied to this historical commit. Supply `--expected-runner-sha256` to pin Candle code independently of the reported version.

- [Report verification](../../core/verification.py) follows the five events from this invocation. It checks their identifiers, frozen grade and byte digests, then loads the matching report.
- The example policy checks a clean target, Candle version and runner digest, task names, complete execution, eligibility, usage, pass counts and deltas. Compaction requires an observed turn-3 event with marker 0 in A and 1 in B and a confirmed zero for the negative case.
- The prompt check requires a reverse patch in A, the original tree in B, the scripted request counts and exactly two `system-stable` failures in A. Four passing trials would fail this check.

An exit code of zero for `pipeline` means the stages completed. Evaluate the returned checks before accepting a change. Pass only reviewed summaries to job logs. Run trusted candidates without secrets, write access or persisted checkout credentials. Keep raw reports, prompts, traces, fixture outputs and archives private.
