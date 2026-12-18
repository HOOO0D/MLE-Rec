# P7 · Minimal Trusted Benchmark Construction

**PASS** · 2026-12-18。冻结一个主基准 `ml100k-bpr-basket-v1` 和一个兼容性基准 `amazon-p66-dev1500-bpr20`。前者适用于普通 Harness 的 L0 暖启动排序研究，后者只跑既有协议回归。没有开展 Agent、Memory 或 Skill 对照，也没有给 Test 打分。

[现有基准审计](benchmark_audit.md) · [选择与协议](benchmark_selection.md) · [冻结清单](benchmark_manifest.json) · [逐种子结果](baseline_results.csv) · [成本](cost_report.md) · [验收](acceptance_report.md) · [P8 准入](recommended_next_step.md)

## 实测摘要

| MovieLens 100K 全量排名 | Search NDCG@10 | Confirm NDCG@10 |
|---|---:|---:|
| Random | 0.001935 | 0.001918 |
| MostPop | 0.040368 | 0.046327 |
| BPR-MF，1 epoch | 0.043659 | 0.041643 |
| **BPR-MF，12 epochs** | **0.064758** | **0.060974** |

确定性 MostPop 每段一次。其余为三个种子的均值。Search、Confirm 分别覆盖 940、942 人。每段内所有方法使用相同用户、目标、训练词表与历史过滤。两个预算的模型都以真实 TaskSpec 经过 PyTorchAdapter、独立评分进程及 Harness G0–G4。三种子长训练均在两段超过短训练及随机对照。训练时长作为校准变量，后续正式研究固定 12 轮。

## 直接使用冻结任务

仓库根目录、Python 3.11、Git、PyYAML、filelock、PyTorch 和 NumPy。环境版本见清单。使用原样检出的 LF 源文件，若哈希不一致应核对版本及换行，禁止重写清单绕过核对。使用 [GroupLens 100K](https://grouplens.org/datasets/movielens/100k/) 的 `ml-100k/u.data`，遵循[数据使用条款](https://files.grouplens.org/datasets/movielens/ml-100k/README)。以下为 PowerShell 命令。

```powershell
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$raw = '../rec-learning/week02-bpr/ml-100k/u.data'
$id = New-Guid
$public = "data/p7-$id"
$vault = "data/p7-private-$id"
$root = "runs/p7-$id"
python -B -m benchmark_p7.prepare --raw $raw --public $public --vault $vault
python -B -m benchmark_p7.check "$public/task.yaml" "$vault/commitment.json"
```

按实际位置替换原始文件。每条命令都应先核对退出码，失败时停止。准备器拒绝覆盖已有目录，按固定输入重建，check 只读承诺文件及公开输入，校验配置、训练与两个验证文件、代码和基线表。请将原始文件和私有目录留在可信操作者侧，研究进程仅使用 public 与模型入口。普通 L0 依赖可信本机和文件权限。

已有本机任务为 `data/p7-public/task.yaml`，校准根目录为 `runs/p7-ml100k`，均未提交。新 Campaign 可按以下命令单独建基线，不需 API。该步骤训练三个种子，复核已有产物时可跳过。

```powershell
python -B mle.py --root "$root-campaign" init "$public/task.yaml"
python -B mle.py --root "$root-campaign" baseline ml100k
python -B mle.py --root "$root-campaign" status ml100k
```

## 完整离线复现

下列命令用于独立重建 P7 的八次训练。使用上方新参数和未占用的输出目录。日常 P8 接入不必重跑此流程。只检查已有运行时，设置对应的 `$root` 后运行第三行即可。

```powershell
python -B -m benchmark_p7.calibrate "$public/task.yaml" $root
python -B acceptance/calibration_checks.py --csv ../rec-learning/SASRec/data/Sports_and_Outdoors.csv --public docs/p65/evidence/cpu.json --smoke docs/p66/dev1500 --out "$root/compatibility.json"
python -B -m benchmark_p7.check "$public/task.yaml" "$vault/commitment.json" --runs $root
python -B -m benchmark_p7.report "$public/task.yaml" $root "$vault/commitment.json" "$root/report"
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
python -B -m pytest -q -p no:cacheprovider --basetemp="runs/p7-test-$(New-Guid)" --tb=short --durations=3
```

第二行需要既有 Amazon CSV，只生成兼容性校验。只做主基准时可省略第二、四行。第四行在新目录生成完整交付清单与 CSV，拒绝覆盖。工件中的绝对路径、运行时间、临时 Git 提交与文件序列化哈希可能随运行变化。复现主要比较任务协议、相同种子下权重张量与指标。无需读取 .env，不要运行 step、LLM 探测或旧版 final 来复现 P7。
