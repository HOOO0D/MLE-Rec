# P15｜基础科研 Pipeline 审计交接

**P15 检查器 PASS。完整 Pipeline 尚有阻塞。** [固定矩阵](matrix-v1.json) 共 17 项，[本轮脱敏结果](evidence-v1.json) 为 9 PASS、6 BLOCKED、2 CONDITIONAL。BLOCKED 指对应目标能力未达到判据。两个训练扩展按二选一验收，不能把六项都当成必做的独立功能。P15 未改变运行时实现，未进入 P16。

- 真实调用链、责任、开关、输入输出、费用、恢复点和人工操作见[流程图及证据表](flow.md)。
- HEAD 为 `0ff5cbc736210a524d0a82359c3e5221eef33a7c`。起始工作树已有 21 个受跟踪文件的修改和 P9–P14 等未跟踪文件。无暂存变更。保留 Harness、Memory 和原有改动。R2 清单文件 SHA-256 为 `d980e5f097964a4d2ae0e519d194f6f6ccd8e34bf2d106467b9cff5652617012`。
- 新增 [采集器](../../acceptance/p15_collect.py)、[检查器](../../acceptance/p15_audit.py)、[专项测试](../../tests/test_p15.py)，以及 docs/p15 下 matrix-v1.json、evidence-v1.json、flow.md、handoff.md。只有显式执行验收命令时启动。回退只需沿用原 [R2 入口](../p14/protocol.md) 与独立副本，勿把不同版本混入已有批次。

## 如何复验

