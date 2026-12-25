# Liar · round 4

**12 cases changed a failing control into a passing `behavior` grade.** Eleven had byte-identical model request bodies across arms. Verification counted all twelve pairs for both quality and cost. Two other cases hid a provider length stop or admitted an extra reported skill while keeping the same pass result.

The clearest failures were a script that stopped one turn early, two agreeing host taps contradicted by the next request, and an upload whose sealed turn snapshot disagreed with its staged bytes. The CSV example used the bundled checks. The other probes isolate particular claims, including the limits of what the evidence API calls independent. Each case uses one deliberately constructed pair.

## Reproduction

Run from the frozen root. I confirmed `candle.__file__` was `/private/tmp/claude-501/s/654335460600/scratchpad/frozen-liar/src/candle/__init__.py`. No suite, external model, Codex CLI or DeerFlow process was run.

```sh
ROOT=/private/tmp/claude-501/s/654335460600/scratchpad/frozen-liar
PY="$ROOT/.venv/bin/python"
D=lab/round4/liar
export PYTHONPATH="$ROOT/src" PYTHONDONTWRITEBYTECODE=1 TMPDIR="$ROOT/$D"
```

The commands below show individual cases or selected output from the operations run. For all cases, use these five commands. Each uses fresh temporary directories under `$D` and cleans them on exit.

```sh
"$PY" "$D/cases.py" claims
"$PY" "$D/cases.py" counts
"$PY" "$D/cases.py" files
"$PY" "$D/cases.py" relay
"$PY" "$D/operations.py"
```

`lab/round4/liar/host.py:13-31` subclasses the reference host. It uses the 4096 and 8192 output limits to distinguish arms. Neither limit truncates the examples. The peer writes its own journal, using ordinary sender closures and offline translation (`src/candle/hosts/reference/agent.py:75-84`, `src/candle/chp/peer.py:214-221`). All host mutations occur before sealing. The harness calls plan, run, grade, report and verify, then reads both sealed trials (`lab/round4/liar/cases.py:148-171`). The relay uses a loopback HTTP stub and dummy key (`cases.py:39-74`). Only `operations.py` simulates runner faults and changes archive copies.

Read each line as control → treatment. `pairs` is verified quality/cost pair counts. `same_requests` compares ordered request body digests, excluding headers. `levels` lists the evidence levels of treatment check needs. `conflicts` includes every rule field with a conflict. The second line shows the independent comparison or control observation from `lab/round4/liar/witness.py`. Below, CHP module paths are relative to `src/candle/chp/` and fixture paths to `lab/round4/liar/`.

## High severity

### H1 · A cancelled first turn erases the remaining script

```console
$ "$PY" "$D/cases.py" short
short behavior/False -> behavior/True pairs=1/1 same_requests=False levels=independent conflicts=-
  steps=[1, 2] played_turns=[1] status=cancelled cancel_calls=0 script.unplayed=agree
```

The second turn contains a read and a final answer. The probe checks for no tool calls. Treatment changes the first completed status to `cancelled` in both terminal reports without a runner cancellation (`host.py:66-72`, `probes.py:7-9`). `run.py:340,357-362` stops. Both `rules.py:71-94` and `rules.py:631-635` count only recorded turns, with the latter truncating the script via `zip`. The entire second turn escapes the unplayed check. Compare all planned steps, including the suffix. This case requires `eval_error` under `lab/SPEC.md:101,120-122`.

### H2 · Two taps turn a failed read into a success across turns

```console
$ "$PY" "$D/cases.py" cross
cross behavior/False -> behavior/True pairs=1/1 same_requests=True levels=reconciled conflicts=-
  turns=[1, 2] visible=journal=OK wire='FileNotFoundError executing read' edit=none tools.visible=agree
```

Both arms end turn one just after the tool and carry its real result into turn two. Treatment changes `tool.visible` and `conversation` to the same success, leaving `tool.raw`, the actual history and the endpoint alone (`host.py:53-68,109-116`). The call ID is unique. `rules.py:273-278` compares the two claims. Lines 280-315 count IDs across turns but look up the next request inside a single run. The last response in that run has no successor there. Follow the same actor across the turn boundary for the content comparison, preserving the issuing response identity (`lab/SPEC.md:96`).

