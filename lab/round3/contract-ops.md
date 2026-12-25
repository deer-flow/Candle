# Operations contract, round 3

## Launch

- The planner pins the public upstream address as `"sha256:" + dialects.digest(url)`, selects the live dialect and uses the default host model name. It sets `Plan.source` and `Plan.place`. The runner repeats the settings and dialect checks and instantiates the endpoint per contract-relay.
- For a live archive, supply the original URL through `CHP_UPSTREAM_URL` or `run(..., upstream_url=...)`. The combined YAML run command reads the original URL from that file. Only `run --live` or `run(..., live=True)` authorizes a launch, including a resume. Neither planning nor progress holds consent.
- Trial and translation use `Session(..., place=plan.experiment.place)` and `place.weaker`. See contract-place and contract-decisions. An unknown release halts scheduling. A killed runner's places are reclaimed by `run --resume` or `reclaim DIR`. Session compares the read timestamp to the deadline. The runner allows cleanup grace.
- After exit, each key in the bound job's material is checked against its staged tree. Checks that read native have level observed. `Check.params.publish` is a list of dotted paths from the probe's fields. A public leaf is a number, boolean or null.

## Archive

- One writer locks plan.json. Each progress.jsonl line carries plan_sha256 and an event. A started or recorded event names a full slot. An ended event carries the stop reason. Reserve and fsync before launch, record after sealing. Ignore a torn last line. Resume checks for trial directories lacking a start and repairs the seal-to-notification gap.
- `progress DIR` returns counts, active slot, pending and never-started schedule orders and state. Neither grading nor verification reads the journal. Interrupt exits 130 after preservation.
- First grade and report live beside plan.json. The next pair lives in stages/00000002, then stages/00000003, etc. Grade always allocates a new version. Report selects the latest by default. Give a particular grades.jsonl path to select that version.
- grades.seal.json binds the grade bytes, code and digest of {plan_sha256, trials}, where trials holds ordered trial seal byte digests. report.seal.json binds report.json, code and the exact grade seal byte digest. Both carry execution, plan and version. Missing trials get diagnostic eval_error rows and cannot pass verification.
- `verify DIR` checks staged inputs, all scheduled trials, grades and reports against the installed rules, and reproduces report bytes without executing probes. Optional `--execution-id`, `--plan-sha256` and `--report-seal-sha256` pin expected identities. Hashes alone do not authenticate a wholly replaced directory. Verification fails closed on evaluator drift.
