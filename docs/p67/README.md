# P6.7 Real Research Agent Pilot

**准入阻塞，真实实验 NOT_RUN。** 已执行离线 dry-run 并核算资源。P6.6 还未证明 SASRec 能稳定学习。未注册正式任务，未运行 G0/G1/G2 Campaign，未调用真实 API，未使用付费 GPU，未访问终测。所有历史记录保留。

[独立实验报告](pilot_report.md) · [组别、控制与审计口径](protocol.md) · [预算与假设](budget.md) · [复现及测试](reproduction.md)

| 证据 | 说明 |
|---|---|
| [dry_run.json](evidence/dry_run.json) | P6.6 指纹、阻塞原因、各组状态、共享设置参考、真实均匀策略的固定父模型抽样 |
| [budget.csv](evidence/budget.csv) | 三组各 5/10 轮，四种规模与轮数组合，含重试、输入输出、设备和墙钟估计 |
| [history.json](evidence/history.json) | P6.4 按操作聚合的请求账本，P6.5 任务、上下文与 CPU 作业耗时 |
| [离线预检](../../acceptance/pilot_plan.py) | 无真实执行入口，接受显式提供的单价重新估算 |
| [研究行为审计](../../acceptance/pilot_audit.py) | 只读处理单个真实配对块，逐轮保留失败、反思、Memory、动作空间、账本和中断 |
| [专项测试](../../tests/test_pilot.py) | 阻塞、费用、抽样、引用、配对、重复、未完成任务和防覆盖 |

下一步按 [P6.6 推荐协议](../p66/recommended_protocol.md) 做独立开发校准。正式任务、预算和授权要在准入复评后另行确定。
