# P25.9 开发入口与整合验收

2026-12-29 至 30 日，Windows PowerShell，开发树 HEAD 为 `6b901ccad6696943c52b076ff59284ba95245d6d`。工作区包含前序未提交的改动。仅凭这个提交号无法重建完整开发树。

[首页](../../README.md) · [安装与运行](start-259.md) · [逐轮分析](results-259.md) · [架构与生命周期](design-259.md) · [验收索引](regression-259.json)

## 本次交付

- [experiment.py](../../experiment.py) 统一离线入口。用 `check` 校验环境，`plan` 预览五种配置，`run` 新建实验，`status` 查看计量，`continue` 续跑未开始决策的基线，`results` 核验封存结果。已有同名目录拒绝覆盖。
- 新用户可按[安装指南](start-259.md)使用现有环境或准备本地 wheel，按[分析指南](results-259.md)区分候选、Champion、证据和技能裁决。原首页的历史信息见[旧版说明](legacy-entry.md)。
- [系统架构图](architecture-259.svg) 标明决策、数据与执行边界。[单 Agent 生命周期图](lifecycle-259.svg) 展开多次调用、候选与弃权分支、跨轮反馈和技能验证。
- [离线验收入口](../../ops/p25/accept.py) 保存逐项结果。[新增测试](../../tests/test_experiment_entry.py) 覆盖配置一致性、非法参数、路径越界、基线续跑、拒绝重复执行和篡改报告。
- P25.7 科研核心原样保留，仍由 StudyRunner 和 Harness 管理预算、门禁、独立开发评价、技能验证和恢复。演示复用版本化的模拟响应，因此需要核心包中的测试夹具和 pytest。真实研究仍走原受信入口。

## 测试结论与统计口径

本轮离线验收按 pytest 节点编号合并。再次从当前源码收集的编号和所属层级与原清单逐一相同。833 个不同节点均有通过记录，含 12 个新入口测试。没有把中断前只完成 setup 的节点计为通过。这个结论来自分批执行，不能据此断言整套测试曾在单个进程中一次通过。

| 层级 | 收集 | 通过 |
| --- | ---: | ---: |
| unit | 34 | 34 |
| integration | 271 | 271 |
| regression | 183 | 183 |
| security | 295 | 295 |
| e2e | 50 | 50 |

本机 `runs/t259/layers.json` 记录收集清单，`runs/t259/accepted.json` 逐项指向采信的回执组。[验收索引](regression-259.json) 记录文件摘要和各组贡献。JUnit 只计不含失败、错误或跳过的测试。事件回执要求同一进程内同一节点的 setup、call、teardown 依次全部通过。不同进程中的半项记录不能拼接。

早期并行验收出现 OpenBLAS、内存及 Git 子进程错误。两份早期 JUnit 共 12 项，其中 7 项失败，原回执保留。部分异常直接报告 MemoryError，其他异常的独立原因尚未逐一证实。降低并发后，对未完成或未通过的节点使用新目录复测，沿用原断言。最后补跑两组分别通过 6 项和 5 项，JUnit 和逐项事件一致。测试重跑均为离线操作。模型自动重试仍为 0。

## 两次端到端演示

| 实际运行目录 | 配置与启动方式 | 轮数 | 模拟调用 | 测量 / 弃权 | Search 增益 |
| --- | --- | ---: | ---: | ---: | ---: |
| `runs/demo-p259-b` | memory_with_skill，基线后续跑 | 6 | 30 | 3 / 3 | 0 |
| `runs/t259/checkout/runs/demo-review` | active_memory，独立副本一次运行 | 6 | 11 | 3 / 3 | 0 |

