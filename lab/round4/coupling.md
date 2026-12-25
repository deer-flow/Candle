# Coupling review of CHP/1

**Two correct tool histories produce conflicts.** A parallel return in completion order can turn a scored trial into an evaluation error. The bundled reference agent also trips the tool rule when its summarizer receives structured history. Two other checks overstate what was verified for child actors and launch settings. The reproductions use a generic host label or the bundled reference agent. A native Claude Code adapter stops at model dialect negotiation.

## Reproduction and limits

Run from the frozen tree. The one import check resolved `candle.__file__` to `/private/tmp/claude-501/s/654335460600/scratchpad/frozen-coupling/src/candle/__init__.py`. Paths beginning `chp/`, `hosts/`, `runtime/` and `core/` below are relative to `src/candle/`.

```sh
ROOT=/private/tmp/claude-501/s/654335460600/scratchpad/frozen-coupling
cd "$ROOT"
coupling_probe() {
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$ROOT/src" TMPDIR="$ROOT/lab/round4/coupling" \
    "$ROOT/.venv/bin/python" -B lab/round4/coupling/probe.py "$@"
}
coupling_probe
```

Each command below selects one case. [probe.py](coupling/probe.py) and [fixtures.py](coupling/fixtures.py) keep temporary files in this directory. `order` and `launch` build synthetic one-turn plans and control frames, use the in-memory scripted endpoint, seal and reload the trials, then call the offline grader. `launch` also calls the report comparator. `scope` uses the same fixture to test one rule. `reference` runs the bundled agent in process with its HTTP transport replaced by `Endpoint.serve` and tests the tool rule alone. Other cases exercise individual functions, schemas or source declarations. No external agent, provider, full CLI session or test suite ran. Runtime behavior of DeerFlow, Codex and Claude Code is **not verified**. High severity below means a wrong assessment or a hard admission barrier. Medium means a restricted class of experiments or a measurement assumption.

## High severity

### 1. Rewrite validation forces result order to equal call order

```text
$ coupling_probe order
== order ==
AB->AB actor=main summary=text tools.visible=agree history=agree conflicts=[] triage=behavior
AB->BA actor=main summary=text tools.visible=agree history=agree conflicts=['rewrites.sources'] triage=eval_error
AB->AB actor=system:compaction summary=text tools.visible=agree history=agree conflicts=[] triage=behavior
rewrite count default/main = 0 all = 1 system = 1 main level = reconciled
AB->AB actor=main summary=roles tools.visible=agree history=agree conflicts=['tools.calls', 'tools.results'] triage=behavior
```

The same answer issued distinct calls A and B. In the second trial both IDs still matched, and the journal, next main request and ordered `removed` list all placed B before A. Only the order of the results changed. The check needs a reconciled `context.rewrite` and counts across actors. This reproduces the parallel case in `lab/round1/skeptic.md:125`. The order contract in `lab/SPEC.md:46-47,96-98,133-134` and `chp/schema.py:41,377-383` permits completion order.

`chp/rules.py:218-237,469-489` replaces a tool result's journal position with its issuing answer and **call offset**. For two results of one answer, `chp/rules.py:524-539` requires increasing offsets. The reversed list therefore fails `sources` even though the history rule agrees. That conflict reaches grading through `chp/rules.py:575-588`, `chp/evidence.py:106-108` and `chp/verdict.py:63-70`. Sequential execution as in `hosts/reference/agent.py:296-301` masks this. Keep the issuer link for identity and causality. Compare sibling results using their journal order, retaining the requirement that each source is used at most once.

### 2. A summary request cannot carry the original tool messages

```text
$ coupling_probe reference
== reference ==
threshold 100 tool carried by ['main', 'main'] tools {'calls': 'agree', 'results': 'agree', 'attempts': 'agree', 'visible': 'agree'}
threshold 5 tool carried by ['main', 'system:compaction'] tools {'calls': 'conflict', 'results': 'conflict', 'attempts': 'agree', 'visible': 'agree'}
```

Both runs completed both turns and consumed the scripted steps. Each lists the inputs, answers, then continues. Lowering the message threshold from 100 to 5 sends the earlier exchange to `system:compaction`. `hosts/reference/agent.py:246-265,291-301` preserves its roles. `chp/rules.py:279-290` requires every carried tool ID to have been issued previously **by the receiving actor**. The only issuer was `main`. This conflates replay of another actor's history with a new execution.

