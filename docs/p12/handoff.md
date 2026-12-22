# P12 自主 Skill 发现、修订与独立验证

## 结论

仅实施 P12。工程与离线验收 **PASS**。真实模型生成和科研收益 **CONDITIONAL**。本轮以已有 P9–P11 工作树为起点，HEAD 为 `0ff5cbc736210a524d0a82359c3e5221eef33a7c`。没有调用真实模型、读取凭证、访问外网、下载资源、使用 GPU、读写真实 Test 或修改历史权重、清单和数据库。

| 项目 | 结果 | 证据 |
|---|---|---|
| 旧限制与关闭行为 | PASS | 相同实验 ID 和反例下，旧模板原文通过，替换为原创步骤被拒。新模式接受。原 METHODS、逐项相等检查、旧组配置保留 |
| 实验证据是否真实 | PASS | 在新目录用原 Harness 实际执行合成标量模型的 CPU 训练、独立评分、提案、反思和 SQLite 归档。分数来自工作进程。任务规模不支持外推到推荐系统 |
| 内容是否由真实模型生成 | CONDITIONAL | **否**。脚本替换 MockProvider 的回复。另对生产 OpenAICompatible 拦截 HTTP，验证提示和 JSON 解析。真实模型 NOT_RUN |
| 生命周期与权限 | PASS | 同事务建候选、版本谱系、拒绝自行激活、P10 冻结及撤销、分组授权、恢复去重、旧库副本兼容均有测试 |
| 独立验证运行 | PASS | 预先固定 A/B、不同根目录、预算与新种子。主样例得到 REJECTED。测试副本分别覆盖 VALIDATED、显式激活和 INCONCLUSIVE |
| 效果是否由独立实验支持 | CONDITIONAL | **否**。两臂指标相同，B 组收到建议但未声明采用。模拟通过分支只用于测试裁决。不能据此断言方法有效或无效 |

## 调用链与配置

旧 `LLM_DISTILL` 由 `distillation.prepare` 提供五种 METHODS 和照抄指令，`validate` 逐字段比较 `item == expected`。旧 `propose` 按类别生成名称和过程，`revise` 复制旧证据。这些入口与新归纳分开。

```python
from mle_rec.campaign import CampaignSpec
from mle_rec.harness import Harness

cfg = CampaignSpec("比较可复用的研究步骤", 900, skill_mode="LEARNED_V1")
h = Harness.initialize(new_root, task, config=cfg)
h.run("baseline")
h.run("run", 4)
```

以上使用增强上下文的离线 mock 任务。默认 MockProvider 和 LocalPolicy 在新动作上弃权。运行下方验收脚本可注入有内容的脚本回复。启用模型仍须满足既有 Campaign 阶段、授权和隔离条件。P9 的专用 offline_reply 限制保留。

