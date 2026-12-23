# 在本地运行 Candle

[总览与目录](../../README.md) · [English](../en/quick-start.md)

## 独立检查五个任务

在 Candle 仓库根目录用 Python 3.12 和 uv 执行下列命令，后续示例沿用这个终端。

```sh
uv sync --locked --python 3.12
source .venv/bin/activate
candle validate-tasks
```

未指定宿主时，命令会检查任务输入、参考答案和反例，输出五行 `ok`，并提示哪些检查需要宿主。此环境也能独立评分和生成报告。任务可以执行 Python 判据，请只使用可信材料。

## 连接独立的 DeerFlow 检出

可以复用已准备好的检出，也可以在 Candle 目录外新建一份。以下版本包含历史反向补丁所需的源码。

```sh
HOST=$(mktemp -d)/deer-flow
git clone https://github.com/bytedance/deer-flow.git "$HOST"
git -C "$HOST" checkout --detach 51d2fd814627161c9a26dc97cc9ebc6af4f3fdc1
export CANDLE_DEERFLOW_ROOT="$HOST"
(cd "$HOST/backend" && uv sync --locked --group dev --python 3.12)
candle validate-tasks --deerflow-root "$HOST"
```

命令行的 `--deerflow-root` 优先于环境变量。它决定实验所用的解释器、Gateway、扩展 API 和 Git 历史。两个仓库各自保留依赖环境。Candle 调用目标版本的上传文件名规则，在该检出中解析 `HEAD`。

## 复现实验

三个实验共运行十次试验。每次试验启动真实 Gateway 进程，使用合成数据、本地文件工具和脚本模型。无需模型密钥、Docker 或预先启动服务。

```sh
WORK=$(mktemp -d)
ARCHIVE="$WORK/archive"
candle pipeline smoke --batch smoke --archive "$ARCHIVE"
candle pipeline compaction-observation --offline-observers --batch smoke --archive "$ARCHIVE"
candle pipeline system-prompt-stability --offline-observers --batch smoke --archive "$ARCHIVE"
```

从本次命令返回的报告事件中取 ID，打开 `$ARCHIVE/reports/<report-id>/report.md`。[实验清单](experiments.md)给出了预期结果。源码对照只对 A 组的隔离副本应用反向补丁，预期两题都只失败 `system-stable`。三组实验一共应有五个有效配对，均有用量记录。

[自动验收](ci.md)提供了一条检查所有配对的命令。[归档指南](archive.md)说明如何重评，[任务编写](tasks.md)演示如何使用仓外实验目录，[运维指南](operations.md)说明隐私和故障排查。
