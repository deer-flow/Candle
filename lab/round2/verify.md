# verify · offline CHP/1

All seven modules, seven test files and trialkit.py are in place.
The reader checks membership, raw bytes, plan, schedule and slot before grading.
A recorded host failure retains its seal and diagnostics. An unreadable archive gets a seal conflict.
All 14 rules run on each parsed trial. Grades retain per-field results and levels for each check.
History compares main requests in order across turns, accounting for repeated messages and recorded edits.
Source matching reserves retained copies and stops after 100,000 choices with unknown.
The report separates scored pairs from metered pairs and gives exclusion reasons.

## Checks

```sh
.venv/bin/python -m pytest -q tests/chp/test_{archive,rules,evidence,measure,verdict,grade,report}.py --tb=short
145 passed in 3.49s
```

Every test failed under at least one deliberate in-memory break. I changed rule outcomes,
metrics, request grouping, access checks, pairing, schedule checks, response parsing and imports.
The guard denies socket use and imports outside candle.chp in the Candle package.
Ruff check and format passed on all 15 Python files.

```sh
CHP_SMOKE_ARCHIVE=/private/tmp/chp-deer-smoke.e366d6px \
CHP_SYSTEM_PROMPT_STABILITY_ARCHIVE=/private/tmp/chp-deer-system-prompt-stability.kluhhl1m \
CHP_COMPACTION_OBSERVATION_ARCHIVE=/private/tmp/chp-deer-compaction-observation.o_qhc6uo \
.venv/bin/python -m pytest -q tests/chp/test_{archive,rules,evidence,measure,verdict,grade,report,library,conformance,ledger,deerflow_translate,codex_translate}.py --tb=short
265 passed in 53.76s
```

Those three temporary captures gave 10 behavior grades, five pairs and five cost pairs.
Smoke and compaction passed both arms. Only system-stable failed on each prompt control.
The difference was +100 percentage points on prompt stability.
For old captures I ran the parity helper without starting a host.

```sh
PYTHONPATH=tests/chp .venv/bin/python -c 'from pathlib import Path; from host_deerflow import parity; parity(Path("/private/tmp/claude-501/s/654335460600/scratchpad/base"))'
10 archived trials matched
```

## Limits

- Uncaught mutation in the table, usage-high. Adding 12,345 to a run total clears both floors. There is no independent upper bound.
- A consistent omission across every claim that changes neither wire nor files is invisible. A rewrite after the last request has no next request as a witness.
- An unstamped retry is inferred. A translated fact is a second reading by the same host. A refusal leaves translation unknown.
- Earlier captures without a link between a framed user message and the removed original still conflict. A matching Edit is needed.
- Checks are trusted Python. The View enforces declared reads through its API. It cannot sandbox arbitrary probe code.
- I did not launch either external agent or test live providers. I used offline captures, translation tests and the loopback reference suite.
- See contract-verify.md for field names, note parameters and the missing pin for helpers imported by probes.
