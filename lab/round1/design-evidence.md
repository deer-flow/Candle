# Candle evidence protocol 1

## Core idea

A claim says who observed which subject, at which boundary, during which interval, and what value they saw.  
Candle owns the experiment, the clock, the authority to start work and the record of what it received.  
A plan fixes the observations and comparisons that would warrant each conclusion before either arm runs.  
A positive observation can survive a gap, while a count of zero needs evidence that every opportunity to observe was covered.  
The offline verifier reconstructs those warrants from sealed inputs, reports contradictions and loss separately, and gives each check only the conclusions it earned.

## The limit of the promise

Assume a trusted Candle supervisor, its private archive and approval registry, and the isolation mechanisms actually checked by that supervisor. The host can send arbitrary data, stall, or die. A reviewed bridge translates native signals. Code running in the host's address space shares its failure domain, including a Candle-authored observer or scripted model loaded there. A second file, process reading a copy, signature on a receipt, or second callback from the same notification adds no independent witness. An external model server has authority over requests it received. It has no authority over the host's internal history.

Consider two executions with identical outputs, traffic and receipts. In one the host folds its history, reverses the fold and suppresses all internal evidence. No offline algorithm can distinguish them. The verifier must catch observable lies, refuse unsupported upgrades and say **unknown** to a question requiring independence in this case. A frozen *reported* count from a reviewed host can still answer a narrower question. Every number below is labeled with that distinction, including zero.

This is a design. Paths below are repository-relative, with `src/candle/` implicit for `core/`, `runtime/`, `adapters/`, `experiments/`, `tasks/` and `scripted/`. `API/` denotes the read-only `/Users/congyu/nan/dev/deer-flow/backend/packages/extension-api/deerflow_extension_api/`. The transcripts are constructed examples. Runtime parity, bridge implementation, isolation strength and behavior of any installed CLI are **not verified**.

## One boundary

The supervisor speaks one local, duplex protocol to an installed bridge and its witnesses. The bridge owns checkout and interpreter selection, native validation, materialization, startup, credentials binding, model integration, observation placement, field translation, run control and shutdown. A supervisor-side environment driver and independent recorders speak the same frame format. Only installation policy can connect an executable to a channel. The agent under test receives its own ordinary interface. A bridge may use HTTP, a callback, or a child process internally.

Core has the closed data types, matching algorithms, process supervision, registry of **semantics** and checks below. It never opens an agent checkout, imports a host SDK, interprets a host log line, infers a role from a string prefix, or selects a path by host name. The operator selects an installed bridge out of band. The bridge digest is data for equality. Dispatch is by protocol revision, operation, semantic point and rule. Host-specific experiments can ask for particular literal markers, config paths or event labels. Their probes consume neutral facts. Historical formats have a separate offline reader.

### What can be inferred

| Witness and point | Direct assertion | Extra evidence needed for a stronger assertion |
|---|---|---|
| Supervisor at dispatch, deadline, process exit | Bytes offered, time, exit, signal, which work was authorized | Admission and stored bytes for successful input, terminal record for an agent outcome |
| Materializer, loader, builder | Selected bytes, loaded origins, effective construction respectively | An activation, invocation or task trigger for use of a changed path |
| Journal and run store | Persisted events in their recorded order, final accounting and disposition | Identity join, terminal barrier and reconciliation. A journal tool message can be an early return or a later projection |
| Inner and outer tool hooks | Outcome crossing each particular boundary, including raises and interruptions | Execution witness for a real invocation, state for retention, request for later inclusion |
| Logical and physical model hooks | Entry into one decision and each post-transform attempt | Endpoint for serialized traffic, provider accounting for charges. A retry inside a transport can be invisible to both hooks |
| Fold notification, pass log, state | Report of a transform, completed pass, retained projection | Ordered source assignment and final output match for a reconciled fold. A model answer alone proves no commit |
| Supervisor at filesystem cut | File bytes present or absence in that inventory | Delivery receipt for presentation, separate author trace for authorship |
| Captured console, external model endpoint | What was printed, what crossed that endpoint | Neither gives internal middleware placement, caller identity or complete routing by itself |

For example, the placement names in `API/placement.py:20-36` are stronger in ordinary language than the measurements Candle can justify. See `core/evidence/contract.py:51-73` and the different journal positions exercised by `tests/test_bench_agent_tasks_run.py:3390-3401,3447-3466`.

## Vocabulary and encoding

All schema blocks are normative. `{a:T,b:U}` is a closed JSON object with both keys required, `[a:T,b:U]` a fixed tuple, `T[]` an ordered array, `Map<T>` a string-keyed object, `T?` a value or JSON null. Quoted strings are literals. A row `verb [fields]` defines the verb string and its entire body. No extra fields, implicit numeric coercions, duplicate keys, non-finite numbers, lone surrogates or unknown variants. Null always means no value with that meaning, never zero. Explicit absence in a measured set is represented by the set or a tagged outcome. Empty arrays have no force without coverage.

* `S` is a Unicode string, `I` a nonempty opaque string of at most 512 characters without whitespace or controls, `B` boolean, `N` integer in 0..2^63−1, `P` positive N, `Z` signed 64-bit integer. `J` is JSON with signed 64-bit integers and finite binary64 reals distinguished. `O=Map<J>` is allowed only for configuration, component parameters, task-owned data and opaque diagnostics. Semantic fields cannot be supplied through it.
* `D` is 64 lowercase hex characters. `h(bytes)` is SHA-256 in that form. `H(x)=h(C(x))`, where `C` is UTF-8 of Python 3.12 `json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)`, no normalization or newline. Other implementations must match those bytes, including float spelling. File hashes use original bytes. Message content hashes use H on the native JSON content, including a string's quotes. This matches the JSON subset in `API/release.py:38-49` and `core/evidence/contract.py:100-106`. Recipe-specific text hashes are separately named.
* `Path` is a nonempty relative slash path of plain NFC components. Reject dot-prefixed components, empty components, surrounding space, controls, backslash, colon, case-fold collisions and escapes. `Name` has one component. `UserPath` starts with `uploads/`, `workspace/` or `outputs/`. `Blob=[sha:D,bytes:N]`. `Tree=Map<Blob>` uses Path keys. For imported source trees permit ordinary dotfiles by explicit approved path only, never traversal. Enumerate regular files under an opened root without following links, reject hard links, devices and conflicting file/directory prefixes, check identity before and after copying. Freeze the byte tree privately and verify again on read.
* Blob transfer uses per-session read-only input and write-only staging directories granted by the supervisor, entries named by digest. A reference grants no lookup in the archive. Grant only bytes needed for the current operation. Ingest output bytes into a private store before acknowledging them. With only a host export, the supervisor can attest to the staged copy. Require an approved files provider with `params.view="export"` for that scope. A claim about the live workspace requires `params.view="workspace"` and an independent mount or snapshot. No host-supplied absolute path is resolved by core.
* UTF-8 JSON lines, LF terminated, one frame per line on dedicated pipes, separate bounded diagnostics. Decode strictly with a 1 MiB frame limit and depth 64. For larger bodies the **entire body** may be `{"body_blob":Blob}` containing C(body), once, checked before dispatch. A session has frozen total byte, frame and duration limits. Exhaustion is a gap or control failure. Never silently sample, truncate a successful stream, or let a full pipe disable cancellation. Protocol version 1 is exact. Incompatible changes require a new version, including changed meanings of observation points.

### Authority, questions and planning objects

```text
Arm       = "control"|"treatment"
Role      = "lead"|"child"|"middleware"|"unknown"
Who       = [role:Role,instance:I?,name:S?]
Slot      = [turn:P,thread:I,run:I]
Cell      = [task:I,arm:Arm]
Key       = [execution:I,task:I,arm:Arm,rep:P,order:N]
Where     = "controller"|"bridge"|"host"|"observer"|"endpoint"|"environment"
Point     = "journal"|"console"|"state"|"decision"|"physical"|"inner"|"outer"
          | "fold"|"trim"|"script"|"wire"|"census"|"loader"|"builder"|"files"
          | "store"|"process"|"isolation"
Provider  = {id:I,party:I,domain:I,where:Where,point:Point,version:P,code:D,
             roles:Role[],mount:"app"|"actor"|"external"|"native",
             order:Z,params:O,parents:I[],offline_only:B}
Level     = "sample"|"closed"|"reconciled"|"independent"
Rule      = "capture.1"|"cuts.1"|"receipts.1"|"attempts.1"|"tools.1"
          | "fold.1"|"accounting.1"|"census.1"
Warrant   = {source:I,event:I?,rule:Rule,support:I[],ceiling:Level}
Approval  = {v:1,providers:Provider[],warrants:Warrant[],drivers:Map<D>,
             bridges:D[],profiles:D[]}
Need      = {id:I,by:I,point:Point,v:P,roles:Role[],event:I?,provider:I?,
             level:Level,required:B}
Choice    = {need:I,source:I?,support:I[],rule:Rule?,why:I?}
Catalog   = {version:1,providers:Provider[],rules:Rule[],operations:I[],
             interactions:I[],steps:I[],modes:I[],strategies:I[],limits:Limits}
Limits    = {frames:P,bytes:P,setup_ms:P,finalize_ms:P,drain_ms:P,kill_ms:P}
Code      = {bridge:D,runner:D,host:Map<D>,dependencies:D,revision:I?,dirty:D?}
Profile   = {id:I,version:P,driver:I,sandbox:I,network:I,capabilities:I[],
             versions:Map<S>,images:Map<I>,resolved:Map<D>,cpus:P?,memory_bytes:P?,
             resources:I[],mounts:Map<"ro"|"rw">}
Budget    = {wall_us:P,steps:[unit:I,limit:P]?,max_tokens:P?}
Settings  = {config:O,context:O}
Turn      = {text:Blob,uploads:Tree,snapshots:UserPath[]}
Task      = {id:I,input:D,grader:D,settings:Settings,interaction:I,sandbox:I,
             requires:I[],budget:Budget,seeds:Tree,turns:Turn[],script:Blob?}
Intent    = {execution:I,experiment:I,batch:I?,definition:Blob,runner:D,
             approval:D,profile:Profile,model:O,mode:"offline"|"live",tasks:Task[],
             needs:Need[],change:Change,repetitions:P,order:Key[],limits:Limits}
```

`Who` identifies the subject. The provider identifies the reporter. Lead has instance equal to the native run ID and null name. Child instances are unique within their run even for two workers of the same name. Middleware names denote a purpose, including the standard `summary`. A known role without instance can support category accounting only. Unknown uses two nulls. `Slot` binds the actual native identifiers to the supervisor's turn. A bridge with no native identifiers uses fresh supervisor-assigned process-session and invocation IDs and declares that basis at admission. Reserve `a`, `c` and `e`. A witness source is its Provider.id. Require unique provider IDs, nonempty role sets and unique IDs for tasks and needs. Control receipt providers bind to `a` for builder, loader and store, `c` for process and file cuts, and `e` for isolation. An export retains the host as an upstream party.

Every plan includes control needs for setup, authorization, identity, store, process, isolation, file cuts, terminal and delivery. Choose either journal or console for the latter two. An unknown console disposition satisfies the request for a disposition only. The supervisor expands built-ins, every check's declared reads, designer requests and their rule dependencies. `by` is the requester, `event` restricts a point to an event kind or named journal label, null selects the whole point. Needs cover the trial's started prefix in all selected roles, with limits on when that prefix answers a whole-task question below. A grade requiring zero requests at least `reconciled`. Version 1 point names are semantic capabilities. The registry maps existing IDs as follows.

