# Round 4: attack the protocol (three workers, one angle each)

Read `lab/briefs/COMMON.md`, `lab/SPEC.md`, `lab/round1/skeptic.md` section 3, then the code in `src/candle/chp/` and `src/candle/hosts/`. You did not write any of it. Your job is to show where it is wrong.
Change no file outside `lab/round4/<name>/`. No git. At most two real agents at once. Finish each script in about a minute.

* **liar**: write hosts that lie in ways the reference host's fault list does not have, and get a wrong verdict scored as `behavior`. Each success is a finding. Try collusion between two taps, a truthful wire with a false
  assembly, a rewrite that declares too much, usage that is right in total and wrong by actor, a file changed between `run.end` and `finish`, a translate that differs only in `src`.
  Also attack what round 3 added: the relay (`relay.py`), the place (`place.py`; under Codex's own sandbox `seatbelt` cannot start, so read it and reason, and say so), resume and stage seals (`run.py`, `grade.py`, `report.py`), and the
  skill catalog. Known and accepted: a digest chain without a trusted expected identity cannot show that a whole archive was replaced.
* **coupling**: search the core for anything that holds only for DeerFlow or only for Codex: names, defaults, thresholds, shapes, order. Then write on paper the adapter of a third agent of your choice from its public
  documentation, and list each protocol element that does not fit it. Name the documentation you used.
* **ledger**: take `lab/ledger.json`. For each row open the named check and decide if it would fail when the need is broken. Prove it for at least 40 rows by breaking the code in a private copy of the tree. List the rows whose check proves nothing.

Report to `lab/round4/<name>.md`: findings by severity, each with the command that shows it and its output. Say what you tried that did not work. No finding is a fair result.

The tree is frozen for you at the path in your prompt. Work there, never in the live worktree.
