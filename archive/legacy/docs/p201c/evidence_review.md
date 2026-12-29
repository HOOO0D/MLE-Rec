# LIVE-A 证据引用修复及 LIVE-B/C 准入复核

2026-12-23，北京时间。仅进行离线开发、只读回放和合成流程测试。真实 API 调用 0，真实论文请求 0，费用 0 元。未重发失败请求、修改历史候选或切换正式启动器。

## 边界与结论

[上一批](gate_live_a_review.md)的第 5 轮已返回 HTTP 200 和 stop，但在引用校验处记录 EVIDENCE_UNKNOWN。校验范围既包括显式 evidence_ids，也包括整个提案文本中出现的 EV 标识。未保存被拒绝的正文，无法证明错误来自哪一项。此次修复了可以复现的缺口，并增加了可分辨的失败码。真实模型能否稳定遵守新格式仍待验证。

| 核对项 | 结果 |
|---|---|
| 旧批次 | `runs/g-bdc2ec6de7/A`，PAUSED，4 轮完成，第 5 轮无有效提案，9 次历史请求 |
| 基座 PIN | `bdc2ec6de7b45f1286e770dfdd75a2b7bf6dae4b75f577c2bc7a4a5cd905e1e2` |
| 新候选 | `runs/e-3038ebf09d/source`，未创建付费批次 |
| 新候选 PIN | `3038ebf09df38dafcb7e556e2dbea4be9dec502888aa898160d5de4fd3aa3697` |
| 历史审计文件 | SHA-256 仍为 `bb15042b7c1150c779f69bf7db10af663e5edf8254169bad4730de982f7466ac`，回放前后 SQLite 的状态和实验记录一致 |

## 改动和验收

- [ablation.py](../../p201e/src/mle_rec/ablation.py) 沿用原有窗口和数据库校验，只为可见、已完成、同协议和同父模型的近期反馈分配标识。反思中的当轮 outcome 也有独立标识。批次、父模型、轮次、提案或反思阶段和修复次数参与命名。编号可引用结构化状态，未训练和部分观测仍保留覆盖范围，不能当成完整测量。
- [context.py](../../p201e/src/mle_rec/context.py) 与 [egress.py](../../p201e/src/mle_rec/egress.py) 在本地上下文和外发视图中核对引用关系。LIVE-A 提案的 evidence_index 只由最终公开视图生成。1 对应 Champion，其他数字仅在本次请求中解释。实验名仍用于 related_experiment_ids。模型看不到批次摘要、其他组历史、原始行为、G4 报告和 Confirm 明细。
- [deepseek.py](../../p201e/src/mle_rec/deepseek.py) 用当次映射把整数转换为正式 ID，随后仍执行 Provider 和 ResearchAgent 两层验证。为兼容原结构化调用，完整且当前有效的 ID 字符串数组仍可使用。混用类型、重复、缺少 Champion、越界、未知 ID 或正文夹带 EV 均拒绝。固定错误码分别为 PROPOSAL_CITATION_TYPE、PROPOSAL_DUPLICATE_ID、PROPOSAL_CHAMPION、PROPOSAL_INDEX、PROPOSAL_ID、PROPOSAL_PROSE_ID。失败不保存原文，不自动重试。
- [harness.py](../../p201e/src/mle_rec/harness.py) 把近期结果引用关联到所交付的实验，在检索记录的 search_citations 中保存映射。当轮结果单独记录，避免把自我反思计作检索历史。门禁、阈值、训练、评价、费用及恢复保护均未调整。
- B/C 的动作提交仍要求外层与内层 evidence_ids 一致，保留动作、论文和技能的原有来源校验。此次没有把 A 的提案编号协议推广到 B/C。B/C 仍可能出现长 ID 抄错或引用未交付观察的问题。

### 第五轮反事实回放

第五轮原有 Champion、基线门禁和 3 条检索记忆仍在。第 3、4 轮的配对结果本就存在于近期窗口，本次可引用条目从 5 增至 7。用人工构造的结构化提案同时引用两条，验证编号解析、公开视图预检、真实任务契约复核和记忆归因。没有将该提案记入历史，也没有训练该提案。换用其他轮次、阶段或批次的完整 ID 均被拒绝。此测试无法还原第五轮的原始提案。