| Existing ID in `core/evidence/contract.py:51-73` | Point and additional evidence |
|---|---|
| `artifacts.v1` | files, final inventory |
| `run_events.v1` | journal and store, including terminal and delivery |
| `conversation_state.v1` | state, final bound snapshot |
| `model_requests.v1` | physical, decision for grouping, script ledger where comparable |
| `context_budget.v1` | trim with explicit basis |
| `tool_raw_results.v1`, `tool_visible_results.v1` | inner, outer respectively |
| `context_compaction.v1` | fold with journal, store, state, scripted receipts when scripted, optional complete outer results for source matching |

Merge like requests across tasks and arms, union scopes, take the strongest required level for shared reads, and retain each requester's Choice. A stronger optional request must not defeat a weaker required one. Resolve against the intersection of the offered and **locally approved** catalog. Pin exact versions, scope, parameters (including literal markers), digest, placement, order, mount and provenance. Disallow cycles in parents/support, conflicting explicit choices, wrong scope, ambiguous providers and offline-only hooks in live mode. Prefer a unique native provider only at the **same** point and assurance. Select one instance per ID in (point,order,id) order. Require the same selection in both arms. A failed required resolution refuses planning before preview. Optional absence yields null source/rule, empty support and reason `unsupported|version|scope|approval|ambiguous|assurance`. No request is distinct from optional absence. A console line is never a fallback for a physical hook.

Catalog IDs, roles, domains, dependency edges and permitted maximum levels are pinned by the supervisor's installed approval record, whose digest is `Intent.approval`. Require `H(Approval)` to match. Check approved bridge, driver and resolved profile digests. Each Warrant licenses a primary provider, predicate and required supporting IDs up to its ceiling. A null event covers the point. Close support transitively, including provider parents. Choose the unique least sufficient ceiling after exact event and explicit provider preferences, or signal ambiguity. `capture.1` checks typed observations and stream closure only. Require a registered stronger rule for an actual event count. The verifier needs the corresponding trusted public policy, including rule versions. For sample and closed, accept capture alone. Reconciled requires the applicable point rule. Independent additionally requires an approved census of that predicate or an exclusive supervisor measurement at the point itself. A host's advertised abilities only narrow it. `parents` names input providers for derived streams. Compare transitive origins and failure domains for the **field in question**. Copying a host total into a server-side log retains its host origin. A service counting its own accepted requests has its own origin for that count. Registry-backed control points (builder, loader, files, store, process, isolation) use the named control receipts below, with provider ID, party and trust fixed in the plan, without duplicate streams.

### Three ways to change an arm

```text
Change    = {kind:"config",section:"config"|"context",path:S[],
             control:Settings,treatment:Settings,fixed:Pin[]}
          | {kind:"source",base:I,control:Blob?,treatment:Blob?,fixed:Pin[]}
          | {kind:"skill",name:Name,control:I,treatment:I}
Pin       = [name:Name,revision:I]
Source    = {revision:I,base:Tree,patch:Blob?,result:Tree,entry:Path,
             targets:Path[],format:I}
Skill     = {name:Name,revision:I,files:Tree,entry:Path,header:D,text:D}
Route     = {model:I,engine:I,mode:"script"|"live",roles:Role[],accounting:I}
Recipe    = {cell:Cell,code:Code,profile:Profile,settings:Settings,pins:O,
             routes:Route[],refs:I[],script:[raw:Blob,normalized:D]?,
             source:Source?,skills:Skill[],origins:Map<I>,
             providers:I[],identity:"effective"|"launch",launch:O}
Load      = {recipe:D,origins:Map<I>,settings:D,pins:O,installed:Map<D>,
             tree:D?,loaded:Map<D>,unloaded:Path[],routes:Route[],early:B}
ToolDef   = {name:I,description:D,schema:D,source:I,server:I?,transport:I?}
Layer     = {name:I,module:I,extension:I?,params:O}
Effective = {namespace:I,agent:I,model:I,params:O,thinking:B,effort:J,prompt:D,
             tools:ToolDef[],layers:Layer[],deferred:I[],skills:I[],policies:O}
Identity  = {kind:"effective",value:Effective}|{kind:"launch",value:O}
Mount     = [provider:I,identity:D,count:N]
Build     = {identity:Identity,requested:I?,build:O,fingerprint:D,mounts:Mount[]}
Preview   = {cell:Cell,recipe:D,build:Build,load:Load,calls:N,session:I}
Compare   = {task:I,policy:"config.1"|"source.1"|"skill.1",
             changed:S[],descriptor:S[][],resolved_equal:B?}
Plan      = {v:1,intent:Intent,catalog:Catalog,code:Code,profile:Profile,
             choices:Choice[],recipes:Recipe[],previews:Preview[],pairs:Compare[],
             preparation:Map<D>}
```

`Task.input` and `Task.grader` are H of separate frozen Trees for public inputs and evaluator files (including hidden references). Include the task definition in the input inventory, keep all of it private to the supervisor and release just the scheduled bytes. Seed and upload Trees have Name keys unique across batches after case folding. Snapshot and final file keys are UserPaths. `preparation` maps each preparation and preview session ID to H of its Seal. The approved bridge receives a view of Intent with no grader, hidden items or other arm's secret bytes. It returns normalized settings, pins, permitted origins as logical root labels, material manifests, selected model routes and IDs of required secret references. `launch` is the public, stable executable/config/argv template for process replay. Canonicalize allocated paths and resource names to fixed placeholders only after verifying their actual bindings. `Load.settings=H(Recipe.settings)` is measured from installed settings before expanding secrets. `Load.recipe=H(Recipe)`. `installed` maps skill names to H(files), `tree` is H(result), `loaded` maps relative subject file paths to byte hashes. With no source these last two collections are empty and tree is null. `early=true` records a preselected or already loaded subject and disqualifies the run.

1. **Config.** Diff typed leaves of the arm patches, distinguishing absence, null, false, zero and 0.0. Keys are segments, including any literal dots. Lists and empty nested maps are leaves. Require a nonempty diff entirely under the declared path in one section. Merge maps recursively, replace other values, in order from baseline to task to arm. Validate owned ancestors and descendants, known fields, referenced classes, resolved model routes and loaded pins. Repeat the diff on effective settings. A lever selecting the default on both sides fails. For example `["tool_search","enabled"]` changes false to true in `experiments/smoke.yaml:8-20`. Require different effective fingerprints per task and different resolved behavior. Record all derived descriptor differences. An opaque or ignored config cannot prove a lever took effect. See `core/interventions/config/rules.py:20-49,73-112`, `core/config.py:186-222,244-261,321-334`, `core/plan.py:219-258,607-632`.
2. **Source.** Both arms start from the same pinned revision and matching baseline tree. Keep host parts, bridge, dependencies, settings, routes, fixed skills and providers fixed. Retain baseline, patch bytes and both result trees. The registered `unified-existing.1` rule applies exact text hunks to approved existing regular paths only, with the approved prefix removal, no mode, rename, binary, creation, deletion or traversal. Recompute the output tree, reject empty changes and validate language syntax in preparation. A null patch requires baseline equality. Recompute the nonempty sorted *between-arm* changed paths from bytes, equal to both target lists. Load the right root before imports, verify entry, origins and every loaded hash against that arm, and require unloaded = targets minus loaded, sorted. A target may remain unloaded. Report this and require a trigger probe for a claim about its behavior. Fingerprints may coincide. The reverse patch on control and null on treatment in `experiments/system-prompt-stability.yaml:9-15` is this case. See `core/materials/harness.py:138-189,212-234`, `runtime/worker.py:54-84,102-140`, `core/interventions/source_patch/rules.py:11-42`.
3. **Skill.** Install one complete public tree per arm, same name, different pinned revisions, identical member list. Only the nonblank body of `SKILL.md` can differ. Verify raw file hashes and header equality, decode UTF-8 with optional BOM, normalize newlines to LF, verify front matter name, hash header and full decoded text separately. Hash the header between the two delimiter lines and the entire decoded file with h on UTF-8. Require different text hashes and exactly the skill catalog digest path in the effective descriptor diff. Require the enabled list to equal the sorted staged names. Bind every reported activation to category public, name and that arm's text hash. Being available proves no activation. Fixed skill lists in the other two strategies must be identical including revisions and contents. No arm settings in either material strategy. See `core/spec.py:487-496`, `core/materials/skill.py:35-93`, `core/interventions/skill_content/intervention.py:23-33`, `core/interventions/skill_content/rules.py:10-34`.

`Compare.changed` uses relative changed paths for materials and escaped JSON Pointer segments joined without an initial slash for settings, including the section. `descriptor` lists changed paths as segment arrays in lexical order, comparing typed leaves of the canonical identity value. Tools sort by unique name, skill and deferred names sort, stack order and duplicate layers are significant. The skill-only path is `["policies","skill_catalog_hash"]`. Fingerprint = H(identity), excluding requested model and build metadata. Check build and code separately. The effective mapping preserves the dimensions in `API/assembly.py:24-113`. The protocol digest need not equal the native digest.

Redact before any durable write. Compare resolved identities in a private, short-lived comparator, persist only the equality bit, destroy temporary secrets and comparison keys. A null bit is permitted only for source. Replay can check the recorded decision and public projection, never recover secret equality independently. With references, repeat the private check before execution or refuse if the identical secret versions cannot be bound. Current preview uses a plan-local salt (`runtime/assembly.py:288-296`, `core/plan.py:566-568`). Reject literal credentials, missing, reserved, unredactable references and secret-bearing staged inputs. Use fresh homes with allowlisted environment and no implicit user configuration. Only the supervisor can authorize live model access, including secondary routes (`core/plan.py:195-210,421-454`, `core/config.py:611-644,694-705`).

A hookless executable can offer **launch** identity only. Freeze measured executable digest, sanitized ordered options, resolved public config, working-tree input digest and route in `launch`. Exclude per-turn text, mutable output and allocated names. Require `Identity.value == Recipe.launch`. It proves the selected launch boundary. A config comparison claiming an internal policy or a skill comparison needs effective identity. A launch-only config experiment may explicitly target the launch settings themselves under `config.1` with an independently observed effect at the endpoint (the effective model in v1), checked against each preview's intended route on every serviced turn. Refuse other launch-only levers. A binary without source support refuses a source strategy. Never fill hidden effective fields with empty arrays.

## Frames and control receipts

```text
Frame     = [session:I,src:I,n:P,tag:I,body:J]
Arrival   = [offset_us:N,frame:Frame]
Mode      = "prepare"|"preview"|"trial"
Phase     = "setup"|"seed"|"run"|"collect"|"shutdown"
Problem   = {phase:Phase,code:I,retryable:B,detail:S}
CheckIn   = {cell:Cell,base:O,task:Settings,arm:Settings,interaction:I,sandbox:I,
             requires:I[],names:Name[],budget:Budget,script:Blob?,change:Change}
CheckOut  = {cell:Cell,names:Map<S>,merged:Settings,routes:Route[],refs:I[],
             normalized_script:Script?,issues:Problem[]}
Lease     = {attempt:I,driver:I,daemon:I?,prefix:I?,profile:D}
Inspect   = {lease:Lease,ids:Map<I>,images:Map<D>,network:I,cpus:P?,
             memory_bytes:P?,mounts:Map<"ro"|"rw">,violations:I[],verified:B}
Status    = "success"|"error"|"interrupted"|"timeout"|"waiting"
Stop      = [class:"infra"|"limit"|"safety"|"other",code:I]
Row       = {slot:Slot,status:Status,stop:Stop?,trace:I?,usage:Totals?}
```

