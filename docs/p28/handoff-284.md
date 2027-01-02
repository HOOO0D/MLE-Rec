# P28.4 Harness 模块拆分

[开发主线](../../README.md) · [核心清单](core-284.json) · [行为对照](parity-284.json) · [边界测试](../../tests/test_harness_boundaries.py)

## 从哪里读

依然使用 `from mle_rec.harness import Harness, ExperimentManager`。原 1,064 行的 `src/mle_rec/harness.py` 已替换为同名包。正式入口是 [StudyRunner.run_cell](../../src/mle_rec/study_runner.py) → [experiment.runner](../../src/mle_rec/experiment/runner.py) → [Harness](../../src/mle_rec/harness/controller.py)。外层负责校验批次、绑定授权和选择实验单元，内层持有运行锁并管理单个 Campaign。

| 要定位的操作 | 主要实现 |
| --- | --- |
| 公开导入、初始化和暂停 | [包入口](../../src/mle_rec/harness/__init__.py)、[controller](../../src/mle_rec/harness/controller.py)、[initialization](../../src/mle_rec/harness/initialization.py) |
| 环境指纹、冻结单元与传输匹配 | [runtime](../../src/mle_rec/harness/runtime.py) |
| 锁内调度、检查暂停、恢复已有记录 | [runner](../../src/mle_rec/harness/runner.py) |
| 同一回合使用的 Store、Agent、Memory、适配器和策略 | [manager](../../src/mle_rec/harness/manager.py) |
| 创建、逐阶段推进、持久化和完成 | [state](../../src/mle_rec/harness/state.py)，继续使用 [storage.EDGES](../../src/mle_rec/storage.py) 和原 SQLite 事务 |
| 检索计量、复用已结算上下文、研究提案 | [retrieval](../../src/mle_rec/harness/retrieval.py)、[proposal](../../src/mle_rec/harness/proposal.py) |
| 父代、单次提交、候选快照、重复与输入校验 | [candidate](../../src/mle_rec/harness/candidate.py) |
| 模型调用预留、Worker 截止时间和结算 | [budget](../../src/mle_rec/harness/budget.py)，DeepSeek 分层计费与防重发继续走 [live_budget](../../src/mle_rec/live_budget.py) |
| G0–G4 准入、独立 Worker 与回执 | [jobs](../../src/mle_rec/harness/jobs.py) → [adapters](../../src/mle_rec/adapters.py) → [worker](../../src/mle_rec/worker.py) |
| Search 与 Confirm 调度、配对判定和 Champion 更新 | [promotion](../../src/mle_rec/harness/promotion.py)，保留 [verification](../../src/mle_rec/verification.py) 和 [live_protocol](../../src/mle_rec/live_protocol.py) 的协议分支 |
| 失败归类、未决作业暂停、原有修复条件 | [failures](../../src/mle_rec/harness/failures.py) |
| 结果比较、证据交付、反思与归档 | [reflection](../../src/mle_rec/harness/reflection.py) → [state.complete](../../src/mle_rec/harness/state.py) → [Store](../../src/mle_rec/storage.py) |

[policy.py](../../src/mle_rec/policy.py) 和 [experiment/control.py](../../src/mle_rec/experiment/control.py) 保留已有导入接口，策略类、预留和确认调度都指向同一实现。没有新增研究动作或扩大搜索空间。Agent、Memory、Tool、Skill 的内部结构留给下一阶段。

## 必须保留的执行语义

- 单个 Research Agent 在同一父代下至多提交一个候选。主动弃权、重复、失败和证据不足沿用各自路径。恢复时先核对缓存文件摘要和操作键，未决请求继续暂停。
- 新 Worker 作业在执行前保存预留。恢复时先验证原预留，再使用原作业，不能刷新截止时间。回执到达后先结算并记录尝试，再解释成功或失败。协议违规的未结作业按原预留上限计量。
- LIVE 的 `CONFIRMATION` 状态还负责调度剩余 Search 种子。仅凭状态名不能判定已使用 Confirm。晋升前重新核对门禁、检查点和父代，沿用原配对阈值。旧版非 LIVE 任务保留原门禁归属。
- 旧批次仍绑定创建时的代码和环境。不要在历史目录里替换源码或绕过恢复检查。

