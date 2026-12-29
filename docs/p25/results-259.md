# 怎样读懂一次实验

从核验过的演示结果进入，命令中的 `first` 换成自己的名称。下面的统计只面向开发集。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
$r = & $py -I -B -S experiment.py results --name first | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '报告未通过核验' }
$r.rounds | Format-Table round,parent,action,variable,measured_seeds,search,delta,decision,failure
$study = Get-Content -LiteralPath $r.report -Raw -Encoding UTF8 | ConvertFrom-Json
$c = $study.campaigns[0]
$c.trajectory | Format-Table round,decision,search
$c.induction_windows | Select-Object iteration,status,@{Name='choice';Expression={$_.decision.choice}}
```

`results` 加载冻结批次，核对配置锁和封存记录，重建报告后比对摘要。仅查看 JSON 文件不能替代这一步。

## 1　先确认跑了什么

- `synthetic=true` 表示合成任务和脚本化模型响应。CPU 训练和评价实际执行。演示的模型调用、Token 和预算预留用于校验计量逻辑。
- `COMPLETED` 表示主线正常结束。它与是否晋升、是否激活技能分别判定。检查 `planned_rounds`、`iterations` 和适用时的 `stop_reason`。
- `calls_simulated` 计入多阶段调用与反思，单轮可以有多次调用。检查 `real_requests` 和 `actual_cny` 均为零。
- `round=0` 为基线。后续每一轮对照 `parent` 指定的父代，不假设上一轮候选已晋升。

## 2　区分两条曲线

`$r.rounds[].search` 是当轮提交的模型在 Search 上的平均 NDCG@10，未测量时为空。`$c.trajectory[].search` 是每轮裁决之后保留的 Champion 分数。候选分数下跌时，Champion 曲线可以保持水平。

按本次演示的 BPR-MF 协议，`delta` 为三个种子上候选减父代的 NDCG@10 差值的均值。每个种子与父代的相同种子配对。完整 Search 需要均值至少增加 0.001，且至少 2 个种子严格胜出，才有资格进入独立 Confirm。Confirm 使用另一开发分片，仍须满足配对阈值和原门禁。完整约束见 [P7 配置](../../configs/benchmarks/p7.json)、[晋升策略](../../src/mle_rec/policy.py) 和 [运行协议](../../src/mle_rec/live_protocol.py)。

| 场景 | 应怎样统计 |
| --- | --- |
| 基线 | 计入成本，在决策轮数量中排除 |
| `submit` 且 `measured_seeds=3` | 已获得三种子测量，另查 G4 与晋升结果 |
| `REJECTED` | 核对失败类型和实际测量。仅凭拒绝无法断定性能变差 |
| `abstain` 且 `SKIPPED` | 计入主动弃权，无候选分数。不可将空值当 0 |
| 结构错误、未训练的重复提案 | 单独分析，不能当作性能证据或主动弃权 |
| `NOT_VERIFIABLE` | 当前检查缺少可判定条件。不要合并到失败数量中 |

## 3　本次六轮演示实例

本机 `runs/demo-p259-b/` 使用 `memory_with_skill`。基线 Search 为 0.216040847，以下各轮父代均为基线。分数保留九位小数。

| 轮次 | 动作 | 测量种子 | 候选 Search | 配对差值 | 裁决 |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | 评分表达式 | 3 | 0.216040847 | 0 | 拒绝 |
| 2 | 正则化 | 3 | 0.215672067 | −0.000368779 | 拒绝 |
| 3 | 损失函数 | 3 | 0.216040847 | 0 | 拒绝 |
| 4–6 | 逐轮主动弃权 | 每轮 0 | 无 | 无 | 跳过 |

前三轮 G0–G3 均通过，G4 的 Search 配对条件未满足。第 2 轮的候选变差，但 Champion 仍为 0.216040847。没有候选获得独立 Confirm 准入。连续三次无信息动作触发 `CONSECUTIVE_UNINFORMATIVE`。主线一共 30 次模拟调用，真实费用为零。

## 4　判断是否利用证据或形成技能

1. 查 `research_trace`、`research_tools` 和 `actions`。先看是否有检索机会，再看工具返回、引用和下一步干预。只有工具调用计数不能证明理解或利用。
2. 区分原始预测、配对测量、独立预测判定和门禁裁决。一个假设的预测可以成立，同时达不到晋升阈值。未测量时不要推断成立或被证伪。
3. 查看 `induction_windows` 的窗口、资格状态与决策。本次第 3 轮脚本申请归纳，证据状态为 `INCOMPATIBLE_PAIRED_EVIDENCE`，第 5 轮没有新的决策。最终 `study_decision=NO_CANDIDATE` 且 `validation_phase=NOT_STARTED`。没有发生 A/B 验证，也没有验证失败的技能。
4. 即使出现合格技能，还需检查实际交付、声称使用、后续试验与独立验证结果。单个脚本化样例无法证明自主学习或长期提升。

原始报告、SQLite 和模型权重留在本机。公开分享应仅选取允许的汇总字段，避免发送完整报告、原始行为或 Confirm 明细。

[返回首次运行](start-259.md) · [查看生命周期](design-259.md)
