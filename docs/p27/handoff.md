# P27.1–P27.2 科研记忆审计与技能生命周期

2026-12-30，开发基线 `2d89bb83746ad19ceddb65da66bd13126bd61c2f`。本阶段仅复核已封存记录和运行离线 CPU 测试。未启动新付费实验，未读取根目录凭据或终测数据，实际 API 请求 0 次，费用 0 元。

## P27.1 历史证据与判断

| 来源 | 档案含基线 | 失败记录 | 结构化事实核对一致 | 预测判定一致 | 第 3 轮历史解释中只匹配当轮的 Search NDCG@10 配对差值 |
| --- | ---: | ---: | ---: | ---: | ---: |
| P24b | 7 | 5 | 9 / 9 | 6 / 6 | +0.000391 |
| P26 | 7 | 5 | 9 / 9 | 6 / 6 | −0.0000497 |

[审计摘要](history.json) 记录 seal、批次和公开结果文件 SHA-256。以只读方式核对 `runs/k24d-0392384ea6/C` 与 `runs/v26-1230/C` 的历史记录，检查实验编号、父提交、记忆分组、已完成试验、科研轨迹与结构化反思。10 条失败记录仍可追溯。两个第 3 轮的历史范围都为第 1、2 轮，旧逻辑把可用历史集合自动附在解释上，无法据此认定模型实际选择了这些证据。两条第 5 轮解释均保留为未核实。

`knowledge.experience.audit_history(rounds)` 只标记给定历史集合与当轮中唯一匹配当轮的高精度小数，按原文舍入位数比较。可用各 `source` 文件的 `rounds` 复核摘要中的 `assessment`。检测不到冲突仍然可能存在错误。事实及预测的一致性只能支持模型能区分部分测量结果，无法证明其理解干预的因果机制。

### 证据如何进入记忆

1. StudyRunner 读取版本化实验配置，Campaign 固定批次、预算和技能窗口。单 ResearchAgent 经决策契约、外发白名单及 Provider 获取各阶段结果。Harness 控制 Worker、Search、Confirm、G0–G4 和晋升。
2. 反思通过 `decision` 与 `context.assessment_fields` 解析。新版要求 `negative_rounds` 为明确选择的非空有序无重复历史轮次，只有此前测量完整、被拒且平均配对差值为负的实验可入选。解释中的未绑定数字或明确当轮措辞会被拒绝，允许常用指标名。可识别的局部格式错误仅保留脱敏诊断和合法核心反思，不能触发技能生成，也不自动重试。
3. `research_trace` 调用 `knowledge.experience.bind`，由 Harness 绑定批次、实验、父实验及提交、配对差值、预测、裁决和轨迹摘要。Memory 单独保留候选集合和实际选择。解释一律为 `UNVERIFIED`。局部观察、迁移假设、证据不足分别记作 `LOCAL_OBSERVATION`、`TRANSFER_HYPOTHESIS`、`UNRESOLVED`。旧协议只标注 `UNVERIFIED_ELIGIBLE_SET`，不改历史档案。
4. `knowledge.history.past` 和 `learned.evidence` 限制可见范围。新增同名 Campaign、同 scope、异批次排除测试，补强父实验协议、完成状态、编号及轮次核对。跨 Campaign 导入未启用。当前隔离测试无法证明未来开放迁移时仍然安全。

## P27.2 归纳、验证和复用

- 通过 [skill_review.yaml](../../configs/experiments/skill_review.yaml) 选择 `live-c-config-v2`，内部策略为 `prior-review-v1`。默认 `memory_with_skill` 仍按第 3、5 轮审议。新协议增加第 6 轮，允许第 5 轮经验在最后一次审议时参与。只用此前已完成实验，第 6 轮自身结果不能在本批次归纳。
- `knowledge.lifecycle` 统一窗口、生成次数、终点和复用审计。Agent 可以申请、放弃或报告证据不足。生成至多一次，生成结果为空也消耗机会。维持至少两条不同实验、相同目标、方向与裁决的证据要求。可归纳失败经验，不按分数挑选最佳样本。
- `v15._execute` 在末轮完成后接入原有 `validate_boundary`、`live_cycle` 与独立 A/B。仍使用同一预留与恢复记录，完成时须有已发布的边界裁决，无第 7 轮。只有验证通过才可激活，拒绝进入弃用，证据不足不激活。主线 37 次、A/B 各 18 次调用上限不变，配置总额 14.501888 元，自动及非法响应重试均为 0。这里的历史价格版本仅用于离线协议校验。
- `v15_report` 输出 `campaigns[].skill_review`，区分未验证、无后续机会、无已测量采用、已测量采用和出现反证。只有可见、分配、声明采用且有测量才统计配对差值与胜出种子数。反证只提示复核，不能自动推翻验证裁决。继续使用现有技能库的反证、版本和弃用机制。当前学习型技能未开放自动改写、跨任务再激活或长期失效策略。

## 离线验收

[回归摘要](regression.json) 按节点名去重，要求每项 setup、call 和 teardown 三阶段均通过。定向回归共 349 项通过，失败 0、跳过 0。未执行全仓所有测试。

