# P15 矩阵增量与 P18 可引用能力

依据 [p15-v1](../p15/matrix-v1.json) 和 [P16 增量](../p16/matrix-delta.md)。历史 R2 的 UNSUPPORTED 结论仍适用于原入口。P17 只对新增版本改判，未覆盖历史签名，也未重跑全部 P15 任务。

| 任务 | P17 判定 | 证据及边界 |
|---|---|---|
| sample | PASS | one-of-training 已满足。独立方法契约、手算概率与受信探针通过。同初始权重下 44 个负例分别改变 16、12 个。训练后两张嵌入表的张量摘要均改变 |
| regularize | BLOCKED，未选分支 | 不接受 L2_REG，未验证正则损失或梯度 |
| observe、history | PASS | 两轮都诊断并引用父模型，第二轮还从 memory 取回失败记录并 compare。对照仍受同协议和权限约束 |
| base、off | PASS | 原 R2、普通旧路径、关闭采样的 Active、开启采样的 Active 及普通新路径的基线张量、设置、Search 和 Confirm 一致 |
| resume | PASS | 第一轮训练完成后、评价前中断，已落盘的提交、账单和作业前缀在恢复后不变 |
| report、seal | PASS，开发路径 | 复核两份封印、方法摘要、权重、报告和封存后拒绝。未调用终测 |
| init、score | 旧入口回归通过 | 关闭组执行 INIT_STD 0.05。评分树由 P9 回归覆盖，P17 不开放联合修改 |
| skill、literature、bootstrap、reservation、sources-live、model-live | 原判定保留 | 本阶段未对这些能力做新判定 |

## 可引用能力表

| 能力 | 稳定接口 | 可声称的范围 |
|---|---|---|
| 观察 | P13 diagnose / compare，参数 id 为 EV:champion 或已交付同域 ID | P16 Search 分组、梯度及损失。采样模式另提供 seeds[seed].sampling 的 method、draws、mean_train_frequency |
| 数值编辑 | NUMERIC_ONLY，沿原模型白名单 | 可单改 DIM 或 INIT_STD，须符合当轮菜单 |
| 评分表达式 | bpr-score-v1，scoring.change_for | 可表达原语白名单内的无新参数 BPR 评分树，不能改变训练采样 |
| 训练采样 | p7-sampler-v1，sampling.change_for、training_contract、legal_changes | 仅训练前缀频次加一的指数 −1、0、0.5、1，每次只改一个指数 |
| 审核与复核 | method_sha256、parent_method_sha256、sampling_witnesses、v15.sealed | 核对提交、计算变化及同种子 Search。无法据此证明方法更优、真实 Agent 采纳了知识或论文已复现 |

仍不能表达按模型分数动态挖掘难负例、对抗采样、可学习采样器、按用户或 epoch 调参、多个负例联合损失、曝光倾向校正、额外正则项、联合改评分与训练、新网络或任意论文源码。若方法依赖这些条件，只能记录能力缺口。表中没有新增资料获取、远程服务或技能演化入口。
