# P4 用户手册

[总览](README.md) · [架构](architecture.md) · [TaskSpec 和接入契约](../../README.md)

在项目根目录的 PowerShell 中执行。要求 Python 3.11+、Git、PyYAML、filelock。全量测试另需 pytest、PyTorch 与 NumPy。以下命令使用 CPU 和离线输入，不需要 API Key。使用新目录保留旧实验。每条命令若出现非零退出码，先检查失败输出。

## 复跑验收并汇总证据

本机 PowerShell 的 python 可能指向 WindowsApps。以下命令直接指定已验证的解释器。之后的分项命令假定已激活正确的 Python 环境。

```powershell
$py = "E:\AI\envs\torch-learning\python.exe"
$source = "E:\AI\rec-learning\week02-bpr"
$root = "runs/p4-" + (New-Guid).ToString("N").Substring(0,8)
New-Item -ItemType Directory -Path $root -ErrorAction Stop | Out-Null
& $py -B -m pytest -q -p no:cacheprovider --tb=short --basetemp="$root/cases" --junitxml="$root/tests.xml"
if ($LASTEXITCODE) { throw "Regression failed" }
& $py -B acceptance/bpr_smoke.py $source "$root/bpr"
if ($LASTEXITCODE) { throw "BPR replay failed" }
& $py -B acceptance/collect.py $root "$root/verified"
if ($LASTEXITCODE) { throw "Reconciliation failed" }
```

全量回归已包含 A–H，以下命令适合分项运行。核账目录必须尚不存在。确认 tests.json 失败、错误和跳过数均为 0，scenarios.json 八项通过、bpr.json 状态为 PASS，且 reconciliation.json 含五个 Campaign。

## 一键复跑 A–H

```powershell
$e2e = "runs/e2e-$(New-Guid)"
python -B acceptance/scenarios.py $e2e
Get-Content -Encoding utf8 -Raw "$e2e/scenarios.json" | ConvertFrom-Json | Select-Object -ExpandProperty status
python -B mle.py --root $e2e history rec
python -B mle.py --root $e2e champion rec
python -B mle.py --root $e2e episode rec-0004
python -B mle.py --root $e2e skills
$study = (Get-Content -Encoding utf8 -Raw "$e2e/scenarios.json" | ConvertFrom-Json).study.study_id
python -B mle.py --root $e2e study $study
```

脚本只终止自身创建的子 CLI。训练进程在受控标记处停留，供父进程模拟退出。不要手动终止整棵进程树。通过条件为 A 到 H 全部 PASS、Champion 为 rec-0001，研究结果为 REJECTED。查看 `$e2e/rec/rec-0005/verification.json` 可定位维度错误。scenarios.json 只有全部断言完成后才写出，运行器同时汇总了 SQLite 的计数和生命周期事件。

## 真实 BPR-MF

```powershell
$source = 'E:\AI\rec-learning\week02-bpr'
$bpr = "runs/bpr-$(New-Guid)"
python -B acceptance/bpr_smoke.py $source $bpr
Get-Content -Encoding utf8 -Raw "$bpr/bpr-evidence.json" | ConvertFrom-Json | Select-Object status,config
python -B mle.py --root "$bpr/first" champion bpr
```

将 source 指向已有的同版工程。需要 bpr_model.py、negative_sampling.py、train.py、evaluate.py 和 runs/day7_sgd_ml100k 下的 config.json、单轮 history.jsonl、train_pairs.tsv、valid_pairs.tsv。输入缺失时记录为 BLOCKED，不能用模拟分数替代。程序仅运行两次 Baseline，屏蔽 CUDA。对照 first 和 replay 两份 bpr/bpr-0000/record.json。不同运行的快照提交和耗时可以不同，对比内容清单、逐种子参数与指标。详见[真实模型报告](backbone.md)。

## 逐步操作普通 Campaign

仓库的 mock.yaml 是标量演示任务，与上面的 Top-2 验收任务分别运行。

```powershell
$root = "runs/demo-$(New-Guid)"
python -B mle.py --root $root init configs/tasks/mock.yaml
python -B mle.py --root $root baseline demo
python -B mle.py --root $root step demo
python -B mle.py --root $root pause demo
python -B mle.py --root $root resume demo
python -B mle.py --root $root run demo -n 3
python -B mle.py --root $root status demo
python -B mle.py --root $root report demo
python -B mle.py --root $root recall demo "validation error"
python -B mle.py --root $root skills --status CANDIDATE
```

pause 在阶段边界生效。意外退出时保留原目录、代码和环境，先查 status，再执行 resume，完成在途轮次后再指定新轮数。预算耗尽或已达终态时检查 reason。在同一 root 换唯一 campaign_id 可复用历史，独立实验使用新 root。操作 Skill 研究、激活和修订前请查阅[证据要求](../memory-and-skills.md)。不要把密钥、Test 数据或路径写进配置、提案或模型文件。

## 全量回归

```powershell
New-Item -ItemType Directory -Force runs | Out-Null
$id = New-Guid
python -B -m pytest -q -p no:cacheprovider --tb=short --basetemp="runs/p4-$id" --junitxml="runs/p4-$id.xml"
```

pytest 会清理指定的 basetemp，请只使用全新的临时路径，并确保父目录存在。回归包括 A–H 和 PyTorch 合约用例，外部 BPR-MF 数据依赖独立执行。检查 JUnit 里的失败、错误和跳过数。复查本次验收可查阅[用例清单](verified/tests.json)。