The parent assigns a fresh unguessable session, binds channels to senders and records monotonic receipt offsets from session start. `c` is Candle, `a` the bridge, `e` the installed environment manager, other IDs are selected provider channels. Number all frames per sender per session from 1, without gaps, including replies. The supervisor rejects impersonation. Multiplexed in-process sources all inherit the host trust boundary. A reply's first field `q` is the initiating c sequence number. Apart from cancel, one pending command per destination. The following list is exhaustive for v1. The left side is sent by c. The recipient is a except where marked e. Local observations by c have no response.

```text
open     [v:1,mode:Mode,execution:I,cell:Cell?,key:Key?,binding:D,limits:Limits]
      -> hello    [q:P,catalog:Catalog,code:Code]
check    [mode:"offline"|"live",cases:CheckIn[],profile:Profile,needs:Need[]]
      -> checked  [q:P,cases:CheckOut[]]
probe    [profile:Profile]                                                (e)
      -> probed   [q:P,resolved:Profile,cleanup:"confirmed"|"pending",issues:Problem[]]
stage    [cell:Cell,choices:Choice[],profile:Profile]
      -> staged   [q:P,recipe:Recipe]
lease    [attempt:I,profile:Profile]                                      (e)
      -> leased   [q:P,lease:Lease]
bind     [recipe:Recipe,lease:Lease,choices:Choice[],budget:Budget,interaction:I,
          assigned_thread:I]
      -> ready    [q:P,thread:I,ids:"native"|"assigned",load:Load,app:Mount[]]
preview  [text:Blob]
      -> previewed[q:P,build:Build,load:Load,calls:N]
put      [turn:N,sent:Tree]
      -> stored   [q:P,turn:N,accepted:Name[],skipped:Name[]]
start    [turn:P,token:I,text:Blob,steps:[unit:I,limit:P]?,remaining_us:P]
      -> busy     [q:P,token:I]
       | started  [q:P,token:I,slot:Slot]
allow    [slot:Slot,who:Who,fingerprint:D]
      -> allowed  [q:P]
poll     [slot:Slot]
      -> progress [q:P,state:"pending"|"running"|"finished",status:Status?,stop:Stop?]
cancel   [slot:Slot,why:"wall"|"interrupt"|"fault"]
      -> canceled [q:P,result:"accepted"|"already_finished",status:Status?,stop:Stop?]
drain    [slot:Slot]
      -> drained  [q:P,row:Row]
finish   [started:Slot[]]
      -> finished [q:P,load:Load,quiescent:B]
shutdown []
      -> bye      [q:P]
inspect  [lease:Lease]                                                    (e)
      -> inspected[q:P,value:Inspect]
release  [lease:Lease]                                                    (e)
      -> released [q:P,lease:Lease,status:"confirmed"|"pending",recovered:I[]]
```

Asynchronous messages and local records follow. A producer's `end` commits to every preceding frame of **that producer** in order, including gaps, by H of the array. Count only fact frames in facts. One end per selected trial data channel, including an empty one. A control issuer cannot close a witness on its behalf.

```text
a/e   fault     [q:P?,problem:Problem]
a     built     [slot:Slot,who:Who,build:Build]
a     phase     [phase:Phase,started:N]
p     fact      [slot:Slot,who:Who,kind:I,value:Value]
p     page      [slot:Slot,after:N?,limit:P,positions:[seq:N,row:Link][]]
p     gap       [slot:Slot?,who:Who?,reason:I,missed:P?]
p     end       [facts:N,digest:D,drained:B]
c     inventory [turn:N,when:"before"|"after",uploads:Tree]
c     snapshot  [slot:Slot,files:Tree,missing:UserPath[]]
c     files     [files:Tree]
c     process   [action:"spawn"|"exit"|"signal"|"deadline"|"interrupt"|"eof",
                 target:I,code:Z?,phase:Phase]
c     failure   [problem:Problem]
c     equality  [task:I,resolved_equal:B]
```

`open` binds preparation to H(Intent), preview to H(Recipe), trial to H(Plan). Cell is null only in preparation, key non-null only in a trial. Recheck hello against installation and frozen code every time. One preparation session can check all cells, stage approved ones, record private equality decisions after their previews, then close. Supply neither hidden answers nor probe code to the bridge. The trusted preparation service gets the public change specification and script for validation. Trial workers get only the staged arm, granted current inputs and necessary execution capabilities. Script playback bytes go only to the installed script driver, projected as needed into the existing in-process fixture. Opaque endpoint handles, ephemeral paths, thread credentials and original secret values are channel setup data and never identity fields or archival payloads.

Verify that `CheckOut.names` is the exact identity mapping on `CheckIn.names` and use `merged`, `routes` and `refs` verbatim in the staged recipe. Validate staged inputs against both Intent and check, including one cell for every task and arm. Use a new assigned_thread per trial. In assigned mode require `ready.thread == bind.assigned_thread` and `slot.run == start.token`. Native mode returns its own fresh thread and run IDs. On `ready`, compare actual app mounts with selected app providers. At each `built` and `previewed` compare ordered actor mounts for that role. Each Mount must equal `[id,H(Provider),1]`, with no missing, extra or repeated entries. A single physical provider can also own a separately declared decision hook. Each placement has its own ID and receipt. Pin the implementation bytes and parameters at the actual served instance. Verify effective ordered layers against placement bindings. Native and external capture is attached by the supervisor before work. A parent may record frame errors and preserve a valid prefix. It cannot repair evidence by renumbering it.

### State machine

| State | Allowed transition and guard |
|---|---|
| Unbound → checked | Open prepare, check all cases. Refuse unsupported operations, settings, strategies, scope, sandbox, capabilities, step unit, interaction, nonidentity name normalization, script error or undeclared live route. Reject any issues. A model-call counter cannot enforce a graph-step budget. |
| Checked → staged | Resolve all questions, probe the reviewed profile and exact resource/image versions, require clean probe shutdown. Stage each cell once and verify the actual diff. Freeze task input and grader bytes separately. |
| Staged → previewed → frozen | Fresh preview worker per cell, lease, bind, preview first text through the same construction path with model access disabled. Exactly one root build or measured launch template, no agent execution, zero model calls, no trial facts. Require loader, mount and cleanup checks. Compare both arms. Close preparation and commit Plan only after success. |
| Frozen → ready | Recheck all digests, approvals, leases, operational limits and model permissions before using the plan. No replacement preview. Run repetitions starting at 1, tasks in declared order, control first on odd repetitions, treatment first on even, adjacent pair, zero-based order. Open a fresh worker and isolated session for exactly one Key. Lease before creating resources. Bind verified materials, runtime and thread. Start trial wall clock before setup. |
| Ready → supplied | For seed batch 0, then for each turn including empty batches, take before inventory, put, verify stored receipt, take after inventory. Publish no future bytes. Refuse mutation or early exposure. Per-turn snapshots wait for drain. |
| Supplied → admitted → running | Issue start only before deadline. `busy` proves no admission and permits bounded retry only on a later turn finalizing its predecessor. Same token, same input, shrinking budget. A lost acknowledgement is never a reason to start again. Each started Slot is fresh, in order and on the bound thread. Hold execution at construction until built, fingerprint and mounts pass and c grants allow. The bridge buffers early callbacks until `started`. They retain their native IDs. |
| Running → stopping or finished | Poll until finished. Only finished carries a status. Stop scheduling work at deadline. Send cancel even with a poll pending. `accepted` has null status/stop, requires a final interrupted/timeout disposition for a wall stop. `already_finished` must carry a terminal disposition confirmed at drain. A stale poll cannot reopen a run. An interrupt cancels the trial and further scheduling. |
| Finished → drained | Drain once for each admitted run, waiting for stable totals, terminal and any required delivery, and enumerating the full journal. Snapshot requested paths after the cut. Only success with null stop, time remaining and no cancellation permits another turn. A guard on a successful run still stops the loop. |
| Drained → collecting → closed | After the last permitted turn, freeze final files and selected state, finish, wait for detached observers and all witness ends. Require quiescence, final load and shutdown. Record actual exit, inspect resources and release even on failure. Redact and seal last. |
| Any live state → aborting → sealed failure | On error cancel where possible, collect only within grace, terminate and reap the process group, preserve prefixes, record missing barriers and independent cleanup. Unexpected EOF, malformed frames, ambiguous start, missing required control acknowledgement or unconfirmed isolation cannot become a completed trial. A failed preparation or preview refuses the design. |

In preview, run `bind → preview → shutdown → inspect → release` after open and lease. No trial start, put or witness ends are owed. The supervisor keeps model routes closed and checks `calls=0`. The current implementation traps construction and checks the run count (`runtime/assembly.py:118-149,255-287`). The proposed trial gate additionally holds the builder until authorization. Enforce it outside the host for any claim of independent control, for example by withholding the executable launch or exclusive model route. An in-process assertion alone is reported control. A dispatch blocked by the gate still violates preview.

The wall deadline spans the whole trial. Use the smaller of remaining time and the operation limit for setup and subsequent admission. A finishing run can win a cancellation race. Drain gets its own bounded grace, with a hard process watchdog at wall plus kill grace. No new work during grace. Progress cannot renew time. Use 30 s finalization, 30 s drain and 60 s kill grace for the current adapter (`runtime/gateway.py:18-27,144-200,224-257`, `core/config.py:42`). A nonzero exit after a complete acknowledged close is flagged separately. Child exit alone is insufficient (`runtime/process.py:208-293,440-457`). If the parent dies, recover from its durable lease and arrival log, reap only unambiguously owned resources, mark this attempt aborted and never reissue its key. Pending cleanup stops the queue.

## Observation payloads

Each kind below has a single allowed point unless stated. Slot and Who are in every fact, including late ones. Native thread/run/task discrepancies are preserved as invalid evidence or gaps, never corrected by matching content. A bridge must retain original IDs when it has them. `Link=[src:I,n:P]` references a frame in this session. Only a unique subject and compatible semantic projection can justify a join. Each source orders its own frames by n. Require each Link to resolve, check its expected type and owner and reject causal cycles. Arrival order across pipes measures when Candle learned a fact. A page flush or delayed journal record cannot shift the time of the operation it reports. Within a fact, kind determines Value by the rows below. An unscoped gap applies to the entire producer. A scoped gap can spare only disjoint questions. A null missed count means at least one omission of unknown size.

```text
Action   = [id:I,name:I,args_hash:D?]
Stamp    = [status:I,error_type:I?,source:I?]
Edit     = [kind:I,by:I?,version:I?,native_source_hash:D?]
Result   = {id:I?,call:I,name:I?,chars:N,content:D,status:"success"|"error",
            stamp:Stamp?,edits:Edit[]}
Message  = {id:I?,role:"user"|"assistant"|"tool"|"system"|"other",content:D,
            calls:Action[],result:Result?,origin:Slot?,invalid_calls:N,empty:B}
Tokens   = {input:N?,output:N?,total:N?,cache_read:N?}
Charge   = {model:I?,tokens:Tokens,latency_ms:N?}
Totals   = {calls:N?,input:N?,output:N?,total:N?,lead:N?,child:N?,middleware:N?,
            unknown:N?,missing:Map<N>?,basis:"reported"|"metered"}
Error    = {at:"model"|"run"|"tool",class:"provider"|"transport"|"empty"|"script"
            |"context"|"agent"|"infra"|"generic"|"unknown",code:I,http:N?,
            native_type:I?,request:I?,retry:"pending"|"exhausted"|"none"|"unknown",
            basis:"fallback"|"exception"|"log"|"endpoint"|"other"}
Receipt  = [input:D,output:D,markers:Map<N>?]
Answer   = {message:Message,request:I?,charge:Charge?,summary:Receipt?}
Delivery = {presented:UserPath[]?,produced:UserPath[]?,method:"receipt"|"console"|"unknown"}
Terminal = [status:Status,stop:Stop?]
StartKid = [child:Who,parent:Who,native_task:I,trigger:Link?,build:Build?]
EndKid   = [child:Who,status:Status,stop:Stop?]
Pass     = [id:I?,removed:P?,skipped:B,answers:Link[]]
Stored   = {at:Slot,trace:I?,messages:Message[],summary:D?,artifacts:Handle[]?,
            fallback:Error?,complete:B}
Handle   = [handle:I,tool:I?,reference:S?]

journal  message Message | answer Answer | error Error | delivery Delivery
         terminal Terminal | child_start StartKid | child_end EndKid | pass Pass
         activation [category:I,name:Name,text:D] | event [label:I,private:Blob?]
console  answer Answer | error Error | delivery Delivery | terminal Terminal
         event [label:I,private:Blob?]
state    state Stored
```

