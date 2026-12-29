# 设计 A/B 实验

[总览与目录](../../README.md) · [English](../en/experiments.md)

先提一个可能被实验推翻的问题。例如，打开子 Agent 后，主 Agent 的可用工具会变化吗？原来的 CSV 交付还能完成吗？如果要判断委派是否成功，还需要一道强制产生子调用、核对调用与返回结果的任务。

## 选择起点

点击实验名查看 YAML，点击第二列查看运行步骤。原生证据用普通入口，模型请求与压缩观测用测试入口。所有样例均使用脚本模型。最后一列为各组**通过次数**，顺序为对照组 A / 候选组 B，分母是第三列的有效配对数。

| 实验 | 入口与条件 | 配对数 | A / B |
| --- | --- | ---: | ---: |
| [`smoke`](../../experiments/smoke.yaml) | [普通](quick-start.md) | 1 | 1 / 1 |
| [`compaction-observation`](../../experiments/compaction-observation.yaml) | [观察器](compaction.md) | 2 | 2 / 2 |
| [`system-prompt-stability`](../../experiments/system-prompt-stability.yaml) | [观察器，干净的 Harness](middleware.md) | 2 | 0 / 2 |

三个实验共用五个任务。`smoke` 使用 `deliver-csv-summary`。压缩实验用 `compaction-single` 与 `compaction-none`。源码对照使用 `system-stable-tool-result` 与 `system-stable-first-durable`。只有源码对照刻意恢复旧缺陷，A 组两次都应仅在 `system-stable` 上失败。其他原因造成的相同总数无法证实修复。

只改配置或上下文时，传入一份 **YAML 文件**即可复用内置任务。需要新输入、判据或模型脚本时，直接传入带 `experiment.yaml`、`tasks/` 和 `scripted/` 的[**独立目录**](tasks.md)。专项回归随功能或 PR 维护。确能发现已有任务捕捉不到的故障，且其他改动也能复用时，再考虑加入公共目录。

## 检查实验问题

完成[环境准备](quick-start.md)后，可在 Plan 前运行以下命令。它读取合并后的设置、脚本与证据需求，不执行判据或补丁，也不启动容器、Gateway 或模型。Plan 和 Pipeline 的行为保持原样。如需留档，请将 JSON 与声明文件一起保存。

```sh
candle check-design compaction-observation --offline-observers --json
```

预期结果是 `PASS`，阴性对照有两条 `zero_only` 提示。内置[问题声明](../../experiments/designs/compaction-observation.yaml)在一题比较模板标记，在另一题观察确认零次。要在相同输入上换一个问题，可把以下内容另存为 `question.yaml`，在命令末尾追加 `--design question.yaml`。

```yaml
version: 1
factor: summarization.summary_prompt
tasks:
  compaction-single: {intent: compare, metric: 'count:compactions'}
  compaction-none: {intent: observe, metric: no-compaction.compactions}
```

预期返回 `FAIL` 和 `fixed_outcome`。第一题所有有效配对的两组都恰好压缩一次。若要比较次数，判据应接受所有已确认次数，包括零次，证据不完整时仍须保留为不可评分。

- 目录实验读取 `design.yaml`，独立的 `demo.yaml` 读取同级 `demo.design.yaml`，内置实验使用 [designs](../../experiments/designs)。显式传入的 `--design` 优先。每道选中的任务须恰好出现一次。
- `factor` 指定任务和组别合并后唯一改变的配置路径或 `context.key`。列表按一项计算。对组合干预、源码或技能整体比较时填 `whole`。环境变量解析、材料和装配差异仍由 Plan 另行核实。
- `metric` 可以是检查 ID、`检查ID.报告字段` 或上面的确认次数。`compare` 要求有效配对能显示差异。`observe` 允许固定对照或校准。若研究自主选择、真实回答、摘要质量或供应商行为，可分别声明 `model:choice`、`model:answer`、`model:summary`、`model:provider`。脚本回复无法支持这些主张。
- 可选的 `conditions: [scenario]` 表示未命中时应排除该样本。普通检查会把未命中计为失败。`events: [middleware:skill_activation]` 表示需要显式事件检查。还须单独审阅 Python 判据或外部验收策略，事件存在本身不能证明先后顺序。
- 若任务使用校准过的请求预算，可在问题声明中加入 `match_calibration: {context_window: window, max_tokens: reserve}`。它会逐组核对合并后的模型设置与 `hidden/calibration.json` 中的整数字段。两组共用同一个错误窗口时也会报错。已有预算校准文件却未声明映射时会提示复核。执行时仍要检查实际 token 构成。
- 需要压缩证据的任务要审阅判据，在 `task.yaml` 同级添加 [eligibility.yaml](../../tasks/compaction-single/eligibility.yaml)。把 `grader_sha256` 绑定到 JSON 中 `graders` 对应的摘要。`compactions` 填入选所需次数或 `any`，用 `count_field` 标明报告中的次数字段。摘要可识别判据变动，声明是否准确由作者复核。

