# 早期里程碑和旧版操作说明

> 此页保存原 README 的历史内容。旧命令涉及不同版本的协议、凭据、门禁和运行方式。今天的离线入口、操作范围和门禁见 [当前首页](../../README.md) 和 [结果指南](results-259.md)。历史命令不授予付费、联网或终测权限。

## 历史里程碑

P8 [Research Pipeline V1.0 RC1 快速开始](../../docs/p8/README.md) · [逐项验收](../../docs/p8/release_checklist.md) · [接入指南](../../docs/p8/research_extension_guide.md)。已完成 P7 主基准的五轮本地策略与真实 CPU 训练，真实 LLM 自主运行证据来自 P6.4。使用[文件清单](../../docs/p8/release_candidate.json)复现冻结版本，尚未创建正式标签。

P7 [最小可信 Benchmark](../../docs/p7/README.md) 已通过开发验收。[冻结清单](../../docs/p7/benchmark_manifest.json) 指定 MovieLens 100K 全量排序与 BPR-MF 为主基准，Amazon P6.6 Dev 为兼容性回归基准。普通 Harness L0 已实测，独立终测未执行。详见 [P8 准入条件](../../docs/p7/recommended_next_step.md)。

P6.9 [Research Pipeline V1.0 工程验收与证据矩阵](../../docs/p69/README.md) · [架构与职责](../../docs/p69/architecture.md) · [研究模块接入](../../docs/p69/extensions.md)。工程验收关注候选、验证、归档与复现闭环。P6.6–P6.8 的推荐基准及真实 Pilot 准入单独评估，SASRec 超过 MostPop 不作为工程门槛。

P6.8 [训练动力学诊断与初始化校准](../../docs/p68/README.md) 在 1,500 人开发分区完成五种初始化、五种子和 50 Epoch 对照。较小的物品初始化改善了采样排名，所有方案仍低于 MostPop。

P6.7 [Real Research Agent Pilot 准入审查](../../docs/p67/README.md) 已完成离线 dry-run、资源估算和单批次研究行为审计工具。P6.6 尚未证明基线稳定学习，真实 G0/G1/G2 实验未启动。

P6.6 [推荐基准校准与可靠性审计](../../docs/p66/README.md) 对照历史与独立开发分区，提供覆盖率、四种基线、五种子离线曲线和晋升敏感性分析。当前建议暂缓真实 Agent Pilot。

P6.5 [科研对照实验与复现](../../docs/p65/README.md) 提供七组对照、时间划分、独立终测、技能验证和迁移配置。当前为离线工程验收，详见[研究报告](../../docs/p65/scientific_report.md)。

P6.4 [长程自主实验手册](../../docs/p64/README.md) 与 [验收记录](../../docs/p64/evidence/README.md) 提供单轮复验、五轮 Pilot、Full 准入、预算和恢复流程。真实实验只使用 Validation。

P6.3 [SASRec 受控代码演化与验收记录](../../docs/p63/README.md) 支持 L1 注册变体和 L2 单函数补丁。默认仍为 L0 数值编辑。L2 仅在通过隔离自检的 Linux CPU 环境执行。

P6.2 [研究上下文、诊断证据与配对实验](../../docs/p62/README.md) 新增 `ENHANCED_CONTEXT`。默认保留 `BASIC_CONTEXT`，数值编辑白名单不变。新实验使用新目录和新基线，历史报告可继续读取。

P6.1 [真实 API 连接与 SASRec 第一轮](../../docs/p61/README.md) 支持显式加载本地 `.env`、离线配置检查、单次连通性测试和逐请求用量报告。新检出可复制 [.env.example](../../.env.example) 到 `.env`，已有文件请直接编辑。执行 `python mle.py --env-file .env llm-check` 只校验本地配置。真实请求需要执行 `llm-check --live` 或启动真实 Provider 实验。

P5 [Amazon 实验手册与离线验收](../../docs/p5/README.md) 提供 `backbone/` 下的 SASRec 和 BPR-MF。每个 Campaign 固定一个模型，使用真实 PyTorch 训练、独立验证和双种子确认。可先跑无需 API 的 Baseline，再按需连接真实 LLM。

```powershell
python -m backbone.prepare --model sasrec --output data/amazon-sasrec --device cuda
python mle.py --root runs/amazon init data/amazon-sasrec/task.yaml
python mle.py --root runs/amazon baseline amazon-sasrec
```

默认读取相邻项目 `../rec-learning/SASRec/data/Sports_and_Outdoors.csv` 的前 10,000 位用户。可用 `--csv` 指定文件，CPU 环境使用 `--device cpu`。选择 BPR-MF 时使用 `--model bpr-mf`、新目录和对应的 `amazon-bpr-mf` Campaign。