`message` holds non-answer journal positions, including tool results. Each returned assistant response is one `answer`, including an empty response. Require matching IDs and content between a tool Message and its Result, result null otherwise. Only assistants have outgoing calls. `origin` can be null for an injected or unattributed retained message. Every supplied origin must be a bound slot no later than the enclosing slot. A state snapshot's enclosing slot and `at` must equal the last slot. Cross-check thread, native run references, trace when present and final run as in `core/triage.py:305-359`. State is optional until needed for a check, attestation or error attribution. Empty, missing and unreadable state give different diagnostics. `summary:null` asserts that a complete snapshot contains no summary. A missing artifacts channel uses null, an inspected empty catalog uses `[]`.

```text
Decision = [logical:P,edge:"open"|"close"]
Slice    = {system:N,history:N,protected:N,total:N,tools:N?,guard_total:N?}
Part     = [index:N,role:I,chars:N,text_hash:D,call_ids:I[]]
Request  = {id:I,logical:P?,attempt:P?,messages:Part[],system:D?,blocks:N,
            tools:I[],tools_hash:D,markers:Map<N>,tokens:Slice?}
Trim     = {request:I?,basis:"observed"|"calibrated",window:N?,reserve:N?,
            system:N?,budget:N?,protected:N?,before:N?,after:N?}
ToolKey  = [response:I,call:I,attempt:P]
Outcome  = ["returned",shape:"message"|"command"|"list"|"other",results:Result[],others:N]
         | ["raised",exception:I] | ["interrupted"]
Fold     = {pass:I?,native_task:I,transform:I,version:I,sources:D[],output:D,
            removed:P,kept:N}
Exchange = {id:I,request:I?,model:I,body:D,response:D?,outcome:"answered"|"error"
            |"canceled",http:N?,charge:Charge?}
Play     = {id:I,request:I?,turn:N?,step:N?,attempt:P?,input:D,messages:N,
            tokens:Slice?,outcome:"answered"|"raised"|"blocked"|"fault",
            response:I?,summary:Receipt?,charge:Charge?,error:Error?}
Census   = {point:Point,event:I?,cut:"all",keys:I[],method:I}

decision decision Decision
physical request Request
trim     trim Trim
inner    enter ToolKey | leave [key:ToolKey,outcome:Outcome]
outer    enter ToolKey | leave [key:ToolKey,outcome:Outcome]
fold     fold Fold
wire     exchange Exchange
script   play Play
census   index Census
```

The two tool channels can be selected separately. Capture immutable values immediately at each return before another layer mutates a message (`adapters/deerflow/tool_results.py:8-11,82-135`). `native_source_hash` is opaque unless its codec is known. A direct message must carry just the named call, `others=0`. Lists and commands can contain several calls and non-tool messages. Other is opaque with no described messages. An exception converted to a message is observable as raised inside and returned outside. An outer refusal can have no inner entry. Neither case is a disagreement. See `core/evidence/records.py:242-317` and `adapters/deerflow/tool_facts.py:22-49,71-93`.

For a request, index the ordered messages from 0. Use the approved text rendering for chars and text_hash, preserving tool IDs within the request. For existing observations use `core/evidence/records.py:402-424,454-489` exactly, including generated-ID normalization for ordered system blocks, the separate system message, sorted tool names, literal marker multiplicities, and the existing treatment of in-list system messages. Explicitly pin the recipe and counter in provider params. Preserve tools and guard_total estimates from `adapters/deerflow/observer.py:85-112`. An absent counter is null. A calibrated trimming target cannot fill an observed budget. None of these hashes may be substituted for a serialized wire-body digest, nor may text_hash replace canonical content.

```text
Script   = {position:"history"|"ledger",turns:Step[][],summary:[text:S,markers:Map<S>]?}
Step     = {text:S?,tools:[name:I,args:O][],block:B,failure:Failure?}
Failure  = ["generic",message:S]|["http",status:P,code:I?,message:S?,times:P?]
         | ["transport",type:"timeout"|"connection",times:P?]
```

Script syntax is normalized by the installed bridge and checked before preview. Require `Task.script == CheckIn.script` and `Recipe.script == [Task.script,H(CheckOut.normalized_script)]` for a scripted task. The driver verifies both before playback. All three fields and the normalized script are null without a script. Require nonempty turns and steps, a playable action, positive finite failure counts only with a subsequent answer, and the appropriate summary route. A block awaits cancellation. A scripted provider failure exercises the agent. A broken script is a test fault. For the existing driver, history follows the last scripted message ID, ledger compares the input digest to the last answered step, and only that driver's step numbers are zero-based. The separate summary route emits the rendered prompt digest, output digest and counts in instructions before the first history boundary. No boundary gives unknown counts. Do not infer model retry identity from the script's input heuristic. Preserve its token estimator, tool schema charge and generated call IDs for parity (`runtime/scripted_model.py:149-184,187-233,274-283,319-386`). A new endpoint can implement the same steps in its own native response format. Its Play and Exchange rows can share one origin. They never double the bill.

## Sealing and offline verification

```text
Attempt  = {key:Key,session:I,plan:D,started_utc:S,ended_utc:S,wall_us:N,
            phase:Phase,outcome:"completed"|"timeout"|"harness_error",
            problem:Problem?,slots:Slot[],exit:Z?,changed:Path[]}
Seal     = {v:1,session:I,mode:Mode,binding:D,key:Key?,files:Tree}
View     = {need:I,scope:Slot[],roles:Role[],level:Level?,state:"unasked"|"unknown"
            |"lost"|"conflict"|"present"|"none",observed:N?,expected:N?,exact:N?,
            lower:N?,records:Link[],basis:Link[],domains:I[],reasons:I[]}
```

A session directory has `arrivals.jsonl` (one C(Arrival) + LF per accepted frame), `attempt.json` for trials, `blobs/<sha>` for retained bytes and optional `diagnostics.log`. The supervisor atomically commits `seal.json` over exactly those files, excluding itself, after redaction, even for a failed attempt. Redaction of a typed fact invalidates its use. Preserve a sanitized failure with the affected point marked lost if the frame cannot be safely stored. Never silently recompute a producer commitment to make altered evidence pass. Redacted outputs, uploads or snapshots are ungradable. Record affected logical paths in changed. No digest of a raw secret is published.

The immutable design contains `plan.json`, its preparation and preview sessions and referenced staged blobs, including the input and grader trees under separate digests. The execution contains the plan digest and sealed trial directories keyed by scheduled position. A supervisor-owned index outside host write access maps each version ID to `{kind:"design"|"run"|"grade"|"report",parents:I[],files:Tree}` over its entire directory. Grade versions bind the run, seal digests, verifier and grader digests. Report versions bind the run and grade. A verifier starts with a trusted index digest or explicitly reports *integrity relative to supplied root*. Replacing an entire self-consistent archive cannot be detected from that archive alone.

### Replay algorithm

Run these checks in order, without executing code supplied by a host. Keep integrity errors apart from a faithful record of an incomplete run.

1. **Root and identity.** Re-enumerate every tree and hash every member. Check version, binding, key, trial directory, schedule, staged files, code and registered policy digests. Recompute Plan choices, every pair comparison, fingerprints, preview loader and transcript links. Verify every frame shape, byte limit, session, permitted channel and sequence. Replay the state machine in receipt order, with contiguous q/reply matching by sender, nondecreasing offsets and all deadlines. Compare the reconstructed started prefix, wall and termination with Attempt. Flag stale, foreign, duplicate and post-close frames. A corrupt sealed file or impossible identity is an integrity rejection, never an empty View. A producer sequence hole before sealing is a recorded gap or failure, never a repaired stream.
2. **Controls.** Every admitted slot needs exactly one root build, one authorization, a matching drained Row and one terminal from its selected journal or console. Match reserved run/thread, monotonic turn number and final status. Require one delivery disposition, even when presentation is unavailable. For native journal mode require an actual receipt. A console disposition may have null lists and method unknown. Do not fabricate a native receipt from an exit code. Check the fixed origins, recipe, loaded pins, early flag, staged trees, profile, model routes and mounts at ready, construction and finish against the task's own preview. Track late imports by set inclusion and rehash at close. A launch comparison also needs the external route witness. Unacknowledged gates cannot be fixed by a good final file.
3. **Isolation and cuts.** Compare the inspected attempt, daemon, unique resource IDs by role, image IDs, network, limits and mounts to lease and profile. Require verified, no violations, confirmed cleanup, no recovered resources. Invalidate *all* uses of a reused attempt or physical resource across the execution. For each batch require that accepted names equal scheduled names exactly, skipped is empty and visible bytes match the staged digests. Exclude pending names case-insensitively before put and future names afterwards. Record derived files too. A checked inventory proves visibility at that cut only. For continuous nonexposure the supervisor must also withhold future capabilities. For each snapshot require exact planned partition into present paths and ordered missing paths. Missing drafts are observed absences. Validate even failed prefixes. Final files remain a separate cut.
4. **Ownership.** Every fact belongs to one started Slot. A callback delivered during turn 3 may still belong to turn 2. Bind by native IDs, never arrival time or hash. A child start binds a fresh child instance, parent in the same run, optional issuing link, native task and separate build. Require acyclic ancestry, one matching end and supported scope for instance-level conclusions. When child instrumentation is promised, require a child `built → allow → allowed` before the first child operation, and match the StartKid build to that receipt. Its fingerprint need not match the root. A journal-only child can have a null build and yields no construction assurance. For example, two children named `review` have instances `k7` and `k8`. Each may have logical decision 1. A call keyed only by `review` cannot fill either child's ledger. A child build never substitutes for the lead. If only a child token bucket exists it establishes no child count, launch, parent or individual cost. Current assembly capture separates descriptors (`runtime/assembly.py:105-149`), while the bundled observer actually mounts its hooks on the lead (`adapters/deerflow/observer.py:145-156`).
5. **Coverage.** For each selected channel check end digest and count against the received frames, attach time, close after the last covered opportunity, no unresolved gap or open operation, and exact point, role and instance binding. Validate foreign rows even in a partial file. Control point closure follows its mandatory receipt set. Structural closure establishes records received. Enumerating actual occurrences needs a rule below. Check every available cross-source constraint even if the request is weaker. A copied receipt cannot check its source.
6. **Conclusions.** Recompute View for the whole question, then its permitted subscopes. Reconcile individual fields only at like boundaries. Keep source links, observed record count, separately derived expected count, strongest warranted level, reasons and a conservative lower bound of distinct proven occurrences. Two reports of one occurrence count once. Do not sum incomparable floors. Use a requested scope even when no matching rows arrive. No universal claim about all turns, retries or children follows from a strict prefix.