The last row of `coupling_probe order` isolates representation. An ordinary user string carrying the transcript passes. Preserving its roles triggers the two conflicts. That fixture still grades as `behavior` because it asks only for rewrite evidence. Checks depending on the conflicting tool or conversation fields are exposed via `chp/evidence.py:98-115` and `chp/verdict.py:63-70`. A single prompt as assumed by the DeerFlow task in `chp/library/tasks/compaction-single/probe.py:65-88` avoids the failure. Reconcile a carried copy against the original actor, response, call and digest. Do not authorize an arbitrary cross-actor ID match.

### 3. A child answer earns independent evidence without a child comparison

```text
$ coupling_probe scope
== scope ==
honest pair: {'messages': 'agree', 'calls': 'agree'} child level = independent
withhold sub:worker#1 wire from answers only: {'messages': 'agree', 'calls': 'agree'}
withhold main wire from answers only: {'messages': 'conflict', 'calls': 'agree'}
```

This fixture declares `model.answer` for `main` and `sub`. The level is measured on the intact trial. The last two lines project out one actor at a time **only at the input of the answers rule**. No edited trial was regraded. `chp/rules.py:184-205` skips both child reports and child wire entries, consistent with the limited comparison in `lab/SPEC.md:95` and the scopes of `hosts/deerflow/host.py:176-183` and `hosts/codex/__main__.py:134`. But `chp/evidence.py:149-160,176-190` checks declared scope and then promotes an actor using the global comparison. No independent comparison covered that child's `message` as required by `lab/SPEC.md:74-82`. Return per-actor coverage or cap that result at `closed`.

### 4. A changed request fingerprint is an unreliable witness for a launch setting

```text
$ coupling_probe launch
== launch ==
temperature body_changed=True effect=not shown
ephemeral cwd body_changed=True effect=shown
fixed cwd body_changed=False effect=not shown
system vs developer body_changed=True effect=not shown
```

Both arms in each pair passed with `behavior`. The first pair changes the setting and the actual request's `temperature` from 0 to 1. In the next two pairs the launch setting is `idle_timeout`. Only the second pair includes a different session path in each system prompt. The last pair varies the role of the same instruction. `body_changed` compares the archived raw request hashes.

`chp/grade.py:169-171` hashes the ordered actor, turn, normalized request digest and offered tools. `chp/dialects.py:71-87,114,124-128,151-162` omits sampling controls and model selection from that message digest and folds developer into system. `chp/report.py:181-183` credits any fingerprint difference to the launch comparison (`lab/SPEC.md:116`). A different working directory suffices. Codex has launch-specific path handling in `hosts/codex/__main__.py:204-216,231-234,253-255`. This test demonstrates the comparison error with constructed requests. Frequency in Codex is **not verified**. Declare an observable field or marker per intervention and keep unrelated request differences diagnostic. Hashing all raw bytes alone would still count the path change.

### 5. Both execution modes require one of two OpenAI wire formats

```text
$ coupling_probe gateway
== gateway ==
routes {'/responses': 'openai.responses', '/chat/completions': 'openai.chat'}
openai.chat script: ok live: ok
openai.responses script: ok live: ok
anthropic.messages script: dialect: no shared model dialect live: invalid upstream model or dialect
POST: no dialect reads /v1/messages?beta=true
path-only rename: system parts 0 roles/calls [('user', 0, None), ('assistant', 0, None), ('user', 0, None)]
stream: unexpected response event
Model default name scripted
```

