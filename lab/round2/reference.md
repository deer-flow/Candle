# Reference host and conformance

The synchronous agent speaks Chat Completions over loopback. It keeps one thread, performs real file operations,
retries 429 and 5xx once, and summarizes through a separate model call. Every emitted fact has a journal line.
A fresh process rebuilt the same facts and digest from just that file. The host declares 15 of 18 taps.
It has no source patch loader, sub-agents or extension notes. The bundled skill is `notes`, revisions `v1` and `v2`.
Both skill arms passed and the activation digests matched their staged files.

```text
$ .venv/bin/python -m pytest -q tests/chp/test_reference.py tests/chp/test_conformance.py --tb=short
58 passed in 62.43s (0:01:02)
$ .venv/bin/python -m candle.chp.conformance --host ".venv/bin/python -m candle.hosts.reference" | grep -E '^(exchange/|history/|model.request |context.rewrite |actor |usage |history )'
exchange/control/1  behavior  passed=True
exchange/treatment/1  behavior  passed=True
history/control/1  behavior  passed=True
history/treatment/1  behavior  passed=True
model.request        proved        present=4 independent=4  message structure, tools and attempts
context.rewrite      claimed       none=2 present=2 reconciled=4
actor                lacks         unknown=4
history              agree(history)
usage                agree(input,output,total,calls,main,sub,system)  unknown(cache_read)
$ .venv/bin/python -m candle.chp.conformance --host ".venv/bin/python -m candle.hosts.reference --fault hide-compaction" | grep -E '^(history/|history )'
history/control/1  eval_error  passed=None  history.history
history/treatment/1  eval_error  passed=None  history.history
history              agree(history)  conflict(history)
```

Use `--json` for each trial and field, `--out DIR` to keep the archive, or `--experiment FILE` for other changes.
Without a shared lever the built-in suite reports declared capabilities and a planning refusal.
Ruff check and format passed on all eight Python files. All 58 tests failed under deliberate in-memory mutations.
The table covers 48 switches. 46 produced a problem, conflict or blocked grade. Library stdout went to the log.
**Uncaught** `usage-high` exceeded all usage floors. CHP/1 sets no upper bound on a host's charge.

Both arms passed both portable compaction tasks. Only the lower output limit on the long file failed its
completeness check as expected (13 of 480 records visible). The short file passed in both arms.
The older `compaction-single` probe returned `eval_error` in both arms. It expects one rendered user message,
a different transform name and two kept messages. This agent sends instructions and history separately
and retains one current request. The `compaction-none` neighbour passed.

The wider offline run had 693 passes, 71 skips and one failure in
`test_every_top_level_benchmark_entry_is_runner_code_or_declared_data`. Add `chp` and `hosts` to
`core/materials/harness.py` CODE_ROOTS when allowed. BUILD keeps that file out of scope.
The five static task checks passed. I excluded the Codex host and DeerFlow integration suites that create
Git commits in fixtures. I did not contact a live provider or test a real external agent.
No shape change was needed. I used tokens for `by_actor` as the verifier does, and marked the context budget
unit as messages in the tap. Simultaneous runner edits caused drift refusals during development.
The passing run used a fresh frozen plan with the drift check enabled.