## 版本与可复核证据

本地迁移前备份 `runs/t284/before.zip` 含 1,012 个开发文件，已逐项回读。SHA-256 为 `e3d2625e9a387720d403095cfd3f97d063878ee184f3041e3fd4d2a5f4717992`。保留原有未提交的 P28.2 和 P28.3 内容。

- P28.4 独立导出为 `runs/t284/core`，240 个文件，清单 SHA-256 为 `bcda39037d03791f6cda0bd42a8547940a90d0a425f809b2f7dc3b771db94c43`。
- [差异归档](p283-originals.zip) 保留 7 个旧文件，包含原构建器。用 `--p283` 恢复的 `runs/t284/prior` 与 `runs/t283/core` 的 223 个文件逐字节一致。
- 两份独立副本用同一个 mock 配置执行基线、候选、暂停、恢复及第二个候选。59 条事件包含 36 次状态转移、13 次作业预留和 4 次模拟模型调用。三个结果依次为基线、晋升和拒绝，最终 Champion 是第 1 轮。比较了阶段、事件顺序、种子、预留上限、调用编号、作业结果、门禁和父代。时间戳、实际用时、目录及版本相关摘要未作相等要求。对照文件为 `runs/t284/mock-prior/trace.json` 和 `runs/t284/mock-core/trace.json`。
- 在新版独立副本上用原 MovieLens-100K 公开开发分片执行 CPU 基线。与 [P28.3 基线](handoff-283.md) 的 31 条事件按阶段、动作和种子对齐，10 次作业顺序及 G0–G4 状态相同。种子 42、43、44，83,648 个参数，6 个张量摘要及 18 项 Search、Confirm 指标全部相同。`runs/t284/baseline/comparison.json` 与 `runs/t283/final/comparison.json` 字节相同。两份记录各自的作业耗时之和与预算台账相等。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
& $py -I -B -S ops/p25/release.py --verify runs/t284/core
& $py -I -B -S runs/t284/prior/ops/p25/release.py --verify runs/t284/prior
& $py -I -B -S ops/p25/accept.py tests/test_harness_boundaries.py
```

## 验收

| 回执目录 | 验证范围 | 通过数 |
| --- | --- | ---: |
| `runs/qa-3aedf613` | Harness、验证、预算、预留及已结算上下文恢复 | 103 |
| `runs/qa-9a89841e` | 实验调度、冻结、安全、六轮模拟、配对验证、历史与技能 | 120 |
| `runs/qa-20ca74d8` | Campaign、上下文、Provider、记忆、训练契约与早期科研流程 | 143 |
| `runs/qa-ab743367` | 8 项新边界测试、独立入口、历史恢复、协议、调用窗口及传输校验 | 239 |
| `runs/qa-42c7b568` | 请求结果未知、已结算后中断、非法动作及末轮独立 A/B 恢复 | 5 |

五组共 610 个不同的 pytest 编号，均有 setup、call、teardown 通过记录，与 XML 总数一致。迁移前 103 项、首次失败和单独复测的 8 项不重复计数。首次拆分漏掉结算所需的 Path 导入和缓存恢复方法，导致 26 项和 2 项失败。修复后原组全部通过。失败回执保留在 `runs/qa-23c5a41b`。清理了本阶段已完成的部分 pytest 临时夹具，保留回执、末轮验证现场及独立对照。

- **PASS** 末轮模拟技能归纳在预留后和 A 分支完成后各中断一次，恢复后只发生一次技能归纳，独立验证结果发布，未执行第七轮。未知请求和非法响应仍然暂停。
- **PASS** P28.4 入口、预算、恢复、原门禁、独立重建及上述行为对照。新增 [harness 包](../../src/mle_rec/harness/) 并更新打包配置、开发入口摘要、恢复构建器、兼容接口、版本测试及 README。
- **未验证** 本次是针对性离线回归，未执行仓库全量测试、在线 DeepSeek 实验或操作系统级隔离验收。没有真实 API 请求，费用为零。未访问真实 Test 或终测保管区。模拟结果不能证明科研能力或推荐指标提升。

止于 P28.4。P28.5 可从 manager、proposal、retrieval、reflection 与 state.complete 的现有调用关系开始，在相同预算、证据范围和单 Agent 限制下继续整合。
