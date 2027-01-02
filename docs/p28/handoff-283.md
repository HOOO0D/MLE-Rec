# P28.3 推荐实验环境整合

[开发入口](../../README.md) · [推荐环境](../../benchmarks/recommendation/) · [版本清单](core-283.json) · [上一版差异归档](p282-originals.zip)

本阶段只调整代码归属、路径绑定、来源校验和验收工具。单 Agent 每轮最多一个候选，仍允许弃权。未改搜索空间、预算、自动重试、G0–G4、晋升阈值、技能验证和激活标准。真实模型调用和费用均为零。未访问真实 Test 或终测保管区。

## 从实验入口读到结果

1. [StudyRunner](../../src/mle_rec/study_runner.py) 负责锁、批次与恢复。[实验设计](../../src/mle_rec/experiment/design.py) 调用 [P7 协议](../../benchmarks/recommendation/protocols/p7.py) 校验任务、种子、公开分片和来源。授权仍由框架核发，推荐环境不能替换种子。
2. [ResearchAgent](../../src/mle_rec/agent.py) 按 [研究空间](../../benchmarks/recommendation/interventions/space.py) 做出科研决策。[Harness](../../src/mle_rec/harness.py) 拥有训练、评价、预算和晋升裁决权。[Workspace](../../src/mle_rec/workspace.py) 只按任务声明复制候选文件。
3. [作业绑定](../../src/mle_rec/experiment/jobs.py) 进入 [推荐适配器](../../benchmarks/recommendation/adapter.py)。[训练参数](../../benchmarks/recommendation/training/jobs.py) 和 [评价参数](../../benchmarks/recommendation/evaluation/jobs.py) 分别选择输入。训练拿到前缀数据，评价必须有检查点，只拿当前 Search 或 Confirm 路径，剔除训练文件路径。评估不修改冻结配置。受控 SASRec 路径继续由可信代理分开推理和打分。
4. [Worker](../../src/mle_rec/worker.py) 从受信目录加载采样、评分、目标函数及诊断。路径由框架固定，模型不能指定动态模块。[完整性检查](../../src/mle_rec/p7_integrity.py) 核对权重、试验记录和父代，后续交给原有反思、记忆、技能验证和封存流程。

| 原位置 | 当前归属及用途 |
| --- | --- |
| `backbone/` 模型、组件与评分初值 | [backbones](../../benchmarks/recommendation/backbones/) 包含 BPR-MF、SASRec、工厂、组件和 score.json |
| `backbone/prepare.py`、`benchmark.py`、`benchmark_p7/prepare.py` | [datasets](../../benchmarks/recommendation/datasets/) 区分 Amazon 数据准备和 MovieLens 开发任务 |
| `backbone/train.py` 和 Worker 中的 BPR 目标函数 | [training](../../benchmarks/recommendation/training/) 管理训练、损失和正则化 |
| `benchmark_p7/evaluate.py`、`backbone/evaluate.py` | [evaluation](../../benchmarks/recommendation/evaluation/) 分别执行全目录和采样评价 |
| 原框架中的 sampling、scoring、diagnostics | [interventions](../../benchmarks/recommendation/interventions/) 和 [diagnostics](../../benchmarks/recommendation/diagnostics/) 实现干预与测量，原 Python 名保留兼容导入 |
| `benchmark_p7/` 的校准、报告和复核 | [protocols](../../benchmarks/recommendation/protocols/) 管理 P7 规则和来源 |

本次移除了两个旧的开发根目录。历史程序依赖旧导入名时，应重建对应版本。新任务使用新入口路径，不能在原冻结批次中替换路径。框架仍保留 P7 权限检查、证据复核及受信 Worker 加载逻辑。该结构没有开放任意插件，也没有新增操作系统级沙箱。

## 来源与恢复

