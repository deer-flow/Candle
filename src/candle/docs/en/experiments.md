# Design an A/B test

[All guides](../../README.md) · [简体中文](../cn/experiments.md)

Start with a question that can have a wrong answer. For example, does enabling
subagents change the tools assembled for the lead while preserving CSV delivery?
Choose a task that can expose the change. To test delegation itself, require a
real subagent call and its result.

## Choose a starting point

Open a name for its YAML or the next column for instructions. Use the ordinary
CLI for native evidence. Use the test adapter for model requests and compactions.
All examples use a scripted model. The last column gives **passing trials** out
of the valid pair count for each arm, in control / treatment order.

| Experiment | Entry and requirements | Pairs | A / B |
| --- | --- | ---: | ---: |
| [`smoke`](../../experiments/smoke.yaml) | [ordinary](quick-start.md) | 1 | 1 / 1 |
| [`compaction-observation`](../../experiments/compaction-observation.yaml) | [observer](compaction.md) | 2 | 2 / 2 |
| [`system-prompt-stability`](../../experiments/system-prompt-stability.yaml) | [observer, clean Harness](middleware.md) | 2 | 0 / 2 |

The three experiments select five tasks. `smoke` uses `deliver-csv-summary`.
The compaction pair is `compaction-single` and `compaction-none`.
The source comparison uses `system-stable-tool-result` and `system-stable-first-durable`.
Only that comparison restores an old bug. Check that both A failures are
`system-stable`. The same totals from another failure do not confirm the fix.

Use a **YAML file** to reuse installed tasks with a different setting. For new
inputs, checks or model responses, pass a [**directory**](tasks.md) with its
own `experiment.yaml`, `tasks/` and `scripted/`. Keep specialized regressions
with the code or PR that owns the behavior. Promote a task into the shared
catalog only when it catches a distinct failure that other changes can reuse.

## Check a question

After [setup](quick-start.md), run this optional check before Plan. It reads
the merged settings, script and evidence requirements. It runs no probe,
patch, container, Gateway or model. Plan and Pipeline keep their existing
behavior. Save the JSON and declarations with your review if needed.

```sh
candle check-design compaction-observation --offline-observers --json
```

Expect `PASS` and two `zero_only` notes for the negative control. The
[companion file](../../experiments/designs/compaction-observation.yaml)
compares the template marker on one task and observes a confirmed zero on
the other. To try a different question on those inputs, save this as
`question.yaml` and append `--design question.yaml` to the command.

```yaml
version: 1
factor: summarization.summary_prompt
tasks:
  compaction-single: {intent: compare, metric: 'count:compactions'}
  compaction-none: {intent: observe, metric: no-compaction.compactions}
```

Expect `FAIL` with `fixed_outcome`. Every eligible pair on the first task
already has exactly one event per arm. For a count comparison, admit all
confirmed counts including zero. Incomplete evidence must remain unscored.

- A directory uses `design.yaml`, a standalone `demo.yaml` uses `demo.design.yaml`,
  and bundled cases use [designs](../../experiments/designs). An explicit
  `--design` wins. Cover every selected task exactly once.
- `factor` is one effective configuration path or `context.key` after the
  task and arm merges. A list counts as one setting. Choose `whole` for a
  joint intervention, source patch or Skill comparison. Plan separately
  verifies resolved variables, materials and assemblies.
- A metric names a check verdict, `check-id.report_field`, or the confirmed
  count above. `compare` needs room for a difference in eligible pairs.
  `observe` allows a fixed control or calibration. The goals `model:choice`,
  `model:answer`, `model:summary` and `model:provider` require live behavior.
  Scripted responses cannot establish it.
- Optional `conditions: [scenario]` requests exclusion on a missed check.
  A regular check can count a miss as failure. Optional `events: [middleware:skill_activation]`
  asks for an explicit event check. Review any Python or external acceptance
  policy separately. Event presence alone says nothing about ordering.
- For a calibrated request budget, add
  `match_calibration: {context_window: window, max_tokens: reserve}` to the
  task's question. This checks both arms' merged model settings against
  integer fields in `hidden/calibration.json`. A mismatch fails even if
  both arms use the same wrong window. A saved budget calibration without
  a binding needs review. Verify the actual token split during the run.
- For a task requiring compaction evidence, review its probe and add
  [eligibility.yaml](../../tasks/compaction-single/eligibility.yaml) beside
  `task.yaml`. Bind `grader_sha256` to the corresponding `graders` entry in
  the JSON. Set `compactions` to the required count or `any`. Identify a
  reported count with `count_field`. The digest detects drift. The author
  remains responsible for the declaration.

