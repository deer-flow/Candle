# Evidence and observers

[All guides](../../README.md) · [简体中文](../cn/evidence.md)

Ask for the fact the check needs. An evidence ID names a meaning and major version. A provider supplies that fact. The runner chooses a trusted provider before assembly and freezes the same choice for both arms.

## Select a source

| Evidence | Source and scope | What it establishes |
| --- | --- | --- |
| `artifacts.v1` | Native `user-data/` and `user-data.manifest.json`, lead or subagent | Final files. Use the delivery receipt to establish presentation |
| `run_events.v1` | Native `events.jsonl` and `runs.json`, lead | Recorded journal, terminal status, delivery and run usage |
| `conversation_state.v1` | Native `state.json`, lead, when collected | Stored thread state. A trial can lack usable state |
| `model_requests.v1` | Approved [request fixture](../../adapters/deerflow/observer.py) | Request facts after transformations at the physical model boundary |
| `context_compaction.v1` | Approved [event fixture](../../adapters/deerflow/compaction.py) | Host-reported compactions reconciled with journal and state |
| `tool_raw_results.v1` | Approved [tool fixture](../../adapters/deerflow/tool_results.py) at `TOOL_RAW`, lead | How each call that reached this position ended, before outer middleware works on the result |
| `tool_visible_results.v1` | The same fixture at `TOOL_VISIBLE`, lead | How each call ended after middleware, as the conversation receives it |

The [contract](../../core/evidence/contract.py) also names `context_budget.v1`. The shipped test adapter supplies no observer for it. No built-in check uses the tool-result evidence yet. Tool scenarios join invocation IDs and receipts to state.

## Know where a tool result was taken

This section describes DeerFlow. The contract states only what each evidence shows on any host.

DeerFlow records events during execution. Candle exports `events.jsonl` and `runs.json` after all turns. Without an `on_tool_end` callback, the journal can recover a result from a model request or the root graph output.

| Source | Position | What it cannot prove |
| --- | --- | --- |
| Journal, `on_tool_end` | Before middleware processes the result. `read_file` stamps its own result. `str_replace` handles a missing path and returns an unstamped error | Final status or retained content |
| Journal, model request | For `ls` without a path, an unknown tool, a write blocked by read-before-write or a `present_files` exception, the request carries a stamped JSON envelope | Whether the tool ran |
| Journal, root graph output | In this test, `ask_clarification` ends the turn without another model request. The stamped question is plain text | What a later model would see |
| `state.json` | The thread after the last run. Processed content and any stamp present | The raw return, or a message that a compaction removed |

The stamp is `additional_kwargs.deerflow_tool_meta.status`. For `ls` on a missing directory, both files say `status: success` and only the state stamp says `error`. A successful read can also start with `Error:`.

With default settings, the test's `grep` result exceeds 12,000 characters. The journal text matches the saved file. State holds a preview and `deerflow_tool_transforms` records `externalized`.

- Grade matches each journal result to state by message `id`. If either ID is missing, it uses `tool_call_id` only when it occurs once on each side.
- The state stamp takes precedence. If it is missing, Grade uses the journal stamp. Without either stamp, `status: error` counts as an error. Other outcomes are unknown.
- The `tool_result_seen` checks require a `success` or `partial_success` stamp in state.

`TOOL_RAW` misses calls blocked by outer middleware. `TOOL_VISIBLE` sees the result as it enters the conversation. The model request may wrap it in JSON. The `test_position_*` tests check the journal, state and observer records in one paired run.

### Read a tool-result record

Both observers record hashes and lengths in place of content. They omit arguments and exception text. They trust the tool and host to supply opaque IDs and labels. A secret that looks like a valid ID or label can still be recorded.

