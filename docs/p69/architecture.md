# P6.9 · Research Pipeline 架构审计

[验收矩阵](README.md) · [接入指南](extensions.md) · [源码目录](../../src/mle_rec/)

## 一轮实验由谁决定

普通任务从 [CLI](../../src/mle_rec/cli.py) 进入 Harness。受预算约束的长程任务通过 [Campaign 驱动](../../acceptance/campaign.py) 附加 CampaignSpec。批量对照从 [StudyRunner](../../study_runner.py) 进入，每个单元仍运行同一个 Harness。三条路径共享状态机。当前没有常驻 Agent、自主多分支搜索或跨任务自动发起下一批实验的调度器。

```text
TaskSpec + 可选 CampaignSpec / 冻结的 study
  → Harness.initialize → 输入与源码指纹、独立 Git、SQLite 初始状态
  → Baseline（跳过提案）或当前 Champion + 预算 + Memory / Skill 快照
  → ResearchContext → ResearchAgent ↔ Provider → 一项变更或弃权
  → Workspace 快照 → G0 → 探针 G1/G2 → 首种子训练与验证 G3
  → 追加种子 / 独立确认 G4 → PromotionPolicy + Harness → Champion 指针
  → 比较、失败证据、反思 → Memory 事务归档 → 报告 / 下一轮
                                    ↓
                       候选 Skill → 独立 A/B → 激活与快照边界
StudyRunner 全部单元终止 → seal → 可信操作者另行 final → 独立结果
```

箭头表示成功路径。实际转移以 [EDGES](../../src/mle_rec/storage.py) 和 [advance / handle_error](../../src/mle_rec/harness.py) 为准。弃权进入记忆更新，保留 SKIPPED 且无训练。可修复的错误在同一轮消耗预算。性能拒绝保留原 Champion，记录失败模式。当前 Campaign 同一父提交、同一协议的相同失败改动可在训练前被拦截。跨 Campaign 的重复标记发生在归档时。Agent 反思失败不撤销已提交的决策。

## 责任、输入输出与替换范围

| 模块 | 输入 → 产物 | 依赖与可替换边界 |
|---|---|---|
| [Harness / ExperimentManager](../../src/mle_rec/harness.py) | TaskSpec、控制命令、持久状态 → 每轮记录、作业预留和回执、Champion、终态 | Store、Workspace、BudgetManager、下列研究与验证模块。串行、单父单候选。由管理器组装 Agent、Memory、Adapter 和 Policy，常规命令无任意类加载入口。 |
| [ResearchAgent](../../src/mle_rec/agent.py) | 受限上下文、证据 ID、预算 → 提案、L2 补丁、反思或技能草案 | 依赖 Provider 和 [context](../../src/mle_rec/context.py) 校验。增强模式允许弃权，有限空间再验菜单。可换决策逻辑，不能返回门禁、分数或资源授权。 |
| [Provider](../../src/mle_rec/agent.py) | 操作名、投影后的 JSON → 回复对象，远端另有调用回执 | MockProvider、OpenAICompatible、[LocalPolicy](../../src/mle_rec/ablation.py)。协议只有 complete，生产记账还依赖具体类型、reserve、[settings](../../src/mle_rec/llm.py) 与 Campaign 重试逻辑。供应商专用 thinking 参数位于连接器。 |
| [BackboneAdapter](../../src/mle_rec/adapters.py) | TaskSpec、工作副本、作业、权重 → 结构、日志、资源、检查点、指标 | mock/torch 工厂固定。[supervisor](../../src/mle_rec/supervisor.py) 限时，[worker](../../src/mle_rec/worker.py) 分进程执行可信入口。L0 可更换模型、损失、数据和评价函数。EvaluationAdapter 只接受精确指标集与有限值。 |
| [Verification](../../src/mle_rec/verification.py) | 任务与父子快照、[probe](../../src/mle_rec/probe.py)、真实 trials / confirmation → G0–G4、检查证据与错误分类 | 由 Harness 驱动，模型可提供探针样本与 loss，不能自行报 PASS。通用检查外另有受控架构检查。子项 NOT_VERIFIABLE 要保留，整门 PASS 不意味着已排除数据泄漏或证明因果。 |
| [PromotionPolicy](../../src/mle_rec/policy.py) | 资源、冻结方向与阈值、父子同种子指标 → BASELINE / PROMOTED / REJECTED、均值、delta、胜出数 | 纯判定和记录计算。Harness 在确认时预判，再检查门禁、输入、权重并作最终决定。调用 decide 本身不会执行 G4 或写 Champion。 |
| [Memory](../../src/mle_rec/memory.py) | 完成记录 → 事实、假设、解释、失败与语义证据。任务、查询、排除 ID → 有字节上限的投影 | [knowledge 表](../../src/mle_rec/memory.sql) 挂接到 Campaign 连接。检索排序内置，ExternalKnowledge.search 仅管外部资料。可对比检索开关，归档和重复保护始终保留。 |
| [SkillLibrary](../../src/mle_rec/skills.py) | 同范围证据、模板、反证、研究报告 → 版本、事件、状态、只读建议 | [提炼](../../src/mle_rec/distillation.py)、[独立 A/B](../../src/mle_rec/study.py)、Campaign 边界。修订创建新版本。建议只影响上下文，不扩展工具或编辑权限。 |
| [Campaign](../../src/mle_rec/campaign.py) | 目标、阶段、预算、技能模式、前序记录 → 冻结规格、调用账本、停止原因、审查和快照 | 附加于 Harness。控制墙钟、调用、可选 token/成本、连续错误和停滞。真实长程准入与 L2 绑定。结果通过 [campaign_report](../../src/mle_rec/campaign_report.py) 导出。 |
| [StudyRunner](../../src/mle_rec/study_runner.py) | 组别、搜索种子、任务、可选迁移快照和 vault → 冻结批次、独立单元、快照、封存摘要 | [分组](../../configs/studies/ablation.json)、ablation、Harness、study、[heldout](../../src/mle_rec/heldout.py)、[统计](../../src/mle_rec/statistical_analysis.py)。此处组名 G0–G6 与验证门编号无关。真实任务限定指定基准协议。 |
| [Diagnostics](../../src/mle_rec/diagnostics.py) | 训练前缀、manifest、梯度、权重、搜索评分 → 数据画像、曲线、分组统计及计时 | 可信入口显式调用 observer。Harness 按种子登记工件与哈希，[comparison](../../src/mle_rec/comparison.py) 和 ResearchContext 投影。可选，不为确认或终测生成研究提示。 |