Opt into `message_model: plain-chat-v1` only for text-only scripts with at
most one initial system message, one user message and one reply per turn,
no extra messages, replay, forced compaction or alternate trigger. Before
reply t the count is at most 2t. Six messages in three turns cannot reach
seven. Reaching the bound does not guarantee a compaction.

When the grader needs exactly one event and the threshold fits before
the last turn, `early_trigger` asks for a pilot. A second event could
exclude the trial. The bound does not model retention after compaction.
For a zero-event control, check the bound or verify the receipt in a pilot.

`PASS` covers these static checks only. `FAIL` identifies a contradiction
under the declared assumptions. `UNKNOWN` calls for review, including absent
questions, changed graders and unsupported message models. A description
alone supplies no question. Always check observed coverage and acceptance.

## Run your first change

Complete [setup](quick-start.md) and stay in the Candle root. This creates a
private YAML and leaves the shipped definitions unchanged. Inspect the
preview before running the last line.

```sh
CASE=$(mktemp -d)
cat > "$CASE/context-toggle.yaml" <<'YAML'
name: context-toggle
declared_lever: context.subagent_enabled
model:
  name: scripted
  display_name: Scripted
  use: candle.scripted_model:ScriptedChatModel
  model: scripted
trials: 1
tasks: [deliver-csv-summary]
arms:
  control: {context: {subagent_enabled: false}}
  treatment: {context: {subagent_enabled: true}}
YAML
candle plan "$CASE/context-toggle.yaml"
candle pipeline "$CASE/context-toggle.yaml" --batch pilot --archive "$CASE/archive"
```

The preview should show `false` and `true`, distinct fingerprints and changes
including `SubagentLimitMiddleware` and the task tool. Open
`$CASE/archive/index.md`. Both arms should deliver the same correct file and
contribute one pair. The script prescribed the actions.

## Change one variable

| Intended change | What to edit | What to verify |
| --- | --- | --- |
| Config setting | `arms.<arm>.config` with nested keys, e.g. `tool_search.enabled` in [smoke](../../experiments/smoke.yaml) | Name the path without a `config.` prefix. Verify the resolved values and descriptor difference |
| Per-run context | `arms.<arm>.context`, with a `context.` lever as above | Confirm policy, middleware and available tools |
| Harness logic | [One baseline with a patch per arm](middleware.md) | Check the actual changed modules, loads and behavior |
| Public Skill | [Two local revisions of one body](skills.md) | Confirm the reviewed files and activation |
| Fixed Skill catalog | `controls.skills` with the same pinned entries in both arms | Confirm the installed catalog and keep activation as a separate check |

For configuration, write nested mappings. A literal key containing a dot is
one key. Both arms may share fixed overrides. Changes outside the declared
path or across config and context together are rejected. Two references
that resolve to the same value cannot establish a change. A setting such
as a retry delay may leave assembly identical, which also fails this policy.

`controls.skills` is shared by both arms and is staged before assembly. Pin every entry to a full Git commit. The runner rejects duplicate names, catalog drift and a descriptor that exposes a different enabled-skill list. Use this control when the Skill should be held constant while another lever changes. Use `skill_content` when the Skill body itself is the treatment.

Plan applies the arm overrides after task settings. Review the effective
model, behavior and `descriptor_diff` for each task. A task can pin its own
model. [Runner-owned settings](../../core/config.py) include stores, journal,
environment, memory, title generation, tool approval, extensions and logging.
Use approved file tools and reviewed model implementations. See
[isolation](operations.md) for the credential rules.

## Decide the comparison before execution

1. Write the expected change, a case that triggers it and a neighboring case
   that should stay unchanged. Use the same checks for both arms.
2. Pick a shared environment and budget. An experiment-level `budget` replaces
   the task budget. `trials` is the number of repetitions **per task and arm**.
   Two tasks with two repetitions produce four pairs and eight trials.
3. Freeze required evidence. A failed scenario precondition disqualifies
   the pair. A real behavior failure remains a score. Define expected
   failures and minimum coverage in your CI policy before reading results.
4. Plan orders tasks within each repetition. A runs first on odd repetitions
   and B on even ones. One repetition always starts with A. Batch labels
   `smoke`, `pilot` and `formal` do not change the model, order or sample size.

Use [a frozen archive plan](archive.md) if you need to run exactly the preview
you approved. Ordinary preview and `pipeline` each create their own plan.

---

[Task authoring](tasks.md) · [Middleware patches](middleware.md) · [Compaction](compaction.md) · [CI integration](ci.md)
