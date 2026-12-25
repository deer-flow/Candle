# CHP/1, the Candle Host Protocol

Status: draft 1. `src/candle/chp/{schema,peer,dialects,endpoint}.py` are normative for shapes; this file is normative for meaning.
Where they disagree, that is a bug: report it, do not work around it.

## 1. Idea

1. A host is another process. Candle sends it calls and reads its facts. Candle never imports it, reads its config or matches its log text.
2. A fact is a claim made from a *tap*: a named place with a stated limit on what can be seen there.
3. Candle has taps of its own that no host can forge: the model endpoint (`model.wire`), the directories (`files`), the process (`process`).
4. The plan fixes which taps are used and what each check needs before any arm runs. A host that lacks one is refused then, not excused later.
5. A conclusion is computed offline from sealed bytes. A host never sends a verdict, a completeness bit, a fingerprint or a grade.

## 2. Roles and trust

| Role | Owns | Trusted for |
|---|---|---|
| Runner (`candle.chp`) | plan, clock, directories, endpoint, seal, verdict | everything it saw itself |
| Endpoint (runner) | model traffic, script, served usage | what arrived and what was served |
| Host adapter (`candle.hosts.<x>`, own process) | the agent, its config, its journal | nothing beyond its claim; it may lie, crash, hang |
| Verifier (runner code, offline) | views, rules, metrics | a function of sealed bytes |

Limit, stated once: a host that lies consistently in every channel, and whose lie changes nothing at the endpoint or in the directories, cannot be caught.
Every number therefore carries its *level* (section 6), and a check that needs more than the evidence has is an evaluation error.

## 3. Session

`hello` → any of: (`stage`) | (`preview`) | (`open` → (`put` → `turn`)* → `finish`) | (`translate`) → end of input.
One session does one job. A session has a fresh process, home and environment. Frames, strictness and size limits: `peer.py`.

| Call | Args | Reply | Rule |
|---|---|---|---|
| `hello` | `{}` | `Manifest` | Same bytes in every session of a plan; a difference is drift. |
| `stage` | `change`, `grant` | `Staged` | Exports a pinned source tree or skill. The runner hashes it, compares arms itself and copies it. |
| `preview` | `job`, `model`, `grant` | `Preview` | Builds through the run's own construction path. The endpoint counts zero requests or the plan is refused. |
| `open` | `job`, `model`, `grant` | `Opened` | One thread. The three data directories lie inside `grant.home`. |
| `put` | `turn`, `names` | `Put` | Called for every turn, also with no names. The runner inventories `inputs` before and after. |
| `turn` | `turn`, `text` | `TurnEnd` | `ms` is what is left of the whole trial's budget. |
| `cancel` | `{}` | `{}` | Only while `turn` is open. `turn` still replies. A host with `cancel: kill` is killed instead. |
| `finish` | `{}` | `Finished` | After it no fact may come. |
| `translate` | `native` | `Finished` | Offline. Sends the facts that carry `src` again, from the sealed files alone. |

**The gate.** The endpoint holds the first main-actor request of each turn until an `assembly` fact of that turn has arrived whose fingerprint is the
one previewed for this task and arm. A wrong or missing one gets a 403, the turn is cancelled and the trial is `blocked`. No host cooperation is needed.

**Identity.** `turn` is the runner's number. `run` is the host's own id, unique in the trial. `actor` is `main`, `sub:<name>#<instance>` or `system:<role>`.
A tool attempt is `(run, actor, response, call, attempt)`. Provider call ids repeat; `response` tells them apart.

**Stamps on the wire.** A host that can, sends `x-chp-call` (one value per decision, equal on its retries) and `x-chp-actor` with a model request.
A host that cannot, declares `attribution` rules over headers it already sends. Without a stamp, equal consecutive requests count as attempts of one
decision and the view says `grouping: inferred`.

