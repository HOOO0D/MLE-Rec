# P20.1-A：跨轮轨迹与技能验证

仅 `p201-a` 的 LIVE-C 主臂使用 `p201-cycle-v1`；LIVE-B、LIVE-C 主臂使用 `p201-trace-v1`。旧 P19 `bootstrap-v1` 仍是四轮、合成数据、离线脚本，不能申请 DeepSeek 调用或真实资格。**合成模拟即使出现 ACTIVE，也不构成真实验证，更不能用作其他批次的初始技能。** 这里没有模型效果结论。

## 轮数与空间

主流程预注册六轮，另有基线。P17 仅可改 `sampler.json` 中的 `NEGATIVE_SAMPLING_EXPONENT`，域为 `[-1.0, 0.0, 0.5, 1.0]`；父模型当前值不可选，同父已尝试的值也不可选。因此固定父模型至多有三个训练对比，不保证六次训练。剩余空间为空时仍可查询证据，然后返回例如：

```json
{"name":"abstain","purpose":"All distinct sampler contrasts on the current parent have been tried.","parameters":{},"evidence_ids":["EV:champion"]}
```

弃权仍归档、计费和推进轮次，不训练、不伪造反思、不重试旧对比。连续无信息、预算、失败等停止条件仍生效。第 4–6 轮可在弃权前查询 `skills`，例如 `{"name":"skills","purpose":"Check advice for the remaining sampling contrasts.","parameters":{"query":"negative sampling"},"evidence_ids":["EV:champion"]}`。未检索不是已交付，已交付也不是已采纳。

## 归纳输入与示例

仅主臂第 3 轮有实测 `trials` 时，反思上下文提供 `may_learn`。`reflect_enhanced` 的可选 `request_skill:true` 才会请求归纳；如 `evidence_index` 中有 `1`，示例：

```json
{"OBSERVED_FACT":[1],"INTERPRETATION":"The gate alone does not establish the mechanism.","HYPOTHESIS":"Tail exposure may explain the change.","INCONCLUSIVE":"The mechanism has not been replicated.","request_skill":true}
```

`learned.evidence(memory, task, state, 3)` 只读同批同任务已完成的第 1、2 轮非精确重复实验。第 3 轮尚未归档，不能自证。两条事实须同一目标、方向和决策，按轮次完整复制；数值、种子和失败类型均不可补写或舍入。`learn_skill_enhanced` 可直接返回 `{"method":null}`。下例为**测试回调构造 JSON 的示意**，不是运行时策略；`view` 是 `messages[1].content` 解码后的归纳视图。若观测不一致，应弃权。

```python
facts = sorted((x['fact'] for x in view['experiments'].values()), key=lambda f: f['iteration'])
reply = {'method': None}
if len(facts) == 2 and len({(f['direction'], f['decision']) for f in facts}) == 1:
    reply['method'] = dict(
        action='new', parents=[], tags=['sampling'], name='Check exposure before tilting',
        problem='A frequency tilt can hide a subgroup regression.',
        trigger='Distinct tilts give concordant Search changes.',
        interpretation='The observed changes agree without identifying a cause.',
        prediction='A milder tilt may preserve tail recall.',
        steps=['Inspect exposure before changing NEGATIVE_SAMPLING_EXPONENT.',
               'Compare tail support with the unchanged parent.'],
        verification='Check paired Search NDCG@10 and tail recall.',
        limitation='A single training seed cannot establish replication.',
        reason='The paired directions agree across distinct settings.',
        observations=facts, counter_evidence=[], external_ids=[])
```

`learned.validate(ctx, reply)` 校验字段、事实和谱系。起点无技能，故仅允许 `new`、无父版本；`skills` 查询只提供非受信建议，不导入支持实验库或执行权限。无请求、证据不足或显式空方法走 `NO_CANDIDATE`，无子臂、无种子预留；未知付费结果、缓存不一致或篡改不得降格为弃权。

## 事务与复核 API

以下均是 StudyRunner / Harness 内部入口，**不是独立授权入口**。`base` 是主臂根，`folder = base / t.campaign_id`，`arm = state['study']['comparison']`，`spec` 是冻结批次。`rows` 包括索引 0 的基线。

- `live_cycle.boundary(base, folder, t, arm, spec, state) -> dict`：第 3 轮完成、主臂 READY 且无活动实验时，重建归纳和分配，复用 `paired_cycle._cycle`。SQLite `mem.studies` 只允许一个预留；`studies/<id>/{A,B}` 独立 Harness 和知识库。按 `RESERVED → A_RUNNING → A_DONE → B_RUNNING → DECIDED → ACTIVATED → PUBLISHED` 恢复；`ACTIVATED` 是事务阶段，**不代表技能必然激活**。文件是投影，不能凭文件重开子臂。`study_result.json` 中 `outcome` 为边界结果。
- `live_cycle.authorize(folder, t, study, config, replies, spec, cell, original, initial)`：此处 `folder` 为子臂目录；核对运行阶段、目录、候选、分配、预算、配置及控制臂证据，失败抛错。只有 `v15.authorize` 完成校验并返回 `p201-cycle-v1`，`p7_integrity.sampling_task` 才允许本协议使用 `[1042, 1043]`，与主臂 `[42, 43, 44]` 分离。
- `live_cycle.verify(base, folder, t, arm, spec, state) -> dict`：第 4 轮前及封存、报告时只读复算，不启动调用、不写激活。复核 SQLite 归档、缓存、回执、公开提交/反思/归纳请求摘要、工件、预算、门禁、生命周期与结果投影。请求摘要是本地发送记录，不是供应商对推理过程的证明。
- `live_cycle.verify_followup(state, rows, outcome) -> list[dict]`：每个后续轮次返回 `iteration, allocated, visible, claimed, submitted`；`visible=null` 是无已确认交付，`[]` 是查询为空，非空是实际版本对。提交时复核上下文与请求摘要，弃权时复核工具回执和后续决策可见 ID。`claimed` 只是 Agent 明示的 `adopted_skills`。
- `research_trace.report(base, cell, rows) -> list[dict]`：从 `harness.sqlite3` 与 `knowledge.sqlite3` 重算主臂各轮 `HYPOTHESIS.research_trace`，包括父提交、假设版本、上轮摘要、实际预测、引用、配对首种子 Search 变化、采样见证、反思与技能。自由文本预测不按晋升结果推断正误；仅原有精确预定义的预测可按既有规则打标。轨迹不回灌为观测事实。

双臂同任务、同 P16/P17 工具与动作上限、同检索、同预算、独立基线，每臂三轮，不再归纳。只有 B 分配候选建议；任一轮缺有效训练/反思、B 提交时没实际收到建议或两臂不可比则 `INCONCLUSIVE`，保留未激活候选。可比时严格沿用 `study.passes`：晋升率和净增益都须更高，重复率、假设代理指标、执行成功率与单位占用时间增益不得退化。`REJECTED` 退役；仅 `VALIDATED` 可在同批第 4 轮进入快照。CPU 用时沿用原库字段命名，人民币估算、预留与全局上限见 `live_budget.summary`，不作为美元记账。训练种子留出不等于独立数据集或供应商生成可复现。

## 离线检查

在独立重建的候选根，使用指定 CPU 环境、`PYTHONPATH=src`、禁用 GPU 和插件自动加载：`python -B -m pytest -p no:cacheprovider -q tests/test_p201_cycle.py tests/test_p19_paired.py tests/test_p19_trace.py`。新增单测使用合成档案、注入回调和故障注入；决策分支用受控的双臂统计量，不是训练成绩。完整模拟验收及总结果以交接文档为准。
