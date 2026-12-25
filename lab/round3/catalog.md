# Catalog and access, round 3

The planner exports each fixed skill once. Both previews require the exact installed names, activation digests and whole file trees. The assembly gate checks the same fingerprint during execution. The reference host's `extra-skill` fault installs a real extra directory. In DeerFlow, adding a skill or changing a helper stopped the turn before any request. Both clean arms sealed, replayed and passed the native checkpoint and activation probe.

## Checks for the assigned rows

| Row | Verdict | Test |
| --- | --- | --- |
| C-18 | covered | `test_access_reads_each_wire_offer` checks every actor, retries, explicit empty lists and unknown offers. |
| C-28 | covered | `test_assembly_diff_is_canonical_and_names_are_unique` and `test_fixed_catalog_in_preview_and_execution` check path order, unique names and the saved differences. |
| C-34 | covered | `test_catalog_compares_all_installed_bytes` and `test_fault[extra-skill]` reject wrong names, trees and missing receipts. |
| C-41 | covered | `test_upload_names_are_portable_across_turns` and `test_fixed_catalog_in_preview_and_execution` check names and archived bytes. |
| C-66 | covered | `test_final_identity_is_optional_and_matches_only_the_last_run` and `test_final_checkpoint_matches_last_run` check missing and stale identities. |
| C-102 | covered for DeerFlow | `test_deerflow_budget_partitions_use_the_named_counter` and `test_named_partitions_do_not_reconcile_with_usage` check the guard's split and separate usage. |
| C-117 | covered | `test_native_needs_sealed_observations` checks declared access, observed level and tampering. |
| C-135 | moved | `test_diagnosis_preserves_old_records_without_a_grade` keeps historical interpretation with the original reader. |
| C-136 | covered | `test_stripped_protocol_trials_never_become_legacy` rejects surviving protocol markers and missing plans. |
| R-23 | covered | `test_deerflow_installed_catalog` and `test_deerflow_fixed_plan` exercise the real installation, preview, wire and replay. |

`test_summary_counts_use_journal_boundaries` leaves gaps and cached passes uncounted. The real three-turn run measured three answered calls in one pass. `test_summary_calls_reconcile_only_within_their_turn` checks the comparison.

## Offline verification

Set `CHP_DEERFLOW_ROOT` to the prepared local checkout with its backend virtual environment. Run from the repository.

```sh
env -i HOME="$HOME" PATH="$PATH" LANG=en_US.UTF-8 UV_OFFLINE=1 CHP_DEERFLOW_ROOT="$CHP_DEERFLOW_ROOT" \
  .venv/bin/python -m pytest -q --tb=short tests/chp --ignore=tests/chp/test_codex_host.py -rs
494 passed, 11 skipped in 156.20s (0:02:36)
.venv/bin/python -m pytest -q -s tests/chp/test_ledger.py
269 needs, 220 covered, 41 moved, 4 dropped, 4 open, 41 without a check
............
12 passed in 2.88s
```

All 37 targeted cases failed with deliberate in-memory changes, including the five real backend cases. Ruff check and format checks passed on 30 files. A separate read of ten pre-CHP trial directories yielded 138 facts, all under `unplanned` diagnoses.

## Ledger and limits

I incorporated [relay](relay.md), [ops](ops.md) and [place](place.md). The runner now checks drift and release for C-17 and R-109. R-104 was open in the place report. Planner ownership now persists at the archive root, checked by `test_preview_timeout_or_interruption_has_a_durable_release`. C-54, C-134, R-102 and R-103 remain open.

Three earlier CHP captures were unavailable and eight macOS place checks cannot run inside another sandbox. I did not run the Codex host suite or contact a provider outside loopback. The host still has to inspect its installation honestly. A counter name cannot independently verify arbitrary tokenizers. Legacy diagnosis cannot authenticate a wholesale replacement or grade a trial.

The optional store identity proposal and accepted fields are in [contract-catalog.md](contract-catalog.md). No contract request remains pending.