**Paths.** Logical paths start with `inputs/`, `work/` or `deliver/`. Texts and script arguments write `{inputs}`, `{work}`, `{deliver}`; the runner
replaces them from `Manifest.roots`. A host reports logical paths only.

**Scripts** name tool *intents*, not tools: `file.read {path}`, `file.write {path, content}`, `file.list {path}`, `shell {command}`, `deliver {paths}`.
`preview` lowers each to native calls, which the plan freezes. Both arms must lower alike.

## 4. Taps

`schema.TAPS` is the closed list with the limit of each. `run.end`, `assembly`, `model.answer` and `conversation` are required of every host; the rest are capabilities.
A tap in `Job.taps` that the manifest lacks is refused at plan time. A host reports an occasion it could not observe with `lose`, never by silence.

Extensions: `Manifest.extensions` lists namespaced names such as `deerflow.artifacts/1`. A task may `require` one; plan refuses hosts without it.
Extension data travels as `note` facts under that name. No runner code reads it; only the check that asked for it.

## 5. What the runner computes from the wire

From `wire.jsonl` and `bodies/`, for each request: actor, decision and attempt, system text and digest, messages, tool names and schema digests, marker counts,
served usage. This is the *request of record*. A host's `model.request` is a second opinion about it. Checks about prompts and offered tools read the wire.

## 6. Levels

| Level | Earned when |
|---|---|
| `observed` | a well-formed fact exists. Supports "at least this". |
| `closed` | the session finished, `Finished.facts`/`facts_sha256` match what arrived, and for the tap `opened == written + lost`, `lost == 0`, `written` = facts received. Supports "exactly this many were reported". |
| `reconciled` | closed, and a rule of section 7 compared it with another tap and found no conflict in the fields used. |
| `independent` | the compared tap is the runner's own. |

View states: `unasked`, `unknown` (no tap), `lost` (gap, unfinished), `conflict` (field-wise), `present`, `none`. `none` and any count need the level the check declared.
Levels and conflicts are per *field*: a request tap may agree on messages and conflict on tools.

## 7. Rules

Each returns `{rule, fields: {name: agree | conflict | unknown}, detail}`. All run on every trial, whatever was asked.

| Rule | Compares | Conflict when |
|---|---|---|
| `seal` | every member with the seal | any difference: nothing is graded |
| `stream` | `k`, `facts`, `facts_sha256`, closures with frames received | hole, repeat, count or digest differ |
| `runs` | `run.end`, `TurnEnd`, `Finished.runs` | not exactly one per turn, or status differs |
| `assembly` | each turn's assembly with the preview; tool names with the wire | fingerprint differs; a tool offered on the wire is not assembled (the reverse is reported, not a conflict) |
| `requests` | `model.request` with the wire, by `x-chp-call`, else order | per field: messages (count, roles, call ids), tools, attempts |
| `answers` | `model.answer` with what was served, main and system actors | an answer never served; a served answer not reported |
| `tools` | calls served ↔ `conversation` tool messages ↔ `tool.raw`/`tool.visible` ↔ the next wire request | result for a call never issued; two results for one attempt; visible digest and wire text disagree without an `Edit` |
| `history` | successive main requests on the wire within and across turns | a message vanished and no `context.rewrite` or `Edit` explains it |
| `rewrites` | `context.rewrite` ↔ `context.pass` ↔ wire (`system:compaction` requests, vanished messages) ↔ `thread.final` | counts differ; a removed message is still sent; a removed digest was never in the conversation; the last inserted digest is not the final summary |
| `usage` | per run: `run.end` ↔ sum of `model.answer` ↔ sum served | below either floor in any component |
| `delivery` | `presented` ↔ the runner's inventory | a presented file does not exist |
| `script` | the endpoint's ledger | a fault, or an unplayed step: the trial is an `eval_error`, not a behavior |
| `cuts` | inventories and snapshots of each turn | a file visible before its turn; bytes that differ from the staged ones |
| `translation` | live facts that carry `src` ↔ `translate` of the sealed native files | any difference |

