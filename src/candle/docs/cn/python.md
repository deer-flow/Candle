# Python 接口

[总览与目录](../../README.md) · [English](../en/python.md)

## 从 Candle 调用独立宿主

按[快速开始](quick-start.md)准备环境。以下代码在 Candle 环境运行，命令会启动目标仓库的解释器并设置计划与执行所需的导入路径。保存输出的报告 ID 用于定位结果。核验执行流程后，可按[验收策略](ci.md)检查具体行为。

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

## 无宿主评分

可信的普通输出目录可直接调用[核心接口](../../core/__init__.py)。把示例路径换成已有目录。两个函数会在该目录写入评分及报告文件。带版本的 Run 应使用[归档命令](archive.md)追加新版本。

```python
from pathlib import Path
from candle import core

out = Path("/path/to/ordinary-output")
grades = core.grade_experiment(out)
report = core.build_report(out)
print(len(grades), report["paired"]["pairs"])
```

进程内的计划与执行接口需要已准备好的宿主解释器。上面的子进程方式可以显式选择宿主。[进度回调](../../core/progress.py)用于展示进展。配对覆盖和逐项结论请以保存的报告为准。
