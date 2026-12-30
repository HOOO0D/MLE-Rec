# P27.4 科研意图、执行与证据归属

仅离线。沿用单 Agent、单父模型、每轮至多一个正式候选、原 G0–G4、三种子配对 Search、独立 Confirm 和技能验证。新增 [intent_review](../../configs/experiments/intent_review.yaml) 为显式选择的 `live-c-config-v3`。原有六种配置保留，默认选择不变。未改历史批次、历史签名、晋升门槛、可选干预域、预算、重试或调用次数。

## 1. 两条历史失败如何处理

输入取自 [P27.3 已封存的脱敏报告](results-273.json)。[回放用例](../../tests/test_intent_replay.py) 先校验原文件 SHA-256 与封存摘要，只读取开发报告。回放测试留在开发树，独立实验核心不带这份历史实验报告或回放用例。

| 历史问题 | 回放输入与拒绝条件 | 保留什么 |
| --- | --- | --- |
| 第 4 轮文字要求 L2 权重 0.01，动作编号 1 实际是负采样指数 −1 | 旧文字不满足新版对象契约。另用人工标注的 L2 结构化声明配原编号，在 Provider 解析时触发 `RESEARCH_DESIGN_TARGET`。该反事实样例未由历史模型提交 | 原始采样测量和旧裁决不变。不能用它评价 L2，也不能拿第 6 轮的另一种权重代替 |
| 第 6 轮负经验引用第 1–4 轮，理由却包含第 5 轮初始化 | 旧负经验理由为自由文本，不能进入新限定字段。改为直接引用第 5 轮也会因该轮配对均差为正而被拒绝 | 保留合法主反思、预测判定和放弃归纳的选择。第 5 轮仍可用于普通历史查询及独立的归纳判断 |

这两条回放检查了原始公开字段与新契约的兼容性。没有推测或重造历史模型的缺失回答，也不能证明同一模型使用新协议时不会选错动作。

## 2. 调用链和接口

1. **实验配置。** `experiment.config` 把 `declared-intervention-v1` 绑定到冻结运行配置，沿用第 3、5、6 轮窗口和一次生成上限。StudyRunner、Campaign、Harness、动作上下文和 egress 传递协议。实验配置摘要为 `de3fe358bbca07796ffc9e071d6fce76701132869e13d03bfddd93b56a8a67c7`。
2. **独立声明。** `decision.prompts` 要求 `hypothesis.proposed_intervention` 为仅含 `variable` 与 `value` 的对象。原 `change_id` 或 `design` 继续指定执行动作。两份声明由同一个 Agent 在同一次响应提交，不能由 Harness 根据编号补出科研意图。解析与 `context.proposal` 分别比对名称和有类型的取值，包括嵌套评分表达式、正则化和损失函数。声明缺失、变量不同或取值不同分别产生脱敏错误码 `RESEARCH_DESIGN_DECLARATION`、`RESEARCH_DESIGN_TARGET`、`RESEARCH_DESIGN_VALUE`。错误按原非法响应政策处理，不会改成合法弃权、自动纠错或重发。该政策可能使批次提前停止。
3. **真实执行对象。** 原 G0 重构父代、源码与训练方法。G1 通过 `decision.intent.candidate` 核对声明、修改文件、数值配置和版本谱系，将协议、父提交、候选提交、文件清单、方法及声明绑定到 `candidate_binding`。G1 声明冲突记为 `RESEARCH_DESIGN_ERROR`。原有完整性门禁仍独立生效。
4. **测量归因。** `research_trace` 写入 `intent_audit`。它复核父代与候选、种子顺序、每个权重摘要、诊断绑定及 Search 指标。执行状态、测量方向、预测判定、晋升结果和机制证据分列。正增量可以与预测被否定、未晋升同时成立。弃权记录为未测量、未检验，不能推出性能下降。机制解释保留 `UNVERIFIED`。独立验证分支使用相同的提交和候选约束，主线科研轨迹负责经验归属。
5. **负经验范围。** `live_cycle`、`context` 与 `knowledge.experience` 使用 `bound-limit-v1`。只有先前完成配对、均差为负且被拒绝的实验进入负经验集合。由 Agent 选择非空、升序、无重复的子集。理由选择 `SETTING_SPECIFIC`、`MECHANISM_UNTESTED`、`CONDITIONAL_PATTERN` 或 `LIMITED_EVIDENCE` 之一。Harness 根据已核验的被引轮次补入变量、设置和测量摘要，模型不能在此字段自行追加变量、数值或实验。非法字段局部隔离并阻止本次技能生成。独立的 `induction_reason` 仍允许解释其他已交付的历史事实。
6. **Memory 与技能。** 原 SQLite 继续区分事实、假设、解释。技能证据入口 `learned.evidence` 重新计算归档实验的绑定，只允许可追溯的实际测量支持归纳，不把解释文字当作观测。技能仍需原独立 A/B 验证。没有额外模型裁判、第二个 Agent 或新执行管线。