只有纯文本脚本符合以下假设时，才声明 `message_model: plain-chat-v1`。起始最多一条系统消息，每轮一条用户输入和一条回复，无附加消息、回放、强制压缩或其他触发方式。第 t 轮回复前最多有 2t 条消息。三轮最多六条，达不到七条。上界允许触发时，仍须通过运行确认。

若要求恰好一次，而最后一轮之前的上界已经达到阈值，`early_trigger` 会提示复核。首次压缩可能提前，之后还可能再次触发。工具没有模拟压缩后的消息保留规则。要求零次的阴性对照也应确认确实无法触发，或在试跑中检查回执。

`PASS` 仅表示静态检查通过。`FAIL` 表示在给定假设下发现冲突。`UNKNOWN` 表示需要复核，例如未声明问题、判据已变或无法采用消息上界。工具不会从自然语言描述推断研究目标。运行后仍需核对覆盖率和验收条件。

## 第一次改动

完成[环境准备](quick-start.md)，留在 Candle 根目录。下例创建私有 YAML，保留原有实验定义。执行最后一行前先查看预览。

```sh
CASE=$(mktemp -d)
cat > "$CASE/context-toggle.yaml" <<'YAML'
name: context-toggle
declared_lever: context.subagent_enabled
model:
  name: scripted
  display_name: Scripted
  use: candle.scripted_model:ScriptedChatModel
  model: scripted
trials: 1
tasks: [deliver-csv-summary]
arms:
  control: {context: {subagent_enabled: false}}
  treatment: {context: {subagent_enabled: true}}
YAML
candle plan "$CASE/context-toggle.yaml"
candle pipeline "$CASE/context-toggle.yaml" --batch pilot --archive "$CASE/archive"
```

预览应显示 `false` 和 `true`、不同的装配指纹，以及 `SubagentLimitMiddleware` 和任务工具等变化。打开 `$CASE/archive/index.md`。两组应交付同一份正确文件，形成一个有效配对。操作顺序由脚本指定。

## 只改变一个变量

| 想改什么 | 写在哪里 | 如何确认 |
| --- | --- | --- |
| 配置项 | `arms.<arm>.config` 中的嵌套键，如 [smoke](../../experiments/smoke.yaml) 的 `tool_search.enabled` | 变量路径省略 `config.` 前缀。核对解析后的值和装配差异 |
| 每次执行的上下文 | `arms.<arm>.context`，用上例的 `context.` 路径 | 查看生效策略、中间件和可用工具 |
| Harness 逻辑 | [在同一基线上为两组指定补丁](middleware.md) | 核对实际改动模块、加载回执和目标行为 |
| 公共技能 | [同一正文的两份本地提交](skills.md) | 确认文件范围和实际激活 |
| 固定 Skill catalog | `controls.skills`，两组写入相同的固定条目 | 核对安装后的 catalog，激活仍需单独检查 |

配置要按层级写成映射。键名里直接写点号只表示一个键。两组可共用固定覆盖值。改变声明路径之外的字段、同时改变配置和上下文，都会被拒绝。不同环境变量若解析到相同值，无法形成对照。重试等待时间等设置即使取值不同，装配相同也无法通过配置对照校验。

`controls.skills` 由两组共享，并在装配前冻结。每个条目都要指定完整 Git 提交。Runner 会拒绝重复名称、catalog 漂移以及暴露出不同 `enabled_skills` 列表的装配。技能需要在其他变量变化时保持不变时使用这个控制项。需要改变技能正文时使用 `skill_content`。

Plan 先合并任务设置，再应用各组覆盖。任务可能固定自己的模型，请逐题核查实际模型、行为与 `descriptor_diff`。[执行器负责的设置](../../core/config.py)包括存储、日志、运行环境、记忆、标题生成、工具审批和扩展等。使用允许的文件工具及经过审查的模型实现。凭据规则见[隔离与隐私](operations.md)。

## 运行前约定比较方法

1. 写下预期变化、触发它的场景和应保持不变的相邻场景。两组使用同一套判据。
2. 选择共同环境和预算。实验级 `budget` 会替换任务预算。`trials` 为**每题每组的重复次数**。两题各重复两次，共四对、八次试验。
3. 固定必需证据。场景前提不成立时排除整对，行为确实失败时保留成绩。在看到结果前约定 CI 允许的失败项和最低覆盖。
4. 每次重复都按题目顺序执行。奇数次 A 先跑，偶数次 B 先跑。只跑一轮时总是 A 先跑。`smoke`、`pilot` 和 `formal` 只标识批次用途，不改变模型、顺序和样本量。

需要执行已经审阅的那份计划时，请用[冻结计划](archive.md)。普通预览和 `pipeline` 会各自生成新计划。

---

[编写任务](tasks.md) · [中间件源码](middleware.md) · [上下文压缩](compaction.md) · [CI 接入](ci.md)
