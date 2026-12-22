# P13 单 Agent 科研行动循环交接

仅实施 P13。起始 HEAD `0ff5cbc736210a524d0a82359c3e5221eef33a7c`，沿用已修改的 P9–P12 工作树。未调用真实 LLM、外网、GPU 或真实 Test，未读取凭证、下载资源、修改历史库或旧快照。

## 结论

| 验收项 | 判定 | 证据边界 |
|---|---|---|
| 主路径、权限、预算和关闭回归 | PASS | 新模式逐步落盘，旧模式保持原入口。联合回归与专项结果见下 |
| 分叉、直接提交、跨轮反馈 | PASS | 同一脚本按工具观察选动作，实际跑 P9 合成 BPR-MF CPU 训练、独立评分、反思和归档。A/B 都被 G3 拒绝，C 没有 Candidate |
| 中断与恢复 | PASS | 已完成步骤、提交与训练可恢复。结果未知暂停，不保证远端恰好执行一次 |
| P10、P11、P12 对接 | PASS | 实跑使用本地 legacy 排名和 P11 合成冻结资料。无额外自动召回。技能归纳主样例弃权，隔离测试覆盖验证、激活及新任务使用 |
| 真实模型自主性、实采、科研收益 | CONDITIONAL | 真实模型与联网均 NOT_RUN。系统允许依据观察分支，脚本演示没有证明真实模型会做出这些选择。无独立收益结论 |

## 旧对照与新调用链

```text
旧 PROPOSAL → 自动 Memory.retrieve → 可选 P11 consult → plan → CANDIDATE
旧 REFLECTION → 自动召回 → 反思 → 按原策略归纳

新 PROPOSAL → actions.advance → campaign.invoke → ResearchAgent.act → 一个 JSON 动作
                 ↑                                          ↓
                 └─ 持久化新视图 ← 裁剪并核验观察 ← 只读工具 ───┤
                       MEMORY_UPDATE ← 弃权或无效终止 ────────┤
                       CANDIDATE ← 校验提案并原子绑定 submit ─┘
CANDIDATE → 原 Harness 门禁、训练与独立评价 → REFLECTION → MEMORY_UPDATE
```

Harness.run 的原循环每次只推进一次状态。行动期间保持 PROPOSAL，下一次调用从 SQLite 读取或沿用 action_view。初始视图含任务、研究目标、父版本公开指标与可编辑信息、现有评分契约、权限菜单和剩余预算。没有旧回顾、论文、技能正文或历史预填。工具返回在 last_observation、action_evidence、retrieved_memory、active_skills、untrusted_hits、external_evidence 中按类型提供。旧的自动文献咨询、提案及反思召回均跳过。反思只使用本轮结果和必要父信息。

### 动作协议

`research_action_enhanced` 通过同一个 ResearchAgent 和原 Provider 返回一个对象。四个字段必须齐全，禁止扩展。例子如下。

```json
{"name":"memory","purpose":"Look for earlier item scale evidence","parameters":{"query":"item scale"},"evidence_ids":["EV:champion"]}
```

purpose 为 4–200 字符的公开目的，evidence_ids 必须非空、互异且当前可见。不请求私有思维过程。工具只处理下列参数，返回值视为不可信数据。

| 动作 | 参数与限制 |
|---|---|
| inspect | component 为列出的文件键。返回父模型可编辑设置与对应清单哈希。不接受任意路径 |
| diagnose | id 只能为已引用的 EV:champion，仅取已收集的训练、梯度和嵌入统计。无数据返回 EMPTY |
| memory、skills | query 为 1–512 字符。调用 P10 的同一授权投影及排名，按通道在编码前过滤。只读取该轮截止前允许的实验或已获准的 ACTIVE 冻结建议 |
| history、compare | id 必须为本轮 memory 已交付并显式引用的证据 ID。只复查已给出的投影。compare 仅同 scope，给出相对当时父版的变化及决策，不推算跨协议因果关系 |
| search | query、source、limit 加动作 purpose 走 P11 公开白名单。至多一次，1–5 条题录 |
| read | source_id、kind、start、count 仅在本次实际交付的 hits 中选择。至多一次，最多 3 单位、768 字符。正文或代码按 P11 权限与版本规则裁剪 |
| submit | parameters 为原 P9 或相应模式的 PROPOSED 对象。与 hypothesis.evidence_ids 一致，使用 P11 还须 external_claim、可见片段 ID 和 EV:champion。由原 context.proposal 与合法编辑契约核验 |
| abstain | parameters 为空对象，purpose 说明可核对的证据缺口。写结构化弃权、SKIPPED 和审计，不建候选 |

无训练、试跑、Shell、SQL、通用 URL、晋升、改预算或激活工具。未知动作、越权、伪造引用、重复工具参数或无效结构终止本轮。无结果和裁剪分别标 EMPTY、CLIPPED。证据不足可继续调查或弃权。submit 在原 runner 锁内把实验 ID、父轮次与提交、提案和最终上下文哈希与 CANDIDATE 状态同事务保存，之后不能重选。L0 不重新规划。原 L2 仅允许围绕固定假设在提交文件生成前修复，沿用独立操作记账。

