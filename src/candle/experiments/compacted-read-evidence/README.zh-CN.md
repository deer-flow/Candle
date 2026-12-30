# 看完摘要输入，还能判断该不该重试吗？

[English](README.md) · [实验指南](../../docs/cn/experiments.md)

第一次读取不存在的日志。另一次读取存在的日志，文件内容恰好是前一次的报错。用户要求只重试真正失败的读取。两次返回的正文相同，只有第一次该重试。另设一组成功读取普通文本的对照。

[实验补丁](project.patch)在原有脱敏和序列化之前，复用 DeerFlow 为模型请求准备工具结果的逻辑。两组在固定版本上实际读取文件并触发压缩，使用同样的脚本回复和固定摘要。这里检验摘要模型**收到的信息**。模型是否保留信息、能否据此正确行动，需要另测。

## 从 Candle 源码根目录运行

按[准备步骤](../../docs/cn/quick-start.md)将干净的 DeerFlow 检出到 `bb78b6d65010565d93c09bc05d86e3e5fdd68116`。把绝对路径导出为 `CANDLE_DEERFLOW_ROOT`。运行流水线前先核对六个任务的预览。临时目录包含私有记录，请勿发布。

```sh
EX=src/candle/experiments/compacted-read-evidence
OUT=$(mktemp -d)
"$CANDLE_DEERFLOW_ROOT/backend/.venv/bin/python" "$EX/prepare.py" "$OUT/case"
uv run --locked candle validate-tasks --experiment "$OUT/case"
uv run --locked candle plan --offline-observers "$OUT/case"
uv run --locked candle pipeline --offline-observers "$OUT/case" --batch pilot --archive "$OUT/archive" --json > "$OUT/pipeline.json"
uv run --locked python "$EX/check.py" "$OUT/archive" "$OUT/pipeline.json"
```

## 判读

预期共 24 次运行，有效配对和成本配对各 12 对，无排除项。仅对照组中正文相同的 8 次应在 `decision` 一项失败。普通文本读取两组都应通过。即便总分提升，分母或失败项与预期不符时也要检查原因。

- `scenario` 核对工具真实返回值、会话、被压缩的消息和压缩事件。没有触发场景的运行不计入任何一组的行为失败。
- `decision` 将脚本模型记录的摘要请求哈希与一份独立构造的状态表比对。只在这组固定样例内判定。请求须与正文吻合且能唯一确定正确的读取状态。无法识别的新格式不给分。更换模板或编码方式时要重新审查状态表。
- `retained` 核对写入的摘要和本轮用户请求。成功读出原样报错时，两组都保存文件引用。仅默认展示时，引用进入持久上下文。`-hidden` 只关闭展示。后续模型可能据此区分两段历史。

[准备脚本](prepare.py)在新目录中生成独立任务、模型脚本、正反样例。[评分函数](probe.py)看不到分组逻辑。[验收策略](check.py)校验流水线归档后，单独检查结果方向。
