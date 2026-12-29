# 一个 Research Agent 如何完成多阶段决策

[离线实验](start-259.md) · [结果分析](results-259.md) · [项目首页](../../README.md)

## 系统架构

![用户入口、实验编排、单 Agent 与工具、受控执行和持久化](architecture-259.svg)

[单独打开架构图](architecture-259.svg)。图中的用户入口只开放离线演示。正式研究仍通过原受信流程和相同的 Harness 控制实验。

| 要追踪的问题 | 源码入口 |
| --- | --- |
| 配置怎样变成一个冻结任务 | [experiment.py](../../experiment.py)、[config.py](../../src/mle_rec/experiment/config.py)、[live_protocol.py](../../src/mle_rec/live_protocol.py) |
| 如何进入原执行器 | [StudyRunner](../../src/mle_rec/study_runner.py) 的 `run_cell` 调用 [v15](../../src/mle_rec/v15.py) 的 `execute`，再调度 [Harness](../../src/mle_rec/harness.py) |
| 谁发起模型调用 | 同一 [ResearchAgent](../../src/mle_rec/agent.py) 处理决策或反思。[Campaign](../../src/mle_rec/campaign.py) 按操作键计量，[预算账本](../../src/mle_rec/live_budget.py) 约束主线与独立验证 |
| 模型能看到什么 | [egress](../../src/mle_rec/egress.py) 按操作投影公开信息，[DeepSeek 适配器](../../src/mle_rec/deepseek.py) 验证协议。目录可见和证据已交付是两种状态 |
| 研究者能改什么 | [推荐环境](../../benchmarks/recommendation/interventions/space.py) 声明参数和受控表达式，[动作契约](../../src/mle_rec/decision/) 校验单次提交 |
| 谁执行和裁决 | [任务适配器](../../src/mle_rec/adapters.py) 经 [监督进程](../../src/mle_rec/supervisor.py) 调度 [Worker](../../src/mle_rec/worker.py)，[验证](../../src/mle_rec/verification.py) 与 [晋升策略](../../src/mle_rec/policy.py) 裁决 |
| 失败如何留痕 | [操作记录](../../src/mle_rec/storage.py)、[记忆](../../src/mle_rec/memory.py) 和 [科研轨迹](../../src/mle_rec/research_trace.py) 保留各自的证据与状态 |
| 技能如何验证 | [归纳](../../src/mle_rec/learned.py)、[配对验证](../../src/mle_rec/paired_cycle.py) 和 [循环复核](../../src/mle_rec/live_cycle.py) 共同限制激活和复用 |

## 单轮与跨轮生命周期

![唯一父代、信息获取、判断、干预、训练评价、反思与技能验证](lifecycle-259.svg)

[单独打开生命周期图](lifecycle-259.svg)。以下按 `memory_with_skill` 说明。

1. 根据冻结任务建立基线，下一轮只选一个明确父模型。
2. 在 `acquire` 阶段判断需要哪些信息，按权限查证。在 `assess` 阶段将历史实验、当时父代、差值和预测结论绑定。随后进入 `design`。同一轮内可以有多次调用和工具返回。
3. 设计阶段至多提交一个正式候选。主动弃权需要合法结构及公开理由。技术异常、无效响应、重复干预均需分开统计。
4. Harness 独占实验执行权。全量配对 Search 的候选通过后才进入独立 Confirm。每项裁决对应实际父代。预算不足或证据不全不能补造缺失测量。
5. 反思只基于已交付的证据。公开理由、观察、原始预测和独立判断分别留痕。失败实验可成为后续知识，Agent 能否查到以及是否采用还需看下一轮记录。
6. 第 3、5 轮是归纳机会。证据合格时可申请、主动拒绝或说明证据不足，合法弃权也可能获得机会。只有形成合格候选技能才进行独立 A/B 验证。激活、后续可见和实际采用应分别验证。
7. 已结算操作按键复用，未知结果暂停。模型自动重试为 0。最后核验账本、轨迹与晋升记录，封存并生成开发报告。

模拟器在模型传输边界给出预设响应。其后的提案校验、预算结算、CPU 训练、Search、Confirm、记忆归档和报告来自原执行链。由此可以检验工程流程是否正确执行。若要研究自主判断、记忆因果效应或长期策略改善，需要独立预注册和真实研究轨迹。
