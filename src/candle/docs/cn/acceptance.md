# 发布前核验

[总览与目录](../../README.md) · [English](../en/acceptance.md)

按[快速开始](quick-start.md)准备独立的 DeerFlow 检出和锁定的开发依赖。用 `CANDLE_DEERFLOW_ROOT` 指定它，在 Candle 根目录执行下列命令。结果放在两个仓库之外。

```sh
uv run --locked ruff check src tests scripts
uv run --locked pytest -q
uv run --locked python scripts/test_deerflow.py -q
uv build --wheel
```

基础套件跳过依赖宿主的测试。第二套使用宿主解释器，运行完整测试集，覆盖本地 Gateway、冻结计划、公共 Skill 内容、源码导入和仓外实验。[Docker 测试](environments.md)需要另行启用并准备本地镜像。

## 隔离验证安装包

```sh
WHEEL_RUN=$(mktemp -d)
uv build --wheel --out-dir "$WHEEL_RUN/dist"
uv venv --python 3.12 "$WHEEL_RUN/env"
uv export --locked --no-dev --no-emit-project -o "$WHEEL_RUN/requirements.txt"
uv pip install --python "$WHEEL_RUN/env/bin/python" -r "$WHEEL_RUN/requirements.txt" "$WHEEL_RUN"/dist/*.whl
(cd "$WHEEL_RUN" && unset CANDLE_DEERFLOW_ROOT PYTHONPATH && env/bin/candle validate-tasks)
```

1. 检查全部五个任务。用 `"$WHEEL_RUN/env/bin/python"` 代替 `python` 执行[三组脚本验收](ci.md)。核对宿主提交与依赖未变。
2. 把可信的历史归档复制到私有目录，使用 wheel [重评并出报告](archive.md)。核对原始 Run 摘要、逐题判定和配对统计。归档版本信息应更新，损坏的证据应被拒绝。
3. 重跑[独立目录示例](tasks.md)，移走源目录后从归档重评。验证检出变化、未批准观察器、证据缺失和错误报告 ID 都会被拒绝。发布摘要前记录两仓版本、跳过的测试和适用范围。
