# Builder: catalog and access (round 3)

Read `lab/briefs/BUILD.md` and obey it, with one change: files you may edit are listed here. Then read `lab/SPEC.md`, most of all sections 12.4 and 12.5, and `lab/ledger.md`.
Your files: `src/candle/chp/{define,plan,archive,evidence,rules,view,verdict,measure,conformance}.py`, `src/candle/chp/legacy.py` (new), `src/candle/hosts/{deerflow,reference}/`, `lab/ledger.{json,md}`, and the matching tests in `tests/chp/`.

Build section 12.4 and the diagnosis-only reader of 12.5. Installed skills: compare name and whole tree, not only `SKILL.md`; a host that installs one more skill than planned must be caught, on the reference host with a new fault and on the real DeerFlow.
`Experiment.tools`: a rule over the wire, `unknown` when the dialect gives no list. Assembly differences: a fixed vocabulary (`added`, `removed`, `changed`, by path) in canonical order, names unique, in `Plan.changed`.
`context.pass.calls`: let DeerFlow count its summary calls per pass when its native records allow it, else leave it out. `thread.final`: bind it to the last run by an identity the host's own store has (checkpoint id), as an optional field; propose it in your contract note.
Token partitions of a budgeting counter: a host may state them with the name of its counter; nothing compares them with usage. Legacy: `src/candle/chp/legacy.py` may read files of an old archive, imports nothing from `candle.core`, and has no path to a grade.
Rows to close: C-18, C-28, C-34, C-41, C-66, C-102, C-117, C-135, C-136, R-23. For each, name the test that would fail if the need were broken, or say why it stays open.
You own the ledger file: at the end, read `lab/round3/{relay,ops,place}.md` if they exist and enter their verdicts with their tests; do not close a row without a check. Contract notes: `lab/round3/contract-catalog.md`. Report: `lab/round3/catalog.md`, at most 60 lines.
