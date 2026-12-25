# tasks

Ported all five tasks and three experiments. Added two portable pairs. Zero checks need a host extension.
Each probe is self-contained so the frozen grader digest covers its code. Task markers hold the native literals.
Two stale hunk headers in the 9171 patch moved one line. Exact replay succeeded and all changed lines match the original patch.

## Checks

These temporary archives were captured offline. I used the adapter builder's smoke and source runs.
For compaction I ran a temporary byte copy of the current source to keep concurrent edits out of the manifest.

```sh
export CHP_SMOKE_ARCHIVE=/private/tmp/chp-deer-smoke.LAgbKJ
export CHP_SYSTEM_PROMPT_STABILITY_ARCHIVE=/private/tmp/chp-deer-system-prompt-stability.kluhhl1m
export CHP_COMPACTION_OBSERVATION_ARCHIVE=/private/tmp/chp-tasks-1d4_ihhh
.venv/bin/python -m pytest -q -s tests/chp/test_{library,ledger}.py --tb=short
# 269 needs, 181 covered, 40 moved, 4 dropped, 44 open, 82 without a check
# 42 passed in 3.79s
.venv/bin/ruff check tests/chp/test_{library,ledger}.py src/candle/chp/library
# All checks passed!
.venv/bin/ruff format --check tests/chp/test_{library,ledger}.py src/candle/chp/library
# 12 files already formatted
```

I also ran all 77 distinct test references and both files together. 191 passed in 26.23s.
Separate in-memory mutations made all 30 library and 12 ledger cases fail.
The three capture tests skip without their respective archive. They do not start hosts.
Against scratchpad/base, all ten grades agree on triage, flags, pass, check order, all 38 check outcomes and field names.
Only paths (logical now) and system digests (actual wire text) differ in check fields. Fresh costs use served usage.
Both controls fail only system-stable. The summary instruction count is 0 then 1. Both inactive trials have zero calls.

## Portable experiments

I ran both through the reference host. The long file went from 480 to 13 visible records, the short file stayed at 2.
Shared captures show 480 to 4 on DeerFlow and 480 to 52 on Codex, with both short cases unchanged.
The long-file treatment intentionally fails completeness. The limits are in each host's native units.
A 20,188-character reply caused a two-call rewrite on DeerFlow. The final shorter script yields one call.
Both arms now show one summary and the right heading on the active task and zero calls with intact history on the neighbour
on the reference host and DeerFlow. The portable check makes a wire claim only.
The Codex wire also shows one and zero, but the active trials have a history conflict.
The environment entry swaps order with the first user message. I kept the conflict visible.
The local sandbox denied /bin/ps at shutdown, blocking both inactive trials. The escalation request failed.
I did not test remote providers, containers or live skills. See ledger.md for the open guarantees.
