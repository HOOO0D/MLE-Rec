# P28.5 单 Agent 的决策、记忆、工具与技能

本阶段重新划分代码职责，沿用 [P28.4 的 Harness](handoff-284.md)。研究空间、门禁、调用预算、检索权限、归纳窗口和独立验证标准保持原样。没有增加 Agent，也没有变更数据库结构。

## 顺着一次决策读源码

| 顺序 | 阅读入口 | 在哪里检查边界 |
| --- | --- | --- |
| 1 | [manager](../../src/mle_rec/harness/manager.py) → [ResearchAgent](../../src/mle_rec/agent/researcher.py) | 同一研究者通过 [Provider 协议](../../src/mle_rec/agent/interface.py) 请求决策。离线回包和旧兼容传输分别在 [offline](../../src/mle_rec/agent/offline.py)、[compatible](../../src/mle_rec/agent/compatible.py)。正式 DeepSeek 仍用 [deepseek](../../src/mle_rec/deepseek.py)、[egress](../../src/mle_rec/egress.py) 和原有预留与结算。 |
| 2 | [proposal](../../src/mle_rec/harness/proposal.py) → [actions](../../src/mle_rec/actions.py) → [decision](../../src/mle_rec/decision/) | 每次推进只处理一个有预算的动作。按协议取得证据、核实事实，再提交单个方案或合法弃权。动作版本常量和提交校验保留在原入口。 |
| 3 | [policy](../../src/mle_rec/tools/policy.py) → [dispatch](../../src/mle_rec/tools/dispatch.py) → [local](../../src/mle_rec/tools/local.py) 或 [external](../../src/mle_rec/tools/external.py) → [projection](../../src/mle_rec/tools/projection.py) | 先按实验组和剩余预算检查菜单，再执行获准工具。结果受单项字节和整体上下文限制。工具执行记录和实际交付证据分别计量。 |
| 4 | [scope](../../src/mle_rec/memory/scope.py)、[history](../../src/mle_rec/memory/history.py) → [retrieval](../../src/mle_rec/memory/retrieval.py) 与 [index](../../src/mle_rec/memory/index.py) | 历史目录与主动检索各自检查可见范围。向量索引只参与排序。默认检索见 [defaults](../../src/mle_rec/memory/defaults.py)，历史事实、预测与解释的绑定见 [experience](../../src/mle_rec/memory/experience.py)。 |
| 5 | [Harness 状态机](../../src/mle_rec/harness/state.py) → [反思](../../src/mle_rec/harness/reflection.py) → [store](../../src/mle_rec/memory/store.py) 和 [archive](../../src/mle_rec/memory/archive.py) | 训练、评价和晋升裁决由 Harness 管理。完成时以原 SQLite 事务归档，复用 [episodes](../../src/mle_rec/memory/episodes.py) 的统一字段投影。 |
| 6 | [lifecycle](../../src/mle_rec/skills/lifecycle.py) → [evidence](../../src/mle_rec/skills/evidence.py) → [contract](../../src/mle_rec/skills/contract.py) 和 [induction](../../src/mle_rec/skills/induction.py) | 先核对窗口、已用名额和同一父代下的配对证据。保留主动放弃和证据不足。旧模板流程见 [distillation](../../src/mle_rec/skills/distillation.py)。 |
| 7 | [live_cycle](../../src/mle_rec/live_cycle.py)、[paired_cycle](../../src/mle_rec/paired_cycle.py) → [library](../../src/mle_rec/skills/library.py) | 候选技能经独立 A/B 验证再裁决。激活仍检查验证状态、报告、留出种子及内容绑定。 |

## 兼容与恢复

`mle_rec.agent`、`mle_rec.memory`、`mle_rec.skills` 已由单文件变为包。原公开类名仍可导入。`knowledge/*`、`retrieval.py`、`learned.py`、`distillation.py` 只转出旧接口。修改实现或替换测试依赖时，应直接定位到上表对应模块。原 `memory.sql` 继续由包内的 Memory 加载。历史批次仍应使用原冻结源码。

迁移前备份 `runs/t285/before.zip` 含 1,031 个开发文件，已回读。SHA-256 为 `d7c246864afd51591e319e79c9e8c037d60d3baa31afa5a6941fab247f659426`。

