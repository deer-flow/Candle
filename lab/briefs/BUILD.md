# Building CHP/1: rules for every builder

Goal: one protocol that covers all of Candle's needs, shown on two unrelated real agents (DeerFlow, Codex CLI) and one host that misbehaves on purpose.

Read first, in this order: `lab/SPEC.md`, then `src/candle/chp/{schema,records,view,peer,endpoint,dialects}.py`, then `lab/findings.md`.
These are the contract between builders who work at the same time and cannot see each other. If you need a change in one of these files, do NOT edit it:
write the smallest change and its reason to `lab/round2/contract-<your name>.md`, and go on with the least harmful assumption.
Background when you need it: `lab/round1/needs-core.md` (C-rows), `needs-runtime.md` (R-rows), `design-*.md`, and `skeptic.md` section 3, whose 13 tests are our acceptance target.

Rules
- Edit only the files your brief gives you. Other builders are writing in the same worktree right now. Never run `git` commands that change anything, never commit.
- `src/candle/chp/` imports only the standard library, pydantic, yaml and itself. It never names a host, a host's tool, path, setting or event, and never branches on `Manifest.host`.
- `src/candle/hosts/<x>/` may import `candle.chp` and its own agent. Hosts never import each other. `src/candle/{core,runtime,adapters,tasks,cli}` stay unchanged.
- Everything runs offline. Loopback is allowed; do not contact any other address and never use real credentials.
- Do not weaken a check to make something pass. If a host cannot show something, the answer is a refusal, `unknown` or `eval_error`, and you say so.
- Never invent a fact. A field you did not measure is `None`. Do not derive a host fact from the script, the arm or the expected answer.
- Python 3.12, `uv run --locked` or `.venv/bin/python`; `ruff check` and `ruff format` (line length 240) must pass on your files. Prose in code: short, plain, says why.
- Tests go to `tests/chp/test_<module>.py`. Each test must be able to fail: check that by breaking the code once. The machine has 8 cores and 8 GB of memory: never start more than two real agents at once, and keep your test files fast.
- Stop every process you start. Bound every wait.

End with `lab/round2/<your name>.md`, at most 60 lines: what works and the command that shows it with its real output; what does not work; what you did not check; contract problems.