两份报告均已封存并复核。两次均在合成开发分片上执行真实 CPU 训练和独立评价，模型回包按脚本生成。两组基线均完成独立 Confirm。技能组的三个候选都未通过 G4 的 Search 条件。主动记忆组第 3 轮修改负采样指数，三个种子的 Search 平均 NDCG@10 从 0.216040847 升到 0.217453521，配对差值为 +0.001412674，进入独立 Confirm 后仍未晋升。查看 `trajectory` 的 `cost.confirmation_evaluations` 累计计数可核实该轮由 3 增至 6。分析时将候选改进、获得复核资格和最终晋升分别统计。技能组第 3 轮申请归纳，配对证据不兼容，未产生候选技能，未启动独立 A/B。主动记忆组各执行一次 memory 和 recall。上述 41 次模拟调用只统计表内两次演示。整个 P25.9 的真实模型请求为 0 次，实际费用为 0 元。

初次演示 `runs/demo-p259-a` 暴露基线阶段未注册模拟传输的问题。入口已为基线注册拒绝一切模型请求的回调，保留失败目录。第二次演示在续跑时遇到 Git 子进程启动异常。核实仍为 READY 且无决策后继续同一基线，未重置墙钟。任意半轮恢复仍由底层测试覆盖，演示入口只接受未开始决策的基线。

## 怎样复核

在仓根执行，优先串行运行。全量验收会实际训练多个合成任务，耗时明显长于单次演示。若只看入口，可改用最后一行的限定命令。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p25/release.py
& $py -I -B -S ops/p25/archive.py
& $py -I -B -S experiment.py check
& $py -I -B -S ops/p25/accept.py
# & $py -I -B -S ops/p25/accept.py tests/test_experiment_entry.py
```

独立复现时先导出并严格核验核心，再复制到新的演示目录，补入用户入口。以下命令仅用于全新目录，较短的目录名能减少 Windows 长路径问题。不要把新文件放入严格核验的原始导出。

```powershell
$base = 'runs/p259-check'
if (Test-Path -LiteralPath $base) { throw '请换一个未使用的目录' }
& $py -I -B -S ops/p25/release.py --output "$base/core"
if ($LASTEXITCODE -ne 0) { throw '导出失败' }
& $py -I -B -S ops/p25/release.py --verify "$base/core"
if ($LASTEXITCODE -ne 0) { throw '核验失败' }
Copy-Item -LiteralPath "$base/core" -Destination "$base/app" -Recurse -ErrorAction Stop
Copy-Item -LiteralPath experiment.py -Destination "$base/app" -ErrorAction Stop
& $py -I -B -S "$base/app/experiment.py" check
if ($LASTEXITCODE -ne 0) { throw '环境核验失败' }
& $py -I -B -S "$base/app/experiment.py" run --name review --experiment active_memory
if ($LASTEXITCODE -ne 0) { throw '请保留现场检查运行状态' }
& $py -I -B -S "$base/app/experiment.py" results --name review
```

## 版本、备份与限制

- 当前开发树和 `runs/t259/core` 均通过 194 文件校验，核心 PIN 为 `e59d18042f34673ec0c49e861ffe81cf7bd9b52a6324c5b76b9f1d83f6d75e7a`。独立演示副本增加一个入口文件。归档核验覆盖 381 份归档输入和 853 份历史源码。
- 本机 `runs/t259/before.zip` 的 SHA-256 为 `a7b2da5904c25428fab6edca289d12b094883f20576f965873cdb7e7876c3081`。包内 948 份开发文件与 `before.json` 逐一匹配。对照现有开发树，旧文件只有 README.md 发生变化。备份排除凭据、数据与历史运行树。恢复时仅向独立新目录解压，按清单复核。未修改暂存区或提交。
- 未读取工作区密钥、未接触真实 Test，未启动任何付费实验。离线入口的限制和测试不证明操作系统级隔离。安装步骤针对指定环境，未在空白机器重装。
- 脚本演示能够核验执行和留痕，无法证明真实 Agent 自主获取知识、记忆带来因果性提升或技能有效。若恢复真实研究，需另行确定研究问题、对照条件、执行日模型与价格、独立冻结批次、预算、隔离和授权。P25.9 到此停止。