**Zero rewrites** at `reconciled` needs: tap closed with 0, 0 passes, `summary_known` and no summary, every run completed without a stop, and the wire history intact.
The last one is the runner's own, so "no message disappeared from what the model saw" is `independent`; "the host made no internal rewrite" stays `reconciled`.

## 8. Interventions

* **setting**: arms differ in typed leaves under one path, in one section. Lists are leaves. `0`, `false`, `null` and absent differ. A semantic lever
  (`context.compaction.prompt`) resolves through `Manifest.levers`, so one experiment runs on many hosts. Previewed fingerprints must differ.
* **source**: one pinned base tree, changed by a patch in one arm. The runner replays the patch, and requires equal settings and dependencies. Fingerprints may coincide.
  `loaded` must show the arm's files; a changed file that no import reached is listed in `unloaded`.
* **skill**: one skill, two revisions, only the body of `SKILL.md` differs. The assembly may differ only in that skill's digest. Activation carries the text's digest.

`assembly: launch` means the host can show only what it was started with. Then a setting must also be seen to have an effect at the endpoint, or the report says `effect: not shown`.

## 9. Outcome

Order: seal or stream conflict, or a rule conflict in a field a check uses → `eval_error`; host fault, isolation, gate, no `run.end`, provider or infrastructure cause, `waiting` → `blocked`;
script fault or unplayed step, failed precondition, a check that raised → `eval_error`; wall, limit stop or tokens over the cap → `budget`; else `behavior`.
Only `behavior` and `budget` are scored. A pair counts when both arms are. A cost pair also needs `usage` without conflict in both.

## 10. Trial directory

`trial.json`, `frames.jsonl` (every frame both ways with its monotonic arrival), `wire.jsonl`, `bodies/<sha>`, `cuts/<turn>-{before,after,end}.json`,
`snapshots/<turn>/…`, `files/{inputs,work,deliver}/…`, `native/…`, `host.log`, `seal.json` (last, over all others).
Beside the trials: `plan.json`, `staged/`. Secrets are replaced by their `$NAME` before the seal; a replaced graded byte makes the trial unscored.

## 11. Decisions on the builders' questions

* **Clock.** One monotonic origin, the start of the trial. `wire.jsonl` `at` is seconds from it; `Arrival.at_ms` and turn times are milliseconds from it.
* **Order.** `k` orders facts of one tap. Between taps only `turn`, `src` lines and named references order anything: a host may buffer facts until its turn or its shutdown ends.
  Only `assembly` must arrive live, before the run's first model request.
* **Retranslation.** After `finish`, before the seal, the runner starts a second session, calls `translate` on a private copy of `native/`, and seals its frames as
  `translate.jsonl`. A host that refuses leaves the rule `unknown`.
* **Layout.** `staged/tasks/<id>/`, `staged/scripts/<id>.yaml`, `trials/<task>/<arm>/<rep>/` with decimal `rep`; reps and turns count from 1.
* **Needs.** A need that a check names is required. The runner also selects every other tap the host has, for diagnosis; what the host lacks goes to `Plan.unmet`.
* **Conditions** name semantic levers only. The change may also name a dotted path of one host; such an experiment runs on that host alone, and `Plan.changed` says so.
* `context.compaction.at_messages` turns compaction on at that many messages and keeps the current request. `at_tokens` counts tokens as the endpoint serves them.
* A skill digest is SHA-256 of the UTF-8 text of `SKILL.md`. File digests are of raw bytes.
* A patch path may carry a common prefix, which the runner strips the same way for both arms.
* **Outside traffic.** `egress` is a runner-owned observation: a refusing proxy named in the session's proxy variables, sealed as `egress.jsonl` (time, method, host, port).
  An adapter passes the variables on to its agent. An entry proves an attempt. No entry proves nothing, because a program may ignore the variables.
