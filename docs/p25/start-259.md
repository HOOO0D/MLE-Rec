# 在 Windows 上完成第一次离线实验

目标是亲自跑完一次单 Agent 科研流程，并用可核验的记录回答三个问题。Agent 提交了什么？Harness 实际测了什么？下一轮有什么证据可用？

演示运行合成推荐任务，模型回包由固定程序生成，训练和独立开发评价使用真实 CPU 作业。无需 API Key、MovieLens、论文库、网络或 GPU。不能据此推断模型的自主性或真实推荐效果。

## 1　准备环境

在完整开发仓中使用 PowerShell。已有指定解释器的机器直接执行以下命令，不需要重新安装项目或激活虚拟环境。

```powershell
Set-Location -LiteralPath 'E:\AI\MLE-Rec'
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py --version
git --version
& $py -I -B -S experiment.py check
```

`check` 核对原始核心清单、解释器依赖及 Git 可用性。核对返回的 `files` 为 194、`transport` 为 `simulated`、`device` 为 `cpu`。核心摘要应为 `e59d18042f34673ec0c49e861ffe81cf7bd9b52a6324c5b76b9f1d83f6d75e7a`。入口文件和文档不属于该历史清单。

### 在新机器准备依赖

准备 Git 与 Python 3.11 环境。项目要求 Python 至少 3.11，本轮核验环境见下表。Git 要能在 PATH 中直接执行。源码从当前检出目录导入，无需安装全局命令。不要覆盖已有的研究环境。

| 组件 | 本次环境 | 用途 |
| --- | --- | --- |
| Python | 3.11.17 | 隔离解释器 |
| Git | 2.56.1.windows.2 | 构建快照和候选谱系 |
| PyYAML / filelock | 6.0.3 / 3.32.3 | 配置校验和目录锁 |
| numpy / torch | 2.4.6 / 2.14.1+cu126 | CPU 训练与独立评价 |
| pytest | 9.1.1 | 版本化模拟回包及验收 |

若在**新建的空环境**安装，可使用本地离线 wheel 目录。以下示例假设已准备好与该 Python、系统架构相符的包及全部依赖，并将 `$py` 指向新环境的解释器。

```powershell
$wheels = Read-Host '本机 wheel 目录'
& $py -m pip install --no-index --find-links $wheels 'PyYAML==6.0.3' 'filelock==3.32.3' 'numpy==2.4.6' 'torch==2.14.1+cu126' 'pytest==9.1.1'
& $py -I -B -S experiment.py check
```

`pyproject.toml` 给出一般依赖范围，冻结版本还要匹配原始协议所核验的环境。PyTorch 包名中的 CUDA 后缀不改变本演示的 CPU 设备选择。若环境不同，请先定位差异，保留原始 PIN。未在空机器重新安装或验证其他平台。

## 2　选择实验条件

```powershell
& $py -I -B -S experiment.py plan --experiment memory_with_skill
```

参数是 [configs/experiments](../../configs/experiments/) 中的文件名去掉 `.yaml`。默认选择 `memory_with_skill`。预览不创建实验目录。检查返回的模型配置、研究空间、种子、预算、技能窗口和 `experiment_sha256`。配置中的模型名和人民币价格版本描述研究协议，演示不会发送模型请求。

| 条件 | 可见历史 | 离线模拟器的行为 |
| --- | --- | --- |
| no_memory | 无目录、无上轮摘要 | 固定选择有理由的弃权，用于检验三次连续无信息动作后的停止 |
| passive_memory | 目录和上轮摘要 | M0，不主动检索 |
| related_memory | 可检索相关记忆 | M1，在脚本指定的轮次查询 |
| active_memory | 可按轮次读取历史 | M2，含精确取证 |
| memory_with_skill | 多阶段决策和归纳窗口 | 设计评分、正则、损失干预，观察是否满足归纳条件 |

这些脚本刻意覆盖不同分支。尤其是无记忆脚本预设弃权，技能组还改变调用协议和预算。不要用这里的组间成绩估计记忆或技能的因果效果。配置的目标数据集为 MovieLens，实际演练的任务由 `acceptance/p17_sampler.py` 生成，包含 8 个合成用户和 32 个物品。

可在配置目录内复制受审模板，更换符合规则的实验名。文件名用小写字母开头，仅含小写字母、数字和下划线，最长 48 字符。可执行条件由整份配置决定。当前版本拒绝覆盖门禁、设备、模型地址、重试或预算，详见 [配置契约](guide-257.md)。

## 3　执行

### 一条命令跑到封存

```powershell
& $py -I -B -S experiment.py run --name first --experiment memory_with_skill
& $py -I -B -S experiment.py results --name first
```

每个 `--name` 对应一个新的 `runs/demo-<name>/`。名称长度 1–24，使用小写字母、数字、连字符和下划线，以字母或数字开头。禁止传路径。重复使用已有名称会失败，保留原目录。日志发往标准错误，成功时标准输出只有 JSON，可用 PowerShell 的 `ConvertFrom-Json` 解析。

### 或者先停在基线

下面使用另一个名称。这两种运行方式任选一种即可。

```powershell
& $py -I -B -S experiment.py run --name split --experiment memory_with_skill --baseline-only
& $py -I -B -S experiment.py status --name split
& $py -I -B -S experiment.py continue --name split
& $py -I -B -S experiment.py results --name split
```

基线完成后应看到 `READY`，模拟调用与真实请求均为 0。**墙钟从基线阶段开始计时**，暂停期间也会流逝。用 `status` 核对剩余 CPU、墙钟、调用数及预留预算。演示中的 CNY 余额是预算演练数据，实际账单为零。

`continue` 只接受尚未进行决策、没有在途调用且未封存的初始基线。流程中途出现异常时保留目录，记录状态。模拟器有进程内状态，不能承诺跨进程恢复任意半轮。原有 StudyRunner 的底层恢复能力继续由专门的中断测试覆盖。

## 4　读结果

```powershell
$r = & $py -I -B -S experiment.py results --name first | ConvertFrom-Json
$r.rounds | Format-Table round,parent,action,variable,measured_seeds,search,delta,decision,failure
$r | Select-Object baseline,best,gain,measured,abstentions,skill_decision,calls_simulated,real_requests
```

按 [分析指南](results-259.md) 逐轮对照实验假设、测量、裁决和技能结果。查看 [系统架构和生命周期](design-259.md) 了解每个组件的职责。

## 5　处理常见问题

| 现象 | 处理 |
| --- | --- |
| 找不到模块或 Git | 核对 `$py`、软件包、PATH 和检出目录。保留 `-I -B -S` 三个选项 |
| 核心摘要或环境不匹配 | 用 `& $py -I -B -S ops/p25/release.py` 定位失败项，检查换行和额外源码，不改旧清单 |
| 名称已存在 | 用 `status` 检查，已封存则用 `results`。另一次运行使用新名称 |
| Git 启动失败、OpenBLAS 内存不足 | 先停止增加并发，等待其它 CPU 作业结束，检查状态。已完成的记录保留 |
| 报告缺失、校验不符或账本阻塞 | 不编辑锁、数据库、报告或计时器。保留证据，检查配置、封存和实际运行阶段 |
| 三轮提前停止或没有技能 | 检查弃权次数、证据资格和技能窗口，不降低训练或激活门槛 |

统一入口不接受 `--live`、`--env-file`、GPU、任意任务路径或终测命令。正式实验仍由既有受信流程在独立批准后调用 StudyRunner，需要单独核价、冻结批次、落实隔离和预算。运行入口限制与进程内网络检查不构成操作系统级隔离证明。
