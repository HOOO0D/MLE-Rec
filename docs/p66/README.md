# P6.6 Recommendation Benchmark Calibration and Reliability Audit

**P6.7 真实 Agent Pilot 暂缓。** 在新开发样本上，五个种子训练到第 20 轮，SASRec 搜索均值仅比随机期望高 0.001336，且全部低于 MostPop。本次只做离线基准校准，未调用 LLM、运行正式组间对照或给终测目标打分。

[数据审计](benchmark_audit.md) · [训练与统计报告](calibration_report.md) · [建议协议与准入](recommended_protocol.md) · [复现、测试及预算](reproduction.md)

| 问题 | 结论与适用范围 |
|---|---|
| SASRec 能稳定超过随机吗 | 目前不能认定。第 1、20 轮搜索分别只有 1/5、2/5 个种子超过理论期望 0.044986。 |
| 能超过 MostPop 吗 | 此次没有。第 20 轮搜索均值为 0.046321，MostPop 为 0.187502。 |
| 1,500 人够吗 | 足以做流程检查。开发搜索仅覆盖 299 人，无法据此代表全体用户或可靠分辨 0.001。 |
| 1 epoch 能代表最终表现吗 | 缺乏依据。损失持续下降，SASRec 搜索均值仍在随机附近，BPR-MF 的均值和排名还在变化。 |
| 下次用多大预算 | 建议先测 5,000 人的设备成本，再用 20,000 人、5 个训练种子连续校准到 50 轮，重点比较 10、20、50。尚无已验证的最佳轮数。 |
| 进入真实 Pilot 吗 | 暂缓。先验证基准可学习、配对结论跨种子与人群可重复，以及设备预算可行。 |
| 还缺什么 | 大规模曲线、更多配对修改、独立开发复核、功效和成本估计、全新未查看的正式测试人群。 |

![开发与历史覆盖率以及不同流行度物品的可评比例](figures/coverage.png)

## 证据目录

| 状态 | 文件 | 内容 |
|---|---|---|
| DONE | [audit.json](audit/audit.json) · [coverage.csv](audit/coverage.csv) | 原始计数、直方图、哈希，两个抽样方案 × 五档规模 × 三段目标与分层覆盖 |
| DONE | [manifest.json](dev1500/manifest.json) · [checks.json](checks.json) | 数据、源码、候选哈希、理论随机基线、软硬件和独立核算 |
| DONE | [training.csv](dev1500/training.csv) · [measurements.csv](dev1500/measurements.csv) | 15 条连续训练轨迹共 300 行，162 行分段评价，含随机模拟与 MostPop |
| DONE | [reliability.json](dev1500/reliability.json) · [学习曲线](figures/learning.png) | 跨种子样本方差、配对差、阈值与种子对敏感性 |
| NOT_RUN | 第 50 轮和 5,000 人以上训练 | 本次限定小规模 Smoke，资源可用，扩大命令单列 |
| NOT_RUN | 正式 Agent 对照、真实 API、终测打分 | 不在本次任务范围，历史终测已查看 |

独立命令位于 [calibration](../../calibration/)，不改变原训练入口、Fixed Harness、Single Agent、P6.5 源码指纹集合和晋升规则。历史结果见 [P6.4](../p64/evidence/README.md) 与 [P6.5](../p65/scientific_report.md)。原始交互、用户 ID、候选文件、权重和私有标签均不随报告发布。