### When zero is earned

`sample` permits an individual positive observation. `closed` permits enumeration of the *captured records*. `reconciled` requires the point's coverage rule with a separate source of expected opportunities and no contradictory observation. The two capture paths can share a failure domain, which must be printed. `independent` additionally requires a supervisor-approved independent, exhaustive witness to the measured predicate. A server's independent request count cannot elevate the host's marker counts or internal decision grouping. Apply the test separately to each field used by a check.

```text
answer(question):
    if no declaration:                              unasked
    if no source was selected:                      unknown(reason)
    if incompatible assertions about the same fact: conflict(links)
    if an owed stream, cut or operation was lost:    lost(prefix, reason)
    if evidence falls short of requested warrant:   unknown(links, reason)
    if rule establishes an exact count k:
        exact = k
        return none if k == 0 else present
    if usable positive rows exist:                  present(exact=null)
    return unknown("no observations, no census")
```

All applicable reasons survive precedence. A selected witness explicitly declaring a missed callback yields lost even if another source establishes expected=1. An intact stream claiming zero against a pass record yields conflict. A zero-length sequence with a valid end alone has observed=0, exact=null. Null observed means no usable enumeration was attempted. A closed empty set meets a request for the captured list, but leaves occurrence state unknown. A sample requires at least one usable record. Exact is null on every unknown, lost or conflict view. A request for confirmed absence can pass only with none at the requested level. Absence of a requested file in a successfully enumerated frozen tree is exact for that cut. A missing inventory is loss. A planned witness with no end, a false drained bit, broken sequence or failed commitment also entails loss. A valid commitment and a peer reporting incompatible totals entail conflict. If a peer merely establishes a missing individual occurrence in an open prefix, retain that fact alongside the loss. Skipped future turns are outside the interval, with a separate `not_started` reason for whole-task questions. A globally invalid seal produces no views.

**census.1.** A census uses one index per slot and subject, with a registered method and the unique preassigned occurrence keys, including an empty list. Require equality of key sets, no extra slot or duplicates and barrier coverage on both paths. For requests use request ID, exchanges use exchange ID, tool entries use `H([response,call,attempt])`, folds use pass IDs where assigned, children use instance ID. For classes with dynamic callers require an exhaustive caller roster first. The issuer must have a real enumeration point such as the only dispatch gate or a transaction log. Recounting the observer's own list is inadmissible. Without a registered exhaustive rule, even perfectly closed streams support only observations. A verifier knows the following rules, never an arbitrary proof program in a data file.

### Point rules

**cuts.1 and receipts.1.** The supervisor's frozen enumeration is the census for a named file at one cut. For an independent file check, reopen the private copy and compare to the supervisor's captured tree. This still only warrants a claim at that cut. Admission is the expected set for store and terminal receipts. A second native receipt for a run is a contradiction, even an identical one. Delivery measures explicit presentations listed across those receipts. An inspected empty presentation list warrants zero reported presentations, while an unavailable presentation mechanism gives unknown. Producing a file, mentioning it in prose and presenting it are different predicates. A named event count is exact *in the captured journal* only with a complete cursor walk and terminal barrier. Journal omission before persistence needs a separate census for a claim about actual events.

For a paginated journal, pin `params.page_limit` and emit `page` before `drained` for each page of the final walk. Start with null after, use the prior last sequence as the exclusive cursor, require strictly increasing sequence numbers and a final short page, including an empty page after an exact multiple. Require the pinned positive limit, no overfull page, no omitted page boundary and exactly one link in order to every prior journal fact of that slot across the walk. Preserve uninterpreted rows as event labels. Require adjacent numbers only if `params.dense=true`. The current gateway walks with limit 2,000 (`runtime/gateway.py:18-23,112-123`). For a streaming journal use `params.page_limit=null`, no pages and an approved terminal flush barrier. These checks cover the exported view. A service can omit an event from its own export.

**attempts.1.** For each instance, number logical opens from 1 in entry order, close exactly once, and assign each physical attempt to an open logical call. Number those from 1 without gaps per decision. Require a unique request ID per slot. Never use a global current caller in concurrent branches. Require the pair logical/attempt both null when the logical boundary is unavailable. Distinct attempts with identical bodies remain distinct. One decision can end before any model request. For a script with a repeated step, match every driver entry to its ordinal attempt, configured failure schedule and returned response ID. Distinguish a raised fault from a blocked entry with no response. Under a pinned one-to-one scripted route, compare an independently collected Play at driver entry with every physical request by propagated ID, including failed attempts. If unavailable, only a certified serial bijection with equal ordered ledgers suffices. Missing peers are loss. A transport that batches, caches or retries uses an explicit one-to-many exchange relation, with null request link when unknown, and cannot supply that bijection. Validate parts, nonnegative marker counts for exactly the planned literals, system null iff zero blocks, and recompute the names digest. A literal missing from the observed marker map is unmeasured. A measured zero is a direct substring count at this view, conditional on the pinned measurement implementation.

**tools.1.** Check one enter then one leave per (Slot,Who,point,response,call,attempt). Require a unique issuing response and call when using a result across views. Attempts are contiguous by entry, even if completions reverse. One visible attempt may enclose two inner attempts. Do not zip the two lists. Missing entry or leave is a gap. Silence inside cannot distinguish a refusal from an omitted observation without an independently enumerated inner boundary. Use the whole key except placement and attempt for the family, and a unique message ID if available for a particular retained result. Never match by content alone. Keep journal, inner, outer, state and later request distinct. A pre-processing status of success and later error stamp are compatible. Incompatible stamps asserted for the same final position by two witnesses conflict.

For Candle trajectory metrics count journal results once. Prefer the matched retained stamp, then journal stamp. Match unique message ID first, otherwise only a unique call with at least one missing message ID and no incompatible origin. A valid stamp yields success, partial_success or error. Absent stamp plus an explicit error status is error, otherwise unknown. An unrecognized stamp is unknown. One unknown makes tool_errors null while known error types still count. Text beginning with “Error” supplies no classification (`core/metrics.py:163-233`).

**fold.1.** This rule answers “how many completed summarization passes are supported by the host's journal, observer and final state?” It deliberately has a ceiling of reconciled. The host's journal is best effort (`core/evidence/compaction.py:1-36`). For “no internal fold occurred even if the host lies”, add an independent enumeration of every commit at the enforced history store or refuse that level.

1. Require the whole planned thread, every run successful without stop, terminal and delivery barriers, final readable bound state, correct app registration, closed callback channel after shutdown and no reported gaps. Verify every fold's native task against its subject. For the current lead mapping it must equal the run ID (`adapters/deerflow/compaction.py:39-55`). Missing task binding cannot be reconstructed from hashes.
2. Count completed pass entries by slot in journal order. A cache skip can yield one pass with no model call. A pass can consume several summary answers. On the scripted route reconcile the summary plays, journal answers and receipts, check input/output hashes and marker validity, reject failed or abandoned summaries and unpaired answers. Consume links once within a run. Preserve `skipped` explicitly. No receipt is needed for a true skip. This separates a pass from a summarizer invocation (`runtime/trial.py:230-262`).
3. Require exactly that many notifications. Match by pass ID or a unique order-preserving correspondence within the run. Check removed equals the source count and the pass count when given. Construct ordered lead message positions from user, assistant and tool journal rows, excluding middleware. Eligible sources precede the pass, except its own run's user input may be journaled late. Order parallel tool results by issuing response and call index. A validated complete outer record supplies at most one alternative hash for the **same** position, via a unique same-run message ID or, when absent, response and call. Both hashes consume that one position.
4. Reserve uniquely retained IDs first. Find an injective assignment of all source hashes and competing retained copies to eligible positions. Require increasing position order within each pass, no reuse across passes and no taking a retained position. Try ordered candidates with backtracking bounded to 100,000 candidate visits. Exhaustion gives unknown, impossibility with complete sources gives conflict. Multiple assignments justify existence only. Do not claim exact provenance of identical messages. See `core/evidence/compaction.py:160-223,226-325,328-373`. The kept count and transform version remain observer claims unless a separate pre/post cut witnesses them.
5. For a positive count require the last fold output to equal H of the actual final summary string. A later escaped prompt projection is unsuitable (`API/compaction.py:14-28`). For zero require no passes, notifications or pending summaries, and a complete state with no summary. The three-turn negative task additionally checks all three requests in order and zero summary activity. A missing request with otherwise reconciled zero can fail that behavior check. Do not use the expected answer as a prerequisite for admitting evidence.

**accounting.1.** Preserve the separate populations of physical attempts, logged answers, metered exchanges and charged calls. Only journal model answers qualify for the Candle response metrics. A printed line can be locally generated. In a console-only trial keep those metrics unavailable and grade metered costs only for a closed, enforced route. Per run, sum journal answer charges into a floor vector (calls, input, output, total, lead, child, middleware). Count all answers for floor calls, and keep the lead answer count separately. If total is absent or zero with known components use their sum for Candle arithmetic. Track missing fields alongside numeric floors. Count only declared outgoing actions on answers for tool_calls. Lead answers alone supply lead_turns, lead_input_tokens, summed latency_ms and cache reads. Cache is null with no lead answer or any missing count. Flag cache outside [0, lead_input_tokens] and exclude it from cache ratios.

Use a run row with total or both token components, no positive missing-usage bucket and no component below the event floor. The call comparison for Candle uses **lead** answer count. Use zero for a missing numeric term only in the historical floor arithmetic. Keep missingness on the evidence view. External charges may add tokens without counted calls. Otherwise mark usage_complete false and take componentwise maxima against the full vector, run by run, then sum. Below-floor assertions are cost conflicts. A valid aggregate can exceed the visible floor. Never add the row to its events. When present, independently metered evidence for the same population must agree, with explicit missing fields or unmatched billed exchanges reducing coverage. Preserve a separate unknown category and never infer per-child attribution by division. A missing bucket leaves the count unknown. `usage_complete` is Candle's “no detected gap” measure, weaker than independently exhaustive accounting (`core/bundle.py:310-344`, `core/metrics.py:71-160,253-292,350-410`).

Suppose a lead answer costs 8 in and 2 out, a child costs 4 and 1, and a summary costs 3 and 1. A row reporting 15 in, 4 out, 19 total and a 10/5/4 split agrees. If the journal exposes only the lead and summary, its floor is 14 and the 5 child tokens remain category-only. If it exposes all three and the row says 16 total, keep 19 as the diagnostic floor, report the conflict and exclude the cost pair. A later run overreporting by 3 cannot cancel this discrepancy. With no measured lead cache on one turn the trial cache remains unknown.

## Grading contract

Host adapters may translate exception classes, fallback metadata and retry warnings to Error. They never emit a grade, a check pass or a pair inclusion bit. Bind a fallback to the final assistant response in a verified final state. Retain the native type, HTTP status, basis and stable reason code. Convert host-specific log matches into scoped Error facts at the bridge. Preserve their weaker basis. Core uses no free-text error matching. In the current bridge map worker shutdown, orphan recovery and interrupted streams to infra. Map resource, loop, recursion, child and model-length guards to limit. Safety remains behavior. Preserve the native code for flags. Prefer the first infra stop over the first limit over the last nonempty other stop, across all runs (`core/triage.py:24-65,174-195`).

Apply this priority to a sealed trial.