- 在单 Agent 的 REFLECTION 后，MEMORY_UPDATE 进入 `distillation.prepare → learned.prepare → campaign.invoke → ResearchAgent.learn_skill → Provider.complete("learn_skill_enhanced", ctx)`。按原 distill_interval 触发，当前实验尚未 COMPLETED，最早第 3 轮才可能有两项已完成证据。示例间隔 4。原调用预算、Token 和成本检查、预留、重试、未知回执保护和结果缓存适用。无证据、超上下文或响应失败时记录 distillation_skip。合法弃权产生空版本列表。
- `Store._persist → Memory.archive → learned.persist → SkillLibrary` 在既有 ATTACH 事务中重新核对上下文摘要，写入 PROPOSED、CANDIDATE、技能事件和归纳版本。若归档中断，回滚后复用 operation_results。规则生成不会并行写入。正文只作为带 UNTRUSTED_ADVICE 的文本建议，没有代码执行权、工具权、门禁权和激活权。
- 输入限当前 Campaign、同 scope、同批次、同协议、早于当前轮的最近 12 条归档。过滤隐藏、封存、未完成、无实测、重复及不同组的记录，检查父提交和含修改、父清单、种子的签名。只提供首种子 Search 配对事实、目标和设置、失败类型、已关联 P11 引用 ID 及可见的更早父版本。不提供完整日志、路径或模板正文。首种子是 G3 可比层，不能替代多种子或 Confirm 结论。
- 来源及策略由 `SkillLibrary.provenance` 区分。旧记录用 distillations 识别内置、规则、模板选择，无法判定则 LEGACY/UNKNOWN。新记录为 AGENT / LEARNED_V1，实际 Provider 查调用回执。旧库使用现有 JSON 列，按读时兼容，不改 DDL、历史行或快照。副本重复打开且用旧 SQL 读取，字节一致。回退时使用启用前库副本和匹配源码，在新 Campaign 恢复原 skill_mode 或 STATIC。STATIC 冻结当时的活动建议，停用某一已激活版需先按原操作退役再开新任务。
- Study 使用 `study_runner.freeze(..., learned_groups=["G6"])` 显式配置，只允许选中的 G5 或 G6，间隔至少 3。旧 GROUPS 未改。P10 off 不能归纳历史。普通 P10 检索沿用 ACTIVE、版本内容与快照一致、全部依赖可见及时间约束。验证组使用单独分配，不通过常规检索释放候选。只有固定归纳边界验证、可信激活后，下一轮 campaign.boundary 才更新 Study 快照。独立普通 Campaign 需显式 activate 后另开任务。

## P13 可调用契约

复用 `learned.prepare(manager, row)` 的既有边界和缓存，不另发第二次生成请求。工具侧可复用 `learned.evidence(memory, task, state, iteration)` 和 `learned.validate(ctx, reply)`。写库及验证仍由可信层负责。

- 输出为 `{"method":null}` 或一个 method 对象。字段见 [结构化样例](evidence.json) 中的 output。name、tags、problem、trigger、steps、interpretation、prediction、verification、limitation、reason 自由撰写。步骤 2–5 条，需点名目标变量，验证方法需点名指标。禁止增加服务端字段。机械筛选模板复述、异常指令和空泛短句，不能保证自然语言新颖性或事实蕴涵。
- observations 至少两条不同的可见记录，按时间复制原 fact，核对指标、数值、种子、方向、决策和失败类型。按优化方向规范化 delta。同一目标、方向和决策的支持记录才可合并。窗口内该目标的其他记录全部放入 counter_evidence，保守包含未被选作支持的同向结果。external_ids 只能引用支持实验已经绑定的外部证据，不计内部条数。
- action 为 new、revise、merge、retire，parents 分别包含 0、1、2、1 个可见的 `skill_id@version`。修订和合并必须改变步骤并增加各父版本以外的支持证据。修订沿用 ID，新版本单独验证。合并生成新 ID。lineage 固定父版内容哈希，旧正文不动。退役只记录建议。服务端生成 ID、版本、scope、时间、状态和 content_hash。
- `study.validate(base, memory, sid, version, task)` 为两臂分别建根及预算，运行前落盘 plan.json 和 PENDING 预留。种子必须与生成及反例分离，同一技能已预留的种子不能重用。A 不含候选，B 只添加指定版本，逐轮核对实际交付。至少 3 轮。净增益及晋升率均严格改善、重复率不升、假设质量代理、执行率和单位计费时间改善均不退化才通过。失败退役，证据不足保留候选。中断后不自动重发未知预算的研究，需核对预留并另用新种子。通过后由可信层激活，旧版被替代时退役。
- `skill_exposure` 分开记录 provided、claimed、candidate、decision、metric。只有最终提案可见的版本才可在 hypothesis.adopted_skills 中声明。声明不证明执行或因果关系。原 skills_used 的历史含义仍是已提供。

## 离线复现和验收证据

