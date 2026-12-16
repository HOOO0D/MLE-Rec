# P6.4 单 Agent 长程科研 Campaign

本页覆盖启动条件、运行与恢复、预算、证据和限制。实际运行结果见[验收记录](evidence/README.md)。本轮使用低成本 Validation-only 配置，所有曲线来自真实回执。没有读取 Test，也没有开展消融实验。

## 固定协议与准入

- `acceptance/campaign.py` 每次只启动指定阶段。实验仍由 `Harness` 驱动，状态和决策保存在 SQLite。每次迭代从当前 Champion 创建一个候选，保持现有单分支、串行、G0–G4、限次修复和独立排名流程。
- 复验使用真实服务执行规划、局部实现、隔离训练、验证、反馈和反思，验证 P6.1–P6.3 共同工作。单个成功的 HTTP 请求或离线替身不能证明自主闭环通过。
- `CampaignSpec` 由 `TaskSpec` 与阶段控制字段解析为 `campaign_spec.json`，配置散列保存在数据库。固定原始清单、环境和 Harness 指纹、任务、数据与评价器哈希、Provider 指纹、Prompt 版本、最大成本和初始 Active Skill 快照。初始化时原始提交和训练权重使用基线字段引用。首次基线完成后，实际提交和各种子权重 SHA-256 记录在 `campaign_summary.json.initial`，基线始终为第 0 条。不得原地更改配置续跑。
- Pilot 依赖通过的独立单轮复验。Full 依赖五轮 Pilot 均有真实计划、补丁、训练、结构化反思、诊断与 Memory，且观察到恢复记录及第五轮提炼事件。准入时比较代码、配置、环境、模型、测评协议与服务指纹。不同阶段独立训练基线和管理 Champion，共享该版本目录下按适用范围检索的经验。
- 使用 Amazon Sports and Outdoors 训练子集，前 1,500 用户，18,902 条训练事件，515 个验证用户。每条验证样本含 100 个固定负例，首种子 42，追加种子 43。训练 3 epoch、batch size 128、CPU。NDCG@10 越高越好，首种子和复验的改善门槛均为 0.001，要求两种子均胜。没有独立确认集，多种子只衡量稳定性。未标定足以支撑科研结论的完整训练时长，不能据此推断最终泛化性能。
- `FidelityObservation` 声明 fidelity_level、proxy_metric、proxy_cost、proxy_prediction、full_evaluation_result 和 calibration_status，默认禁用代理点评。现有 confirmation_path 独立确认入口保留。隐藏 Final Test 仍未建立，测试数据不得进入搜索流程。

## 用法

### 最终版本的代码与反思接口

规划阶段可以选择五种已授权组件。Agent 在生成或修复时返回一个嵌套的前缀表达式树。叶节点是当前函数输入名或范围内的数字。内部节点为二元四则运算或注册的一元逐元素函数。深度上限 8，节点数上限 24。Harness 根据父函数签名生成单个 return，之后仍执行原有 StructuredPatch、父提交和源码哈希绑定、AST 静态校验与运行时隔离。树的格式错误可按无效响应策略重试，真正提交的补丁仍须通过 G0。不会将旧版本的越权操作自动改写为合法代码。

反思阶段由 Harness 枚举当前可用证据编号。Agent 选择整数索引并分别给出解释、猜测和不确定性。Harness 将编号还原为证据 ID 并再次检查可用性。错误编号不会被替换成默认引用。应同时检查模型决策和反思状态。即使模型因性能不足正常拒绝，反思失败也可能导致 Pilot 不具备后续准入资格。

### 准备与执行

在具备 [P6.3 隔离条件](../p63/README.md) 的 Linux x86-64 独立 PyTorch 环境运行。先做本地检查，命令使用新目录，已存在的目录请保留。

```bash
python -B src/mle_rec/sandbox.py
python -B -m backbone.prepare --model sasrec --device cpu --level L2 --users 1500 --epochs 3 --campaign-id p64 --output data/p64
python -B acceptance/equivalence.py data/p64/task.yaml
python -B mle.py --env-file .env llm-check
python -B -m pytest -q
```

以下命令会调用付费 API。只有在获得单独预算授权时才执行，逐阶段检查上一步的 summary、history 和 ledger。不要对已有实验改名重试来绕过预算。`.env` 来自 P6.1，使用 MLE_REC_ENDPOINT、MLE_REC_MODEL 和 MLE_REC_API_KEY。服务地址若仅为裸域名、/v1 或 /api/v1，脚本只在当前进程内补齐 Chat Completions 路径。两个价格变量均可选，未提供时费用未知。密钥不会进入候选、报告或请求日志。

```bash
python -B acceptance/campaign.py PREFLIGHT --live --root runs/study-new
python -B acceptance/campaign.py PILOT --live --root runs/study-new
python -B acceptance/campaign.py FULL --live --root runs/study-new
```

