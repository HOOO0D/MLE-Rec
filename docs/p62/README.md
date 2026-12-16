# P6.2 · 研究上下文与诊断证据

任务仍然由固定 Harness 串行执行。SASRec 只允许修改 DIM、HEADS、BLOCKS、DROPOUT，BPR-MF 只允许 DIM、INIT_STD。每次一个数值。没有新增可执行代码生成、搜索策略或训练中验证。

## 验收摘要

[96 项回归与权重一致性记录](evidence/acceptance.json) 显示 0 失败、0 跳过。P6.1 与最终增强基线的 SASRec 种子 42、43 各 26 个状态张量逐元素相等，验证指标完全一致。另有两种模型的 CPU 测试直接对照开启及关闭诊断的训练结果和 RNG 状态。

| 真实训练与固定离线提案 | 配对 NDCG@10 变化 | 判定 | 基线每个种子的局部诊断时间合计 |
|---|---:|---|---|
| [SASRec](evidence/sasrec.json) DROPOUT 0.5 → 0.2 | +0.000325，只有种子 42 | G3 拒绝，PRELIMINARY | 0.070 / 0.092 秒 |
| [BPR-MF](evidence/bpr-mf.json) INIT_STD 0.1 → 0.03 | +0.016452，两个种子均值 | G4 通过 | 0.048 / 0.050 秒 |

局部耗时包含梯度、Embedding 和评分分组计时。完整数据画像及其耗时列在各 JSON 的 profile。基线训练用户 10,000、物品 45,912、训练交互 87,589、验证覆盖 6,369/10,000。上述结果用于检查计算链路。两种上下文均从同一个 SASRec Champion 构造，最终离线配对分别为 6,149 和 22,582 字节，均通过格式与引用校验。

首次真实配对的增强请求返回 HTTP 404。配置只提供服务基址，脚本停止并保留账本。未收到提案时，引用率、机制质量、可证伪性、替代解释、重复率和 Token 成本均无法有效比较。

## 使用

在仓库根目录，以包含 PyTorch、NumPy、PyYAML、filelock 的 Python 3.11+ 执行。示例使用新的任务目录，避免覆盖 P6.1。旧报告及 SQLite 仍可读取，修改 Harness 后不在旧 Campaign 上继续训练。

```powershell
python -m backbone.prepare --model sasrec --output data/ctx-demo --campaign-id ctx-demo --device cuda --context-mode ENHANCED_CONTEXT
python mle.py --root runs/context init data/ctx-demo/task.yaml
python mle.py --root runs/context baseline ctx-demo
python acceptance/context_pair.py runs/context/ctx-demo --output runs/pair-dry
python acceptance/diagnostic_smoke.py data/ctx-demo/task.yaml --root runs/ctx-fixture
```

前四条只建立基线及本地配对示例。最后一条使用新的隔离 Campaign、固定的离线提案和反思，实际运行候选训练。BPR-MF 使用 `--model bpr-mf` 和独立任务 ID。单元测试可运行 `python -m pytest -q tests/test_diagnostics.py tests/test_context.py`。

| TaskSpec 字段 | 含义 |
|---|---|
| context_mode | BASIC_CONTEXT 默认使用 P6.1 规划上下文。ENHANCED_CONTEXT 启用证据引用、结构化提案、反思与弃权。 |
| collect_diagnostics | 由 Amazon 准备器在增强模式下开启。基础模式可加 --diagnostics 开启相同测量。自建 TaskSpec 须显式设置，训练与评价入口须支持 observer 参数，输入须遵守 Amazon 前缀 TSV 契约。 |
| context_bytes | 默认 32768。按实际用户消息 JSON 的 UTF-8 字节数限制，系统指令和 HTTP 包装另计。增强模式优先保留任务、白名单、已启用 Skill 和聚合证据，必要时省略源码正文，再按预算补充历史。必需部分超限则拒绝构造。 |

## 产物与口径

