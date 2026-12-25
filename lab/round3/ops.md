# Operations, round 3

Run with the repository virtual environment, cleared environment and loopback only.

    .venv/bin/python -m pytest -q tests/chp/test_{run,grade,report,progress,archive,session,verdict,relay}.py tests/chp/test_conformance.py::test_conformance_command tests/chp/test_reference.py --tb=short
    199 passed in 49.11s

The suite includes real process groups, SIGINT twice, SIGKILL, recovery, a fake clock, and a loopback provider with invented credentials.
The place checker now works in the sandbox. The passing run used the production release check.
I injected faults in memory to check that the new tests fail. See contract-ops.md for commands and file layout.

| Row | Verdict and test |
| --- | --- |
| C-52 | Covered by test_progress_is_durable_and_never_grades. Each line is synced. Malformed progress cannot change a grade. |
| C-122 | Covered by test_cache_position_coverage_and_ratio_of_sums. Only cost pairs enter. Unknown order has its own bucket. |
| C-124 | Covered by test_probe_projection_publishes_only_selected_numeric_leaves. The report includes failed check IDs, field counts and approved leaves. |
| C-125 | Covered by test_operations_include_unscored_attempts_and_separate_sources and test_seal_failure_leaves_started_and_unstarted_apart. |
| C-126 | Covered by test_run_live_loopback_labels_usage_and_hides_provider and test_operations_include_unscored_attempts_and_separate_sources. |
| C-131 | Covered by test_regrade_preserves_prior_bytes_and_links_trial_seals. |
| C-132 | Covered by test_verify_invocation_and_regrade_chain and test_verify_rejects_substitutions. |
| C-134 | Open. The verifier requires the installed rules. CHP does not select historical comparison policies or pre-CHP source identities. |
| R-39 | Covered at slot granularity by test_sigint_group_preserves_trial_and_second_kills. It checks active and ended states independently. |
| R-42 | Covered by test_deadline_race_uses_read_order. Equal timestamps in both orders and a late read. |
| R-56 | Covered by test_sigkill_and_resume_never_repeat_a_started_slot and test_recover_sealed_before_recorded_and_torn_tail. |
| R-58 | Covered by test_sigint_group_preserves_trial_and_second_kills. One signal drains finish and release. Two kill before grace expires. |
| R-65 | Covered by test_sigkill_and_resume_never_repeat_a_started_slot and test_seal_failure_leaves_started_and_unstarted_apart. |
| R-130 | Covered by test_verify_five_pairs_and_expected_execution. Ten sealed fixture trials in a single invocation, with expected identity checks. |

Also test_weaker_place_and_uncertain_release_halt and test_regrade_cannot_score_unverified_place cover drift and cleanup.
test_diagnostic_report_before_resume_cannot_certify_missing_slots checks earlier snapshots.
A started slot without a seal remains missing after resume. Verification fails on such a gap.
Digests need a trusted expected identity to detect wholesale replacement. Verification does not execute probes.
No external provider, historical migration or power-loss durability was tested. The five-pair fixture does not certify a particular agent.

CLI smoke with a fresh temporary DIR and the reference host, all commands exited 0.

    python -m candle.chp run any-tool-output-limit --host ".venv/bin/python -m candle.hosts.reference" --out DIR
    python -m candle.chp progress DIR
    python -m candle.chp grade DIR
    Graded 4 trials, 4 scored
    python -m candle.chp report DIR --json
    python -m candle.chp verify DIR

Four planned, started and recorded. Control passed 2/2, treatment 1/2. Eight answered attempts, 4932 estimated tokens.
Verification returned 2 quality pairs, 2 cost pairs, 0 exclusions and 0 incomplete usage pairs.
