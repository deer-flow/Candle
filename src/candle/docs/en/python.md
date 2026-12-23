# Python API

[All guides](../../README.md) · [简体中文](../cn/python.md)

## Run against a separate host

After [setup](quick-start.md), run this inside the Candle environment. The installed command starts the target's interpreter and sets its import paths for planning and execution. Keep the printed report ID to locate the result. A [policy](ci.md) can check the expected behavior after verifying the pipeline.

```python
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp

from candle.core.verification import verified_report

root = Path(mkdtemp()) / "archive"
args = [
    sys.executable, "-I", "-m", "candle", "pipeline", "smoke",
    "--deerflow-root", os.environ["CANDLE_DEERFLOW_ROOT"],
    "--archive", str(root), "--batch", "smoke", "--json",
]
result = subprocess.run(args, check=True, capture_output=True)
report = verified_report(root, json.loads(result.stdout), "smoke", batch="smoke")
assert report["paired"]["pairs"] == 1
print(report["archive"]["report"])
```

## Grade without a host

For a trusted ordinary output directory use the [core API](../../core/__init__.py). Substitute its path below. These calls write grade and report files there. Use [archive commands](archive.md) to append versions to a versioned run.

```python
from pathlib import Path
from candle import core

out = Path("/path/to/ordinary-output")
grades = core.grade_experiment(out)
report = core.build_report(out)
print(len(grades), report["paired"]["pairs"])
```

The in-process planning and execution APIs expect an already prepared backend interpreter. Use the subprocess pattern above to choose the checkout explicitly. [Progress callbacks](../../core/progress.py) are for display. Check the saved report for coverage and verdicts.
