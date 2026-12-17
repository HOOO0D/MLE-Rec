# P6.8 Training Dynamics Diagnosis and Initialization Calibration

**小尺度初始化使 SASRec 在这批开发用户上学到了可复现的排序信号。** 第 50 轮 I1 的 Search NDCG@10 为 0.095827，I0 为 0.049335，MostPop 仍达 0.187502。I1、I2、I3、I4 在两个开发验证段的五个配对种子上都超过了 I0。现有结果不足以支持进入真实 Agent Pilot。

[训练动力学](training_dynamics.md) · [初始化对照](initialization_ablation.md) · [训练和泛化](generalization_analysis.md) · [下一阶段](recommended_next_step.md) · [命令及验收](reproduction.md)

| 研究问题 | 五种子开发实验的回答 |
|---|---|
| 默认 Embedding 实测多大 | 第 0 轮物品表非零行元素标准差 0.99999，平均行范数 7.0357。位置表标准差 0.99593。缩放后物品输入的 RMS 是活跃位置向量的 7.01 倍。 |
| 初始 BCE 为什么高 | 默认正负分数标准差约 7，尚无区分力时已出现高置信错误。51.48% 的探针 sigmoid 落在 0.01 以下或 0.99 以上。固定探针 BCE 为 2.8742，第一轮在线 BCE 为 2.8919。 |
| 初始化影响学习速度吗 | 影响。60 步时 I2 和 I4 的 Search 均值均超过 0.078，I0 为 0.04491。I1 起步较慢，后段继续改善。 |
| 影响最终排序吗 | 影响本次 600 步终点。I1、I4、I2 分别为 0.095827、0.095345、0.092807。三者没有明确的唯一赢家。 |
| 学到推荐信号了吗 | 同人群后续目标的采样排名有跨种子增益。收益集中在训练中重复出现的目标，尚不能证明学到优于流行度的个性化顺序信息。 |
| 数据密度仍是主要限制吗 | 仍是重要限制候选。7,389 个训练物品中 6,687 个只出现一次，验证仅覆盖 299/1,500。未单独改变密度，无法判定主因。 |
| 扩大规模时保留什么 | 保留 I0 作对照，I1、I2、I4 进入扩容复核，保留 Random、MostPop、BPR-MF。I3 保留负面比较记录，资源充分时复测。 |

![训练损失、训练探针、搜索与确认排名](analysis/learning.png)

## 实际范围

在本地 RTX 4060 Laptop GPU 完成单种子短程配对 Smoke 和 **30 条连续训练轨迹、1,500 个训练 Epoch、210 个诊断点**。跨方案核对非物品参数、训练输入和随机状态。与 [P6.6](../p66/calibration_report.md) 可对照的 112 行 NDCG@10 和 Hit@10 全部相同。没有改写历史接口或结果，没有运行 LLM、Agent、云计算或 Final Test。没有改变 G3/G4。

## 原始证据

| 文件 | 内容 |
|---|---|
| [Smoke 清单](smoke/manifest.json) · [矩阵清单](dev1500/manifest.json) | 数据、候选和代码指纹，环境，训练流与权重哈希 |
| [epochs.csv](dev1500/epochs.csv) | 每轮在线损失、优化器步数、有效位置数与累计时间 |
| [dynamics.csv](dev1500/dynamics.csv) · [histograms.json](dev1500/histograms.json) | 逐种子各检查点的训练探针、分位数、分布、表示尺度、时间与峰值显存 |
| [modules.csv](dev1500/modules.csv) | 各模块探针和实际训练梯度范数、参数相对位移 |
| [validation.csv](dev1500/validation.csv) · [strata.csv](dev1500/strata.csv) | 两段开发验证、无训练对照、分层排名 |
| [summary.csv](analysis/summary.csv) · [strata_summary.csv](analysis/strata_summary.csv) | 跨种子均值、波动、同种子差值、胜出次数与分层均值 |
| [checks.json](analysis/checks.json) | P6.6 数值复核与本次原始输出哈希 |

所有训练探针只用于诊断。表中“最终”均指本次第 50 轮预算终点，未宣称收敛或未知测试集性能。
