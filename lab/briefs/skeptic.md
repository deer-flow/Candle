Read `lab/briefs/COMMON.md` first.

You are the skeptic. Argue as strongly as the code allows that one protocol cannot cover all of Candle's needs across unrelated hosts, then say what survives.
Write `lab/round1/skeptic.md`:
1. The strongest impossibility arguments, each tied to a concrete need in the code (`path:line`) and a concrete host that cannot meet it (a compiled CLI agent such as Codex or Claude Code; a hosted agent behind HTTP). Separate "cannot be observed", "can be observed but not trusted", "can be expressed only as an opaque blob" and "merely unpleasant".
2. The cheats a protocol author would use to declare victory (opaque extension bags, "unsupported" for everything hard, moving host knowledge into probes, adapters that fabricate facts, a lowest common denominator that loses the A/B claim). For each, a test that exposes the cheat.
3. A precise, falsifiable definition of "covers all of Candle's needs" that you would accept, as a numbered list of executable acceptance tests. Make them hard but fair.
4. The smallest set of concessions without which the claim is false.
