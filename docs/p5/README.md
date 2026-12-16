# P5 · Amazon 单模型实验手册与离线验收

本阶段验证真实推荐模型、Amazon CSV、现有 Research Agent 接口和固定 Harness 的组合。线下用预设 HTTP 回复代替远端模型生成提案和反思。没有发送源码，没有付费调用。真实 LLM 的研究能力和长期收益尚未验证。

## 运行一个模型

从仓库根目录使用含 PyTorch、NumPy、PyYAML、filelock 的 Python 3.11+，并确保 Git 在 PATH 中。无需把相邻项目加到 PYTHONPATH。

```powershell
$model = 'sasrec'   # 另一次实验可选 'bpr-mf'
$id = "amazon-$model"
$dir = "data/$id"
$csv = '../rec-learning/SASRec/data/Sports_and_Outdoors.csv'
python -m backbone.prepare --model $model --csv $csv --output $dir --device cuda --users 10000 --epochs 3
python mle.py --root runs/amazon init "$dir/task.yaml"
python mle.py --root runs/amazon baseline $id
python mle.py --root runs/amazon champion $id
python mle.py --root runs/amazon report $id
```

- 没有 CUDA 时使用 `--device cpu`。准备器默认 CPU。更换模型时只选一个新名称，重新生成另一份 TaskSpec。重复实验使用新目录和 `--campaign-id`，同步更新后续 CLI 的 ID。准备器拒绝覆盖目录。
- `--users N` 按 CSV 首次出现顺序选择前 N 位用户，扫描全文件以保留完整序列。默认 10,000，`--users 0` 处理全部用户。全量训练未验收，准备阶段会在内存中排序，运行前需核对机器内存和时限。前 N 人可能存在选择偏差。
- `train.tsv`、`validation.tsv`、`manifest.json` 和 `task.yaml` 位于本地忽略目录。YAML 包含源码与探针训练文件的绝对路径，移动机器或目录后请重新准备并初始化。原始 CSV 只读。模型及入口在本仓库内，训练阶段无需读取原项目。
- 同一 `--root` 串行执行并共享 Memory。不同模型各自维护 Baseline 和 Champion。使用不同根目录可隔离记忆和实验预算。每个任务 5 轮、最多 12 次 Provider 调用、每个候选最多修复 1 次、每个作业 1,200 秒、每次实验 3,600 秒、整个 Campaign 14,400 秒。按设备占用墙钟时间计费，峰值限制 6,144 MiB，参数上限 5,000 万。

### 复跑离线闭环

同一份准备好的 YAML 可以单独执行以下命令。它会在新根目录从头建立带 `offline-` 前缀的任务，重跑基线和两个候选。验收脚本针对生成器提供的默认可编辑值。请勿混用真实实验目录。

```powershell
python acceptance/amazon_smoke.py "$dir/task.yaml" --root runs/amazon-offline
python mle.py --root runs/amazon-offline history "offline-$id"
python mle.py --root runs/amazon-offline report "offline-$id"
python -m pytest -q tests/test_amazon.py --basetemp="runs/amazon-test-$(New-Guid)"
```

[验收脚本](../../acceptance/amazon_smoke.py) 仅替换 OpenAI 兼容 HTTP 传输，检查可编辑文件范围、第二次规划对第一轮的检索、父版本、反思、门控、Checkpoint 哈希和 Champion。每个 Campaign 限制为两轮、四次离线回复、零修复。训练、评估、记忆写入和晋升均执行真实路径。`smoke.json` 保存精简证据，`report.md` 和 SQLite 保留阶段详情，作业目录另有 `epochs.jsonl`、`weights.pt` 和 `ranking.json`。

### 后续启用真实 LLM

正式任务使用已有 `openai_compatible` Provider。先在运行终端安全设置 `MLE_REC_ENDPOINT`（完整 HTTPS 聊天补全地址）、`MLE_REC_MODEL` 和 `MLE_REC_API_KEY`。避免将密钥写进 YAML、命令历史或版本库。以下命令会向服务商发送可编辑模型源文件、实验摘要和检索到的上下文，并消耗 API 预算。只在确认服务商与预算后执行。

```powershell
python mle.py --root runs/amazon step $id
python mle.py --root runs/amazon history $id
python mle.py --root runs/amazon run $id -n 2
python mle.py --root runs/amazon report $id
```

P5 验收当时在 `runs/p5-amazon` 下建立了 `p5-sasrec` 和 `p5-bpr-mf` 两个 Baseline，离线预设候选仅在 `runs/p5-offline` 中。P6.1 更新了 Harness 指纹，请保留旧结果并按 [P6.1 手册](../p61/README.md) 使用新 Campaign。

## 模型与协议