| Call | `tool_raw_results.v1` | `tool_visible_results.v1` |
| --- | --- | --- |
| The tool returned | `returned`, usually with `stamp: null` | `returned`, with any stamp and transforms present |
| The tool raised | `raised` with the exception class | `returned`, a message with `source: exception` |
| Invalid arguments or unknown tool, answered by the tool node | `returned` with `status: error`, although no tool ran | `returned` with an error stamp |
| `ask_clarification`, answered by inner middleware | `returned` with a `command` and `stamp: null`, although no tool ran | `returned` with the same message and a success stamp |
| Outer middleware refused the call | No record | `returned` with an error stamp |
| Interrupt or cancellation | `interrupted`, if the call got this far | `interrupted` |

- Within a run and caller, join by `response_id` and `tool_call_id` together. Different responses can reuse a call ID. Two calls with the same ID in one response leave a gap.
- `attempt` counts executions of that call at this placement from 1. Parallel attempts can finish out of order. `seq` follows recording order.
- `message_id` is null when the message had no ID yet. For a refused call, an exception, invalid arguments or an unknown tool, the conversation assigns it later.
- A null `stamp` means no stamp. It is not a success.
- `result` says whether a message, a command or a list was returned. `other` is a value the record cannot describe.
- `complete` means that the observer was mounted and noted no gap. No other source confirms the count. A call with no recorded end makes the evidence partial.

Verification checks the run, turn, caller and placement. Complete records also need a response ID, consecutive attempts and a matching call ID for a direct message. A command can carry messages for several calls. If someone replaces the records and recomputes both the manifest and seal, the rows alone cannot expose consistent changes to IDs, attempt assignments or content hashes.

For [compaction](compaction.md), the plan requests `tool_visible_results.v1` as optional evidence when a provider is approved. Its `requested_by` includes `context_compaction.v1`. The entry must be complete and its observer must report `max_mounts: 1`. Only the lead agent's calls and results can contribute hashes.

Within the run, match by message ID. If the visible message has no ID, its `tool_call_id` must identify one journal result after the issuing `response_id` and before the next use of that call ID. Use each message's own call ID even inside a command.

## Declare the requirement

The [retry check](../../tasks/system-stable-tool-result/task.yaml) requests both model requests and thread state. Task-level `requires` is reserved for environment capabilities.

```yaml
checks:
  - id: retry-observed
    kind: python
    fn: "probe:retry_observed"
    requires: [model_requests.v1, conversation_state.v1]
```

In an experiment, specify additional required or exploratory evidence separately.

```yaml
evidence:
  required: [run_events.v1]
  optional: [model_requests.v1]
```

[Resolution](../../core/evidence/resolve.py) merges and sorts requests by ID. Required wins over optional. Requested scopes are joined. A native provider takes precedence when it covers the need. An implementation providing several selected capabilities is loaded once. A required gap stops planning. Optional gaps retain a reason. Look for `no_provider`, `ambiguous_provider`, `version_incompatible`, `scope_not_covered`, `not_approved` or conflicting requests and providers.

## Run with the approved fixtures

From the Candle root after [setup](quick-start.md), use [the test adapter](../../adapters/deerflow/offline.py) for offline Plan and Run. The preview and execution have separate IDs. Ordinary Grade and Report work without installing observers.

```sh
EXPERIMENT=compaction-observation
NEW_DIR=$(mktemp -d)
candle plan --offline-observers "$EXPERIMENT" --out "$NEW_DIR/preview"
candle run --offline-observers "$EXPERIMENT" --out "$NEW_DIR/run"
candle grade "$NEW_DIR/run"
candle report "$NEW_DIR/run"
```

The ordinary entry point's approval list is empty. The adapter approves the test bindings only for its invocation, fixes protocol markers across arms and rejects live models. The fixtures exercise the real host lifecycle. Production observers belong in reviewed independent extension packages.

## Check placement and identity

