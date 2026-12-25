# Builder: operations (round 3)

Read `lab/briefs/BUILD.md` and obey it, with one change: files you may edit are listed here. Then read `lab/SPEC.md`, most of all sections 12.1 to 12.3, and `lab/ledger.md`.
Your files: `src/candle/chp/run.py`, `grade.py`, `report.py`, `__main__.py`, `progress.py` (new), and tests `tests/chp/test_{run,grade,report,progress}.py`.

Build section 12.3. Also call what two others build now: `lab/round3/contract-relay.md` tells you how to start a live endpoint; the lead writes `src/candle/chp/place.py` and changes `session.py` himself, so do not edit `session.py`,
and expect `Session(..., place=...)`, `session.attested` and `session.released` (`records.Attested`, `records.Released`). A trial whose place enforces less than `plan.place` is a fault; `released.clean is None` stops the schedule.
`--live` is asked at `run`, never stored as consent in the plan. Interruption: test with a real SIGINT to a real process group while a turn is blocked, and with a second one. Race: a turn's reply and the deadline in the same instant, both orders, with a fake clock.
A crash of the runner (SIGKILL) must leave an archive from which `progress` tells planned, started, recorded and never started; `run --resume` continues only slots never started and never repeats one that started.
Sealed stages: `grades.jsonl`, `report.json`, each with a seal that names the digest of the stage before and of the code that made it; `python -m candle.chp verify DIR` checks the whole chain and that every scheduled slot is accounted for.
The report: cache coverage by position in the pair (first or second), scripted estimates and live counts never in one total, attempts and issues counted apart from scores, publishable probe fields only (`Check.params.publish`).
Rows to close: C-52, C-122, C-124, C-125, C-126, C-131, C-132, C-134, R-39, R-42, R-56, R-58, R-65, R-130. For each, name the test that would fail if the need were broken, or say why it stays open.
Contract notes: `lab/round3/contract-ops.md`. Report: `lab/round3/ops.md`, at most 60 lines.
