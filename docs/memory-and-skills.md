# P3 · 持久化记忆与 Skill 演化

## 实测验证报告

三份报告都来自离线 Mock 运行，均使用种子 103、104，每组 3 轮、6 次 Mock Provider 调用。以下数值只用于检查控制与判定逻辑。计费时间为 CPU 子进程实际墙钟时间，不能解释为真实 GPU 性能。各行 A、B 顺序均为原有指导和加入候选指导。

| 示例与报告 | 假设质量代理 | 晋升率 | 重复率 | 单位计费小时改善 | 执行成功率 | 结论 |
|---|---:|---:|---:|---:|---:|---|
| [默认 CLI，实验设计](examples/default-study.json) | 0.667 → 0.750 | 33% → 67% | 33% → 0% | 1131.06 → 794.79 | 67% → 100% | REJECTED，效率下降 |
| [无收益的诊断方法](examples/rejected.json) | 0.667 → 0.667 | 33% → 33% | 33% → 33% | 1256.19 → 1310.67 | 67% → 67% | REJECTED，只有时间差异 |
| [通过路径专用测试](examples/validated-fixture.json) | 0.833 → 1.000 | 0% → 33% | 67% → 0% | 0 → 923.81 | 33% → 100% | VALIDATED，仍需显式启用 |

第三行来自 [test_retrieval_and_lifecycle](../tests/test_memory.py) 的专用重复提案策略，控制组故意重复已失败的修改，用于确保通过、启用、修订、反例和废弃路径可以运行。它与第一行的默认 Mock 策略不同。首次 CLI 报告早于增加 total_calls 和 total_charged_seconds 两个补充字段。文档中的示例是运行时报告的独立副本，研究编号需在原根目录下查询。

## 运行与隔离

从项目根目录执行。使用新根目录可确保实验组与其他 Campaign 的记忆隔离。

```powershell
$root = "runs/p3-example"
python mle.py --root $root init configs/tasks/mock.yaml
python mle.py --root $root baseline demo
python mle.py --root $root run demo -n 4
python mle.py --root $root episode demo-0002
python mle.py --root $root recall demo "scalar validation error"
python mle.py --root $root skills --status CANDIDATE
```

`--root` 是共享知识的边界。不同 Campaign 使用不同 ID 和相同根目录即可复用知识。每个 Campaign 的 `harness.sqlite3`、快照和产物仍然各自独立。新库位于 `<root>/knowledge.sqlite3`。已有 P2 记录仍保存在原目录，本版不会静默导入旧记录。新版本的环境指纹与 P2 不同，新任务应使用新 Campaign ID。

每次从 MEMORY_UPDATE 转入 COMPLETED 时，Harness 使用 SQLite ATTACH 在同一事务中写入两库。归档失败会回滚状态、记忆、索引和 Skill 变更。重新执行 `resume` 即可从最后一次已提交状态继续。保持本地默认回滚日志模式，避免将任一库单独切换为 WAL。备份时应在暂停且无写入期间同时备份根目录及其引用的输入文件。模型权重仍保留于各自的产物目录。

## Memory Schema

完整 DDL 见 [memory.sql](../src/mle_rec/memory.sql)。以下列出各字段的含义，JSON 均为 UTF-8 文本。时间均为 UTC ISO 8601。

