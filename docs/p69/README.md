# P6.9 · Research Pipeline V1.0 工程验收

[架构审计](architecture.md) · [研究接入与代理契约](extensions.md) · [本次离线回归记录](regression.json)

**冻结范围为单 Agent、单候选、固定验证的研究闭环。** 现有路径足以开始受控的策略和消融研究。任意 Agent、召回器、数据协议在正式 Campaign 中的可配置替换仍有缺口。下表将这两种能力分开验收。V1.0 是工程契约的名称，保留现有包版本、协议和历史批次。

判断依据为基线提交 `eaa67382f055f34df29139cc3ee29a7434b7eae6` 的实际实现、仓库内脱敏证据及本次离线回归。历史实测只覆盖记录中的版本和环境。真实训练、真实远端 Agent、Mock 选择策略分别标注。验收拒绝路径不要求候选晋升，也不证明策略提高推荐质量。

## 工程验收与证据矩阵

**结论为限定范围通过，V1–V10 均有对应证据。** 2026-12-18 全量离线复测 165 项通过、0 失败、0 跳过，用时 402.46 秒。首次回归 161 项通过、1 项失败，旧字段兼容性测试在 Windows 上改写临时库时遇到只读错误。改由连接内临时表模拟缺字段的历史行，仍用 Store.load 验证默认值。新增三项用例覆盖策略与记忆回放、代理与正式分数隔离、异构 PyTorch 候选晋升。

下列项目要求保留可定位证据且对应离线回归通过。涉及真实服务、Linux 隔离和已有基准的项目接受明确版本的历史实测，不在本阶段重复调用。仅有数据类、配置或计划的能力不计为实测。

| 编号 | 通过条件 | 核对结果与证据 |
|---|---|---|
| V1 | 可从新任务建基线、提出单项受限变更、训练、独立评价、反思并归档。可弃权且不产生训练 | **实测 + Mock**。[P6.4 v6](../p64/evidence/acceptance.json) 有自主闭环，Full 10 轮、9 次有效训练、1 次无效响应。弃权与零作业见 [test_context](../../tests/test_context.py)。 |
| V2 | Agent 只能提出候选。非法改码、证据引用、父提交或协议篡改均不能晋升 | **实测 + 故障注入**。[P6.3 受控补丁](../p63/evidence/acceptance.json)、[越界与隔离测试](../../tests/test_evolution.py)、[门禁测试](../../tests/test_verification.py)。本机未重跑 Linux L2。 |
| V3 | 成功与拒绝分支均可复核。首种子、追加种子、独立确认和资源阈值各自有效，缺确认不得晋升 | **实测 + 合成**。[P6.2 BPR-MF](../p62/evidence/bpr-mf.json) G4 通过，[P6.4 Full 第 9 轮](../p64/evidence/README.md) 均值有利仍被 G4 拒绝。[单种子与独立确认](../../tests/test_verification.py)、[最小化方向](../../tests/test_torch_contract.py)。 |
| V4 | 预算先预留，终止条件和中断可追踪。恢复不重复晋升或无条件重发未知远端请求 | **实测 + Mock**。[P6.4 Pilot](../p64/evidence/README.md) 暂停恢复，Full 以 MAX_API_CALLS 终止。[控制器中断](../../tests/test_harness.py)、[调用与事务故障](../../tests/test_campaign.py)、[HTTP 替身](../../tests/test_llm.py)。只承诺阶段级恢复。 |
| V5 | 模型、数据与主指标可在普通 L0 入口更换，权重严格回读，改动与父版本可追溯 | **真实模型 + 合成数据实测**。[P6.2 双模型](../p62/README.md)、[P6.5 跨模型](../p65/evidence/transfer.json) 和 [P6.9 ItemBias](../../tests/test_torch_contract.py)。后者用 CPU、CSV 评分、MAE、单种子加独立确认、固定模拟提案。覆盖通用入口，未验证第二套真实数据协议。 |
| V6 | Memory 区分事实、假设和解释，支持作用域、预算、检索消融，禁用检索时仍归档 | **真实训练 + 本地策略**。[P6.5 G1/G2](../p65/evidence/cpu.json)、[四组投影与隔离](../../tests/test_scientific.py)、[跨范围与事务恢复](../../tests/test_memory.py)。新回放可检查可见条目重排，不能推断检索改善真实决策。 |
| V7 | Skill 有证据、版本、独立验证与启用边界。未经验证的提炼产物不进入日常搜索 | **规则提炼实测，正向激活仅 Mock**。[P6.4](../p64/evidence/README.md) 产生候选，[P6.5 四次 Mock A/B](../p65/evidence/mock.json) 均拒绝。[正向验证、修订与反证](../../tests/test_memory.py)、[边界测试](../../tests/test_campaign.py)。无真实技能增益结论。 |
| V8 | 多组实验可冻结、独立运行、封存和按 Campaign 汇总。终测与搜索隔离 | **真实模型 + 本地策略，七组仅 Mock**。[P6.5 研究报告](../p65/scientific_report.md) 含 19 个主 Campaign、50 个主提案。实测封存终测和跨模型 Memory 投影。[提前终测、重复运行与批次篡改](../../tests/test_scientific.py)。 |
| V9 | 诊断只读，按种子有证据。缺测、不可比和未验证显式保留 | **实测 + CPU 回归**。[P6.2 权重与诊断](../p62/evidence/acceptance.json)、[双模型权重、RNG、评分不变](../../tests/test_diagnostics.py)、[证据预算与缺失](../../tests/test_context.py)。限现有统计定义。 |
| V10 | 不改正式晋升、指纹覆盖范围和历史数据。代理默认关闭，预测不能补齐缺失 trial | **实现核对 + 离线负例**。[现有策略](../../src/mle_rec/policy.py)、[代理与回放测试](../../tests/test_pipeline_closure.py)、[指纹记录](regression.json)。FidelityObservation 仅预留，未接执行器。 |

