# MLE-Rec

MLE-Rec 研究单个 Research Agent 如何提出假设、使用证据、设计实验，并从成功和失败中积累经验。推荐系统是当前实验环境。Agent 可以多次调用模型和工具，每轮只有一个明确父代，最多提交一个正式候选，也可以主动弃权。Harness 独立执行训练、评价、预算控制与晋升裁决。

| 你的目标 | 从这里开始 |
| --- | --- |
| 先跑通一次，再看每轮做了什么 | [运行与结果指南](docs/operations.md) |
| 理解真实调用链和权限边界 | [架构图、生命周期与源码阅读顺序](docs/architecture.md) |
| 修改配置、科研策略、工具或 Backbone | [目录职责与开发规范](docs/development.md) |
| 复核重构结果 | [P28.7 工程验收](docs/p28/handoff-287.md) · [P28.8 文档验证](docs/p28/handoff-288.md) |

## 第一次运行

使用完整开发仓，在 Windows PowerShell 中执行。已有指定环境时无需安装项目、配置 API Key 或下载数据。首次配置机器可先看[环境准备](docs/operations.md)。请为 CPU 训练和独立评价预留数分钟。

```powershell
Set-Location -LiteralPath 'E:\AI\MLE-Rec'
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
$id = 'first-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $py -I -B -S experiment.py plan --experiment intent_review
& $py -I -B -S experiment.py run --name $id --experiment intent_review
& $py -I -B -S experiment.py results --name $id
```

**这是离线工程演示。** 演示使用合成数据和预设模型回包，实际执行 CPU 训练和独立开发评价。成功后从输出的 `report` 路径打开开发报告。想逐步检查基线、剩余预算和断点恢复，请按[分步示例](docs/operations.md)操作。墙钟从基线开始计时。

| 想做的事 | 入口 |
| --- | --- |
| 核验依赖、预览条件 | `experiment.py check`、`experiment.py plan` |
| 从七种受审配置中选择 | [实验配置目录](configs/experiments/) · [条件说明](docs/operations.md) |
| 分步运行、恢复、核对报告 | `experiment.py freeze`、`baseline`、`resume`、`status`、`seal`、`results` |
| 理解正式冻结与执行 | [冻结与加载](src/mle_rec/experiment/batch.py) · [StudyRunner](src/mle_rec/study_runner.py) |
| 执行离线验收 | `& $py -I -B -S ops/p25/accept.py`，可追加 `--layer unit` 等标记 |
| 恢复历史源码和候选 | [历史归档](archive/README.md) · [P25.8 交接](docs/p25/handoff-258.md) |

`experiment.py` 默认离线。只有显式加 `--live` 才会选择独立的真实运行目录。真实冻结要求执行日核价，执行还要求批次批准和外部控制确认。查看状态或结果无需授权联网。[运行指南](docs/operations.md)列出真实执行模板与异常恢复步骤。开发阶段不访问真实 Test。

## 科研记忆与技能审查

[skill_review](configs/experiments/skill_review.yaml) 是可选的 P27 协议。使用 `experiment.py plan --experiment skill_review` 预览。用上面的 `run` 命令时，改用新名称和这个配置即可。它要求 Agent 明确指出失败经验来自哪些历史轮次，在第 3、5、6 轮提供归纳机会。最多生成一次，独立验证标准与总预算不变。末轮生成没有后续复用机会。默认 `memory_with_skill` 仍使用第 3、5 轮。

[intent_review](configs/experiments/intent_review.yaml) 是 P27.4 的可选协议。Agent 单独声明实验变量和取值，Harness 核对实际动作和候选测量。负经验的变量与测量仅从引用的历史轮次生成。预览使用 `experiment.py plan --experiment intent_review`。已冻结的旧配置继续使用原契约。

