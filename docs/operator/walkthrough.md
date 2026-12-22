# 第一次手操｜跟一轮实验从输入走到报告

[先看架构](README.md) · [让助手逐步陪练：用 F](prompts.md)

目的：看清框架如何执行一个决定。**你执行，助手只讲解。** 示例针对本次核查的 `p7-v15`，不是已完成的运行记录。先完成讲解、核实必要缺口并准备独立副本；如候选接口改变，先按 `--help` 和实际代码更新示例，不降级。每次只执行一段，遇到异常立刻停止，保留现场。不要把整页粘进终端。

教学路径：`Active_17`、1 个 Campaign、1 轮候选、8 用户 × 32 物品、1 epoch、合成笔记。脚本给出决策；资料来自本地；训练和独立评价是真实 CPU 计算。**不考核真实 Agent、不做正式对照、不覆盖 P19 技能验证，也不是完整 P20。**

## 0｜环境和入口（不训练）

在新的 Windows PowerShell 会话操作。下列路径是示例，改成 E 步核验过的本地绝对路径。`$lab` 必须是独立操作根，`$code` 是它下面已经重建好的源码目录。不要使用开发仓、旧批次、带密钥或挂载真实数据的环境。先确认已隔离网络，下面的离线变量不能替代网络隔离。Git 和所需 Python 包应已就绪；缺失时先停，不自动下载。

```powershell
$ErrorActionPreference = 'Stop'
$lab = 'E:\ml'
$code = Join-Path $lab 'c01'
$py = 'E:\AI\envs\torch-learning\python.exe'
if (!(Test-Path -LiteralPath $py -PathType Leaf)) { throw '核对解释器' }
Set-Location -LiteralPath $code
$env:PYTHONPATH = Join-Path $code 'src'
$env:PYTHONNOUSERSITE = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'; $env:OMP_NUM_THREADS = '1'
$env:CUDA_VISIBLE_DEVICES = '-1'; $env:MLE_REC_API_KEY = ''
$env:HF_HUB_OFFLINE = '1'; $env:TRANSFORMERS_OFFLINE = '1'
$id = (New-Guid).ToString('N').Substring(0,8)
$inputsDir = Join-Path $lab "inputs\$id"
$runDir = Join-Path $lab "runs\$id"
$outDir = Join-Path $lab "reports\$id"
foreach ($d in @($inputsDir,$runDir,$outDir)) { if (Test-Path -LiteralPath $d) { throw '须用全新目录' } }
& $py -B .\study_runner.py --help
if ($LASTEXITCODE) { throw 'CLI 不可用' }
@'
import sys
from pathlib import Path
import study_runner
from acceptance import p14_rc, p17_sampler, p18_evidence
from mle_rec import v15
root = Path.cwd().resolve()
for m in (study_runner, p14_rc, p17_sampler, p18_evidence, v15):
    f = Path(m.__file__).resolve()
    if not f.is_relative_to(root): raise RuntimeError(f'wrong import: {f}')
print(sys.executable, v15.VERSION, len(p14_rc.candidate()['files']))
'@ | & $py -B -
if ($LASTEXITCODE) { throw '检查副本完整性和导入来源' }
```

检查：应看到 `freeze/run/seal/report`、核准解释器和 `p7-v15`。文件数与本次核准清单核对，不要求永远是某个数字。全程保持同一终端、源码目录和环境。`--root` 指批次根，不是源码目录。

## 1｜只准备输入（第一次写入，不训练）

只调 [fixture](../../acceptance/p17_sampler.py) 和 [note](../../acceptance/p18_evidence.py)，不要跑验收驱动主程序。后者可能立即启动多组实验。任务会记录绝对路径，所以必须先确定源码和数据存放位置。

```powershell
@'
from pathlib import Path
import sys
from acceptance.p17_sampler import fixture
from acceptance.p18_evidence import note, SUPPORTED
from mle_rec.schemas import dump, write
base = Path(sys.argv[1]).resolve()
base.mkdir(parents=True, exist_ok=False)
task = fixture(base)
snapshot = note(SUPPORTED)
write(base / 'note.json', dump(snapshot))
print(task.dataset_name, task.training_config['device'], snapshot['sha256'])
'@ | & $py -B - $inputsDir
if ($LASTEXITCODE) { throw '准备失败，不覆盖已有文件' }
$public = Join-Path $inputsDir 'public'
$task = Join-Path $public 'task.json'
$commitment = Join-Path $public 'commitment.json'
$note = Join-Path $inputsDir 'note.json'
$pin = (Get-Content -LiteralPath $note -Raw -Encoding UTF8 | ConvertFrom-Json).sha256
Get-ChildItem -LiteralPath $public -Name
```