C3、C4 和上一批的 28 份已保存上下文均可重新投影，近期记录顺序与原来一致。最大请求体 11,066 字节，低于 81,920 字节。可用历史提案通过兼容性校验。新增索引不代表原始请求摘要应当相同。

## 本次测试结果

独立候选的 P20.1 回归共 148 项通过，其中 Provider、预算、Harness、协议、循环、论文以及 LIVE-A 合成流程合计 145 项，未知请求禁止重发 1 项，LIVE-B/C 合成流程各 1 项。另有 4 项历史回放测试通过，共 152 项。使用真实 CPU Worker、合成数据和模拟模型回包。三项流程均包含中断恢复及封存后禁止重启。

|流程|主轮|模拟请求|实际观测|
|---|---:|---:|---|
|LIVE-A|5|8|新编号在第 2、3 轮分别对应 1、2 条近期记录，检索审计一致。第 3 轮合成候选晋升。|
|LIVE-B|5|21|模拟检索与段落引用完成，3 个训练候选，2 次弃权。只使用 fixture。|
|LIVE-C|6|43|主流程 19 次，两个验证臂各 12 次。独立验证阶段 PUBLISHED，技能裁决 REJECTED。没有把该技能作为已验证建议注入后续轮次。|

测试目录为 `runs/et08b73f`、`runs/eudf11a6` 和 `runs/eb44b148`。合成结果只说明运行路径可用，不代表真实技能有效，也没有覆盖本次合成流程中的技能获批路径。

## 下一阶段建议

**继续推进，优先 C 的独立小规模试点，B 并行补齐资料准备。** A 的编号契约建议在新的独立真实批次做一次回归，用来验证真实输出和历史引用，不必把 A 的指标晋升作为 B/C 的准入条件。不得解锁旧第 5 轮。

1. **LIVE-C 有条件推进。** 不依赖论文。开始前独立绑定受信入口和新版 PIN，核价、冻结并确认新批次，复核凭据隔离、外发许可、预算及停止条件。第 3 轮有测量且主动请求归纳才可能产生技能，独立验证通过才允许用于第 4–6 轮。应分别记录工具使用、候选产生、验证、建议交付及采纳。固定父模型最多有三个不同的采样对比，后三轮可能全部弃权。本次合成流程已出现这一情况。即使得出验证结论，也可能缺少实际采纳后的训练对比。可以验证闭环，不能单凭六轮认定策略进步。
2. **LIVE-B 真实运行受阻。** [当前采集清单](../p201/literature_manifest.json)中题录、快照、允许发给模型的材料均为零。[采集记录](../p201/literature_search_result.md)为 BLOCKED_BEFORE_HTTP。仅在另行授权下开展独立采集，或接入经审核的真实快照，核验许可、来源回执、对应引用和发给 DeepSeek 的权限，获得正式 corpus PIN。不得以模拟语料或仅限本地的快照冒充真实材料。
3. 当前候选的预算设计为 B 最多 30 次、5.959680 元，C 包括独立验证最多 73 次、14.501888 元。这些是既有配置值，执行日需重新核价。本次没有给出付费授权或签发外部硬限、系统隔离和防回滚证明。

## 本地复核

[构建器](../../ops/p201c/evidence_build.py) 核验旧 PIN 和新清单。新增 [Provider 测试](../../p201e/tests/test_p201_provider.py)、[运行测试](../../p201e/tests/test_p201_runtime.py) 和 [历史回放](../../ops/p201c/test_evidence_replay.py)。以下命令仅供复核，不会发起真实实验。在凭据隔离的 PowerShell 中使用项目指定解释器。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops\p201c\evidence_build.py
& $py -I -B -S ops\p201c\test_evidence_replay.py -v
$tmp = Join-Path (Get-Location) ("runs/ev" + [guid]::NewGuid().ToString("N").Substring(0,6))
Push-Location runs/e-3038ebf09d/source
try {
    & $py -B -m pytest -q -p no:cacheprovider --confcutdir=. -c pyproject.toml --tb=short tests/test_p201_provider.py tests/test_p201_budget.py tests/test_p201_harness.py tests/test_p201_protocol.py tests/test_p201_cycle.py tests/test_p201_papers.py tests/test_p201_runtime.py --basetemp=$tmp
} finally {
    Pop-Location
}
```