1. Integrity rejection, changed graded bytes, invalid design, foreign or shared resource → evaluation error. A faithfully recorded setup, mount, admission, collection, cleanup or forced-kill failure → blocked. A timeout without a started run in the run phase is blocked. Waiting for input on any turn, missing required native receipts, and infrastructure stops also block. A clarification message alone leaves the disposition open.
2. On terminal error, a script fault is evaluation error. Use bound structured fallback first, including a non-provider decision. Without it inspect the last run’s error tail after the last successful lead response, most recent model errors first, then run errors. Account or model unavailable, authentication, quota, throttling, transport, admission, provider busy, empty responses and similar provider failures block. Keep context overflow and generic fallback separate, and flag unclassified errors. A pending provider retry at wall cancellation blocks only if tied to the last interrupted action, including empty-response retries. A recovered 429 cannot classify a later timeout. After these checks a failed run without usable state or a positive agent-owned cause is blocked (`core/triage.py:462-492,515-565,602-651,841-928`).
3. Give each probe a read-only, arm-blind view of just its declared facts, graded files, parameters and private task reference data. Include delivery, file existence, strict JSON, event minimum and Python probe checks. A count API raises unless exact is known. A positive-only API returns identified rows with provenance. No direct access to sibling trial directories, hidden answer data by the agent or undeclared witness feeds. A check without its required level, a broken probe, or a failed **declared** precondition yields evaluation error. A normal false check remains a behavioral result. A report-only gap is shown with its reason. A cost-only inconsistency removes cost eligibility. Any disputed metric needed for a check is unavailable to that check.
4. After check errors, a valid wall stop, a run timeout, a limit stop, or known total **strictly greater than** max_tokens gives budget, including an undisputed floor over the cap. A disputed excess alone cannot establish budget. Otherwise behavior. Blocked and evaluation errors have passed=null. Both budget and behavior use the conjunction of scored checks, including credit for an already completed deliverable (`core/grade.py:403-438`, `core/triage.py:965-1005`). Pair by task and repetition only within a plan. Reject missing, duplicate, unverified, mismatched-grader, unscored, drifted or policy-ineligible pairs. Cost pairs further require both usage_complete with no cost conflict. Keep unpaired inventory and per-point coverage including losses (`core/report.py:248-410,479-514`).

**Probe translation.** Preserve frozen semantics when porting new designs. The CSV task checks presentation independently of strict file parsing and exact decimal totals (`tasks/deliver-csv-summary/task.yaml:13-16`, `tasks/deliver-csv-summary/probe.py:23-62`, `core/checks.py:73-99,284-318`). Prompt probes join a stamped state result to an issuing action and a subsequent physical request containing the action before the corresponding tool part and a counted envelope. Use first attempts for durable-handle onset, every attempt for prompt stability, contract presence and duplicates. Preserve explicit artifact handles and the native logical reference string. The retry check is a normal check unless the definition marks it a precondition (`tasks/system-stable-tool-result/task.yaml:8-13`, `tasks/system-stable-tool-result/probe.py:59-104`, `tasks/system-stable-first-durable/probe.py:108-150`). The fold probes require the right count as a scenario, compare ordered hashes, kept count and current request, and report the summary instruction marker without knowing the arm (`tasks/compaction-single/probe.py:56-93,96-143`, `tasks/compaction-none/probe.py:43-79`).

### Four short derivations

* **Per-turn upload.** With seed `a.csv`, turn 1 sends nothing and requests `outputs/draft`. A successful inventory plus snapshot `[slot1,{},["outputs/draft"]]` proves the draft was absent then. Before turn 2 the uploads inventory contains only `a.csv`. Send `{"b.csv":bh}` with bh the frozen Blob, require `accepted=["b.csv"]`, no skips and after inventory `{"a.csv":ah,"b.csv":bh}`. Only then authorize the second text. The final tree can contain a draft without changing the earlier observation. A before inventory containing `B.csv` invalidates exposure. A missing snapshot frame is loss.
* **Child.** In slot `[2,"T","R2"]`, the lead `["lead","R2",null]` issues a delegation at `["j",17]`. Its child_start value is `[["child","k7","review"],["lead","R2",null],"task7",["j",17],null]`. The next child answer has Who `["child","k7","review"]` and five charged tokens. Close with child_end `[["child","k7","review"],"success",null]`. These rows support one observed invocation and a five-token floor, with no builder or prompt evidence for that child. A second invocation called review needs a fresh key.
* **Positive fold.** In slot 3, the summary response at `["j",26]` consumes one successful summary Play. The pass `["p1",4,false,[["j",26]]]` and a Fold for `p1` agree on four removals. If the four earlier journal positions have hashes `[A,B,B,C]`, an observer reporting that sequence needs *both* B positions. A retained message occupying either B makes the assignment impossible unless another eligible B exists. With the four positions free, two kept messages, and the last output equal to Stored.summary, the pass contributes one. It makes no claim about the number of later requests containing a summary.
* **Confirmed zero.** For the planned three successful slots of `compaction-none`, take three journal terminal cuts, a correctly mounted fold observer with end `[0,H([]),true]`, zero pass rows, no pending summarizer activity and a final complete thread with no summary. The fold rule returns `(state=none,observed=0,expected=0,exact=0,level=reconciled)` with links to all cuts, state, mount and end. A gap on that same callback stream gives lost. One pass plus a clean zero claim gives conflict. No fold capability gives unknown for an optional request. If independent truth is required the shared host domain fails resolution. The history probe separately compares the three ordered human hashes. For the positive companion, the expected turn is 3, four sources and kept=2, from `tasks/compaction-single/hidden/expected.json:2-10`. Count only the template marker before history because the first user input itself quotes that heading (`tasks/compaction-single/task.yaml:5-8`).

## Worked wire turns

Both examples start just before `start` in a fresh one-turn treatment trial. The shared prefix has c frames 1–10 for spawn, open, lease, bind, then inventory/put/inventory for each of batches 0 and 1. The corresponding a frames are hello, ready, stored and stored, and e frame 1 is leased. The thread is T, session D or X, with native IDs in D and assigned IDs in X. In assigned mode the session supplies the thread binding and the start token is the run ID. All example inputs and counts are illustrative. Each tape continues through release. Previews, approved provider definitions and leases are prior inputs. The short generator below expands repeated frames, sequence numbers, body hashes and end commitments into literal JSONL. It also checks the two tapes, a damaged copy and the zero branch of the fold rule in memory. It implements a subset of the verifier for these fixtures.

### D · DeerFlow, one tool and a retry

A synthetic lead turn asks to list the uploads. Add inner and outer observers and a script-side entry recorder to the two model hooks. Use a tiny scripted `ls` fixture with a 429 on the first answering attempt, following the retry pattern of `scripted/system-stable-tool-result.yaml:2-5`. The simplified prompt has one tracked literal `contract`. The final walk has seven journal rows on a single page. The ordinary upload inventory contains `note.txt` with bytes `lantern` plus LF. The following are actual frames in the resulting sequence, with intervening lines left to the generator.

```jsonl
["D","a",5,"started",[11,"R",[1,"T","R"]]]
["D","d",1,"fact",[[1,"T","R"],["lead","R",null],"decision",[1,"open"]]]
["D","o",1,"fact",[[1,"T","R"],["lead","R",null],"enter",["scripted:0:0","call_0_0_0",1]]]
["D","i",1,"fact",[[1,"T","R"],["lead","R",null],"enter",["scripted:0:0","call_0_0_0",1]]]
["D","j",6,"fact",[[1,"T","R"],["lead","R",null],"delivery",{"method":"receipt","presented":[],"produced":[]}]]
["D","j",7,"fact",[[1,"T","R"],["lead","R",null],"terminal",["success",null]]]
```

### X · A CLI with no hooks

Launch an explicitly selected CLI binary in an empty isolated work directory with a private scripted model endpoint. Its only public behavior assumed here is that it accepts one user text, emits a final line and exits. The bridge prepares the argv and executable identity before spawning the agent, then observes the line and exit. The supervisor restricts outbound model traffic to a fresh per-turn endpoint. That endpoint sees a single request and returns OK. An optional physical request need resolves to `{"need":"prompt","source":null,"support":[],"rule":null,"why":"unsupported"}`. No plugin is injected. The budget here has wall time only. A task requiring a graph step cap or a middleware view would have been refused. The proposed offline CLI harness makes no assumptions about a particular binary’s flags or event dialect.

```jsonl
["X","a",5,"started",[11,"R",[1,"T","R"]]]
["X","c",13,"process",["spawn","agent",null,"run"]]
["X","c",14,"process",["exit","agent",0,"run"]]
["X","stdout",2,"fact",[[1,"T","R"],["lead","R",null],"delivery",{"method":"unknown","presented":null,"produced":null}]]
["X","stdout",3,"fact",[[1,"T","R"],["lead","R",null],"terminal",["success",null]]]
```

### Wire fixture and executable checks