检查：输出为 `synthetic cpu` 和一段摘要，`public/` 有 `train.tsv`、`search.tsv`、`confirm.tsv`、`task.json`、`commitment.json`。`template/` 是辅助输入，`note.json` 是自制说明，不是论文。这里的承诺是无终测标签的占位；`$pin` 是合成快照的内部摘要，不是整文件摘要，也不是可信来源证明。真实运行不能照此自批快照。

## 2｜冻结这批规则（不训练）

```powershell
$freezeArgs = @('--root',$runDir,'freeze',$task,'--protocol','p7-v15','--scripted',
  '--groups','Active','--seeds','17','--rounds','1','--commitment',$commitment,
  '--diagnostics','p7-observe-v1','--training-method','p7-sampler-v1',
  '--method-evidence','sampler-evidence-v1','--corpus',$note,'--corpus-sha256',$pin)
& $py -B .\study_runner.py @freezeArgs
if ($LASTEXITCODE) { throw '冻结失败，先查路径、版本和依赖' }
Get-ChildItem -LiteralPath $runDir -Name
```

检查：单元 `Active_17`，批次中有 `batch.json`、`freeze.json` 和 `frozen-code/`。先解释四件事：`Active` 是策略组；17 是 Campaign 种子；`--scripted` 用本地回复；`--rounds 1` 不含基线。这里没有 `--live`，也没有自动获取论文。**不打算马上做 CPU 训练，可以安全地先停在这里。**

## 3｜只跑基线（首次真实 CPU 训练）

先读完第 4 步再启动。[墙钟预算](../../src/mle_rec/campaign.py) 从 Campaign 开始累计，等待和退出终端也会消耗时间。当前 CLI 未显式设置时默认 3600 秒。不要为了继续手操而改旧批次的时间或记录。

```powershell
& $py -B .\study_runner.py --root $runDir run Active_17 --baseline-only
if ($LASTEXITCODE) { throw '基线命令失败' }
if (!(Test-Path -LiteralPath (Join-Path $runDir 'baseline.json'))) { throw '未建立基线' }
```

检查：应为 `READY` 且候选轮数为 0，`baseline.json` 记录起点。42、43、44 是同一个单元的训练种子。若状态不同，先查看原因，不直接继续。此时当前最优模型就是原模型。

## 4｜从已有基线继续，执行一轮

```powershell
& $py -B .\study_runner.py --root $runDir run Active_17 --resume
if ($LASTEXITCODE) { throw '继续运行失败，保留原根' }
$cellDir = Join-Path $runDir 'arms\Active_17\Active_17'
Get-ChildItem -LiteralPath $cellDir -Name
```

检查：读取状态、停止原因、轮数和调用数，期望 `COMPLETED`、完成 1 轮。确认 `campaign_summary.json`、`budget_ledger.json`，从动作和训练记录回答：诊断看到了什么？读了哪一段？到底修改了什么？发生了训练还是弃权？候选有没有晋升？不要仅凭退出码判断成功。

正常路径是 `diagnose → search → read → submit`。如果相同版本重现 P18 正例，脚本将频次负采样指数设为 1，首种子可能在 G3 被拒，旧 Champion 保留。这不是断言，不能为了复现某个分数重复试验。`--resume` 在这里续接基线，**不证明任意中断都可恢复**。遇到 `PAUSED`、`FAILED`、未知用量或 0 轮完成，先排查，不重开同名单元。

## 5｜封存（这一步后不能继续跑）

```powershell
$receipt = & $py -B .\study_runner.py --root $runDir seal
if ($LASTEXITCODE) { throw '封存未通过' }
$receipt
```

确认批次有 `sealed.json`，将本次打印的回执单独留存，供第 6 步核对。不要用事后重算的值替代第一次收到的回执，不要重复封存。

## 6｜生成开发报告，读出一条结论

```powershell
& $py -B .\study_runner.py --root $runDir report --output $outDir
if ($LASTEXITCODE) { throw '报告失败，检查是否已封存或报告目录已存在' }
$report = Get-Content -LiteralPath (Join-Path $outDir 'development.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($report.live -ne $false -or $report.seal -ne $receipt) { throw '运行方式或回执不一致' }
$report.campaigns[0] | Select-Object method,seed,status,iterations,baseline,best,gain,measured,abstentions
$report.campaigns[0].trajectory | Select-Object round,decision,search,confirm
$report.campaigns[0].gates | ConvertTo-Json -Depth 4
```

检查：报告的 `live` 为假，只有一个单元、没有配对效应。`gain` 是最终获准模型相对基线的增益，拒绝后可能仍为 0。最后请用自己的话说清楚：**谁给了建议、谁执行训练、谁判晋升、为什么这一次不能回答 Agent 是否有用？**

结束。不要执行 `final`，不要把合成任务直接换成 `--live`，不要把手操记录混入正式样本。如果要做第二次练习，重新核准范围、分配新 ID；遇到漂移不要覆盖历史文件或关闭校验。