| 表 | 字段与语义 |
|---|---|
| episodes | id 为实验主键。campaign 与 iteration 联合唯一，0 是 Baseline。scope 为可比上下文哈希，backbone、dataset、task 为主题。signature 和 direction 用于查重。facts、hypothesis、interpretation 为三类独立 JSON。projection 为 Agent 可见摘要，created_at 为归档时间 |
| failures | episode 与 attempt 构成主键，attempt 从 0 开始。scope 限定适用范围，kind 是七种 P2 分类之一，data 为失败证据 JSON。成功修复前的失败同样保留 |
| semantic | id 由范围、类型和修改对象确定。scope、kind、evidence、statement、updated_at 存储可重建的有据观察，不是可执行规则 |
| external_sources | id 为来源哈希，kind 限定 PAPER、DOCUMENTATION、IMPLEMENTATION、EXISTING_SKILL。citation、summary、keywords 为人工登记的引文、摘要与检索词 |
| distillations | episode 为触发实验，triggers 保存周期与事件原因，versions 是新增的 [skill_id,version] 数组，created_at 为触发时间。无合格证据时允许空数组 |
| skills | id 与 version 联合主键，scope 为适用条件，status 为生命周期状态，data 是完整 Skill JSON。部分唯一索引限定每个 ID 只能有一个 ACTIVE 版本 |
| skill_events | id、version、at、status、event、snapshot。每次状态变化或置信度变化追加完整版本快照 |
| studies | id 为研究 ID，skill 和 version 指向候选版本，report 为经 Harness 计算的 A/B 比较结果 |

### Episodic Memory

`episode` 命令返回三个命名空间。它们由 Harness 根据固定字段拆分。Agent 无权提交评价结果、SQL、验证结论或状态转换。

| 命名空间 | 内容 |
|---|---|
| OBSERVED_FACT | experiment_id、campaign_id、iteration、backbone、dataset、task、scope、adapter、parent_iteration、parent_experiment_id、parent_commit、git_commit、manifest、source、change、changed_files、code_diff、training_config、random_seed、random_seeds、protocol_hash |
| OBSERVED_FACT · 执行 | phase、job、attempts、trials、confirmation、verification、parameters、training_time、peak_gpu_memory、gpu_seconds、provider_calls、artifact_paths、checkpoint、checkpoint_hash |
| OBSERVED_FACT · 结果 | metric_name、primary_metric、secondary_metrics、delta、seed_wins、confirmation_scope、execution_status、promotion_status、reason、failed_stage、failure_type、security_event、failure_patterns、repairs、repair_reason、repair_history、trajectory、skills_used、memory_retrieval、duplicate |
| HYPOTHESIS | hypothesis、plan、modification_summary 和 repairs 中的历史假设。属于未验证的研究提议 |
| INTERPRETATION | reflection，包含 Agent 解释或失败时的降级反馈，不覆盖 Harness 写入的事实 |

阶段未发生的字段可为空或缺省。原始事实保留 P2 的逐 seed 权重指纹、主次指标、逐级 Gate 报告、修复证据和进程回执。详见 [验证协议](verification.md)。`skills_used` 是传入提案上下文的版本，无法证明语言模型遵循了建议。duplicate 包含 status、related、signature、direction。memory_retrieval 记录提案阶段序列化字节数和历史引用。

### Failure 与 Semantic Memory

失败 data 保存 pattern_id、failure_type、trigger_condition、scope、supporting_evidence、confidence、related_experiments，以及 failed_hypothesis、failed_modification、recovery_attempts、recovery_outcome、detail、repair_evidence。可由实验 ID 和尝试索引追溯到 Gate 或修复记录。失败模式仍由 P2 的精确匹配规则决定是否拦截。跨 Campaign 的相似性只用于提示。

在相同范围最近 50 条非 Baseline 记录中，按文件和变量聚合模型行为、具有多次支持的方向和反复失败类别。每组至少两个合格实验，跳过的重复提案不构成额外的训练失败证据。evidence 保存来源 ID、方向归一化的 delta 和决策。PyTorch 数据特征记录训练文件字节数、指纹与任务类型。没有通用的用户数、物品数或稀疏度推断。模型与数据范围以及逐条证据是解读这些陈述的必要条件。

外部接口为 `ExternalKnowledge.search(query, limit)`。本地实现 `References.register(kind, citation, abstract, keywords)` 在调用方事务内登记来源。可替换 Memory.external 以扩展检索。本阶段不联网抓取论文，不自动激活导入的 Skill。外部内容始终标为 EXTERNAL_REFERENCE。

