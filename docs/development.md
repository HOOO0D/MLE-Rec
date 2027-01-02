# 维护和扩展 MLE-Rec

[回首页](../README.md) · [调用链](architecture.md) · [运行指南](operations.md) · [P28.7 验收依据](p28/handoff-287.md)

## 先区分开发源码、运行副本和证据

| 在哪里 | 放什么 | 修改时注意 |
| --- | --- | --- |
| [experiment.py](../experiment.py) | 工作区统一启动器 | 只负责受信启动、模式和导入来源。不要直接在这里实现科研策略 |
| [src/mle_rec/experiment/](../src/mle_rec/experiment/) | 参数、冻结、配置、分派、执行、授权、封存和输出 | 保留真实与模拟的目录和权限隔离 |
| [src/mle_rec/](../src/mle_rec/) | Agent、决策、工具、记忆、技能、Harness、验证和存储 | 先查职责表。根层的 `campaign.py`、`study_runner.py`、`live_protocol.py`、`verification.py` 仍参与正式执行 |
| [benchmarks/recommendation/](../benchmarks/recommendation/) | 推荐任务的数据契约、模型、研究空间、训练、评价与诊断 | 优先在这里定义推荐系统特有行为 |
| [configs/experiments/](../configs/experiments/) | 可核验的实验配置 | 与配置生成规则、权限、冻结清单一起演进 |
| [tests/](../tests/) 与 [acceptance/](../acceptance/) | 开发回归、协议验收与历史复核 | 部分验收文件也被运行时导入。删除前查静态导入、动态加载与清单 |
| [ops/p25/](../ops/p25/) 与 [ops/p201c/](../ops/p201c/) | 构建、离线验收、历史恢复和受信凭据模块 | 阶段名不表示已废弃。将密钥留在受信边界内 |
| [docs/](./) 与 [archive/](../archive/) | 当前指南、阶段证据、历史复现输入 | 新指南放在当前导航下，历史记录按原版本保留 |
| `runs/` | 每次执行的源码、批次、权重、账本、回执及本地备份 | 仅用原来源复核。不要把运行副本当作开发主线，禁止改写旧批次 |

根目录 [study_runner.py](../study_runner.py) 是底层研究入口，[src/mle_rec/study_runner.py](../src/mle_rec/study_runner.py) 是实现。日常运行走 `experiment.py`。查看完整工程时也会遇到 `mle.py`、历史兼容模块和终测程序，不要沿这些入口尝试当前真实 LIVE-C。

## 需求应落在哪些模块

| 改动 | 首先阅读 | 必须一起检查 |
| --- | --- | --- |
| 科研策略和动作契约 | [researcher.py](../src/mle_rec/agent/researcher.py)、[decision/](../src/mle_rec/decision/)、[actions.py](../src/mle_rec/actions.py) | 提示与响应校验成对变更，保留合法弃权、父代绑定、单一提交和独立预测判断 |
| 模型提供方 | [Provider 接口](../src/mle_rec/agent/interface.py)、[DeepSeek 实现](../src/mle_rec/deepseek.py) | [管理器构造](../src/mle_rec/harness/manager.py)、外发白名单、传输窗口、定价、预留与结算。当前真实模式只允许既定服务 |
| 新工具 | [tools/policy.py](../src/mle_rec/tools/policy.py)、[dispatch.py](../src/mle_rec/tools/dispatch.py)、[projection.py](../src/mle_rec/tools/projection.py) | 明确菜单条件、输入输出、大小、作用域和可引用证据。工具不能自行训练或晋升 |
| 记忆或失败经验 | [memory/](../src/mle_rec/memory/)、[storage.py](../src/mle_rec/storage.py)、[feedback.py](../src/mle_rec/feedback.py) | 保留原始实验编号、父代、测量来源和知识适用范围，测试跨组不可见性与中断恢复 |
| 技能及复用 | [skills/](../src/mle_rec/skills/)、[live_cycle.py](../src/mle_rec/live_cycle.py) | 区分归纳机会、候选生成、独立 A/B、激活、可复用机会与实际采用 |
| 门禁和晋升 | [verification.py](../src/mle_rec/verification.py)、[live_protocol.py](../src/mle_rec/live_protocol.py)、[promotion.py](../src/mle_rec/harness/promotion.py) | 对照真实执行、失败重放和报告复算。禁止通过弱化阈值使新测试通过 |
| 任务与模型 | [推荐适配器](../benchmarks/recommendation/adapter.py)、[通用适配器](../src/mle_rec/adapters.py)、[Worker](../src/mle_rec/worker.py) | 校验输入权限、执行契约、权重格式、独立评价和历史基线 |
| 状态与结果展示 | [presentation.py](../src/mle_rec/experiment/presentation.py)、[v15_report.py](../src/mle_rec/v15_report.py) | 从已核验的账本和封存记录派生，保留报告篡改拒绝与字段脱敏 |