| 文件 | 来源与职责 | Agent 可改 |
|---|---|---|
| [sasrec.py](../../backbone/sasrec.py) | 复用相邻 SASRec 的 attention.py、model.py、trainer.py 中的因果多头注意力、Pre-LN 残差块、左填充和共享物品表示 | DIM、HEADS、BLOCKS、DROPOUT |
| [bpr_mf.py](../../backbone/bpr_mf.py) | 复用 week01-pytorch/simple_recommender.py 的双 Embedding 点积，结合 week02-bpr/bpr_model.py 的初始化和正负分差 | DIM、INIT_STD |
| [prepare.py](../../backbone/prepare.py) | 适配 SASRec/sampler.py 的用户序列、去重和留出规则，固定划分、候选集和任务 | 无 |
| [amazon.py](../../backbone/amazon.py) | 受保护的单模型构造和左填充 | 无 |
| [train.py](../../backbone/train.py) | 同一采样逻辑服务于探针和训练，Adam、逐轮损失 | 无 |
| [evaluate.py](../../backbone/evaluate.py) | 单独进程加载估计好的权重，按固定候选打分和排名 | 无 |

只将选中的模型文件和受保护的 amazon.py 放入实验快照。Agent 每轮只能改一个白名单数值，不能切换模型或改训练和评价入口。沿用已有可信入口和文件哈希机制，未提供任意不可信 Python 的系统级沙箱。未修改原来的练习工程、P4 协议、核心控制器或已有任务。

1. 读取 user_id、parent_asin、timestamp，所有评分视为隐式交互。用户内按时间升序，时间相同保留文件顺序，同一物品只保留首次。至少 4 个不同物品才纳入。最后一项留出并丢弃，倒数第二项为验证目标，其余为训练历史。没有向 Agent 或训练程序提供 Test 文件。
2. 仅训练历史建立物品词表，0 为 PAD，用户从 0 编号。目标未在训练词表出现的用户仍参与训练，不计入验证。按用户留出没有全局时间截断。训练负样本从训练词表中排除该用户的全部训练历史，采样不查询未来标签。
3. SASRec 最多使用最近 50 个转移，正负 logits 合并后取平均 BCE，较原练习的正负两项均值相加缩小一半。BPR-MF 遍历全部训练正对，损失为 softplus(负分 − 正分)。均每个正样本配一个负样本。SASRec 直接对候选向量求点积，测试对照全词表打分后 gather。
4. 验证文件每行是用户编号、目标、100 个互异负样本和训练前缀。固定种子 1729，从训练词表排除历史和目标后无放回抽样，不足 100 时跳过并计数。两种模型和每个训练种子共享一致候选集。分数相同按物品 ID 升序，逐用户平均 NDCG@10 与 Hit@10。**这些是采样验证指标，不能与全量排序、原工程有放回采样或 Test 分数直接比较。**
5. G3 先比种子 42 的 NDCG@10，绝对增量至少 0.001 才复验种子 43。G4 要求第二个种子也达到 0.001 且两次均胜过父模型。未设独立确认集，仅验证随机种子稳定性。单个 Gate 通过时仍可能含 NOT_VERIFIABLE 子项，包括自然语言假设因果性、绝对无泄漏和由 Harness 独立核验的损失曲线。

## 实际离线验收

全量回归运行 `python -m pytest -q -p no:cacheprovider --tb=short`，使用独立临时目录，74 项通过，耗时 193.64 秒。新增的 [5 项测试](../../tests/test_amazon.py) 使用小型构造数据检查划分一致性、负样本不足、两种模型的梯度与训练、因果掩码、候选打分和并列处理。下表的指标来自额外运行的真实 CSV 验收。

环境为 NVIDIA GeForce RTX 4060 Laptop GPU、PyTorch 2.14.1+cu126。Sports_and_Outdoors.csv 前 10,000 位用户对应 87,589 条训练交互、45,912 个训练物品。验证覆盖 6,369 人，冷启动目标排除 3,631 人，无负例不足。两个任务的训练与验证哈希分别一致。两个正式基线和离线复跑的逐种子指标一致。每个离线任务均存入 3 条记忆。

| 模型与改动 | NDCG@10 种子 42 | 种子 43 | 结果 |
|---|---:|---:|---|
| SASRec 基线 | 0.045665 | 0.043129 | 保留 |
| DROPOUT 0.5 → 0.2 | 0.045989 | 未运行 | G3 增量仅 0.000325 |
| DIM 50 → 32 | 0.042046 | 未运行 | G3 下降 |
| BPR-MF 基线 | 0.072894 | 0.076241 | 原始版本保留 |
| INIT_STD 0.1 → 0.03 | 0.086020 | 0.096019 | G4 晋升 |
| 基于晋升版本改 DIM 32 → 64 | 0.093794 | 0.095591 | G4 第二个种子下降 0.000428 |

所有候选通过 G0、G1、G2。SASRec Champion 仍为基线，双种子平均 NDCG@10 为 0.044397，Hit@10 为 0.098132。BPR-MF 离线 Champion 的平均 NDCG@10 从 0.074567 到 0.091020，Hit@10 从 0.140917 到 0.160543。此结果只支持本次预设提案在该子集上的表现。没有用它修改默认模型。

原始统计、入口与数据哈希、候选 Git 版本、Checkpoint 哈希、参数量、显存和逐种子分数见 [SASRec 证据](evidence/p5-sasrec.json) 和 [BPR-MF 证据](evidence/p5-bpr-mf.json)。
