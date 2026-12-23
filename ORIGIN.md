# Source and attribution

Candle is based on the evaluation framework Nan Gao developed in
[bytedance/deer-flow#9548](https://github.com/bytedance/deer-flow/pull/9548).
The import uses [ggnnggez/deer-flow at ed79f7f2111d52536a2258cd236a60516ddf66a8](https://github.com/ggnnggez/deer-flow/tree/ed79f7f2111d52536a2258cd236a60516ddf66a8/backend/scripts/benchmark/agent_tasks).
The original commits and review history remain available there.

The first snapshot preserves the contents of these MIT-licensed files.

| Original source | Imported destination |
| --- | --- |
| `backend/scripts/benchmark/agent_tasks/` | `src/candle/` |
| `backend/tests/test_bench_agent_tasks*.py` | `tests/` |
| `backend/tests/fixtures/agent_tasks/` | `tests/fixtures/agent_tasks/` |
| `backend/tests/support/agent_tasks_*.py` and `symlinks.py` | `tests/support/` |

The original [license](https://github.com/ggnnggez/deer-flow/blob/ed79f7f2111d52536a2258cd236a60516ddf66a8/LICENSE)
and the Candle license share the MIT terms. Both copyright notices are retained in
[LICENSE](LICENSE). The compaction example identifies its LangChain control
prompt, version and original license in the experiment definition.

## Migration scope

The snapshot contains 249 package files and 21 dedicated tests, fixtures and
helpers from the 277-file PR. It also includes the shared symlink helper used
by the tests. Seven changes belong to the original host and stay there.

- The backend Python project and lockfile are superseded by Candle's own dependencies.
- The backend benchmark workflow, its policy tests and guidance registry were specific to the monorepo.
- The host contribution guide and entry page remain host documentation.

In the migrated tree, the observers and the example acceptance policy live in
`src/candle/adapters/deerflow/`. The original CSV probe deliberately keeps its
byte-for-byte import paths so older staged graders and their digests can be checked.
Compatibility modules under `src/scripts/benchmark/agent_tasks/` resolve those
addresses. New definitions use the `candle` package.

The first tested host is
[bytedance/deer-flow at 51d2fd81](https://github.com/bytedance/deer-flow/commit/51d2fd814627161c9a26dc97cc9ebc6af4f3fdc1).
The report's `experiment.git_head` and `git_diff_sha256` describe this host.
`experiment.runner` identifies Candle by version and code digest, with its own
Git fields when running a source checkout. A wheel can run without any Candle
checkout. Older evidence without these fields remains readable. Create fresh
plans after changing runners.
