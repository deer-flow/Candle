# Round 5 · Ledger checks

**All 54 missed comparisons now fail on the edited source and pass cleanly.** The [71 paired runs](ledger/results.tsv) include 17 extra edits. All eight previously unproved covered rows now have a catch.

| Round | Verdict | Direct | Partial | None | Total |
| --- | --- | ---: | ---: | ---: | ---: |
| Before | covered | 67 | 145 | 8 | 220 |
| Before | moved | 0 | 5 | 36 | 41 |
| Before | dropped | 0 | 0 | 4 | 4 |
| Before | open | 0 | 0 | 4 | 4 |
| Before | Total | 67 | 150 | 52 | 269 |
| After | covered | 101 | 120 | 0 | 221 |
| After | moved | 1 | 5 | 36 | 42 |
| After | dropped | 0 | 0 | 4 | 4 |
| After | open | 0 | 0 | 2 | 2 |
| After | Total | 102 | 125 | 42 | 269 |

Before uses the [round 4 audit](../round4/ledger.md), combining no proof and no named check. The incoming ledger had already moved C-134 to the original reader and marked R-103 covered. Their proofs are none and partial respectively. I changed no verdict.

C-44, C-79, R-15, R-34 and R-35 now have direct evidence. R-38 leaves admission retries untested, R-81 aggregates tool demand and R-105 leaves failed creation and retry untested.
R-35 caught the original disclosure. The updated runner passes the peer inventory and message check. Restoring future text or suppressing uploads fails it.
The [C-139 reproducer](contract-ledger.md) initially scored a false zero when both tool streams vanished. The source fix landed during review. The regression test now rejects that zero.

Run `.venv/bin/python -B lab/round5/ledger/replay.py f02 z01` from the repository root, substituting any edit IDs from the table. Each pair uses a private tree and fresh interpreters. The script checks the import path and rejects collection errors and skips.
The current rendering comparison follows edit chains (i03). Report byte verification moved to the stage reader (i08), and the grade checks release through a helper (i09). A separate generation substitution exercises that helper (z05).

`.venv/bin/python -m pytest -q -rs tests/chp/test_ledger.py tests/chp/test_proof_*.py` gave 62 passed, 1 skipped. Four batches of the other cited nodes gave 251 passed, 10 skipped. Ruff checks and formatting passed.
Seatbelt could not nest for C-53, R-105, R-106 and R-107. I omitted the two Codex shell rehearsal cases for R-103. Its no-shell refusal ran.
No local DeerFlow backend or trusted capture paths were supplied for C-102, R-23 or R-127 through R-129. These seven cases skipped.
