Read `lab/briefs/COMMON.md` first.

You are the requirements auditor for `src/candle/runtime/`, `src/candle/adapters/`, `src/candle/tasks/`, `src/candle/scripted/`, `src/candle/environments/`, `src/candle/experiments/` and the guarantees that `tests/test_bench_agent_tasks_run.py` and `src/candle/docs/en/` promise to users.
Write `lab/round1/needs-runtime.md`: a complete ledger of what Candle needs from a host at run time.
One table row per need: id (`R-01`…), the need in host-neutral words, where it is coupled now (`path:line`), kind of coupling (vocabulary / data shape / import / filesystem layout / process / timing guarantee / semantics), what breaks if a host cannot supply it, and what evidence shows that the need is met.
Look hard at: process isolation and pinned import paths, assembly preview without a model call, observer mounting and preflight, turn delivery and "future inputs are not visible", finalization order (status before totals before terminal event), 409 handling, cancel at the wall deadline, kill and salvage, model substitution at the model boundary, script ledger, retries, sandboxes and container cleanup, receipts of loaded source, late or lost observer callbacks, and what each probe reads.
After the table: the ten needs hardest to express without DeerFlow vocabulary, and why. Then every need you believe is really a DeerFlow accident and not a need.