- 本地迁移前备份 `runs/t283/before.zip` 包含 1,004 个开发文件，SHA-256 为 `b634ea14047e6176ddc523e05656d60042bc520fb596ec49b613ae8271511c84`。保留进入本阶段时的 P28.2 工作区变更。
- [P28.3 清单](core-283.json) 的 SHA-256 为 `0f252bcb13511ff7c17052ff1f4c59feb9bd31ea212a27cd17f4c9bc68e08c55`。独立导出共 223 文件，含清单及构建器。52 个旧文件组成恢复差异包。通过 `--p282` 恢复的 216 个文件与原独立导出逐字节相同。
- [P7 来源映射](../../benchmarks/recommendation/protocols/anchors.py) 保留旧清单的十项校验。准备、校准、检查、报告四个模块分别绑定新旧摘要。对照历史协议时只在副本中转换已核准的准备程序摘要。原始任务和证据不变。新报告对照当前完整推荐环境清单，混用清单或篡改协议会失败。旧报告的 Harness 摘要仍须由对应版本验证。
- 首次导出时使用全新目录。下列命令可在仓库根目录复核本次保留的副本。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
& $py -I -B -S ops/p25/release.py --verify runs/t283/core
& $py -I -B -S runs/t283/prior/ops/p25/release.py --verify runs/t283/prior
& $py -I -B -S ops/p25/accept.py tests/test_recommendation.py
```

## 行为对照

使用 P27.5 的 MovieLens-100K 公开开发输入，在独立 P28.2 与最终 P28.3 中分别调用 Harness 的 baseline。只在新任务对象上改写源码目录、训练及评价入口。BPR-MF 保持 DIM 32、INIT_STD 0.1、83,648 个参数及原 P7 训练配置。两次均为 CPU、READY 和零模型调用。另有一次中间版三种子基线，不计入最终对照。

| 种子 | Search NDCG@10 | Recall@10 | Hit@10 | Confirm NDCG@10 | Recall@10 | Hit@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 42 | 0.064739449 | 0.106374536 | 0.184042553 | 0.062457274 | 0.109739494 | 0.192144374 |
| 43 | 0.065852806 | 0.106358916 | 0.186170213 | 0.063455678 | 0.101372039 | 0.180467091 |
| 44 | 0.063681759 | 0.110472391 | 0.187234043 | 0.057009817 | 0.097070569 | 0.174097665 |
| 平均 | 0.064758004 | 0.107735281 | 0.185815603 | 0.060974256 | 0.102727367 | 0.182236377 |

原始精度对照保存在 `runs/t283/old/comparison.json` 和 `runs/t283/final/comparison.json`。6 个权重张量摘要、18 个指标、种子及设置与原版和 P27.5 基线完全相同。以独立排名计数法重算最终权重的全部 18 个指标，最大绝对误差为 0。新旧准备摘要均在绑定新路径的公开开发任务副本中通过验证。没有重新生成真实数据划分。

## 离线回归

| 最终回执目录 | 范围 | 通过 |
| --- | --- | ---: |
| `runs/qa-0daae2b0` | 模型、采样、评分、诊断、P7、训练与评价、Harness | 159 |
| `runs/qa-6f0e07bd` | 配置、调度、授权、恢复、三种模拟研究流程和封存 | 39 |
| `runs/qa-09993407` | 矩阵、历史、成对独立验证、技能生命周期及旧链路 | 101 |
| `runs/qa-6b1189a1` | 推荐环境契约、独立导出、离线入口及历史版本恢复 | 45 |

共 344 个互不重复的测试编号，逐项核对 setup、call、teardown 和 XML。首次测试暴露了 SASRec 夹具对旧训练目录的依赖，已修复。Windows 两次打开测试回执时遇到文件占用，验收工具改用单个逐行刷新的句柄。一次 P9 用例在中断前报错，单测和完整重跑均通过，未能从中断回执确认原因。未计入中断或重复组。

本次为针对性离线回归，六轮流程使用合成数据与模拟响应。未重新验证在线 DeepSeek、真实 SASRec 数据训练或系统级隔离。P28.4 可以在上述独立副本与回执基础上拆分 Harness，本阶段到此停止。
