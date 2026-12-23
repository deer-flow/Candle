# Run Candle locally

[All guides](../../README.md) · [简体中文](../cn/quick-start.md)

## Check the five tasks offline

Run at the Candle checkout root with Python 3.12 and uv. Keep this shell for the examples.

```sh
uv sync --locked --python 3.12
source .venv/bin/activate
candle validate-tasks
```

With no host configured, this validates task inputs, references and negative fixtures. It prints five `ok` lines and lists the deferred host checks. Grade and Report also work in this environment. Use trusted inputs because tasks can execute Python code.

## Connect a separate DeerFlow checkout

Use an existing prepared checkout or create a new one outside Candle. This version has the source files expected by the historical reverse patch.

```sh
HOST=$(mktemp -d)/deer-flow
git clone https://github.com/bytedance/deer-flow.git "$HOST"
git -C "$HOST" checkout --detach 51d2fd814627161c9a26dc97cc9ebc6af4f3fdc1
export CANDLE_DEERFLOW_ROOT="$HOST"
(cd "$HOST/backend" && uv sync --locked --group dev --python 3.12)
candle validate-tasks --deerflow-root "$HOST"
```

A command's `--deerflow-root` takes precedence over the environment variable. It selects the Python interpreter, Gateway, extension API and Git history used for the comparison. The backend environment stays separate. Candle checks upload names with the selected Gateway and resolves `HEAD` there.

## Reproduce the comparisons

The three experiments run ten trials through real Gateway workers. They use synthetic data, local file tools and a scripted model. No credentials, server startup or Docker are required.

```sh
WORK=$(mktemp -d)
ARCHIVE="$WORK/archive"
candle pipeline smoke --batch smoke --archive "$ARCHIVE"
candle pipeline compaction-observation --offline-observers --batch smoke --archive "$ARCHIVE"
candle pipeline system-prompt-stability --offline-observers --batch smoke --archive "$ARCHIVE"
```

Open each report at `$ARCHIVE/reports/<report-id>/report.md`. The ID comes from the report event of that invocation. The [catalog](experiments.md) gives the expected task outcomes. The historical source comparison runs an isolated reverse patch on control and should yield exactly two `system-stable` failures. The two arms together should yield five pairs with usage data.

Use [automatic verification](ci.md) for a single command that checks every pair. Use [archives](archive.md) for regrading, [task authoring](tasks.md) to bring your own directory and [operations](operations.md) for privacy and troubleshooting.
