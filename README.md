# MLE-Rec

MLE-Rec 研究单个 Research Agent 如何提出假设、使用证据、设计实验，并从成功和失败中积累经验。推荐系统是当前实验环境。Agent 可以多次调用模型和工具，每轮只有一个明确父代，最多提交一个正式候选，也可以主动弃权。Harness 独立执行训练、评价、预算控制与晋升裁决。

[首次运行与安装](docs/p25/start-259.md) · [看懂结果](docs/p25/results-259.md) · [架构与生命周期](docs/p25/design-259.md) · [P25 整合验收](docs/p25/handoff-259.md)

## 第一次运行

使用完整开发仓，在 Windows PowerShell 中执行。已有指定环境时无需安装项目、配置 API Key 或下载数据。运行期间请为 CPU 训练和独立评价预留数分钟。

```powershell
Set-Location -LiteralPath 'E:\AI\MLE-Rec'
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
& $py -I -B -S experiment.py plan --experiment memory_with_skill
& $py -I -B -S experiment.py run --name first --experiment memory_with_skill
& $py -I -B -S experiment.py results --name first
```

**这是离线工程演示。** 演示使用合成数据和预设模型回包，实际执行 CPU 训练和独立开发评价。成功后看 `runs/demo-first/report/development.json`。重复运行请换新名称。要先看基线，给 `run` 添加 `--baseline-only`，再用同名的 `status` 和 `continue`。墙钟从基线开始计时。

| 想做的事 | 入口 |
| --- | --- |
| 核验依赖、预览条件 | `experiment.py check`、`experiment.py plan` |
| 从五种受审配置中选择 | [实验配置目录](configs/experiments/) · [条件说明](docs/p25/start-259.md) |
| 跑实验、查余额、核对报告 | `experiment.py run`、`status`、`continue`、`results` |
| 理解正式冻结与执行 | [StudyRunner](study_runner.py) · [冻结协议](docs/p25/guide-257.md) |
| 执行离线验收 | `& $py -I -B -S ops/p25/accept.py`，可追加 `--layer unit` 等标记 |
| 恢复历史源码和候选 | [历史归档](archive/README.md) · [P25.8 交接](docs/p25/handoff-258.md) |

`experiment.py` 仅开放离线流程。真实运行仍需执行日核价、独立批次、受信凭据注入和明确授权。开发阶段不访问真实 Test。不要拿历史实验批准或旧价格配置启动新批次。

## 从哪里读代码

![MLE-Rec 系统架构与权限边界](docs/p25/architecture-259.svg)

- [决策契约](src/mle_rec/decision/) 和 [知识接口](src/mle_rec/knowledge/) 管理同一个 Agent 的多阶段决策、取证、历史与技能交付。
- [Harness](src/mle_rec/harness.py) 和 [实验控制](src/mle_rec/experiment/) 管理调用预算、独立作业和门禁。[推荐环境](benchmarks/recommendation/) 声明任务契约和干预权限。
- [单 Agent 科研生命周期图](docs/p25/lifecycle-259.svg) 展示多次调用、候选、弃权、反思和独立技能验证。
- [测试](tests/) 分为 unit、integration、regression、security 和 e2e 五层。验收应保留失败和复测记录。

## 版本与历史

当前用户入口为 P25.9。科研核心沿用 P25.7 的 194 文件版本，P25.8 归档保留历史源树。原始 P25.7 独立导出不包含新增的用户入口。

[早期里程碑和旧版命令](docs/p25/legacy-entry.md) · [P24 实验](docs/p24/handoff.md) · [P25.4](docs/p25/handoff-254.md) · [P25.7](docs/p25/handoff-257.md) · [运行目录分类](archive/runs.md)