- [核心清单](core-285.json) 对应独立导出 `runs/t285/core`，共 270 个文件，PIN 为 `cfe4c6f85446ede12b4db1b6911eb0ef111b9ed3fd0337c2a367c9ec79c37b85`。
- [差异归档](p284-originals.zip) 含 43 个旧文件，包括原构建器。由新版本恢复的 `runs/t285/prior` 与 `runs/t284/core` 的 240 个文件逐字节一致。再次恢复应指定全新目录。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
& $py -I -B -S ops/p25/release.py --verify runs/t285/core
& $py -I -B -S runs/t285/prior/ops/p25/release.py --verify runs/t285/prior
& $py -I -B -S ops/p25/accept.py tests/test_research_modules.py tests/test_experience.py
```

## 离线验收

| 回执 | 覆盖范围 | 通过 |
| --- | --- | ---: |
| `runs/qa-9497498c` | 新模块接口、工具权限、历史隔离、证据与意图、协议和调用预算 | 341 |
| `runs/qa-74d561a1` | 入口、导出、历史重建和篡改拒绝 | 33 |
| `runs/qa-62f75902` | Memory、LLM、Campaign、上下文、检索与技能流程 | 145 |
| `runs/qa-89dde945` | 请求状态未知、已结算操作恢复、末轮技能归纳和独立验证恢复 | 4 |
| `runs/qa-addcd6be` | 配置冻结、实验调度、模拟闭环、验证分支和快照 | 103 |
| `runs/qa-f79cf475` | 主动查询指定历史实验、未交付证据不可引用、非法响应暂停、Harness 边界 | 12 |

共 638 个不同的测试编号。每项 setup、call、teardown 均通过，与各组 XML 一致。迁移前的 66 项不重复计入。首次回归 `runs/qa-8d7e6f11` 有 340 项通过、1 项失败。历史隔离测试在兼容模块替换了已迁出的内部依赖 `scope_of`。将测试替身指向 `memory.history` 后重跑整组，保留跨批次拒绝和同批次允许两项断言。

## 与 P28.4 的行为对照

[对照记录](parity-285.json) 使用同一 `intent_review` 离线夹具。旧回执为 `runs/qa-42c7b568`，新回执为 `runs/qa-89dde945`。两次冻结的框架、推荐环境与 StudyRunner 源码分别匹配各自版本清单。模拟传输使用固定回复，训练和独立评价运行在 CPU 上。

- 主线基线和六轮的 251 条事件按实验、阶段和动作顺序逐项一致。前三轮各提交一个候选，均在 G4 被拒绝，后三轮合法弃权。两版的门禁状态、预测审计、反思和技能归纳输出一致。
- 基线和前三轮共 12 对检查点。逐一核实各自登记的文件摘要，再比较 24 对张量数据及 36 个 Search 数值，均相同。文件整体摘要随运行变化。逐项检查序列化内容后，差异限于提交、父代和协议标识，以及序列化标识。
- 比较引用时，先将本轮动作 ID 解析为实际交付的工具和历史实验编号。第 3 轮新颖性检查中，旧版依次列出第 1、2 轮，新版依次列出第 2、1 轮。模拟回复按证据目录顺序追加编号。引用集合相同，报告保留顺序差异。此对照无法推断真实模型是否受顺序影响。
- 第 3、5 轮放弃归纳，第 6 轮以第 2、3 轮证据形成一个候选技能。在验证预留后和 A 分支完成后分别中断，恢复后归纳操作合计一次。主线模拟调用 33 次，A、B 各 12 次。每个分支的三轮决策都与旧版对应分支一致。验证报告均已发布，裁决均为 `REJECTED`，没有激活技能或启动第 7 轮。

本阶段只做针对性离线回归。真实 API 调用 0 次，费用 0 元。没有读取凭据、真实 Test 或终测保管区。未开展全库回归、真实模型实验或操作系统级隔离验收。这里的结果用于核对框架行为，不能证明真实 Agent 的科研能力或技能效果。

止于 P28.5。下一阶段 P28.6 可在上述导入接口、版本恢复、传输隔离和行为对照通过的基础上整合真实与模拟运行入口。
