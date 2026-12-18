# P6.9 · 后续研究接入指南

[验收矩阵](README.md) · [架构与门禁](architecture.md)

先选实验层次。在已投影的上下文上比较提案只需要离线回放。需要训练时使用全新 Harness 根目录。需要独立组、冻结菜单和封存终测时，先核实任务符合现有 StudyRunner 协议。每次只改一个研究变量，保留同一初始源码、训练种子、划分、验证规则和预算。正式对照以独立 Campaign 为单位。

## 1. Agent 与候选选择

**已有入口。** [ResearchAgent](../../src/mle_rec/agent.py) 接受实现 `complete(operation, context) -> dict` 的 Provider。增强提案使用 `plan_enhanced` 或 `plan_architecture`。按 [PROPOSAL](../../src/mle_rec/context.py) 给出假设、计划、novelty_check 和一项 change，或只返回 status 为 NO_OP / INSUFFICIENT_EVIDENCE 和非空 reason。反思用 `reflect_enhanced`，事实引用必须可用。L2 的生成与修复另计调用。拒绝越界改动、伪造证据和指标替换。

**可执行的离线接入。** [replay_proposal](../../acceptance/pipeline_replay.py) 只消费已有的有限菜单提案视图。下面的函数在仓库根目录且 `src` 可导入时使用。参数为匹配的已解析 TaskSpec、该轮目录和该轮 record 中的一条 `research_contexts` 回执。[回放测试](../../tests/test_pipeline_closure.py) 在临时 StudyRunner 单元上构造这些输入。

```python
from acceptance.pipeline_replay import replay_proposal
from mle_rec.ablation import LocalPolicy
from mle_rec.schemas import fingerprint, require
from mle_rec.study_runner import read

def compare(task, folder, receipt):
    path = folder / receipt["file"]
    require(fingerprint(path) == receipt["sha256"], "context changed")
    view = read(path)
    fixed = LocalPolicy({"policy": "agent"})  # 离线顺序夹具
    uniform = LocalPolicy({"policy": "uniform", "search_seed": 17})
    fixed.draw = uniform.draw = 0
    return (
        replay_proposal(task, view, fixed),
        replay_proposal(task, view, uniform),
        replay_proposal(task, view, fixed, rank=lambda refs: []),
    )
```

将选择器写成可信本地 Provider，在副本上读 `legal_changes`，按原 schema 返回一个候选。重放指定轮次的内置策略时用 `draw = iteration - 1`，并复用所在单元的搜索种子。返回值是经过 ResearchAgent 校验的提案，不能据此推断训练收益。只传可信本地代码，禁止把远端调用包成本地策略。工具拒绝直接使用 OpenAICompatible，不隔离任意 Python 回调，也不写库、训练、生成回执或晋升。

**正式接入的差距。** ExperimentManager 固定构造 ResearchAgent。比较另一种 Agent 实现时，在新版本的该装配点选择实现，维持结构化校验、调用预留、失败分类和每轮一个输出。将实现版本、选择规则、随机种子及超参数纳入批次冻结与恢复核对。源码放入指纹覆盖范围。禁止在已冻结运行中替换对象或绕开 campaign.invoke。新远端 Provider 还要接入 settings、reserve、用量和缺失成本处理。现有普通命令没有运行时插件参数。

## 2. Memory 排序、消融与迁移

- [Memory.retrieve](../../src/mle_rec/memory.py) 接收 task、state、query、exclude，返回 recent、skills、experiments、failures、semantic、external。内置排序先比较范围、模型、数据、任务，再看词项重合与是否跨 Campaign，至多选 8 条历史实验并受字节预算约束。跨范围内容保留 applicability。ExternalKnowledge 可替换外部资料查询，study 路径不调用它。
- 回放的 rank 回调接收 **已经可见** 的 experiments 副本，只返回不重复、合法的整数索引列表。可重排或裁剪，不能添加未检索记录、改写证据或菜单。空列表只移除该通道。要替换召回池，在新版本把 retrieve 内扫描和打分部分独立出来，保留 scope、exclude、投影、技能快照和预算裁剪。在候选与反思两个阶段验收。不要向策略传 SQLite 连接或全量实验事实。
- 完整历史消融沿用 [G1/G2 或 G3/G4](../../configs/studies/ablation.json)，分别固定无技能或固定静态技能。关闭历史时仍有当前 Champion、即时反馈、归档和失败保护。显式迁移 references 是例外。比较 `memory_retrieval`、`injection`、实际视图及提案引用，区分检索、可见、引用和效果。录入日志不代表 Agent 使用了它。
- [snapshot / transfer](../../src/mle_rec/ablation.py) 只允许改变模型或数据中的一个轴，校验摘要、Provider 和提示版本。只传验证摘要和符合模板的已验证 ACTIVE 建议，在新目标重建基线。通过 [transfer 配置](../../configs/studies/transfer.json) 对比 initial、memory、skills、both。没有合格技能时不得把空投影当作有效的技能干预。

## 3. Skill 提炼、演化与验证