P4 [集成验收报告](../../docs/p4/README.md) 收录 A–H 闭环、真实 BPR-MF 双次复跑及安全边界。按[用户手册](../../docs/p4/manual.md)可在新目录复跑。

P3 加入跨 Campaign 的 SQLite 记忆库和版本化 Skill。详见 [完整 Schema、检索流程与 A/B 验证](../../docs/memory-and-skills.md)。同一 `--root` 下的 Campaign 共享经验。新版本需新建 Campaign。旧实验保持原样。

```powershell
python mle.py episode demo-0001
python mle.py recall demo "validation error"
python mle.py skills --status CANDIDATE
```

以上命令用于查看下方离线实验完成后的产物。普通 Skill Study 通过后需要显式 activate。P6.5 的 BENCHMARK 路径在独立 A/B 通过后可自动激活，并在指定轮次边界更新快照。

固定 Harness 控制 G0 到 G4，Agent 不能返回验证结论。详见 [验证协议、PyTorch 探针和失败处置](../../docs/verification.md)。V0 实验可以继续查看历史，V1 需要新建 Campaign，旧任务的环境指纹和探针接口与新版本不同。

单 Research Agent、每轮一个 Candidate、固定验证协议。需要 Python 3.11+、Git、PyYAML、filelock。运行测试需要 pytest，真实适配器另需 PyTorch 和 NumPy。可直接在项目根目录运行，无需安装本项目。

## 离线验收

```powershell
python mle.py init configs/tasks/mock.yaml
python mle.py baseline demo
python mle.py step demo
python mle.py pause demo
python mle.py resume demo
python mle.py run demo -n 3
python mle.py status demo
python mle.py champion demo
python mle.py history demo
python mle.py report demo
python -m pytest -q --basetemp="runs/test-$(New-Guid)"
```

同一 ID 不会覆盖旧实验。需要并存多份时，在每条命令的子命令前加同一个 `--root runs/other`。pytest 使用新的独占临时目录，避免覆盖已有产物。只测 Mock 可追加 `tests/test_harness.py`。使用 Windows PowerShell 查看中文 JSON 时按 UTF-8 解码。

示例配置仅演示控制流程。Mock 用一次标量梯度更新计算模拟权重，独立验证入口计算与目标的距离，完全不需要数据集、GPU 和 API。分数与任何推荐算法基准无关。种子 42 用于初筛，43 用于复验。固定 Mock 策略会重复提交退化方向，已失败的相同修改会在再次训练前被拦截。

## 控制和恢复

- 任务按 YAML 所在目录解析路径。初始化后以 SQLite 的任务、实验、事件和 Champion 引用为准。根目录默认是 `runs/<campaign_id>/`。环境和 Harness 源码指纹随任务固定，恢复需使用同一套代码、依赖与解释器。
- `baseline` 只建立一次初始快照。每次 `step` 最多启动一轮，`run -n N` 在终止条件前最多执行 N 轮。根目录下的控制器使用互斥锁。请使用同一根目录管理同一设备。
- `pause` 提交持久化请求，当前原子步骤结束后暂停。中断后执行 `resume`，只完成原先正在执行的一轮。无在途任务时解除暂停，继续实验需另行指定轮数。已完成的结果不会再次晋升。CLI 意外退出后，独立监督进程可继续在限额内完成当前步骤，恢复会复用回执。
- `report` 可重新生成汇总 Markdown、每轮 Markdown、JSON 以及 Champion 镜像。普通 Harness 只做 Validation。P6.5 的独立终测由可信操作者在 StudyRunner 封存后单独执行。
- `harness.sqlite3` 包含 campaign、experiments 和追加式 events 表。每轮目录保存实际工作副本、请求、日志、回执、结果及权重。可用 `git --git-dir runs/demo/versions.git log --all --oneline` 审计版本。无需提交用户工作树。
- 单设备预算以每个子进程占用墙钟秒数保守计算，包含基础检查、训练和验证。Mock 同样计时以测试预算。GPU 显存按 PyTorch 峰值分配量记录，单位 MiB。进程启动、终止与回收可能产生额外开销，实际超时照实入账。API 按请求次数预算，发送前先记账，中断或失败的请求也占额度。Mock 调用也走计数逻辑。
- `min_delta` 为按优化方向折算的绝对改善门槛。首种子、全体均值和追加种子均值分别要求严格改善并达标。全体还需达到 `min_seed_wins` 个配对种子胜出。配置了独立确认集时另验均值和胜数，详见 [G3/G4 规则](../../docs/p69/architecture.md)。可设置 `max_parameters` 与 `peak_gpu_limit_mb`。修复仅针对提案、改码或基础检查，失败尝试保存在同一个实验中。
- 单轮至少需要两次 Provider 调用，预算不足时不开新一轮。若监督进程和工作进程都已消失且无完成回执，恢复会标记中断，按完整预留额度保守记账，保留原 Champion 并停止。没有实现任意训练器内部的 Epoch 级续训。
- 终态不会继续启动实验。需要切换配置、模型、协议或代码时应在新 Campaign 中重新建立 Baseline。

