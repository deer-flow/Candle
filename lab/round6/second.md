# Second attack: the repairs

A Codex worker attacked section 13 of the spec. Its provider's safety filter ended the task before it wrote a report. Its scripts and output remained; I read them, reran every case, repaired what was real and tried the two parts it had only read (resume and stage publication).
So this is not the independent verdict that the first round had: the second half was done by the author of the repairs.

Its cases are now `tests/chp/test_second.py` (hosts in `tests/chp/liar/second.py`, archives without a socket in `tests/chp/wirekit.py`). In each pair the control is honest.

## Lies that scored, now refused

| Case | The lie | What refuses it |
| --- | --- | --- |
| `empty` | 1000 tokens, no request | `usage.*` conflict |
| `cache` | 15 cached tokens the provider did not report | `usage.cache_read` conflict |
| `actors` | tokens moved from one system actor to another | `usage.input`, `usage.output` conflict |
| `partial` | a wrong amount beside a missing one | `usage.input` conflict |
| `edit` | the edit of a later result with the same call id excuses an earlier one | `tools.visible` conflict |
| `copy` | a summarizer reads a result that came later | `tools.results` conflict |
| `order` | removed in an order that is neither that of the calls nor that of the results | `rewrites.sources` conflict |
| `first` | "removed" before the first main request, and still sent | `rewrites.retained` conflict |
| `args` | another call argument than the one sent | not proven, the check cannot read it |
| `schema` | a false schema for a tool that was never offered | not proven |
| `kept` | a count the budget contradicts | not proven |
| `length`, `aux` | the provider cut the answer short, the host is silent | not proven |

`ids` was neither: another call id made a launch setting look effective. It no longer does.

## Honest hosts that were refused, now scored

| Case | What the host does |
| --- | --- |
| `repeat` | the user says "continue" twice, compaction removes the first |
| `blocks` | DeerFlow stores a result as parts, its records digest the list |
| `mcp` | DeerFlow replaces an empty result by a note in the request view |

`claims` (every field on the host's word, yet `reconciled`) is a plan that contradicts itself. It is now refused when planning, with the reason.

## Held

`noedit`, `nocopy`, `between`, `late` (a write after the last turn), `steps` (a turn that never came), `duplicate`, `retry` (cost unknown), `parts`.

`tamper.py`, on copies of one finished archive: a trial deleted, deleted together with its journal lines, two trials swapped, a wire record changed, a file added, the public or the inner grades changed, the grades of another archive, the report changed.
`verify` refuses each, and `run --resume` never repeats a trial that had started. Not detected by design: a whole archive replaced by another valid one. For that `verify` needs the execution id from outside.
