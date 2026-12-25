# Second attack: the repairs

You work in a frozen copy of the tree. Read `lab/SPEC.md` (section 13 first), `lab/briefs/COMMON.md`, `tests/chp/test_attacks.py` and `tests/chp/test_honest.py`.
The first attack is over and its cases are closed. New code closes them, and new code has new holes. Attack only what section 13 describes, from both sides:

1. **A lie that still scores.** A treatment arm whose host lies, whose control fails or differs, and whose pair is counted by `verify` for quality or for cost. Look at: chains of edits (`_became`), a summary that reads the main agent's messages
   (`_copied`), results of parallel calls in another order, `kept`, fields under `claims`, `unproven`, the per-actor split of usage and cache, the provider's `finish`, `cuts.settled`, script steps of turns that never came,
   the launch fingerprint (`dialects.effect`), stage publication and resume, `rehearse.py`.
2. **An honest host that is punished.** Ordinary behavior of a real agent that these rules turn into `eval_error` or `blocked`, or that they refuse. Say which real agent does it and where you know that from. Real archives: none are given; build cases with
   `tests/chp/exchange.py`, `tests/chp/trialkit.py` or a small host derived from `candle.hosts.reference`.

Rules of evidence: a finding needs a command that shows it on this tree and its output. Rank by harm. Say what you tried and could not break; that is half of the value. A limit that section 13 already names is not a finding.
Do not repair anything. Do not start real agents or contact any provider. Each command under a minute. Seatbelt cannot start in your sandbox.
Write only under `lab/round6/`: `second.md` (at most 150 lines) and scripts in `lab/round6/second/`.