从仓库根使用 PowerShell。实跑环境为 Python 3.11.17、pytest 9.1.1、torch 2.14.1+cu126，限 CPU。依赖 R2 的同一平台、解释器和本地 Git。无需网络、密钥、下载或本地 BGE。下列环境设置供本页各命令共用。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:OMP_NUM_THREADS='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTHONIOENCODING='utf-8'
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:MLE_REC_API_KEY=''
```

**新建并完整复验**。下面一条命令依次执行脚本联调、普通技能 A/B、关闭组与合成封存检查，随后写新根的 audit.json。每次分配独占新根。复制输出中的 pin 到独立记录，重放时从该记录取值。

```powershell
& $py -B -m acceptance.p15_audit --run --root ("runs/a"+(New-Guid).ToString('N').Substring(0,8))
```

**本机已留存批次的只读复核**。全量和单项均不重新训练。单项仍需要整套原始收据可用，先验证公共摘要。更换批次须同时换成其独立保存的 pin。没有本机 runs 时用上面的新根命令。

```powershell
$pin='8435e8c85a1076c179fa2975ef469054e60cfdd4bcab0e10d266a2cf44b77628'
& $py -B -m acceptance.p15_audit --root runs/a15c821 --pin $pin
& $py -B -m acceptance.p15_audit --root runs/a15c821 --pin $pin --task history
```

`--record` 只用于第一次检查分步采集的新根，不得作为旧批次核验依据。检查器不读取 audit.json 的结论作判据。pin 绑定 P15 脚本、矩阵、R2 清单和选定的开发回执，另由 v15.sealed 复核批次、SQLite、赢家、权重与开发报告，技能检查直接核对数据库并重算两臂指标。可信边界是受控首次采集与外存摘要，不提供签发人认证。不要把不受信任的外来目录作为本地批次。

检查器成功辨认已知缺口时退出 0。VERIFIED 与 EXPECTED_REJECTION 对应验收通过，NOT_CONNECTED 和 UNSUPPORTED 对应具体能力阻塞，NOT_RUN 表示真实能力待验。检查器出现 MISSING_EVIDENCE、INVALID_EVIDENCE 或 EXECUTION_FAILED 时退出非零，不生成通过记录。R2 专用探针对确切拒绝原因和当前限制做断言，行为改变时要求重新审查。后续版本沿用任务 ID、原始判据与历史结果，用新版本适配和输出文件记录增量，不把 R2 的限制永久当成目标。

## 实跑与计数

下表命令省略共同的 `& $py -B`。本轮按两步完成采集和初审，与 `--run` 调用同一采集函数和审计函数。审计结果文件 SHA-256 为 `6ab3fa734a4d2385205d7efc324a27e3222cfebef776862e9660c011a365abee`。复核摘要应一致，新采集的时间、Git 提交、研究编号和 pin 会变化。

| 命令或检查 | 退出码 | 结果 |
|---|---:|---|
| `acceptance/p14_rc.py --rebuild runs/r15c821`、`runs/r15c821/acceptance/p14_rc.py`、结束前 `acceptance/p14_rc.py` | 0 | 改动前独立重建与复核，改动后再次核验，每次 82 文件，规范摘要 `71395c20d35de70fd1cf6bb2102351bc986e294e93fe69b8f7cc406155c15c6c` |
| `runs/p8-v1-rc1/acceptance/p8_rc.py` | 0 | 旧 RC1 独立副本 294 文件核验 |
| 改动前 pytest，仅 tests/test_pipeline_closure.py | 0 | 2 通过，0 失败，0 跳过 |
| `-m acceptance.p15_collect runs/a15c821 --all` | 0 | chain、skill、controls 三个新根全部完成。controls 中 18 次命令，10 成功，8 次指定原因拒绝 |
| `-m acceptance.p15_audit --root runs/a15c821 --record` | 0 | 17 项均完成判读，9 通过、6 阻塞、2 待实跑 |
| 全量 audit_batch 与原记录逐字段比较、CLI 单项 history | 0 | 全量一致。单项证实上一轮失败已提供、未被显式引用 |
| 在两份临时测试副本上分别移除 chain/interrupt.json、用另一批报告替换 controls/report/development.json，再执行 `--pin` | 1，1 | 分别为 MISSING_EVIDENCE 和 INVALID_EVIDENCE，均符合预期，未操作原回执 |
| 指定旧回归三套 | 0 | 22 通过，0 失败，0 跳过，116.91 秒 |
| tests/test_p15.py | 0 | 9 通过，0 失败，0 跳过，2.09 秒 |

```powershell
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_pipeline_closure.py tests/test_scientific.py tests/test_p14.py
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_p15.py
```

## 逐项判定与最小建设顺序

每行 ID 可传给 `--task`。优先级、前置条件、唯一意图、允许输入、目标现象、反例、证据位置、依赖和退出条件均在[原矩阵](matrix-v1.json)。结果详见[逐项证据](evidence-v1.json)。

| ID | 状态 | 关键证据和边界 |
|---|---|---|
| base | PASS | 8 用户、32 物品、1 epoch，训练种子 42/43/44。5 个 Study 单元及原 Harness 的张量、设置和逐种子 Search/Confirm 一致 |
| init | PASS | 脚本指定第二轮 INIT_STD=0.03，评分仍是父模型点积，G0–G4 全通过，下一轮继承 |
| score | PASS | 第一轮非点积评分树，经 CPU 训练与独立评价，42 号种子计算见证一致。G3 自然拒绝，下一轮仍用基线 |
| history | PASS | 第一轮失败已入库，第二轮 memory 命中并在 submit 可见，未引用，不能推断采纳 |
| resume | PASS | 第 2 轮 read 落盘后真实抛出中断，CLI 恢复。前 3 个动作和账单摘要不变，调用由 8 到 16，三轮各提交一次 |
| off | PASS | Agent 单元固定菜单、历史关闭，只有规划和反思，无资料、主动工具或技能注入 |
| skill | PASS | 普通标量 MockProvider 四轮产生候选，独立 103/104 留种两臂各三轮，净增益同为 0.4，拒绝并废弃，下一任务未加载。只证明拒绝路径 |
| seal | PASS | 原驱动核对合成独立输出绑定。未封、错回执、错标签、重复及换 vault、封后续跑、错误入口和报告导入均拒绝。参数错误退出 2，其余拒绝退出 1 |
| report | PASS | 逐轮回算 5 个单元的 Champion 与开发成本，核对门禁、账本和独立样本单位。每对仅一个 Campaign 种子 17，无区间，终测字段为空 |
| observe | BLOCKED | 诊断菜单存在，12 个实际动作输入没有诊断字段，父模型 diagnose 返回空。公开任务与夹具均关闭采集。旧 EvaluationDiagnostics.batch 按首个物品分组，不能直接套用 P7 多正例 |
| regularize | BLOCKED | L2_REG 在真实 change_for 被明确拒绝。没有可提交的独立正则干预 |
| sample | BLOCKED | NEGATIVE_SAMPLING_EXPONENT 同样被拒绝。受信训练仍使用原负采样，不能通过现有评分树更改 |
| literature | BLOCKED | 3 条引用与实际实验相连。但仅替换为不含方法的合成片段，重新构造脚本回复时 3 条主张变化，0 个干预变化。未另行训练替代候选，不能由此推断真实模型行为 |
| bootstrap | BLOCKED | 脚本最多三轮，第三轮归纳弃权，缺少验证后的下一轮。Evolve 要求 live 且超过三轮，Validated 需要独立快照。当前生成式与固定任务 scope 不同，不能靠改组名复用 |
| reservation | BLOCKED | 临时预约已存在而无结果时 validate_boundary 直接返回，没有写结果或显式暂停。仅验证此入口分支，未模拟真实付费请求或证明发生重复扣费 |
| sources-live | CONDITIONAL | 当前语料来源为 fixture，未联网。需核准来源、查询、许可、请求与字节上限，或提供受信实采回执 |
| model-live | CONDITIONAL | 新链全部为本地回复，无真实 LLM 运行。需独立授权模型、数据外发、Token、调用次数、费用、网关硬上限与时间 |

**已有晋升复核。** 对既有 `runs/b1430d2` 的 IntegrationBGE_17 以 SQLite 只读模式取实验与状态，核对 [P14 独立留存回执](../p14/evidence-r2.json) 的封印 `f4dc750087d6b28d31566bc6d7643b754c0ed5b8d00938b7dd8da258138a39af`、历史摘要 `f016c20fb7462997167e29d2aba765b38d50d3d81b361549c9c23c9a58f6c3cc`、状态摘要与 check_promotion。第一轮评分树拒绝、第二轮脚本数值干预晋升、第三轮拒绝，与本轮 legacy 联调相符。首次只读辅助命令使用相对路径生成 SQLite URI 失败，改用解析后的绝对路径复核通过。旧轨迹只用于核对归因，重跑新根不依赖它。

**成本。** chain 的三轮及基线共 8 次训练，实验账本占用约 74.89 秒。controls 四个单轮组含基线共 20 次训练，调用 0/2/2/2 次。普通技能 A/B 每臂各 6 次本地调用，标量夹具占用单列。脚本没有远程计费，开发总费用未知，不能按免费真实研究估算。

### 后续最小清单

1. **P16 先接通 observe。** 依赖 P7 多目标分母和可见性定义。复用已有训练采集器，验证分群手算、最终输入、无采集时训练等价。保护 history 与 off。
2. **P17 补一条训练机制。** 优先 sample，依赖训练前缀、受信工作进程和 P16 观察。验禁采集、手算概率、样本流和参数更新。若改选 regularize，需损失分解及梯度证明。另一项保留作扩展。不得改变旧评价。
3. **P18 接通 literature 并补 sources-live。** 依赖已支持的干预和来源许可。换成信息不足资料时应补查或拒绝，正例须从片段追到真实训练。实采审批与离线回放分开，授权范围参见 [P11](../p11/handoff.md)。
4. **P19 优先处理 reservation，再闭合 bootstrap。** 依赖独立留种、两臂账本和相同 scope。逐个验证预约、A/B、裁决、激活后的中断。可证明完整时恢复，否则显式挂起核账。负例保持拒绝，成功夹具不得作为合格技能签发。
5. **P20 复验全部必需项与一种训练干预。** 保护 9 项通过路径，重建独立候选并另批 model-live，按 [P14 待授权方案](../p14/live_plan.md) 重新核算所需限额。真实 Test、任意代码生成、增加模型和 Agent 收益研究均不列入本轮要求。

本轮工程证据限离线 CPU 开发。真实联网与真实 LLM 未运行，科研收益未评估。完成 P15 后停止。
