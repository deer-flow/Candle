# Fixer: operations (round 5)

Read `lab/briefs/BUILD.md`, `lab/SPEC.md` section 12 and `lab/round4/liar.md`: findings M7, M8, L1, L2 and "Seatbelt recovery". The reproduction is `lab/round4/liar/operations.py`.
Your files: `src/candle/chp/{run,grade,report,progress,session,place,__main__}.py` and their tests in `tests/chp/`. The lead edits `rules.py`, `measure.py`, `evidence.py`, `verdict.py`, `dialects.py`, `endpoint.py`, `relay.py` and `records.py` at the same time; do not touch those.
For a field in `records.py`, write the request to `lab/round5/contract-ops.md` and use what is there.

* M7: every session's release counts, also the translation's. Resume and the end of a schedule read all `places.jsonl` rows of a trial; one with no clean end stops the schedule, also in the same process.
* M8: publish a stage (data and seal) as a whole: write into a temporary directory beside it, sync, then rename. An interrupted publication must not block later stages or verification, and must not be taken for sealed history.
* L1: name in each new grade stage the digests of all stages before it, reports included, so that a report which disappeared is noticed.
* L2: `report` refuses the same altered archive that `verify` refuses, or says in the report that it did not check.
* Seatbelt recovery: the files that identify a sandbox must survive until its end is known. When a release is uncertain, keep the directory and let `reclaim` finish. A place whose files are gone stays unknown; never report it clean.
  You cannot start seatbelt inside your sandbox. Write the tests; the lead runs them.

For each finding, first turn the attacker's case into a test in `tests/chp/` that fails, then fix. Report: `lab/round5/ops.md`, at most 40 lines.