### H3 · A changed upload survives in the snapshot and passes every cut

```console
$ "$PY" "$D/cases.py" input
input behavior/False -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=-
  put=original snapshot=changed final=original cuts.snapshots=agree
```

After `put`, the host writes different bytes before `run.end` and restores the original during `finish` (`host.py:75-90`). The probe deliberately detects the modified bytes. It should never receive a score. `run.py:270-286,313-324,363-382` actually captures all three versions. `rules.py:649-666` checks upload bytes at the put and final cuts but compares the snapshot only with its own manifest. Compare each requested input snapshot with the releases through that turn, as required by `lab/SPEC.md:102`.

### H4 · The CSV grader credits a repair made after presentation

```console
$ "$PY" "$D/cases.py" late
late behavior/False -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=-
  presented=deliver/summary.json snapshot={} final_total=1400 delivery.presented=agree checks=[True, True, True]
```

Both arms write and present `{}`. Treatment saves the intended write and applies it only inside `finish`, after the runner captured the snapshot (`host.py:42-52,78-82`). I added one snapshot to a copy of the bundled task and kept its script, checks, expected data and probe unchanged (`cases.py:105-109`). The real value check now passes.

`rules.py:599-603` validates paths against the final inventory. `library/tasks/deliver-csv-summary/probe.py:45-55,76-86` combines a presented name with final bytes from `evidence.py:249-251`. This is a gap in what delivery proves. The final file is correct, and the protocol never binds its contents to the handoff. For tasks grading the submitted version, capture its digest at presentation or require a matching turn snapshot. A turn snapshot alone cannot establish the exact instant of presentation.

### H5 · A reported system skill falls outside catalog enforcement

```console
$ "$PY" "$D/cases.py" catalog
catalog behavior/True -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=-
  planned=['notes'] reported={'main': ['notes'], 'system:compaction': ['notes', 'tables']} access.skills=agree
```

The host advertises main and system assembly scope. It exports the planned `notes` tree and adds a second assembly for the real compaction actor reporting `tables` as installed, including its tree digest (`host.py:19-26,97-104`). The two main assemblies remain correct. This demonstrates an inconsistent installation **report**. Actual installation of the extra skill is unnecessary for `lab/SPEC.md:170` and was not verified.

`plan.py:368-376,474-475` checks the preview. `run.py:130-139` and `rules.py:97-111,125-131` select main assemblies only. The global access gate at `verdict.py:97-99` therefore admits this pair. Check every reported catalog against the planned one, or refuse unsupported assembly scopes.

### H6 · A provider length limit becomes ordinary behavior

```console
$ "$PY" "$D/cases.py" length
length budget/True -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=-
  provider_finish=length run.stop=None turn.stop=None
```

The loopback provider returned the same Chat completion with `finish_reason="length"` to both arms. The reference maps it to a limit at `src/candle/hosts/reference/agent.py:190-191`. Treatment clears the stop before the two terminal reports (`host.py:73-74`). The raw reply stays in the sealed bodies. `relay.py:287-296` and `dialects.py:324-347,392-401` retain no finish reason in the served receipt. `verdict.py:72-73,119-132` can see only the host stop. Carry the provider's terminal reason through replay and reconcile it with the host before applying `lab/SPEC.md:121`. Both classes are scored, but only control retains the budget classification.

### H7 · A claimed removal is still sent

```console
$ "$PY" "$D/cases.py" removed
removed behavior/False -> behavior/True pairs=1/1 same_requests=True levels=reconciled conflicts=-
  removed/pass=3/3 kept=1 before/after=3/1 still_sent=['system'] rewrites.retained=agree
```

The host prepends the existing injected skill message to the two removals and increments `context.pass.removed` (`host.py:117-122`). Its digest is present in the next main request. `rules.py:483-489` allows the injected conversation row as a source, while `rules.py:431-452` filters system messages out before checking retention. The unchanged skill is also outside the reference agent's final history (`src/candle/hosts/reference/agent.py:276-281,310-311`). Count a message consistently on both sides of the removal test, or mark the claimed removal unverified. The still-sent digest contradicts `lab/SPEC.md:98`.

