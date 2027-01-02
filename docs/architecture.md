# 从一次 LIVE-C 读懂 MLE-Rec

[回首页](../README.md) · [实际操作](operations.md) · [开发与扩展](development.md)

从 [experiment.py](../experiment.py) 的 `main()` 开始。先沿一个批次、一轮提交追到评价，再回头看恢复和技能分支。下文以 `intent_review`、`LIVE-C_17` 为例。用离线演示也能跟踪这条路径。只有真实执行会打开获批的网络窗口。

## 第一遍，找到谁在控制实验

![从入口、执行器到科研决策与独立评价](architecture.svg)

| 阅读顺序 | 在源码中找什么 | 需要确认的问题 |
| --- | --- | --- |
| 1 | [experiment.py](../experiment.py) 的 `prepare`、`main` 和 [cli.py](../src/mle_rec/experiment/cli.py) 的 `parse`、`stage` | 先校验构建器、清单与依赖。真实批次使用独立 `source/`，演示使用开发树。哪一份源码将被导入？ |
| 2 | [launch.execute](../src/mle_rec/experiment/launch.py) → [batch.freeze / load](../src/mle_rec/experiment/batch.py) → [freeze_batch](../src/mle_rec/experiment/freeze.py) | 选择配置，冻结或核验源码、公开输入、运行模式和研究单元。配置摘要绑定在哪里？ |
| 3 | [launch.advance](../src/mle_rec/experiment/launch.py) → [live.ready / continue_live](../src/mle_rec/experiment/live.py) 或 [demo.continue_simulation](../src/mle_rec/experiment/demo.py) | 先检查账本，区分新建、基线与恢复。真实流程在凭据窗口打开前还会核验基线和剩余时间。 |
| 4 | [study_runner.run_cell](../src/mle_rec/study_runner.py) → [experiment.runner.execute](../src/mle_rec/experiment/runner.py) → [assignment.resolve](../src/mle_rec/experiment/assignment.py) | 持有批次锁，找到 cell，解析任务、研究条件和 Campaign。当前 `p7-v15` 是协议标识。[v15.py](../src/mle_rec/v15.py) 保留历史导入。 |
| 5 | [Harness.run](../src/mle_rec/harness/controller.py) → [run_locked / _drive](../src/mle_rec/harness/runner.py) → [state.create / advance](../src/mle_rec/harness/state.py) | Harness 持有运行锁，按持久化阶段派发工作。[ExperimentManager](../src/mle_rec/harness/manager.py) 连接任务、数据库、Agent 和作业适配器。 |
| 6 | [study_runner.validate_boundary / seal](../src/mle_rec/study_runner.py) → [presentation.results](../src/mle_rec/experiment/presentation.py) → [v15_report.development](../src/mle_rec/v15_report.py) | 需要时先处理技能验证，结束后封存。查看结果时复算开发报告，核对保存内容和批次摘要。 |

**三个层次不要混淆。** 批次绑定配置和研究单元。Campaign 持有本次实验的 Champion、预算、历史与停止条件。Round 绑定一个父模型，包含零次或一次候选提交。模型调用按操作记账，一轮可以产生多条调用回执。

## 第二遍，追踪一轮如何结束

```mermaid
flowchart TD
  S["创建实验记录，固定父代"] --> Q{"基线？"}
  Q -->|是| C["原模型或单个候选的快照"]
  Q -->|否| A["构造可见上下文与动作菜单"]
  A --> D["同一 ResearchAgent 作一次决策"]
  D -->|取证、判断或工具| T["校验操作并交付获准证据"]
  T --> A
  D -->|提交| C
  D -->|合法弃权| K["保存理由，跳过训练"]
  D -->|请求状态未知| P["暂停，保留预留与回执"]
  C --> V["G0–G2 来源、结构与运行探针"]
  V -->|通过| E["G3 逐种子训练和独立 Search"]
  E --> G{"G4 满足配对条件或基线？"}
  G -->|是| H["独立 Confirm 和资源复核"]
  H --> J["建立基线、晋升或拒绝"]
  G -->|否| R["记录拒绝与证据"]
  V -->|失败| F["按失败原因归档"]
  J --> B["比较结果，按条件反思"]
  R --> B
  F --> B
  K --> M["检查归纳窗口和证据资格"]
  B --> M
  M -->|有资格| L["自主申请、拒绝或证据不足"]
  L --> W["写入受限记忆与实验记录"]
  M -->|无资格| W
  W --> X["到达验证边界时处理候选技能"]
  X --> N{"仍有科研轮次和预算？"}
  N -->|是| S
  N -->|否| Z["完成，复核并封存"]
```

图中合并了部分状态。实际合法迁移由 [storage.EDGES](../src/mle_rec/storage.py) 和 [state.transition](../src/mle_rec/harness/state.py) 约束。基线编号为 0，直接建立快照，无 Agent 提案。技术错误、非法响应、未知请求都要查对应回执，不能解释为自主弃权。

### 一次模型调用

