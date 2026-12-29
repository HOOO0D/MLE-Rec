# 单 Agent 回合、证据与恢复

[返回 P25.3 设计](architecture.md) · 本页以 P24b 的 `p201-a / LIVE-C / bpr-design-v2` 学习主臂为例。`live_protocol._design` 与 `actions.staged` 共同限定 `main`、`p24-evidence-v1`。记忆对照 M0/M1/M2、旧版 `split_stage` 探针、独立验证 A/B 和 LIVE-A/B 各自保留原路径。

## 谁记住上一步

连续性来自本地实验记录和按步重建的公开视图。每一步独立构造模型请求。模型端会话历史、KV 缓存命中和 Python 对象寿命都不能作为恢复依据。以下是现有字段的逻辑分组，沿用原 JSON 和 SQLite 布局。

|状态|权威来源和写入者|交付约束|
|---|---|---|
|批次与角色|StudyRunner 的冻结配置、`state.study`、`campaign_hash`、`protocol_hash`|控制进程选取组别、角色、预算与可见范围。模型不能切换组别。|
|本轮与父代|Harness 的 `active`、`iteration`、`experiment_id`、`parent_iteration`、`parent_experiment_id`、`parent_commit`|同一父代贯穿本轮。历史比较使用当轮真实父代。不得用当前 Champion 回填历史。|
|操作与视图|`actions[]` 记录 id、输入摘要、阶段、可见证据、菜单、引用及交付。`action_view` 是进行中的本地视图。|只有公开投影能发送。提交时保存上下文文件和摘要、封存 submission，再移除临时视图。弃权按原分支保存。|
|账本和结果|`llm_calls`、`operation_results`、`budget_pause`、原始起始时间与预算锁|由 Harness 控制。Agent 只得到分配给当前操作的余额。|
|测量与裁决|`job`、`attempts`、`trials`、`confirmation`、`verification`、`promotion_status`|独立作业提供测量，Harness 裁决。公开反馈限获准的开发证据。|
|见解、核查与经验|`structured_proposal`、`inquiry.assessment`、`fact_checks`、`structured_reflection`、`learned_output`、Memory 及技能版本|保留原判断、核查标签、真实事实及技能状态的区分。不得把模型解释提升为已测事实。|

## 一个回合如何推进

1. `study_runner.run_cell → v15.execute → _execute → Harness.run → ExperimentManager.advance`。进入条件由冻结协议和恢复检查控制。第 0 轮从 CREATED 直接进入 CANDIDATE，建立原始基线，不调用科研 Agent。`baseline_only` 在核验基线后返回。
2. 后续轮次进入 PROPOSAL。`actions.initial` 以父代为锚，建立可编辑范围、同父代已尝试方案和历史目录。`actions.advance` 每次只消费一个动作。每次重入都要核对活跃轮次、父提交、视图摘要和是否已经提交。
3. **acquire** 要求 Agent 评估信息充分性、指出缺口并选择 0 至 2 个不同的历史轮次。即使没有历史也要执行。仅当 `live_cycle.past/prior` 通过同组、时间截点、已完成和归档一致性检查，才从真实父代组装 episode。`packet` 可能带 `abridged`，被省略的信息不能当作不存在。
4. **assess** 对交付的每条 evidence 给出一项判断，无交付时列表为空。结构校验通过后原样保存。`live_cycle.grade` 独立检查轮次、引用、父代、配对差值及方向、预测和晋升，写入 `fact_checks`。错误判断仍可被研究。核查结果不纠正回答、不参与门禁、不回传。
5. **design** 保留需求、已交付证据和原判断。按预算可再使用至多两个观察动作，或直接 `submit` / `abstain`。`actions.menu` 逐步收窄，最后一步只允许终局动作。目录、工具可用、结果交付、实际引用和正确使用分别计量。
6. **提交** 由 `actions.submit` 校验并封存唯一提案，`workspace.snapshot` 落地。G0 权限与协议，G1 结构、重复和机制诊断，G2 独立执行探测，G3 完整 Search 证据，G4 配对准入和独立 Confirm。`harness.py:415–452` 的 CONFIRMATION 也是种子间调度状态。只认实际 `job.stage` 和回执，不能由阶段名推断已访问 Confirm。
7. **裁决和反思** 按固定种子顺序比较同协议父代，Search 与 Confirm 各自满足原先的方向、`min_delta` 和 `min_seed_wins`。不合格的 Search 不消耗 Confirm 作业。Harness 独占晋升。反思接收白名单反馈，支持原契约允许的局部 `PARTIAL`，保留有效分项和错误标记，不替填缺失判断。
8. **弃权与异常分流** 合法 `ABSTAINED` 跳过候选和测量。符合窗口条件时，先核对既往证据，再允许仅依据历史的反思。一般弃权直接归档。`actions.stop` 的多种路径共用 `INSUFFICIENT_EVIDENCE`，分析时必须联合读取动作状态、失败类型、原因和调用回执。`INVALID`、预算耗尽、未知请求都不算自主弃权。
9. **归档** 在 MEMORY_UPDATE 判断是否申请归纳。`Store._persist` 将完成记录、状态、事件与 `Memory.archive` 放在同一事务。保留失败模式、证据引用、技能记录和科研轨迹。下一轮按新的截点查询，不直接携带上一轮完整上下文。