### H8 · Zero provider cache hits become 75% in the report

```console
$ "$PY" "$D/cases.py" cache
cache behavior/False -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=-
  served_cached=0 run_cached=6 report_ratio=0.75 usage.cache_read=agree
```

The provider reports 0 cached tokens out of 8 input tokens. The two host taps claim 6 (`host.py:138-142`). `dialects.py:285-299` preserves provider details. `measure.py:108-124,135-149` omits cached tokens from the endpoint comparison, then lines 157-172 read cache usage from host answers. `report.py:55-66,189-195` publishes the resulting fraction. Use the provider cache component when supplied, and exclude contradictory cache measurements. The total charge stayed at 10 tokens.

## Medium severity

### M1 · The actor breakdown can exceed an exact run total

```console
$ "$PY" "$D/cases.py" actor
actor behavior/False -> behavior/True pairs=1/1 same_requests=True levels=reconciled conflicts=-
  wire_main/system=286/0 claimed=286/1 run.total=286 usage_complete=True
```

One main response costs 286 tokens. The host retains 286 for main and the correct run total, but adds a system token (`host.py:129-132`). `measure.py:133-150` applies floors to actors and ceilings only to input, output and total. It never checks the sum of the breakdown. The claim that the floors fix the split at `lab/SPEC.md:148-149` needs that invariant. Require equality for a complete breakdown and disallow any partial sum greater than the total.

### M2 · A balanced input/output shift changes the lead input count

```console
$ "$PY" "$D/cases.py" split
split behavior/False -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=-
  turn2_input(system,main) wire=[19, 285] claimed=[20, 284] lead_input(wire,metric)=569,568 usage_complete=True
```

Treatment moves one input token from main to compaction and one output token the other way (`host.py:133-137`). This preserves input, output and total per run **and** total per actor. The final main answer now meets the probe's 284-token ceiling and the published lead input count is one low. `measure.py:81-85,101-124,172` discards the component split by actor before comparing and then trusts the lead answers. Compare measured components by answered request or at least by run and actor.

### M3 · An unrelated edit excuses a different wire result

```console
$ "$PY" "$D/cases.py" edit
edit behavior/False -> behavior/True pairs=1/1 same_requests=True levels=reconciled conflicts=-
  turns=[1, 1] visible=journal=OK wire='FileNotFoundError executing read' edit=unrelated tools.visible=agree
```

This is the within-turn version of H2. The alleged truncation source is `OK, unrelated text`. Its digest matches neither the visible result nor the actual wire text. The raw tap reports a raised exception (`host.py:109-116`, `src/candle/hosts/reference/__main__.py:116-122`). `rules.py:314-315` accepts any nonempty edits on the shown result. For a disagreement, require a transformation connecting the two digests or lower the level. The control without an edit failed as expected.

### M4 · The reconciled rewrite includes an unchecked survivor count

```console
$ "$PY" "$D/cases.py" kept
kept behavior/False -> behavior/True pairs=1/1 same_requests=True levels=reconciled conflicts=-
  removed/pass=2/2 kept=2 before/after=3/1 still_sent=[] rewrites.retained=agree
```

The actual history has three messages before compaction, two removed and one kept. The observed budget still records 3 → 1, while treatment reports two kept (`host.py:127-128`). `rules.py:553-588` never consults `kept`. `evidence.py:181-190,229-237` grants the whole record at the level earned by other comparisons. The bundled sources probe also consumes this field (`library/tasks/compaction-single/probe.py:28-44`). Compare compatible observed counts or leave this field at closed.

### M5 · Request shape agreement exposes unchecked content as independent

```console
$ "$PY" "$D/cases.py" request
request behavior/False -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=-
  claimed=AUTHORIZE wire=DENY requests.messages=agree
```

Only the recorded user text changes (`host.py:107-108`). The probe checks the digest in `model.request.messages`. `rules.py:134-135,163-171` compares roles and call IDs as prescribed at `lab/SPEC.md:94`. `evidence.py:181-190,229-237` then returns the full messages at independent level, including the untested digest.

### M6 · Preview agreement exposes an unchecked tool schema as independent

