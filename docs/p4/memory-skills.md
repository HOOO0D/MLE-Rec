# Memory 与 Skill 验收

[验收总览](README.md) · [主线实验与 Skill 研究原始记录](verified/scenarios.json) · [Schema](../memory-and-skills.md)

## 从失败到下一轮

主 Campaign 的共享数据库实际记录了 6 条 Episode（包含 Baseline）、4 条失败、1 条语义观察、2 个方法版本和 1 个验证研究。失败行依次对应指标下降、训练资源异常、重复失败方向和维度错误。rec-0004 提案上下文已检索到 rec-0002 的失败记录。提交相同假设和相同修改后，Harness 在 G1 反馈 repeated_direction，阻止重复训练。

提案、解释、客观事实分别储存。验收脚本逐条比对归档的验证报告与反思，确认新的控制器会话仍能读取中断前写入的数据。检索到相似文本不会直接禁止不同修改。

## Skill 证据链

| 方法 | 触发 | 初始事件 | 研究后状态 |
|---|---|---|---|
| experiment_design-152a20223a2d v1 | 第 4 轮 REPEATED_DESIGN | PROPOSED → CANDIDATE | CANDIDATE，未参加验证 |
| reflection-152a20223a2d v1 | 第 5 轮 PERIODIC | PROPOSED → CANDIDATE | DEPRECATED，独立验证拒绝 |

研究 b3ed20748ae740e6 只使用一个 Agent 的同一实现，依次新建 A 和 B。两组均不加载提炼实验的记忆。使用相同种子 103、104，与主线的 42、43 分离。各组上限为 3 轮、10 次调用、240 计费秒，实际各调用 6 次。B 在三轮均接收到目标反思 Skill，A 不接收。

| 指标 | A | B |
|---|---:|---:|
| 假设质量结构代理 | 0.6667 | 0.6667 |
| 实验晋升率 | 33.33% | 33.33% |
| 完全重复率 | 33.33% | 33.33% |
| 模拟单位计费小时改善 | 1189.79 | 2361.06 |
| 执行成功率 | 66.67% | 66.67% |
| 净验证改善 | 1.0 | 1.0 |

**判定为 REJECTED。** 只有 CPU 墙钟耗时造成的效率差异，没有晋升率及净改善提升。没有 ACTIVE 版本。该 Mock 的反思策略不随候选反思 Skill 改变，这个负对照用于检查防止误晋升。正向生命周期、修订、跨 Campaign 复用和反例降权另由 [test_memory.py](../../tests/test_memory.py) 的专用控制用例覆盖。