## 接入已有 PyTorch 模型

复制 `configs/tasks/mock.yaml` 到新的任务配置，使用新的 ID，改为 `adapter: torch` 和 `provider: openai_compatible`。填入真实的任务类型、模型名、数据名、指标及预算。现有入口需提供以下 Python 契约，可以通过薄包装调用项目原有实现。

| 参数 | 契约 |
|---|---|
| source_dir | 可信的模型源码目录，只复制明确列出的 Python 文件 |
| allowed_modifications | 相对 Python 文件路径到可修改的模块级数值赋值名列表。每轮替换一个数值，禁止任意 Python 片段 |
| protected_files | 其他需要复制的只读模型依赖文件列表。训练入口和验证入口位于工作区外 |
| dataset_path | 已固定的训练输入文件 |
| validation_path | 独立验证输入文件，仅发给验证入口 |
| protocol | 固定的划分标识、负采样、Top-K 与过滤规则。具体实现由可信验证入口负责 |
| train_entrypoint | 独立 Python 文件，提供 build_model、verification_batch、compute_loss、smoke_test、train |
| confirmation_path | 可选，独立确认验证文件。没有该文件时至少需要两个不同的随机种子才能晋升 |
| verification_loss | 可选，mse、cross_entropy 或 bce_logits，按默认 mean 归约对比探针损失 |
| module_bindings | 可选，从获准的源码赋值名映射到模型属性。请替换示例中的 Mock 绑定 |
| minimum_job_seconds | 单个子进程最低预算秒数，默认 0.01。实际执行受剩余额度和超时上限约束 |
| evaluation_entrypoint | 独立 Python 文件，提供 build_model、evaluate |
| training_config | 固定的 JSON 兼容训练参数，如优化器、批量、轮数、设备 |
| primary_metric / secondary_metrics | 验证入口必须恰好返回这些有限数值指标 |

两个受信任的入口都需要提供 `build_model(source: Path, config: dict) -> torch.nn.Module`，从参数指定的快照加载模型，按配置选择设备。Python 使用隔离模式，入口需显式加载快照中的模块，不要从用户原始目录导入同名模型。入口脚本需自包含或使用已安装依赖。只有列出的文件会做指纹校验。不要把 Test 数据和密钥写进模型文件、数据清单或配置。

- `smoke_test(model, config)` 运行原有基础测试，失败时抛异常。
- `train(model, train_path: Path, config: dict, seed: int)` 原位训练传入模型，返回前恢复所需权重。Harness 在独立进程保存 state_dict。现有训练器需遵守固定训练协议。
- `evaluate(model, validation_path: Path, protocol: dict, seed: int) -> dict[str, float]` 在独立进程中严格加载权重后，以 eval 和 inference_mode 执行。由可信验证脚本负责指标计算。模型只应接收推理所需的特征。
- 运行环境变量 `MLE_REC_ENDPOINT` 指向受信任的完整 HTTPS Chat Completions 地址，`MLE_REC_MODEL` 指定模型，`MLE_REC_API_KEY` 通过环境注入。无需将它们写入 YAML。真实 Provider 会发送允许编辑的源代码、近期摘要及同一根目录内检索到的经验、参考资料和 Skill。请先确认这些内容可发送至指定服务。不要把敏感信息放入指导文本或引用摘要。
- `tests/test_torch_contract.py` 使用无数据集的 CPU 单参数模型演示入口与权重回读契约。

## 边界

普通 L0 和注册变体 L1 依赖可信本地执行。文件白名单、AST 检查和独立子进程限制了自动修改范围，不提供操作系统级隔离。受控 L2 另有 [Linux CPU 隔离与自检要求](../../docs/p63/README.md)，只允许受限的单函数补丁。模型、配置和可信入口均不得包含密钥。真实指标定义与数据划分需要在接入时单独核验。多 Agent 和自动最终 Test 均不在本阶段范围内。
