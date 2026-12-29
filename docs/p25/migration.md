# P25.3 拆分顺序与验收计划

[职责设计](architecture.md) · [状态与恢复](decision_state.md) · [原始导入快照](imports.json)

## 当前模块的责任归属

每个原文件列一次，表示迁移的主要责任方。表中逻辑分区不等于目标目录数。优先以函数为单位拆分跨边界职责。保留包外入口 `study_runner.py`、`backbone/`、`benchmark_p7/`、验收器和运维工具的现有位置。`memory.sql` 随存储协议版本化。

|逻辑分区|当前模块名（省略扩展名）|迁移重点|
|---|---|---|
|装配与兼容入口|`__init__ cli study_runner v15 ablation`|保留批次、角色分配及组别语义，拆出任务相关配置|
|共用数据契约|`schemas`|先分离纯类型与序列化，I/O 保留兼容入口|
|科研判断与上下文|`agent actions context`|提取阶段选择、判断契约和响应解析，副作用回交 Harness|
|模型通信与外发|`deepseek egress llm`|区分白名单、提示词、请求构造、传输和用量解析|
|运行控制与裁决|`harness campaign live_budget live_protocol policy verification workspace`|保留唯一预算、作业与晋升所有者，文件操作留在受信侧|
|历史与工具|`memory retrieval embedding feedback observations novelty comparison`|截点查询、诊断、历史对比和重复检测分权|
|论文工具|`sources source_http literature method_evidence paper_evidence`|保留单独许可、来源绑定与限额，默认关闭路径不变|
|技能与验证|`skills learned distillation study live_cycle paired_cycle cycle_policy cycle_snapshot`|历史取证和审计另拆，技能状态只由受信事务变更|
|存储与轨迹|`storage research_trace`|保留数据库布局、事务和审计来源|
|推荐任务实现|`adapters mutation sampling scoring architecture diagnostics p7_integrity`|通用接口与 BPR、其他骨干和 P7 规则分开|
|进程及独立作业|`supervisor worker worker_guard execution guard probe sandbox prediction heldout`|保留执行路径和隔离边界，终测相关代码只列归属，不运行|
|报告与离线评价|`reporting campaign_report v15_report p20_decision statistical_analysis`|只读消费记录，评价标签不进入公开决策|

## 先保护可重建性

**第一处代码变动前先建立独立的 P24b 对照副本。** [P25.1 备份](handoff.md) 反映整合前状态，不能单独代表 P25.2 的未提交主线。按 [P25.2 导出说明](mainline.md) 在新目录导出并核验 139 项、清单与旧 PIN。另存本轮将改动的开发树独有文件和当前差异，记录路径、字节摘要和新增文件。禁止在运行目录上原地迁移。

当前 `ops/p25/rebuild.py` 锁定 P24b，`acceptance/p201_rc.py:46–87` 限定目录和文件集合。`study_runner.py:34–37` 与 `harness.py:35–44` 只扫描包顶层，后者还用文件名作为键。搬入子目录会漏收，简单递归并沿用文件名会产生同名碰撞。引入新模块前应同时完成下列准备。

1. 为新开发版本另建允许清单和验证入口，沿用旧版逐字节校验强度。保留旧验证器、清单和 PIN，旧校验只在原版对照树运行。新版本禁止回填旧批次。
2. 以相对路径统一源码导出、运行环境指纹、源码归档和独立重建。区分包文件与受限工作区数据。多余文件、路径别名、缺失和篡改应在构建时阻断。若先用平铺模块，仍需纳入新版本清单。
3. 在独立检出目录验证脚本启动、包导入、SQL 资源、动态加载和源码指纹。暂不移动 `supervisor.py`、`worker.py`、`worker_guard.py` 或它们按文件名加载的实现。不并存 `agent.py` 与 `agent/__init__.py` 这类同名入口。

## 建议实施顺序

每批保持原函数签名、旧导入入口及测试注入点。新增实现只依赖下层规则或注入的接口。独立副本验收后再切换开发入口。下面是后续计划，本阶段尚未执行。

