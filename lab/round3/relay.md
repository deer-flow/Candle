# Relay, round 3

The runner binds one provider and grants the host one trial key. The relay checks admission on each
attempt and serializes the token stop across actors and turns. Missing total under a cap stops the
next forward as "usage unknown". Only complete JSON or SSE answers enter bodies and served.
Chat joins deltas and tool arguments. Responses uses the completed response. The shared reader
preserves missing usage as None, retains detail fields and never calls the script estimator.

## Ledger evidence in tests/chp/test_relay.py

| Row | Verdict and check |
| --- | --- |
| C-10 | Covered at the relay by test_live_plan_and_run_leave_only_trial_access_in_the_host and test_unapproved_routes_and_dialects_never_forward. |
| C-11 | Covered by test_live_receipt_replays_provider_counts_and_identity. The requested model is the one sent upstream. The host selector remains in the request. |
| C-13 | Covered by test_only_named_credentials_are_read_and_missing_is_refused and test_aliases_never_enter_settings_or_overrides. |
| C-14 | Covered by test_redaction_inventory_covers_quoted_binary_url_and_member_paths, test_short_and_unsafe_values_fail_at_launch and test_ambiguous_credential_owners_are_refused. |
| C-102 | Partial. test_live_receipt_replays_provider_counts_and_identity and test_evidence.py's test_named_partitions_do_not_reconcile_with_usage keep estimates and usage distinct. No independent replay of a host's tokenizer. |
| C-126 | Covered with ops by test_run.py's test_run_live_loopback_labels_usage_and_hides_provider. It checks source, frozen place, labels, separate totals and absence of private bytes. |
| C-138 | Covered for the permitted settings by test_aliases_never_enter_settings_or_overrides. Indirect settings are refused before preview or launch. |
| R-07 | Covered by test_live_plan_and_run_leave_only_trial_access_in_the_host, test_redaction_inventory_covers_quoted_binary_url_and_member_paths and test_no_private_echo_even_in_http_success. |
| R-12 | Covered for relay calls by test_launch_requires_fresh_consent_and_the_pinned_address. The process place cannot exclude clients ignoring its proxy. |
| R-17 | Covered by refusal in test_aliases_never_enter_settings_or_overrides. No arm can select a secret-backed setting. |

## Verification

Run from the repository in zsh with a cleared environment.

```sh
env -i PATH=/usr/bin:/bin .venv/bin/python -m pytest -q tests/chp/test_{relay,endpoint,seal,archive,measure}.py \
  tests/chp/test_plan.py::test_live_plan_pins_private_route_without_scripting \
  tests/chp/test_run.py::test_live_consent_required_each_time_and_private_url_is_bound \
  tests/chp/test_run.py::test_run_live_loopback_labels_usage_and_hides_provider \
  tests/chp/test_evidence.py::test_named_partitions_do_not_reconcile_with_usage
123 passed in 19.68s
```

All 66 new cases failed under deliberate in-memory mutations. The clean run above includes
the separate host process, both arms, the CLI, archive replay, grading, reporting and verification.
The CLI run recorded four calls and 92 provider tokens. Ruff check and format --check passed.

## Limits

Only invented credentials and loopback HTTP providers were used. No external service or real TLS
session was tested. The relay cannot prove network isolation. That needs an enforcing place.
Redaction handles literal, JSON and URL credential spellings. It cannot recognize arbitrary encodings.
See contract-relay.md for the launch and archive interfaces.

## Changes by the lead after review

- An answer that names the provider's address is no longer refused. A model may well write a public address. Key and account values are still refused, account values only from 12 characters on and not plain words.
- Under a token cap, an answer that broke off or timed out after the request was sent makes usage unknown, so nothing more is forwarded. Before, the next request went out.
