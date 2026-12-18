# Research Pipeline V1.0 架构

[入口与快速开始](README.md) · [组件证据](capability_matrix.md) · [底层审计与版本范围](../p69/architecture.md)

## 一轮实验的控制权

```text
TaskSpec + 固定源码 / 数据 / 评价器 + 可选 CampaignSpec 或 study
    → Harness.initialize → SQLite + versions.git
    → Baseline → Champion → ResearchContext ← 最近记录 / 检索 / 技能快照
                                ↓
                      ResearchAgent ↔ Provider
                                ↓ 一项修改或弃权
                    Workspace / Mutation / Git
                                ↓
       G0 → G1/G2 → 训练与独立评分 G3 → 追加种子及独立确认 G4
                                ↓
               PromotionPolicy + Harness → 保留或更新 Champion
                                ↓
       对比和失败证据 → Reflection → Memory 事务提交 → 下一轮或报告
                                         ↓
                   Skill 候选 → 独立 A/B → 版本与激活边界
批次内全部 Campaign 终态 → StudyRunner.seal → 受支持协议的独立终测
```

[状态转移](../../src/mle_rec/storage.py)由 [Harness](../../src/mle_rec/harness.py) 串行驱动。基线跳过提案。弃权无训练，失败保留阶段、尝试、修复及占用。可重试错误消耗同一轮的预算。决策先于反思，反思异常不会追改已提交的胜者。单 Campaign 只有一个活动候选，跨 Campaign 无自动调度。

### 信任边界

- 操作者固定任务、数据、训练和评价入口、允许编辑项、预算与依赖。Agent 只能得到裁剪的事实、解释、证据引用和菜单。增强模式校验假设、计划、引用与修改，禁止自报分数或门禁。内部检索与执行权限分开。
- G0 检查父版本、授权差异、协议、数据和预算。G1/G2 共用探针，检查结构、损失、梯度、更新与最小执行。支持项由任务和入口决定。某个子检查 `NOT_VERIFIABLE` 不等于完整语义证明。
- G3 首种子按主指标方向配对，差值须为正且达到最小改进。通过后才追加训练。G4 要求所有配对均值达标、胜出数足够、追加种子子集均值达标。配置 Confirm 时还要重载同一权重，独立确认均值和胜数。单种子且无独立确认时不能晋升。P7 固定最大化 NDCG@10、阈值 0.001、至少 2/3 胜。只有 Harness 能提交指针更新。代理、反思、Test、MostPop 均无表决权。
- P7 信任本机受控 L0。训练、验证进程分开，不保证恶意本机代码隔离。P6.3 的 L2 限通过隔离自检的 Linux CPU。研究循环不需要原始评分或私有标签，研究操作者应限制文件访问。

### 三种入口与持久化

普通 `mle.py` 运行单任务。P6.4 长程准入绑定 L2、诊断和逐阶段前序证明。P6.5 以独立根目录隔离各对照组。P8 在 [验收入口](../../acceptance/p8_campaign.py) 调用 P7 verify，核对归一化 TaskSpec 和 49 项源码，冻结一个本地组，复用 `run_cell`、`Harness` 与 `seal`。只缩短候选上限和替换运行 ID、Provider，保留每个模型的训练与确认门槛。该入口不接受 live，未向旧 Amazon freeze 或 final 传递伪造配置。

`harness.sqlite3` 保存实验、事件、作业预留和状态。`versions.git` 保存父子源码。父目录的 `knowledge.sqlite3` 与实验终态通过同一连接事务提交。派生报告可重建。用原环境恢复原批次，另建根目录进行新研究。Scope 包含模型、输入路径与哈希等，两个任务同名不代表记忆可共享。批次封存绑定源码、任务、执行历史及胜者。完整环境和版本边界见[复现记录](reproducibility_report.md)。