运行中请求暂停用 `python -B mle.py --root runs/study-new pause p64_pilot`。恢复用 `python -B acceptance/campaign.py PILOT --live --root runs/study-new --resume`。Full 使用对应的 FULL 和 p64_full。Pilot 在第二轮后主动测试一次暂停和重新加载。查看历史或重建报告用 `mle.py --root runs/study-new history p64_pilot` 或 `report p64_pilot`。

### 预算与恢复

最终验收脚本为新复验、Pilot、Full 分配的上限分别为 4、17、33 次请求及 300、1,950、4,050 秒。每个请求最多 2,048 输出 Token。这些是本次验收脚本使用的配置，独立研究应根据新授权配置自己的额度。

1. 当前脚本每阶段硬限制请求次数与运行轮数，单请求最多 2048 输出 Token。任务中的 GPU 秒为单设备工作进程占用时间的保守账本，CPU 测试没有消耗 GPU。控制器把墙钟剩余时间用于准入、作业时限和请求超时。暂停期间也消耗墙钟。收尾、落盘和网络超时可能发生在最后一次检查之后，不能视为进程级实时中断器。
2. 可在新建 Campaign 时设置 `max_api_tokens_if_supported`、`max_api_estimated_cost`。以输入上下文字节上限、指令余量、输出上限和本地配置单价估算下一次调用。配置上限时如缺 usage 就停止后续调用。未配置价格不能启用金额上限。该估算不能代替供应商账户侧限额。多个独立根目录没有共享账户级配额，跨阶段由固定额度分配和汇总审计控制。
3. 提交请求前持久化唯一调用序号。结果落入当前阶段记录后发生中断可复用。无法确认的远程请求保留原记账并标未知，不自动重发。网络瞬断和无效响应各有有限重试，鉴权异常暂停。API_FAILURE 和 INVALID_RESPONSE 可在调用条目中单独观察。反思失败不能改写已获得的客观指标。OOM 不自动改 batch size。协议错误阻止执行，性能失败保留记录并拒绝。
4. 工作进程复用相同作业路径与可信回执。没有回执且失去 supervisor 时按原机制保守结算，不能恢复到 epoch 中间。晋升与状态同步提交，归档与附加 Memory 数据库同事务提交。报告通过临时文件替换，可从数据库重建。接口不保证外部服务端 exactly-once。
5. 连续无改善触发停滞复盘，提供方向集中度、重复记录、训练诊断索引、失败类型、没有产出指标的调用量和其他授权组件。无改善本身不等于无信息。达到轮数、预算、连续故障、过多无效提案、连续无信息尝试或有限 L1 选项耗尽时可停止。L2 不声称穷尽开放表达式空间。

### Memory 和 Skill

`memory_retrieval_trace` 记录检索字节、引用与最近实验。`evidence_references`、`used_skills`、`duplicate_status`、`new_memory_items` 与反思一同归档。相同父版本上的相同失败改动会被拦截。相似方向只提示。语义知识仍需多条带来源的证据。

| skill_mode | 行为 |
|---|---|
| STATIC | 冻结初始 Active 版本，只积累经验 |
| RULE_DISTILL | 默认。每 5 轮及已有事件规则触发，候选与生效快照分离 |
| LLM_DISTILL | 由同一 ResearchAgent 的 distill_skill 周期性选择方法模板和证据，调用计入账本 |
| VALIDATED_EVOLUTION | 仅在预声明 activation_boundaries 核验独立 Study 和已激活版本。study_budget 限制可采纳的研究数，实际 Study 另设目录及任务预算 |

LLM 模式仅接受可信方法模板和当前范围内至少两个不同实验的有效证据 ID。允许空列表。修订、合并、废弃建议只存档待复核，无法直接操作 ACTIVE。独立研究使用原有 validate-skill 与 activate 流程，不从主 Campaign 自动启动。实测主实验采用 RULE_DISTILL。LLM 技能选择及版本边界用离线测试覆盖。

### 产物

每个阶段在自己的目录下自动写出以下文件。原始实验、精确差异、版本仓库、权重和完整诊断保留在本地。

| 文件 | 内容 |
|---|---|
| campaign_summary.json、champion_manifest.json | 状态、停止原因、初始版本、Champion 源码与各权重摘要 |
| experiment_history.jsonl、report.md | 轮次假设、修改、父子关系、指标、验证、资源、决策和失败 |
| best_so_far.csv | 候选值、历史最优、累计设备占用秒、请求数、Token、估算费用、失败类型、重复率、生成技能数 |
| budget_ledger.json | 每次请求回执、缺失用量统计、运行时长与限额 |
| diagnostic_summary.json、memory_summary.json | 按轮诊断、比较、引用与知识更新 |
| skill_evolution_history.json | 每轮实际技能版本、提炼事件与候选版本 |

绘图时区分首种子初筛值和多种子均值。遇到未测量、未知 Token 或未知金额时保留空值。`acceptance/audit_campaign.py` 逐一核验归档、源码、权重、血缘、晋升、调用顺序、隔离和 CSV 曲线。以阶段目录作为位置参数，使用 `--tests` 提供 pytest XML、`--output` 指定新的汇总路径。