在项目根目录用 PowerShell。实测 Python 3.11.17、pytest 9.1.1、Torch 2.14.1+cu126。每次使用新目录。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTHONIOENCODING='utf-8'
$env:OMP_NUM_THREADS='1'
$env:PYTHONPATH='src'
$env:MLE_REC_API_KEY=''
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_memory.py tests/test_campaign.py tests/test_evolution.py tests/test_scientific.py
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_p12.py tests/test_memory.py tests/test_campaign.py tests/test_evolution.py tests/test_scientific.py
$dir="runs/p12-$(New-Guid)"
& $py -B -m acceptance.p12_skills $dir
```

| 项目 | 退出码 | 通过 / 失败 / 跳过 |
|---|---|---|
| 改动前指定旧回归 | 1 | 50 / 3 / 0，137.26 秒 |
| 最终联合回归，含 26 项新增测试 | 0 | 79 / 0 / 0，235.55 秒 |
| 采集、另一输入和独立验证演示 | 0 | 1 / 0 / 0，拒绝是预期的裁决结果 |
| 证据、归档、计划、源码指纹复核 | 0 | 全部一致 |

改动前两项保留级别检查因简化任务缺少 mutation_mode 提前抛出 AttributeError。已使 BPR 分支兼容该输入，L3、L4 仍拒绝。另一项为 Windows 下新 Study 快照 Git 引用更新失败。仅把原幂等 update-ref 的重试上限从 4 次调至 8 次，仍核对提交哈希。未调整实验或外部调用的重试限制。开发中还修复了按历史轮次重建上下文时纳入当轮新版本，以及验证预留复查时 JSON 导入缺失的问题。

实跑根目录为 `runs/p12-6967a93a-7549-434d-a88f-bc709e7257ec`。该目录的 summary.json 与 [脱敏样例](evidence.json) 字节一致，SHA-256 为 `fc36adf3ebe380c2e77dd3e1f8ab61c05bb02e552ba160537c5ab811da8fe761`。sources.json 清单摘要为 `d938eb8463b0a8940c9499c41bcde3c3083988a98986fb656c198f34ccb2ca80`。重跑时实验提交、研究编号和实测耗时会变化。

1. 原始输出见 `p12dev/p12dev-0004/record.json` 的 learned_output。种子 42、43，4 轮共 9 次本地动作。首种子从 0.25 经 0.45 到 0.65，两次改善均约 0.20，第三轮降至 0.35，被记录为反例。独立目录 narrow 使用同一脚本和另一组设置，前两次各改善约 0.10，输出的第二步从缩小推进步幅变为区间内插值。相同实验编号在不同根中各自独立。
2. `knowledge.sqlite3` 的 skill_events 记录 `learned-d002cf7878fc95d3b80b451d@1` 的 PROPOSED → CANDIDATE → DEPRECATED。内容哈希 `042419861520717cbf84ecc847cbeae966e4359daaf1e54d3bf31e50e649143d`。主样例没有激活。
3. `studies/f759228ec0464576/plan.json` 和 report.json 保存分配、预算及结果。种子 103、104。两臂各 3 轮、6 次本地调用，净改善均 0.40，晋升率均 2/3。B 组连续三轮收到该版，声明采用为空。后续 p12follow 的冻结技能为空。脚本及确定性标量模型不衡量真实模型自主发现能力。
4. 若需补验真实模型，须先另行授权远程调用、可发送字段和费用上限，并具备原 L2 隔离及 Campaign 前置条件。用获准的新增强任务开启 LEARNED_V1，至少完成两条同目标可比记录再到达归纳边界。用未参与生成的种子调用 study.validate，按原规则裁决。本轮不具备该授权，未提供绕过前置条件的运行路径。

## 交付范围

新增 `src/mle_rec/learned.py`、`acceptance/p12_skills.py`、`tests/test_p12.py`、`docs/p12/evidence.json` 和本交接。接入原 agent、campaign、distillation、memory、skills、study、study_runner、context、harness、ablation，兼容修复涉及 mutation。保留既有工作树差异。未提交、推送或实施后续阶段。
