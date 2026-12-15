# V1 验证协议

## 启动与产物

从项目根目录运行下面的离线示例。每次新验收使用新的根目录。任务 ID 在同一根目录内唯一。

```powershell
python mle.py --root runs/v1-example init configs/tasks/mock.yaml
python mle.py --root runs/v1-example baseline demo
python mle.py --root runs/v1-example run demo -n 4
python mle.py --root runs/v1-example report demo
```

- SQLite 中每条实验记录的 `verification` 包含 G0 至 G4。每个阶段记录状态、逐项检查、失败项、证据、错误信息、耗时和资源用量。最终写出每轮的 `record.json`、`verification.json` 和 `report.md`。汇总见 Campaign 的 `report.md`。
- `PASS` 表示本任务适用的强制项已满足。无法证明的可选项单独列为 `NOT_VERIFIABLE`。未进入的阶段保持此状态并写明 not reached。缺失必需的 PyTorch 小批次或缺少 G4 复验证据时，不能晋升。
- 每次修复保留原始快照和报告于 `repair_history`。失败模式在 `failure_patterns` 中，Campaign 导出 `forbidden_patterns.json`。推理使用数据库中的历史，手工改写导出的 JSON 不会改变判定。
- G1 和 G2 在一个验证子进程中按顺序执行，共用一次前向和反向的张量及梯度。分阶段耗时由探针测量，按比例分摊子进程墙钟时间，显存使用同一探针峰值。G3、G4 的执行时间为对应训练与评价子进程墙钟时间之和。预算计费只累计每次回执一次。

## Gate 边界

| 阶段 | 自动化检查 | 无法由本阶段证明 |
|---|---|---|
| G0 | 任务与入口指纹、父实验和 Git 父提交、快照文件集、原始受保护文件、按白名单重建的精确修改、训练与验证输入哈希、预算准入 | 未登记的外部依赖、真实数据划分质量 |
| G1 | 结构化修改与实际代码一致性。PyTorch 探针检查输入输出形状、Embedding 调用、参数梯度、Loss、可选负样本排除 | 假设的因果机制、所有样本均无泄漏、未探测到的分支 |
| G2 | 入口导入、初始化、前向、标量损失、反向、SGD 更新、有限性、受信任 smoke_test、可获得时的 CUDA 峰值 | 任意训练器的完整收敛性和所有批次的显存峰值 |
| G3 | 首个种子正式训练、独立进程重建模型并严格加载权重、固定 Validation 主次指标键和有限值、参数量、训练时间、资源约束及初步改善 | 未提供的逐 Epoch 曲线和人工指标定义是否合理 |
| G4 | 使用相同配置和配对种子对比已存 Champion，按需在确认文件上独立评价各 Checkpoint，复核资源 | 仅凭文件不同无法证明样本互斥，跨种子稳定性无法证明跨分布泛化 |

Mock 使用标量解析更新检查，缺少真实张量、Embedding、反向传播及 GPU 的项目据实标记。真实模型只会使用可信入口提供的训练探针。入口应复用正式训练中的前向与损失函数，不应提供专门绕过检查的实现。静态分析不能证明任意入口忠实使用全部配置。

## PyTorch 验证契约

受保护的训练入口增加两个函数。完整的 CPU 示例在 [测试文件](../tests/test_torch_contract.py)，更多梯度和维度反例见 [验证测试](../tests/test_verification.py)。

可在 TaskSpec 中通过 `module_bindings` 将可修改赋值绑定到模型属性，例如 `"model.py:HIDDEN_SIZE": "encoder.0.out_features"`。Harness 从快照读取期望数值，并在构建出的模型上逐层读取属性，缺失或不一致会导致 G1 失败。真实任务需要替换 Mock 绑定。未配置时模型结构检查单独标记为 `NOT_VERIFIABLE`。

- `verification_batch(config, seed)` 返回一个小批次字典，不含 Test 或确认集数据。所有张量与 build_model 返回的模型在同一设备上。
- `args` 为张量列表，按顺序调用 `model(*args)`，当前契约要求返回单个张量。
- `input_shapes` 给出逐张量预期形状，`output_shape` 给出输出预期形状，均由可信入口预设。不要根据待测输出反推期望值。
- `target` 是参考损失所需的目标张量。`compute_loss(prediction, batch, config)` 返回与模型计算图相连的有限标量。配置 `verification_loss` 后再与 PyTorch 默认平均归约的参考函数比较。未配置时仅验证数值及求导能力。
- 可选 `negatives` 与 `forbidden_ids` 都是二维整数张量，按行给出抽样 ID 和不允许的 ID。检查只覆盖这批样本，不验证全量采样概率。
- 探针覆盖所有要求梯度的参数。存在条件分支时，请设计能激活预期分支的小批次。未使用参数或某个要求梯度的参数没有梯度会失败。允许个别参数梯度为零，但禁止所有梯度都为零。G2 使用独立 SGD 探针验证更新，不更改正式优化器或 Champion。
- `smoke_test(model, config)` 运行原有的基础检查。探针进程退出后，正式训练在新进程重新设置种子并构建模型。

## 晋升与预算

1. 首个种子在 G3 计算方向归一化的主指标差，maximize 为候选减父模型，minimize 相反。改善须严格大于零并达到 `min_delta`。表现不足立即拒绝，跳过 G4。
2. 其余种子按顺序训练与评估。全部配对均值和额外种子的平均改善都需严格为正并达到阈值，同时所有种子的获胜数须达到 `min_seed_wins`。首轮 Baseline 保存相同种子的参考权重与分数。
3. 若配置 `confirmation_path`，相同独立评价器对各个种子的权重读取独立确认验证文件。均值和获胜次数必须再次满足阈值。该文件的哈希须与训练和常规验证文件不同。分割由提供数据的人核验，禁止使用 Test。确认结果仅存入可信档案，Agent 获取状态和失败类型，不获取确认文件名、样本或分数。
4. 只有一个种子且没有确认文件时允许建立 Baseline，不允许晋升候选。未提供确认文件时只报告随机性稳定性。反复用到的确认集属于模型选择数据，不得充当最终 Test。
5. G0 和 G4 以 `minimum_job_seconds` 做最低准入估算。每次启动再按 Campaign、Experiment 和单次超时中的最小额度预留。估算不保证完整训练能在限额内结束。所有尝试包括失败和修复都记账。

## 失败分类与反馈

| 类型 | 处理 |
|---|---|
| PROTOCOL_FAILURE | 停止执行，保留安全事件和原 Champion |
| SEMANTIC_FAILURE | 将失败检查名反馈给同一个 Agent，受修复次数和调用预算约束 |
| EXECUTION_FAILURE | 在正式训练前可有限修复，失败的探针不能进入训练 |
| TRAINING_FAILURE | 记录正式训练或离线评价错误，放弃当前候选 |
| PERFORMANCE_FAILURE | 拒绝并登记精确失败模式，阻止同一 Champion 下的相同修改重复消耗训练预算 |
| RESOURCE_FAILURE | 拒绝当前候选，超时或预算耗尽时终止 Campaign，不擅自减小正式实验规模 |
| INFRASTRUCTURE_FAILURE | 停止并记录异常。没有可结算回执时挂起，待 resume 核对 |

Agent 只接收最近实验的结构化摘要，包括上轮修改、检查项诊断、常规验证指标变化、资源变化、失败模式和重复方向。每个模式绑定任务、数据、Backbone、协议指纹、父提交和实际修改。相同失败的重复拦截不会提高证据置信度。只有完全匹配过往性能失败的修改会被自动跳过，其他类别用于诊断。没有跨任务全局禁令，也没有第二个 Agent。
