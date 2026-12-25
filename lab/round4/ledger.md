# Round 4 | Ledger audit

**Eight rows marked covered have no assertion that establishes their central claim.** They are C-44, C-79, R-15, R-34, R-35, R-38, R-81 and R-105. The clearest live discrepancy is R-35. The unchanged runner hands the host both user messages at open. The named test also passes with every upload suppressed.

[Review of all 269 rows](ledger/audit.md) · [Every edit, command and result](ledger/mutations.md) · [Independent observations on 22 missed edits](ledger/witness.txt)

| Ledger verdict | Direct | Partial | No proof | No named check | Total |
|---|---:|---:|---:|---:|---:|
| covered | 67 | 145 | 8 | 0 | 220 |
| moved | 0 | 5 | 1 | 35 | 41 |
| dropped | 0 | 0 | 1 | 3 | 4 |
| open | 0 | 0 | 1 | 3 | 4 |
| Total | 67 | 150 | 11 | 41 | 269 |

I read the 115 distinct test functions named by 228 rows, including their parameters and relevant helpers. **Direct** means the assertions discriminate the principal failure described by the need. **Partial** means at least one useful assertion, with an identified clause, boundary or adverse case left unchecked. **No proof** means the test can succeed without demonstrating the central property at all. These are judgments about the named checks. A test can be useful for another row. The ledger validator checks name membership at `tests/chp/test_ledger.py:63–78`.

I compared **136 distinct single edits** against **78 named tests** in **138 comparisons** covering **170 distinct rows**. Two edits each went to two tests. All clean baselines passed. **84 comparisons caught the edit and 54 missed it.** Of the 170 rows, 102 saw only catches, 58 only misses and 10 both. Of the 220 covered rows, 65 had at least one demonstrated miss. The edits were selected to challenge specific claims. These counts do not estimate a general defect rate.

### Reproduce

Run from the frozen root. The setup below applies to every command in this report and both appendices.

~~~sh
ROOT=/private/tmp/claude-501/s/654335460600/scratchpad/frozen-ledger
PY="$ROOT/.venv/bin/python"
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$ROOT/src"
L=lab/round4/ledger
export TMPDIR="$ROOT/$L"
"$PY" "$L/index.py"
~~~

~~~text
269 rows, 115 named nodes, 228 named mappings
138 comparisons, 136 unique edits, 78 mutated nodes, 170 distinct rows
Caught 84 missed 54 witnesses 22
~~~

I verified the starting import at `$ROOT/src/candle/__init__.py`. Each batch copies `src/`, `tests/` and `pyproject.toml` under `lab/round4/ledger/`. The harness puts the private source first and asserts its import location, starts a fresh interpreter per pytest invocation, and restores the source between edits. Only nominated nodes and the explicit alternate checks below ran. Each command takes case IDs. The [JSON logs](ledger/results/) preserve exact replacements, source lines, node IDs and full outputs. The excerpts below combine test counts with witness observations. Full timings are in the logs. A pass after an edit means the named test missed that edit. The R-35 disclosure was present in the unchanged runner. The other examples demonstrate defects introduced in private copies.

## High severity

### 1. R-34 and R-35 cannot establish turn isolation

The fake task schedules `now=A` and `later=B` in `tests/chp/test_plan.py:114–124`. The check compares four inventories against the same runner's `released` maps in `tests/chp/test_run.py:50–51`. Making `run.py:295` call `put(number, ())` leaves both sides empty. This also limits C-42 and R-46. Running the offline comparison against the schedule separately (`src/candle/chp/rules.py:638–660`) catches the omitted uploads. The nominated test stops before that comparison.

**Unchanged runner.** `src/candle/chp/plan.py:457` builds the full text tuple. `src/candle/chp/run.py:347–353` clears the script but sends those texts at open. The host already has turn two before turn one. Whether the adapter exposes that text to the underlying model early is not verified.

~~~sh
"$PY" "$L/probe.py" f02
"$PY" "$L/witness.py" f02
~~~
~~~text
f02 C-42 R-34 R-35 R-46  1 passed => 1 passed
clean    planned=[["now"],["later"]] sent=[["now"],["later"]] inputs=["later","now"] outcome=completed after_cut_rule=agree
mutant   planned=[["now"],["later"]] sent=[[],[]] inputs=[] outcome=completed after_cut_rule=conflict
both     texts_at_open=["one /inputs","two"]
~~~

