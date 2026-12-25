"""Validate the review and produce the two Markdown appendices from local evidence."""

import ast
import json
import re
from collections import Counter, defaultdict

from probe import HERE, OUT, ROOT, ROWS, cases

reviews = {}
for line in (HERE / "review.txt").read_text().splitlines():
    key, level, reason = line.split(" ", 2)
    assert key not in reviews and level in ("D", "P", "Z")
    reviews[key] = (level, reason)
assert set(reviews) == {k for k, r in ROWS.items() if r["check"] != "none"}
tags = {"D": "Direct", "P": "Partial", "Z": "No proof", "N": "None"}
locations = {}
for node in {r["check"] for r in ROWS.values()} - {"none"}:
    path, fn = node.split("::")
    text = (ROOT / path).read_text()
    (test,) = [t for t in ast.parse(text).body if isinstance(t, ast.FunctionDef) and t.name == fn]
    first = min([test.lineno] + [dec.lineno for dec in test.decorator_list])
    locations[node] = f"{path}:{first}–{test.end_lineno}"
origins = {x.group(1): i for i, line in enumerate((ROOT / "lab/ledger.json").read_text().splitlines(), 1) if (x := re.search('"id": "([CR]-[0-9]+)"', line))}
assert len(ROWS) == len(origins) == 269
edits = list(cases())
assert {x["key"] for x in edits} == {p.stem for p in OUT.glob("*.json")}
assert len(edits) == len({x["key"] for x in edits})
byrow = defaultdict(list)
records = []
for e in edits:
    k = e["key"]
    saved = json.loads((OUT / (k + ".json")).read_text())
    assert all(saved[t] == e[t] for t in e)
    assert e["old"] != e["new"] and saved["clean"]["status"] == 0
    assert saved["mutant"]["status"] in (0, 1)
    for run in ("clean", "mutant"):
        s = saved[run]
        assert s["output"].rstrip().endswith(s["summary"])
        assert (s["status"] == 1) == ("failed" in s["summary"])

    def count(run):
        return sum(int(n) for n in re.findall(r"(\d+) (?:passed|failed)", saved[run]["summary"]))

    assert count("clean") == count("mutant") > 0
    records.append(saved)
    for row in e["ids"]:
        byrow[row].append(saved)
witnesses = {s.split()[0]: s for s in (HERE / "witness.txt").read_text().splitlines()}
assert all(any(e["key"] == k and not e["mutant"]["status"] for e in records) for k in witnesses)
summary = Counter()
levels = Counter()
counts = Counter()
audit = [
    "# Every ledger mapping",
    "",
    "The row links to the need in lab/ledger.json. Each test link points to the nominated function and its parameter list. The full node ID is in the ledger. The result column links to raw pytest output. Direct and Partial are judgments about the test body, even where execution was conditional. A case marked missed passed after the edit. A case marked caught failed after the edit. Read only means no paired mutation run for that row. See [the report](../ledger.md) for scope and skipped cases.",  # noqa: E501
    "",
]
for key, row in ROWS.items():
    if key.endswith("-01"):
        audit.extend(
            [
                "## " + ("Core" if key[0] == "C" else "Runtime"),
                "",
                "| Need | Ledger | Assessment | Named test | What its assertions establish or leave out | Mutation evidence |",
                "|---|---|---|---|---|---|",
            ]
        )
    level, reason = reviews.get(key, ("N", "No executable check is named."))
    levels[level] += 1
    counts[(row["verdict"], level)] += 1
    node = row["check"]
    loc = locations.get(node)
    cite = "—" if not loc else f"[{loc}](../../../{node.split('::')[0]}#L{loc.split(':')[1].split('–')[0]})"
    tests = byrow.get(key, [])
    states = {e["mutant"]["status"] for e in tests}
    if states:
        summary["mixed" if len(states) > 1 else "caught only" if 1 in states else "missed only"] += 1
    if level == "D":
        assert 0 not in states
    links = ", ".join("[{} {}](results/{}.json)".format(e["key"], "caught" if e["mutant"]["status"] else "missed", e["key"]) for e in tests)
    if not tests:
        links = "—" if level == "N" else "Read only"
    if key in ("R-23", "C-102", "R-127", "R-128", "R-129"):
        links = "[Skipped](conditional.txt)"
    if key in ("R-105", "R-106", "R-107"):
        links = "Seatbelt unverified"
    assert "|" not in reason
    audit.append(f"| [{key}](../../ledger.json#L{origins[key]}) | {row['verdict']} | {tags[level]} | {cite} | {reason} | {links} |")
    if key == "C-139":
        audit.append("")
(HERE / "audit.md").write_text("\n".join(audit) + "\n")
commands = [
    "# Mutation runs",
    "",
    "From the frozen root, use the environment in [the report](../ledger.md). Run one case with `$PY lab/round4/ledger/probe.py ID`. Replacing ID with the key in the command column reproduces that exact edit. The links contain the node ID, literal old and new code, exit statuses and pytest output. A baseline can be shared between edits to the same node within one batch. Every mutant starts from restored source and a new Python process. Durations will vary.",  # noqa: E501
    "",
]
for status, title in [(0, "Missed by the named check"), (1, "Caught by the named check")]:
    commands.extend(
        [
            "## " + title,
            "",
            "| Command and log | Row IDs | Single change | Clean output | Mutant output |",
            "|---|---|---|---|---|",
        ]
    )
    for e in records:
        if e["mutant"]["status"] != status:
            continue
        k = e["key"]
        loc = f"{e['src']}:{e['line']}"
        desc = f"[{loc}](../../../{e['src']}#L{e['line']}) {e['change']}"
        if k in witnesses:
            desc += " [Control](witness.txt)"
        commands.append(f"| [`$PY lab/round4/ledger/probe.py {k}`](results/{k}.json) | {', '.join(e['ids'])} | {desc} | {e['clean']['summary']} | {e['mutant']['summary']} |")
    commands.append("")
(HERE / "mutations.md").write_text("\n".join(commands))
print(len(ROWS), "rows,", len(locations), "named nodes,", len(reviews), "named mappings")
for verdict in ("covered", "moved", "dropped", "open"):
    print(verdict, *(f"{tags[k]}={counts[verdict, k]}" for k in tags))
for k in ("Z", "N"):
    print(tags[k], " ".join(x for x in ROWS if reviews.get(x, ("N",))[0] == k))
print(
    len(records),
    "comparisons,",
    len({(e["src"], e["old"], e["new"]) for e in edits}),
    "unique edits,",
    len({e["node"] for e in edits}),
    "mutated nodes,",
    len(byrow),
    "distinct rows",
)
print(
    "Caught",
    sum(e["mutant"]["status"] for e in records),
    "missed",
    sum(1 - e["mutant"]["status"] for e in records),
    "witnesses",
    len(witnesses),
)
print(dict(summary))
print(
    "Covered rows with a missed edit",
    sum(ROWS[key]["verdict"] == "covered" and any(not e["mutant"]["status"] for e in tests) for key, tests in byrow.items()),
)
