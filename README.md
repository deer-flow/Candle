> **Candle is still experimental. Stability is not guaranteed.**

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo.svg" width="36" height="36" align="absmiddle" style="vertical-align: -6px" alt="">
  </picture>
  Candle
</h1>

Candle runs the same tasks on two versions of an agent and saves the evidence for offline regrading. It works with a separate [DeerFlow](https://github.com/bytedance/deer-flow) checkout.

[简体中文](src/candle/docs/cn/quick-start.md) · [Guide index](src/candle/README.md) · [Experiment catalog](src/candle/docs/en/experiments.md) · [Source and attribution](ORIGIN.md)

## Install Candle

Use Python 3.12 and uv from this repository. The base environment validates task fixtures, grades trusted runs and builds reports without DeerFlow or model credentials.

```sh
uv sync --locked --python 3.12
source .venv/bin/activate
candle validate-tasks
```

For an ordinary output directory, run `candle grade /path/to/output` and `candle report /path/to/output`. For versioned runs, follow [the archive guide](src/candle/docs/en/archive.md) to select a specific grade. Keep an untouched copy of the original evidence. A task can execute Python probes, so use only trusted material.

## Run the three examples

Use a separate trusted checkout with a synced backend environment. The historical baseline is [DeerFlow at 51d2fd81](https://github.com/bytedance/deer-flow/commit/51d2fd814627161c9a26dc97cc9ebc6af4f3fdc1). Start with a clean checkout and place the private archive outside both repositories. Candle launches the backend interpreter directly. It never installs itself into the host.

```sh
export CANDLE_DEERFLOW_ROOT=/absolute/path/to/deer-flow
(cd "$CANDLE_DEERFLOW_ROOT/backend" && uv sync --locked --group dev --python 3.12)
candle validate-tasks --deerflow-root "$CANDLE_DEERFLOW_ROOT"
```

```sh
WORK=$(mktemp -d)
ARCHIVE="$WORK/archive"
candle pipeline smoke --batch smoke --archive "$ARCHIVE"
candle pipeline compaction-observation --offline-observers --batch smoke --archive "$ARCHIVE"
candle pipeline system-prompt-stability --offline-observers --batch smoke --archive "$ARCHIVE"
```

| Example | Valid pairs | Control passed | Treatment passed | What to check |
| --- | ---: | ---: | ---: | --- |
| CSV delivery | 1 | 1/1 | 1/1 | File, parse and numeric checks |
| Compaction | 2 | 2/2 | 2/2 | One turn-3 event, template marker 0 → 1, confirmed zero in the negative case |
| System prompt | 2 | 0/2 | 2/2 | Reverse patch on control only. Both failures must be `system-stable` |

These checks use real local Gateway workers with scripted responses. They measure reproducible behavior under that script. They give no estimate of live model quality or price. Use [the verification command](src/candle/docs/en/ci.md) for machine-checked outcomes and [the task guide](src/candle/docs/en/tasks.md) for a standalone experiment directory.

## Development

```sh
uv run --locked pytest -q
uv run --locked python scripts/test_deerflow.py -q
uv build --wheel
```

The second test command uses `CANDLE_DEERFLOW_ROOT` and includes the full integration suite. [Release checks](src/candle/docs/en/acceptance.md) cover isolated wheel installs and optional Docker tests. [The migration notes](ORIGIN.md) identify the original PR, imported files and license notices.
