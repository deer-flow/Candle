# 自动验收脚本实验

[总览与目录](../../README.md) · [English](../en/ci.md)

按[快速开始](quick-start.md)激活 Candle 环境后执行以下命令。`WORK` 应放在两个仓库之外并保持私有。单独固定预期的 DeerFlow 提交，Candle 有自己的提交号。

```sh
EXPECTED_HEAD=51d2fd814627161c9a26dc97cc9ebc6af4f3fdc1
WORK=$(mktemp -d)
python -I -m candle.adapters.deerflow.ci --deerflow-root "$CANDLE_DEERFLOW_ROOT" --expected-head "$EXPECTED_HEAD" --include-prompt --archive "$WORK/archive" > "$WORK/summary.json"
cat "$WORK/summary.json"
```

[验收命令](../../adapters/deerflow/ci.py)默认检查 CSV 交付和压缩观测。`--include-prompt` 增加依赖历史提交的源码对照。可用 `--expected-runner-sha256` 额外指定已核实的 Candle 代码摘要。

- [报告核验](../../core/verification.py)只跟随本次调用返回的五个事件。校验关联 ID、冻结的评分版本和各目录的字节摘要后，才读取对应报告。
- 示例策略检查目标检出是否干净、Candle 版本和执行代码摘要、任务名、执行完整性、配对、用量、通过数及差值。压缩正例要求第 3 轮观测到一次事件，标记 A 为 0、B 为 1。反例必须明确确认零次。
- 提示词实验要求 A 组应用反向补丁，B 组使用原始源码。两题的请求数需符合脚本，A 组两题都只能失败 `system-stable`。四次全过也会拒绝。

`pipeline` 的退出码为零表示各阶段执行完成。决定是否接受改动时还要核对上述结果。CI 日志只保留经过审查的摘要。可信的候选代码应在无密钥、只读权限、无持久检出凭据的环境里执行。原始报告、提示、轨迹、夹具输出和归档均留在私有目录。