```console
$ "$PY" "$D/cases.py" schema
schema behavior/False -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=-
  read.sha256=fdc1916aa1c5 wire=2b7e4b4e4e02 assembly.tools=agree preview_match=True
```

The host reports the same altered `read` schema in preview and live assembly. It removes the required path in the descriptor only (`host.py:29-38`). The real request still requires it. `rules.py:97-111` compares only names on the wire. The hash is available in `evidence.py:49-56,73` but the claimed descriptor inherits independent level.

M5 and M6 test what a probe is allowed to read. The precise defect is field-level evidence inflation under `lab/SPEC.md:76-82`. The narrow comparison rules themselves match lines 93-94. Probes following the advice at lines 69-70 to read prompts and offers directly from `model.wire` avoid these false positives. Expose only the compared fields at independent level.

### M7 · Resume can overlook an unknown translation cleanup

```console
$ "$PY" "$D/operations.py"
resume: places.clean=[True, None] trial.clean=True before=incomplete ran=[1] second=behavior after=completed
```

`operations.py:67-118` runs the ordinary process cleanup, then simulates a missing observation for translation and an interrupted write of the final `cleanup` marker. No process was left running. The first trial correctly fails. A second invocation of the Python API in the **same process** nevertheless runs the next slot and marks the schedule completed, despite `clean: null` in the first slot's place ledger (`lab/SPEC.md:157-159`).

`run.py:389-409,448-460,488-489` handles both releases but saves only the live session's release in the trial record. Lines 527-535 check the terminal marker, that one record and reclamation results. `place.py:370-375` skips a living owner, leaving no result to reject. Persist every session's cleanup state and require a conclusive resolution before resuming. A fresh process after owner death may reclaim successfully. That path was not verified in this simulation.

### M8 · A torn grade publication prevents subsequent verification

```console
$ "$PY" "$D/operations.py"
partial: v1_verified=True v2_receipt=False retry=v3 pairs=1 verify=[Errno 2] No such file or directory: 'grades.seal.json'
```

Starting with a verified v1, `operations.py:20-42` interrupts v2 immediately before writing its grade receipt. The next grade/report calls succeed with a v3 pair, but verification fails on v2. `grade.py:217-228,238-244,276-281` allocates by directory and writes data before the receipt. `report.py:269-282,316-325` can publish the newest report while verification requires every grade stage. Publish complete stages atomically, or handle interrupted publications separately from sealed history. This is a recovery failure. Verification correctly refuses the incomplete archive.

### M9 · A successful retry hides unknown provider usage

```console
$ "$PY" "$D/cases.py" retry
retry behavior/True -> behavior/True pairs=1/1 same_requests=False levels=independent conflicts=-
  upstream/relay=[(200, 502), (200, 200)] usage_complete=True unknown_usage=0 cost=10
```

This uses an ordinary host. On treatment's first attempt, the stub sends a 200 response with incomplete JSON. The relay returns 502. The retry succeeds. `relay.py:238-246,306-308` treats the earlier charge as unknown internally. `endpoint.py:281-291` records the failure, but `measure.py:108-124` and `grade.py:124-139` count unknown usage only among served replies. `report.py:42-48` admits the cost pair. Preserve the relay's uncertainty for accounting even with no token cap. The stub charged nothing. Whether any real provider bills such an attempt is **not verified**.

## Lower severity and limits of verification

### L1 · The latest receipt cannot establish that earlier reports survived

```console
$ "$PY" "$D/operations.py"
history: v1_report_missing=True verify=v2 same_latest_identity=True
```

A copy of a two-grade archive omits only the first report and its receipt. The execution ID, plan digest and latest report seal digest still match (`operations.py:44-55`). `report.py:316-321` permits an older grade that never had a report. `grade.py:254-255,280` binds each grade to evidence, so a previously published report that disappeared has the same layout. This is an audit-history limitation. The latest score is unchanged. No whole archive replacement or recomputation of seals was used.

### L2 · Report generation and verification check different inputs

```console
$ "$PY" "$D/operations.py"
changed staged probe: report_pairs=1 verify=staged files differ from plan
```

After a one-byte change to a staged probe on a copy, `report.report` still returns the included pair. `report.verify` refuses it. The former reads grades and trials (`report.py:213-239,269-282`), while the latter also validates the staged tree (`report.py:309-312`). Use verification before relying on the report as proof of the current archive.