* **History.** The rule fails in two ways and its detail says which. `lost`: a message left the context without a declared rewrite or edit. `moved`: every message is there in another
  order and no rewrite was declared between the two requests. A host may write its injected context anew in another place when it compacts (Codex does), so a new order inside a
  declared rewrite is no conflict.
* **Usage has a ceiling too.** The endpoint is the only source of model answers, so a run cannot cost more than all answers served in its turn. `input`, `output` or `total` of a `run.end`
  above that is a conflict, like one below the floor. With the floors per actor this also fixes the split. A host that cannot count usage reports none; the field is then `unknown`.
* **A pass may take several model calls.** `context.pass.calls` counts them. When a host does not count, more served summary calls than passes in that turn is `unknown`; fewer is a conflict,
  and so is a summary call in a turn without a pass.

## 12. Draft 2: the 44 needs draft 1 left open

Draft 1 speaks only about a host's session. The open needs lie around it. Three of the four answers below belong to the runner, so no adapter changes for them.

**12.1 Place.** The runner decides where a host runs (`Experiment.place`), one place and one set of limits for all tasks and both arms. `Attested` is read from the running place, never copied from the request:
it lists only what is `enforced`. `process` enforces nothing. Preview runs in the same kind of place, so a missing capability shows before a trial. Ownership is written to `places.jsonl` before a place is created,
and `Released` is made by looking for what the place owned. `clean: null` stops the schedule. A later command can reclaim what a killed runner left, by generation, never by name.
A host inside a place is told so (`CHP_PLACE=<comma separated enforced>`), because sandboxes do not nest: an agent may then turn its own off.

**12.2 Live models.** The endpoint is the only model a host can reach, also with a real provider: the runner relays (`Experiment.model`). The host keeps the trial key and never learns the provider, its address or its key.
So there is no list of clients to authorize: what the relay does not forward does not happen, and other addresses are refused (place) or recorded (egress). A live run needs `--live` each time. The wire record holds
the provider's usage and `source` marks every total. Values are looked up by name in the runner, at launch, only there. A `$NAME` anywhere in a job's settings is refused. A secret shorter than 8 characters is refused.

**12.3 Operations.** `progress.jsonl` beside `trials/`: one line when a slot starts, one when its record is sealed, one when the schedule ends, each flushed to disk. It is for people and for recovery, never for a grade.
planned, started, recorded and never started are told apart from it. An interruption ends the running trial through the normal way (cancel, finish, release, seal) and then stops; a second one kills. When a turn's end and the deadline race,
the reply that arrived first counts. `grades.jsonl` and `report.json` are sealed too, each naming the digest of the stage before and the digest of the rules that made it; re-grading writes a new stage and never replaces one.

**12.4 Catalog and access.** `Experiment.skills` is exported at its revision, whole trees, and what the host reports as installed must equal it exactly: nothing more, nothing less. `Experiment.tools` is checked on the wire.
Upload names are NFC, unequal after case folding, without control characters, at most 200 bytes. A probe may read sealed `native/` files after it declares `native` in `Check.needs`; its result then has level `observed`.
A probe may name fields that a report can publish; all others are counted, not shown.

**12.5 Outside the protocol, on purpose.** Archives made before CHP are read by the reader that made them. An importer would have to invent the wire record. `chp/legacy` translates their native files into facts for diagnosis only, marked
`unplanned`, and never yields a grade.

## 13. What the attack round changed

Three attackers worked on frozen copies: one lied (`round4/liar.md`), one looked for designs that suit only the first two hosts (`round4/coupling.md`), one broke the code under each ledger check (`round4/ledger.md`).
Where this section and an earlier one differ, this one holds. `tests/chp/test_attacks.py` keeps the lies, `tests/chp/test_honest.py` the honest hosts that looked like liars.

**A level belongs to what was compared.**

