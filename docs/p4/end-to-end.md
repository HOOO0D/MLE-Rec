# A–H 端到端验收

[验收总览](README.md) · [运行器](../../acceptance/scenarios.py) · [实际记录](verified/scenarios.json)

## 任务与判定方式

使用单用户、4 个候选物品的受控推荐任务。训练进程执行一次标量更新后返回分数向量。独立评估器把物品 0 当作验证目标，按分数降序、同分按 ID 升序排列。目标排第 1 名时 NDCG@2 为 1，第 2 名时为 1/log₂(3)，第 3 名及以后为 0。Hit@2 为次指标。固定种子 42、43。Mock 不使用真实用户行为或 GPU。

脚本通过同一个 Research Agent 的 Mock Provider 控制提案，在训练入口注入资源错误。控制器、Git 快照、G0–G4、训练和评价子进程、SQLite、预算、Skill 提炼和独立验证均走实际代码。没有给 Harness 写入预定指标或预定晋升结论。

## 一条连续的主 Campaign

实际顺序为 Baseline → H/A → B → D → E → C/F，再以 F 产生的反思方法启动 G。C 放在最后，因为本用例设置最大修复次数为零，失败后会终止后续新轮次。G 使用两条新建的隔离 Campaign，不在原训练历史上复用验证证据。

| 场景 | 记录 | 观察 | 判定 |
|---|---|---|---|
| H | rec-0001 第一次训练 | 训练入口创建标记后强制终止实际 CLI，SQLite 停在 TRAINING。重新打开时复用同一个 job 目录和 Candidate 提交，训练标记文件采用排他创建，同目录重跑会报错。42、43 各一份训练回执，第二次 resume 不再扣费 | PASS |
| A | rec-0000 → rec-0001 | STEP_SIZE 从 0.25 改为 0.75。目标从第 4 名变为第 1 名。五级通过，NDCG@2 从 0 到 1，Hit@2 从 0 到 1，PROMOTED | PASS |
| B | rec-0002 | STEP_SIZE 改为 0.5，目标排第 2。NDCG@2 降到 0.630930，Hit@2 仍为 1。G3 按主指标拒绝，没有消耗第二个种子的预算 | PASS |
| D | rec-0003 | BLOCK_SIZE 从 8 改为 128，超过受控上限 32。G2 通过后正式训练抛出 MemoryError，归为 RESOURCE_FAILURE。没有评价、权重或晋升 | PASS |
| E | rec-0004 | 提案上下文包含 rec-0002 的假设及失败记录，Agent 仍提交相同修改。判为 EXACT，反思反馈包含 repeated_direction，训练和验证子进程均未启动 | PASS |
| C | rec-0005 | WIDTH 改为 3，产生实际长度为 3 的分数向量。G2 检查期望 4，归为 EXECUTION_FAILURE。仅有 verify 回执，无训练 | PASS |
| F | rec-0004、0005 | 重复事件与第五轮周期触发各提炼一个 Candidate，未自动启用 | PASS |
| G | b3ed20748ae740e6 | 新种子上对照组与候选组的晋升率及净改善相同，反思方法被拒绝并转 DEPRECATED | PASS |

## 完整性复核

- 最终 Champion 为 rec-0001。后续四个 Candidate 的 Git 父提交都指向它。每轮复核 Baseline 和 Champion 的归档内容、源码清单、逐种子权重指纹及原始模型指纹。
- 主 Campaign 共 5 轮、10 次 Mock Provider 调用、6.279741 个工作进程计费秒。恢复前后所有回执之和与账本一致。再请求 50 轮无新实验。
- 每条记录的报告与 Episodic Memory 中的 Gate 及反思逐一比对。缺少训练结果的记录不补写零分，未进入的 Gate 为 NOT_VERIFIABLE。
- H 实测控制进程退出。没有对物理机器断电。D 为可控异常注入，不会耗尽显存。
