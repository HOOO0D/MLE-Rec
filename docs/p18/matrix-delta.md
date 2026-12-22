# P18 对 P15 v1 的增量

仅更新新版本路径；[原矩阵](../p15/matrix-v1.json) 和 R2 证据保持不变。沿用 [P17 能力表](../p17/matrix-delta.md)。

|项目|结论|核验对象|
|---|---|---|
|literature|PASS（自制离线片段）|同一策略对指数 1、0.5、−1 产生不同编辑。七个独立 Study 中正例与回放同片段、同方法、同结果；缺失、越界、截断、注入四组弃权，零候选训练。没有用不同预置候选伪装阅读。|
|sample、observe|PASS（有限范围）|本轮父诊断和正文都已交付并引用，训练仅改变 sampler.json 的指数。G3 拒绝，不能证明收益。|
|off、resume|PASS（资料维度）|off 仍有 P17 训练，但无资料工具、引用及查询。positive 在读取持久化后恢复，不重复账单。超时测试以本地替身制造结果未知，恢复暂停，按请求上限保守计量。不是跨轮技能恢复。|
|seal、report|PASS（开发）|7 份封印与开发报告已复核，报告仅含定位、摘要、解释和指标，候选源码清单无实验库、数据和权重。|
|sources-live、model-live|CONDITIONAL / NOT_RUN|没有可核验的真实方法片段、实采授权或真实模型授权。|
|其余|保留原判定|未补 regularize；不从一次读取恢复推断 bootstrap、reservation、skill 或全流程冻结已通过。|

证据、命令和授权边界见 [交接](handoff.md)。
