# P6.5 科研对照实验

[Scientific Evaluation Report](scientific_report.md) · [冻结协议、盲评量表与资源矩阵](protocol.md) · [组别配置](../../configs/studies/ablation.json) · [迁移配置](../../configs/studies/transfer.json)

当前证据覆盖离线工程验收。G0 真正随机采样，离线 G1–G6 使用固定动作测试上下文、验证与计费路径。真实 LLM、GPU 和正式批量实验均未启动。每次命令只能启动一个显式指定的单元。

## 快速定位

| 批次 | 审计 | 逐 Campaign 结果 | 十项图表 | 完整统计 |
|---|---|---|---|---|
| Mock 七组 | [JSON](evidence/mock.json) | [表](results/mock/report.md) | [HTML](results/mock/figures.html) | [JSON](results/mock/analysis.json) |
| Amazon / SASRec | [JSON](evidence/cpu.json) | [表](results/cpu/report.md) | [HTML](results/cpu/figures.html) | [JSON](results/cpu/analysis.json) |
| SASRec → BPR-MF | [JSON](evidence/transfer.json) | [表](results/transfer/report.md) | [HTML](results/transfer/figures.html) | [JSON](results/transfer/analysis.json) |

下载后在浏览器打开 HTML。每张图都有同目录 CSV。EMPTY 代表缺少适用数据。原始交互、私有标签、权重、密钥和单元工作区均留在本机。审计文件保留了各批次的代码版本与数据指纹。历史批次锁定其执行时的源码，后续修复后的代码用于新批次。

## 本地复现

在仓库根目录使用现有 MLE-Rec 环境，需 Python、Git 和项目依赖。实际模型检验使用 WSL CPU 与 PyTorch。下列命令均为离线模式。每次使用新的目录名。在同一环境中完成 freeze 到 report，切换宿主或修改已冻结的输入会触发一致性检查。使用默认 CSV 时应确认相邻 rec-learning 项目可用，也可传入 `--csv` 指定含 user_id、parent_asin、timestamp 列的源文件。

### 1. 最小 Mock

```sh
python -B study_runner.py --root runs/mock-new freeze configs/tasks/mock.yaml --groups G0 G1 --seeds 711 --rounds 3
python -B study_runner.py --root runs/mock-new run G0_711
python -B study_runner.py --root runs/mock-new run G1_711
python -B study_runner.py --root runs/mock-new seal
python -B study_runner.py --root runs/mock-new report --output runs/mock-tables
python -B acceptance/scientific_figures.py runs/mock-tables
python -B acceptance/scientific_audit.py runs/mock-new runs/mock-tables --out runs/mock-audit.json
```

以 freeze 打印的顺序为准，Mock 无隐藏终测。要复现七组工程压力测试，在 configs/tasks 的同级副本中仅将 distill_interval 改为 2，显式列出 G0 至 G6，种子 711 与 712，每个单元 3 轮。正式协议保留间隔 5。中断后对未封存的同一单元追加 `run <cell> --resume`，保留原始记录。Skill Study 有持久预留，异常中断不会自动重花预算，缺失结果不可激活。

### 2. 真实模型与本地控制策略

```sh
python -B -m backbone.benchmark --public data/public-new --vault data/vault-new --users 1500 --epochs 1 --model sasrec --level L1 --device cpu
python -B study_runner.py --root runs/compare-new freeze data/public-new/task.yaml --groups G0 G1 G2 --seeds 107 --rounds 2 --vault data/vault-new
python -B study_runner.py --root runs/compare-new run G2_107
python -B study_runner.py --root runs/compare-new run G1_107
python -B study_runner.py --root runs/compare-new run G0_107
python -B study_runner.py --root runs/compare-new seal
python -B study_runner.py --root runs/compare-new final --vault data/vault-new
```

`batch.json` 包含研究变量、设备与软件、输入哈希、采样和停止规则。`frozen-code` 是单独的 Git 快照。每个 `arms/<cell>` 有独立的 Archive、Memory、技能库及 Agent Snapshot。确认全部搜索终止后再 seal。可信操作者单独运行 final，使用它打印的结果文件路径代替下列 OUTCOMES_JSON。

```sh
python -B study_runner.py --root runs/compare-new report --outcomes OUTCOMES_JSON --output runs/compare-tables
python -B acceptance/scientific_figures.py runs/compare-tables
python -B acceptance/scientific_audit.py runs/compare-new runs/compare-tables --out runs/compare-audit.json
```

### 3. 跨 Backbone 接口检验

保持同一个 CSV。完成来源搜索后取仅含验证信息的快照。目标组重新初始化，按打印顺序逐个运行并独立封存。

```sh
python -B -m backbone.benchmark --public data/bpr-new --vault data/bpr-vault-new --users 1500 --epochs 1 --model bpr-mf --level L0 --device cpu
python -B study_runner.py --root runs/transfer-new freeze data/bpr-new/task.yaml --groups G1 --seeds 208 --rounds 1 --vault data/bpr-vault-new --snapshot runs/compare-new/arms/G2_107/agent_snapshot.json --variants initial memory
```

正式四组需来源快照具有已验证且适用于目标的 Skill，先核对投影内容再指定 `--variants initial memory skills both`。跨数据集时保持模型不变，更换源 CSV 和对应清单。若目标已用于提炼，不能再作为独立迁移检验。

### 4. 人工盲评和回归

```sh
python -B acceptance/blind_review.py runs/compare-tables/blind_cards.json --out runs/review-template.csv
python -B acceptance/blind_review.py runs/compare-tables/blind_cards.json --reviews runs/a.csv runs/b.csv --out runs/agreement.json
python -B -m pytest -q tests/test_scientific.py
```

第二条命令仅在两位评审完成相同卡片后执行。本次离线卡片为空，[评分模板](evidence/review_template.csv) 只有表头。不得给固定动作编造人工评分。

## 正式执行前

先确定新数据和算力、服务、单价与预算授权。真实服务需在 freeze 和每次 run 显式提供 `--live --env-file .env`，文件在本地配置完整 Chat Completions 地址、模型与密钥。CUDA 任务另在准备时指定设备，终测需 `--gpu`。报表可传 `--gpu-hour-usd`，缺失计价时保持未知。不要把终测目录挂载给研究进程，不向任何 Prompt 附加终测报告。先执行首对 Pilot，按协议核对资源和完整性，再决定后续批次。