## 3. 离线验收

[脱敏验收记录](regression-274.json) 逐组列出回执和测试节点范围。按节点名去重，要求 setup、call、teardown 与 XML 均通过。最终定向测试 **382 项通过，失败 0，跳过 0**。不包含先前 P27.1–3 的数量。未重跑整个仓库。

| 项目 | 判定 | 本次证据 |
| --- | --- | --- |
| 意图契约与历史回放 | PASS | `qa-02a2a630`，55 项，含两例回放与三类模拟 Provider 拒绝，每种重复访问均未重发 |
| 候选、测量和技能证据绑定 | PASS | 篡改权重、种子、指标、父代、提交、参数或方法会被拒绝。通过模拟主线和独立 A/B |
| 完整生命周期和异常恢复 | PASS | `qa-a618a91c`，1 项，合成输入与真实 CPU 作业。第 6 轮归纳，预留后及 A 臂结束后分别中断，恢复只生成一次，主线 33、验证 24 次模拟调用，最终 REJECTED |
| 旧配置和发布恢复 | PASS | `qa-cb770dac` 与 `qa-4186cea1`，分别 9 与 317 项，均退出 0 |
| 统一入口 | PASS | `runs/demo-p274-check`，模拟调用 30 次。评分函数、正则化、损失函数各三种子测量，另三轮合法弃权，NO_CANDIDATE |
| 真实科研行为和知识迁移 | CONDITIONAL | 本次没有新真实模型响应或对照实验。两份结构化字段仍可能同时填错，开放式机制叙述仍可能与声明矛盾。限定理由降低了自由表达的细度，仍需真实运行观察 |

最初合并回归 `qa-12f83d6d` 在 pytest 向事件文件追加回执时遭遇 Windows PermissionError，退出 1。当时有并发进度读取，具体文件占用方未确定。中断记录保留且未计数，完整分组重跑使用新目录。最终四组均退出 0。

## 4. 复核与回退

工作区 HEAD 为 `2d89bb83746ad19ceddb65da66bd13126bd61c2f`，存在本地未提交变更。改动前在 `runs/t274/before` 导出并核验 P27.2，入口、README 和入口测试另存于 `runs/t274`。新增 [P27.4 核心清单](core-274.json)、[上版差量归档](p272-originals.zip)、[契约模块](../../src/mle_rec/decision/intent.py)、[模块测试](../../tests/test_intent.py)、新版 YAML、历史回放测试与本交接、回执。改动沿用现有决策、知识、验证、发布和测试模块。

在工作区根执行以下命令。复跑演示及导出请换用新的空目录名，读取已有摘要无需重新训练。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
& $py -I -B -S experiment.py plan --experiment intent_review
& $py -I -B -S experiment.py run --name p274-check --experiment intent_review
& $py -I -B -S experiment.py results --name p274-check
& $py -I -B -S ops/p25/accept.py tests/test_intent_replay.py tests/test_experience.py tests/test_intent.py
& $py -I -B -S ops/p25/accept.py 'tests/test_p201_runtime.py::test_terminal_skill_review_resume[intent_review]'
& $py -I -B -S ops/p25/accept.py tests/test_experiment_flow.py
& $py -I -B -S ops/p25/accept.py tests/test_p201_cycle.py tests/test_p201_provider.py tests/test_p201_protocol.py tests/test_p201_budget.py tests/test_experiment_config.py tests/test_experiment_security.py tests/test_p19_trace.py tests/test_p19_policy.py tests/test_memory.py tests/test_release.py tests/test_p254.py tests/test_experiment_entry.py
& $py -I -B -S ops/p25/release.py --output runs/t274/release
& $py -I -B -S ops/p25/release.py --verify runs/t274/release
& $py -I -B -S ops/p25/release.py --p272 runs/t274/restored
& $py -I -B -S runs/t274/restored/ops/p25/release.py --verify runs/t274/restored
```

入口、演示、报告、独立导出和恢复校验均退出 0。新版 205 文件 PIN 为 `574cd6b2d4324ea4b73b09da647a166be0b0148ca8b2bf4be6a3fcf4d414c8e8`，恢复旧版 200 文件原 PIN 为 `672c0a9855222350ca6dc01677ddc28b7a1986978c8622dd26f92d60f04ce263`。新批次可选择 `skill_review` 使用旧契约。不得在已冻结批次中切换协议。

本阶段真实 API 请求 0，费用 0 元。未接触根目录密钥和真实 Test。下一阶段若要检验真实模型遵循度，需核价、独立导出和冻结，另行绑定受信控制进程及新批次授权。不能使用 P27.3 已消耗的启动登记。
