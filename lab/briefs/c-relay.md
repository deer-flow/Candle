# Builder: relay (round 3)

Read `lab/briefs/BUILD.md` and obey it, with one change: files you may edit are listed here. Then read `lab/SPEC.md`, most of all section 12.2, and `lab/ledger.md`.
Your files: `src/candle/chp/relay.py` (new), `src/candle/chp/endpoint.py`, `src/candle/chp/dialects.py`, `src/candle/chp/egress.py`, the functions `secrets` and `redact` in `src/candle/chp/seal.py`, and tests `tests/chp/test_relay.py`, `test_endpoint.py`.

Build the live mode: the endpoint relays to `Experiment.model` (`records.Upstream`), both dialects, streaming and not. The host holds only the trial key. The provider's key is looked up by name in the runner's environment at launch.
The relay must not leak the provider's address, key, account headers or error text that repeats them, to the host or the archive. Keep served usage as the provider said it (`usage` absent: `None`, never an estimate).
The ledger row keeps its present shape; add only keys with a clear meaning (`upstream_status`, `requested_model`, `served_model`). `archive._wire` recomputes `served` from the body, so say in your contract note exactly what the verifier must read for a live body.
Scope: `admit`, `attribution`, retries by the host, timeouts, a provider that hangs up in mid stream, one that answers a wrong dialect, redirects (refuse), a proxy in the runner's own environment (ignore), and `max_tokens` of the task budget as a stop before the next forward.
Write the secret rules of 12.2 as functions others can call: `check_settings(job)`, `resolve(names) -> values`, a refusal for short or ambiguous values, and the inventory of what was redacted (names and member paths, no values, no lengths).
Test against a fake provider on loopback only. Never contact a real one. Never read or print a real credential: run your tests with a cleared environment.
Rows to close: C-10, C-11, C-13, C-14, C-102, C-126, C-138, R-07, R-12, R-17. For each, name the test that would fail if the need were broken, or say why it stays open.
The runner's side (`run.py`, `plan.py`, `--live`) belongs to `c-ops`; give it an exact call in `lab/round3/contract-relay.md` early, within your first minutes. Report: `lab/round3/relay.md`, at most 60 lines.
