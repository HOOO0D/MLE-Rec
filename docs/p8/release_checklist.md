# V1.0 RC1 逐项验收

PASS 表示在声明的工程范围内有通过证据。CONDITIONAL 指对应能力已经可用但有明确使用前提。BLOCKED 表示缺失直接阻断当前工程交付的必要条件。全表 **10 PASS、4 CONDITIONAL、0 BLOCKED**。

| # | 条件 | 结论 | 可复核证据与适用范围 |
|---:|---|---|---|
| 1 | 可信 Benchmark 已冻结 | PASS | [P7 清单](../p7/benchmark_manifest.json) 与[验收](../p7/acceptance_report.md)，公开输入重新准备通过，P8 重训对齐 18 项 |
| 2 | 自主研究核心闭环 | CONDITIONAL | [P6.4 真实 10 轮](../p64/evidence/README.md)，[P8 真实训练 5 轮](campaign_acceptance.md)。新基准远端自主决策仍待授权 |
| 3 | Backbone 可替换 | PASS | [双模型](../p62/README.md)、[跨模型](../p65/evidence/transfer.json)、[新评价入口](../../benchmark_p7/evaluate.py)，限通用 L0 |
| 4 | Research Policy 可替换 | PASS | [示例 A](../../tests/test_p8.py) 同任务 G0–G4，选择器动作不同，HTTP 回放提案与反思。范围是已注册策略与可信离线替换 |
| 5 | Memory 写入检索 | PASS | [逐轮 JSON](evidence/campaign.json) 第 2–5 轮有失败引用，[重排与关闭](../../tests/test_pipeline_closure.py) |
| 6 | Skill 生命周期 | PASS | [版本和独立验证](../../tests/test_memory.py)、[边界测试](../../tests/test_campaign.py)，正向路径仅离线，P6.4 有真实候选 |
| 7 | 代理可选扩展 | PASS | [示例 B](../../tests/test_p8.py) 关闭等价、费用时间独立、完整评分配对、早停留空。生产调度未验收 |
| 8 | 实验验证独立于 Agent | PASS | [门禁回归](../../tests/test_verification.py)、[P8 第四轮拒绝](campaign_acceptance.md)，确认有利不能覆写复验条件 |
| 9 | 资源预算可控 | CONDITIONAL | [本地限额与账本](evidence/campaign.json) 和 [P6.4 请求停止](../p64/evidence/README.md)。付费硬上限依赖服务端与新授权 |
| 10 | 实验可以复现 | PASS | [复现报告](reproducibility_report.md)、[P7 同种子检查](../p7/acceptance_report.md)、本次恢复摘要。仅确定性任务与记录 |
| 11 | 科研对照可以组织 | CONDITIONAL | [P6.5 七组及实测终测](../p65/scientific_report.md)、[P8 两组模块演示](research_extension_guide.md)。旧 CLI 有导入问题，P7 缺跨组统一终测 |
| 12 | 历史实验与代码兼容 | CONDITIONAL | [P6.9 指纹](../p69/regression.json)、[版本说明](reproducibility_report.md)、test_legacy_task_readable。RC 保留基准字节，开发树有源码漂移，不能直接恢复旧批次 |
| 13 | 关键回归通过 | PASS | [回归记录](verification_report.md) 冻结全量 171 通过，扩展断言另测 3 通过 |
| 14 | 新研究者接入文档 | PASS | [快速开始](README.md)、[扩展与对照](research_extension_guide.md)，主基准重建、离线基线、双组封存与报告实跑 |

## 本地候选版

- 保留 P6.1–P7 报告、旧协议与全部原始实验，不修改正式晋升条件。交付的 [RC1 清单](release_candidate.json) 覆盖代码、配置、测试、报告及脱敏证据。原始数据、运行时数据库、权重与密钥不入包。
- 建议正式 Git Tag 为 `v1.0-research-pipeline`。创建前由用户确认候选字节和正式提交，特别是开发树与 RC 的 cli.py 差异。不能直接给旧 HEAD 打上代表全部交付物的标签。
- 未创建项目提交或标签，未发布 Release，未推送。StudyRunner 在新运行目录中创建的独立实验 Git 仅供追溯。