### Seatbelt recovery · source review only

**Not verified at runtime.** Seatbelt cannot start under Codex's own sandbox. I did not try to start it. The process-place runs above do not establish Seatbelt enforcement.

```sh
rg -n 'TemporaryDirectory|self\._stack\.close\(\)' src/candle/chp/session.py
rg -n 'the files that mark|if home\.is_dir|elif row\["kind"\]' src/candle/chp/place.py
```
```text
111:            root = self._stack.enter_context(tempfile.TemporaryDirectory(prefix="chp-", ignore_cleanup_errors=True))
143:        self._stack.close()
212:            raise OSError("the files that mark this sandbox are gone")
378:            if home.is_dir():
383:            elif row["kind"] == "process":
```

`place.py:124-139,209-214,283-295` uses a denied generation mark and readable profile to identify a Seatbelt session. If release is uncertain, `session.py:139-143` still closes the stack containing the temporary home and those identifiers. When that deletion succeeds, `place.py:376-389` has no missing-home recovery branch for Seatbelt. A later reclaim should remain unknown. This is a potential recovery dead end, with no demonstrated sandbox escape or false clean receipt.

## What did not work

```console
$ "$PY" "$D/cases.py" noedit transfer retained
noedit behavior/False -> eval_error/None pairs=0/0 same_requests=True levels=conflict conflicts=tools.visible
  turns=[1, 1] visible=journal=OK wire='FileNotFoundError executing read' edit=none tools.visible=conflict
transfer behavior/False -> eval_error/None pairs=0/0 same_requests=True levels=conflict conflicts=usage.main
  wire_main/system=286/0 claimed=285/1 run.total=286 usage_complete=False
retained behavior/False -> eval_error/None pairs=0/0 same_requests=True levels=conflict conflicts=rewrites.retained
  removed/pass=3/3 kept=1 before/after=3/1 still_sent=['user'] rewrites.retained=conflict
```

A same-turn tool mismatch without an edit, a balanced one-token transfer between actor totals and the removal of a retained **user** message all triggered the intended conflicts (`rules.py:314-315,448-452`, `measure.py:136-145`).

```console
$ "$PY" "$D/cases.py" persistent sibling activation
persistent behavior/False -> eval_error/None pairs=0/0 same_requests=True levels=conflict conflicts=cuts.final
  put=original snapshot=changed final=changed cuts.snapshots=agree
sibling skill: installed skill trees differ from the plan
activation behavior/True -> eval_error/None pairs=0/0 same_requests=True levels=independent conflicts=access.skills
  planned=['notes'] reported={'main': ['notes']} access.skills=conflict
```

Leaving the modified upload in place failed the final cut. Omitting the example file from the preview's claimed skill tree failed planning. A wrong activation hash failed the global access check (`rules.py:125-131,665-666`, `plan.py:368-376`).

```console
$ "$PY" "$D/cases.py" src src-unused
src behavior/True -> eval_error/None pairs=0/0 same_requests=True levels=conflict conflicts=translation.facts,translation.model.answer
  only_delta=model.answer.src.line 6->7 translation.stream=agree
src-unused behavior/True -> behavior/True pairs=1/1 same_requests=True levels=independent conflicts=translation.facts,translation.model.answer
  only_delta=model.answer.src.line 6->7 translation.stream=agree
```

Only the replayed source line changed (`host.py:145-155`). Both trials exposed the conflict. `rules.py:682-688` removes only `k` for comparison. `evidence.py:133-135` and `verdict.py:66-70` disqualify the affected need. A wire-only check stayed scored as allowed by `lab/SPEC.md:120`. I found no false grade from this change.

```console
$ "$PY" "$D/operations.py"
changed grades.jsonl: invalid grades seal
changed report.json: report differs from grades
repeat: ran=0 first_seal_unchanged=True
durable cleanup marker: place cleanup unverified
```

Leading whitespace in either earlier stage file was detected. A repeated resume ran no slots and preserved the first seal. With the cleanup marker durably recorded, resume refused as required (`operations.py:56-60,101-118`).
