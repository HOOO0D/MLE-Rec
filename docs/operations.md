# 运行一次实验

[回首页](../README.md) · [源码与调用链](architecture.md) · [维护配置](development.md)

本指南对应当前 [experiment.py](../experiment.py)。使用完整 Windows 开发仓、可从 PATH 调用的 Git 和指定 Python 环境。下列命令在同一个 PowerShell 窗口运行。每步检查退出码与输出，失败后先保留目录。

已有环境可直接执行下方命令。新机器需要 Python 3.11 或更高版本，以及 PyYAML、filelock、numpy、torch 和 pytest。项目声明见 [pyproject.toml](../pyproject.toml)，本轮实测版本见 [P28.7 核验记录](p28/parity-287.json)。使用本地 wheel 时可参考 [P25 新机器依赖安装示例](p25/start-259.md#在新机器准备依赖)，其中的历史清单和入口不用于本版验收。当前入口在指定解释器下使用隔离模式，无需全局安装仓库。

```powershell
Set-Location -LiteralPath 'E:\AI\MLE-Rec'
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
& $py -I -B -S experiment.py plan --experiment intent_review
```

`check` 返回核心摘要、依赖版本和可选配置。本版应显示 284 个核心文件和 7 个配置，清单 PIN 见 [P28.7 验收](p28/handoff-287.md)。`plan` 显示协议，不创建批次。离线预览仍显示研究协议的目标数据集与模型，实际执行模式以命令、目录和回执的 `synthetic` 为准。

## 选哪个配置

| 配置 | 历史信息与决策方式 | 技能归纳轮次 |
| --- | --- | --- |
| [no_memory](../configs/experiments/no_memory.yaml) | 关闭历史目录和上轮摘要 | 关闭 |
| [passive_memory](../configs/experiments/passive_memory.yaml) | 目录与上轮摘要 | 关闭 |
| [related_memory](../configs/experiments/related_memory.yaml) | 可检索相关记忆 | 关闭 |
| [active_memory](../configs/experiments/active_memory.yaml) | 可主动按轮次取证 | 关闭 |
| [memory_with_skill](../configs/experiments/memory_with_skill.yaml) | 默认。分阶段取证、判断、设计 | 3、5 |
| [skill_review](../configs/experiments/skill_review.yaml) | 增加失败经验审查与末轮机会 | 3、5、6 |
| [intent_review](../configs/experiments/intent_review.yaml) | 增加科研意图声明与实际干预核对 | 3、5、6 |

当前统一入口只接收受审的 LIVE-C 配置。主线最多六轮，Campaign seed 为 17，CPU 训练种子为 42、43、44。前四组主线上限 36 次调用，后三组 37 次，独立验证若触发，A、B 分支另有各自限额。归纳窗口仅提供机会，最多生成一次。比较科研表现时注意各组的决策协议、预算和技能权限也可能变化。

## 路径一　离线走完流程

使用自动生成的新名称。名称长度 1–24，首字符为小写字母或数字，后续还可以使用连字符和下划线。演示无需凭据和外部数据，执行合成数据上的真实 CPU 训练和独立评价。

```powershell
$id = 'demo-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $py -I -B -S experiment.py freeze --name $id --experiment intent_review
& $py -I -B -S experiment.py baseline --name $id
& $py -I -B -S experiment.py status --name $id
```

先确认 `status=READY`、`baseline=true`、`iterations=0`、`calls_simulated=0`。运行中墙钟持续消耗。确认 `blocked=false`、`unknown=0`、`reserved=0` 且时间足够再继续。

```powershell
& $py -I -B -S experiment.py resume --name $id
& $py -I -B -S experiment.py results --name $id
```

也可以新建另一个批次，直接使用 `run --name <新名称> --experiment intent_review`。已冻结且未启动的批次用 `run --name <原名称>`，不能重新指定配置。兼容命令 `continue` 仅适用于尚未进入科研决策的演示基线。通常用 `resume` 即可。

## 路径二　真实 DeepSeek 与 MovieLens-100K

**只有下列预览可直接照抄。** 其余为执行模板，需使用本次获批的信息。真实模式要求全程使用 `--live`。同名演示与真实批次分属不同目录。

```powershell
& $py -I -B -S experiment.py plan --live --experiment intent_review
```

1. **执行日核价**　核对北京时间日期、日历时段、官方模型与协议、人民币费率和数据条款。预览中的 `pricing.checked` 是历史核验日期。核对 `pricing.version`、`experiment.budget.pricing`、各角色预算及总费用。与实际不符时停止，重新评审版本和预算。不得只改日期或版本字符串。
2. **准备输入**　另选新名称 `$liveId`。只在 `runs/live-<名称>/public/` 放入获准的 `train.tsv`、`search.tsv`、`confirm.tsv`、`commitment.json`、`task.yaml` 五个独立文件。禁止链接或复用旧批次路径。按[任务路径要求](p28/entry-286.md)填写新任务副本，尤其注意 `training_config.train_file` 的绝对路径和三个相对源码入口。不要自行创建空的 `source/` 占位。冻结会暂存并校验源码。
3. **冻结与审批**　以下变量分别取执行日、核准日历类型（`regular` 或 `cn-holiday`）及核准价格版本。冻结不调用模型。将输出的 `batch`、配置摘要、研究单元、模型及预算提交独立审批。`experiment_sha256` 和核心 PIN 都不能代替批次摘要。

```powershell
& $py -I -B -S experiment.py freeze --live --name $liveId --experiment intent_review --price-date $priceDate --price-calendar $calendar --review-pricing $pricingVersion
& $py -I -B -S experiment.py status --live --name $liveId
```

4. **确认外部条件**　受信控制器使用根目录凭据文件中指定的 `DEEPSEEK_API_KEY`。不在命令行、日志或子进程中传入值。已继承的服务变量会触发冲突检查。确认账户硬限及进程隔离，保存脱敏的限额配置、Worker 网络限制和文件权限核验证据。训练、评价及 Git 子进程不能持有凭据。CLI 检查与 `--attest-controls` 均无法替代外部证据。
5. **只做基线**　取得对该批次和本操作的批准后，将独立获批的摘要填入 `$approvedBatch`。下列示例以基线和决策分步获批为前提。真实基线也要求批准参数，基线本身不注入密钥、不调用模型。

```powershell
& $py -I -B -S experiment.py baseline --live --name $liveId --price-date $priceDate --approve-batch $approvedBatch --authorize-live --attest-controls
& $py -I -B -S experiment.py status --live --name $liveId
```

6. **开始真实科研决策**　确认原始 Champion、基线一致、真实请求为零、账本无阻塞及剩余预算充足。仅在已获真实模型调用授权且当天核价仍有效时执行下一条。此步骤可能产生费用。基线中断时，首次 `resume` 可能只补齐基线并停止，重新看状态。

```powershell
& $py -I -B -S experiment.py resume --live --name $liveId --price-date $priceDate --approve-batch $approvedBatch --authorize-live --attest-controls
```

若基线和正式科研均已获批，已冻结且未启动的真实批次也支持直接用 `run` 代替上面的分步执行，保留同一组批准参数，不再传 `--experiment`。**基线已启动后禁止再次使用 run。** 跨日不得沿用旧核价启动或恢复。

```powershell
& $py -I -B -S experiment.py status --live --name $liveId
& $py -I -B -S experiment.py results --live --name $liveId
```

## 如何判断结果

先看 `status` 与 `synthetic`，再看 `rounds`。开发报告位于 `runs/demo-<名称>/report/development.json` 或 `runs/live-<名称>/report/development.json`。只在本机核对，禁止把原始报告发给模型。

以运行根为起点，可以沿下列路径从摘要追到单轮记录。文件按阶段产生。SQLite 是恢复依据，优先阅读报告和导出的记录。

```text
report/development.json                复核后的开发报告
batch/
├── experiment.lock.json               配置与批次摘要绑定
├── batch.json、freeze.json             协议与冻结摘要
├── frozen-code/                       批次冻结的受信代码
├── baseline.json、sealed.json          基线与封存证据
└── arms/LIVE-C_17/
    ├── study_result.json              技能验证结果（适用时）
    └── LIVE-C_17/
        ├── experiment_history.jsonl   逐轮公开科研记录和实验事实
        ├── champion.json              当前 Champion
        ├── budget_ledger.json         预算记录
        └── harness.sqlite3            主线状态、事件与回执
```

| 想核对什么 | 看哪里 |
| --- | --- |
| 是否完成并封存 | `status` 的 `sealed` 和 `results` 能否通过复核。提前停止看开发报告 `campaigns[0].stop_reason` |
| 每轮基于谁、改了什么 | `rounds[].parent`、`variable`、`action`。第 0 轮是基线，父代不一定是上一轮 |
| 有无测量与晋升 | `measured_seeds`、`search`、`delta`、`decision`、`failure`。缺失值不能填成零。Search 改善仍需满足独立 Confirm 等条件 |
| 有无技能及后续机会 | `skill_decision`，以及报告的 `induction_windows`、`validation_phase`、`validation_reason`、`followup`，按配置可能缺省 |
| 费用与剩余预算 | 真实模式查看 `real_requests`、`reserved_or_charged_calls`、`estimated_cny`。真实 `actual_cny=null` 表示没有外部实付金额。启动后 `remaining` 对应主线，`remaining_cny` 对应批次 |

**本次离线演示的读法**　`guide288` 第 2 轮提交正则化修改，父代为第 0 轮，三个种子测量后的 Search 差值约 −0.000369，结果为 `REJECTED`。第 4 轮主动弃权，测量种子为 0，结果为 `SKIPPED`。全程 `NO_CANDIDATE` 表示没有候选技能进入验证。三者分别回答实验结果、是否执行和技能状态。模拟决策不构成真实 Agent 能力证据。

## 中断时先做什么

先用原名称、原模式执行 `status`，不要自动重试。

| 现场 | 处理 |
| --- | --- |
| `FROZEN` 且未启动 | 核对批次后使用 `baseline` 或 `run` |
| 已有检查点且账本确定 | 检查剩余时间和批准范围，使用 `resume`。不能重置墙钟 |
| `blocked=true`、`unknown>0`、`reserved>0` 或网络结果未知 | 保留现场，停止调用并核账。不得清账、重发或用新批次规避未决请求 |
| 已完成但封存中断，或缺失整个报告目录 | 使用 `seal --name <名称>`，真实目录加 `--live`。该命令不覆盖现有报告 |
| 摘要不符、报告损坏、已封存却无法复核 | 查原始版本、冻结输入和回执。保留失败记录，禁止手改清单、数据库或封存结果 |
| `operation refused` | 先核对解释器、运行名与模式，再核对冻结状态、批准、日期和预算。错误经过脱敏，不要输出环境变量排查 |

源码依据见 [CLI](../src/mle_rec/experiment/cli.py)、[分派](../src/mle_rec/experiment/launch.py)、[真实边界](../src/mle_rec/experiment/live.py) 与 [状态及报告](../src/mle_rec/experiment/presentation.py)。