|次序|边界及拟拆出单元|为什么在这里做|完成标志|
|---|---|---|---|
|1 · P25.4 首个小改动|`deepseek.validate_finding` → 纯判断校验，`actions.check_inquiry` 与旧 Provider 入口共用|先切断 `actions → deepseek`，不碰网络、状态、模型和回执|旧调用方式可用，缺字段、布尔冒充整数、非有限数与错误枚举照旧拒绝。结构合法但判断错误的样本仍能进入离线评分。|
|2 · 决策契约|`actions.stage/check_inquiry/validate`、`context.delivered_episodes`、`agent.check_reflection` 分出阶段、引用和反思规则|Provider 与 Agent 先共享契约再分离|按步验证菜单、引用、空检索和 PARTIAL，保留原结果和错误分类。|
|3 · Provider|拆 `deepseek.instruction`、`_resolve_*`、`_validate`、`_post`、`_usage` 和 `egress._Scope` 各操作投影|先稳定回包预检，再拆传输。保留 `public_view` 与 `outbound` 唯一出口|固定输入的 body 字节、摘要、缓存分区、回执和失败码一致。用旧版独立样例交叉核对，避免发送端和回放端同时改错。|
|4 · 回合与记忆|`actions.advance` 分为下一步计算、工具执行和终局写入。`live_cycle.past/prior/contrast/packet/grade` 与 `check_stages/check_views` 分离。`memory.archive` 由统一事务编排|先稳定阶段和视图，再限制对 Manager 的直接访问|相同历史只能查到同作用域证据。读操作无写入。原子归档失败不得留下部分结果。|
|5 · P25.5 控制和作业|拆 `harness.ExperimentManager` 的提案、作业、反思、裁决和错误路由。提取 `campaign.call_key` 及暂停契约。分开 `live_protocol` 的冻结和门禁逻辑|先收窄 Agent 权限，再整理计量与训练边界|未知回执不重发，作业无重复，三种子和独立 Confirm 路由、G0–G4 与 Champion 一致。|
|6 · 任务适配|复用 `BackboneAdapter`，分出任务声明、变更预检、作业输入、测量读取。将 `schemas` 和 `mutation` 的公用定义放到下层|通用流程可用合成任务测试，不依赖 BPR 特定字段|原任务构造仍强校验，原训练、权重加载和指标计算保持一致。|
|7 · 技能和上层装配|`paired_cycle._plan/_arm/_decision/_transition/_cycle` 分出计划、执行、裁决、状态写入。`v15` 和 `study_runner` 保留入口，`harness` 注入边界检查|跨进程与多事务的恢复风险最高，放在单回合稳定后|无候选、验证不足、拒绝、验证通过和发布中断均可复核，不增加技能机会。|

## 可执行验收范围

先用现有用例覆盖，再补齐缺口。以下是迁移验收条件，不能引用 P25.2 的历史通过数替代。测试输入仅用隔离合成数据、模拟传输和独立临时数据库。禁止使用历史运行根做可写夹具。

|风险|可复用的测试或对照|还需核对的断言|
|---|---|---|
|构建漏收|`tests/test_p25_rebuild.py` 和新版本清单测试|新文件、同名嵌套路径、换行、篡改、隔离导出和旧版独立重建|
|错误引用或泄露|`test_p201_runtime.py` 的 `test_p24_catalog_without_delivery_is_not_citable`、`test_p24_inquiry_limits`，`test_p201_provider.py`|未交付、跨步错号、父代错误和越组均拒绝，公开视图无 Confirm 明细和本地路径|
|调用重复或超额|`test_p201_budget.py`、`test_p24_settled_then_unknown`、`test_unknown_never_repeated`、`test_invalid_indexed_call_stays_paused`|断点前后每个键的发送次数、预留、结算和暂停原因相同|
|模型和门禁漂移|`test_p201_harness.py`、`test_p201_protocol.py`、`test_p22_design_cycle` 与 [P25.2 共同字段](regression.json)|父代、假设与实际修改绑定、动作、种子、Search、Confirm、拒绝原因和晋升逐项比较|
|实验条件污染|`test_p23_campaign`、`test_p201_papers.py`|M0/M1/M2 菜单隔离。未开放论文的组无法调用论文工具|
|经验与技能漂移|`test_d54_partial_resume`、`test_d52_late_cycle`、`test_d5_cycle`、`test_p201_cycle.py`|失败留档、局部判断、合法弃权、空生成、独立 A/B、验证结果与后续采纳分别检查|

所有简称 `test_*` 的用例名见 `tests/test_p201_runtime.py`，其他测试文件均在 `tests/`。按同一合成输入分别比较旧对照树和新版本。随机标识、实际耗时、目录与新源码版本摘要须单列差异原因，不能屏蔽业务字段、授权检查或科学裁决。出现未解释差异时保留隔离结果，停止切换并从对照副本复核，不改历史参考值。

## 本阶段复核命令

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p25/rebuild.py
if ($LASTEXITCODE -ne 0) { throw 'P24b drift' }
& $py -I -B -S ops/p25/dependencies.py --check
if ($LASTEXITCODE -ne 0) { throw 'Import snapshot drift' }
```

第一条核对固定输入与环境，第二条重新解析包内导入并对照快照。两者都不证明迁移后行为等价。P25.3 止于设计和静态核验，P25.4 从备份与新版本清单开始。历史目录保留到 P25.8 单独处理。