## 每轮检索

1. scope 绑定 Adapter、任务类型、Backbone、Dataset、主次指标及方向、协议、原始模型清单、输入文件路径和哈希、训练配置、允许修改范围、属性绑定和参考损失。去掉 Campaign ID，支持在相同实验条件下复用。种子参与查重签名，支持使用新种子做后续验证。
2. 提案前按 Champion 假设和任务名查询，重试使用上一提案。当前假设在第一次提案后才存在，因此反思前再使用实际假设检索。不会为此增加一次 LLM 调用。
3. 注入同范围 ACTIVE 指导、最近最多五条本 Campaign 记录、最多三条同范围失败、四条语义知识、八条相关实验和三条外部参考。综合排序依次考虑同范围、模型、数据集、任务类型、关键词交集和跨 Campaign 来源。不同模型必带 CROSS_BACKBONE_REFERENCE，同模型不同范围为 CONTEXT_REFERENCE。严格同范围才可以注入正式 Skill。
4. `memory_context_bytes` 默认 16384，最小 512。逐条检查 JSON 序列化后的 UTF-8 字节数，超出则跳过或缩减最近记录。限制仅作用于全部检索片段，不包括当前模型源码、当前实验、系统指令和输出。Agent 摘要不包含权重路径、原始日志、确认集数据和分数。
5. 相同范围、父模型文件指纹、目标文件、变量、修改值和随机种子为 EXACT。父模型及修改对象相同但签名不同时，若假设前 512 字符的 SequenceMatcher 相似度达到 0.8，标记 SIMILAR。检索和查重均使用本地 SQLite 与文本匹配，不使用向量服务。

## Skill Schema

所有技能只以建议文本出现在 Agent 上下文中。Harness 的 TaskSpec、预算、Gate、决策、执行路径和 SQL 写入权不经过 Skill。Agent 输出只解析已定义的假设、计划、修改和反思字段。

| JSON 字段 | 类型 | 含义 |
|---|---|---|
| skill_id | string | 方法类别和范围哈希前缀，同一方法的不同版本共享 |
| name | string | 方法名称 |
| version | int | 从 1 开始单调递增 |
| category | enum | DIAGNOSIS、RESEARCH、MODIFICATION、EXPERIMENT_DESIGN、REFLECTION |
| description | string | 证据来源概况及观察计数 |
| scope | string | 完整适用范围哈希 |
| applicable_backbones | string[] | 当前证据支持的 Backbone |
| applicable_tasks | string[] | 任务类型 |
| applicable_datasets | string[] | 数据集范围 |
| preconditions | string[] | 所需条件及上下文 |
| procedure | string | 可复用的研究操作建议，不能执行代码 |
| expected_outcome | string | 希望改善的行为 |
| supporting_experiments | string[] | 提炼来源 ID，至少两个不同的同范围非 Baseline 实验 |
| counter_evidence | string[] | 反例实验 ID 或拒绝该版的验证 ID |
| confidence | number | 规则评分，非校准概率。提案 0、候选 0.25、验证通过 0.75，每个经核实的反例减 0.25 |
| validation_status | enum | PROPOSED、CANDIDATE、VALIDATED、ACTIVE、DEPRECATED |
| validation_ids | string[] | 对应 studies 的研究 ID |
| created_at / updated_at | string | 版本创建时间和最近一次状态变化时间 |

### 提炼和生命周期

默认每个 Campaign 每五轮检查一次，不计 Baseline。连续同类失败、精确重复修改、同对象多次晋升或参数数量变化也会触发。参数量变化仅是结构变化的一个信号。提炼器根据证据选择方法模板，统计历史修改对象、重复次数和失败项，把常见目标和检查名加入建议。没有合格证据时仅记录触发事件。没有额外 LLM 调用。