## 示例一　设计记忆对照实验

1. 先预览 `no_memory`、`passive_memory`、`related_memory` 和 `active_memory`。比较 `memory`、`tools.history`、`agent.decision_mode`、`skills` 与 `budget.roles`。已经存在的条件用不同运行名执行即可。
2. 新条件先写明唯一要改变的变量、对照组、评价指标和停止条件。不能把同时开启分阶段决策和技能后的变化全部归因于记忆。
3. [config.profile](../src/mle_rec/experiment/config.py) 根据名称、模式和协议版本构造允许的完整配置。`validate` 比较整体摘要，`attach` 绑定生效参数，`check_lock` 核实冻结锁。随意复制并改动 YAML 里的预算、工具或模型会被拒绝。
4. 如果现有语义已覆盖需求，新增配置仍需纳入新版受审清单。若语义新增，先在所属模块实现并版本化契约，再接入配置生成、赋值、检查、报告和模拟回包。不要另建阶段专用运行脚本。
5. 配套验证见 [配置契约](../tests/test_experiment_config.py)、[冻结与执行](../tests/test_experiment_flow.py)、[权限](../tests/test_experiment_security.py)、[统一入口](../tests/test_unified_entry.py)。至少检查正确配置可执行，错误配置和跨模式恢复会被拒绝。

## 示例二　增加一个 Backbone

按下表从任务层往外检查。现有目录里包含 SASRec 等研究资产，统一 LIVE-C 仍绑定 MovieLens-100K、BPR-MF、CPU。在目录中新建模型文件不会自动获得实验权限。

| 推荐环境中的目录 | 需要明确的约束 |
| --- | --- |
| [datasets](../benchmarks/recommendation/datasets/) 和 [protocols](../benchmarks/recommendation/protocols/) | 公开输入、划分承诺、评价标准、基线和可复现种子 |
| [backbones](../benchmarks/recommendation/backbones/) | 模型定义、可变参数、初始化和权重契约 |
| [interventions](../benchmarks/recommendation/interventions/) | 在 [space.py](../benchmarks/recommendation/interventions/space.py) 等模块声明允许的变化，校验单项修改、范围和父代继承 |
| [training](../benchmarks/recommendation/training/) | 训练作业只能使用授权训练输入，输出可核验的权重及资源回执 |
| [evaluation](../benchmarks/recommendation/evaluation/) | 独立装载权重并评价，分开 Search 与 Confirm。不得开放真实 Test |
| [diagnostics](../benchmarks/recommendation/diagnostics/) | 区分内部测量和允许交付给 Agent 的摘要，绑定实际候选与种子 |

源码树通过 [experiment/__init__.py](../src/mle_rec/experiment/__init__.py) 解析 `mle_rec.experiment.recommendation`。不要在 `src/` 再维护一份 Benchmark 实现。框架仍有 P7 专用检查和受信加载约束。新模型还要同步确认任务解析、Worker 入口、源码清单、验证协议及 [推荐测试](../tests/test_recommendation.py)。首次接入先做固定基线和拒绝路径测试，再讨论开放研究动作。

## 交付前检查

1. **保留基准**　记录运行版本、变更前摘要和差异，备份将改动的文件。排除凭据、数据和终测内容。保持历史清单与回执原样。
2. **先做针对性验证**　从仓库根执行。需要覆盖整组时去掉文件名或 `--layer` 参数。内存有限时顺序运行。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p25/accept.py --layer unit
& $py -I -B -S ops/p25/accept.py tests/test_experiment_config.py
```

3. **更新受信版本**　当前 [release.py](../ops/p25/release.py) 验证 [P28.7 清单](p28/core-287.json)，启动器另行校验构建器。受管源码修改后旧校验失败是预期保护。发布新候选时应保留旧版差异恢复能力，创建新清单及 PIN，同步启动器、相关测试和必要的运行时源码索引。不要改写旧清单或关闭校验。仅更新当前非受管文档时无需改动科研核心 PIN。
4. **核验独立性**　以下命令使用新的输出目录。核心导出物不含顶层 `experiment.py`，独立验证要求精确文件集合。需要演练统一入口时，应先完成精确核验，再在单独的工作副本中配套使用同版入口。

```powershell
$export = 'runs/export-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $py -I -B -S ops/p25/release.py --output $export
& $py -I -B -S ops/p25/release.py --verify $export
```

5. **核对回归证据**　五层为 `unit`、`integration`、`regression`、`security`、`e2e`。每次在 `runs/qa-*/` 保存 `events.jsonl` 和 `results.xml`。按测试编号核对 setup、call、teardown，保留失败和复测记录。涉及训练时比较同输入、同种子的权重张量和开发指标。涉及策略时比较实际可见证据、动作、拒绝原因及后续复用，单独记录引用顺序差异。

对于真实实验，工程验证通过后仍需按[运行指南](operations.md)核价、冻结、审批并落实隔离。