## 建议的窄接口

以下为职责约定，括号内是必要输入。保持当前持久化字段和操作名。任何开放能力均需先由冻结协议允许。

|接口|交付|禁止越界|
|---|---|---|
|`History.directory(scope, cutoff)`|可发现的历史编号和允许公开的修改标签|目录不授予证据引用权。|
|`History.episode(scope, cutoff, id)`|经实验记录和父代复核的观测包|拒绝其他组、未来、隐藏、封存和错配记录。|
|`Tools.observe(menu, action, limits)`|本步可追溯的观测、状态和大小，或明确失败|不自动补查，不发起试训，不允许重复相同工具与参数。|
|`Decision.next(view, reply)`|校验后的需求、判断、工具意图或终局选择|不持有可变 Manager。写入、执行及状态切换由 Harness 完成。|
|`Skill.review(scope, window, prior)`|资格、来源或明确跳过原因|生成只依据符合条件的既往证据。模型不能批准自己的技能。|
|`Archive.complete(transaction, record)`|同事务写入实验、失败、轨迹与技能记录|不触发网络或再训练。重复归档需核对原记录。|
|`Validation.verify(frozen, receipts)`|独立评价的只读重建结果|读取验证不能启动分支或发布结果。|

**引用例子**。第 4 轮目录出现第 2 轮，仅说明可查。选中并成功交付后，`context.delivered_episodes` 才认可对应历史实验。`egress.py:632–665` 保留第 2 步的 `assessment_index`。后续工具返回新证据可能导致当前引用重新编号，必须按各步映射解析。仅检查模型是否写出了一个合法数字无法证明它使用了正确事实。

## 调用和恢复的事务边界

`campaign.invoke → live_budget.invoke → ExperimentManager.charge_call → 已预留的 Agent 操作 → DeepSeek.complete`。单步调用使用所在实验记录内的 `phase / repairs / op` 键，存在父方法摘要时追加该摘要及父提交，科研动作再追加步骤 id。不得简化为全局轮号或仅靠 op 去重。

|中断位置|恢复时允许的行为|
|---|---|
|动作已落盘，尚无该操作的调用记录|校验 PENDING 所绑定的输入和当前授权。按唯一入口预留。动作预留与付费预留分开判断。|
|已有 RESERVED，结果尚未持久化|按未知中断处理，结算保护并暂停。不得猜测是否已送达或自动重发。|
|已写入 OK 和 ESTIMATED，动作尚未消费|锁内核对持久化账本、唯一操作键、结果摘要和暂停标记。只重用已结算结果。|
|回执异常、重复键、缓存漂移、超时或日期失效|按原有暂停或完整性拒绝路径停止，禁止自动重试、切换模型和重置计时。|
|工作进程已预留|依据原作业目录、请求和回执核验。不能以重新生成候选或更换种子消除失败。|
|归档时 SQLite 只读异常|`storage.py:64–80` 仅在事务已回滚且符合原条件时重试数据库写入，禁止重放模型或作业。|

`live_budget.design` 给该配置的上界为主臂 6 轮，每轮至多 5 次动作和 1 次反思，另有全程 1 次归纳，共 37 次。独立 A、B 各 3 轮、至多 18 次。总上界 73 次，实际消耗取决于路径。两个窗口共用一次归纳额度。以上数字仅描述 P24b，不构成执行授权或当日价格核验。

## 技能验证分支

`learned.due / cutoff / compatible` 控制第 3 轮和可用时的第 5 轮。前者要求前两轮同目标、同方向和同裁决，后者按可比较组合核对。反思可以选择 `REQUEST_INDUCTION`、`DECLINE_INDUCTION` 或 `INSUFFICIENT_EVIDENCE`。只有有效请求且资格通过才能调用生成。已结算的空生成也占用额度。不得将反思分项错误算作拒绝归纳。

`v15._execute` 在下一轮之前触发 `study_runner.validate_boundary → live_cycle.boundary → paired_cycle._cycle`。无候选则记录结果并跳过分支。有候选时依次处理 RESERVED、A_RUNNING、A_DONE、B_RUNNING、DECIDED、ACTIVATED、PUBLISHED，恢复时复核已完成臂。A/B 分离运行，保持单研究者协议。

可比性不足得到 INCONCLUSIVE。`paired_cycle._decision` 与 `study.passes` 要求 B 的净增益和实验成功率均严格提高，重复率不能升高，假设质量、执行成功率和单位 GPU 小时改善指标不能下降。保留历史指标名和逻辑。ACTIVATED 是处理阶段，实际判定读取 decision。验证通过、后续交付、声明采纳与可观察的行为影响分别报告。
