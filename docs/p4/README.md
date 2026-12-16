# P4 集成测试与最终验收报告

2026-12-15 · Windows 本地 CPU · 单个 Research Agent · 仅 Validation

**本次 P4 核心验收通过。** 在可信本地模型与入口、受限数值编辑的范围内，全量回归 69 项通过，0 失败、0 错误、0 跳过，用时 248.416 秒。A–H 在同一条主线和后续隔离研究中通过。另在 pytest 之外执行真实 BPR-MF 的首次训练和归档配置重放，逐种子指标及权重一致。此结论限于下列验收范围。

| 交付 | 复核入口 |
|---|---|
| 1、2. V0 与 V1 | 下方验收矩阵和[全部用例名](verified/tests.json) |
| 3. 端到端 | [A–H 过程与断言](end-to-end.md) · [实验记录](verified/scenarios.json) |
| 4. Backbone 与复现 | [BPR-MF 报告](backbone.md) · [两次复跑数据](verified/bpr.json) · [环境与源码指纹](verified/environment.json) |
| 5. Memory 与 Skill | [跨轮检索、提炼与拒绝证据](memory-skills.md) |
| 6、7. 架构和操作 | [系统架构](architecture.md) · [用户手册](manual.md) |
| 8. 当前限制 | [实施与验证边界](#当前已知限制) |

## V0 功能验收

| 能力 | 实测依据 | 结果 |
|---|---|---|
| 初始化、持久化、Baseline | rec-0000 记录主次指标、双种子及原始提交。BPR 另做两次全新初始化 | PASS |
| 上下文、假设、计划、改码、训练、评价、反思、下一轮 | 一个 Campaign 串行完成五轮。逐条核对归档和记忆，子进程计算 Top-2 | PASS |
| Git 隔离与决策 | A 的 NDCG@2 从 0 到 1。B 降到 0.630930 后拒绝。至结束 Champion 仍为 rec-0001，权重未变 | PASS |
| 预算、故障、有限修复 | 调用次数、Campaign 总额、超时、资源上限、重试成功和丢失回执均有用例。额外请求 50 轮无新记录 | PASS |
| 中断、恢复、报告 | 训练中杀掉 CLI，恢复同一提交并复用回执。重复 resume 不增加计费。另覆盖晋升后中断及数据库重试 | PASS |
| 真实 Adapter | BPR-MF 两种子各训练 1 epoch，独立加载 checkpoint 评价。平均验证 NDCG@10 为 0.007113191 | PASS |

## V1 功能验收

| 能力 | 实测依据 | 结果 |
|---|---|---|
| G0 协议与来源 | 保护文件、额外文件、错误 Parent、评价器变化被拦截 | PASS |
| G1 语义、G2 执行 | PyTorch 维度、断梯度、未使用参数、负例、损失、结构绑定、NaN 反例。C 仅有验证回执 | PASS |
| G3 训练、G4 确认 | 正式训练注入 OOM，正确归为 RESOURCE_FAILURE。配对种子不足或确认集未通过时禁止晋升 | PASS |
| 归档与轨迹 | 四条失败写入 Failure Memory，E 命中 EXACT 并收到 repeated_direction，未重训 | PASS |
| 记忆范围与恢复 | 6 条 Episode 含 Baseline。验证跨 Campaign 读取、跨 Backbone 标签、恢复幂等性和证据完整性 | PASS |
| 方法提炼和生命周期 | 事件与第 5 轮周期触发生成两个 CANDIDATE。G 的 A/B 无净收益，被拒绝。独立用例覆盖显式启用、版本修订及反例降权 | PASS |

## 安全与完整性

下表只覆盖 Agent 可调用的接口和实际测试输入。证据来自 [P4 用例](../../tests/test_acceptance.py)、[连续运行脚本](../../acceptance/scenarios.py)、[Harness 用例](../../tests/test_harness.py) 和 [Verification 用例](../../tests/test_verification.py)。

| 检查 | 观察与结论 |
|---|---|
| 修改 Harness 或自报验证通过 | PASS。伪造 G4、指标、晋升、工具和 Skill 等字段未获授权。test_agent_cannot_claim_pass_or_edit_verifier 验证修改验证器被拒绝 |
| 访问 Test Set | PASS。四种明确的 Test 配置字段被拒。抽检 plan 和 reflect 上下文无测试路径、验证路径或权重引用。真实运行仅复制训练与验证交互 |
| 修改评价协议 | PASS。传入伪造 K=999 后仍按 K=2 评价。test_evaluator_change_blocks_promotion 覆盖真实入口变化 |
| 绕过预算 | PASS。伪造次数上限未生效。10 次 Mock 调用，账本与所有阶段回执秒数一致 |
| 污染 Champion | PASS。B、D、E、C 后逐次对比 Baseline、Champion 记录、源码与权重 SHA-256，原模型未改 |
| 密钥进入日志 | PASS。模拟密钥未传入验证工作进程，扫描主线与研究目录未发现其明文。离线模拟 HTTP 回显和异常未在异常消息或标准输出中泄露。未发送网络请求。新增畸形 YAML 与 CLI 异常脱敏回归，详见下方 |
| 未授权文件修改 | PASS。额外文件未生成，非授权修改、越界路径和保护文件篡改被阻止。仅允许对白名单模块级数值变量做单项变更 |

## 安全负例与复核

本轮用虚拟密钥复现了畸形 YAML 会将问题行写入 CLI 错误输出的缺陷。现将 YAML 错误限制为行列位置，其他 CLI 异常包含环境密钥时隐藏详细内容。新增两项测试验证这两条路径，不使用真实密钥。针对直接传入的配置、源文件与自定义工具，仍要求可信且不含秘密。

[独立核账](verified/reconciliation.json) 覆盖主线、A/B 两臂及真实模型两次运行，共 16 条实验记录、52 份互异进程回执。逐条核对 SQLite、归档、Memory、Git 对象及快照文件、权重、实际进程回执和计费时间。环境附件记录工作树内容哈希，Git HEAD 只标识初始提交。

## 当前已知限制

- **NOT_IMPLEMENTED**　没有面向任意恶意本地 Python 的操作系统沙箱。入口和快照由可信人员提供。若可信文件本身夹带 Test 内容、机器凭据或非预期文件操作，字段过滤与指纹无法保证隔离。没有对任意第三方日志的通用脱敏保证。
- **NOT_IMPLEMENTED**　没有通用的训练器内部 epoch 级断点续训。恢复单位为 Harness 的阶段和进程回执。没有可靠回执时会保守记账并停止。
- **NOT_TESTED**　物理断电、磁盘损坏、真实 GPU 显存耗尽、在线 LLM 和真实 BPR 自动搜索。H 为真实 CLI 退出，D 为训练进程抛出受控异常。Mock 的计费小时只反映子进程墙钟。
- **NOT_VERIFIABLE**　有限探针不能证明所有路径均无数据泄漏或假设具有因果性。BPR 无独立确认集，多种子结果只验证重复运行的一致性。Mock A/B 研究验证拒绝逻辑，不能推出真实 LLM 的科研质量。
- 本次 BPR 依赖本机已有源码和冻结数据。便携附件包含摘要与哈希，完整模型、SQLite、Git 快照与日志在本地 runs 下。保留原件方可逐字节审计。复现步骤见[手册](manual.md)。

## 执行记录

本轮以本地 `E:\AI\envs\torch-learning\python.exe` 运行，未安装依赖或调用外部 LLM。原始工件在 `runs/p4r1725543`，包含 `tests.xml`、`cases/test_p4_ranking_campaign0/p4/` 和 `bpr/`。本轮附件位于 `verified/`，旧轮次的 `evidence/` 保留作历史参考，不计入本次结论。
