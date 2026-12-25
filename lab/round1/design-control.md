# Candle process protocol 1.0

## Core idea

Candle launches a pinned adapter executable in its own environment and exchanges framed JSON over pipes. The adapter translates one host's configuration, execution and observations into versioned facts, while Candle owns the experiment, model access, clocks, evidence store and verdict. Before releasing even a scripted response, Candle resolves the requirements of both arms, previews every assembly without model access and checks the actual turn against its preview. A complete stream needs a closing inventory and evidence for its claimed coverage, including independent observations wherever a check depends on absence. An offline reader can repeat every grading decision from sealed bytes after the adapter, host checkout and model have disappeared.

This is a proposed contract. Runtime parity, process isolation on this machine, the two wire traces as live exchanges and an actual Codex CLI integration are **not verified**. Line references below are relative to `src/candle/` unless they begin with `src/` or `DF/`. `DF/` denotes the read-only DeerFlow checkout's `backend/`.

[Messages](#complete-vocabulary) · [Admission](#admission-and-intervention-receipts) · [Lifecycle](#state-machine) · [Evidence](#close-challenge-and-grade) · [Archives](#archive-contract-and-offline-re-grading) · [Wire examples](#two-worked-turns) · [Weak points](#three-weak-points)

## Process boundary

Today the launcher selects a checkout's interpreter, and planning reaches into its config fields, upload normalizer and scripted model (`adapters/deerflow/host.py:12-43`, `core/plan.py:213-255,332-355`, `core/spec.py:591-615`). Move all of that, app creation, auth, threads, run polling, journal paging, hook registration, import inspection, native sandbox bindings and translation of errors into the adapter. Child interpreters can import their own SDKs. The Candle interpreter never adds their paths, imports an adapter, loads a plugin named in a task or executes code from a receipt. An adapter may itself supervise a binary and an HTTP façade for that binary. Those interfaces are private to it.

The trusted installation maps a local selection to an absolute executable and fixed argv, runtime image, permitted read-only source roots, reviewed provider identities, settings policy and model routes. Launch directly. An experiment or archive cannot supply the launcher path, command or environment. The launcher independently measures the executable/image, dependencies and mounted trees. Compare these with the offer, including clean/dirty source identity. Every session gets a new home, process tree, resource lease and minimal environment. A session serves **one** discovery, preparation, preview or trial. One trial retains the same conversation for all its turns. The scheduler still pairs adjacent arms and alternates their order (`core/run.py:20-28,55-85`).

Candle's supervisor enforces isolation outside the child. Expose no archive, private probes, hidden answers, other arm, future inputs, credentials, ambient config, host sockets or Internet route. The only route to a model is the reverse exchange below. A live credential stays with the trusted relay. Deny embedded model weights and unmediated inference in the approved launcher profile. Refuse profiles that cannot enforce this. An arbitrary binary with a model compiled into it cannot be proved model-free by a pipe protocol. Trust includes the launcher, reviewed adapter measurements and the model relay. An adapter's statements about internal events remain claims, even with a valid seal.

## Bytes, identity and file ownership

Four-byte unsigned big-endian length followed by exactly that many UTF-8 JSON bytes on stdin and stdout, 1 through 16 MiB per frame. Physical newlines inside strings use JSON escapes. No BOM, duplicate keys, invalid scalars, NaN, infinity, implicit type conversion, trailing data or depth over 64. Protocol stdout only. Capture the host's stdout separately. Drain stderr continuously to a private capped log (retain first 1 MiB, count dropped bytes). No log parsing for verdicts. In 1.0 allow 1,000,000 frames and 1 GiB of frame bodies per direction per session. Exceeding a limit aborts the session. The supervisor enforces the disk limit below independently.

Shapes use closed objects. Every key is required, `T?` means T or JSON null, `[T]` is an ordered array, `{K=>T}` a map with keys of type K, `|` disjoint alternatives, quoted strings literals, `+` a disjoint field merge. `s` is a string, `b` a boolean, `i` a signed integer of magnitude at most 2^53−1, `n` nonnegative and `p` positive integers in the same range. `J` is JSON data with the same bounds and finite binary64 nonintegral or explicitly floating numbers. Preserve integer vs float and boolean vs integer in settings. `Obj={s=>J}` occurs only for provider parameters, settings, tool arguments and explicitly opaque payloads. No opaque field changes control flow in Candle. `id` is 1–512 non-whitespace Unicode scalars without controls, `key` matches `[A-Za-z0-9_.:-]{1,160}`, `x` is 32 lowercase hex digits, `h` 64 lowercase hex digits, `bin` padded standard Base64 without whitespace, `E` matches `[a-z][a-z0-9_]*\.v[1-9][0-9]*`. Unique set-valued lists sort by scalar value unless an order is specified.

`B(bytes)` is lowercase SHA-256. `H(v)=B(UTF8(C(v)))`. C is sorted-key compact JSON, scalar order, no Unicode normalization, no ASCII escaping except required JSON escapes, lowercase four-digit control escapes except short escapes, no slash escaping. Numeric spelling follows Python 3 `json.dumps(ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)` including `1.0` and `-0.0`. Use that as an interoperability oracle, never stringify unknown types. File hashes always cover literal bytes. Legacy observation hashes with different recipes are specified below. A path `P` has slash-separated NFC components, no empty, hidden, dot, padded or control components, colon, NUL or backslash. `Name` is one component. `U` is P under `uploads/`, `workspace/` or `outputs/`. Reject case-folded collisions and file/parent collisions. The supervisor constructs paths from validated components, with directory-relative no-follow opens and regular, single-link files only.

~~~text
File      = {bytes:n, sha256:h}
Tree      = {P=>File}
Files     = {U=>File}
Inputs    = {Name=>File}
Trial     = {execution_id:x, task_id:key, arm:Arm, rep:p}
Arm       = "control"|"treatment"
Scope     = "lead"|"subagent"|"middleware"|"unknown"
Budget    = {wall_ms:p, max_tokens:p?, step_unit:key?, max_steps:p?}
Env       = {profile:key, contract:p, sandbox:"local"|"docker", network:"none"|"isolated",
             capabilities:[key], versions:{key=>s}, images:{key=>h}, cpus:p?, memory_bytes:p?,
             profile_sha256:h}
Lease     = {attempt:x, env:Env, disk_bytes:p}
~~~

| Relative name in the session or archive | Writer and handoff |
|---|---|
| `in/patch`, `in/source/`, `in/skills/<name>/`, `in/script` | Candle installs only the declared input for this role, read-only. Patch for prepare, script for validation in preview only, frozen source and skills for preview or trial. No full task tree. |
| `out/base/`, `out/source/`, `out/skills/<name>/` | Prepare child writes complete exports. After exit Candle inventories them, compares all bytes, rejects extra members, copies into private staged storage and rechecks. No output directory is reused for execution. |
| `in/drop/<turn>/` | Candle creates a fresh read-only view immediately before publish, containing just the announced bytes. Include initial seeds on turn 1. Revoke after the receipt. No future drop exists. |
| `home/`, `tmp/`, `data/{uploads,workspace,outputs}/` | Adapter owns scratch, native database, config, child logs and the agent's live file tree. Bind the actual thread's data root at `data/`. Candle has read-only inspection and takes immutable snapshots at barriers. The agent cannot see control pipes, input mounts or adapter scratch. |
| `out/state.json` | Adapter writes once during finish if selected and available. Candle validates and imports it after exit. All other trial evidence crosses the pipe or comes from Candle's own inspections. |
| Private staging, lease journal, model ledger, receive journal, published design, trial, seal, grades and reports | Candle alone writes these. The adapter cannot nominate archive filenames. Never adopt a child directory by renaming or linking it into the archive. |

Require a coherent snapshot mechanism or suspended writers plus immutable copies at each barrier. Check handles, type, link count, size, hash and complete inventory across the copy. Abort on mutation or quota overflow. Untrusted scratch, transient raw model bodies and unredacted logs never become archive members. This tightens the existing link checks and separation of terminal snapshots from final files (`runtime/trial.py:46-74,196-219`, `runtime/gateway.py:312-366`, `core/turns.py:39-82`).

## Complete vocabulary

### Framing and correlation

~~~text
C → A  {t:"call", s:x, q:p, m:Method, ms:p, a:Args(m)}
A → C  {t:"ok",   s:x, q:p, z:Result(m)}
A → C  {t:"err",  s:x, q:p, error:Fault}
A → C  {t:"row",  s:x, q:p, k:p, v:Row}
C → A  {t:"go",   s:x, q:p, run:id, ready:h, ms:p}
A → C  {t:"ask",  s:x, q:p, ticket:p, request:Inference}
C → A  {t:"part", s:x, q:p, ticket:p, index:p, data:bin}
C → A  {t:"end",  s:x, q:p, ticket:p, reply:Reply}

Method = "hello"|"prepare"|"preview"|"open"|"publish"|"turn"|"cancel"|"finish"
Fault  = {code:Code, phase:Phase, field:[key], detail:s}
Phase  = "hello"|"prepare"|"preview"|"setup"|"seed"|"run"|"collect"|"cleanup"
Code   = "version"|"unsupported"|"invalid"|"forbidden"|"drift"|"conflict"|"state"|
         "isolation"|"upload"|"assembly"|"mount"|"identity"|"deadline"|"cancelled"|
         "host_exit"|"host_io"|"overflow"|"evidence"|"cleanup"|"internal"
~~~

C is Candle, A is the adapter. Fresh random session `s`, requests `q` from 1 in send order. One outstanding call except one concurrent cancel. Exactly one ok or err per accepted call on a surviving connection. No unsolicited requests. Only turn and finish may emit rows. `k` is contiguous across **all** rows of the session from 1. Ticket numbers likewise start at 1 and span all turns, independent of k. Each ask belongs to the active turn's q. Detail is private, bounded to 512 scalars. Public diagnostics use Candle's code and recognized field paths only (`core/diagnostics.py:1-9,115-133`). A model or agent error is evidence inside a successful RPC. An err means the operation itself failed.

Both sides service reads while writing, serialize frames with one writer, keep at most 8 queued data frames and reserve control capacity. Pause producers at the bound. An observer that cannot block must record a gap via its independent counter or fail the operation. No silent shedding. Poll the monotonic watchdog independently of reads, writes and hooks. No heartbeat, polling RPC, remote file read, resume, grade or adapter-defined methods. A partial write is a lost connection, never a request to resynchronize by scanning for the next brace.

### Discovery and the frozen inputs

~~~text
Role     = "discover"|"prepare"|"preview"|"trial"
Version  = {major:p, minor:n}
Build    = {adapter:h, runtime:h, host:h, dependencies:h, revision:id?, dirty:h?,
            parts:{key=>h}, policy:h}
Point    = "files"|"journal"|"state"|"delivery"|"accounting"|"tasks"|"activation"|
           "physical"|"raw"|"visible"|"compacted"|"budget"
Proof    = "inventory"|"journal"|"state"|"relay"|"entries"|"passes"|"reported"
Provider = {name:key, version:key, digest:h, kind:"native"|"observer", evidence:E,
            scopes:[Scope], point:Point, order:i, params:Obj, proof:Proof,
            modes:["script"|"live"], features:[key]}
Caps     = {build:Build, providers:[Provider], envs:[h], interactions:[key],
            routes:[key], changes:["config"|"source_patch"|"skill_content"],
            step_units:[key], max_turns:p, uploads:"none"|"seed"|"per_turn",
            snapshots:b, assembly:"effective"|"launch", cancel:"soft"|"kill",
            events:[key], settings_schema:h}
Need     = {evidence:E, scopes:[Scope], required:b, by:[id], provider:key?,
            features:[key], proof:Proof?}
Choice   = {need:Need, selected:Provider?, why:key?}
Model    = {route:key, mode:"script"|"live", name:id, options:Obj, script:File?}
Settings = {config:Obj, context:Obj}
Change   = {kind:"config", section:"config"|"context", path:[s], patch:Settings}
         | {kind:"source_patch", revision:id, patch:File?}
         | {kind:"skill_content", name:Name, revision:id, target:"SKILL.md"}
Pin      = {name:Name, revision:id}
Skill    = {pin:Pin, tree:Tree, header:h, content:h}
Source   = {revision:id, baseline:Tree, tree:Tree, patch:File?, entry:P}
Material = {source:Source?, skills:[Skill]}
Step     = {text_sha256:h, uploads:Inputs, snapshots:[U]}
Job      = {task:key, arm:Arm, input:h, interaction:key, required:[key], env:Env,
            budget:Budget, base_model:Model, scenario:Settings, change:Change,
            material:Material, targets:[P], choices:[Choice], seeds:Inputs, steps:[Step], caps:h}
Mount    = {provider:h, count:p}
Assembly = {level:"effective"|"launch", model:id, tools:[key]?, components:[key]?,
            skills:[Name]?, catalog:h?, parameters:Obj, policies:Obj, prompt:h?}
Receipt  = {build:Build, settings:h, pins:h, env:h, routes:[Model], assembly:Assembly,
            mounts:[Mount], origins:{key=>h}, loaded:{P=>h}, unloaded:[P],
            installed:{Name=>h}}
Preview  = {receipt:Receipt, names:{Name=>Name}, checks:[key],
            child_mounts:[{scope:Scope,mounts:[Mount]}]}
~~~

`hello` is always q=1. The bootstrap envelope is invariant. Select the highest exact mutually listed version, currently only {major:1,minor:0}. Reject other fields, unknown required semantics and incompatible evidence majors. A future transport revision needs a new launcher binding. Job.caps = H(Caps), Env.profile_sha256 hashes the reviewed static profile and Caps.envs lists accepted profile hashes. Job.input is the staged task input digest. Step.text_sha256 = B(UTF8(text)) with no newline added. Lease.env must equal Job.env wherever a job is supplied. Offers can advertise unknown evidence IDs, which 1.0 cannot select. Hash the entire deterministic Caps, excluding session and lease. Each offer binds one evidence ID and point, with a unique name and identity H(Provider). Implementations may share a digest. Order by point, order, name. An empty list declares none. Null in an assembly means unobservable. An empty observable catalog is distinct. Build.host measures the fixed host outside the replaceable source tree. Build.parts names its independently pinned components. The adapter alone translates native paths. The supervisor checks the measured origins and mounts.

Job.required lists sandbox capabilities. Job.steps is ordered by turn number. Use a nonempty list of key segments for Change.path. The exact same path and section bind both config patches. Choice entries sort by evidence. A selection has null why. A rejection has null selected and one of `no_provider`, `version_incompatible`, `not_approved`, `ambiguous_provider`, `conflicting_request`, `provider_conflict`, `scope_not_covered`, `feature_missing`, `proof_missing`, `dependency_missing` or `mode_forbidden`. A required rejection cannot occur inside an admitted Job.

~~~text
hello   {versions:[Version], role:Role, lease:Lease}
     -> {version:Version, caps:Caps}
prepare {arm:Arm, change:Change, fixed:[Pin]}
     -> {material:Material}
preview {job:Job, first_text:s}
     -> Preview
open    {trial:Trial, order:n, plan:h, job:Job, preview:Preview}
     -> {thread:id, receipt:Receipt}
publish {number:p, files:Inputs}
     -> {number:p, accepted:Inputs, before:Tree, visible:Tree}
turn    {number:p, text:s, publish:h}
     -> Run
cancel  {target:p, cause:"wall"|"interrupt"|"violation"|"shutdown"}
     -> {target:p, status:"stopping"|"already_done"|"not_started", run:id?}
finish  {runs:[id], cause:"done"|"stop"|"wall"|"interrupt"|"error"}
     -> {runs:[id], final:Files, state:File?, receipt:Receipt,
         streams:[Count], rows:n, digest:h, quiescent:b}
Count   = {evidence:E, provider:h, opened:n, written:n, lost:n}
~~~

An err closes the failed ordinary operation. After a failed hello, open or non-trial operation, exit. After a failed publish or turn, allow only finish(error) while the channel remains trustworthy. A failed cancel or finish triggers supervisor cleanup. Discovery ends after hello. Prepare and preview return one result then exit. A trial goes hello, open, alternating publish and turn, finish, exit. EOF follows the last reply. Cancel is the sole exception to the ordinary call order, including during setup. The sender closes stdin after the last response. The adapter treats earlier stdin EOF as immediate revocation, cancels the host, releases its resources and exits. Candle also has an independent process-tree reaper.

Open binds H(frozen plan), H(job) via the plan, and the trial coordinates. Verify the actual initialized build, pins, routes, settings, origins and installed trees immediately. For lazy assembly the open receipt repeats the preview assembly and mount list as **expectations**. Only a ready row attests the actual stack for the turn. Finish repeats the last actual assembly and final import inventory. If setup failed before any assembly, use the expectation solely for diagnostics on the failed path. Preview.child_mounts lists one tested stack per required non-lead scope. Receipt.mounts covers the lead plus app-wide registrations. Check the actor row against its own tested stack before accepting any of its asks. `names` covers every seed and every scheduled upload. `checks` is the sorted set of passed static validations required by the installation policy, at minimum `config,context,environment,model,names,pins,steps` plus `script` in scripted mode. No proof follows from those labels alone.

### Rows and native evidence

~~~text
Ref       = {turn:p, thread:id, run:id}
Actor     = {id:id, kind:Scope, name:id, parent:id?, task:id, resumed:b}
At        = Ref + {actor:id}
Status    = "success"|"error"|"interrupted"|"timeout"|"waiting"
Stop      = {class:"limit"|"safety"|"provider"|"infra"|"agent"|"script"|"unknown",
             reason:key}
Issue     = {where:"model"|"tool"|"run", stop:Stop, type:key?, http:p?, code:key?,
             ticket:p?, retry:"none"|"pending"|"recovered"|"exhausted", fallback:b}
Tokens    = {input:n?, output:n?, total:n?, cache_read:n?}
Totals    = {calls:n?, input:n?, output:n?, total:n?, by_kind:{Scope=>n},
             by_actor:{id=>n}?, missing:{id=>n}?, source:"run"|"relay"|"none"}
Run       = Ref + {status:Status, stop:Stop?, usage:Totals, last:p}
Call      = {id:id, name:key, args:Obj}
Stamp     = {status:key, error_type:key?, source:key?}
Transform = {kind:key, by:key?, version:key?, source_sha256:h?}
ToolMeta  = {response_id:id?, tool_call_id:id, name:key?, status:"success"|"error",
             stamp:Stamp?, transforms:[Transform]}
Msg       = {id:id?, role:"human"|"ai"|"system"|"tool"|"other", content:J,
             calls:[Call], tool:ToolMeta?}
Handle    = {handle:id, tool_name:key, real_ref:s}
State     = Ref + {messages:[Msg], summary:s?, handles:[Handle]?, fallback:Issue?}
Summary   = {input_sha256:h, output_sha256:h, markers:{key=>n}}
Item      = {kind:"input", message:Msg}
          | {kind:"response", message:Msg, ticket:p?, model:id, tokens:Tokens?,
             latency_ms:n?, summary:Summary?}
          | {kind:"result", message:Msg}
          | {kind:"disposition", response_id:id, tool_call_id:id,
             action:"refused"|"skipped"|"interrupted"|"executed"}
          | {kind:"issue", issue:Issue}
          | {kind:"pass", number:p, removed:p?, cached:b, summaries:[p]}
          | {kind:"activation", category:key, name:Name, content:h}
          | {kind:"event", name:key, payload:Obj}
          | {kind:"delivery", paths:[U]?, produced:[U]?, basis:"presented"|"unknown"}
          | {kind:"terminal", status:Status, stop:Stop?}
Row       = {type:"ready", ref:Ref, lead:Actor, receipt:Receipt}
          | {type:"actor", ref:Ref, who:Actor, assembly:Assembly?, mounts:[Mount]}
          | {type:"exit", at:At, status:Status}
          | {type:"journal", at:At, pos:p, item:Item}
          | {type:"stopped", ref:Ref, status:Status, stop:Stop?}
          | {type:"enter", at:At, provider:h, tool:ToolId}
          | {type:"fact", at:At, provider:h, evidence:E, seq:p, value:Value}
          | {type:"gap", evidence:E, provider:h, ref:Ref?,
             why:"lost"|"ambiguous"|"unsupported_value"|"cancelled"|"unreadable"|"late"|"unknown"}
~~~

For DeerFlow, open performs login and thread creation. Publish uses the upload endpoint with byte readback. Turn submits text, context and recursion limit and polls for finalization. Fetch every native events page by sequence cursor and query the final run and state. Keep cookies, paths, CSRF and native URLs inside the adapter (`runtime/gateway.py:77-129,264-309`). Hook points map to the semantic positions in `DF/packages/extension-api/deerflow_extension_api/placement.py:20-46`. The public assembly observer must not raise (`DF/packages/extension-api/deerflow_extension_api/assembly.py:116-123`). Use an adapter-owned barrier in the driver or provider shim. The current offline preview stops by intercepting descriptor construction (`runtime/assembly.py:118-148`).

Candle stamps Trial and session from the pipe binding on persistence. The full frame envelope carries s and q even when a row embeds native IDs. Turn admits ready first, then only after go admits actor, exit, journal, enter, fact, gap and stopped. Permit one stopped. After stopped permit only draining exits, journal items, gap and already-started observations. Terminal is the final journal item. Finish admits only late folds and gaps. Native events fetched at the fence keep their own pos independent of row k. Validate references to later-arriving journal issuers at the fence. No journal after Run. Ref must match the next turn, open thread and a unique native run ID. A wrapper for a single-shot CLI can mint a run ID before launching the command and bind it to that one child. Ready occurs exactly once, after creating a paused run and before work. Compare the receipt and record ready durably. Only `go`, bound to H(the ready Row) and that q and run, releases it. If a framework starts execution asynchronously, park it at the assembly boundary and buffer the binding until its native run ID is known. A wrapper with launch evidence parks before exec. It cannot claim effective assembly.

The lead's parent is null and task equals run. Other actors register once under an existing parent before use, in the same Ref. IDs denote invocations, unique within a run, independent of display name. Track non-lead exits, require children to finish before parents and close the lead at terminal. Resumption uses another invocation ID and the same native task with resumed=true. For example two children `{id:"x1",kind:"subagent",name:"search",parent:"L",task:"t7",resumed:false}` and `x2/t8` can both make logical call 1. Sub-agent assembly is separate from the arm's lead fingerprint. Attribute their tickets and usage to distinct actors. A summary service is a middleware actor named `summarize` whose parent owns the pass. Pass.summaries lists its relay ticket numbers in completion order. A child actor row is required to exercise a child-scoped feature. Authenticate the reported type against the selected route and stack. When attribution is unavailable, register an unknown actor under the lead and forbid scope-specific proofs. Actor rows for routing are valid even when actors.v1 was not requested. For an adapter without child lifecycle coverage, an aggregate bucket can still be known. It cannot invent child identities or satisfy a child-scoped check. DeerFlow exposes parent/task identity (`DF/packages/extension-api/deerflow_extension_api/contracts.py:132-172`). The present fixtures mount on the lead (`adapters/deerflow/observer.py:145-156`, `adapters/deerflow/tool_results.py:138-148`). Actual child-hook coverage is not verified.

Journal pos is the consecutive normalized per-run order starting at 1. Adapters check native paging and sequence before projection and mark holes. Preserve native ordering among evidence items, map opaque named events only if advertised and registered, and reject shadowing any typed item. Input, response and result hold human, AI and tool messages respectively. Only AI messages have calls and only tool messages have tool metadata. A final AI reply is a response with no calls. No inference of success from prose. Exactly one lead delivery and one matching lead terminal per started run. Use null paths with unknown basis when delivery is unobservable. An actual empty presentation list has basis presented. Production and presentation are independent. A CLI with no delivery channel still emits the mandatory journal slot with unknown basis and charges no delivery unit. A file on disk proves existence alone. An unknown delivery cannot satisfy a delivery check. The run reply follows the terminal fence, agrees with stopped and terminal, and names the last pos. Data-only issues can describe recovered errors. A terminal failure, fallback, pause or guard stop must survive normalization even if the native status says success. See `core/triage.py:24-63,698-829`, `core/checks.py:284-318` and `runtime/gateway.py:144-156,203-257`.

`State` is the UTF-8 JSON object in the declared state file, bound to the final started run and thread using native identity, never by copying the expected IDs onto an unrelated read. Null summary means known absence when the summary feature is selected. An unavailable read or inability to distinguish absent from unsupported requires a gap. No partial history masquerades as a snapshot. Keep call arguments and raw content private and redacted. Digests alone cannot replace the CSV probe's file bytes or all the state checks (`tasks/deliver-csv-summary/probe.py:23-50`, `tasks/system-stable-first-durable/probe.py:51-117`).

### The model gate

The trusted supervisor owns a route table and a per-trial scripted player. The adapter can translate its binary's native requests into the following frames. It has no separate channel to the player. There are no tickets in discovery, prepare, preview, open, publish, finish or before go. Reject a ticket outside the gate even if it requests a mock. Allow up to 32 outstanding tickets. The route must be in the measured effective list for that actor. Live routes additionally require a live plan and explicit live authorization at execution. No adapter-selected URL, credential, redirect or fallback route.

~~~text
Decision  = {logical:p, attempt:p}
Inference = {at:At, route:key, decision:Decision?, body:Body}
Body      = {mode:"script", messages:[ScriptMsg], tool_chars:n, split:Split?}
          | {mode:"live", payload:bin}
ScriptMsg = {id:id?, role:key, text:s, tool_call_id:id?}
Split     = {system:n, history:n, protected:n, total:n}
Reply     = {kind:"answer", id:id, text:s, calls:[Call], tokens:Tokens, summary:Summary?}
          | {kind:"failure", http:p?, type:key, code:key?, message:s}
          | {kind:"live", http:p, parts:n}
          | {kind:"cancelled"}
          | {kind:"script_fault", code:key}
Script    = {position:"ledger"|"history", turns:[[Action]], summary:{text:s,markers:{key=>s}}?}
Action    = {text:s, calls:[{name:key,args:Obj}], block:b, failure:Failure?}
Failure   = {http:p?, type:key, code:key?, message:s, times:p?}
~~~

Body mode must match the frozen route. A live route pins method, endpoint, request codec and header policy. Its payload is opaque request bytes. Return verbatim body chunks in order as part frames starting at 1, then end with HTTP status and count. A relay transport error ends with failure and discards any incomplete stream. A streaming adapter may forward chunks as they arrive but cannot commit a successful response before end. Only live bodies use part. An offline ask receives exactly one end, except that a blocking action waits until cancelled. On revocation cancel outstanding transport work, end remaining tickets once with cancelled if connected, and ignore late upstream completions. No relay retries. A malformed ask is a protocol fault, script exhaustion a script fault, scripted 429 a model failure. None is permission to replay the turn.

Translate the validated staged YAML to Script in a trusted data parser. Default history, empty calls, empty text, false block, absent failure/summary null. Map `tool_calls`, `raise` and transport errors explicitly, require nonempty turns and steps, reject unknown semantics. Preserve the current finite-failure-then-answer and indefinite block semantics (`runtime/scripted_model.py:149-184,255-272,352-385`). Freeze both source and decoded script digests. Lead history uses the last scripted response ID. Ledger uses the last answered input, advances only on changed input and counts failed attempts too. Match the existing zero-based turn and step inside script IDs, independent of the one-based wire. Inputs hash the ordered triples [role,text,tool_call_id] with UTF-8 default-spaced, unescaped-Unicode JSON. ScriptMsg.text is the adapter's exact rendered content plus tool-call JSON, tool_chars the sum of rendered bound schema lengths. Response IDs are `scripted:<turn>:<step>`, call IDs `call_<turn>_<step>_<index>`. Render calls as default-spaced, unescaped-Unicode JSON arrays in name, args, id, type order with type `tool_call`. Preserve staged argument order for this rendering. Charge input ceil(sum of rendered message lengths / 4) + ceil(tool_chars / 4), output max(1, ceil(rendered answer length / 4)), total their sum. Preserve the separate guard calibration split (`runtime/scripted_model.py:187-252,301-307,364-372`). No model SDK in Candle.

Only an explicitly registered summarization actor may use the separate summary fixture. Expect a single rendered human prompt. Hash the full input and output independently with H, count instruction literals before the first supported history delimiter, return no marker counts if no delimiter. Never consume a lead step. Reject other foreign callers under this script profile (`runtime/scripted_model.py:274-283,319-350`). This profile can exercise a CLI through its private server without exposing the script or future answers to the binary.

Persist one Candle-owned ledger row per ticket, started before releasing its result. Its final shape follows. Use null for facts unavailable from an opaque route. A ticket left pending at salvage stays pending. No raw model body or credential is retained in this ledger.

~~~text
Witness = {ticket:p, q:p, start_ms:n, end_ms:n?, at:At, route:key, decision:Decision?,
           input:h, messages:n?,
           split:Split?, script_turn:n?, step:n?, attempt:p?,
           outcome:"pending"|"answered"|"raised"|"blocked"|"cancelled"|"fault",
           http:p?, response:id?, output:h?, calls_sha256:h?, tokens:Tokens?, summary:Summary?}
~~~

Times use elapsed monotonic milliseconds since spawn. Store H(ordered answer calls) in calls_sha256 for a scripted answer. Use B of decoded bytes for opaque input/output, H(answer text) for scripted output, and the script input digest above (H of prompt for summary). Script coordinates are null outside lead scripts. A blocked call remains identifiable as blocked after cancellation. Join responses and issues by ticket where available. Check successful scripted replies against IDs, calls, content, summary receipts and charged usage at the corresponding model boundary. Journal projections can transform content, so only compare fields guaranteed equal by the selected feature. A reply that disappears without an explicit disposition is a gap. The relay witnesses requests that crossed it. It cannot see a hidden CPU computation or establish the placement of a middleware.

### Observations

The next table fixes the entire 1.0 catalog. Native streams are views of the typed rows or file snapshots. Do not emit an extra fact for them. The five observer streams use fact with seq starting at 1 per evidence per trial. Bind provider to the selected identity digest. Every identity includes At from its row.

| Evidence | Point | Unit written | Coverage basis |
|---|---|---|---|
| `artifacts.v1` | files | final U file | inventory |
| `run_events.v1` | journal | journal item, including delivery and terminal | journal |
| `delivery.v1` | delivery | presented receipt | journal |
| `conversation_state.v1` | state | final State | state |
| `usage.v1` | accounting | non-null run totals record with source other than none | reported or relay |
| `actors.v1` | tasks | registered non-lead actor | journal |
| `skill_activation.v1` | activation | activation item | journal |
| `model_requests.v1` | physical | RequestValue | relay |
| `tool_raw_results.v1` | raw | ToolValue | entries |
| `tool_visible_results.v1` | visible | ToolValue | entries |
| `context_compaction.v1` | compacted | Fold | passes |
| `context_budget.v1` | budget | Guard | reported |

~~~text
Value        = RequestValue | ToolValue | Fold | Guard
RequestValue = {ticket:p, decision:Decision, messages:[MessageFact], system_sha256:h?,
                system_blocks:n, tools_sha256:h, tool_names:[key], markers:{key=>n},
                tokens:(Split + {tools:n?, guard_total:n?})?}
MessageFact  = {index:n, role:key, chars:n, sha256:h, tool_call_ids:[id]}
ToolId       = {response_id:id, tool_call_id:id, attempt:p, placement:"raw"|"visible"}
ToolValue    = {tool:ToolId, outcome:"returned"|"raised"|"interrupted", exception:key?,
                result:("message"|"command"|"list"|"other")?, messages:[ToolFact],
                other_messages:n}
ToolFact     = {message_id:id?, tool_call_id:id, name:key?, chars:n, content_sha256:h,
                status:"success"|"error", stamp:Stamp?, transforms:[Transform]}
Fold         = {host_task_id:id, number:p, transform_kind:key, transform_version:key,
                source_content_hashes:[h], output_content_hash:h,
                compacted_message_count:p, kept_message_count:n}
Guard        = {decision:Decision, source:"observed"|"calibrated", window_tokens:n?,
                output_reserve_tokens:n?, system_tokens:n?, budget_tokens:n?,
                protected_tokens:n?, messages_before:n?, messages_after:n?}
~~~

* **Requests.** The outer hook assigns logical from 1 per lead across the trial or per child invocation. The inner hook allocates the next attempt from 1 within that decision immediately before the provider boundary. Every scoped ask has one matching request fact when selected. Verify both directions including failed attempts. Distinguish SDK transport retries below this point by requiring a one-to-one route or refusing the relay proof. Never infer logical decisions by equal text. A missing marker key is missing evidence. Measure every configured literal, including explicit zero. Keep calibrated estimates separate from observed guard budgets and from actual token usage (`adapters/deerflow/observer.py:59-112`, `core/evidence/records.py:158-196`).
* **Hash domains.** MessageFact uses zero-based position, scalar length and B(UTF8(text)), with structured content rendered as sorted, default-spaced, unescaped-Unicode JSON. System hash uses ordered external then inline system blocks, replaces generated IDs with `<id>`, hashes the default-spaced unescaped-Unicode JSON array, and is null exactly for zero blocks. Tool names are sorted and hashed as default-spaced ASCII-escaped JSON. Count markers over system contents then the message texts, preserving the existing inline-system counting rule. Freeze the exact v1 generated-ID regex and rendering vectors (`core/evidence/records.py:30-35,402-451,473-489`). Tool and compaction content hashes use H of the original JSON content. A transform's own source hash has its producer's semantics (`core/evidence/records.py:242-255`).
* **Two tool boundaries.** Emit enter on entry and one matching fact on return, raise or interruption. Allocate attempt on entry per (Ref, actor, issuing response, tool call, placement). Check contiguity as a set since completion can reorder. Require a unique issuing call within that response. A reused ID in another response is fine. Snapshot the inner result immediately before outer code mutates it. The outer result may be a stamped error, a truncated message or a refusal with no inner entry. Two raw attempts can correspond to one visible return. Never zip the streams. Only raised names an exception, only returned names a result, a direct message has exactly one matching call and no other messages, and other or non-return carries no messages. Commands and lists preserve order and non-tool counts. An unreadable stamp is a gap. An absent stamp is unknown. Journal, state, raw, visible and later request are five different observations (`adapters/deerflow/tool_results.py:1-12,63-114`, `adapters/deerflow/tool_facts.py:20-49,72-93`, `core/evidence/records.py:115-134,278-317,372-399`).
* **Asynchrony.** Compaction callback facts may arrive during later turns or finish. Use the current outstanding q and the original Ref and actor. This is the sole exception to turn-local fact timing. Preserve callback sequence and match pass number within its run. A delayed callback can follow terminal but cannot cross the finish reply. An unbound, missing, duplicate or cancelled callback never establishes absence. For DeerFlow validate all three native IDs against the live task store (`adapters/deerflow/compaction.py:33-55`, `DF/packages/extension-api/deerflow_extension_api/compaction.py:8-35,46-58`).

## Admission and intervention receipts

### One decision for the full matrix

1. Validate syntax, credentials by reference, task IDs, grader declarations, budgets, scripts and environment profile. Stage and hash task input, evaluator, scripts and policies separately. Construct the entire task × arm × repetition schedule. Map wall seconds to ceil(milliseconds), experiment budget overriding task. A step cap requires its exact unit and positive maximum together. The current graph-node cap goes on every run. A CLI with only a model-call cap cannot satisfy it. A new task may explicitly omit both. Max tokens is graded afterwards (`core/spec.py:81-92`, `core/config.py:321-334`). Environment capabilities concern the agent's sandbox. Observer coverage is a separate namespace. Candle resolves image IDs, limits, versions and isolation and checks that preflight changed no other profile fields (`core/environment.py:34-111`, `core/plan.py:542-552`).
2. Obtain hello without model access. Check the independent pins, supported mode, every effective route, profile hash, required environment capabilities, interaction, number of turns, upload timing, snapshots, cancellation requirements, steps, change type and assembly level. Distinguish user interaction mode from an ability to answer an unplanned clarification. Reject unknown or locked config fields, arbitrary class/URL overrides, injected observers and invalid names. The schema hash identifies an installed, reviewed declarative allowlist. Static host-specific validation happens in preview. Check the authorization of every effective model, including auxiliary ones. A script route has a non-null staged script descriptor. A live route has null script. Fixture observers are approved for script only (`core/plan.py:219-259,293-323,430-455`).
3. Compile requirements from built-in checks, explicit probe declarations, report policy and designer requests. Require run journal and final file inventory on every trial. A delivery check adds delivery, a file check adds artifacts, an event count adds that advertised event name, and a budget requiring token measurement adds usage. Request usage opportunistically otherwise. Require reviewed feature strings for nested semantics such as `markers.tool_result_contract`, `retry.logical`, `state.handles`, `state.stamps`, `state.summary`, `journal.passes`, `summary.receipt`, `usage.by_kind` and `actors.parent`. A full-state label alone does not entail any of them. The task package supplies the list, including dependencies implicit in today's Python probes. A check that tests an absence must declare the associated proof. Permission to see records alone does not grant permission to assert a zero.
4. Merge by evidence across the whole experiment, union scopes/features/requesters, OR requiredness, reject contradictory named providers or proofs. Expand dependencies to a fixed point. A fold requires journal passes, state messages and summary, plus a complete summary ticket trail for the scripted profile. Opportunistically select visible results to reconcile transformed content. A tool fact requires journal issuers. Child scope needs actors. A bound skill catalog requires activation observations. Missing hard dependencies of an optional-only selection make that selection unavailable. Resolve against approved exact ID, major, scope, point, features, proof, mode and digest. Prefer a unique eligible native provider unless explicitly named. Reject ambiguity, conflicting identities and missing approval. Use one ordered selection for both arms. No fallback during execution. Record optional misses with null selected and a reason, required misses as a single list of plan errors. This extends `core/plan.py:525-539` and `core/evidence/resolve.py:121-210`.
5. Prepare both arms and preview **every** staged task and arm in fresh isolated sessions. Recheck H(Caps) in each. Preview uses the first real turn text, merged settings, selected observers and actual materials. Validate first_text against Step, every normalized name against its original, installed catalog, environment pins, effective routes, permitted descriptor differences and all mounts. Validate H(Provider) and count exactly one per selected observer in the correct scope, no extra mounts. Native providers have no mounts. Check both model placements inside a physical provider's single logical registration. Registration of the served application and membership in each active stack are distinct requirements (`runtime/assembly.py:38-96,118-148,255-299`). A sub-agent created dynamically must satisfy the scoped mount checks before its first ticket. An unpreviewable required scope refuses.
6. Freeze only after every session terminates cleanly and all comparisons pass. On any refusal close the cohort with no go and zero accepted tickets. At execute verify the frozen design, local approvals, definition and selection, runner/adapter/host/dependencies, profile, staged bytes, schedule, script, grader and evidence choices before claiming work. Recheck inputs and pins before each spawn, actual lead assembly at every ready and final receipts at finish. Runtime drift after earlier valid trials blocks the affected trial and stops scheduling. It cannot retract an earlier call. Retain the original design, never silently re-plan (`core/plan.py:714-764`, `core/archive.py:380-424`).

For example, a CLI offering files, journal input/response/terminal and relay usage satisfies an output-only question. A request for `model_requests.v1` with logical retries, the fixed markers and `conversation_state.v1` with stamps and handles fails as a set, even if the CLI can print every HTTP request. A requested optional raw stream becomes `{selected:null,why:"no_provider"}` alongside its Need. A plan that also requests a required source change still refuses. Start a relay spy before discovery and assert zero accepted asks and zero upstream calls even if the **last** treatment preview fails or a child sends an early ask.

### What differs, what loaded, what was used

A job contains the per-arm **input** to the change. A source preparation returns the base and resulting tree with the same relative paths. Candle computes Job.targets from the sorted set of paths with different resulting hashes across arms, then sends that **same** set to both adapters in preview and open. This lets the unpatched adapter identify unloaded targets without access to the other arm. Source is null, targets and unloaded empty, and loaded empty for non-source changes. Receipt.origins maps fixed component names to measured digests, plus `subject` to H(source.tree) for a source comparison. Reject any origin outside the bound roots. Loaded can grow between preview and execution. Verify every entry against the tree at each barrier. Candle freezes a policy version, the approved difference paths, and the actual pairwise material and assembly deltas. Validate them again offline. Receipt.settings hashes normalized merged config and context with unresolved references. Receipt.pins hashes the actual loaded runner-owned values after verifying and replacing attempt-specific home and resource paths with fixed placeholders. Receipt.env is H(Env). Verify origins against the fixed component measurements and the selected source root. Hash assemblies using H on the complete neutral Assembly, with tools and skills sorted and component order retained. Only include effective properties. Exclude build, request aliases, arm labels and scratch paths. The reason for this separation is visible in `DF/packages/extension-api/deerflow_extension_api/assembly.py:47-113`.

Candle also compares a transient resolved projection by substituting the trusted route table's effective identifiers and referenced values in memory. Discard that projection, never archive an unsalted digest of a secret. If reference resolution changes behavior outside this projection, refuse. Reject differences caused purely by alias spelling or redaction. Use level effective for comparisons of assembled behavior. Level launch permits only a declared launch-setting experiment with independently observable argv/config and a trigger check. A command-line option's presence establishes launch intent only. Different levels cannot pair. The general comparison and alias checks come from `core/comparison.py:68-90` and `core/plan.py:607-632`.

| Change | Prepare and compare | Evidence at execution |
|---|---|---|
| Config | For example `{kind:"config",section:"config",path:["tool_search","enabled"],patch:{config:{tool_search:{enabled:true}},context:{}}}` vs false. Deep merge baseline, task, arm, then verified pins. Compare typed leaf paths as arrays in one section. Require a nonempty difference only under the lever. Distinguish omission, null, empty mappings and literal dots. Require distinct effective assemblies for existing config tasks. | Freeze resolved routes and observed normalized setting values in parameters/policies. Check every lead against its own preview, even after timeout. A policy entry can differ without any deferred tool firing. Test invocation separately. `core/interventions/config/rules.py:20-49,73-112`, `core/config.py:186-222`, `experiments/smoke.yaml:1-20`. |
| Source patch | Resolve revision to immutable identity. Stage approved patch bytes on control and null on treatment for `experiments/system-prompt-stability.yaml:9-22`. Prepare exports baseline and resulting whole tree independently per arm. Verify identical baselines, fixed parts and dependencies, patch digest, no file-set or mode changes, exact changed paths and bytes, nonempty edit for each non-null patch, no edit for null. Candle replays the approved text diff on the exported baseline using the frozen root mapping and compares the full result. The adapter enforces its narrower file and syntax rules. | Select the snapshot before host import. Validate entry and every reported origin, each loaded file's bytes, and unloaded = sorted(pair-differing paths minus loaded). Re-hash both snapshots. Require equal normalized settings across arms for each task. The code may differ while assemblies agree. Neither force an import nor call loading proof of execution. Use a trigger check where necessary. `core/materials/harness.py:138-189,212-234`, `runtime/worker.py:61-140`, `core/interventions/source_patch/rules.py:11-42`. |
| Skill content | Example `{kind:"skill_content",name:"tables",revision:"r2",target:"SKILL.md"}` vs r1 (illustrative immutable revision aliases). Export each complete tree. Require the same name, front matter and sibling files. Only a nonempty body changes. Compare raw byte hashes separately from H of the normalized header string and B of UTF-8 full text after BOM removal and universal newline conversion. | Install before startup, verify the full copied tree, `installed[name]=H(tree)`, enabled names and `catalog=H(ordered [name,content] pairs)`. Permit only the catalog field to differ in Assembly. Check every activation against public category, expected name and normalized content. Availability does not establish use. Require a matching activation as a precondition for a use-dependent check. `core/materials/skill.py:35-93`, `core/interventions/skill_content/intervention.py:23-37`, `core/interventions/skill_content/rules.py:10-34`. |

Fixed skill pins in a config or source experiment require identical full catalogs in both arms. Material changes allow no arm settings patches. For all changes, preserve a receipt of the *actual* effective model and settings even when the adapter claims no hooks. A new lever within host settings travels as data. A new intervention kind needs an explicitly versioned offline comparison rule. No adapter-provided verifier (`core/interventions/registry.py:35-67`).

## State machine

Candle owns the transition log and clock. The adapter must follow the same ordering. A successful RPC only advances the named state after validation and durable recording. The normal path records completed, including a native error that ended cleanly. A wall expiry records timeout unless an integrity or cleanup failure supersedes it. A forced wall kill records timeout with killed=true and is always blocked. Other kills record harness_error. Preserve the first cause and subsequent cleanup failures in the private journal. Terminal states in capitals have no outgoing transitions for this session.

~~~text
new → hello → discover/prepare/preview → check exit → ACCEPT or REFUSE
            ↘ open → idle → publish → staged → turn → parked → go → active
                       ↑                                            ↓
                       └──── next permitted ← snapshot ← fence ← stopped
                                                ↓
                                     finish → exit → reclaim → verify → seal → SEALED
any live state → cancelling → drain → finish (if viable) or kill → salvage → reclaim
any corruption → revoke → kill → salvage → reclaim → verify as failure → seal
any unsafe publication → QUARANTINED
~~~

### Time and cancellation

Use one parent monotonic clock, with a watchdog installed before spawn. Discovery gets 10 s, preparation 120 s and preview 60 s including startup and exit. In all roles hello must finish within 10 s. A trial gets D = pre-spawn time + wall_ms. Its work includes setup, upload and all turns. `ms` is a positive remaining duration rounded down at send. Do not dispatch with less than 1 ms. The child uses a local timer no longer than ms. Receipt of go **cannot** restart the turn budget. Candle cuts admission at D even if a child clock lags. No smaller idle timeout for a quiet model. The turn timer limits work only. After stopped or cancellation its evidence fence owns the remaining reply time.

A stopped row closes model admission for the turn. It starts an evidence-only fence of 30 s, capped at D + 30 s, to drain the native journal, delivery, terminal, usage and run reply. It cannot extend D for another turn. Snapshot and finish are read-only with respect to agent work. Give finish and natural exit together at most 30 s from dispatch, capped at D + 60 s. At D without stopped, revoke all tickets and send cancel targeting the outstanding q. If between calls, go directly to finish. For interruption or fault replace D in the grace caps with min(D, time of revocation). Give a soft cancel 2 s to acknowledge and 30 s total to drain, bounded by the same caps. Use remaining grace as ms for cancel and finish. At any missed drain deadline or unresponsive control channel terminate the tree, allow at most 2 s before hard kill within the hard cap, and reap. At the hard cap kill immediately. Cleanup inspection has its own 30 s watchdog. No new work while cleanup is pending.

Cancel is idempotent and races ordinary replies. Accept the two replies in either order. `stopping` freezes further work, then wait for the original turn's stopped, terminal and Run, or an err. `already_done` needs an independently persisted terminal consistent with the run. A conflicting active status is a failure. `not_started` requires no go or model ticket. A caller must never bill an unstarted run as a timed-out agent. A ready row racing cancel receives no go. A stopped row observed before D wins. If the wall cancel loses a race to proven native completion, retain the native outcome, flag the race and start no further work after D. A late unconfirmed success cannot erase the timeout. User interruption always blocks an unfinished trial and stops scheduling after preservation. Compare `runtime/gateway.py:160-201,238-257`, `runtime/process.py:63-108,201-294`. The watchdog works even if the adapter never reads another frame.

### Transition rules and failures

Apply the global rows first. Any unlisted transition, frame, duplicate or impossible combination is a protocol violation. In planning, all failures including cleanup and exit faults mean REFUSE. In a trial, **fail** means revoke, cancel if trustworthy, collect the safe prefix, reclaim and seal a harness_error, graded blocked. Never continue to the next turn after fail.

| State or trigger | Accepted transition | Failure transition |
|---|---|---|
| claim and spawn | Fresh exclusive trial key and durable lease → hello | Existing key refuses overwrite. Launch error → fail setup with null exit and no invented thread. |
| hello, prepare, preview | Matching role, version, caps and validated result → exit for non-trial, open for trial | Wrong role/version, early ask, no approval, bad preview, pin drift, timeout, failed export or changed bytes → refuse or fail setup. |
| open | One new thread with validated receipt → idle | Missing home isolation, wrong roots/model/pins, init or seed setup failure → fail setup. |
| idle, publish | Check inventory, acknowledge exact current inputs, freeze receipt → staged | Missing/skipped/renamed file, digest drift, linked or prematurely visible material → fail seed. Expiry before any run → blocked. |
| staged, turn, parked | Exact number, text digest and H(publish result), then unique ready and validated mounts → go | Mismatch or second ready → fail. No evidence of admission → no budget verdict. Retry only a native pre-admission busy response known to have started nothing, only on later turns and within min(30 s,D−now). |
| active | Interleave valid rows and model exchanges → stopped | Transport loss, illegal ticket/actor, cross-trial identity, evidence hole in mandatory journal → fail. A declared observer gap is sticky and can allow the run to complete. Expiry → cancelling. |
| stopped, fence | One consistent terminal, delivery, Run and all issued tickets settled → snapshot | Missing, duplicate, foreign or conflicting terminal/delivery, active child or unfinished ticket at fence expiry → fail collect, even after a wall timeout. |
| snapshot | Copy requested files or record explicit absence. Success without stop and remaining turns before D → idle. Otherwise → finish. | Malformed or unreadable snapshot → fail. A missing requested draft is graded as evidence. Time expired between turns after successful runs → wall timeout with prefix. |
| cancelling, drain | Resolve both replies. An admitted wall cancellation with intact evidence → finish wall. A genuine run error, guard, provider failure or wait → finish stop. | Cancel rejection, unconfirmed completion, kill-only host, lost acknowledgement, RPC err without terminal evidence → fail or forced-kill timeout, both blocked. |
| finish | Stop host and detached producers, export state, drain late folds and counters, return once → exit | Missing close, false quiescence, extra row, failed final receipt or checksum → fail. Explicit optional-state loss → gap. |
| exit | EOF, natural exit, immutable imports verified → reclaim | Earlier EOF, truncated frame, bad exit before finish, crash, signal or hang → salvage. A spontaneous nonzero exit **after** a valid finish stands with nonzero_exit only if EOF, files and cleanup all verify. Forced exit always blocks. |
| reclaim | Inspect resources independently and verify isolation and cleanup → verify | Recovery required or isolation mismatch → fail cleanup. Unconfirmed cleanup → also stop scheduling and retain lease for retry. |
| verify and seal | Revalidate after redaction, atomic publication → SEALED | Unsound evidence → seal as failure if safe. Unsafe redaction, I/O failure, full disk or no durable seal → QUARANTINED, no grade or reuse. |
| any live state | Continue only within frame, time and storage limits | Invalid shape/order, unexpected reply, conflicting replay, identity substitution, overrun or pipe break → fail, kill if desynchronized. Unexpected implementation errors take this path too. |
| supervisor death | Independent lease owner closes model access and reaps | On restart recover journals under exclusive ownership, finish cleanup, salvage as blocked. An already durable seal is verified and indexed once. No evidence of cleanup means scheduling stays stopped. |

**Replay.** Record intent before every effect, particularly go and each model request. Bind operations to (session,q,H(method and args)), and bind publish and turn to (Trial,number,method). On a live connection coalesce a byte-identical in-flight duplicate and replay only the cached terminal reply of a finished request. Do not re-emit rows. Ignore a byte-identical duplicate terminal reply once accepted. Changed payload, a new q for an old effect, a duplicate go, row or ticket, or an unknown target fails. A second cancel for the same target returns the stored acknowledgement without another native cancellation. No automatic retry across process death, even if go or a model answer may have been lost. A fresh experiment receives a new execution ID. Exactly-once remote effects cannot be guaranteed after a crash. The guarantee is no second dispatch by Candle for an uncertain effect.

**Per-turn example.** For seeds `note.txt`, turn 1 with no new files, turn 2 with `rates.csv` and snapshot `workspace/draft.json`, publish 1 contains just the seed. Before publish 2 Candle inventories uploads and forbids every pending name case-insensitively. It then exposes only drop 2, requires accepted equal to files, compares both reported inventories to its own, verifies each stored digest and checks future names again. Derived uploads are listed. Revoke drop 2 before go. After terminal, save `{number:2,run:"r2",publish:H(receipt),snapshots:{"workspace/draft.json":File},missing:[]}` or put the path in missing with no file. Missing must be exactly the ordered complement of copied files in Step.snapshots. The receipt hash covers the full publish result. The first publish merges seeds and turn 1 uploads and every later publish uses exactly Step.uploads, even when empty. Later overwrites cannot change the frozen copy. Verify the receipt prefix, run order, visibility and snapshot inventory offline (`core/turns.py:16-36,55-82`, `runtime/gateway.py:264-293,312-366`).

## Close, challenge and grade

### Who proves coverage

Finish.rows is the last k or zero. Finish.digest is B of the concatenation of UTF8(C(row envelope)) followed by LF for each k, including gaps. Require one Count per selected stream, sorted by E, no others. At the producer increment opened before attempting observation and written after enqueuing a whole unit. On failure increment lost and emit a gap. For files count units at final inventory. Turn snapshots have their own receipts outside Count. A healthy close has opened = written + lost and written = Candle's independent count of units in the catalog. Require a gap for any lost unit. An unmatched enter, missing callback or mismatch cannot be excused by resetting the count. A dishonest digest or claim against bytes actually received is a protocol fault. A producer admitting loss gives a partial stream. A self-consistent stream that fails its semantic challenge cannot be certified. Never accept a child-authored completeness bit. If a selected stream has no usable source, mark missing. If it has a source and an unresolved gap, mark partial even with zero retained units. Emit at least one reason for either. A reported complete zero without the required independent basis is a rejected claim.

Candle durably journals locally validated rows in k order, with a separate per-stream seq check, and records call intents, go, replies, monotonic times and ticket outcomes. Acknowledge barriers only after syncing. On crash salvage the longest fully framed, valid, contiguous, correctly bound prefix. Stop at the first hole, never renumber around it. Preserve outstanding IDs and exact failure phase. Copy safe existing snapshots and a separately marked forensic final tree only after reaping. Discard a torn state file. Force every selected stream with retained units to partial and every empty one to missing, reason `not_closed`. A valid earlier terminal cannot promote these. No synthetic delivery, state or zero. This follows the intent of `runtime/collector.py:332-363` and `runtime/process.py:380-437`.

A stream is complete only after successful close, all required registrations, no gaps, correct scope and ownership, required units and its specific proof. Validate these conditions online and from sealed bytes. Distinguish **not selected**, **missing**, **partial**, **complete** and **failed integrity**. The last is a verification error before exposing a view. A check may read only declared complete views, with diagnostic access to partial records kept separate. A required coverage gap produces eval_error on an otherwise valid trial. A gap in the minimum execution evidence blocks the trial. Optional missing evidence is reported with its reason and no numeric count. A zero-sized verified observer stream has a real empty member and digest. A native zero uses its inventoried empty collection. Absence of a member never proves zero. See `core/evidence/reader.py:45-119`, `core/grade.py:272-292,404-427`, `core/report.py:116-145`.

| Claim | Independent check or explicit limit |
|---|---|
| Model attempts | Match every eligible relay ticket to exactly one scoped fact and vice versa. Preserve actor, logical call, attempt and outcome, including retries. A declared zero needs an active hook and a closed empty eligible ticket set. |
| Tool attempts | Match every enter with one return or interruption, validate the response/call, compare visible results with independently retained journal/state where linkable. Require explicit issuer disposition before treating an absent result as a known refusal. Silence at raw cannot prove non-execution. An empty entries stream means only no calls observed at that placement. For a stronger absence check require the feature `journal.dispositions` at plan time. At runtime check one terminal disposition per issued call, independently of hook records. A reported execution missing its selected inner record, or a journal result missing an expected visible record, makes the stream partial. Require zero eligible entries for the claimed placement. An ambiguous case remains unknown. |
| Native facts | Cross-check inventory against supervisor copies, journal inputs against supplied turns, run IDs and terminal statuses against Run, accounting against the relay and response floors. State and delivery require their own measured sources. A normalized empty presentation list cannot come from a file listing. |
| Internal events | A best-effort emission or a reported guard is descriptive. No assertion of absence from a reported-only source. Actor or activation absence needs a separately reviewed exhaustive journal feature. Without it a check requiring absence refuses. |

### Compaction and a confirmed zero

First bind the fold to its actor's task, run, thread, turn and ordered pass number. Check the positive source count equals the length of its ordered hash vector. Require all planned turns to have succeeded without a stop, exact terminal coverage and a closed dispatcher. For each run count independent **completed passes** from journal items. Reconcile every summarizer ticket, including failures and the scripted input/output hashes and instruction markers. Several successful summaries can feed one pass. Each belongs to the same run, is consumed exactly once, and the final summary output matches the fold. A cached pass declares cached=true and no tickets. In 1.0 select passes proof only for lead compaction with the scripted receipt profile. Refuse an uncorroborated live fold requirement. A failed, abandoned or unmatched summary leaves the stream unconfirmed. A pass count comes from neither ticket count nor callback count (`runtime/trial.py:141-160,220-262`).

Match each pass one-to-one to a fold of that run. Compare removed count where supplied. Rebuild journal positions from lead inputs, AI messages and tool results. Use issuer and tool declaration order for parallel results. A complete visible result can supply one alternative digest at the same position via a unique message ID or an unambiguous (run,response,call) join. Reserve retained positions by identity and multiplicity. Match removed hashes in order before the pass, allowing its own later-journaled input. A position can be used only once across all removals and survivors. Reject an impossible assignment. Bound search to 100,000 steps and report inconclusive on exhaustion. Compare the last output with H(State.summary), never the rendered prompt projection. This verifies consistency. The exact assignment among identical messages and the kept count remain uncorroborated (`core/evidence/compaction.py:1-36,226-255,289-326,328-373`).

For the single-pass fixture the third run supplies fold 1 with kind summarization, version "2", four ordered hashes, kept 2, and output beginning `1d70e7e2`. Check the actual full vector in `tasks/compaction-single/reference/evidence.json:14-39`, the current request, retained history and scripted marker count as separate probe facts (`tasks/compaction-single/probe.py:70-143`). An existing summary with zero passes, a callback from the next thread, or a lost callback with one pass fails confirmation.

For the neighboring three-turn case, require the same registered observer throughout, three successful run fences, complete independently sourced journal and state, zero passes, zero callbacks, no summary in state, no pending or failed summary and an empty summary ledger. Only then record `{records:0,expected:0,basis:["journal.pass","state.summary","relay.summary"],status:"complete"}` in the coverage entry and report `no_events_confirmed`. The probe still independently tests all three known human requests in order and no summary activity (`tasks/compaction-none/probe.py:43-79`). Delete state, corrupt a terminal, lose the mount or cut the connection one frame early and the same empty callback list proves nothing. A protocol seal authenticates what Candle retained relative to a trusted archive root. It cannot detect collusion by all producers of an internal event.

### Cost and verdict

Per run, sum nonnegative response input/output/total counts and split total by actor kind. Use input + output for absent or zero total with known positive parts. Lead responses alone increment lead_turns and contribute lead_input_tokens, latency and cache reads. Unknown or out-of-range cache on any lead response invalidates the ratio, independently of total usage. Count all issued tool calls, then count each journal result once with the unique final-state stamp preferred. A message error establishes error without a stamp. A success field alone is inconclusive. One unknown makes tool_errors null but preserves the known error-type breakdown (`core/metrics.py:163-233,253-292,387-410`).

Compare each run's declared calls against the lead response count, tokens and caller totals against their own response floors, and charged usage against independent route receipts where obtainable. On missing totals, any positive missing bucket, below-floor evidence or conflicting known counts use the componentwise maximum of known floors and reported counts and mark usage_complete=false. Never sum overlapping sources. On that fallback path take the larger of reported calls and all response calls. Totals.missing maps model IDs to counts. By-kind keys always denote category totals and by-actor keys are invocation IDs. Do not add these two maps together. Sum reconciled runs in turn order. Track unknown dimensions separately from lower bounds. A null missing map means bucket visibility is unavailable. With source none, all nullable Totals fields are null, by_kind is empty and usage_complete is false. With source relay require a complete priced ticket set or downgrade usage. For a run source, preserve the historical no-detected-gap meaning of usage_complete. Report that limitation separately and require relay corroboration for a claim of exhaustive coverage. A scripted uncharged 429 adds an attempt, no usage and no extra answered call. External usage can add tokens without a counted call (`core/bundle.py:310-344`, `core/metrics.py:96-160,349-405`, `DF/packages/harness/deerflow/runtime/journal.py:757-795,1657-1675`).

For example lead 30, two search children 7 and 9, and summarizer 5 imply a floor of 51, split 30/16/5. If the run reports 44 and 30/9/5, retain at least 51 and exclude this pair from cost. A totals-only route may supply aggregate usage, with unknown actor allocation. Never map unassigned usage to the lead. Unknown latency, tool trajectory and caller metrics remain unavailable on a limited CLI. In particular missing hooks do not imply zero errors.

Candle derives the trial record independently. Check integrity and identity first. For verified trials apply these ordered rules.

1. Harness failure, no fair run, missing minimum execution receipts, waiting for input, infrastructure stop or unattributable failure → blocked. A broken script → eval_error. Terminal provider failure, attributed fallback or provider retry still pending at cancellation → blocked. A recovered 429 before a later answer does not block. Use structured issue, actor, ticket and later progress, replacing the current warning-text heuristic (`core/triage.py:602-652,832-928`).
2. Check exceptions, absent required facts and failed preconditions → eval_error. Keep the distinction between missed trigger and negative behavior.
3. Fair wall timeout with valid evidence, limit stop, or known token total strictly above the cap → budget. Otherwise behavior, including a safety stop. Across runs use infrastructure before limit before last nonempty reason. A budget trial still runs its checks. Pass is their conjunction for behavior and budget, null otherwise (`core/triage.py:174-196,978-1005`, `core/grade.py:420-438`).
4. Include only unique verified pairs with matching inputs, order, policy, receipts, grader and each arm's own preview. Recheck required distinctness even here. Both trials must be behavior or budget. Cost needs usage_complete on both. Preserve per-metric eligibility and all exclusions (`core/run.py:100-112`, `core/report.py:1-8,51-52,396-430`).

## Archive contract and offline re-grading

Use a separate bundle schema 3. Wire version, evidence majors, comparison policy, bundle schema and grader digest version independently. Never add keys to a v2 object in place. The following are Candle-owned file shapes. `Plan` in experiment.json hashes with H, while the seal also covers the exact plan bytes. The staged tree excludes experiment.json itself. Durations are measured by Candle. A nullable receipt, timestamp or file cannot substitute for a required successful transition.

~~~text
Plan     = {schema_version:3, wire:Version, execution_id:x, experiment:key, batch:key?,
            live:b, runner:h, approvals:h, caps:Caps, definition:File, staged:Tree,
            policy:{kind:key,version:p,paths:[[s]],distinct:b}, choices:[Choice],
            tasks:[{id:key,input:h,grader:h,script:h?}],
            arms:[{job:Job,preview:Preview}], schedule:[Trial]}
Record   = {schema_version:3, trial:Trial, order:n, session:x, plan:h, thread:id?,
            runs:[id], status:"completed"|"timeout"|"harness_error", error:Fault?,
            start_utc:s, wall_ms:n, exit:i?, killed:b, interrupted:b, redacted:[P]}
Control  = {at_ms:n, direction:"in"|"out", frame:Frame}
Snapshot = {number:p,run:id,publish:h,snapshots:Files,missing:[U]}
Resource = {lease:Lease, trial:Trial, ids:[id], isolated:b,
            cleanup:"confirmed"|"recovered"|"pending"}
Entry    = {evidence:E, provider:h?, status:"not_selected"|"missing"|"partial"|"complete",
            records:n?, expected:n?, basis:[key], reasons:[key], members:[P]}
Coverage = {trial:Trial, plan:h, entries:[Entry]}
Seal     = {schema_version:3,trial:Trial,experiment_sha256:h,files:Tree}
~~~

* Freeze the definition, input and grader copies, script source and decoded data, material outputs, policy and task requirements under `staged/` with hash and size per member. Require one job and preview per task and arm, the same choices and repeated input hashes, and one scheduled trial per job for each repetition. Order indexes that schedule from zero. The design is claimed once. The static launcher policy, approved provider descriptors and routes are stored in redacted declarative form under `staged/`, bound by Plan.approvals. Retain no secret digests. Check the policy version against installed offline rules. Frozen route keys and normalized options establish which model was admitted. They confer no permission to connect.
* Under each trial store `trial.json` (Record), `control.jsonl` (Control with Frame = actual call/ok/err/go/row envelopes in receive/send order), `model.jsonl` (Witness), `turns.json` ([Snapshot]), `snapshots/<number>/<U>`, `user-data/<U>`, `user-data.manifest.json` (Files), optional `state.json` (State), `environment.json` (Resource), `coverage.json` (Coverage) and private `adapter.log`. Control includes received close claims, all admissions and mount receipts. Direction in means received by Candle. Store an index `observations/<E>.jsonl` per selected observer with complete or partial records, exactly the matching fact envelopes in k order serialized as C plus LF. Require byte-for-byte equality with this projection, including a zero-byte file for complete zero. The shared control journal is authoritative. Model body frames are replaced by the ledger. A failed trial may lack uncollected members. Entry.members points into this sealed set. Select rows by evidence and verified provider, or by the catalog unit predicate for native entries.
* Verify stream counts and digest **before** redaction. Redact known secret forms and referenced values in memory and scan filenames and retained bytes. Drop unsafe binaries and document every change. Recompute file inventories and received-row digest on the redacted projection. If redaction alters a bound fact, control frame, turn receipt, input, state or graded bytes, block and mark affected views unverified, never replace a producer claim to make it verify. A log-only change can stand. Publish seal.json last by exclusive temp write, fsync, rename and directory sync. Seal.files covers the exact set of all regular members except the seal. Re-read and verify membership, byte counts, digests, location, plan and trial identity. Reject links or extra files. Bind the run tree to the trusted archive index. Never claim an unsigned local hash protects against someone who can replace that index too (`runtime/process.py:380-437`, `core/grade.py:242-267`).
* Offline, verify archive identity and exact bytes **before** opening a probe. Recompute the schedule, comparison policy, handshake and receipt checks, timelines, stream closure, joins, coverage and metrics. Recheck every environment lease, invalidating both trials if a resource ID was reused (`core/grade.py:623-670`). Expose typed views and files to reviewed, isolated Candle task checks. Port new task packages to these views. For example join `Msg.tool.stamp`, `Msg.calls`, handles, markers and attempts for prompt stability, or fold, pass, summary receipt and State for compaction. Keep the CSV check on exact output bytes with strict decimal parsing. Re-run positive and negative task fixtures through these same views. No raw host event vocabulary or SDK in the new core.
* Re-grade into a fresh grade ID keyed to the run digest, seal digest per trial, task grader hash and installed grader code hash. A replacement grader must preserve the task input digest. Stage a private copy, flag grader_changed and fail unanswerable new requirements. Recheck source stability and run digest after grading. Compare two grades only on the same verified run and trial keys. Bind reports to the selected grade hash and run hash. No model access, process adapter, live checkout, writable evidence or mount resolution during grading (`core/spec.py:562-588`, `core/grade.py:490-547,672-684`, `core/archive.py:151-208,449-493`).

### Existing bytes

Dispatch by archive schema **before** constructing any new models. Package a frozen, host-free v2 reader and evaluator in a separate compatibility distribution. It contains the historical parsers, pure metric/triage rules, path and stamp projections, manifest reconciliation and probe import shims. It has no launch or adapter dependency. Keep host-specific strings and legacy log classification in this distribution only. The new core selects an installed archive reader by schema, never by host name. No rewriting, re-sealing, upgrading missing evidence to observations or falling back after a malformed plan.

* Preserve schema 2's exact member set and checks, including nested observation, snapshot and user-data manifests. A plan requires its original seal. A standalone unsealed hand-built bundle may use legacy unplanned mode only when truly planless and unsealed. Refuse a removed plan with a remaining seal, unreadable plan, unknown schema, or mixed records. The current model explicitly rejects other schema versions (`core/bundle.py:68-110,565-661,777-792`). Compatibility with arbitrary older unknown schemas is **not verified**.
* A missing evidence plan means empty and forbids unexplained observations. Preserve original omitted defaults, identity hashing, old comparison defaults and policy versions, source receipt versions 1/2, skill activation checks and environment contract defaults (`core/evidence/resolve.py:263-269`, `core/evidence/manifest.py:168-207,298-318`, `core/interventions/registry.py:49-67`, `core/materials/harness.py:212-234`, `core/environment.py:67-106`).
* Execute only approved task probes against their original context, including staged `events`, `runs`, state, evidence reader, outputs and hidden data. Preserve both the old `scripts.benchmark.agent_tasks.*` imports and `candle.core.metrics.tool_outcome` inside the isolated v2 grading environment (`src/scripts/benchmark/agent_tasks/bundle.py:1-5`, `src/scripts/benchmark/agent_tasks/checks.py:1-6`, `tasks/deliver-csv-summary/probe.py:9-10`, `tasks/system-stable-tool-result/probe.py:25-35`). Never import an archived host module. A custom probe requiring one needs a reviewed replacement grader or remains unscored.

## Two worked turns

These are constructed conformance vectors. Each begins just after hello (q=1) and open (q=2) on a fresh trial connection. The frozen preview expects the exact receipt shown at ready. The provider lines below give the selected set in display order. Canonicalize the offer order before hashing Caps. The thread in ready is the one open returned. The selected Provider objects are the relevant slice of Caps. Build, environment, settings and registration pins are illustrative. The examples omit only the four-byte lengths, computed as the byte length of the JSON following the direction prefix. Each line is a full frame body. C> and A> are annotations. Both traces end in EOF and exit 0.

### DeerFlow, a read and a retried reply

Use the actual turn and seed of `tasks/system-stable-tool-result/task.yaml:5-13` and `tasks/system-stable-tool-result/seed/uploads/note.txt:1`. The one-shot 429 and subsequent answer come from `scripted/system-stable-tool-result.yaml:1-5`. This example adds both tool observer requests to the task requirements. It uses a small illustrative assembly, one bound tool with 120 rendered schema characters, the marker literals from `adapters/deerflow/offline.py:13-23` and a simplified prompt. Counts below are calculated from the example bytes.

| Frames | What Candle can check |
|---|---|
| q3, q4 k1–2 | Eight uploaded bytes, then a matching receipt for a lead with three observer identities. Only after go does the turn supply its input. |
| k3–4, ticket 1 | Logical 1 attempt 1 asks for read_file. The issuing response is `scripted:0:0`, call `call_0_0_0`. |
| k5–9 | Enter visible then raw, exit raw then visible. Same content hash, absent stamp on raw, success stamp on visible. The journal copy lacks a stamp. The state copy has one. |
| k10–12, tickets 2 and 3 | The next request includes the envelope. A 429 leaves logical 2 pending. Attempt 2 answers lantern. Three physical request facts, two answered calls, one recovered issue. |
| k13–16, q4 result, q5 | Last response, stop, empty presentation and terminal. Verify seven journal items, 201 input and 40 output tokens, one issued tool and zero confirmed tool errors. Confirm one system digest and no duplicated contract through the retry. |

<details>
<summary>Exact selected providers, frame bodies and file bytes</summary>

Selected Provider objects, one per line.

~~~jsonl
{"name":"df:artifacts","version":"1","digest":"2c502879f7a496211cd7de6a8ddde31b44eee1e52c220d5f0e296d7555625f3e","kind":"native","evidence":"artifacts.v1","scopes":["lead"],"point":"files","order":0,"params":{},"proof":"inventory","modes":["script"],"features":[]}
{"name":"df:run_events","version":"1","digest":"b137ceedaea2463c4a49182adf567b540898c473e801a6060bff78211e701d22","kind":"native","evidence":"run_events.v1","scopes":["lead"],"point":"journal","order":0,"params":{},"proof":"journal","modes":["script"],"features":[]}
{"name":"df:usage","version":"1","digest":"8efcb8373e41a0d7b6e0f831b706975eac424966b10fc69bc15449a426dcf58f","kind":"native","evidence":"usage.v1","scopes":["lead"],"point":"accounting","order":0,"params":{},"proof":"reported","modes":["script"],"features":["usage.by_kind"]}
{"name":"df:conversation_state","version":"1","digest":"0d9d3e38de9d20c9e3b48c6e4a43709d4b8e927e040655facc8964124f14e5ee","kind":"native","evidence":"conversation_state.v1","scopes":["lead"],"point":"state","order":0,"params":{},"proof":"state","modes":["script"],"features":["state.handles","state.stamps"]}
{"name":"df:delivery","version":"1","digest":"9f795aac5754f4c53a38db15cb84604279d6944f7a7f7cd11bf169b6715dee88","kind":"native","evidence":"delivery.v1","scopes":["lead"],"point":"delivery","order":0,"params":{},"proof":"journal","modes":["script"],"features":[]}
{"name":"df:model_requests","version":"1","digest":"9035c69ca02ad74bfb0483a631d2ce7db42e112f9dd776e01543dfe2d8d0c47f","kind":"observer","evidence":"model_requests.v1","scopes":["lead"],"point":"physical","order":0,"params":{"markers":{"artifact_handles":"## Available artifact handles","durable_authority_contract":"## Durable context authority contract","durable_context_data":"</durable_context_data>","tool_result_contract":"Tool-result JSON envelopes separate reported execution metadata","tool_result_envelope":"\"deerflow_tool_meta\":"}},"proof":"relay","modes":["script"],"features":["markers.artifact_handles","markers.durable_authority_contract","markers.durable_context_data","markers.tool_result_contract","markers.tool_result_envelope","retry.logical"]}
{"name":"df:tool_raw_results","version":"1","digest":"7f9bf6713756a39fb8629da56089a648fecf36fef90bec5edf05f98b3c7752e0","kind":"observer","evidence":"tool_raw_results.v1","scopes":["lead"],"point":"raw","order":0,"params":{},"proof":"entries","modes":["script"],"features":[]}
{"name":"df:tool_visible_results","version":"1","digest":"ea87721a91f17a5b4b92ca43f200d52a53f39d113f513196b270a1fec7b8eec7","kind":"observer","evidence":"tool_visible_results.v1","scopes":["lead"],"point":"visible","order":0,"params":{},"proof":"entries","modes":["script"],"features":[]}
~~~

Frame bodies in transmission order.

~~~text
C> {"t":"call","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":3,"m":"publish","ms":299000,"a":{"number":1,"files":{"note.txt":{"bytes":8,"sha256":"5e85764f37341114bb93f108e1c0fce63ef3b83b62898e2aa852d9086f538dea"}}}}
A> {"t":"ok","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":3,"z":{"number":1,"accepted":{"note.txt":{"bytes":8,"sha256":"5e85764f37341114bb93f108e1c0fce63ef3b83b62898e2aa852d9086f538dea"}},"before":{},"visible":{"note.txt":{"bytes":8,"sha256":"5e85764f37341114bb93f108e1c0fce63ef3b83b62898e2aa852d9086f538dea"}}}}
C> {"t":"call","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"m":"turn","ms":298999,"a":{"number":1,"text":"SYNTHETIC: read the uploaded note.txt and reply with the one word it holds.","publish":"a13ee815e9c68c2c5f291ba63f56fe08a37e1740aea7899ea4e605bb5c3f127f"}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":1,"v":{"type":"ready","ref":{"turn":1,"thread":"df-thread","run":"df-1"},"lead":{"id":"L","kind":"lead","name":"lead","parent":null,"task":"df-1","resumed":false},"receipt":{"build":{"adapter":"32c220482c68413fbf8290e3b1e49b0a85901cfcd62ab0738760568a2a6e8a57","runtime":"d92c6a81b2ff50096bcda80885427d1f59a25b5f483f7055523504925d16ab23","host":"a5a5490e2bd0eeb036647b6dc1094a064f8b68204c7a44969d6d667c6f0cc48e","dependencies":"54b72306457edd6680f16e07eedfd864171859d09a2e5aef44e5556157bb9d9d","revision":"r1","dirty":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","parts":{"agent":"a891f17e0129d08deec2b31b52675fcd7ef2c745552e8a1373c035e3fb1631e4"},"policy":"f324ec63d4764c82fac91d26b1fce5060c7b728dadd89b3df7c82f73fc82699e"},"settings":"45ef1947e8077a2128cbc33e6aa9380633b40e5a559f95b5c9491d4a4f6ce5c8","pins":"44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a","env":"c7cc5fd0d327911b2daaf90405104ed1a08b4aad31fdae46e21e23486154b65d","routes":[{"route":"answer","mode":"script","name":"scripted","options":{},"script":{"bytes":271,"sha256":"810f609a6a9272f8c1833e76b754430786215d62ebe537e002da856d223768b4"}}],"assembly":{"level":"effective","model":"scripted","tools":["read_file"],"components":["Logical","Physical","Visible","Raw"],"skills":[],"catalog":null,"parameters":{},"policies":{},"prompt":"b82dffa5e2ee299a5bafa5128068e40a05ab205bf8b760877df4270b3c65aaf9"},"mounts":[{"provider":"49686581c62c742bb205f788e0d7cdc857a73467f7ca856f6982ef7d3d246158","count":1},{"provider":"f3ac2f4b27308a074347a33e2d655dd5426cf7db7951534097f08d84a3933ee5","count":1},{"provider":"6faf8ddc9dac35acb5c151368a00634ef8a0471f843f6ae75768effab3bdca8c","count":1}],"origins":{"agent":"a891f17e0129d08deec2b31b52675fcd7ef2c745552e8a1373c035e3fb1631e4"},"loaded":{},"unloaded":[],"installed":{}}}}
C> {"t":"go","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"run":"df-1","ready":"97faff59ca656b8133781bd02377f7d89334db54c946c942a5e208cf0c06ce12","ms":298994}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":2,"v":{"type":"journal","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"pos":1,"item":{"kind":"input","message":{"id":"h1","role":"human","content":"SYNTHETIC: read the uploaded note.txt and reply with the one word it holds.","calls":[],"tool":null}}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":3,"v":{"type":"fact","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"provider":"49686581c62c742bb205f788e0d7cdc857a73467f7ca856f6982ef7d3d246158","evidence":"model_requests.v1","seq":1,"value":{"ticket":1,"decision":{"logical":1,"attempt":1},"messages":[{"index":0,"role":"human","chars":75,"sha256":"a3f0980a9dc4f59497d4b894e062b7294ba3374fa9fff0661a94096315c814ff","tool_call_ids":[]}],"system_sha256":"cefc44840b77db17af6dd2d29153d8d0b6d6692a91bf365e2bbd8fe7523ad343","system_blocks":1,"tools_sha256":"5603fa042543fc28118f3b5ff39ef4c3eb6c93b579f2131aeaa5d6cb6eb0537e","tool_names":["read_file"],"markers":{"artifact_handles":0,"durable_authority_contract":1,"durable_context_data":0,"tool_result_contract":1,"tool_result_envelope":0},"tokens":null}}}
A> {"t":"ask","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"ticket":1,"request":{"at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"route":"answer","decision":{"logical":1,"attempt":1},"body":{"mode":"script","messages":[{"id":null,"role":"system","text":"Tool-result JSON envelopes separate reported execution metadata\n## Durable context authority contract","tool_call_id":null},{"id":"h1","role":"human","text":"SYNTHETIC: read the uploaded note.txt and reply with the one word it holds.","tool_call_id":null}],"tool_chars":120,"split":null}}}
C> {"t":"end","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"ticket":1,"reply":{"kind":"answer","id":"scripted:0:0","text":"","calls":[{"id":"call_0_0_0","name":"read_file","args":{"description":"Read the note","path":"/mnt/user-data/uploads/note.txt"}}],"tokens":{"input":74,"output":38,"total":112,"cache_read":null},"summary":null}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":4,"v":{"type":"journal","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"pos":2,"item":{"kind":"response","message":{"id":"scripted:0:0","role":"ai","content":"","calls":[{"id":"call_0_0_0","name":"read_file","args":{"description":"Read the note","path":"/mnt/user-data/uploads/note.txt"}}],"tool":null},"ticket":1,"model":"scripted","tokens":{"input":74,"output":38,"total":112,"cache_read":null},"latency_ms":3,"summary":null}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":5,"v":{"type":"enter","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"provider":"6faf8ddc9dac35acb5c151368a00634ef8a0471f843f6ae75768effab3bdca8c","tool":{"response_id":"scripted:0:0","tool_call_id":"call_0_0_0","attempt":1,"placement":"visible"}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":6,"v":{"type":"enter","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"provider":"f3ac2f4b27308a074347a33e2d655dd5426cf7db7951534097f08d84a3933ee5","tool":{"response_id":"scripted:0:0","tool_call_id":"call_0_0_0","attempt":1,"placement":"raw"}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":7,"v":{"type":"fact","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"provider":"f3ac2f4b27308a074347a33e2d655dd5426cf7db7951534097f08d84a3933ee5","evidence":"tool_raw_results.v1","seq":1,"value":{"tool":{"response_id":"scripted:0:0","tool_call_id":"call_0_0_0","attempt":1,"placement":"raw"},"outcome":"returned","exception":null,"result":"message","messages":[{"message_id":"m1","tool_call_id":"call_0_0_0","name":"read_file","chars":8,"content_sha256":"187ed5581bdb1bc68fbed0762611b731f811e2ca123993a321c0fcb200b48d5b","status":"success","stamp":null,"transforms":[]}],"other_messages":0}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":8,"v":{"type":"fact","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"provider":"6faf8ddc9dac35acb5c151368a00634ef8a0471f843f6ae75768effab3bdca8c","evidence":"tool_visible_results.v1","seq":1,"value":{"tool":{"response_id":"scripted:0:0","tool_call_id":"call_0_0_0","attempt":1,"placement":"visible"},"outcome":"returned","exception":null,"result":"message","messages":[{"message_id":"m1","tool_call_id":"call_0_0_0","name":"read_file","chars":8,"content_sha256":"187ed5581bdb1bc68fbed0762611b731f811e2ca123993a321c0fcb200b48d5b","status":"success","stamp":{"status":"success","error_type":null,"source":"tool_return"},"transforms":[]}],"other_messages":0}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":9,"v":{"type":"journal","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"pos":3,"item":{"kind":"result","message":{"id":"m1","role":"tool","content":"lantern\n","calls":[],"tool":{"response_id":"scripted:0:0","tool_call_id":"call_0_0_0","name":"read_file","status":"success","stamp":null,"transforms":[]}}}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":10,"v":{"type":"fact","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"provider":"49686581c62c742bb205f788e0d7cdc857a73467f7ca856f6982ef7d3d246158","evidence":"model_requests.v1","seq":2,"value":{"ticket":2,"decision":{"logical":2,"attempt":1},"messages":[{"index":0,"role":"human","chars":75,"sha256":"a3f0980a9dc4f59497d4b894e062b7294ba3374fa9fff0661a94096315c814ff","tool_call_ids":[]},{"index":1,"role":"ai","chars":0,"sha256":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","tool_call_ids":["call_0_0_0"]},{"index":2,"role":"tool","chars":60,"sha256":"006ef44ab596bdf30b10ed70340d736a8ebb81f758324923b3ff02faf1b4d79c","tool_call_ids":["call_0_0_0"]}],"system_sha256":"cefc44840b77db17af6dd2d29153d8d0b6d6692a91bf365e2bbd8fe7523ad343","system_blocks":1,"tools_sha256":"5603fa042543fc28118f3b5ff39ef4c3eb6c93b579f2131aeaa5d6cb6eb0537e","tool_names":["read_file"],"markers":{"artifact_handles":0,"durable_authority_contract":1,"durable_context_data":0,"tool_result_contract":1,"tool_result_envelope":1},"tokens":null}}}
A> {"t":"ask","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"ticket":2,"request":{"at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"route":"answer","decision":{"logical":2,"attempt":1},"body":{"mode":"script","messages":[{"id":null,"role":"system","text":"Tool-result JSON envelopes separate reported execution metadata\n## Durable context authority contract","tool_call_id":null},{"id":"h1","role":"human","text":"SYNTHETIC: read the uploaded note.txt and reply with the one word it holds.","tool_call_id":null},{"id":"scripted:0:0","role":"ai","text":"[{\"id\": \"call_0_0_0\", \"name\": \"read_file\", \"args\": {\"description\": \"Read the note\", \"path\": \"/mnt/user-data/uploads/note.txt\"}, \"type\": \"tool_call\"}]","tool_call_id":null},{"id":"m1","role":"tool","text":"{\"deerflow_tool_meta\":{\"status\":\"success\"},\"text\":\"lantern\"}","tool_call_id":"call_0_0_0"}],"tool_chars":120,"split":null}}}
C> {"t":"end","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"ticket":2,"reply":{"kind":"failure","http":429,"type":"rate","code":null,"message":"scripted provider failure"}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":11,"v":{"type":"journal","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"pos":4,"item":{"kind":"issue","issue":{"where":"model","stop":{"class":"provider","reason":"rate"},"type":"rate","http":429,"code":null,"ticket":2,"retry":"pending","fallback":false}}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":12,"v":{"type":"fact","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"provider":"49686581c62c742bb205f788e0d7cdc857a73467f7ca856f6982ef7d3d246158","evidence":"model_requests.v1","seq":3,"value":{"ticket":3,"decision":{"logical":2,"attempt":2},"messages":[{"index":0,"role":"human","chars":75,"sha256":"a3f0980a9dc4f59497d4b894e062b7294ba3374fa9fff0661a94096315c814ff","tool_call_ids":[]},{"index":1,"role":"ai","chars":0,"sha256":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","tool_call_ids":["call_0_0_0"]},{"index":2,"role":"tool","chars":60,"sha256":"006ef44ab596bdf30b10ed70340d736a8ebb81f758324923b3ff02faf1b4d79c","tool_call_ids":["call_0_0_0"]}],"system_sha256":"cefc44840b77db17af6dd2d29153d8d0b6d6692a91bf365e2bbd8fe7523ad343","system_blocks":1,"tools_sha256":"5603fa042543fc28118f3b5ff39ef4c3eb6c93b579f2131aeaa5d6cb6eb0537e","tool_names":["read_file"],"markers":{"artifact_handles":0,"durable_authority_contract":1,"durable_context_data":0,"tool_result_contract":1,"tool_result_envelope":1},"tokens":null}}}
A> {"t":"ask","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"ticket":3,"request":{"at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"route":"answer","decision":{"logical":2,"attempt":2},"body":{"mode":"script","messages":[{"id":null,"role":"system","text":"Tool-result JSON envelopes separate reported execution metadata\n## Durable context authority contract","tool_call_id":null},{"id":"h1","role":"human","text":"SYNTHETIC: read the uploaded note.txt and reply with the one word it holds.","tool_call_id":null},{"id":"scripted:0:0","role":"ai","text":"[{\"id\": \"call_0_0_0\", \"name\": \"read_file\", \"args\": {\"description\": \"Read the note\", \"path\": \"/mnt/user-data/uploads/note.txt\"}, \"type\": \"tool_call\"}]","tool_call_id":null},{"id":"m1","role":"tool","text":"{\"deerflow_tool_meta\":{\"status\":\"success\"},\"text\":\"lantern\"}","tool_call_id":"call_0_0_0"}],"tool_chars":120,"split":null}}}
C> {"t":"end","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"ticket":3,"reply":{"kind":"answer","id":"scripted:0:1","text":"lantern","calls":[],"tokens":{"input":127,"output":2,"total":129,"cache_read":null},"summary":null}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":13,"v":{"type":"journal","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"pos":5,"item":{"kind":"response","message":{"id":"scripted:0:1","role":"ai","content":"lantern","calls":[],"tool":null},"ticket":3,"model":"scripted","tokens":{"input":127,"output":2,"total":129,"cache_read":null},"latency_ms":3,"summary":null}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":14,"v":{"type":"stopped","ref":{"turn":1,"thread":"df-thread","run":"df-1"},"status":"success","stop":null}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":15,"v":{"type":"journal","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"pos":6,"item":{"kind":"delivery","paths":[],"produced":[],"basis":"presented"}}}
A> {"t":"row","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"k":16,"v":{"type":"journal","at":{"turn":1,"thread":"df-thread","run":"df-1","actor":"L"},"pos":7,"item":{"kind":"terminal","status":"success","stop":null}}}
A> {"t":"ok","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":4,"z":{"turn":1,"thread":"df-thread","run":"df-1","status":"success","stop":null,"usage":{"calls":2,"input":201,"output":40,"total":241,"by_kind":{"lead":241},"by_actor":{"L":241},"missing":{},"source":"run"},"last":7}}
C> {"t":"call","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":5,"m":"finish","ms":30000,"a":{"runs":["df-1"],"cause":"done"}}
A> {"t":"ok","s":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","q":5,"z":{"runs":["df-1"],"final":{"uploads/note.txt":{"bytes":8,"sha256":"5e85764f37341114bb93f108e1c0fce63ef3b83b62898e2aa852d9086f538dea"}},"state":{"bytes":753,"sha256":"2ca843ab90a6d1a0ddd175e7aaece690aaa8786af27d3e4e235ff5d5b95857a4"},"receipt":{"build":{"adapter":"32c220482c68413fbf8290e3b1e49b0a85901cfcd62ab0738760568a2a6e8a57","runtime":"d92c6a81b2ff50096bcda80885427d1f59a25b5f483f7055523504925d16ab23","host":"a5a5490e2bd0eeb036647b6dc1094a064f8b68204c7a44969d6d667c6f0cc48e","dependencies":"54b72306457edd6680f16e07eedfd864171859d09a2e5aef44e5556157bb9d9d","revision":"r1","dirty":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","parts":{"agent":"a891f17e0129d08deec2b31b52675fcd7ef2c745552e8a1373c035e3fb1631e4"},"policy":"f324ec63d4764c82fac91d26b1fce5060c7b728dadd89b3df7c82f73fc82699e"},"settings":"45ef1947e8077a2128cbc33e6aa9380633b40e5a559f95b5c9491d4a4f6ce5c8","pins":"44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a","env":"c7cc5fd0d327911b2daaf90405104ed1a08b4aad31fdae46e21e23486154b65d","routes":[{"route":"answer","mode":"script","name":"scripted","options":{},"script":{"bytes":271,"sha256":"810f609a6a9272f8c1833e76b754430786215d62ebe537e002da856d223768b4"}}],"assembly":{"level":"effective","model":"scripted","tools":["read_file"],"components":["Logical","Physical","Visible","Raw"],"skills":[],"catalog":null,"parameters":{},"policies":{},"prompt":"b82dffa5e2ee299a5bafa5128068e40a05ab205bf8b760877df4270b3c65aaf9"},"mounts":[{"provider":"49686581c62c742bb205f788e0d7cdc857a73467f7ca856f6982ef7d3d246158","count":1},{"provider":"f3ac2f4b27308a074347a33e2d655dd5426cf7db7951534097f08d84a3933ee5","count":1},{"provider":"6faf8ddc9dac35acb5c151368a00634ef8a0471f843f6ae75768effab3bdca8c","count":1}],"origins":{"agent":"a891f17e0129d08deec2b31b52675fcd7ef2c745552e8a1373c035e3fb1631e4"},"loaded":{},"unloaded":[],"installed":{}},"streams":[{"evidence":"artifacts.v1","provider":"66acb70fccd9298b600c6de718edbf33cedf48b27facdcd2b79c43481b578235","opened":1,"written":1,"lost":0},{"evidence":"conversation_state.v1","provider":"d8074b2da633007dede51f41a44e786d3969020f97994b37aacfc1cc2b2df97e","opened":1,"written":1,"lost":0},{"evidence":"delivery.v1","provider":"100b5f8d4efeda4d34634d85f8b4a3089b35ab7e2ebbe796b559896678ab6d49","opened":1,"written":1,"lost":0},{"evidence":"model_requests.v1","provider":"49686581c62c742bb205f788e0d7cdc857a73467f7ca856f6982ef7d3d246158","opened":3,"written":3,"lost":0},{"evidence":"run_events.v1","provider":"725140b99a929ccacf756d8913d9039c3d2e76cc057eb47322f0b9ac8c8a56f2","opened":7,"written":7,"lost":0},{"evidence":"tool_raw_results.v1","provider":"f3ac2f4b27308a074347a33e2d655dd5426cf7db7951534097f08d84a3933ee5","opened":1,"written":1,"lost":0},{"evidence":"tool_visible_results.v1","provider":"6faf8ddc9dac35acb5c151368a00634ef8a0471f843f6ae75768effab3bdca8c","opened":1,"written":1,"lost":0},{"evidence":"usage.v1","provider":"ee7b32898143ae406b77b57e9fbc8663db5a5f33644abf3d87f19caaabdc21f9","opened":1,"written":1,"lost":0}],"rows":16,"digest":"5acd253e5bed19c112683e99611f5f308525741e06969ef84dac87b8cd9d1dae","quiescent":true}}
~~~

The state file is the following single UTF-8 line without a trailing LF.

~~~json
{"turn":1,"thread":"df-thread","run":"df-1","messages":[{"id":"h1","role":"human","content":"SYNTHETIC: read the uploaded note.txt and reply with the one word it holds.","calls":[],"tool":null},{"id":"scripted:0:0","role":"ai","content":"","calls":[{"id":"call_0_0_0","name":"read_file","args":{"description":"Read the note","path":"/mnt/user-data/uploads/note.txt"}}],"tool":null},{"id":"m1","role":"tool","content":"lantern\n","calls":[],"tool":{"response_id":"scripted:0:0","tool_call_id":"call_0_0_0","name":"read_file","status":"success","stamp":{"status":"success","error_type":null,"source":"tool_return"},"transforms":[]}},{"id":"scripted:0:1","role":"ai","content":"lantern","calls":[],"tool":null}],"summary":null,"handles":[],"fallback":null}
~~~

</details>

### CLI with no middleware hooks

Assume a single-turn binary, a trusted wrapper that observes its exit and final reply, and a local scripted server that forwards one request through ask. It has no model middleware, logical-call IDs, task callbacks, conversation snapshot, native delivery or tool evidence. The question asks for an exact final reply. The script file contains exactly `{"turns":[[{"text":"OK"}]]}` without a newline. The wrapper verifies the binary's final stdout against the answer before recording response. Its launch-only experiment varies a supported output-format option and checks that the expected output channel was actually exercised. The hypothetical CLI semantics and applicability to a specific Codex build are **not verified**.

| Frames | What Candle can check |
|---|---|
| q3, q4 k1–2 | Even a turn without uploads crosses the publication barrier. Confirm the frozen launch descriptor, no mounts and one input. |
| Ticket 1, k3 | Decision is null. A server request cannot establish a logical boundary. One scripted response is corroborated by the final CLI output. |
| k4–6, q4 result, q5 | Confirm natural completion, unknown presentation, four journal items, 4 + 1 tokens from the relay, and a verified empty file inventory. Grade OK against the reply. No tool, child, state or compaction zero follows. |

An optional `tool_visible_results.v1` request here has no selected provider and no Count. Making it required changes the result at planning to `no_provider`. Neither an invented hook nor a special CLI execution branch is needed.

<details>
<summary>Exact selected providers, frame bodies and file bytes</summary>

Selected Provider objects, one per line.

~~~jsonl
{"name":"cli:artifacts","version":"1","digest":"0bd43730047eb1aafe46d09f851cd32b5ea752dfd508ad1fc592c5d1ee13efe6","kind":"native","evidence":"artifacts.v1","scopes":["lead"],"point":"files","order":0,"params":{},"proof":"inventory","modes":["script"],"features":[]}
{"name":"cli:run_events","version":"1","digest":"5b0a046c9821ef69b0e41b03f97564f7576e7adcdef308b579532c525d44d086","kind":"native","evidence":"run_events.v1","scopes":["lead"],"point":"journal","order":0,"params":{},"proof":"journal","modes":["script"],"features":[]}
{"name":"cli:usage","version":"1","digest":"d739d70faeb06e06358018b755e232dc59e962d9d95f1ade45799c04f5f6fbbf","kind":"native","evidence":"usage.v1","scopes":["lead"],"point":"accounting","order":0,"params":{},"proof":"relay","modes":["script"],"features":["usage.by_kind"]}
~~~

Frame bodies in transmission order.

~~~text
C> {"t":"call","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":3,"m":"publish","ms":299000,"a":{"number":1,"files":{}}}
A> {"t":"ok","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":3,"z":{"number":1,"accepted":{},"before":{},"visible":{}}}
C> {"t":"call","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"m":"turn","ms":298999,"a":{"number":1,"text":"Reply with OK.","publish":"a1ca1407f83bfa2ca861997abcd2d06ccf7dfbab2351ab8b631706f36f7170d9"}}
A> {"t":"row","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"k":1,"v":{"type":"ready","ref":{"turn":1,"thread":"cli-thread","run":"cli-1"},"lead":{"id":"L","kind":"lead","name":"lead","parent":null,"task":"cli-1","resumed":false},"receipt":{"build":{"adapter":"99bb88401742848e032fd6f51709415fb6be169a72d2e5d7fc44289255160d3c","runtime":"d92c6a81b2ff50096bcda80885427d1f59a25b5f483f7055523504925d16ab23","host":"31a26516362262a5cc9331078bce2e53ad724023e222894ff9fb96f18db4d223","dependencies":"239d72e8d30cb8510947f0608449b0bb374c3dee632917f7658499d58e49dd6f","revision":"r1","dirty":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","parts":{"agent":"6bba04e1ed63fc663a52b4af4996a688b3259556de3a055f6a2a8f679ac3add3"},"policy":"909ed82cf8a253f8c971751a39265ac921e78ec22f68d4e39424ff970691f76b"},"settings":"7fa82ece4bc0e8da0e1b04ed4a3f59e488c24e920116c651244a26c5db95f9ac","pins":"44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a","env":"c7cc5fd0d327911b2daaf90405104ed1a08b4aad31fdae46e21e23486154b65d","routes":[{"route":"answer","mode":"script","name":"scripted","options":{},"script":{"bytes":27,"sha256":"6389fdf29a8782dc8f6211469655867d616dc573c4d7081e5b425fafd2221548"}}],"assembly":{"level":"launch","model":"scripted","tools":null,"components":null,"skills":null,"catalog":null,"parameters":{"format":"text"},"policies":{},"prompt":null},"mounts":[],"origins":{"agent":"6bba04e1ed63fc663a52b4af4996a688b3259556de3a055f6a2a8f679ac3add3"},"loaded":{},"unloaded":[],"installed":{}}}}
C> {"t":"go","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"run":"cli-1","ready":"ee61f5da110697a1da726d5c594048a405c4d9fca2c19d6512faabe2b582a6f2","ms":298994}
A> {"t":"row","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"k":2,"v":{"type":"journal","at":{"turn":1,"thread":"cli-thread","run":"cli-1","actor":"L"},"pos":1,"item":{"kind":"input","message":{"id":"h1","role":"human","content":"Reply with OK.","calls":[],"tool":null}}}}
A> {"t":"ask","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"ticket":1,"request":{"at":{"turn":1,"thread":"cli-thread","run":"cli-1","actor":"L"},"route":"answer","decision":null,"body":{"mode":"script","messages":[{"id":"h1","role":"human","text":"Reply with OK.","tool_call_id":null}],"tool_chars":0,"split":null}}}
C> {"t":"end","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"ticket":1,"reply":{"kind":"answer","id":"scripted:0:0","text":"OK","calls":[],"tokens":{"input":4,"output":1,"total":5,"cache_read":null},"summary":null}}
A> {"t":"row","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"k":3,"v":{"type":"journal","at":{"turn":1,"thread":"cli-thread","run":"cli-1","actor":"L"},"pos":2,"item":{"kind":"response","message":{"id":"scripted:0:0","role":"ai","content":"OK","calls":[],"tool":null},"ticket":1,"model":"scripted","tokens":{"input":4,"output":1,"total":5,"cache_read":null},"latency_ms":3,"summary":null}}}
A> {"t":"row","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"k":4,"v":{"type":"stopped","ref":{"turn":1,"thread":"cli-thread","run":"cli-1"},"status":"success","stop":null}}
A> {"t":"row","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"k":5,"v":{"type":"journal","at":{"turn":1,"thread":"cli-thread","run":"cli-1","actor":"L"},"pos":3,"item":{"kind":"delivery","paths":null,"produced":null,"basis":"unknown"}}}
A> {"t":"row","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"k":6,"v":{"type":"journal","at":{"turn":1,"thread":"cli-thread","run":"cli-1","actor":"L"},"pos":4,"item":{"kind":"terminal","status":"success","stop":null}}}
A> {"t":"ok","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":4,"z":{"turn":1,"thread":"cli-thread","run":"cli-1","status":"success","stop":null,"usage":{"calls":1,"input":4,"output":1,"total":5,"by_kind":{"lead":5},"by_actor":{"L":5},"missing":{},"source":"relay"},"last":4}}
C> {"t":"call","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":5,"m":"finish","ms":30000,"a":{"runs":["cli-1"],"cause":"done"}}
A> {"t":"ok","s":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","q":5,"z":{"runs":["cli-1"],"final":{},"state":null,"receipt":{"build":{"adapter":"99bb88401742848e032fd6f51709415fb6be169a72d2e5d7fc44289255160d3c","runtime":"d92c6a81b2ff50096bcda80885427d1f59a25b5f483f7055523504925d16ab23","host":"31a26516362262a5cc9331078bce2e53ad724023e222894ff9fb96f18db4d223","dependencies":"239d72e8d30cb8510947f0608449b0bb374c3dee632917f7658499d58e49dd6f","revision":"r1","dirty":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","parts":{"agent":"6bba04e1ed63fc663a52b4af4996a688b3259556de3a055f6a2a8f679ac3add3"},"policy":"909ed82cf8a253f8c971751a39265ac921e78ec22f68d4e39424ff970691f76b"},"settings":"7fa82ece4bc0e8da0e1b04ed4a3f59e488c24e920116c651244a26c5db95f9ac","pins":"44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a","env":"c7cc5fd0d327911b2daaf90405104ed1a08b4aad31fdae46e21e23486154b65d","routes":[{"route":"answer","mode":"script","name":"scripted","options":{},"script":{"bytes":27,"sha256":"6389fdf29a8782dc8f6211469655867d616dc573c4d7081e5b425fafd2221548"}}],"assembly":{"level":"launch","model":"scripted","tools":null,"components":null,"skills":null,"catalog":null,"parameters":{"format":"text"},"policies":{},"prompt":null},"mounts":[],"origins":{"agent":"6bba04e1ed63fc663a52b4af4996a688b3259556de3a055f6a2a8f679ac3add3"},"loaded":{},"unloaded":[],"installed":{}},"streams":[{"evidence":"artifacts.v1","provider":"b0fa55141922aecad6630d8cac253853394114b44e45c69dabc6092636648d44","opened":0,"written":0,"lost":0},{"evidence":"run_events.v1","provider":"a4d8a3578a424133091774cc77e1253d4e72abc31e34dbdc81f6867aa46d48bd","opened":4,"written":4,"lost":0},{"evidence":"usage.v1","provider":"f0705ea19224d0a440c8af144ef247035c5b9877d499a2e09c13b146c6be3967","opened":1,"written":1,"lost":0}],"rows":6,"digest":"92063fae33cc872b9edbca0da2628d7893bce093f71392940dd603b8262c7a2e","quiescent":true}}
~~~

</details>

## Checks that could reject this proposal

The following small check is executable from the repository root. It checks the published examples, including order and the exact closing digest. It does not exercise an implementation.

~~~python
from hashlib import sha256
from pathlib import Path
import json

def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()

def digest(value):
    return sha256(encode(value)).hexdigest()

text = Path("lab/round1/design-control.md").read_text()
examples = text.split("<" + "details>\n")[1:]
assert len(examples) == 2
for example, expected in zip(examples, [(16, 3, 241), (6, 1, 5)]):
    lines = example.partition("</" + "details>")[0].splitlines()
    frames = [json.loads(line[3:]) for line in lines if line.startswith(("C> ", "A> "))]
    rows = [f for f in frames if f["t"] == "row"]
    asks = [f["ticket"] for f in frames if f["t"] == "ask"]
    replies = [f for f in frames if f["t"] == "end"]
    assert asks == [f["ticket"] for f in replies] == list(range(1, len(asks) + 1))
    assert frames[2]["a"]["publish"] == digest(frames[1]["z"])
    assert frames[4]["ready"] == digest(rows[0]["v"])
    close = frames[-1]["z"]
    assert [r["k"] for r in rows] == list(range(1, close["rows"] + 1))
    assert sha256(b"".join(encode(r) + b"\n" for r in rows)).hexdigest() == close["digest"]
    total = sum(f["reply"]["tokens"]["total"] for f in replies if f["reply"]["kind"] == "answer")
    assert total == frames[-3]["z"]["usage"]["total"]
    assert (len(rows), len(asks), total) == expected
~~~

For implementation acceptance, run both readers on the same frozen v2 trials with the checkout unavailable. Independently run the old and new execution paths against identical pinned scripts and compare per-check fields, exclusions, pair order, caller costs, retry, cache and coverage facts. Compare time metrics on the same recording, since independent runs measure different durations. The repository oracle expects smoke 1/1 passing in each arm, compaction 2/2 each with one third-turn pass and one confirmed zero per arm, and prompt stability 0/2 control versus 2/2 treatment with only system-stable failing. Expect 1, 2 and 2 cost pairs respectively, 3 physical requests for the retry case, 2 for the durable case, and summary instruction marker counts 0 and 1 for control and treatment (`adapters/deerflow/ci.py:33-97`). These are acceptance targets. End-to-end results are not verified.

## Three weak points

1. **Independent evidence inside one process.** A trusted relay can prove that it received a request. It cannot prove that the adapter correctly labeled the caller, reported every cached pass or exposed the real state. A coherent lie across the journal, callback and state can pass all internal consistency checks.
2. **The observer can change the result.** The model gate, serialization, backpressure and barrier can change timing and retry behavior. A second renderer can change tool-call spelling, token estimates and script position. The fixed frame limit also excludes some otherwise valid large requests.
3. **The smallest shared experiment may be too small.** A hookless binary may expose a launch option without an observable effect, or may require a private filesystem or model transport that defeats inspection. Refusing it preserves inference quality but would fail the second-host objective.

## The experiment that would break it

Run one differential fault-injection experiment with a pinned DeerFlow worker and a real offline CLI binary. Give both an output-and-reply task with a delayed upload and a measurable one-setting change. Require the same Candle executable and planner, randomize adapter aliases and deny any checkout or network access to the grader. Add the three bundled comparisons on the richer host. Put an independent recorder outside each adapter at the model service, actual agent-visible storage and, for DeerFlow, the compaction commit. Keep that oracle out of grading.

Replay a clean schedule, then vary one fault at a time. Duplicate an accepted turn, corrupt the last preview, remove an inner tool attempt, exchange two same-name child identities, undercount one caller, expose the second upload early, drop a summary callback, delay it past close, saturate both pipes during cancel and kill at each boundary from go through seal. Re-grade the copied archives after removing both adapters. Any accepted model call before admission, repeated effect, unbounded wait, leaked resource, forged zero, scored incomplete trial, clean-run parity failure or need for a host-name branch falsifies the corresponding guarantee.

The decisive variant commits a cached compaction and has the adapter return a consistent pre-compaction state, suppress the pass and callback, and recompute every count and digest. There is no summary ticket. Compare the claimed zero with the external commit recorder. If the two worlds produce identical Candle inputs, no offline verifier can distinguish them. A requirement to catch that lie would break this trust model and require a separately owned commit witness or refusal of that zero.