| 证据目录 | 结果 | 退出码与完整性 |
| --- | --- | --- |
| `runs/qa-39b8e5c0` | 14 个文件，347 项通过 | XML 与三阶段事件一致，原会话退出码未取回 |
| `runs/qa-1f10bacc` | 末轮恢复 1 项通过 | 有完整三阶段事件及封存报告。会话中断，无整组 XML 和退出码，第二项仅 setup，不计入 |
| `runs/qa-3f27b201` | 旧版部分反思恢复独立重跑 1 项通过 | 退出码 0，XML 与三阶段事件一致 |

- 末轮恢复用例在预留后和 A 分支完成后分别中断。第 3、5 轮放弃，第 6 轮用第 2、3 轮证据生成一次。主线 33 次、验证 24 次模拟调用，最终发布 `REJECTED`，未激活。第 5 轮证据到第 6 轮才可用另有集成测试覆盖。
- 统一入口 `runs/demo-p27-review` 完成 6 轮，3 轮测量、3 轮合法弃权，30 次模拟调用。证据不具备可比性，结果为 `NO_CANDIDATE`，无验证调用。两个演示均使用合成输入。
- 开发中保留 `qa-43542d39`、`qa-9aa4cae5`、`qa-1127d793`、`qa-9bf95516` 等中间失败记录。已修正预算接口兼容、旧外发窗口限制及测试数据库挂载问题。开发前及中间复测均不叠加到上述数字。

### 复核与回退

下列命令在工作区根执行。演示及导出需使用未占用的新名称或新目录，已存在的结果可直接执行 `results` 或 `--verify`。验收入口自动创建新临时目录。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
& $py -I -B -S experiment.py plan --experiment skill_review
& $py -I -B -S experiment.py run --name p27-review --experiment skill_review
& $py -I -B -S experiment.py results --name p27-review
& $py -I -B -S ops/p25/accept.py tests/test_p201_cycle.py tests/test_p201_provider.py tests/test_p201_protocol.py tests/test_p201_budget.py tests/test_experiment_config.py tests/test_experiment_security.py tests/test_experiment_flow.py tests/test_p19_trace.py tests/test_p19_policy.py tests/test_experience.py tests/test_memory.py tests/test_release.py tests/test_p254.py tests/test_experiment_entry.py
& $py -I -B -S ops/p25/accept.py tests/test_p201_runtime.py::test_terminal_skill_review_resume tests/test_p201_runtime.py::test_d54_partial_resume
& $py -I -B -S ops/p25/accept.py tests/test_p201_runtime.py::test_d54_partial_resume
& $py -I -B -S ops/p25/release.py --output runs/t271/release
& $py -I -B -S ops/p25/release.py --verify runs/t271/release
& $py -I -B -S ops/p25/release.py --p257 runs/t271/restored
& $py -I -B -S runs/t271/restored/ops/p25/release.py --verify runs/t271/restored
```

- 开关回退可为新实验选用 `memory_with_skill`。精确复原历史代码请用 `--p257` 配合 [旧文件归档](p257-originals.zip) 独立重建，不在旧运行根切换版本。开发前核心备份为 `runs/t271/before`，附加文件在 `runs/t271/extra`。
- `check`、`plan`、离线演示、读报告及上述两套导出与校验退出码均为 0。新配置 SHA-256 为 `10246933eda0d1f5e691361ae98a9ca83f03f75ff2a380115656afd93c3cdd34`。P27 [核心清单](core.json) 含 200 文件，PIN 为 `672c0a9855222350ca6dc01677ddc28b7a1986978c8622dd26f92d60f04ce263`。P25.7 恢复 194 文件，原 PIN 为 `e59d18042f34673ec0c49e861ffe81cf7bd9b52a6324c5b76b9f1d83f6d75e7a`。
- 新增模块为 `knowledge/experience.py`、`knowledge/lifecycle.py`，新增测试为 `tests/test_experience.py`。另有新配置、P27 文档与清单。既有入口、预算、决策契约、外发、履历、归纳、验证、报告、发布及测试均在原模块内修改。

## 验收边界

| 项目 | 判定 | 证据边界 |
| --- | --- | --- |
| 历史事实、失败留存与可追溯性 | PASS | 两个封存批次，未改旧档案 |
| 失败解释与因果理解 | CONDITIONAL | 发现两处当轮混用，另两处未核实。新规则约束引用，无法证明文字解释成立 |
| 现有作用域隔离 | PASS | 跨批次同名档案排除，跨 Campaign 迁移继续关闭 |
| 末轮机会、A/B、恢复和默认兼容 | PASS | 合成数据与模拟响应，实际 CPU 训练和独立评价 |
| 长期复用、修订与失效 | CONDITIONAL | 提供分层复用报告和反证提示，未实证技能跨任务迁移或自动演化 |
| 真实模型与科研收益 | CONDITIONAL | 本阶段无新增真实实验，无受控收益比较 |

下一阶段可用 `skill_review`、`negative_evidence.facts` 和 `campaigns[].skill_review` 观察真实决策。真实调用前仍需独立冻结、当日核价及审批，不能复用离线协议价格或模拟结果当作真实证据。若要判断新增窗口的独立贡献，应保持证据绑定规则一致再对照窗口；直接比较 v1 和 v2 会同时改变两项因素。