[P27.4 契约与离线回放](docs/p27/handoff-274.md) · [P27.3 真实实验](docs/p27/handoff-273.md) · [审计与验收](docs/p27/handoff.md) · [历史证据核对](docs/p27/history.json) · [P26 真实实验](docs/p26/handoff.md)

## 从哪里读代码

![MLE-Rec 系统架构与权限边界](docs/architecture.svg)

- 先读 [experiment.py](experiment.py) 的 `main`，沿 [launch.execute](src/mle_rec/experiment/launch.py)、[study_runner.run_cell](src/mle_rec/study_runner.py)、[experiment.runner.execute](src/mle_rec/experiment/runner.py) 进入 Harness。见[完整调用链与生命周期图](docs/architecture.md)。`v15.py` 仅保留兼容导入。
- [ResearchAgent](src/mle_rec/agent/researcher.py) 使用[决策契约](src/mle_rec/decision/)分阶段决策。[动作调度](src/mle_rec/actions.py)连接[工具权限与执行](src/mle_rec/tools/)、[历史记忆](src/mle_rec/memory/)和[技能归纳与管理](src/mle_rec/skills/)。[P28.5 模块说明](docs/p28/handoff-285.md)给出阅读顺序、旧接口和验证记录。
- [Harness 入口](src/mle_rec/harness/controller.py) 负责锁和生命周期。[回合状态机](src/mle_rec/harness/state.py) 连接 [预算](src/mle_rec/harness/budget.py)、[独立作业](src/mle_rec/harness/jobs.py) 和 [晋升裁决](src/mle_rec/harness/promotion.py)。[P28.4 模块说明](docs/p28/handoff-284.md) 给出调用顺序、恢复边界和新旧行为对照。
- 推荐系统的代码从 [adapter.py](benchmarks/recommendation/adapter.py) 开始读，依次查看 [研究空间](benchmarks/recommendation/interventions/space.py)、[训练](benchmarks/recommendation/training/train.py) 和 [独立评价](benchmarks/recommendation/evaluation/evaluate.py)。[P28.3 迁移说明](docs/p28/handoff-283.md) 列出新旧路径、权限和基线对照。
- [测试](tests/) 分为 unit、integration、regression、security 和 e2e 五层。验收应保留失败和复测记录。

## 版本与历史

当前核心导出含 284 个文件，使用 [P28.7 清单](docs/p28/core-287.json)。[工程验收](docs/p28/handoff-287.md) 记录了独立重建、历史行为对照和离线回归结果。执行 `ops/p25/release.py` 时，按下表选择版本并指定全新的输出目录。P25.8 归档保留早期源码。

| 参数 | 恢复的源码 |
| --- | --- |
| `--p286` | [P28.6，282 个文件](docs/p28/core-286.json)，含统一实验入口的执行模块 |
| `--p285` | [P28.5，270 个文件](docs/p28/core-285.json)，含整合后的 Agent、Memory、Tool 和 Skill |
| `--p284` | [P28.4，240 个文件](docs/p28/core-284.json)，含原版 `agent.py`、`memory.py`、`skills.py` |
| `--p283` | [P28.3，223 个文件](docs/p28/core-283.json)，含原版 `harness.py` |
| `--p282` | [P28.2，216 个文件](docs/p28/core-282.json)，含 `backbone/` 和 `benchmark_p7/` |
| `--p274` | [P27.5 真实实验](docs/p27/handoff-275.md)使用的 [205 文件版本](docs/p27/core-274.json) |
| `--p272` | [P27.3，200 个文件](docs/p27/core.json) |
| `--p257` | P25.7，194 个文件 |

[早期里程碑和旧版命令](docs/p25/legacy-entry.md) · [P24 实验](docs/p24/handoff.md) · [P25.4](docs/p25/handoff-254.md) · [P25.7](docs/p25/handoff-257.md) · [P25 架构](docs/p25/design-259.md) · [P28.6 入口](docs/p28/entry-286.md) · [运行目录分类](archive/runs.md)
