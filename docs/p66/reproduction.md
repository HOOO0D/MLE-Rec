# P6.6 离线复现与预算

在仓库根目录使用 Python 3.11+、PyYAML、filelock、torch、NumPy 和 pytest，作图另需 matplotlib。下列为 PowerShell 命令。本次 Windows 运行环境为 Python 3.11.17、PyTorch 2.14.1+cu126、NumPy 2.4.6、matplotlib 3.11.2 与 RTX 4060 Laptop GPU。源仓库基准提交 `9bdebbe7d9c94e2493f56261a5e69e90bbf33428`，本次新增脚本的实际哈希见 [清单](dev1500/manifest.json)。

## 已执行的离线工作

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
$csv = '..\rec-learning\SASRec\data\Sports_and_Outdoors.csv'
$root = "runs/p66-$(New-Guid)"
& $py -B -m calibration.audit --csv $csv --sample-seed 66 --legacy --sizes 1500 5000 10000 20000 50000 --out "$root/audit"
& $py -B -m calibration.curves --csv $csv --users 1500 --sample-seed 66 --epochs 1 3 5 10 20 --seeds 42 43 44 45 46 --paired --device cuda --out "$root/dev1500"
& $py -B acceptance/calibration_figures.py "$root/audit" "$root/dev1500" "$root/figures"
```

按本机调整解释器和 CSV 路径。CPU 可改为 `--device cpu`，另建输出目录。旧目录会拒绝写入。所有采样均固定种子，GPU 浮点数、不同硬件和版本可能导致微小差异，耗时和峰值需重新实测。没有自动安装依赖、读取 .env、启动研究组或远程请求。训练只使用开发用户，人数不足会报错，审计中请求规模超出池大小时标为 NOT_RUN。

复核公开清单需要本机已有 P6.5 的 1,500 人公开 task.yaml。此文件位于被 Git 忽略的 data 下。没有它时仍可完成上面所有工作，并按已发布的 [checks.json](checks.json) 比对哈希。下列命令重建两组训练和验证文件并核对哈希，独立计算 MostPop，未读取私有目录。

```powershell
& $py -B acceptance/calibration_checks.py --csv $csv --public data/p65-public/task.yaml --smoke "$root/dev1500" --out "$root/checks.json"
```

图表可以直接从仓库已发布 CSV/JSON 重新生成。校准只在临时目录存放明细数据，保存各轮测量，不保存可续训权重。每个种子每种模型只做一次连续训练。若需第 50 轮，另起目录从第 1 轮开始并显式列出全部记录点。

## 设备实测

[原始日志](dev1500/training.csv) 中 epoch_seconds 是本轮训练时间，train_seconds 是本轨迹到该轮的累计纯训练时间。CUDA 在训练计时结束前同步。测量表的两段重复同一训练账目，不可重复相加。eval_seconds 含候选解析、打分及收集排名，重合度另算。peak_mib 是该轨迹自重置以来含评估的 PyTorch 峰值分配显存，CPU 为空，不能代表整卡占用。

| 1,500 人、每种子 | 参数 | 1 轮累计秒均值 | 10 轮 | 20 轮 | 最高 MiB |
|---|---:|---:|---:|---:|---:|
| SASRec | 397,700 | 0.195 | 1.264 | 2.462 | 55.29 |
| 弱位置变体 | 397,700 | 0.120 | 1.182 | 2.373 | 54.44 |
| BPR-MF | 284,480 | 0.062 | 0.290 | 0.532 | 27.14 |

15 次连续训练共 26.84 秒，162 行评估计时合计 2.43 秒，整个校准入口耗时 38.35 秒，含读表、建模和临时文件处理，不含 Python 启动、独立全表审计、核验和回归。随机和 MostPop 在 CPU 打分，无可训练参数。首次调用有预热成本。完整训练矩阵、正式 Harness 进程开销、远程设备和付费 API 成本均未测量。

## 扩容命令与估算，均为 NOT_RUN

每次单独选择一个规模，先测 5,000 人一颗种子的吞吐，再评估是否有足够设备时间。以下命令均只运行离线基线和配对变体。

```powershell
& $py -B -m calibration.curves --csv $csv --users 5000 --epochs 1 3 5 10 --seeds 42 --paired --device cuda --out "runs/p66-5k-$(New-Guid)"
```

建议的下一轮开发校准命令如下。

```powershell
& $py -B -m calibration.curves --csv $csv --users 20000 --epochs 1 3 5 10 20 50 --seeds 42 43 44 45 46 --paired --device cuda --out "runs/p66-20k-$(New-Guid)"
```

同样可以单独指定 10,000 或 50,000 人，每次使用新目录。不加 `--paired` 时只跑四个基础方法。没有默认训练矩阵。

| 开发计划 | 单种子训练步数换算秒 | 全部种子纯训练估算 | 建议先预留墙钟 |
|---|---:|---:|---:|
| 5,000 × 10 轮 × 1 种子 | 8.9 | 9 秒 | 2 分钟 |
| 20,000 × 20 轮 × 5 种子 | 69.6 | 5.8 分钟 | 20 分钟 |
| 20,000 × 50 轮 × 5 种子 | 174.1 | 14.5 分钟 | 45 分钟 |
| 50,000 × 50 轮 × 5 种子 | 433.2 | 36.1 分钟 | 2 小时 |

按同卡 Smoke 的每步均价外推。记 U 为合格用户数、T 为训练交互数、E 为最后轮数。每种子三条轨迹纯训练秒数约为 E/20 × [(2.46185+2.37329) × ceil(U/128)/12 + 0.53249 × ceil(T/1024)/9]。预算行互为备选，20 轮成本包含在 50 轮连续训练中。更大词表会提高稠密 Adam 更新成本，验证人群增长也会增加打分开销。预留时间是规划建议，未作强制超时，不能据此外推正式 Campaign 或推定显存可用。先在目标设备复测，超出预算应停止扩容。

## 测试

```powershell
& $py -B -m pytest -q tests/test_calibration.py tests/test_amazon.py tests/test_scientific.py --basetemp="runs/p66-focused-$(New-Guid)"
& $py -B -m pytest -q --basetemp="runs/p66-regression-$(New-Guid)"
```

首次 Smoke 在 MostPop 进入评价器时缺少 worker 的 amazon 导入路径，训练尚未开始。已补齐局部导入路径，用新目录重跑。首次相关测试把合成数据中的 242 种物品误计为 241，修正夹具断言后复跑。各次目录单独创建，未改写历史记录。

| 本次 Windows 离线回归 | 通过 | 失败 | 跳过 | 秒 |
|---|---:|---:|---:|---:|
| 原套件，新增用例收集前 | 144 | 0 | 0 | 406.60 |
| 相关三文件，修正后 | 17 | 0 | 0 | 50.19 |
| 完整套件，含六项新增测试 | 150 | 0 | 0 | 398.79 |

[新增用例](../../tests/test_calibration.py) 覆盖去重与稀疏度、分区和抽样、历史候选逐字节一致性、冷目标保留、稀疏候选、配对边界和缺种子、连续训练与评估模式、负采样、掩码、损失及全词表打分对照。另核对 330 行覆盖统计的分母、300 行训练和 162 行评价记录、开发样本选择指纹、源码哈希、文档链接和两幅图。真实 GPU 测量来自上述 Smoke，测试夹具不依赖本机数据或 GPU。