启用 LEARNED_V1 后，只有实际产生试验且到达归纳间隔的反思才获得 may_learn。Agent 可返回 request_skill=true。此时原 MEMORY_UPDATE 才通过 P12 校验并生成候选，仍只使用之前已完成的实验。当轮不激活。技能提供、声称采用、候选与评价继续由 skill_exposure 区分。

## 预算和恢复

| 资源 | 限制与账本 |
|---|---|
| 步数与工具 | 默认每轮 6 步，含最终提交或弃权，最多 12 步。默认 4 次工具，必须少于步数。最后一次决策只给 submit 和 abstain |
| 模型请求 | 受 TaskSpec.llm_call_budget、Campaign 及剩余步数约束，保留反思和适用的 L2 补丁调用。主动模式自动重试为 0。LocalPolicy 也记调用 |
| Token 和费用 | 远程配置必须提供价格、Token 及 USD 上限，取行动与 Campaign 较严者。按上下文字节加 8192 输入余量及 2048 输出 Token 的既有口径预留，按 usage 结算，缺失则不再放行。离线脚本没有计费 Token 或 API 费用 |
| 上下文 | TaskSpec.context_bytes 限制整体输入，P10 另有 memory_context_bytes。单次交付默认 4096 字节，可设 512–8192。动作对象最多 12288 字节，P9 提案本身仍最多 8192 字节 |
| 网络 | 缺省零。固定快照和严格回放禁网。普通 live 仍须 P11 双重授权，默认最多 2 次、上限 8 次，每次响应正文上限 2 MiB，限速与超时沿用 P11。Study 不接受 live 资料 |
| 时间 | Campaign 墙钟、任务总计费秒、单实验剩余秒和操作时限共同约束。读工具最多 10 秒，执行前预留，回执按实耗结算。同步本地超时在返回时检查，无法强制抢占本地编码 |

actions 列表记录幂等 ID、输入输出与参数摘要、可见和新交付证据、显式引用、目的、状态和账单。llm_calls、retrievals 及 literature 分别保留计费、排名和外部证据回执。模型成功回复先经 operation_results 缓存，再处理工具。工具完成回执及观察写入后可重用。未知模型调用或已发出的外部请求无结果时 PAUSED，保留预留和回执，重复 resume 不重发。需操作者核对远端账单和结果，未提供自动解除未知状态的捷径。不要删除回执再试。

专项中断测试覆盖 action_observed 后断开、模型预留后断开、外部超时、CANDIDATE 落盘后断开、首个训练权重写完后断开、归纳归档回滚。分别核对调用次数、观察相等、锁不变、权重时间戳及唯一候选版本。负例包含越权检索、工具诱导、伪造证据、重复空转和第二次提交。

## P14 可用的配置与回退

以下是下一阶段可复用的接口示例，未启动 P14。必须显式启用增强上下文和 P10 策略。没有 actions 字段即回到旧固定流程，不改写已有 Campaign。

```python
from mle_rec.campaign import CampaignSpec
from mle_rec.harness import Harness
from mle_rec import study_runner

control = dict(version="actions-v1", steps=6, tools=4, skills=False, result_bytes=4096)
memory = dict(version="memory-v1", mode="legacy", recent=0, k=3)
spec = CampaignSpec("Check the role of item scale", 1200,
    skill_mode="STATIC", retrieval=memory, actions=control,
    literature=dict(version="sources-v1", mode="snapshot",
                    snapshot=study_runner.read(snapshot_path)))
h = Harness.initialize(new_root, task, config=spec, replies=frozen_replies)
h.run("baseline")
h.run("run")
```

- P9 生成仍须 offline_reply、CPU、OFFLINE 和独立非 Study 目录。每轮回复包含 actions 数组及 reflect_enhanced，LEARNED_V1 可附 learn_skill_enhanced。内置回放按 step 取数组项。验收中的 OfflineReplies 分支函数在 Provider 层选择后续回复，Harness 不知道 A/B/C 标签。完整样例见 acceptance/p13_actions.py。
- 记忆关闭设 retrieval.mode 为 off，不需要资料时省略 literature。技能关闭设 skills=False 并选 STATIC。主动归纳须 skills=True、LEARNED_V1 及非 off 检索。主动模式不接受旧自动蒸馏，也不开放旧登记库隐式搜索。P10 新旧任务分区和授权 grants 规则保持有效。
- 在支持的独立新 Study 中使用 `study_runner.freeze(root, task, ["G1","G2"], [17], retrieval=memory, actions_by_group={"G1":control,"G2":control})`。只对指定组启用。组的 memory=false 强制 off，技能还需组允许 static 和显式开关。资料通过 literature_by_group 单独冻结。主动学习组还需原 P12 learned_groups 配置。该入口不允许传入 transfer 历史。P9 生成轨与旧 Study 有限菜单保持分离。
- 生产 OpenAICompatible 已接动作协议，调用前仍需明确授权、价格、原阶段约束、前置隔离和合法任务。tokens、usd 可在远程 actions 内配置，与原上限取较小值。只做了拦截传输的离线校验。缺少真实模型和外联授权，未验证在线自主性。最小补验是在满足原 Campaign 条件后，先在单轮 PREFLIGHT、关闭 live 和有限调用预算下核对真实模型响应及费用。联网另需 P11 授权。