## 不能跨越的验证边界

1. **G0** 重算协议、父提交和授权变更，校验保护文件、入口、数据与预算。**G1/G2** 共用一次探针作业，审核结构、损失、梯度、前后向、参数更新与 smoke。Mock 只验证标量契约。
2. **G3** 比较首个相同种子。按 maximize 或 minimize 统一方向后，差值必须严格为正且至少为 `min_delta`。没有首轮优势时可提前拒绝。
3. **G4** 检查完整种子与资源。全体配对均值须严格为正、达到阈值且满足 `min_seed_wins`。多个种子时，追加种子子集均值也须严格为正且达到阈值。配置独立确认文件时还须逐种子回读权重，确认集均值与胜出数也须达标。单种子且无确认文件只能保留基线。确认文件哈希有别并不能证明样本互斥。
4. 原始基线是参考点。后续晋升必须通过 G0–G4。代理预测、诊断、外部参考、Skill 和封存终测都不能替代试验。P6.4 Full 第 9 轮就是均值改善而复验失败的[实际样例](../p64/evidence/README.md)。

## 特定模型和数据假设在哪里

| 位置 | 实际限制 | 对新任务的影响 |
|---|---|---|
| [schemas](../../src/mle_rec/schemas.py)、Harness、Policy | 任务含固定 adapter/provider 枚举、验证划分、单一主指标方向、L0 数值编辑。通用晋升无模型名、数据集名或 MostPop 条件 | 适合相同训练与评价契约的任务。换指标无需改 Policy。torch 不能直接用 mock Provider。 |
| [mutation](../../src/mle_rec/mutation.py)、[architecture](../../src/mle_rec/architecture.py)、[execution](../../src/mle_rec/execution.py)、[prediction](../../src/mle_rec/prediction.py) | L1/L2 要求模块化 SASRec、指定文件和组件、因果及 padding 探针。受控执行复制 Amazon 文件，预测布局固定为 101 个候选 | 这些是包内专用分支，不能复用为任意模型的通用代码变异器。L2 要 Linux CPU 隔离自检，失败无降级。L0/L1 的本地可信执行不提供同等级隔离。 |
| Campaign.initialize | PREFLIGHT / PILOT / FULL 要求 torch、L2、诊断、隔离证明与至少两个种子，逐级核对上游证据 | 普通 L0 任务可以跑 Harness，不能据此宣称已支持其他模型的长程阶段。 |
| ablation.options、StudyRunner.freeze、heldout.score | L0 菜单按文件名枚举，L1 按组件枚举。torch 只接受仓库 backbone 及指定训练评价路径、Amazon 四分协议、CSV 哈希、vault 与固定预测格式 | 换同格式 CSV 可复用准备逻辑。任意数据协议、模型文件和通用终测入口尚未解耦。冻结时可信控制器要核对 vault 哈希，搜索视图不接收终测标签。 |
| DatasetProfiler、EvaluationDiagnostics、context.measurements | 用户从 0 连号、物品从 1 连号、历史去重。评分假设正例在第一列，分组固定 Hit@10 / NDCG@10，上下文压缩分组差值固定 NDCG@10 | 异构任务先关闭诊断，不把这些分组值当作任意指标。通用训练统计可单独复用。 |
| [calibration](../../calibration/)、[dynamics](../../dynamics/)、[pilot_plan](../../acceptance/pilot_plan.py) | 校准、初始化、基线对照与 Pilot 资源预检在独立工具中 | 保留原判定。无需在 Harness 中放宽验证或以校准结果阻塞基础设施。 |

## 归档与版本

- 每个 Campaign 的 `harness.sqlite3` 保存任务、状态、实验与事件，`versions.git` 记录父子源码。相同根目录的 Campaign 共享 `knowledge.sqlite3`。终态记录与记忆写入在同一连接事务中提交。报告是派生物。恢复按阶段、持久化操作与作业回执进行，不提供训练器内部断点续训。
- Harness 的协议哈希覆盖固定输入、完整 TaskSpec 与环境。环境含解释器、包版本和 `src/mle_rec` 顶层全部 Python、SQL 文件。原始模型清单另行核对。CampaignSpec 与 study 对照策略另有摘要。Memory scope 还含原始清单、输入路径及哈希、模型、数据、协议与训练配置，不等同于协议哈希。
- StudyRunner.sources 额外收录根目录 `study_runner.py`、`configs/studies/*.json` 和 `backbone/*.py`，冻结时创建独立 Git。load 比较输入、源码和环境，seal 固定整段历史与胜者。final 核对封存与 vault 后在独立位置输出。可信操作者仍要负责文件权限、数据划分和依赖完整性。
- 旧实验用原环境和源码复现，禁止改库补指纹。新研究使用全新根目录和基线。仅核对历史时优先读取已有报告或脱敏证据，Memory.bind 会挂库并执行建表脚本，report 会重写派生文件。
