# runner

Implemented definition loading, planning, session supervision, execution, redaction, sealing and the four CLI commands.
The runner handles one slot at a time. It compares manifest, staged bytes, plan and online code. It replays exact source hunks and checks skill bodies.
The trial and translation sessions share a monotonic origin. The runner seals both journals, the HTTP ledger, inventories and actual files.
A mismatch refuses the model. Cancellation waits briefly for the 403 to reach the socket and has a separate bound if no request comes.

## Checks run offline

`.venv/bin/python -m pytest -q tests/chp/test_{define,session,plan,run,seal}.py --tb=short`
`40 passed in 18.56s`

I also applied targeted faults in memory with a pytest hook. All 40 failed (18.68s).
Examples include removing journaling, bypassing admission, shifting wire timestamps, dropping translation, corrupting tree identities and suppressing link rejection.
Ruff on all 11 Python files reported `All checks passed!` and `11 files already formatted`.

Using a fresh temporary DIR, I ran

    .venv/bin/python -m candle.chp plan any-tool-output-limit --host "python -m candle.hosts.reference" --out DIR
    .venv/bin/python -m candle.chp run DIR --host "python -m candle.hosts.reference"
    .venv/bin/python -m candle.chp grade DIR
    .venv/bin/python -m candle.chp report DIR --out DIR

    planned 4 trials in DIR
    output-long/control/1 completed
    output-long/treatment/1 completed
    output-short/control/1 completed
    output-short/treatment/1 completed
    Graded 4 trials, 4 scored
    control 2/2 passed
    treatment 1/2 passed
    Treatment difference -50.00 percentage points
    Included 2
      output-long #1  control True, treatment False
      output-short #1  control True, treatment True
    Excluded 0
    Cost pairs 2

The same reference host on any-compaction-prompt scored 4 trials, both arms 2/2.

## Limits and contract

`.venv/bin/python -m pytest -q tests/chp --tb=short` reported `4 failed, 323 passed, 3 skipped in 88.14s`.
All four failures were in test_codex_host.py. The sandbox denied /bin/ps at finish in the separate adapter.
That suite included a fixture creating a temporary Git repository and commit outside this worktree. No project commit was made.
I did not run the real adapters through my CLI. No production credentials or external model were used.
A process group and private home cannot contain an independently detached process or arbitrary writes elsewhere by the same OS user.
Collection rejects links and special files. Source replay supports unified edits of existing files only. Preview refuses even a bare connection.
See contract-runner.md for the remaining contract details, including dependency pins, unloaded files and the plan checksum.