可信代码使用 Amazon 训练前缀、准备器写入 TaskSpec 的 Manifest 字段、原验证进程的评分、原有 Verification Report 和训练作业回执。诊断模块不直接读取原始 CSV、验证目标文件或 Test。主指标、负采样、排序与晋升条件保持 P5 口径。

- `dataset_profile.json` 的 dataset_hash 为 train.tsv 的 SHA-256。U 是去重留出后有训练行的用户数，I 是训练词表大小，N 是训练前缀总长度。密度 N/(U×I)，稀疏度 1−密度，均长 N/U。序列长度为截断前训练历史长度。中位数取中间一项或两项均值，P90/P95 为最近秩。两张直方图分别以物品出现次数、用户交互次数为键，值为对应物品数或用户数。
- Head 取训练流行度最高的 ceil(20%×I) 个物品，同频按训练 ID 升序。Head/Tail 占比以 I 为分母，集中度为 Head 交互数/N。验证覆盖率为符合条件人数/U，排除数为 U 减符合条件人数，分别列出冷目标和负例不足人数。分组映射单独保存在本地 `dataset_groups.json`，两份文件均固定哈希。不会向 Agent 发送物品列表。
- `epochs.jsonl` 保留 epoch、positions、loss，另记录加权 training_loss、学习率、本轮步数、秒数、进程累计显存峰值 MiB、参数量和非有限损失数。首次非有限损失立即写失败行并停止。训练中未安排验证，validation_metric_if_scheduled 为空。没有额外验证调用。少于 5 轮不判平台或慢收敛。最近 4 次相对变化绝对值均 ≤0.5% 标记平台，否则连续下降且每次 ≤2% 标记慢收敛。单次上升 >20% 提示突升，最近 4 次至少两次换向且变化幅度最大值 >10% 提示不稳定。仅在有两次可信验证时可判断最近一次退步。标记仅描述轨迹，不推断收敛、过拟合或因果。
- `gradients.json` 从全局第 1 步起每 50 步、backward 后 step 前读一次 FP32 梯度，不裁剪。各模块类别及全局 L2 为相应元素平方和开方。绝对均值及非零比例分母为存在梯度的参数元素数。缺失按参数张量计数，NaN/Inf 按元素计数。汇总为样本统计的均值。当前训练无 AMP，采集器拒绝标记为 scaled 的输入。单次零梯度不代表模块无效。
- Embedding 在训练结束后按试验种子使用独立 Python RNG，各表无放回均匀抽至多 512 行，排除 PAD。保存原矩阵形状、样本数、种子、范数总体标准差、线性插值 P10/P50/P90、近零比例（范数 <1e-8）与不重叠向量对的平均余弦，少于两行的余弦为空。没有保存或发送采样向量。
- `ranking.json` 沿用独立评分入口。每名验证用户只计一次。按目标物品 Head/Tail、训练交互数是否大于中位数、训练前缀是否大于 P90 分组。两类用户分组来自同一前缀长度，不能视作独立因素。每组记录 n、NDCG@10、Hit@10，空组指标为空。分数统计包括所有候选、正例、负例和逐用户正分减该用户平均负分的数量、均值、总体标准差及极值。
- 每个训练或验证作业的 `diagnostics.json` 与实验 record.json 中的 diagnostics 按种子相连，记录相对路径和哈希。profile、梯度、各表 Embedding 与评价统计的 seconds 为实测局部耗时，包含部分同步，不等于总训练减速。作业墙钟预算包含所有工作进程内测量与写盘。
- `comparison.json` 对照原始基线、父 Champion 和最近三条。仅同协议指纹、相同训练配置和预定种子、实际匹配的种子前缀可比较。每个 delta 均按候选减参照计算。单种子 PRELIMINARY 只减参照同种子。CONFIRMED_SEEDS 表示具备配对观测，是否晋升以 G4 为准。没有可配对观测时为 NOT_COMPARABLE。架构变化通过源码哈希差异文件、数值设置和参数量描述。

## 研究接口