* Agreement on roles and call ids proves no text, and agreement on names proves no schema. `model.request.messages`, `assembly.tools` and `context.rewrite.kept` count as proven only when their own comparison agrees
  (`requests.content`, `assembly.schemas`, `rewrites.kept`). Otherwise a check at `reconciled` or above cannot read them. A task that accepts the host's word writes it down: `claims: [kept]`.
* Records of an actor that no rule compares (`sub:*` in `model.answer`, all but `main` in `assembly`) stay `closed`.
* `count` of a `context` tap without an actor refuses when other actors have records. Hosts differ in whom they name for work on the main history.
* A contradiction in what a run cost is one about its answers.

**Comparisons that now reach further.**

* `script`: every planned turn counts, also one that never came.
* `tools.visible`: follows a call into the next turn. A difference is excused only by an edit, or a chain of edits, that names the other text. An edit that names no source leaves the field `unknown`.
* `rewrites.retained`: system messages count too.
* `usage`: input, output and cache are compared per actor over the same answers, and no actor may cost more than was served to it. Cache hits come from the provider; one that it did not report is invented.
* `access.skills`: every catalog a host reports, whoever reported it.
* `cuts.snapshots`: an uploaded file in a snapshot must have the bytes that were uploaded. `cuts.settled`: nothing the agent works on changes after the last turn ended.
* `finish`: the provider's reason for the last answer of a turn is sealed with it. `length` is a budget outcome whether or not the host says so; `content_filter` is a flag, as in the present pipeline.
* A request that the provider may have charged for without a readable answer makes the cost of the trial unknown.

**Comparisons that now forgive.**

* Two facts read from one native line are in the order they were read.
* Results of parallel calls may come back, and be removed, in the order they finished.
* A summarizer may read the main agent's tool messages with their roles, if each is one the main agent had.
* A text sent as a string and the same text sent as parts are the same message.
* A launch setting is `shown` by a difference in what the model was asked: messages with their raw roles, tools and sampling controls, without ids and with the session's directory under one name.

**Other.** `open` carries the text of the first turn only. `Lever.unit` says what a number counts; equal values on two hosts mean the same only under the same unit.
A task's `requires: [command:git, python:openpyxl]` is shown by the agent's own shell in a throwaway session before a plan exists (`rehearse.py`).

**The second attack** (`round6/second.md`) went for these repairs. What it changed, with its cases in `tests/chp/test_second.py`:

* An edit counts for the message it was declared on. Providers reuse call ids, so a chain is followed through the records of this result and this request, never through all edits with the same id. A summarizer may read only what the main agent had by then.
* An endpoint that answered nothing is a witness too: tokens without a request are a conflict. Usage is compared answer by answer, so a shift between two answers or two system actors shows, and one missing amount does not excuse the others.
* `model.request.messages` includes what each call asks, not only its id. `assembly.tools` is proven only when every assembled tool was offered with that schema.
* `conversation.message` is proven only when each text of the journal was sent, or a request declares it as the source of an edit (`tools.journal`). `run.end.stop` is proven only when it agrees with the provider's `finish` (`runs.finish`).
* Where a budget counts the same history, `kept` has to agree with it.
* Results of one answer leave in the order of the calls or in the order they came back, not in a mix.
* `rewrites.retained` knows what arrived after the rewrite: a user may say the same thing twice. It also covers a rewrite before the first main request.
* In the launch fingerprint call ids are left out, and with a real model only the first request counts. After its first answer it takes its own way in every trial.
* `claims` may name only fields that have a comparison, and not all fields a check asks for: such a check asks for `closed`.

**Known boundary.** Two wire formats, both of OpenAI's. A host that speaks Anthropic Messages needs a codec in `dialects`, `endpoint`, `relay` and `archive`; no declaration can stand in for one. The runner compares each turn with one preview,
so a host whose instructions change from turn to turn is refused. A rewrite always inserts something; plain trimming has no form yet. Interleaved retries of two decisions are grouped by their stamps when graded and by order when played.