## 复现和证据

环境为 Python 3.11.17、pytest 9.1.1、Torch 2.14.1+cu126。仓库根目录 PowerShell 命令如下，每次使用独立目录。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTHONIOENCODING='utf-8'
$env:OMP_NUM_THREADS='1'
$env:PYTHONPATH='src'
$env:MLE_REC_API_KEY=''
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_harness.py tests/test_campaign.py tests/test_llm.py tests/test_pipeline_closure.py
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_p11.py tests/test_p13.py tests/test_p10.py tests/test_p12.py
$dir="runs/p13-$(New-Guid)"
& $py -B -m acceptance.p13_actions $dir
```

| 验收 | 退出码 | 通过 / 失败 / 跳过 |
|---|---|---|
| 改动前四套旧回归 | 0 | 57 / 0 / 0，131.85 秒 |
| 最终四套旧回归 | 0 | 57 / 0 / 0，157.34 秒 |
| 最终 P10–P13 扩展回归 | 0 | 89 / 0 / 0，229.23 秒 |
| P13 专项单跑 | 0 | 24 / 0 / 0，94.31 秒，已计入扩展回归 |
| 离线演示与账本复核 | 0 | 6 轮记录全部一致，5 次独立训练评价，1 次安全弃权 |

开发中修复了弃权报告缺少结构化提案以及旧 P11 中断回执无 requests 字段的兼容问题。旧脚本因缺少隐式历史重复修改时，原门禁正确阻止训练。归纳回滚测试改在已完成两次不同实验的第三轮触发。上表列修复后结果，未复用失败目录。

### 分叉轨迹

同一任务、基础模型、种子 42，2 用户、15 物品，单轮 1 epoch。A/B/C 的首次动作均为 memory，查询 item scale，输出 SHA-256 均为 `efd208fb4c1885d2291330b58be587471eafbe68ab3d51be2bad64e85eb3d090`。A 获准访问真实开发记录 chain-0001，B 缺少该记录，其他研究条件一致。C 另外把工具次数限制为 1、总步数为 2。各次墙钟余额和独立工作区哈希可能不同。

| 场景 | 观察和动作 | 本地模型动作总数（含收尾） | 结果 |
|---|---|---|---|
| A | memory 命中 → submit | 3 | 内部证据直接提交，无资料调用 |
| B | memory 空 → search → read → submit | 5 | 由脚本提出 bounded embedding，读取合成资料首段并引用 P11 片段，外网 0 次 |
| C | memory 空 → abstain | 2 | SKIPPED，无候选提交和训练 |
| chain-0001 | submit | 2 | 已有父证据，零工具 |
| chain-0002 | memory 命中 → submit | 3 | 取回上一轮已归档实验 |
| chain-0003 | memory 命中 → submit，反思请求归纳 | 4 | P12 返回 method=null，未生成或激活技能 |

五个提交均通过 G0–G2，Search NDCG@10 与父模型同为 0.400515，G3 FAIL，G4 NOT_VERIFIABLE，最终 REJECTED。两条历史虽可追溯，所有首种子增益均为零。脚本选择不归纳方法。已激活建议的按需检索和声明采用由 test_activated_skill_in_new_campaign 在独立合成对照中验证，未影响演示库。

[轨迹与账单](evidence.json) 是 `runs/p13-74ebe367-59f6-4a2f-b5ea-8bece2d08324/summary.json` 的脱敏副本。SHA-256 为 `5ebc6a83615c4d81ec5111cae0d8570553b298a062160d5d82721cc6774cee45`，同目录 sources.json 的摘要为 `8ae22659ac7e88e6950348e99de179d9b3239d4dc9004819c23d64960c417d03`。目录 A/chain、A/branch、B/branch、C/branch 各自保留实验归档、SQLite 和评估回执。已比对 6 份 record.json 与数据库、调用键唯一性、提交摘要和训练与评价两侧的 P9 评分见证。重新运行的时间、快照和提交哈希会变化。

新增 src/mle_rec/actions.py、acceptance/p13_actions.py、tests/test_p13.py、docs/p13/evidence.json 和本交接。修改原 agent、ablation、campaign、context、harness、literature、retrieval、study_runner 接入点。保留既有工作树改动，未提交、推送或发布。
