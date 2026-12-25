# DeerFlow CHP/1

The adapter re-execs the checkout's backend/.venv interpreter with pinned imports.
I used 2d352bccfb5a362958313ef62a51c8856e8619ff, local files and a loopback Chat Completions endpoint.
The checkout, legacy runtime, core and observer packages were left alone.

```sh
SP=/private/tmp/claude-501/s/654335460600/scratchpad
DF=$SP/deer-flow
HOST="$PWD/.venv/bin/python -m candle.hosts.deerflow --root $DF"
.venv/bin/python -m pytest -q tests/chp/test_deerflow_translate.py
# 9 passed in 0.09s
.venv/bin/python tests/chp/host_deerflow.py --root "$DF" --base "$SP/base" --exercise-skill > /private/tmp/candle-deer-demo.log
```

The log contains both sessions and all 70 facts. Each uses hello and preview, then a fresh
hello, open, put and turn for each input, and finish. Preview sent zero model requests.
The live tool lists, message roles and content digests matched the eight HTTP bodies.
The manual check replays native files and compares both metric implementations and stored grades.

```text
10 archived trials matched
deliver-csv-summary 36 facts 4 requests
compaction-single 34 facts 4 requests
skill activated, 429 retried with same stamp, turn 2 uploaded and cancelled
```

present_files handed off deliver/summary.json. Turn 3 of compaction-single removed four messages,
kept two and made one system:compaction request. SDK retries were off. The request tap observes
ChatOpenAI generation after middleware and tool binding, before provider serialization.
Only assembly streams immediately. Other taps settle at Gateway shutdown.

```sh
for name in smoke compaction-observation system-prompt-stability any-tool-output-limit any-compaction-prompt
do
  out=$(mktemp -d "/private/tmp/chp-deer-$name.XXXXXXXX")
  .venv/bin/python -m candle.chp run "$name" --host "$HOST" --out "$out"
  .venv/bin/python -m candle.chp grade "$out"
done
```

I ran each experiment on a private copy of src/candle to hold the concurrently edited runner fixed.
Smoke printed `Graded 2 trials, 2 scored`. Both delivered and charged 30,395 tokens.
The other four printed `Graded 4 trials, 4 scored` each. Both compaction experiments passed all arms.
Both revert controls failed system stability and both HEAD trials passed. The 256-character read_file
limit exposed 4 of 480 long records and both short records. The high limit exposed all records.
A temporary data-analysis skill experiment passed both arms (5588992b and 460ff987).
Ruff check and format passed. All nine translation tests failed under deliberate in-memory mutations.

`.venv/bin/python -m candle.chp.conformance --host "$HOST" --seconds 60 --out "$out"`
with a fresh output directory gave `behavior  passed=True` for both exchange and history in both arms.
No rule conflicts. Cache reads were unknown. Live and replayed facts agreed across 24 sealed trials,
including the four source trials and their loaded receipts.

Limits and contract issues are detailed in contract-deerflow.md. The original long compact-once
fixture led to two summary calls for one pass and an eval_error. The shorter library fixture passed.
Old rendered hashes survive in notes. The host offers no shell. I did not exercise a real subagent.
Earlier runs exposed shutdown deadlines and concurrent code drift. The host now closes Gateway
and freezes the idle import graph at exit. The completed experiments above exited cleanly.