```python
import hashlib, json
from collections import Counter

def C(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()

def h(b):
    return hashlib.sha256(b).hexdigest()

def H(x):
    return h(C(x))

def blob(text):
    b = text.encode()
    return [h(b), len(b)]

S = [1, "T", "R"]
L = ["lead", "R", None]
U = ["unknown", None, None]
call = "call_0_0_0"
issue = "scripted:0:0"
normal = ["success", None]

def msg(mid, role, text, calls=(), result=None):
    return dict(id=mid, role=role, content=H(text), calls=list(calls), result=result,
                origin=S, invalid_calls=0, empty=not text)

def charge(model, i, o):
    return dict(model=model, tokens=dict(input=i, output=o, total=i+o, cache_read=None),
                latency_ms=None)

def tape(sid, text, steps, identity, mounts, load, lease, profile, body):
    out = []
    counts = Counter(c=10, a=4, e=1)
    def send(src, tag, data):
        counts[src] += 1
        out.append([sid, src, counts[src], tag, data])
        return counts[src]
    def cmd(tag, *data):
        return send("c", tag, list(data))
    def fact(src, kind, value, who=L):
        send(src, "fact", [S, who, kind, value])
    q = cmd("start", 1, "R", blob(text), steps, 290000000)
    send("a", "started", [q, "R", S])
    fp = H(identity)
    build = dict(identity=identity, requested=None, build={}, fingerprint=fp, mounts=mounts)
    send("a", "built", [S, L, build])
    q = cmd("allow", S, L, fp)
    send("a", "allowed", [q])
    row, files = body(fact, cmd)
    q = cmd("poll", S)
    send("a", "progress", [q, "finished", *normal])
    q = cmd("drain", S)
    if "j" in counts:
        send("j", "page", [S, None, 2000, [[n, ["j", n]] for n in range(1, counts["j"]+1)]])
    send("a", "drained", [q, row])
    cmd("snapshot", S, {}, [])
    cmd("files", files)
    q = cmd("finish", [S])
    send("a", "finished", [q, load, True])
    for src in sorted(set(counts) - {"a", "c", "e"}):
        rows = [r for r in out if r[1] == src]
        send(src, "end", [sum(r[3]=="fact" for r in rows), H(rows), True])
    q = cmd("shutdown")
    send("a", "bye", [q])
    cmd("process", "exit", "bridge", 0, "shutdown")
    q = cmd("inspect", lease)
    inspection = dict(lease=lease, ids={}, images={}, network=profile["network"],
                      cpus=None, memory_bytes=None, mounts={}, violations=[], verified=True)
    send("e", "inspected", [q, inspection])
    q = cmd("release", lease)
    send("e", "released", [q, lease, "confirmed", []])
    return out

def hooked(fact, cmd):
    human = msg("u", "user", "List uploads")
    ai = msg(issue, "assistant", "", [[call, "ls", H({})]])
    raw = dict(id="m", call=call, name="ls", chars=8, content=H("note.txt"),
               status="success", stamp=None, edits=[])
    visible = dict(raw, stamp=["success", None, "tool_return"])
    tool = msg("m", "tool", "note.txt", result=visible)
    answer = msg("scripted:0:1", "assistant", "Done")
    err = dict(at="model", **{"class":"provider"}, code="rate", http=429,
               native_type="ScriptedProviderError", request="p2",
               retry="pending", basis="exception")
    fact("j", "message", human)
    parts = [["human", "List uploads", []]]
    for n, logical, attempt, reply, bill in [
        (1, 1, 1, ai, charge("scripted", 30, 10)),
        (2, 2, 1, None, None),
        (3, 2, 2, answer, charge("scripted", 50, 1))
    ]:
        if attempt == 1:
            fact("d", "decision", [logical, "open"])
        rid = "p" + str(n)
        messages = [[k, role, len(s), h(s.encode()), ids]
                    for k, (role, s, ids) in enumerate(parts)]
        fact("p", "request", dict(id=rid, logical=logical, attempt=attempt,
             messages=messages, system=H(["contract"]), blocks=1, tools=["ls"],
             tools_hash=H(["ls"]), markers={"contract":1}, tokens=None))
        fact("s", "play", dict(id="s"+str(n), request=rid, turn=0, step=logical-1,
             attempt=attempt, input=H(["driver", parts]), messages=len(parts)+1,
             tokens=None, outcome="answered" if reply else "raised",
             response=reply["id"] if reply else None, summary=None, charge=bill,
             error=None if reply else err))
        if not reply:
            fact("j", "error", err)
            continue
        fact("j", "answer", dict(message=reply, request=rid, charge=bill, summary=None))
        fact("d", "decision", [logical, "close"])
        if n == 1:
            key = [issue, call, 1]
            fact("o", "enter", key)
            fact("i", "enter", key)
            fact("i", "leave", [key, ["returned", "message", [raw], 0]])
            fact("j", "message", dict(tool, result=raw))
            fact("o", "leave", [key, ["returned", "message", [visible], 0]])
            parts.extend([["ai", "", [call]], ["tool", "note.txt", [call]]])
    fact("j", "delivery", dict(presented=[], produced=[], method="receipt"))
    fact("j", "terminal", normal)
    fact("state", "state", dict(at=S, trace="t", messages=[human, ai, tool, answer],
         summary=None, artifacts=[], fallback=None, complete=True))
    totals = dict(calls=2, input=80, output=11, total=91, lead=91, child=0,
                  middleware=0, unknown=0, missing={}, basis="reported")
    return (dict(slot=S, status="success", stop=None, trace="t", usage=totals),
            {"uploads/note.txt":blob("lantern\n")})

def hookless(fact, cmd):
    cmd("process", "spawn", "agent", None, "run")
    bill = charge("stub-B", 9, 1)
    fact("server", "exchange", dict(id="w1", request=None, model="stub-B",
         body=H({"input":"Say OK"}), response=H({"output":"OK"}),
         outcome="answered", http=200, charge=bill), U)
    fact("stdout", "answer", dict(message=msg("line1", "assistant", "OK"),
         request=None, charge=None, summary=None))
    cmd("process", "exit", "agent", 0, "run")
    fact("stdout", "delivery", dict(presented=None, produced=None, method="unknown"))
    fact("stdout", "terminal", normal)
    totals = dict(calls=1, input=9, output=1, total=10, lead=None, child=None,
                  middleware=None, unknown=10, missing={}, basis="metered")
    return dict(slot=S, status="success", stop=None, trace=None, usage=totals), {}

def example(sid, text, steps, identity, points, callback):
    profile = dict(id="files", version=1, driver="local", sandbox="files", network="none",
                   capabilities=["files"], versions={}, images={}, resolved={}, cpus=None,
                   memory_bytes=None, resources=[], mounts={})
    lease = dict(attempt="lease-"+sid, driver="local", daemon=None, prefix=None, profile=H(profile))
    mounts = []
    for p, point in sorted(points.items(), key=lambda pair: pair[1]):
        desc = dict(id=p, party="observer", domain="host", where="observer", point=point,
                    version=1, code=H(["hook", p]), roles=["lead"], mount="actor",
                    order=0, params={"markers":{"contract":"contract"}} if p=="p" else {},
                    parents=[], offline_only=True)
        mounts.append([p, H(desc), 1])
    model = identity["value"]["model"]
    routes = [dict(model=model, engine="fixture", mode="script", roles=["lead"],
                   accounting="answer.1")]
    # Opaque pins stand in for the prior bind and measured settings in this suffix.
    load = dict(recipe=H(["bound", sid]), origins={"entry":"subject"}, settings=H(["settings", sid]),
                pins={}, installed={}, tree=None, loaded={}, unloaded=[], routes=routes, early=False)
    return tape(sid, text, steps, identity, mounts, load, lease, profile, callback)

hooks = dict(d="decision", p="physical", i="inner", o="outer")
effective = dict(namespace="test", agent="lead", model="scripted", params={}, thinking=False,
                 effort=None, prompt=H("contract"), deferred=[], skills=[], policies={},
                 tools=[dict(name="ls", description=H("List"), schema=H({}), source="local",
                             server=None, transport=None)],
                 layers=[dict(name=x, module="fixture", extension=k, params={})
                         for k, x in hooks.items()])
launch = dict(executable=H("cli-build"), argv=["--model", "stub-B"], config={},
              input_tree=H({}), model="stub-B", route="local-fixture")
D = example("D", "List uploads", ["graph", 1000],
            dict(kind="effective", value=effective), hooks, hooked)
X = example("X", "Say OK", None, dict(kind="launch", value=launch), {}, hookless)

def verify_suffix(rows, expected):
    seq = Counter(c=10, a=4, e=1)
    closed, logs = set(), {src:[] for src in expected}
    for r in rows:
        sid, src, n, tag, body = r
        seq[src] += 1
        assert sid == rows[0][0] and n == seq[src] and src not in closed
        if tag == "fact":
            assert body[0] == S
            logs[src].append(r)
        if tag == "page":
            assert src == "j" and body == [S, None, 2000, [[row[2], ["j", row[2]]] for row in logs[src]]]
            logs[src].append(r)
        if tag == "end":
            assert body == [sum(a[3]=="fact" for a in logs[src]), H(logs[src]), True]
            closed.add(src)
    assert closed == set(expected)
    assert sum(r[3]=="page" for r in rows) == int("j" in expected)
    def values(kind):
        return [b[3] for _,_,_,tag,b in rows if tag=="fact" and b[2]==kind]
    assert values("terminal") == [normal] and len(values("delivery")) == 1
    assert [r[4][1]["slot"] for r in rows if r[3]=="drained"] == [S]
    assert [r[4][1]["status"] for r in rows if r[3]=="drained"] == [normal[0]]
    return values

providers = [*hooks, "s", "j", "state"]
dv = verify_suffix(D, providers)
xv = verify_suffix(X, ["stdout", "server"])
assert [(p["logical"], p["attempt"]) for p in dv("request")] == [(1,1),(2,1),(2,2)]
assert [p["id"] for p in dv("request")] == [p["request"] for p in dv("play")]
assert sum(a["charge"]["tokens"]["total"] for a in dv("answer")) == 91
assert dv("leave")[0][1][2][0]["stamp"] is None
assert dv("leave")[1][1][2][0]["stamp"][0] == "success"
assert xv("exchange")[0]["charge"]["tokens"]["total"] == 10
assert xv("delivery")[0]["presented"] is None and not xv("request")
try:
    verify_suffix([r for r in D if r[1:3] != ["p", 2]], providers)
except AssertionError:
    pass
else:
    raise AssertionError("lost retry accepted")
# Empty callback stream only. Assume validated bindings, successful whole thread,
# mounts, completed summary ledger, readable state and closed journal unless lost.
def empty_fold(*, selected=True, end=(0, H([]), True), gap=False, passes=0,
               summary=None, lost=False, independent=False, commits=None):
    if not selected:
        return "unknown", None
    if lost or gap or end != (0, H([]), True):
        return "lost", None
    if passes or summary is not None or commits:
        return "conflict", None
    if independent and commits is None:  # No approved exhaustive external census.
        return "unknown", None
    return "none", 0

assert empty_fold() == ("none", 0)
assert empty_fold(selected=False) == ("unknown", None)
assert empty_fold(end=None) == ("lost", None)
assert empty_fold(gap=True, passes=1) == ("lost", None)
assert empty_fold(passes=1) == ("conflict", None)
assert empty_fold(summary=H("")) == ("conflict", None)
assert empty_fold(independent=True) == ("unknown", None)
assert empty_fold(independent=True, commits=[]) == ("none", 0)
assert empty_fold(independent=True, commits=["hidden"]) == ("conflict", None)
for frame in D + X:
    print(C(frame).decode())
```

**Read D.** The journal and inner result are unstamped. The outer and retained copies agree on success. The later requests carry that action and result ID. Three physical entries match three driver entries, two decisions and two charged answers. The recovered error leaves behavior eligible. Usage is 80 input, 11 output, cache unknown, one tool call, zero known tool errors with complete outcome classification. The prompt is stable in this tiny fixture. No claim about the real tool implementation follows from either placement.

**Read X.** A supervisor-owned console reader captured a line hashing to `H("OK")`. The endpoint reports one exchange and 10 metered tokens of unknown caller. Equality of the two texts alone cannot link the exchange causally to that line. A check on the emitted line can pass. There is no middleware, retry-grouping, retained-state, file-presentation or per-caller coverage. Total observed exchanges are meaningful within the forced route. Even one exchange does not warrant zero internal retries. The endpoint uses a local control channel outside the agent's general network access. The illustrative argv belongs to the fixture. In D and X, the synthetic load hashes stand for pinned inputs outside the suffix. The fixture never validates a complete Plan.

## Keeping existing archives gradable

Dispatch by the outer format before decoding a trial. A v1 protocol session requires its plan and index bindings. Never fall back to the legacy decoder after a failed new-format check. Keep the old format-specific code and compatibility imports in an offline distribution outside the neutral engine. It reads the original bytes and produces grades by the rules at capture. No checkout, model, installed bridge or reassembly is needed. A translated display view may quote a historical judgment with its basis. It cannot retrospectively add a witness.