1. 普通 Campaign 按 [CampaignSpec](../../src/mle_rec/campaign.py) 选择 STATIC、RULE_DISTILL、LLM_DISTILL 或 VALIDATED_EVOLUTION。规则提炼观察周期、失败、重复设计等事件。模型提炼复用同一个 Agent，受 [METHODS](../../src/mle_rec/skills.py) 和 [证据校验](../../src/mle_rec/distillation.py) 限制。比较实验可把修订与合并编译为新候选，未提供自由代码型 Skill。
2. propose / revise 产生新版本，organize 需要至少两条同范围、非基线实验。候选尚不能注入日常搜索。A/B 的 B 臂可显式携带待验证版本。两个臂使用独立根目录、相同起点和预算，每臂至少三轮。普通 [validate](../../src/mle_rec/study.py) 记录 held_out_seeds，需主动选择不重叠种子。P6.5 的 G5/G6 另行强制分离 1042、1043。
3. passes 要求净增益和成功率均提高，重复率不升，假设质量代理、执行成功率和单位设备时间改善不退化。结果不足保留 INCONCLUSIVE，失败判定使候选 DEPRECATED。通过后为 VALIDATED，普通路径需显式 activate。VALIDATED_EVOLUTION 在设定边界与预算内采纳带有效研究报告的 ACTIVE 版本。反证可降置信度或弃用。
4. P6.5 的 G5/G6 在提炼间隔处可预留一次独立 Study，验证成功可自动激活，在下一轮边界更新快照。中断或缺结果不能据预留推定成功。跟踪 `study_reservation.json`、`study_result.json`、`skill_evolution_history.json` 和每轮实际暴露版本。Skill Study 子实验单独计成本，不能算作主实验独立重复。

## 4. 新模型与数据

从 [CPU 合成评分用例](../../tests/test_torch_contract.py) 和 [任务字段](../../README.md) 开始。新任务先走普通 L0，不依赖 Amazon 准备器。测试中的离线 Provider 替身仅用于 pytest，普通 torch 搜索不能通过把 provider 填成 mock 启动。

| 接入点 | 最小契约与检查 |
|---|---|
| TaskSpec | 新 ID、模型和数据名，固定训练、验证及可选确认文件，明确 protocol、指标名和方向、阈值、种子与预算。YAML 路径相对配置文件。只允许列明的模块级数值赋值，其余依赖放 protected_files。 |
| 训练入口 | 从快照实现 build_model(source, config)，提供 verification_batch、compute_loss、smoke_test 与 train(model, path, config, seed)。探针含 args、input_shapes、target、output_shape。使用 module_bindings 检查常量真正进入模型。 |
| 评价入口 | 独立实现 build_model 与 evaluate(model, path, protocol, seed)。工作进程严格加载 state_dict，在 eval/inference_mode 中返回恰好匹配的有限指标。独立确认文件需有可区分的目标。 |
| 诊断 | 非去重序列或非固定排名格式先设 collect_diagnostics=false。开启时 train 和搜索 evaluate 须支持 observer 参数并实际采样。确认入口也要支持不传 observer。加入新画像或分组前先验证训练权重、RNG 与评分一致。 |
| 对照批次 | 现有 [benchmark.prepare](../../backbone/benchmark.py) 适配同结构 CSV。新协议需要独立定义划分与 vault 清单、受信入口、合法菜单、预测形状与封存后计分，并新增篡改和标签隔离测试。不可直接放宽现有 freeze 检查。 |

## 5. 代理评估与完整训练的可选调度

**现状。** [FidelityObservation](../../src/mle_rec/campaign.py) 是预留数据类，Campaign 的 verification_policy.proxy 固定 DISABLED。当前每个通过 G2 的正常候选进入训练。G3 是真实首种子验证。代码尚无代理调度、持久化、校准或降级实现。以下为将来接入约定，字段语义不更改现有数据库。

**建议接点。** 在 [ExperimentManager.run_job](../../src/mle_rec/harness.py) 的 verify 分支通过 G1/G2 后、首次 TRAINING 预留前选择路径。仅对新候选执行一次。基线、追加种子、独立确认和终测不经过代理。禁用时保持当前路径。若以后启用，调度器只能建议继续正式训练或暂缓，暂缓应单独记录为未测，不能计作性能失败。代理不可用、结果不可信或未校准时在预算允许下回到完整训练，额度不足按预算停止。先为新状态设计恢复和记账测试，再开执行开关。

| 现有字段 | 后续约定 |
|---|---|
| fidelity_level | 默认 FULL_VALIDATION。预留 PROXY 标识代理观测，不能据此推定已完成验证。 |
| proxy_metric / proxy_prediction | 预测目标名称与有限数值，方向和尺度对应冻结任务，缺测为 null。不得写进 trials 或 confirmation。 |
| proxy_cost | 非负、有限的设备占用秒数，未知为 null。执行前单独预留，失败及中断仍需对账。 |
| full_evaluation_result | 仅从真实完整验证记录关联，只有代理或首种子初筛时保持 null。该字段不参与晋升。 |
| calibration_status | 缺省 DISABLED。未来要区分未校准、已校准与失效，记录适用范围与校准版本。 |

未来用实验 ID、父提交、候选哈希、协议哈希、种子和调度版本关联观测与决策，留存原始量、成本和执行原因。独立校准仅使用开发数据。禁止将代理值、终测或事后阈值输入 G3/G4。当前没有新增算法、执行状态或配置键。
