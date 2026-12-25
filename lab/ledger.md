# CHP/1 needs ledger

The [inventory](ledger.json) preserves 139 core needs and 130 runtime needs. A check names a pytest function, a parameter case or a list of these. A function includes all its cases.

| Verdict | Direct | Partial | None | Total |
| --- | ---: | ---: | ---: | ---: |
| covered | 101 | 120 | 0 | 221 |
| moved | 1 | 5 | 36 | 42 |
| dropped | 0 | 0 | 4 | 4 |
| open | 0 | 0 | 2 | 2 |
| Total | 102 | 125 | 42 | 269 |

**Direct** means the assertions distinguish the principal failure and a cited test caught a corresponding source edit. **Partial** means some evidence exists and the note identifies what the checks leave out. **None** means the central property has no proof. Of these, 39 rows have no check. C-54, C-88 and C-134 cite related tests that establish only a refusal, a replacement convention or a diagnostic capability.

Moved needs belong to the named adapter, launcher or original reader. Dropped rows retire implementation conventions. Open rows identify missing guarantees and name the nearest interface.

Run `.venv/bin/python -m pytest -q -s tests/chp/test_ledger.py` to validate the inventory, collect the cited nodes, check [edit results](round5/ledger/results.tsv) and count each proof level. Run the cited tests themselves to exercise the assertions. The [round 5 report](round5/ledger.md) distinguishes the executed edits from the inherited assessments and documents conditional runs.

The three captured comparison tests in `test_library.py` run offline when `CHP_SMOKE_ARCHIVE`, `CHP_COMPACTION_OBSERVATION_ARCHIVE` and `CHP_SYSTEM_PROMPT_STABILITY_ARCHIVE` point to their respective trusted CHP archive directories. Each test skips if its archive was not supplied. The tests regrade sealed trials and check the resulting quality and cost pairs.

## Round 3

[Catalog and access](round3/catalog.md), [relay](round3/relay.md), [operations](round3/ops.md) and [place](round3/place.md) describe the checks and their limits. The ledger includes the subsequent planner fix for R-104 and the runner checks for C-17 and R-109. The native counter check for C-102 covers DeerFlow. Historical interpretation stays with the original reader.

The real catalog and counter tests use `CHP_DEERFLOW_ROOT` with a prepared backend. Enforcing place checks need macOS with permission to start a sandbox. Process mode makes no equivalent isolation claim. The relay checks use invented credentials and loopback.

## Open rows

| ID | Need | Gap |
| --- | --- | --- |
| C-54 | For containers, bind physical resources and limits to the selected environment and attempt. | The container place is refused. There is no driver or engine to verify per-attempt mounts, identity and limits. |
| R-102 | Resolve an isolated execution engine and immutable runtime dependencies again on replay before running any probe. | The place of every session is compared with the planned one before the host starts, and the host build is compared at each hello. That covers the macOS sandbox. Container engines and images have no driver, so nothing pins them. |

## Ten hardest calls

| ID | Verdict | Why the distinction matters |
| --- | --- | --- |
| C-08 | covered | A fresh home prevents accidental reuse of ordinary state. Redirected remote stores still depend on adapter policy. |
| C-19 | moved | The runner checks manifest equality, but only the adapter knows what dirty code and which dependencies can affect a build. |
| C-31 | covered | Exact replay identifies the changed bytes. It cannot tell whether a reviewer intended those files or whether the changed lines ran. |
| C-65 | covered | A refreshed seal can authenticate a coherent lie. Independent wire history sometimes exposes that lie even when counters match. |
| C-88 | dropped | Removing provider choice is justified only because a manifest cannot advertise competing implementations of one tap. Trust in that implementation remains a separate question. |
| C-100 | dropped | A generated identifier on the actual wire can invalidate a cache. Ignoring it would hide a real prompt change. The legacy digest can therefore differ. |
| C-112 | covered | A zero needs corroboration from the final state, completed runs and uninterrupted history. Even then an internal no-op invisible at every tap cannot be ruled out. |
| C-133 | moved | The adapter can preserve old request observations as notes. It cannot reconstruct missing wire bytes or grant the old capture independent status. |
| R-44 | dropped | The sequential protocol removes a busy admission race at the boundary. A gateway with delayed acceptance must settle that race inside its adapter. |
| R-109 | covered | Unknown cleanup halts the schedule. A plain process can lose its marks, so the release receipt must be read with the recorded place. |