The first four rows exercise `plan.dialect` and `relay.check_upstream` directly. `anthropic.messages` is the proposed manifest value. `chp/plan.py:53-57,404-406,413-421` rejects it before preview, with the live check even preceding host discovery. `chp/dialects.py:18-19,124-162` handles the two routes used by `hosts/deerflow/host.py:193` and `hosts/codex/__main__.py:139`. The [Claude Code gateway protocol](https://code.claude.com/docs/en/llm-gateway-protocol) uses Messages. Replacing just the path loses the top-level system instruction, `tool_use` call and `tool_result` link in the sample. Feeding a native opening event to the streaming decoder also fails.

This is a support boundary. A host declaration cannot add parsing, scripted response encoding, stream handling, relay validation or offline replay. See `chp/dialects.py:227-230,368-390`, `chp/endpoint.py:204-208,236-260,341-360`, `chp/relay.py:25,107-111,248-256,282-296` and `chp/archive.py:184-205,244-254`. `Model.name` defaults to `scripted` even on the path that supplies a live relay (`chp/schema.py:201-205`, `chp/plan.py:135`, `chp/run.py:348-352`). A single forced upstream model also cannot preserve model routing. A runner-owned Messages codec must cover all these paths if the original native exchange is to earn independent evidence.

## Medium severity

### 6. Portable settings carry different units, scopes and thresholds

```text
$ coupling_probe levers
== levers ==
Lever fields ['path', 'section']
deerflow/host sandbox.read_file_output_max_chars (16384, 256) host_specific = False
conditions: [{'summarization': {'trigger': {'value': 5}}}, {'summarization': {'trigger': {'value': 100}}}]
codex/__main__ tool_output_token_limit (16384, 256) host_specific = False
conditions: [{'model_auto_compact_token_limit': 11500}, {'model_auto_compact_token_limit': 100000}]
minimal chat 1 16 in 22 total
minimal chat 2 43 in 3410 total
minimal chat 3 3420 in 3422 total
unrelated lever: unsupported: no shared setting lever for the built-in suite. Supply --experiment with a supported change
all levers: tools.output_limit {'control': {'value': 4096}, 'treatment': {'value': 256}}
```

The probe reads the literal `LEVERS` declarations from both adapters, resolves the actual bundled experiment, and calls the setting branch of `plan._stage`. No host ran. `host_specific=False` identifies a named lever, even when the same numbers mean different things.

* `tools.output_limit` sets DeerFlow's **read-file character** cap (`hosts/deerflow/host.py:26-34,85-92,121-125,174`). Codex applies a **tool/function token** limit and lowers a read to `exec_command` (`hosts/codex/__main__.py:40-45,79-91,100-115` and [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)). Reference slices text from tools at `hosts/reference/agent.py:239`. `chp/library/experiments/any-tool-output-limit.yaml:5-8` can compare a tighter setting within each host. Equal numeric doses across hosts are unsupported. Despite the semantic guarantee in `chp/schema.py:85-89`, `chp/define.py:152-173` and `chp/plan.py:185-189,303-306,386-398` have no unit or applicability to check. Step budgets already negotiate units (`chp/plan.py:68-69`).
* `chp/conformance.py:18-24,44-49,76-87` picks the first of output limit, compaction prompt, message trigger or deferred tools. It uses fixed values, inserts one 429 even without a retry capability and scripts history compaction only for a message trigger. A prompt-append-only host needs `--experiment`. The `{messages}` placeholder also appears in `chp/library/experiments/any-compaction-prompt.yaml:5-8`. Codex receives a string override. Interpolation there is **not verified**.
* The **library** sets 5 messages or 11,500 tokens for one compaction, 100 or 100,000 for none. First supported alternative wins (`chp/library/tasks/compact-once/task.yaml:6-9`, `chp/library/tasks/compact-never/task.yaml:6-9`, `chp/define.py:195-211`). With only those user turns and scripted replies, no tools or system prompt, the largest served total is 3,422 despite the padded reply (`chp/library/scripts/compact-once.yaml:1-9`). Thus an agent triggering at 11,500 served tokens per request never reaches it. The probe requires exactly one summary between turns two and three (`chp/library/tasks/compact-once/probe.py:11-20,33-40`). This is a calibration dependency. Actual host overhead is **not verified**.

Declare units, affected tool classes and template semantics. Calibrate thresholds with the chosen tokenizer and baseline context before using a count as a precondition.

### 7. Main, one fixed compactor and one final summary are privileged

```text
$ coupling_probe actors
== actors ==
main ['main', 'main']
compaction ['system:compaction', 'system:compaction']
auxiliary ['system:auxiliary', 'system:auxiliary']
subagent ['sub:worker#1', 'sub:worker#1']
raw id = ('id-a', 'stamped') Fact = actor=string_pattern_mismatch
script main ok
script system:compaction ok
script system:auxiliary the script has no answer for system:auxiliary
script sub:worker#1 the script has no answer for sub:worker#1
system-only rewrite: scope: context.rewrite
main+system rewrite: ok
```

* `chp/endpoint.py:84-110` uses the first successful single-header lookup, optionally extracting one JSON key and applying a fixed map. Missing values fall back to `main`. Two fresh child IDs collapse under a class map. The raw ID alone fails `chp/schema.py:30-31`. The [Claude Code gateway guide](https://code.claude.com/docs/en/llm-gateway-protocol) separates request class, agent type and ID. There is no declarative composition of those fields into `sub:<name>#<instance>`.
* `chp/define.py:241-259` lowers YAML into main steps and one reusable `system:compaction` reply. `Preview.summary` is a boolean. The programmatic player accepts other exact actor keys, but has only a fixed reply for each (`chp/schema.py:508-512`, `chp/endpoint.py:68-72,132-137`). A child with a sequence of steps or a separate auxiliary prompt needs another script track.
* `Need` has no actor and `resolve_needs` requires main scope even for a system-only tap (`chp/records.py:28-31`, `chp/plan.py:60-98`). DeerFlow emits main rewrite/pass facts (`hosts/deerflow/translate.py:120-123,261-264,384,417-421`). Codex advertises both scopes and emits them under `system:compaction` (`hosts/codex/__main__.py:134`, `hosts/codex/translate.py:48,199-200,233-236`). See `coupling_probe order` above. Default `count` yields a reconciled main zero with one system rewrite. That is a valid actor-local zero, unsafe as a trial-wide zero. `chp/evidence.py:229-245` defaults reads to main. `chp/library/tasks/compaction-none/probe.py:9-11,37-41` uses `actor=None` correctly.
* Even allowing multiple calls per pass, `chp/rules.py:469-489,553-588` uses main sources, pairs rewrites and passes by position, counts a literal compactor per turn and checks the last insertion against one main final summary. The `shapes` case below shows a deletion without insertion and a local uncached zero-call pass fail validation (`chp/schema.py:377-388,431-438`). Omitting `calls` still implies at least one call unless cached. Local trimming, concurrent summaries and child histories need explicit rewrite kind, actor and source references.

### 8. Script playback and evidence disagree on retries and message identity

```text
$ coupling_probe replay
== replay ==
stamps a,b,a
script [(1, 1), (2, 1), (3, 1)] view [(1, 1), (2, 1), (1, 2)]
unstamped, offer changes
script [(1, 1), (1, 2)] view [(1, 1), (1, 2)]
unstamped, same body
script [(1, 1), (1, 2)] view [(1, 1), (1, 2)]
scalar -> text part; digest equal True lost before request 2
developer disappears {'history': 'agree'}
estimate {'input_tokens': 1, 'output_tokens': 1, 'total_tokens': 2}
estimate {'input_tokens': 8, 'output_tokens': 1, 'total_tokens': 9}
no tools field / explicit []: False True
```

The tuples are `(step, attempt)` online and `(decision, attempt)` offline. With stamps A,B,A in one turn the player and script rule use only the last key, while the view remembers every stamped decision (`chp/endpoint.py:132-153,254-256`, `chp/rules.py:610-635`, `chp/evidence.py:22-45`). Interleaved retry and sequential third decision therefore receive different explanations. Without stamps a changed tool offer still replays step one because `Request.sha256` only includes messages (`chp/dialects.py:85-87`). DeerFlow can stamp decisions (`hosts/deerflow/observe.py:230-239`). Codex declares actor attribution only (`hosts/codex/__main__.py:139-140`). Use a common grouping algorithm, and expose ambiguous retries as inferred.

Two representations of `go` have equal message digests but different shapes. History reports loss on a scalar-to-text-block switch and accepts disappearance of developer instructions (`chp/dialects.py:35-39,67-74,114`, `chp/rules.py:322-354,425-454`). The scripted estimator counts serialized wrappers at four characters per token and constructs a `name,args,id,type=tool_call` array (`chp/dialects.py:18,165-179`, compare `runtime/scripted_model.py:76,187-194,364-371`). This changes the input estimate from 1 to 8 without a text change. `chp/report.py:75` labels the estimate. Treat it as representation-dependent.

An omitted tool list also yields unknown coverage while an explicit empty list can establish zero (`chp/archive.py:208-221`, `chp/rules.py:114-124`, `chp/verdict.py:97-99`). This matters for a tool allowlist on every request, including a summary such as `hosts/reference/agent.py:154-156`. Decide whether omission means empty separately for each wire format.

### 9. The usage contract expects cache-inclusive input and an explicit wire total

```text
$ coupling_probe units
== units ==
unconverted counts {'input_tokens': 5, 'cache_read_input_tokens': 80, 'cache_creation_input_tokens': 15, 'output_tokens': 7}
literal total 12 complete False invalid cache 1 ratio None
normalized total 107 complete True invalid cache 0 ratio 0.8
```

Synthetic one-response accounting, after parsing, with the same 7 output tokens in both cases. [Anthropic prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) splits input into uncached, cache reads and cache creation. Copying the field called `input_tokens` directly into CHP loses 95 tokens in this example. The second case supplies 100 input tokens on both sides and 107 total. This is a conversion requirement for the proposed codec. The current endpoint rejects Messages before this stage.

`chp/dialects.py:285-299` handles OpenAI aliases. `chp/measure.py:73-78,108-149,157-179` can derive a host total but expects a served total, uses main answers for lead input/cache and aggregates actor classes into lead, sub and middleware costs. `chp/report.py:42-66` checks that cache reads fit within lead input. `chp/relay.py:238-246,291-295` stops a capped live run after unknown usage. Preserve raw cache categories alongside normalized quantities and never assign an aggregate to a child by guesswork.

### 10. Optional-looking fields hide a mandatory catalog and a narrow assembly shape

```text
$ coupling_probe shapes
== shapes ==
empty plan; skills None skill: installed skill names or text differ from the plan
empty plan; skills [] ok
empty plan; skills ['x'] skill: installed skill names or text differ from the plan
header 'description: Review' skill: wrong skill name
header 'name: review' ok
header 'name: review\r' skill: missing skill header or body
text only skill: installed skill trees differ from the plan
with policy ok
provisions in Job/Experiment = True False
deletion only inserted_sha256=missing
local pass calls=greater_than_equal
layer name repeated assembly: expected unique nonempty layers names
reordered tools True []
patch edit ok
patch add 'inputs//dev/null' is not a logical path; it starts with one of inputs, work, deliver
```

`skills []` prints the keys of an explicit empty dictionary. `None` fails even in a setting experiment with zero planned skills. For a nonempty catalog, text digests alone fail without the additional `policies.skill_trees` map (`chp/schema.py:231-250`, `chp/plan.py:368-376,393-395,474-475`, `chp/rules.py:125-130`). DeerFlow builds a catalog and Codex separately records bundled skills (`hosts/deerflow/materials.py:95-135`, `hosts/codex/__main__.py:211-216`). Exact installation is deliberate in `lab/SPEC.md:170-172`. The boundary between bundled and installed needs a definition shared by adapters.

`chp/plan.py:277-296,347-351` demands LF delimiters, a body and a frontmatter name equal to the staged directory. [Claude Code skills](https://code.claude.com/docs/en/skills) can derive the name from the directory, use aliases, resolve nested duplicates and substitute arguments. The description-only fixture is a real format incompatibility. Rewriting it during staging would change the pinned bytes. The CRLF case demonstrates the runner restriction only.

Three other assumptions appear in the same case.

* `Job.provisions` describes runner-supplied stdio MCP tools, but `Experiment` and job construction supply no route to populate it (`chp/schema.py:168-173,191`, `chp/records.py:95-109`, `chp/plan.py:450-461`). Codex sets up its own presentation server (`hosts/codex/__main__.py:195`). DeerFlow refuses provisions (`hosts/deerflow/host.py:75`).
* Layers are ordered but require unique names. Tool order disappears from both fingerprint and diff (`chp/schema.py:237-250`, `chp/plan.py:192-219`). Repeated middleware needs occurrence IDs. A host whose tool ordering changes the prompt cannot expose that difference through this field alone.
* Patch replay edits existing files. The standard new-file diff with `/dev/null` fails (`chp/plan.py:223-242`). `loaded` additionally needs a tree and per-file accounting (`chp/plan.py:379-383`). This fits DeerFlow's imported files (`hosts/deerflow/materials.py:137-158`). The Codex binary declines source changes (`hosts/codex/__main__.py:85-86`).

### 11. A task has one static preview, three roots and an interactive turn loop

```text
$ coupling_probe gate
== gate ==
turn 1 gate ok
turn 2 gate assembly differs from preview
manifest defaults ('interactive',) ('local',) ('files',) kill none
job default interactive lever sections typing.Literal['config', 'context']
three roots ok one root isolation: missing data root
gate before assembly (auxiliary) ok
main at 0.51s of 10s without assembly missing assembly
```

`chp/schema.py:94-111,176-191` supplies the printed defaults. `chp/plan.py:416-421,450-461` requires interactive support and all three logical roots, even for text-only tasks. `chp/run.py:170-181` requires three distinct non-overlapping paths inside the grant. An adapter may supply empty directories. A batch-only host cannot negotiate a batch job.

The second turn changed only the effective prompt digest. `chp/run.py:101-157` matches each turn to the same preview. Codex re-renders the first task text at each turn (`hosts/codex/__main__.py:231-234,253-255`). A host with per-turn dynamic instructions must distinguish a stable launch description from the evolving effective prompt. Only main waits for assembly. The last case uses a simulated clock and shows the 0.5 s grace despite 10 s remaining. Emit assembly before starting any child.

Other fixed limits found by inspection include 16 MiB per frame, 50,000 frames, 64 MiB of session data, 1 s soft-cancel grace, 10 s for translation and a 30 s live timeout cap (`chp/peer.py:36-37`, `chp/session.py:26-29,247-279`, `chp/run.py:365,415,434`). Codex's own stop timer is 5 s and DeerFlow allows a 10 s terminal wait (`hosts/codex/__main__.py:37,276-282`, `hosts/deerflow/host.py:344-349`). Actual cancellation races are **not verified**. These are resource policies, with no evidence that the numerical values were chosen for a specific host.

## Lower severity and unsuccessful attempts

```text
$ coupling_probe names
== names ==
26 modules; raw: ['endpoint.py:88', 'schema.py:111'] non-doc strings: [] host imports: []
codex-cli openai.chat 7 selected
DeerFlow openai.chat 7 selected
d9a722 openai.chat 7 selected
legacy keys: ['runs.json', 'events.jsonl', 'assembly.json', 'state.json', 'observations']
core/plan.py:214 from ..adapters.deerflow.host import config_fields
core/metrics.py:23 TOOL_META_KEY = "deerflow_tool_meta"
core/triage.py:345 state_trace = state_meta.get("deerflow_trace_id") if isinstance(state_meta, Mapping) else None
chp/library/tasks/system-stable-tool-result/task.yaml:11 tool_result_envelope: '"deerflow_tool_meta":'
```

The targeted case-insensitive scan in `coupling/probe.py:190-249` covers host names, framework names, native paths, tool and event strings, and imports in the 26 top-level CHP modules. The only raw matches were an attribution example and an extension example (`chp/endpoint.py:88`, `chp/schema.py:111`). Changing only `Manifest.host` did not alter dialect or selected need count. The label still contributes to manifest identity. The scan has limited coverage of dynamic imports.

The old `core/` still names DeerFlow directly at the printed sites. In CHP, `chp/legacy.py:24-53` recognizes its historical files (`hosts/deerflow/translate.py:350-375,396,430-437`). This is the explicitly ungraded carve-out in `lab/SPEC.md:174-175`. The bundled `system-stable-tool-result` task requires the DeerFlow envelope and a stamped success (`chp/library/tasks/system-stable-tool-result/task.yaml:7-11` and `chp/library/tasks/system-stable-tool-result/probe.py:38-59`). That is a task dependency. I found no corresponding scoring branch keyed by host name.

Other negative controls mattered. Moving an otherwise identical rewrite to the system actor did not break all-actor grading. A text summary did not trigger the carried-ID conflict. An explicit empty catalog, a complete tree policy, an existing-file edit and both supported wire routes all passed. A route rename alone failed to adapt Messages.

## Paper adapter for Claude Code

**Status** — design from the linked public documentation, **not verified** against a running Claude Code binary. No adapter was implemented. The narrow target is a single main conversation, two text turns, no tools or implicit skills, a prompt suffix intervention and scripted text responses. The protocol to implement is `lab/SPEC.md:28-70` and `chp/peer.py:141-174`. Finding 5 blocks even this target today.

### Session design

1. **`hello`** — Pin a specific CLI binary, version, wrapper, event reader and settings by digest. Return constant `chp/1` bytes with `assembly=launch`, `changes=(setting,)`, `dialects=(anthropic.messages,)`, `delivery=none`, `cancel=kill`, three relative roots and no initial intents. Explicitly describe the wrapper's resumable turn loop as `interactive` only if it implements that contract. The underlying `-p` interface is noninteractive. If a task requires an actual terminal or human approvals, refuse it. Allow one config leaf for `--append-system-prompt`. Give `--max-turns` its own agentic-turn unit. Refuse unsupported step units and native settings. See the [CLI reference](https://code.claude.com/docs/en/cli-reference).
2. **`stage`, `preview`** — Decline source and skill interventions, fixed catalogs and provisions in this profile. Construct the exact launch flags, controlled environment and working directory through the same builder used for a trial, without starting inference. Fingerprint stable flags, suffix digest, policies and model alias. Put ephemeral home/session values outside the fingerprint and exclude secrets. Leave unknown effective prompt, tools and layers unset. Return `skills={}` only with a verified empty installed catalog, otherwise refuse. Return the matching empty call lists for each scripted step and `summary=false`. A full launch descriptor cannot certify internal prompts or loading.
3. **`open`, `put`** — Allocate a UUID for the thread and private home, config, temporaries and working directory under the grant, with sibling `inputs`, `work` and `deliver` directories beneath the working directory. Return absolute paths. Preserve runner proxy and place controls. Use only the trial credential. Copy only the current released names from `Grant.drop` to inputs, rejecting unsafe or non-regular entries. Acknowledge empty deliveries too. Keep Claude state across turns within this trial.
4. **`turn`** — Allocate a unique run ID distinct from the thread, emit `assembly`, then start `claude -p --verbose --output-format stream-json --session-id <uuid>` with the user text on stdin. Use `--resume <uuid>` in place of `--session-id` thereafter. Keep child stdout separate from CHP frames. Restrict built-ins with `--tools ""`, deny unattended permission prompts with `--permission-prompts none`, use an empty strict MCP configuration, disable background tasks and reject uncontrolled managed settings, plugins or agents. Use an explicit settings file for evidence hooks in a non-bare profile. Bare mode changes the available hooks and context. Pin and check flag support. See [Run Claude Code programmatically](https://code.claude.com/docs/en/headless), [CLI flags](https://code.claude.com/docs/en/cli-reference) and [environment variables](https://code.claude.com/docs/en/env-vars).
5. **Completion and `cancel`** — Drain child output and hooks through exit within the remaining wall budget. A result can precede additional background activity. Unexpected extra turns invalidate this narrow profile. Emit one `run.end` and matching `TurnEnd` per completed wrapper run, classifying success, execution failure, cancellation, limit and waiting separately. Preserve native error subtype and retry information. A max-turn stop maps to `Stop(kind=limit)`. Advertise soft cancellation only after proving that SIGINT, child shutdown and both CHP replies fit the grace period. SIGTERM can leave no result. See [headless shutdown behavior](https://code.claude.com/docs/en/headless) and [SDK result types](https://code.claude.com/docs/en/agent-sdk/typescript).
6. **`finish`, `translate`** — Record JSONL and hook events under `Grant.native` with run, turn and stable line references. Preserve a deterministic order and the inputs of every replayed fact. Count each watch before observation, send watched facts or register loss, and report malformed or missing observations. Return ordered runs, fact count and digest, tap closures, native file hashes and actual quiescence. Reuse the event reader offline on sealed copies for every fact carrying `src`, with no CLI or model call (`chp/peer.py:95-138`, `chp/schema.py:474-488,532-548`). Leave wire evidence, inventories, clocks, place enforcement and grades to the runner.

### Required wire and evidence adaptations

| Protocol element | Mapping and limits |
|---|---|
| Endpoint, key, live relay | Set `ANTHROPIC_BASE_URL` to the trial origin, avoiding a duplicate `/v1`, and `ANTHROPIC_AUTH_TOKEN` to the trial key for bearer authorization. Route `POST /v1/messages?beta=true` and handle optional `/v1/messages/count_tokens` separately from decisions. Preserve version, beta, retry and streaming semantics. Have the runner supply a supported model alias and upstream auth. The present relay rewrites one model, builds fixed headers and has no Messages route. See [gateway connection](https://code.claude.com/docs/en/llm-gateway-connect) and [gateway compatibility](https://code.claude.com/docs/en/llm-gateway-protocol). |
| Requests, replies, scripts and replay | Parse top-level system blocks, tool `input_schema`, assistant `tool_use` and user `tool_result` blocks, including mixtures of text and multiple results. Preserve block order and provenance. Accumulate streamed text and tool JSON by block index through `message_delta` and `message_stop`. Encode scripted reply IDs and errors in native form. Retain original bytes for replay. CHP's flat roles and one `call_id` per message require an explicit projection (`chp/schema.py:287-305`). Decline unsupported media, thinking and server-side tool flows. See [tool calls](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls) and [streaming](https://platform.claude.com/docs/en/build-with-claude/streaming). |
| Attribution, decisions and retries | On a supporting version enable `CLAUDE_CODE_GATEWAY_HINT_HEADERS=1` for a custom base URL. Map request class `main` to main, `compaction` to `system:compaction` and `auxiliary` separately. Detect and refuse unsupported auxiliary, workflow or child activity. A prompt ID spans decisions. It cannot serve as `x-chp-call`. Retain inferred grouping until decision IDs are available. Child class, type, parent and instance need richer attribution than the static map in finding 7. See [gateway hint headers](https://code.claude.com/docs/en/llm-gateway-protocol). |
| Required `conversation` and `model.answer` | Capture accepted input through `UserPromptSubmit` and available journal events. Track injected content separately. Preserve tool-result IDs, content digests and error flags. Group assistant records by response ID, retaining every distinct block once, preserving call order and hashing canonical arguments. Avoid counting both deltas and completed messages. Emit one logical answer per served response. CLI visibility of every injected item and system answer is **not verified**. Missing mandatory coverage requires loss or refusal. The runner's wire cannot stand in for the host journal. See [hooks](https://code.claude.com/docs/en/hooks) and [SDK usage tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking). |
| `run.end`, `issue`, accounting | Capture provider, retry, denied tool, process and limit events when distinguishable. Deduplicate response IDs. Per-message output usage can be provisional. Result usage covers the main loop, while model aggregates can include children and accumulate across resumes. Apply finding 9 to both sides. Supply only verified per-run amounts and actor totals. Omit unknowns, including on incomplete error results. See [cost and usage](https://code.claude.com/docs/en/agent-sdk/cost-tracking) and [prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching). |
| `model.decision`, `model.request`, `actor`, `tool.raw`, `tool.visible` | Omit in the initial manifest. Parent tool IDs and tool hooks help correlate events. They do not establish a complete pre-wire request, retry sequence, tool-attempt edges or exact result at every transformation. Preserve native observations or versioned `note` extensions for explicitly scoped checks (`lab/SPEC.md:64-65`). See [hook inputs](https://code.claude.com/docs/en/hooks) and [stream output](https://code.claude.com/docs/en/headless). |
| `context.rewrite`, `context.pass`, `context.budget`, `thread.final` | `PostCompact` exposes a trigger and summary. This alone cannot recover the ordered removed digests, kept count, call ownership, applied token budget or authoritative continuation state. Omit these taps, retain the event as a note if requested and refuse checks requiring exact compaction counts or a reconciled zero. See [PostCompact](https://code.claude.com/docs/en/hooks) and `lab/SPEC.md:98,105-106,150-151`. |
| `loaded`, `skill.activation`, intents and `delivery` | No source-load proof for a distributed binary. A selected skill name cannot establish the digest of text supplied after dynamic expansion. For a later file-enabled profile, lower `file.read` to `Read(file_path)` and `file.write` to `Write(file_path,content)` only with verified permissions and paths stable across preview and run. Decline listing, shell and presentation until independently supported. A file in `deliver/` establishes existence only. See [skill behavior](https://code.claude.com/docs/en/skills), [tool input types](https://code.claude.com/docs/en/agent-sdk/typescript) and `lab/SPEC.md:53-57,100`. |

**First acceptance check after adding a runner codec.** Run a custom two-arm experiment changing only a unique suffix marker. Require zero preview traffic, an assembly before each turn, one main response per scripted turn, the expected marker exclusively in each arm's system blocks, prior user and assistant content on resume, no other actor, closed required taps and exact offline retranslation. Compare repeated control trials with the same suffix and fresh working directories to isolate the path effect in finding 4. Until these checks pass, the design supplies no third-host conformance claim.