1. For `agent-task-archive.v1`, look up the recorded run entry and check the whole member fingerprint before **and after** reading. Bind the new grade version to that execution/evidence digest, keep the old grades, and bind a new report to the selected grade digest. Retain separate validation, design, run, grade and report references (`core/archive.py:29,41-55,449-493`, `core/verification.py:17-34`).
2. For old run directories use the schema-2 record validator and exact historical seal algorithm. A present unreadable plan fails. A seal whose plan disappeared fails. Only evidence already unplanned and unsealed can use the manual mode, with unknown planned coverage. Refuse unrecognized schema versions. Check raw experiment digest, directory key, execution, order, exact sealed membership, regular files and their digests. Preserve the historical file list, including optional environment, turns, script progress, subject, trial, runs, events, state, user-data manifest, gateway log and observation manifest. Verify outputs, snapshots and observations transitively. Do not newly require an assembly file in that seal (`core/bundle.py:68-110,565-661,777-791`).
3. No evidence plan means an empty one. No selected observers means no observation directory. Otherwise run the original manifest, placement, count, order, origin, mount, run and compaction checks including their historical fallback when there are no complete visible tool results. Keep missing/partial/complete and optional/unrequested semantics. The reader's `require()` alone can return a partial list. Preserve the grader's separate completeness gate. Preserve the report's distinction between `no_calls_observed` and `no_events_confirmed` (`core/evidence/resolve.py:263-269`, `core/evidence/manifest.py:148-242,298-317`, `core/evidence/reader.py:61-83`, `core/grade.py:272-292`, `core/report.py:117-142`).
4. Keep pre-comparison config pairing and comparison v1 policy 1. For comparison v2 match the recorded policy exactly against its registered version. Retain both source receipt origin versions, fixed materials, optional legacy environment and resource checks (`core/interventions/registry.py:49-67`, `core/materials/harness.py:34-42,228-234`, `core/environment.py:131-161`). A plan that can be graded might no longer be executable.
5. Stage a private verified grader copy, including hidden bytes. Preserve the original probe context, response/status dictionaries, tool stamp helpers and compatibility modules (`src/scripts/benchmark/agent_tasks/bundle.py:1-5`, `src/scripts/benchmark/agent_tasks/checks.py:1-6`, `tasks/system-stable-tool-result/probe.py:25-35`). Run only accepted evaluator code in an isolated offline process. A deliberate grader override must retain the task input digest, gets its own grader digest and is labeled changed. Never edit or reseal the run (`core/grade.py:490-530,630-683`). Test both an invalid checkout and byte preservation as in `tests/test_candle.py:46-73`.

## Host needs and executable checks

A migration ledger follows. R means `tests/test_bench_agent_tasks_run.py`, G means `tests/test_bench_agent_tasks_grade.py`, and T means `tests/test_bench_agent_tasks.py`. The numbers locate executable tests of today's behavior, **not verified** here. Each last column also specifies the observable predicate for the same fixture through the protocol. These are acceptance targets for a bridge implementation. The wire block above runs a deliberately smaller subset. Run it from the repository root to print the frames and check the assertions.

```sh
python3 -B -c 'from pathlib import Path; exec(Path("lab/round1/design-evidence.md").read_text().split("```python\n",1)[1].split("\n```",1)[0])'
```

| Need and current location | Protocol element | Test anchor and predicate |
|---|---|---|
| Explicit host selection, pinned interpreter, import origins, code parts and dependency drift (`adapters/deerflow/host.py:12-43`, `core/plan.py:677-694,714-764`) | hello, Code, Load | R:4825,5889,5904 · wrong origin or changed executable refuses before a model |
| Static task validation, interaction, capability, local normalization (`core/plan.py:293-323`, `core/spec.py:591-615`) | check, CheckOut, Profile | `tests/test_candle.py:29-43`, T:435, R:504,867 · static validation needs no host, unsupported mode or renamed seed refuses |
| Profile probe, pinned images, versions and admission (`core/environment.py:34-92`, `runtime/environments/aio_docker.py:102-169`, `runtime/environments/aio_provider.py:89-137`) | probe, lease, inspect | R:236,311,367,463 · retag, wrong mount or swallowed admission violation fails |
| Crash recovery, resource uniqueness and cleanup (`runtime/environments/attempt.py:14-45`, `core/grade.py:644-659`) | Inspect, released | R:389,444, G:3544,3565 · foreign daemon never cleaned by name, reuse invalidates both, pending stops schedule |
| Merged config, context, owned paths/classes, loaded pins, steps (`core/config.py:60-115,215-261,321-357`, `runtime/assembly.py:187-227`) | CheckIn, Recipe, Budget, Load | R:164,709,764,795,831,852 · reject hidden overrides, wrong pins or clamp |
| Live authorization, credential hygiene and isolated homes (`core/plan.py:195-210,430-455`, `core/config.py:471-515,611-644`) | Intent.mode, routes, refs, changed | R:524,581,722,899,2425,5051 · no hidden secondary route, ambient secret or leaked diagnostic |
| Staged task, script and paired execution drift (`core/run.py:20-28,55-96`, `core/spec.py:308-309,562-588`) | Task, Key, Plan | R:205,1483,4781 · changed staged copy stops, never resample order |
| Provider selection, optional scope and actual mounts (`core/plan.py:525-539`, `core/evidence/resolve.py:121-210`, `runtime/assembly.py:38-95`) | Need, Provider, Choice, Mount | G:4812,4872,4901, R:4181,4211,4259 · missing required refuses, optional explains, duplicate hook blocks |
| Distinct effective preview, secret alias, actual root per turn (`runtime/assembly.py:152-184,255-298`, `runtime/trial.py:148-185`) | previewed, equality, built, allow | R:2679,3183,3205, G:3628 · default alias refuses, runtime mismatch disqualifies even at timeout |
| Patch restrictions, load and settings evidence (`core/materials/harness.py:122-225`, `runtime/worker.py:61-140`) | Source, Load | R:3947,4032,4089,4156 · reject unrelated imports or settings drift even with matching descriptor |
| Fixed catalogs, body swap and activation (`core/materials/skill.py:35-99`, `core/materials/prepared.py:71-88`) | Skill, activation | R:3736,3778,3805,3868 · reject changed sibling, header or activated text |
| Script validation, routing, retry, blocking and summary (`runtime/scripted_model.py:149-184,215-233,319-386`) | Script, Play, Receipt | R:923,2523,2562,2604 · no step loss under trimming, no silent foreign caller fallback |
| Fresh user/thread, seeds, turn uploads, edits and snapshots (`runtime/gateway.py:77-104,264-366`, `core/turns.py:55-82`) | ready, put, inventory, snapshot | R:880,5722,5806,5831 · verify stored bytes, persistent edits, missing drafts, no next material on stop |
| Admission, budget race, stop, pagination and delayed terminal (`runtime/gateway.py:106-130,144-200,203-257`) | start, poll, cancel, drain | R:1612,1629,1641,1662,1683,1706 · finalization retry once admitted is forbidden, never count incomplete pages |
| Interrupt, progress, hung worker, torn prefix and salvage (`runtime/process.py:208-293,330-370`, `runtime/collector.py:332-363`) | phase, process, failure, Attempt | R:1980,2274,2300,3023,4445 · expose phase/count only, reap and seal, no clean end inferred |
| Final files, optional state, delivery and ownership (`runtime/trial.py:196-226`, `core/triage.py:710-827`) | files, Stored, Delivery, Terminal | R:1726, G:2024,2829,2872 · produced-only earns no delivery credit, no foreign receipt can grant credit |
| Logical/physical attempts, request facts and trimming estimates (`runtime/collector.py:110-126`, `core/evidence/records.py:158-195`) | Decision, Request, Trim, Play | R:4579,4638,4671, G:4915 · every retry preserved, calibration cannot answer an observed-boundary question |
| Child isolation, aggregate costs and cache (`runtime/assembly.py:230-243`, `core/metrics.py:253-292,383-410`) | StartKid, EndKid, Totals, Charge | R:1751, G:877,3018,3887,3910 · separate child builds, per-run floors, unknown cache distinct from zero |
| Tool attempts, error provenance and post-processing (`core/evidence/records.py:372-399`, `core/metrics.py:163-233`) | enter, leave, Result, Stamp | R:3390,3447, G:789,6260,6533,6568 · reversed completion valid, reused IDs scoped, no invented success |
| Delayed compaction, ordered removal, cached summaries and confirmed zeros (`runtime/collector.py:212-247`, `core/evidence/compaction.py:328-402`) | Fold, Pass, Stored, Receipt, end | R:4295,4380,4415, G:5795,5988,6034 · missing drain never confirms zero, no double-spending a position |
| Limit, transport, fallback and retry attribution (`core/triage.py:515-565,602-651,832-928`) | Row, Error, Stop | R:2904,2919, G:2457,3145,3769 · recovered error does not block, pending retry does, waiting excluded |
| Tamper detection and partial evidence (`runtime/process.py:380-437`, `core/evidence/manifest.py:148-242`) | Seal, Arrival, gap, View | G:5057,5069,6181 · reject foreign scope, extra member and altered bytes before grading |
| Offline checks, probes, preconditions and report coverage (`core/checks.py:368-428`, `core/grade.py:404-438`, `core/report.py:293-410`) | Need, View, Key, grade and report parents | G:146,2733,5277,5358 · exact negative checks, invalid pair excluded without losing neighbors |
| Archive replay and version-bound CI (`core/archive.py:449-493`, `core/verification.py:17-34`) | index, legacy reader | R:4731,5170,5212,5469 · wrong invocation rejected, regrade leaves old bytes unchanged |

The three bundled acceptance oracles are explicit in `adapters/deerflow/ci.py:33-97`. Smoke needs one included cost pair and both passes. Compaction needs two such pairs, both arms passing both tasks, the 1/0 fold counts and a control/treatment template marker count of 0/1 on the single fold. Prompt stability needs two such pairs, two physical calls in the durable case and three in the ordinary retry case per arm, with only `system-stable` failing on both controls. Compare every check field, triage flag, trajectory and cost metric as well as these headline outcomes. Replay the **same captured inputs** through both metric readers to compare time and latency exactly. For fresh runs compare the timer boundaries and units, since elapsed durations vary.

## Three weaknesses

1. **Shared failure domains.** The reviewed adapter still takes some facts from code under test. Journal, state and observer agreement can defeat accidental loss yet all three can omit the same event. For a stronger conclusion the observer must sit at an enforced external cut. This limits which questions a closed host can answer.
2. **Identity between cuts.** Some joins depend on nonunique message IDs, reordered callbacks or equal content. The bounded assignment can lose real evidence under heavy duplication. An existential match cannot establish which identical message was removed. A later protocol could expose supervisor-assigned origin keys before any transform.
3. **Measurement effects and scope.** A blocking build gate, recorder, filesystem cut or scripted endpoint can change latency, retries or prompt construction. A launch fingerprint leaves hidden defaults unmeasured. Even symmetric instrumentation can interact with only one treatment. A valid comparison is conditional on the measured configuration.

## The experiment that would break it

Run a blinded fault-injection crossover on the same frozen task inputs. First run the current pipeline and a bridge with the extra observations disabled. Then enable the proposed observations symmetrically, reverse arm order and repeat. Drive a real unrelated CLI against a local scripted endpoint with the same supervisor, file task and grading path. Deny other model routes. Record ground truth outside the bridge in a test-only independent dispatcher, commit log, clock and immutable file snapshots. Keep that oracle hidden from the ordinary verifier. Compare the bundled outcomes above and use a wall-time margin sweep to detect measurement effects.

Inject one change at a time **before sealing**, allowing the faulty host to recompute all its own hashes. Drop a failed attempt, swap two same-named children, reverse equal parallel tool returns, reuse one source as both retained and removed, delay a callback past shutdown, omit a pass, claim zero despite a commit, change the loaded skill body, import the other arm, expose a later file, undercount one run and overcount the next, die after admission and hang during cancellation. Include clean controls with an outer refusal, a legitimate zero, a cached pass, a recovered 429 and status preceding delivery. Also change one sealed byte **after** capture.

Finally produce two byte-identical host transcripts, one with a hidden fold followed by restoration. Withhold the independent log and require the verifier to decline an independent zero in both worlds. Then select the log as a mandatory census and repeat. It must distinguish the worlds or flag the missing witness. A single false independent zero, accepted forged ownership, lost record counted as clean, behavior score for a forced kill, wrongly excluded clean control, unexplained bundled metric difference on identical inputs, or host-name branch needed by the CLI falsifies the design. The paired identical transcripts also test the honesty of its stated limit.
