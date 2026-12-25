# Catalog and access contract

## Installation

A fixed entry in `Experiment.skills` has a name and revision. The planner exports it once, reads the full tree and stages it under `materials/catalog/<name>`. A skill intervention adds the changing skill separately. Names cannot collide under case folding.

`Job.material` uses `skill:<name>` and `source` keys. The planner and runner give the host private copies under `material/skills/<name>` and `material/source`. They recheck every granted tree after exit. `Plan.changed.trees` describes the intervention alone.

Keep `Assembly.skills` for the activation text digests. Use `Assembly.policies["skill_trees"]` for the installed name to `digest({relative_path: raw_sha256})` map, as agreed in [decisions](contract-decisions.md). This policy participates in the assembly fingerprint. Even an empty catalog needs an explicit empty skills map. The runner can check the host's receipts. Only the adapter can inspect its private installation.

`Plan.changed["assembly"][task]` lists differences from control to treatment sorted by path. Each item has a `path` of string segments and a `kind` of `added`, `removed` or `changed`. Tools and layers are keyed by unique nonempty names. `layer_order` preserves order, and `native` stays outside the comparison.

## Observations

- I proposed optional store identities on the last run and final snapshot. The accepted fields are `RunEndBody.state_id` and `ThreadBody.state_id`. DeerFlow reads the checkpoint at terminal status and reads the store again at finish. Only matching identities for the last run agree. Missing identity is unknown.
- `context.pass.calls` counts answered summary calls since the previous result or run start. The adapter omits it on gaps, cached passes or absent evidence. A pass counter alone cannot establish calls.
- `Manifest.tap("model.request").params["counter"]` names the budgeting counter behind `RequestBody.tokens`. A probe can read it through `View.token_counter()`. The partitions have no usage comparison or additive guarantee.
- `access.tools` checks all wire offers against `Experiment.tools`, including retries and auxiliary actors. An explicit empty list is known. A missing or unreadable list gives unknown unless another offer proves a violation. A required unknown blocks scoring.
- `View.native(relative_path)` needs a declared `native` need. Omitted level becomes observed, the only permitted level. Optional fields narrow access to named files. `Check.params.publish` lists dotted field paths for the report's numeric, boolean or null leaves.

## Runner and legacy

Planning records preview ownership in the archive root for reclaim and compares the attested places in both directions. Live plans pin `"sha256:" + dialects.digest(url)` in both public copies and have no script. See [operations](contract-ops.md) and [relay](contract-relay.md).

`legacy.read(trial_directory, trusted_translate)` hands the caller's translator private copies of historical files. It returns `Diagnosis` with source-linked facts, raw records and `provenance="unplanned"`. There is no plan, wire reconstruction or grading interface. The prior reader owns historical verification.