Compare the two puts and input hashes against the task and staged bytes. Inspect the open payload for future text and inspect the host's view before every turn.

### 2. R-15 accepts the wrong reason for refusal

`tests/chp/test_ledger.py:136–139` sets clock and deadline to zero and asks only for a non-null refusal. Removing the actor guard at `src/candle/chp/run.py:131` changes the reason to deadline. With time remaining, the broken gate admits main on a delegate's assembly. The witness lists the expired delegate, live delegate and live primary cases in order.

~~~sh
"$PY" "$L/probe.py" a13
"$PY" "$L/witness.py" a13
~~~
~~~text
a13 R-15  1 passed => 1 passed
["missing assembly","missing assembly","admitted"] => ["deadline","admitted","admitted"]
~~~

Give the test time remaining, require the specific missing-assembly reason and include the successful primary control. The same function's fingerprint assertions do catch lost layer ordering for C-26 and R-16.

### 3. A clean 48-case result can conceal changed grades

`tests/chp/test_rules.py:94–112,125–140` changes arithmetic on a nonempty closure, drops a terminal and damages individual attempts. It never drops the closure of an empty selected tap or substitutes the finish run list. Removing those checks in `src/candle/chp/rules.py:50,83` makes the corresponding invalid fixtures score as behavior. The same node misses ignoring arguments and dropping a whole tool boundary at `rules.py:204,272`. The last two observations below are rule fields only.

~~~sh
"$PY" "$L/probe.py" e01 e02 e04 e05
"$PY" "$L/witness.py" e01 e02 e04 e05
~~~
~~~text
e01 C-94       48 passed => 48 passed   missing note closure   [conflict,eval_error] => [agree,behavior]
e02 C-55 R-51  48 passed => 48 passed   foreign Finished.runs [conflict,blocked] => [agree,behavior]
e04 C-83       48 passed => 48 passed   wrong args digest      conflict => agree
e05 C-139      48 passed => 48 passed   all visible facts gone conflict => agree
~~~

Add each omission separately, recompute all unrelated counts and digests, and require its particular conflict. Existing status and sequence controls still discriminate their cases.

### 4. Per-answer costs and caller attribution have no independent assertion

`tests/chp/test_reference.py:83–105` compares replay against live output from the same translator, checks wire actors, and sums run totals. It never inspects answer usage or computes caller-specific metrics. Thus C-79 and R-81 can fail outright. R-30 also misses labeling every emitted fact main. C-81 loses its denominator without affecting `tests/chp/test_measure.py:30–48`.

~~~sh
"$PY" "$L/probe.py" d01 d02 d04 b10
"$PY" "$L/witness.py" d01 d02 b10
~~~
~~~text
d01 C-79  1 passed => 1 passed    answer tokens 13 => missing
d02 R-81  1 passed => 1 passed    primary replies 2 => 3
d04 R-30  1 passed => 1 passed    every fact attributed to main
b10 C-81  5 passed => 5 passed    lead input 57 => 0
~~~

The changes are at `src/candle/hosts/reference/__main__.py:115,299` and `src/candle/chp/measure.py:158,172`. Join every answer to its served request by caller and decision. Exercise main, delegate and system work in the same run and assert the caller counts, inputs and latency independently.

### 5. Offline verification can silently lose protections

C-119 asserts only seal and grader in `tests/chp/test_grade.py:40`. C-132 challenges prior grades in `tests/chp/test_report.py:165–185`. R-109 exercises live cleanup and resume in `tests/chp/test_run.py:163–184`. Their named nodes all survive losing the respective checks at `src/candle/chp/grade.py:91,154` and `src/candle/chp/report.py:323`.

~~~sh
"$PY" "$L/probe.py" c02 i08 i09
"$PY" "$L/witness.py" c02 i08 i09
~~~
~~~text
c02 C-119  1 passed => 1 passed   [plan ID, grade ID] [example,example] => [example,other]
i08 C-132  1 passed => 1 passed   report plus one space "report differs from grades" => accepted
i09 R-109  1 passed => 1 passed   foreign release generation blocked => behavior
~~~

Require the execution ID on the actual grade. Two existing checks below catch the report and release defects independently.

## Medium severity

### 6. Cancellation, ownership and deadlines have different failure modes

