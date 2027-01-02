# P28.1 重构前基线

开发基线为 `main` 的 `e4fab6de9006221955c7df9aad68072fad464c1a`。备份前 Git 暂存、未暂存、未跟踪差异均为空。此提交晚于 [P27.5 报告](../p27/handoff-275.md) 中记录的运行时 HEAD，两个版本的核心身份通过文件摘要核对。此次只做备份、分析、复核与已确认临时文件清理。没有改动执行逻辑。

## 从哪里读真实运行

以 [P27.5 登记](../p27/protocol-275.json) 的 `LIVE-C_17` 为例。实际导入的是 `runs/v275-1230/source` 的冻结副本，下表链接到当前开发树的对应源码。批次控制器只在本机运行根中。请勿重启历史批次。

| 环节 | 入口及调用关系 | 要保持的行为 |
| --- | --- | --- |
| 配置和冻结 | [intent_review](../../configs/experiments/intent_review.yaml) → [实验配置](../../src/mle_rec/experiment/config.py) → [live_protocol.freeze_batch](../../src/mle_rec/live_protocol.py) → [v15.persist](../../src/mle_rec/v15.py#L193) | 冻结源码、协议、预算、日期与批次。运行时重新校验配置。 |
| 控制与基线 | `runs/v275-1230/control/live_c.py:179` → [live_a.execute](../../ops/p201c/live_a.py) → [run_cell](../../src/mle_rec/study_runner.py#L231) | 执行 baseline-only，核对三种子、初始 Champion 和零调用，随后才注入凭据。控制器第 216 行从 READY 恢复。 |
| 调度 | [v15.execute](../../src/mle_rec/v15.py#L428) → [live_protocol.resolve](../../src/mle_rec/live_protocol.py#L135) → [v15._execute](../../src/mle_rec/v15.py#L444) → [Harness.run](../../src/mle_rec/harness.py#L952) | 检查批次、日期、恢复状态、授权作用域和技能边界。带 runtime 的分支交给 live_protocol 解析。 |
| 单轮与调用 | [advance](../../src/mle_rec/harness.py#L493) → [actions.advance](../../src/mle_rec/actions.py#L375) → [campaign.invoke](../../src/mle_rec/campaign.py) → [ResearchAgent](../../src/mle_rec/agent.py#L326) → [DeepSeek.complete](../../src/mle_rec/deepseek.py#L282) | 同一 Agent 获取信息、核对事实、提交设计。调用前 [预留](../../src/mle_rec/experiment/control.py)，[限制外发](../../src/mle_rec/egress.py)，按操作记入 [账本](../../src/mle_rec/live_budget.py)。保留未知请求暂停与零自动重试。 |
| 干预与执行 | [研究空间](../../benchmarks/recommendation/interventions/space.py) → [意图检查](../../src/mle_rec/decision/intent.py) → [适配器](../../src/mle_rec/adapters.py) → [任务绑定](../../src/mle_rec/experiment/jobs.py) → [监督进程](../../src/mle_rec/supervisor.py) → [Worker](../../src/mle_rec/worker.py) | 单父代、最多一个候选、允许弃权。按任务绑定种子、源码和数据权限。 |
| 训练与裁决 | [训练](../../backbone/train.py) → [独立评价](../../benchmark_p7/evaluate.py) → [门禁](../../src/mle_rec/verification.py) 与 [晋升策略](../../src/mle_rec/policy.py#L41) | 三种子 Search 和有条件的独立 Confirm。依据已解析任务确认评价入口为 `benchmark_p7/evaluate.py`。预测是否成立与晋升分开判定。 |
| 反思与经验 | [反思调用](../../src/mle_rec/harness.py#L483) → [科研轨迹](../../src/mle_rec/research_trace.py) → [Memory](../../src/mle_rec/memory.py) 与 [经验证据](../../src/mle_rec/knowledge/experience.py) | 保留证据来源、父代和预期。归纳窗口为第 3、5、6 轮。 |
| 技能与结束 | [归纳](../../src/mle_rec/learned.py) → [边界判断](../../src/mle_rec/study_runner.py#L191) → [独立验证](../../src/mle_rec/live_cycle.py)，随后 [seal](../../src/mle_rec/study_runner.py#L293) → [closure](../../src/mle_rec/v15.py#L492) | 验证分支按条件触发。末轮完成后仍检查边界，恢复不得多跑一轮。封存与复核单独执行。 |

P27.5 本次仅离线复核。按原交接流程验证两个控制器摘要，运行 `sealed_review()`，与 [原脱敏结果](../p27/results-275.json) 逐字段相等。包括基线和六轮记录，Champion 为第 5 轮。历史批次没有生成技能候选，独立 A/B 属于未走到的条件分支。历史 24 次请求不计入本次。

## 依赖和拆分风险

[依赖清单](dependencies.csv) 每个模块一行。来源为备份中的 src、benchmarks、backbone、benchmark_p7、acceptance、ops、根目录 Python 入口和两份 P27.5 控制器，共 187 个模块。排除 tests 和历史归档树。按 Python AST 解析绝对与相对导入，按 [包配置](../../pyproject.toml) 映射 recommendation，按启动目录识别 Worker 和控制器的同级导入。测试、动态加载、文件名调用、子进程、摘要和文档引用需另查，不能根据入度为零删除文件。

- `module_imports` 和 `function_imports` 分列函数外与函数内的显式导入，值为目标模块名加 `@行号`。包含条件导入。入度和出度按不同模块去重。1,092 条来源位置对应 966 条有向边。
- 使用 [P25 的强连通分量算法](../../ops/p25/dependencies.py) 复核。仅函数外的 632 条边未形成多模块环。纳入函数内导入后有两组相互可达的模块，规模分别为 54 和 2。后者是 mutation 和 schemas。该图衡量静态耦合，不代表每条分支都会在一次运行中触发。

| 模块 | 行数 | 直接导入方 | 直接依赖 |
| --- | ---: | ---: | ---: |
| v15 | 594 | 24 | 40 |
| harness | 1064 | 26 | 44 |
| study_runner | 316 | 37 | 17 |
| actions | 442 | 23 | 24 |
| live_protocol | 475 | 10 | 25 |
| live_cycle | 512 | 18 | 23 |
| paired_cycle | 691 | 8 | 25 |

1. StudyRunner 在加载、执行、封存阶段分别调用 v15.verify、execute、closure。v15 又调用 StudyRunner 的目录、快照和技能边界接口。P28.2 先保留旧导入路径及 `p7-v15` 序列化标识，按职责迁移实现。先核对各分支输入和输出，再收窄入口。
2. Harness、p7_integrity、live_cycle、paired_cycle 与 v15 的授权、任务解析相连。拆分需要覆盖从零启动、基线后恢复、未知请求暂停、末轮归纳、封存复核，保持预留和裁决各有唯一所有者。
3. ablation、decision.replies、experiment.config、experiment.jobs、observations、p7_integrity、v15 直接导入推荐环境。反向仍有 scoring、sampling 等框架依赖。Worker 按路径动态加载，移动模型、训练和评价文件前要核查 [P7 路径校验](../../benchmarks/recommendation/protocols/p7.py) 与冻结清单。

## 本地备份与恢复验收

备份目录 `runs/p281-e4fab6d/` 受 Git 忽略。两个 ZIP 在本机，路径相对于仓库根。备份覆盖源文件、配置、测试、文档、已受管归档和公开模板。未包含 .git、工作区凭据、开发数据、实验数据库及权重。历史实验原件仍需保留。

| 文件 | 项数 | SHA-256 |
| --- | ---: | --- |
| development.zip | 990 | `0cc3d3ef9642e42a94cb4ba1723652f79c9ea3bf9b8bb68ef91878d3b5fad2b3` |
| control-275.zip | 2 | `cfb298e0bd8b5a991624f8cef0a4020e47156b8b85b0364c49f3fdb680793e20` |

恢复时先核对 ZIP 摘要，再解压到工作区内全新空目录，保留相对路径。不要覆盖工作树或历史批次。此次实际临时解压并核对 ZIP 完整性、路径集合和 992 项原始字节。恢复副本中 `experiment.py check`、`experiment.py plan --experiment intent_review` 均退出 0。核心 203 项加清单和构建器共 205 项。两个摘要均与 P27.5 登记一致。

## 清理边界

清理前 runs 有 448 个一级条目。只移除已检查的旧 pytest 临时产物及空目录。核对受管源码、文档和配置中的引用，排除仅作目录枚举的 archive/runs.md，要求顶层均为测试用例目录，检查路径、链接、保护标记和文件数。另清除根目录的 pytest 自动缓存。保留原归档索引作为历史快照。

删除 13 个旧 pytest 目录，共 20,887 个文件，逻辑大小 60,774,206 字节。另移除空目录 `qa-80c9dc61`。新增一个本地备份目录，清理后 runs 有 435 个一级条目。

```text
p4-1797319038664   pytest-1797313865197   pytest-1797313996773
pytest-1797314616310   pytest-1797314715037   pytest-1797314869180
pytest-1797315024572   t-4f52c9b   t1797316687888   t1797316964992
t1797317113707   t1797317373349   t22efe836
```

其余目录尚未逐个证明可删除。保留原始实验及失败回执、冻结源码、备份、用户演示、验收报告和用途未确认的条目。P27.5 控制器还绑定 `runs/v273-1230/C`、`ops/p201c` 和 archive/legacy 中的历史文件。后续清理须区分启动依赖、离线复核依赖和临时产物。此步未启动 P28.2。
