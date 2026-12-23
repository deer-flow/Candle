# Source and attribution

Candle began with Nan Gao's Agent Tasks implementation in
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