## 哪些条件仍未满足

**通用扩展尚未全部验收。** 以下是下一步的完成顺序与可判定的退出条件。前两项影响将离线原型移入正式研究，优先于扩大实验规模。

| 优先级 | 缺口与当前状态 | 最小完成计划及验收条件 |
|---|---|---|
| 1 | **部分支持**。不同选择策略可在既有菜单下对照或回放，正式 Harness 固定 Agent 装配。内部召回不能配置替换 | 复用 ExperimentManager 与 Memory.retrieve，在新冻结版本中显式选择策略、召回器和版本。用两个本地策略、两个召回器对相同父版本做配对，验证菜单、隔离、预算、反思、恢复及配置漂移拒绝。 |
| 2 | **部分支持**。L0 可接异构任务。长程阶段、受控代码、StudyRunner 和排名诊断仍内含 SASRec / Amazon 假设 | 首个异构正式任务到来时提取其必需的菜单、画像、清单和评分绑定。以第二个非 Amazon 协议跑一次新批次冻结、候选、确认、封存与标签隔离负例。保留原任务的拒绝条件。 |
| 3 | **仅 Mock 或接口**。模型提炼与演化、A/B 通过后注入、跨数据集与有效 Skill 迁移缺真实验证 | 先用本地可响应历史的策略检验提炼、验证、下一轮暴露和反证闭环。真实研究另行授权，预先选择未参与提炼的目标，报告实际拒绝与未激活，不能以强制激活补样本。 |
| 可选 | **预留 / 未实现**。代理数据类已存在，无代理作业、校准、调度、预留或恢复 | 本期交付[接点和结果契约](extensions.md)。后续确需执行时，先用桩验证禁用等价、失败回退、成本只计一次、暂缓不晋升和完整验证不可绕过。 |
| 研究证据 | **未运行**。真实 G0/G1/G2 对照、独立重复、真实策略收益与经济成本没有结论 | 独立完成 Benchmark 准入，确定未查看的终测分区、成本和授权后再做小规模配对。此项不阻塞工程冻结。 |

## P6.1–P6.8 证据边界

| 阶段 | 能支持的结论 |
|---|---|
| [P6.1](../p61/README.md) | 接入器与预算有离线验收，CUDA 训练使用模拟 HTTP。该阶段没有真实服务成功证据。 |
| [P6.2](../p62/README.md) | 有真实双模型训练与固定提案、增强上下文和诊断一致性。真实增强配对首次 HTTP 404。 |
| [P6.3](../p63/README.md) | 受控补丁有隔离与真实定向生成样例，6 次真实请求。该阶段自主规划未完成全链。 |
| [P6.4](../p64/evidence/README.md) | v6 真实单轮、5 轮 Pilot、10 轮 Full，Full 33 次请求、9 次训练、无新 Champion。 |
| [P6.5](../p65/scientific_report.md) | Mock 14、SASRec 3、BPR-MF 2 个主 Campaign。离线 G1–G6 按轮次固定动作，研究结论 INCONCLUSIVE。 |
| [P6.6](../p66/README.md)、[P6.7](../p67/evidence/dry_run.json)、[P6.8](../p68/analysis/checks.json) | 独立 Benchmark 有开发校准、BLOCKED 预检及训练动力学实测。P6.8 复核 P6.6 的 112 行指标，最大误差为 0。保留原 Pilot 判断。SASRec 超过 MostPop、论文效果和大规模训练不属于 V1.0 工程验收条件。 |

## 离线复核

在仓库根目录使用 Python 3.11、Git、项目测试依赖、PyTorch 和 NumPy。每次使用全新的 basetemp，pytest 会清理指定的临时位置。不要传入已有实验目录。

```powershell
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
python -B -m pytest -q -p no:cacheprovider --basetemp="runs/p69-$(New-Guid)" --tb=short --durations=5
```

专项复核可在命令末尾追加 `tests/test_pipeline_closure.py tests/test_torch_contract.py tests/test_context.py::test_legacy_task_readable`。测试不需服务凭据。历史核对限于随仓库发布的报告和脱敏指标，未逐个重新计算旧私有权重，也未重放付费请求。
