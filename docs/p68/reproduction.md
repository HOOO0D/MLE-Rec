# P6.8 复现与验收

## 实际环境

基准为 `e7d92004fe0d75f76cc0bd364bf853c4d3da2b2c`。开始时 main 工作树干净。仅新增 [dynamics](../../dynamics/) 模块、[测试](../../tests/test_dynamics.py)、报告与首页链接。项目原始训练、评价、Harness 和 P6.6 校准源码未改。运行环境为 Windows、Python 3.11.17、PyTorch 2.14.1+cu126、CUDA 12.6、NumPy 2.4.6、本地 NVIDIA GeForce RTX 4060 Laptop GPU。作图另需 matplotlib。

[主实验清单](dev1500/manifest.json) 包含环境、原始数据、用户选择、训练文件、两份验证文件、模型与训练诊断源码指纹。原 CSV 使用默认相邻路径 `../rec-learning/SASRec/data/Sports_and_Outdoors.csv`。加载时按 P6.6 开发抽样种子 66 和原时间规则从本地 CSV 重建，校验 CSV、选择、训练和候选哈希，不一致则停止。只使用训练、Search、Confirmation。临时数据在本地清理，未读取 vault、调用 heldout、生成末段候选、访问 Final Test 或连接云服务。

## 已执行命令

在仓库根目录，PowerShell 下使用下列命令。脚本拒绝已存在的输出目录。仓库内已经有这次输出，复跑请按下一节改用新目录。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -B -m dynamics.run --device cuda --methods I0 I1 I2 I3 I4 bpr-mf --mode smoke --out docs/p68/smoke
& $py -B -m dynamics.run --device cuda --methods I0 I1 I2 I3 I4 bpr-mf --mode matrix --out docs/p68/dev1500
& $py -B -m dynamics.report docs/p68/dev1500 docs/p68/analysis
```

先验证 Smoke，再独立从头执行五种子矩阵。未在短程权重上续训。Random 和 MostPop 没有更新步骤，分别按各模拟种子和固定计数运行一次，两段分开，存为 epoch=0，在其余检查点复用作参照。

## 安全复跑

```powershell
$root = "runs/p68-$(New-Guid)"
& $py -B -m dynamics.run --device cuda --methods I0 I1 I2 I3 I4 bpr-mf --mode smoke --out "$root/smoke"
if ($LASTEXITCODE -ne 0) { throw 'Smoke failed' }
& $py -B -m dynamics.run --device cuda --methods I0 I1 I2 I3 I4 bpr-mf --mode matrix --out "$root/dev1500"
if ($LASTEXITCODE -ne 0) { throw 'Training failed' }
& $py -B -m dynamics.report "$root/dev1500" "$root/analysis"
```

数据路径可传 --csv，必须匹配原清单。默认设备为 CPU，需显式选择 cuda。训练器要求明确指定方法和模式，汇总器针对完整六方法矩阵。只重新作图和核验时，直接将报告命令的输入改为 docs/p68/dev1500，输出仍用新目录。原始记录按每个检查点保存统计量和分布，未保存可续训权重。

## 随机流和数值核验

清单和汇总校验对文件原始字节计算 SHA-256。局部 Git 属性为本期 CSV、JSON 和诊断代码固定 LF。历史代码沿用原仓库的换行策略，跨平台核查源码指纹时需考虑换行差异。

1. [Smoke](smoke/manifest.json) 为种子 42、Epoch 0/1/3。六个方法各执行一次带诊断和一次关闭诊断的独立训练。两侧均保留只读输入哈希钩子，关闭时给原始训练器传 observer=None。六对的逐轮损失、最终权重哈希、训练输入与 RNG 指纹完全一致。所有数值有限，峰值约 63.22 MiB，入口耗时 15.34 秒。
2. 正式小矩阵为 42–46，每个种子 I0–I4 的全部非物品初始参数哈希、首次和末次 Torch RNG 哈希、实际每批次输入与前向前 CPU/CUDA RNG 的顺序哈希均相同。哈希覆盖输入、正例、训练负例及前向前随机状态。BPR-MF 的批次和目标不同，只做自身开关一致性对照。每个记录点检查 padding 行。
3. 固定探针使用自有 Python RNG。评估时利用 fork_rng 隔离 Torch 随机状态，恢复每层原始训练标志，autograd.grad 不改已有梯度。诊断不使用训练器的局部抽样器。原训练器按种子进行一次连续训练；通过 observer 读取反向结果与轮末状态。
4. [汇总校验](analysis/checks.json) 对照 P6.6 的 I0、BPR-MF、MostPop 和 Random 共 112 行已有结果，两项排名指标最大绝对差为 0。主矩阵含 1,500 行逐轮日志、210 行诊断、1,120 行模块统计、432 行开发验证、1,728 行分层结果和 210 对正负直方图。跨不同硬件、库版本或驱动不承诺逐位一致。

## 资源实测

| 方法 | 每种子 50 轮训练秒均值 | 第 50 轮两段评价合计秒均值 | 轨迹最高 MiB |
|---|---:|---:|---:|
| I0 | 6.494 | 0.035 | 63.22 |
| I1 | 6.440 | 0.036 | 62.19 |
| I2 | 6.542 | 0.038 | 62.19 |
| I3 | 6.562 | 0.036 | 62.19 |
| I4 | 6.502 | 0.037 | 62.19 |
| BPR-MF | 1.573 | 0.026 | 29.32 |

主矩阵入口共 199.21 秒。30 条训练轨迹累计 170.57 秒，210 个记录点的两段验证合计 8.06 秒，其余检查点诊断 8.65 秒。入口还包含扫描、数据准备、建模、静态基线和写表。训练时间以原训练器每轮起点计至轮末同步，包含批次哈希和实际梯度读数，排除轮末探针。train_seconds 和 optimizer_steps 为累计值。validation_seconds 为该点两段评价之和，含候选读取、排名及记录。显存是每条轨迹自重置以来 PyTorch 峰值分配，含固定探针及参数快照，不等于显卡总占用。回归在部分训练期间并发运行，计时仅供本机资源规划。

## 自动化测试

```powershell
& $py -B -m pytest -q tests/test_dynamics.py tests/test_calibration.py tests/test_amazon.py --basetemp="runs/p68-focused-$(New-Guid)"
& $py -B -m pytest -q --basetemp="runs/p68-regression-$(New-Guid)"
```

相关测试 17 项通过，耗时 8.53 秒。完整回归 **162 项通过，0 失败、0 跳过**，耗时 375.42 秒。新增六项 CPU 测试覆盖非物品权重、初始化尺度、padding、固定候选与训练历史隔离、梯度及模式恢复、开关诊断的完整轨迹一致性、累计步数与位置和数据漂移拒绝。独立汇总器另在实际 GPU 输出上执行，三幅图均检查了渲染结果。
