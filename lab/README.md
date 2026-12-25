# CHP/1, an experiment

One protocol between Candle and any agent. The agent's adapter is a separate process that answers a few calls and reports facts. The runner owns what decides a grade: the model endpoint, the files, the processes, the clock and the place.
An adapter's word counts for as much as something independent confirms, and the grade says how much that was.

| Read | For |
| --- | --- |
| [SPEC.md](SPEC.md) | the protocol; section 13 has the latest decisions |
| [findings.md](findings.md) | what the experiment taught, including what was wrong at first |
| [ledger.md](ledger.md) | all 269 needs of the present core and runtime, and how well each is proven |
| `round4/`, [round6/second.md](round6/second.md) | the two attacks |

Code: `src/candle/chp/` (the core, no branch on an agent's name) and `src/candle/hosts/{deerflow,codex,reference}` (adapters). The present pipeline is untouched but for one line in `core/materials/harness.py` that counts the two new folders as runner code.

```sh
P=.venv/bin/python; H="$P -m candle.hosts.codex --binary $(which codex)"   # or: candle.hosts.deerflow --root <prepared deer-flow>
$P -m candle.chp plan any-tool-output-limit --host "$H" --out /tmp/one
$P -m candle.chp run /tmp/one --host "$H"
for step in grade report verify; do $P -m candle.chp $step /tmp/one; done
$P lab/parity.py <archives of the present pipeline> <archives made here>    # same grades?
```

Run tests on a still copy of the tree. The runner's own code is part of every plan, so an edit during a run is refused as drift.

In the records under `lab/`, `<scratch>`, `<deer-flow>` and `<home>` stand for local folders: working copies of this tree and the captures, a DeerFlow checkout, and the home folder.