| 类别 | 提炼依据 |
|---|---|
| DIAGNOSIS | 反复失败的检查或连续同类失败 |
| RESEARCH | 同范围同变量有多次成功 |
| MODIFICATION | 参数数量发生变化或类似修改多次得到支持 |
| EXPERIMENT_DESIGN | 出现重复提案，提示先检查已失败的精确修改 |
| REFLECTION | 周期窗口中区分观察、解释与待验证假设 |

新方法先写 PROPOSED 事件，核验独立来源 ID 后进入 CANDIDATE。提炼时的两个事件在同一事务内保存。修订生成新的 PROPOSED 版本，必须重新整理和验证。一次验证拒绝会将候选归为 DEPRECATED 并保留报告。通过只进入 VALIDATED，须显式执行 activate 才会被普通 Agent 检索。同 ID 的旧 ACTIVE 在新版本成功启用时才会被替代，历史快照保留。counter 只接受使用过该版指导、具备失败记录、且未登记过的同范围后续实验。置信度归零会自动废弃。也可由操作者主动下架。

## 独立验证与示例命令

```powershell
$candidates = python mle.py --root $root skills --status CANDIDATE | ConvertFrom-Json
$s = $candidates | Where-Object category -eq EXPERIMENT_DESIGN | Select-Object -First 1
python mle.py --root $root validate-skill $s.skill_id $s.version configs/tasks/skill-study.yaml
python mle.py --root $root skills
```

下面的命令按实际状态选用。验证未通过时不能执行 activate。修订后使用新版本号。

```powershell
python mle.py --root $root study <study_id>
python mle.py --root $root activate <skill_id> <validated_version>
python mle.py --root $root revise <skill_id> <version> "Review the failed gate before proposing a change."
python mle.py --root $root organize <skill_id> <new_version>
python mle.py --root $root counter <skill_id> <active_version> <failure_experiment_id>
python mle.py --root $root deprecate <skill_id> <version>
```

每次 validate-skill 串行启动两次全新的 Campaign，分别拥有独立数据库和自己的 Baseline，不加载提炼库中的实验、外部资料或对方历史。两组沿用同一底层 Provider、模型、源码、任务、数据、评价协议、随机种子、环境指纹和相同预算上限。A 使用已有正式技能，B 在其基础上加入候选，同 ID 修订则替换原版。每组使用完整的 TaskSpec 预算，整个比较最多消耗两组预算。真实 Provider 会产生真实请求费用，默认示例只用 Mock。

研究 ID 对应 `<root>/studies/<study_id>/report.json`。两组的原始证据位于 A、B 子目录。默认示例用 103、104 代替提炼阶段的 42、43。held_out_seeds 标识种子是否与提炼证据完全分离。未更换任务时不主张跨任务泛化。样本不足、基线不一致、预算导致提前终止或环境不一致时，保留 INCONCLUSIVE 文件且不晋升。有效研究完成后可用 study 命令查询数据库中的判定。

| 指标 | 算法 |
|---|---|
| hypothesis_quality | 每轮检查假设与计划非空、假设包含修改值、假设包含指标名、G1 通过。取四项均值再对轮次平均。仅反映结构完整性 |
| experiment_success_rate | 晋升轮数除以所有非 Baseline 轮数 |
| duplicate_experiment_rate | EXACT 轮数除以所有非 Baseline 轮数 |
| improvement_per_gpu_hour | 按方向折算的最终 Champion 相对初始 Baseline 的净改善乘 3600，再除以非 Baseline 工作进程累计计费秒数。Mock 是基于 CPU 墙钟的模拟值 |
| execution_success_rate | execution_status 为 SUCCESS 的轮数除以所有非 Baseline 轮数，SKIPPED 不算成功 |

验证通过须同时提高净改善和实验成功率、重复率不增加，且其他三项不下降。时间抖动本身不能产生正向晋升。每组至少 3 轮且保留 G4 要求。该规则是筛选门槛，尚未进行统计显著性推断。Mock 对“避免相同失败修改”的提示有专门的确定性响应，适用于验证控制逻辑，不能代表真实模型收益。
