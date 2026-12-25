# Operations, round 5

I reproduced each finding with a failing regression before changing the implementation.

- M7. The runner checks every generation before and after sealing. Resume checks recorded and unfinished slots even when reclaim skips a living owner. Regrading checks the sealed ledger. No new record field was needed.
- M8. Each stage gets a sibling temporary directory. Both files and the directory are synced before rename, then the parent is synced. Abandoned temporary directories are ignored.
  The first grade lives in `grades/`, later grades in `stages/00000002/` and up, reports in each version's `report/`. Relative links preserve the previous public filenames. Copies that materialize them must match the committed bytes.
- L1. Each seal lists every earlier seal digest in publication order, including reports published later for an older grade. Verification checks the entire sequence.
- L2. Report and verify share checks for plan bytes, staged inputs, trial layout, evidence, code and stage history. A diagnostic report warns in JSON and text when a trial could not be verified. Verify requires a complete latest pair of stages.
- Seatbelt. An uncertain release keeps the private directory, generation and profile. Reclaim checks the identity and records its clean observation before deletion. Missing or foreign files stay unknown.

The round 4 fixture with the new expectations refused same-process resume with slot 1 untouched, verified v1 after interruption and v2 on retry, and rejected the missing report and changed probe.

## Checks

An initial run overlapped a runner digest and turn inventory change. The invalid JSON fixture now records the same bytes at turn end and final collection. The rerun passed.

```console
$ .venv/bin/python -m pytest -q tests/chp/test_{run,run_egress,progress,session,grade,report,place}.py -k 'not ((seatbelt and not missing_or_foreign) or the_sandbox_keeps or whole_archive_is_closed or place_that_does_not_hold or another_readable_path or child_that_dropped or two_sandboxes or reference_host_works_in_the_sandbox)' --tb=short
122 passed, 9 deselected in 49.61s
$ .venv/bin/python -m pytest -q tests/chp/test_{archive,seal,reference}.py tests/chp/test_conformance.py::test_conformance_command --tb=short
34 passed in 6.46s
$ .venv/bin/ruff check src/candle/chp/{run,grade,report,progress,session,place,__main__}.py tests/chp/test_{run,run_egress,grade,report,progress,session,place}.py
All checks passed!
$ .venv/bin/ruff format --check src/candle/chp/{run,grade,report,progress,session,place,__main__}.py tests/chp/test_{run,run_egress,grade,report,progress,session,place}.py
14 files already formatted
```

No real Seatbelt launch here. The lead can run `.venv/bin/python -m pytest -q tests/chp/test_place.py` outside the sandbox, including `test_unknown_release_keeps_identity_for_reclaim[seatbelt]`.
The process and simulated identity tests cover recovery. No power-loss test or migration of historical archives was attempted.
