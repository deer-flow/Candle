# Release checks

[All guides](../../README.md) · [简体中文](../cn/acceptance.md)

Run from the Candle root after [setup](quick-start.md). Set `CANDLE_DEERFLOW_ROOT` to the separate trusted checkout and install its locked dev dependencies. Keep results outside both trees.

```sh
uv run --locked ruff check src tests scripts
uv run --locked pytest -q
uv run --locked python scripts/test_deerflow.py -q
uv build --wheel
```

The base suite skips host-dependent tests. The second suite uses the host interpreter, runs the full collection, and exercises local Gateway workers, frozen designs, public Skill content, source imports and external experiments. The [Docker test](environments.md) requires separate opt-in and local images.

## Isolate the distribution

```sh
WHEEL_RUN=$(mktemp -d)
uv build --wheel --out-dir "$WHEEL_RUN/dist"
uv venv --python 3.12 "$WHEEL_RUN/env"
uv export --locked --no-dev --no-emit-project -o "$WHEEL_RUN/requirements.txt"
uv pip install --python "$WHEEL_RUN/env/bin/python" -r "$WHEEL_RUN/requirements.txt" "$WHEEL_RUN"/dist/*.whl
(cd "$WHEEL_RUN" && unset CANDLE_DEERFLOW_ROOT PYTHONPATH && env/bin/candle validate-tasks)
```

1. Verify all five tasks. Run [the three scripted checks](ci.md) with `"$WHEEL_RUN/env/bin/python"` instead of `python`. Check that the host commit and dependencies did not change.
2. Copy trusted historical archives into a private directory. Use the installed wheel to [grade and report](archive.md) again. Check raw run digests, trial verdicts and paired metrics. New archive metadata is expected. A damaged run should be rejected.
3. Repeat [the directory example](tasks.md), move its source away and regrade from the archive. Reject a changed checkout, unapproved observer, missing evidence or wrong report ID. Record both versions, test skips and limitations before publishing any summary.