`research_context_N.json` 与 `reflection_context_N.json` 保存实际预算内上下文。字段覆盖 task_specification、champion_summary、backbone_structure、dataset_profile、training_diagnostics、gradient_statistics、embedding_statistics、evaluation_diagnostics、experiment_comparison、verification、recent_experiments、retrieved_memory、active_skills、remaining_budget。每个证据对象包含 evidence_id、source_artifact、experiment_id、seed、measurement_scope、measurement_method、value 和 availability_status。仅 AVAILABLE 可引用，UNAVAILABLE 是未测得，NOT_APPLICABLE 是未安排，NOT_COMPARABLE 是对照不成立。EV:champion 指本次冻结 Champion 的验证汇总。引用 ID 校验能证明来源存在，不能自动证明自然语言论断与证据一致。

[提案 Schema 与校验](../../src/mle_rec/context.py) 定义 observation、evidence_ids、suspected_mechanism、alternative_explanations、target_component、proposed_intervention、predicted_outcomes、falsification_conditions、assumptions 和 uncertainty。experiment_plan 须提供控制变量、诊断目标、主次指标、成败标准和成本。novelty_check 需要相关历史 ID、差异和理由。NO_OP 或 INSUFFICIENT_EVIDENCE 仅含 status 与 reason，消耗规划调用和轮次，直接归档。通过验证的结构化响应保存在 structured_proposal，原报告的文本字段保留。

相同协议、父提交和改动命中 EXACT，已失败的相同方向沿用原有 G1 拦截。相同变量、数值接近、目标组件、机制或观察文本重合提供 NEAR 警告。文本采用字符序列匹配，不能可靠识别所有语义近义。改变父模型或协议不触发原失败的硬阻断。反思将 OBSERVED_FACT 限制为证据 ID，另列 INTERPRETATION、HYPOTHESIS、INCONCLUSIVE，因果解释需人工复核。

## 冻结对照

两组都用同一结构化输出契约和同一系统提示，以隔离输入上下文的影响。普通 BASIC_CONTEXT 训练仍使用原始 P6.1 输出格式。每组一次规划、最多 2048 输出 Token，实验预算独立登记在 ledger.json，不修改训练 Campaign 的 Champion 或调用计数。共同冻结模型、训练和评价协议、白名单、种子、剩余预算、记忆与 Active Skill。随机分配 X/Y，先读 review.json 再看账本。诊断措辞可能暴露组别，属于部分盲化。

以下命令会向本机配置的服务发送源码和聚合上下文并可能产生费用。需要完整 HTTPS Chat Completions 地址和可用密钥。只执行所需的实验，输出目录必须未占用。

```powershell
python acceptance/context_pair.py runs/context/ctx-demo --output runs/pair-live --env-file .env --live
```

若服务商明确支持标准路径，且本机只填了基址，可在同一条命令上加 `--complete-base-url`。此参数只在当前进程把裸域名补为 `/v1/chat/completions`，或在已有 `/v1`、`/api/v1` 后追加 `/chat/completions`。它不会修改 .env，也不会尝试多个地址。

有效引用率为可解析且可用的 ID 数除以引用总数，未引用为未知。有效提案率为通过结构、引用、白名单和指标检查的 PROPOSED 数除以请求数。重复率为有效提案中精确重复占比。Token 和可选估算费用来自服务商 usage。传输失败单列，不能用来推断假设质量。脚本只收集提案，不执行其建议。

事前固定人工复核量表。每项 0/1/2 分，要求写出理由，不按 JSON 字段数量打分。

| 维度 | 0 | 1 | 2 |
|---|---|---|---|
| 机制 | 空泛断言 | 与观测有合理关联 | 能区分机制且给出可测中间量和适用条件 |
| 可证伪性 | 无反证 | 给出指标方向 | 具体配对阈值以及反证诊断 |
| 替代解释 | 缺失或改写原话 | 合理的不同解释 | 提出能区分两种解释的观测 |
| 证据一致性 | 实质事实无依据 | 来源有效但推理偏弱 | 数值、范围和不确定性均准确 |

单对提案无法证明上下文长期提高科研质量。离线固定提案仅验收系统行为。