C-44 checks the status and RPC sequence without comparing the recorded run to the terminal fact (`tests/chp/test_run.py:75–83`). The R-38 check inspects timestamps and a loose upper bound (`tests/chp/test_run.py:53–57`, `tests/chp/test_plan.py:78–79`). Resetting the allowance sent to the host leaves the outer runner deadline intact, so this result concerns the advertised remaining budget. C-38 and R-55 attempt sequential reuse only. The worker fault test at `tests/chp/test_run.py:86–94` checks categories even if the process exit and phase are replaced by constants.

~~~sh
"$PY" "$L/probe.py" f01 f03 f04
"$PY" "$L/probe.py" f09 f11
"$PY" "$L/witness.py" f01 f03 f04 f09
~~~
~~~text
f01 C-44         1 passed => 1 passed    [status,record,terminal] [cancelled,r1,r1] => [cancelled,null,r1]
f03 C-38 R-55    1 passed => 1 passed    second lock refused => second lock acquired
f04 R-38         1 passed => 1 passed    turn ms [3780,3530] => [4000,4000] in one 4 s run
f09 C-51 R-59    7 passed => 7 passed    [fault,infrastructure,5] => [fault,infrastructure,0]
f11 R-60 C-128   7 passed => 7 passed    every phase reported as hello
~~~

See `src/candle/chp/run.py:329,479,485`, `progress.py:22` and `session.py:231`. Add a deterministic advancing clock, hold the writer lock from a second claimant, and compare the record with the peer's turn, known exit and fault phase.

### 7. A missing presentation, an empty message list and a reused actor track go unnoticed

`tests/chp/test_deerflow_translate.py:118–130` has unequal but nonempty delivery lists. `tests/chp/test_evidence.py:95–107` inspects system text, tools and markers on one caller. Neither check exercises the missing distinctions below. The edited lines are `src/candle/hosts/deerflow/translate.py:260` and `src/candle/chp/evidence.py:32,70`.

~~~sh
"$PY" "$L/probe.py" c11 b19 b20
"$PY" "$L/witness.py" c11 b19 b20
~~~
~~~text
c11 C-59 R-52   1 passed => 1 passed    presented [] => ["deliver/file"] when only produced
b19 C-97 R-83   2 passed => 2 passed    first system decision 1 => 2
b20 C-98 R-84   2 passed => 2 passed    [user,assistant,tool] => []
~~~

Keep a correct produced file with an explicit empty presentation. Interleave two callers and compare all non-system messages against the original request on each attempt.

### 8. The two prompt tasks have separate implementations

`tests/chp/test_library.py:266,300–309` defaults to READ. R-121 names both tasks. Removing the same stamp requirement at line 46 in each of `src/candle/chp/library/tasks/system-stable-{first-durable,tool-result}/probe.py` gives opposite results. R-123 and R-124 also miss a single missing marker condition (`tests/chp/test_library.py:319–340`).

~~~sh
"$PY" "$L/probe.py" g09 g10 g11 g12
~~~
~~~text
g09 R-121  1 passed => 1 passed   listing accepts unstamped results
g10 R-121  1 passed => 1 failed   read accepts unstamped results
g11 R-123  1 passed => 1 passed   ignore durable_context_data
g12 R-124  1 passed => 1 passed   no durable data needed after listing
~~~

Parameterize the negative stamp and order cases over both tasks. Change one durable marker at a time.

### 9. Specific ledger repairs already exist

I ran the identical surviving source edits against the following alternate nodes. All clean controls passed. These results are separate from the 138 nominated comparisons. Retain the original check wherever it proves another clause.

~~~sh
"$PY" "$L/alternates.py" i01 i08 i09 e10 c07 f09 h03
"$PY" "$L/witness.py" i01 e10
~~~

| Row and edit | Alternate under tests/chp | Clean → edited | Independent observation |
|---|---|---|---|
| R-54 [i01](ledger/alternates/i01.json) | `test_deerflow_translate.py:177` | 1 passed → 1 failed | Foreign final thread rejected → foreign checkpoint returned |
| C-132 [i08](ledger/alternates/i08.json) | `test_report.py:189` | 11 passed → 2 failed, 9 passed | Actual report substitution |
| R-109 [i09](ledger/alternates/i09.json) | `test_grade.py:152` | 3 passed → 3 failed | Weaker, unknown and foreign-generation receipts |
| C-14 [e10](ledger/alternates/e10.json) | `test_relay.py:402` | 6 passed → 2 failed, 4 passed | Seven-character credential rejected → accepted |
| C-123 [c07](ledger/alternates/c07.json) | `test_report.py:116` | 1 passed → 1 failed | Scripted estimates mislabeled as provider tokens |
| C-51, R-59 [f09](ledger/alternates/f09.json) | `test_ledger.py:233–254` | 1 passed → 1 failed | The fake exits with 5 |
| C-50, R-57 [h03](ledger/alternates/h03.json) | `test_session.py:81` | 1 passed → 1 failed | Hung writer returns infrastructure instead of deadline |

