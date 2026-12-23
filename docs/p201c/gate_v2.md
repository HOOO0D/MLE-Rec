# P20.1 新版科研门禁 full-paired-v2

本版仅适用于用新候选冻结的 P20.1 StudyRunner 批次。根目录旧 CLI、C5 候选、旧启动器绑定和历史实验均未切换。新旧批次不得交叉恢复或合并计算晋升率。

| 项目 | 绑定 |
|---|---|
| C5 基座 | `runs/c5-e331b1ea/v2/source` |
| 基座 PIN | `dfe1e324a77520c067a9fa8ed7dec59ae0c6a976dfab95c834c305d60db36232` |
| 稀疏层 | [p201g](../../p201g) |
| 独立候选 | `runs/g-bdc2ec6de7/source` |
| 候选 PIN | `bdc2ec6de7b45f1286e770dfdd75a2b7bf6dae4b75f577c2bc7a4a5cd905e1e2` |
| 冻结字段 | `runtime.gate_protocol = full-paired-v2`，缺失或改变均拒绝恢复 |

## 裁决与反馈

| 环节 | 判断和动作 |
|---|---|
| G0 | 保留原 verification.protocol 全部硬检查。任务、父模型、修改权限、输入承诺、预算和完整性仍由 Harness 控制。 |
| G1 | 结构与程序契约继续硬拦截。同协议和父提交的完全相同修改在训练前拒绝，记为 DUPLICATE_EXPERIMENT、SKIPPED、零测量，继续计入无信息轮次。近似方案和不同父模型不因相似而拦截。 |
| G1 机制核对 | verification.G1.mechanism_review 单独记录 CONSISTENT、INCONSISTENT 或 NOT_VERIFIABLE。只判断可直接核对的数值干预方向、具体取值或点积加减平方距离项的符号。与自然语言因果主张的证明分开，均无否决权。 |
| G2 | 保留原探针。失败后以 probe_failure 输出 gate、check、code、failure_type 和 performance_measured。只投影已登记的代码。未能定位时标记 NO_TRUSTED_DETAIL。前向、损失或梯度错误按原探针实际所属 G1 或 G2 归因。 |
| G3 | 每个正常候选按既定顺序完成所有 Search 训练和独立评价。未完成前不通过，不作性能判定。缺失、错序、非有限值、资源不足或执行失败不得晋升。 |
| G4 | Search 全量同种子配对达标才进入独立 Confirm。Confirm 各种子复用对应权重，独立按相同标准比较。任一未过均不能晋升。原始 Baseline 完整建立两组参考值，无父模型胜负要求。 |

LIVE-A 的配对差值为候选与唯一父模型在同种子上的 NDCG@10 之差。对 42、43、44 三个差值取算术平均，要求均值 ≥ 0.001，且严格大于零的差值至少两个。平局不计胜。去掉首种子和后两种子子集的额外门槛。Recall@10、Hit@10 继续用于解释。其他 P20.1 单元复用各自冻结的种子集合与阈值。

举例，三个假设差值为 −0.004、+0.006、+0.007 时，均值 +0.003 且两胜，允许进入 Confirm。即使 Search 过关，独立验证失败仍然拒绝。该示例仅用于单元测试。

状态机沿用 CONFIRMATION 作为种子之间的调度节点。是否实际访问 Confirm 应看 stage=confirm 的工作回执。G3 期间只有 train、evaluate。Search 拒绝时不派发 confirm。归档按同一策略复算赢家、重复拒绝和性能拒绝。该复算基于记录的证据，不会重训。

## 信息边界与证据

- LIVE-A 主组在当轮反思和原本可见、同父模型的近期记录中收到结构化反馈。每个种子只对比相应父种子。部分覆盖时完整均值和胜数是否通过保留为空。
- 未增加诊断采集权限。对外保留 Search 指标与最终状态，不提供 G4 内部报告、Confirm 明细、异常原文、路径、正确答案或其他组的记录。未开放换种子复现、额外试训、论文工具或技能。
- C3 第 2 轮历史公开提案声明惩罚距离，实际向点积添加正系数平方距离项。新版离线核对记为 INCONSISTENT。判断针对显式项的符号，不能据此预测最终排序、收敛和实际收益。措辞含糊或非支持结构时默认 NOT_VERIFIABLE。
- 新规则通常增加 Search 作业量。保留所有预算和安全上限，预算不足只保留已有观测，不能据此推断三种子效果。旧单种子记录无法补推其余种子。

## 复核入口

在工作区根目录运行以下离线命令。构建器先核验 C5，再从指定覆盖文件重建并核验新树。候选摘要与付费批次审批摘要用途不同。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops\p201c\gate_build.py
& $py -I -B -S ops\p201c\test_gate_v2.py -v
```

[构建清单](../../ops/p201c/gate_build.py) 包含八个源码文件和三个对应的回归测试文件。[专项测试](../../ops/p201c/test_gate_v2.py) 在候选外运行，仅只读引用 C3、C4 历史证据。

## 本次验证

2026-12-23 在指定解释器上完成 11 项专项测试和 103 项回归测试。两项统计不包含开发过程中对早期候选的重复运行。专项测试还在内存中重建 C3、C4 共 19 份上下文的新版公开投影，未改写原回执。

在上面构建后的同一 PowerShell 会话，可在独立候选下复跑回归。测试使用新的临时目录。

```powershell
$tmp = Join-Path (Get-Location) ("runs/gt" + [guid]::NewGuid().ToString("N").Substring(0,6))
Push-Location runs/g-bdc2ec6de7/source
try {
    & $py -B -m pytest -q -p no:cacheprovider --confcutdir=. -c pyproject.toml --tb=short tests/test_p201_provider.py tests/test_p201_budget.py tests/test_p201_harness.py tests/test_p201_protocol.py tests/test_p201_cycle.py 'tests/test_p201_runtime.py::test_simulated_cli[LIVE-A]' --basetemp=$tmp
} finally {
    Pop-Location
}
```

本次合成记录保存在 `runs/gt8c5fde`。StudyRunner 经由 Campaign、ResearchAgent、模拟 DeepSeek 传输、真实 CPU Worker、独立评价和记忆写入，完成中断恢复、封存和报告。合成回包 8 次，真实模型请求 0 次，实际支出 0 元。未启动付费研究，未访问真实 Test。

| 合成场景 | Search 种子数 | Confirm 种子数 | 结果 |
|---|---:|---:|---|
| Baseline | 3 | 3 | 建立基准 |
| 第 1、2 轮，各轮 | 3 | 0 | G3 通过，G4 配对 Search 拒绝 |
| 第 3 轮 | 3 | 3 | 晋升 |
| 第 4、5 轮，各轮 | 0 | 0 | 弃权 |

此表仅验证调度、裁决和受控回包。未测量真实科研能力、旧门禁误淘汰率或新版在真实 MovieLens 任务上的预算消耗。未重跑 LIVE-B/C 全流程。若后续开展付费实验，须将受信启动入口绑定至此候选，重新核价和冻结独立批次，复核隔离、预算和授权。
