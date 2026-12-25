Read `lab/briefs/COMMON.md` first.

You are the requirements auditor for `src/candle/core/` (all of it, including `evidence/`, `interventions/`, `materials/`) and `src/candle/cli/`.
Write `lab/round1/needs-core.md`: a complete ledger of what this code needs from a host, directly or by assumption.
One table row per need: id (`C-01`…), the need in host-neutral words, where it is coupled now (`path:line`), what kind of coupling (vocabulary / data shape / import / filesystem layout / process / timing guarantee / semantics), what breaks if a host cannot supply it, and what evidence shows that the need is met.
Look hard for implicit assumptions: ordering, identity (which ids are unique within what), when a record is final, what missing means, who computes a hash and over what, redaction, clock, one lead agent, message-list conversations, tool names in checks, virtual paths, usage accounting by caller, error taxonomy in triage, settings paths, unique lever, fingerprint semantics, old archives.
After the table: the ten needs hardest to express without DeerFlow vocabulary, and why. Then every need you believe is really a DeerFlow accident and not a need.