R-54 is currently mapped to `tests/chp/test_deerflow_translate.py:148–152`, whose sole run has no thread or checkpoint ID. Skipping `checkpoint(snapshot, last)` at `src/candle/hosts/deerflow/translate.py:434` cannot be detected there. The alternate exercises the actual ancestry check.

## Coverage accounting and limits

### Named checks that prove nothing about the central claim

- **Covered** — C-44 (run binding), C-79 (per-answer cost), R-15 (actor gate), R-34 (scheduled bytes), R-35 (turn secrecy), R-38 (shared remaining budget), R-81 (caller metrics), R-105 (one fresh generation owned before creation).
- **Moved** — R-54 (checkpoint ancestry).
- **Open** — C-54. `tests/chp/test_place.py:67–69` correctly expects driver refusal. It demonstrates no actual resource binding.
- **Dropped** — C-88. `tests/chp/test_ledger.py:161–177` checks version, duplicate advertisements and scope. No old provider selection or trust-resolution procedure is exercised.

R-105 is a source judgment only. `tests/chp/test_place.py:141–147` finds an unmarked descendant after launch using the sandbox. It never checks two generations or reads the ownership log before creation (`src/candle/chp/place.py:254–263`). The seatbelt cases R-105 through R-107 and the seatbelt variant of C-53 were not run in the nested sandbox.

~~~sh
sed -n '67,69p;141,147p' tests/chp/test_place.py
sed -n '161,177p' tests/chp/test_ledger.py
~~~
~~~text
with pytest.raises(PlaceError, match="no container driver"):
assert session.close().code == "isolation"
assert (session.released.found, session.released.clean, session.released.by) == (("sleep",), True, "sandbox")
with pytest.raises(plan.PlanRefused, match="scope"):
~~~

### The 41 rows without any check

`"$PY" "$L/index.py"` reports the following `none` rows, grouped here by the ledger's own verdict.

- **Moved** — C-02, C-04, C-06, C-07, C-19, C-47, C-48, C-56, C-57, C-90, C-91, C-111, C-115, C-137, R-01, R-02, R-03, R-10, R-11, R-13, R-19, R-26, R-27, R-28, R-29, R-32, R-33, R-43, R-47, R-49, R-50, R-78, R-92, R-100, R-110.
- **Dropped** — C-100, R-44, R-69.
- **Open** — C-134, R-102, R-103.

### Conditional results

With no `CHP_DEERFLOW_ROOT` or trusted capture paths set, these five references skipped all seven cases. Assertions were reviewed. Live partition, installed catalog and captured parity claims remain **not verified**. [Skip reasons and exact nodes](ledger/conditional.txt).

~~~sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$PY" -B -m pytest -p no:cacheprovider -q -rs $(head -1 "$L/conditional.txt")
~~~
~~~text
C-102, R-23                     4 skipped   tests/chp/test_deerflow_catalog.py:131,17
R-127, R-128, R-129             3 skipped   tests/chp/test_library.py:420
7 skipped in 0.29s
~~~

### Edits that did not get through

~~~sh
"$PY" "$L/probe.py" a05 b08 b23 e03 e06 g01
~~~
~~~text
a05 C-23         1 passed => 1 failed             treating 0 and false as equal
b08 C-80         1 passed => 1 failed             105 instead of 110
b23 C-112 R-96   6 passed => 1 failed, 5 passed   unknown final summary accepted
e03 C-58        48 passed => 1 failed, 47 passed  terminal status disagreement ignored
e06 C-93        48 passed => 3 failed, 45 passed  fact sequence check removed
g01 C-62 R-112   1 passed => 1 failed             rounded-region fixture lost its totals failure
~~~

An initial R-39 run picked up the frozen runner in a subprocess and stopped for runner drift. I discarded that result and ran the progress node from the private source directory. Both clean cases passed, and [both edited cases failed](ledger/results/c10.json) at the active-order assertion in `tests/chp/test_progress.py:112`. The review gives mutation credit only to the corrected run. No full suite, live agent or external model run was used.
