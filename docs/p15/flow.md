# P15｜当前实测流程与证据边界

实线为 R2 和已有普通 Campaign 的执行路径。虚线标出还需补验的接口。两次 Study 都是隔离合成开发任务，普通技能验证使用 P12 标量任务，两者没有共享经验或验证结论。

```mermaid
flowchart TD
  Q[人工指定公开任务、研究意图和预算] --> C[普通 Campaign / P12 标量]
  Q --> F[根 study_runner.py freeze / p7-v15]
  F --> B[批次、指纹、公开承诺、种子与开关]
  B --> D[run_cell → v15.resolve / execute]
  D --> H[Harness / 单父模型]
  C --> H
  H --> O[可见证据与研究上下文]
  O -. P16 诊断采集关闭 .-> T[分群与训练诊断]
  O --> A[ResearchAgent / 受限行动与一次提交]
  A --> M[本组记忆、固定资料、观察回执]
  M --> A
  M -. P18 资料改变方法待验 .-> X[可执行的资料主张]
  A --> G[工作区、G0–G2、训练与独立 Search]
  G -. P17 暂不支持 .-> U[正则化或负采样干预]
  G --> V[G3 首种子、合格后 G4 追加种子及 Confirm]
  V --> R[Harness 裁决、反思、归档]
  R --> O
  R --> K[普通标量候选 → 独立 A/B → 拒绝]
  R -. P19 冷启动与恢复待接通 .-> S[合格技能 → 后续同作用域 Campaign]
  R --> Z[开发 Study 封存、名单与回执]
  Z --> P[仅开发报告]
  Z --> I[独立 p7_final.py 仅隔离合成样例]
  I --> W[合成保管区独占结果]
```

## 谁决定，在哪里复验

下表对应 [矩阵](matrix-v1.json) 与 [运行摘要](evidence-v1.json)。检查器使用 [P15 采集器](../../acceptance/p15_collect.py) 和 [P15 审计器](../../acceptance/p15_audit.py)。P15 不给模型新的权限。

| 任务与决定者 | 输入、开关与输出 | 费用、恢复与人工步骤 | 可复核证据 |
|---|---|---|---|
| base、off。操作者选组，Study 锁定任务，Harness 生成基线 | [根入口](../../study_runner.py) → [批次分派](../../src/mle_rec/v15.py)。公开三分区、标签承诺、脚本、训练种子 → batch.json、各单元 SQLite 和 baseline.json。Agent 组禁历史，Random 用本地策略 | 人工选新根、固定种子与 CPU 预算。基线占用计入总账。`--baseline-only` 后通过同批次 `--resume` 续跑 | [正式驱动](../../acceptance/p14_study.py)、[分派测试](../../tests/test_p14.py)、Audit.base/off |
| observe、history。Harness 限定范围，Agent 发起查询 | [动作](../../src/mle_rec/actions.py) 的 diagnose 与 memory 读取父实验及同组先前记录。diagnostics 开关、retrieval.mode 和截止轮决定可见性。记录实际输入摘要、提供和引用 ID | P13 工具步数、检索时间、上下文字节受限。持久化观察后恢复复用。人工复核分母和证据来源 | chain/views.json、实验 actions、retrievals、[检索测试](../../tests/test_p10.py) |
| init、score、regularize、sample。研究者提案，Harness 校验并裁决 | 冻结回复经 [Agent](../../src/mle_rec/agent.py) → [评分契约](../../src/mle_rec/scoring.py) → [受信训练](../../backbone/train.py) → [独立评分](../../benchmark_p7/evaluate.py)。仅评分或数值变更进入实验 | 基线与候选逐次记录 attempts、权重摘要和耗时。失败保留父模型。人工检查实际差异与 G3/G4 | 实验 change、score_witnesses、trials、confirmation、[P9 回归](../../tests/test_p9.py) |
| literature、sources-live。来源工具核对许可与片段，Agent 选择引用 | [固定快照](../../src/mle_rec/sources.py) 以 snapshot 模式进入 Study，提案绑定片段和方法。另行授权的普通实采不得混入此批次 | 脚本查询、读取均为本地动作，外网 0 次。读完中断不再重复。人工确认公开来源、版本及许可 | source_link、[P11 测试](../../tests/test_p11.py)、Audit.literature |
| skill。普通 Campaign 产生候选，独立验证裁决 | [P12 驱动](../../acceptance/p12_skills.py) → [提炼](../../src/mle_rec/learned.py) → [独立研究](../../src/mle_rec/study.py)。仅同范围已完成实验可作支持。A/B 各自新根，失败废弃 | 人工选验证留种和上限。两臂分别记调用与占用。跟随任务不得读取失败建议 | skill/knowledge.sqlite3、studies 下两臂原始实验和 report.json、[技能测试](../../tests/test_p12.py) |
| bootstrap、reservation。Study 控制验证与后续激活 | [validate_boundary](../../src/mle_rec/study_runner.py) 读取候选与作用域，写预约、结果及技能状态。Validated/Evolve 须经独立核准的初始快照 | 前置条件未满足，P7 验证成本未发生。人工核准摘要，预约结果不明需核账，不能重跑。现场探针只用临时预约 | Audit.bootstrap/reservation、[P14 快照测试](../../tests/test_p14.py) |
| resume、model-live。Harness 负责预算与恢复 | [Campaign](../../src/mle_rec/campaign.py) 预留调用，[Harness](../../src/mle_rec/harness.py) 保存动作和提交状态。P15 在第 2 轮 read 已提交事务后抛出中断 | 离线无付费，保留调用条目与时间。真实调用另行授权，结果未知需人工核对。恢复通过正式 CLI | chain/interrupt.json、budget_ledger.json、interventions、[恢复测试](../../tests/test_p15.py) |
| seal、report。Study 固定名单，保管者独立评价 | [封存校验](../../src/mle_rec/v15.py) 绑定状态、父链、权重与报告。[开发报告](../../src/mle_rec/v15_report.py) 只读开发结果。[独立入口](../../p7_final.py) 只处理匹配的已封存合成任务 | 操作者独立留存封印和审计摘要。保管区独占预约，不允许重复。开发费用不计入终测，未知总价保持空值 | controls/commands.json、verified.json、两批 sealed.json 和 report/development.json |

### 证据层级

- [P6.4](../p64/evidence/README.md) 有真实模型十轮调度的历史记录，当时九轮实际训练。该记录不能移作 R2 的模型调用凭据。
- [P7 公开开发表](../p7/baseline_results.csv) 和 [P14 公开复核](../p14/evidence-r2.json) 证明历史 18 个指标可对齐。本轮只核对公开任务开关，未重跑公开训练。
- [P14 合成 BGE 联调](../p14/handoff.md) 有真实本地编码器和脚本回复。本轮使用 Integration 的 legacy 记忆，另跑关闭组。脚本、合成片段和标量夹具均无真实自主行为的证明力。
- P15 只检查合成终测的开发端拒绝和回执绑定，成功评价由 P14 原驱动在隔离合成目录内核验。没有挂接真实 Test。单一 OS 账号下的逻辑隔离无法证明可抵御整套现场被回滚。
