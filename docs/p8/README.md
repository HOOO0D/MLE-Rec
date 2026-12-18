# MLE-Rec · Research Pipeline V1.0 RC1

2026-12-18 · 单 Agent、单父候选、固定验证与可追溯归档。**工程验收支持冻结本地候选版。** [最终结论](final_acceptance_report.md) · [14 项清单](release_checklist.md) · [文件指纹](release_candidate.json)

| 目标 | 入口 |
|---|---|
| 理解系统 | [架构](architecture.md) · [16 个组件与证据](capability_matrix.md) |
| 阅读结果 | [五轮 Campaign](campaign_acceptance.md) · [逐轮记录](evidence/campaign.json) · [故障验收](verification_report.md) |
| 开始研究 | [扩展边界](extensibility_report.md) · [模型、策略、记忆、技能、代理与对照](research_extension_guide.md) |
| 重现实验 | [版本与数据](reproducibility_report.md) · [限制及解锁条件](known_limitations.md) |

## 快速开始

以下 PowerShell 命令从仓库根目录执行。每步先确认退出码为 0。建议使用短路径、新目录和 Git。若使用已解压的独立 RC，直接执行校验。当前开发工作区的 CLI 注释与 P7 字节指纹不同，先生成独立目录，原目录保留不动。

```powershell
$rc = "runs/rc-$(New-Guid)"
python -B -m acceptance.p8_rc --output $rc
if ($LASTEXITCODE -ne 0) { throw 'RC mismatch' }
Set-Location $rc
python -B -m acceptance.p8_rc
```

使用 Python 3.11 和已安装的 CPU 可运行 PyTorch 环境，或在 RC 根目录安装项目依赖。与本次运行严格比对时采用[记录版本](reproducibility_report.md)。不要将已有 runs 用作 pytest 临时目录。

```powershell
python -m pip install -e ".[torch,test]"
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$demo = "runs/demo-$(New-Guid)"
python -B mle.py --root $demo init configs/tasks/mock.yaml
python -B mle.py --root $demo baseline demo
python -B mle.py --root $demo step demo
python -B mle.py --root $demo history demo
python -B -m pytest -q -p no:cacheprovider --basetemp="runs/smoke-$(New-Guid)" tests/test_p8.py
```

## 建立主基准并运行

在 RC 根目录准备 [GroupLens MovieLens 100K](https://grouplens.org/datasets/movielens/100k/) 的原始 `ml-100k/u.data`。按实际位置设置 `$raw`。数据不随候选包分发。[P7 手册](../p7/README.md) 包含使用条款和校准命令。可信操作者保管原始数据、私有目录和访问权限。

```powershell
$raw = 'data/ml-100k/u.data'
$id = New-Guid
$public = "data/public-$id"
$vault = "data/private-$id"
$batch = "runs/primary-$id"
python -B -m benchmark_p7.prepare --raw $raw --public $public --vault $vault
python -B -m benchmark_p7.check "$public/task.yaml" "$vault/commitment.json"
```

只需基线时使用下列三条。完整离线验收会自行建立独立基线，可以跳过此段。

```powershell
python -B mle.py --root "$batch-base" init "$public/task.yaml"
python -B mle.py --root "$batch-base" baseline ml100k
python -B mle.py --root "$batch-base" status ml100k
```

以下命令会运行真实 CPU 训练。使用离线固定选择器，最多五轮且不请求 API。导出器复核封存、基线、记录、上下文与检查点。中断时保留原目录，按[恢复说明](reproducibility_report.md)检查，不能重跑同一根目录的初始化。

```powershell
python -B -m acceptance.p8_campaign "$public/task.yaml" "$vault/commitment.json" $batch --group G4
python -B -m acceptance.p8_evidence $batch "$batch/evidence.json"
$arm = "$batch/arms/G4_801"
Get-Content "$arm/G4_801/campaign_summary.json" -Encoding UTF8
Import-Csv "$arm/G4_801/best_so_far.csv"
python -B mle.py --root $arm history G4_801
python -B mle.py --root $arm episode G4_801-0001
python -B mle.py --root $arm recall G4_801 "performance"
python -B mle.py --root $arm skills --status CANDIDATE
```

上述知识命令面向自己新建的运行，会挂载知识库。只查旧档时优先阅读导出的 JSON。静态建议在 `campaign_spec.json` 的快照内，CANDIDATE 列表可以为空。

## 配置真实连接器

在可信环境中按 `.env.example` 建立本地 `.env`，已有文件勿覆盖。填写 `MLE_REC_ENDPOINT` 的完整 HTTPS 请求地址、`MLE_REC_MODEL`、`MLE_REC_API_KEY`。估价需同时提供 `MLE_REC_INPUT_USD_PER_MILLION` 和 `MLE_REC_OUTPUT_USD_PER_MILLION`。密钥不得写入任务、报告或版本库。

```powershell
python -B mle.py --env-file .env llm-check
```

该命令只做离线配置校验。真实自主运行的旧协议步骤见 [P6.4 手册](../p64/README.md)。P8 不提供 live 开关。P7 单独初始化的普通任务使用真实 Provider，执行 step 或 run 会尝试远端调用。只有获得独立授权并落实[资源条件](known_limitations.md)后才能开始真实请求。本次未执行该操作。

## 结果格式

每个单元的 `campaign_summary.json` 给出终态和停止原因，`budget_ledger.json` 给出调用、缺失用量和时间，`experiment_history.jsonl` 逐行记录提案、变更、门禁、反思和成本。`best_so_far.csv` 的 candidate 可能仅有首种子。查看 `record.json` 的 trials、confirmation 和 verification 判别口径。`memory_summary.json`、`skill_evolution_history.json`、`champion_manifest.json` 关联证据、技能和模型。批次 `sealed.json` 绑定历史与赢家，当前 P7 没有 Test 分数。