1. [proposal.py](../src/mle_rec/harness/proposal.py) 进入 [actions.advance](../src/mle_rec/actions.py)。检查父代未变、没有第二次提交、操作预算和当前可见内容。观察步骤会回到同一轮的 `PROPOSAL`。
2. [campaign.invoke](../src/mle_rec/campaign.py) 依据操作键核对缓存和先前调用。核对通过的已结算结果可以复用，未决请求不能直接重发。区分这里的**模型调用预留**与 [harness/budget.py](../src/mle_rec/harness/budget.py) 的**作业预留**，批次汇总见 [live_budget.py](../src/mle_rec/live_budget.py)。
3. [ResearchAgent.act](../src/mle_rec/agent/researcher.py) 通过 [Provider.complete](../src/mle_rec/agent/interface.py) 传递操作与公开上下文。沿 [deepseek.py](../src/mle_rec/deepseek.py) 的 `complete`、`_complete` 追踪 [public_view](../src/mle_rec/decision/replies.py) 与 [egress.outbound](../src/mle_rec/egress.py) 的外发校验、传输、用量与响应处理。演示回包来自 [simulated_transport.py](../acceptance/simulated_transport.py)，真实连接受 [transport_guard.py](../src/mle_rec/experiment/transport_guard.py) 限制。
4. 主线采用 `p24-evidence-v1` 时，[decision/stages.py](../src/mle_rec/decision/stages.py) 区分 `acquire`、`assess`、`design`。先判断信息是否足够，最多指定两轮历史，再独立判断事实，最后设计实验。其他记忆条件可能使用 `actions-v1`。工具菜单由 [policy.py](../src/mle_rec/tools/policy.py) 限定，执行见 [dispatch.py](../src/mle_rec/tools/dispatch.py)。目录里的编号不代表已交付或已引用的证据。
5. 查看 `actions` 的 `available`、`visible`、`cited` 和 `status`，再对照 `llm_calls`。可见、引用、正确理解及实际改变实验设计要分别举证。只记录公开科研依据。

### 一次提交如何得到可信测量

| 位置 | 关注点 |
| --- | --- |
| [candidate.py](../src/mle_rec/harness/candidate.py)、[verification.py](../src/mle_rec/verification.py) | G0 检查协议、父代与修改权限。G1 检查结构及重复，机制解释另行审查。G2 使用运行探针。被判重复且未测量的方案没有新的性能结论。 |
| [jobs.run_job](../src/mle_rec/harness/jobs.py)、[adapters.py](../src/mle_rec/adapters.py)、[supervisor.py](../src/mle_rec/supervisor.py)、[worker.py](../src/mle_rec/worker.py) | 作业先授权和预留，子进程按阶段执行，再结算与核验输出。训练与评价使用不同请求。[experiment.jobs.bind](../src/mle_rec/experiment/jobs.py) 将任务绑定委托给 [adapter.bind](../benchmarks/recommendation/adapter.py)。 |
| [promotion.confirm](../src/mle_rec/harness/promotion.py)、[live_protocol.py](../src/mle_rec/live_protocol.py) | G3 汇总完整 Search 测量。调度状态 `CONFIRMATION` 还可能返回下一种子的训练。核实实际 Confirm 应查看 `confirmation` 和作业阶段。 |
| [search_eligibility / full_confirmation](../src/mle_rec/live_protocol.py)、[promotion.promote](../src/mle_rec/harness/promotion.py) | G4 先和同父代逐种子配对，检查均值改善、最小差值和胜出种子数。候选未过 Search 则不安排 Confirm。通过后再核对独立开发分片与资源，最后由 Harness 更新 Champion。 |

### 结果如何影响后续科研

- [reflection.py](../src/mle_rec/harness/reflection.py) 比较当前候选与父代，受控交付反思证据。[intent.py](../src/mle_rec/decision/intent.py) 对照声明、候选和测量。[research_trace.py](../src/mle_rec/research_trace.py) 保留公开轨迹。预测被否定、模型未晋升、设计不一致是三个独立判断。
- [Store.save](../src/mle_rec/storage.py) 在归档条件满足时写入 [memory/archive.py](../src/mle_rec/memory/archive.py)。下一轮再由 [scope.py](../src/mle_rec/memory/scope.py) 和 [retrieval.py](../src/mle_rec/memory/retrieval.py) 限制可检索范围。失败实验可以留下有效事实，不能直接升级为已验证知识。
- [lifecycle.py](../src/mle_rec/skills/lifecycle.py) 决定归纳窗口，[induction.py](../src/mle_rec/skills/induction.py) 和 [evidence.py](../src/mle_rec/skills/evidence.py) 检查资格与证据。符合条件的弃权轮也可能触发审查。一次归纳生成即消耗机会，包括空结果。
- [live_cycle.py](../src/mle_rec/live_cycle.py) 与 [paired_cycle.py](../src/mle_rec/paired_cycle.py) 负责独立验证相关逻辑。A/B 是对照条件。只有合格技能才允许后续使用，末轮验证不会增加第七轮。分别查看验证阶段、裁决和后续采用记录。

## 第三遍，按问题定位

从结果中的轮号找到同一个 `experiment_id`，核对 `parent_experiment_id` 和父代提交，再看候选、作业和反馈。使用 [study_runner.history](../src/mle_rec/study_runner.py) 理解记录结构。禁止为补齐结果而手改 SQLite。

- **为什么模型没改？** 先看最后一个动作和失败分类，再看是否创建快照及是否开始训练。
- **为什么测量更高却没晋升？** 核对参照父代、完整种子配对、独立确认、资源和门禁明细。单个 Search 数值不足以解释裁决。
- **为什么记忆没有发挥作用？** 区分配置关闭、历史尚不可见、工具可用但未查询、证据已交付却未引用、引用错误和缺少后续机会。
- **为什么报告里有两个调用数？** `real_requests` 根据已发送回执统计。真实路径的 `reserved_or_charged_calls` 还有预算语义。恢复前检查未决及未知请求，见[运行指南](operations.md)。
