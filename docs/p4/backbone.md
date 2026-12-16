# BPR-MF 真实 Smoke Test 与复现

[验收总览](README.md) · [脚本](../../acceptance/bpr_smoke.py) · [运行证据](verified/bpr.json) · [环境与代码指纹](verified/environment.json)

## 来源与边界

本次使用本机相邻工程 `rec-learning/week02-bpr`，源仓库 HEAD 为 `47704362b39062085ed8d0453c88c017b741d006`。复用了 bpr_model.py 的 BPRMF 和 bpr_loss、negative_sampling.py 的 BootstrapTripletSampler、train.py 的 train_one_epoch，以及 evaluate.py 的 evaluate_full_ranking。没有改动原模型、训练实现、数据划分或指标函数。脚本执行前后对以上 4 份源码及 2 份交互文件进行 SHA-256 校验。

数据来自 `runs/day7_sgd_ml100k` 已冻结的 MovieLens 100K 划分。只复制 train_pairs.tsv 和 valid_pairs.tsv，使用 config.json 与 history.jsonl 对照已有运行。未读取 test_pairs.tsv，也没有调用会读取三份划分的原项目整套脚本。原始数据、外部源码和权重不随本报告发布。

## 训练和验证契约

- 943 用户、1682 物品、80,808 条训练交互、9,596 条验证交互。两份交互对无交集。按用户宏平均对 943 个验证用户做全量 Top-10，过滤训练已交互项，同分物品 ID 较小者优先。
- CPU，嵌入维度 16，42,000 个可训练参数。每个种子训练 1 epoch，SGD 学习率 0.05，批量 512，采样行 L2 系数 0.0001。每轮有放回抽取 80,808 个三元组。
- 适配层把原模型的正负得分对转换为差值供 G1/G2 探针使用。以 8 条来自训练集的真实采样检查形状、Embedding、负例排除、梯度、一次 SGD 更新。BPR 数据损失使用全 1 标签的 BCE-with-logits 对照。正式训练直接复用原训练函数，含其采样行正则化。
- 评价子进程重新构建模型，严格加载 state_dict 后调用原全排序评价器。仅运行 Baseline，两次 Campaign 的 Provider 调用均为 0。

## 逐种子实际结果

| Seed | 训练总损失 | Pairwise Accuracy | NDCG@10 | Recall@10 | Hit@10 |
|---:|---:|---:|---:|---:|---:|
| 20261020 | 0.693499923 | 0.503193 | 0.006795653 | 0.004752505 | 0.051961824 |
| 20261021 | 0.693685437 | 0.499220 | 0.007430730 | 0.005380422 | 0.059384942 |
| 验证指标均值 | — | — | 0.007113191 | 0.005066464 | 0.055673383 |

两次运行均为 G0–G4 PASS。G4 为配对种子参考结果，未提供独立确认集。首种子的初始化哈希、采样摘要和总损失与历史记录一致。两个种子的训练前后权重均发生变化。Pairwise Accuracy 接近 0.5，本次一轮训练只能说明执行路径与复现通过，不能证明模型已收敛或取得科研改进。

## 复现检查

| 记录 | 实际复核 |
|---|---|
| Code Version | 两次独立快照提交 e55d985 与 66a07f5，内容清单相同。Harness 含未提交的 P3 变更，另存逐文件哈希 |
| Dataset Version | 两份 TSV 的 SHA-256 相同，执行后原件未变 |
| Config / Seed | 第二次从首次保存的 task.resolved.json 重新解析任务，并断言配置、环境、种子和 checkpoint 文件哈希逐项一致。每个种子的三元组采样摘要逐项相同 |
| Environment | Python 3.11.17、PyTorch 2.14.1+cu126、NumPy 2.4.6，屏蔽 CUDA。环境与协议契约哈希一致 |
| Protocol | 两次相同，固定 train-only mask、full_sort、K=10、同分排序和用户聚合 |
| Checkpoint | 权重严格回读。两个种子的参数张量摘要和序列化文件 SHA-256 在两次运行中均分别一致 |
| Metrics | 逐种子训练统计和全部验证指标精确相等，耗时不作为复现相等条件 |

复现范围限于同一台机器、同一环境。完整命令见[使用手册](manual.md)。