- `MODEL_LOGICAL` surrounds one decision. `MODEL_PHYSICAL` sees individual attempts after request transformations. Retries can return to the physical boundary. Neither shows the serialized HTTP body, retries inside the SDK, provider acceptance or hidden intermediate middleware variables.
- [The collector](../../runtime/collector.py) records run, turn, caller, logical call, attempt and placement. The request fixture records ordered roles, content and tool hashes, lengths and approved marker counts. It omits message text. System digests keep content and block order while excluding generated message IDs.
- The default scope is lead. A caller recorded as `subagent:<name>` must be covered by the plan. Collection and offline replay reject a wrong caller or placement. A tool result has a `tool` identity and a placement. A host event has an `event` identity and observer `registration` in place of a model `call` and placement.
- The trial has `observations/manifest.json` and selected `<evidence-id>.jsonl` members. [Manifest verification](../../core/evidence/manifest.py) checks membership, provider, digests, sequence and trial identity. Missing, added, changed or linked members, or an observer set differing from the plan, invalidate this trial. Unaffected pairs can still be scored.

## Read a verified view

In a Python probe, use `ctx.state` for native state and the declared evidence reader for observed records. This helper returns complete lead attempts for further checks.

```python
def lead_attempts(ctx):
    view = ctx.evidence.get("model_requests.v1")
    records = view.require()
    if not view.complete:
        raise ValueError("incomplete model request evidence")
    return [row for row in records if row.call and row.call.caller == "lead"]
```

The [reader](../../core/evidence/reader.py) rejects access outside the check's declarations. `require()` tests availability. Check completeness separately before counting. A present empty sequence is meaningful only with adequate coverage.

| View | Meaning |
| --- | --- |
| `not_requested` or `state == "not_selected"` | The plan did not request or select it. Inspect the selection reason |
| `unobserved` with a selected provider | Missing evidence. An empty list cannot represent it |
| `available` with `complete == False` | Partial coverage. Some records may be readable. Required checks remain unscored |
| `available` and complete | Use the records. For host events inspect `expected` and `basis` to interpret a confirmed zero |
| Failed verification | No view is returned. Grade treats the trial as an evaluation error |

Missing and partial coverage surface as `unobserved` and `partial_evidence`. Report includes reasons when present. See [compaction](compaction.md) for independent confirmation of zero events.

## Test a probe without a worker

Start with a complete [reference/evidence.json](../../tasks/compaction-single/reference/evidence.json). Map `conversation_state.v1` to an object, `run_events.v1` to the example journal if needed, and each observed ID to an array of observation records in sequence from 1. Use 32 zeroes for `execution_id`, the real task ID, arm `fixture` and repetition 1. Without an explicit example journal the self-check models a clean delivery.

A case under `positive/` or `negative/` can supply its own `evidence.json` or a
nonempty `evidence.patch.json` in JSON Patch format. Choose one. Each patch
starts from the task's reference. For example, [this counterexample](../../tasks/compaction-single/negative/other-kept-count/evidence.patch.json)
changes only the recorded number of retained messages.

```json
[
  {"op": "replace", "path": "/context_compaction.v1/0/facts/kept_message_count", "value": 1}
]
```

The matching [expect.json](../../tasks/compaction-single/negative/other-kept-count/expect.json)
names `sources` as the only failed check. Validation applies the patch in
memory, reads the journal and observations from the result and checks that
exact set. Missing references, invalid operations and changed outcomes fail
validation. Keep a full example when a diff obscures the scenario. Both
forms are validation inputs only. Neither is staged or used to change
recorded trial evidence.

Keep observers read-only. Reuse the [extension placements](https://github.com/bytedance/deer-flow/blob/51d2fd814627161c9a26dc97cc9ebc6af4f3fdc1/backend/packages/extension-api/deerflow_extension_api/placement.py) and [contracts](https://github.com/bytedance/deer-flow/blob/51d2fd814627161c9a26dc97cc9ebc6af4f3fdc1/backend/packages/extension-api/deerflow_extension_api/contracts.py) when possible. Capture facts that another reader can check. Let offline probes decide scores. Keep provider selection under runner control and previews free of trial records and extra model calls.

---

[Compaction](compaction.md) · [Grading rules](grading.md) · [Regression matrix](regression.md)
