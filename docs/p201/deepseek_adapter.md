# P20.1-A｜DeepSeek 适配边界

本阶段只用合成请求和注入响应，**未读取真实凭据、未联网调用模型**。以下为协议与离线验收，不是远端可用性或账单证明。旧 `OpenAICompatible` 保持原路径；新协议仍由同一个 `ResearchAgent` 提案、选工具、反思和归纳，训练、门禁、权限与晋升不交给模型。

## 冻结参数

主审于 2026-12-21 核对 `api-docs.deepseek.com` 的 `zh-cn/quick_start/pricing`、`api/create-chat-completion`、`guides/thinking_mode`、`guides/json_mode`、`quick_start/rate_limit`。执行日必须重新核对官方模型、参数与人民币价格。`deepseek.profile()` 是纯函数；`p201-deepseek-v2` 固定 HTTPS POST `https://api.deepseek.com/chat/completions`，不继承旧供应商的端点、密钥、默认参数或美元估算。

- `model=deepseek-flash`；文档对应 `DeepSeek-V4.1-Flash-1214`，与响应中的 `reported_model` 分列。返回别名不能证明具体权重版本。`system_fingerprint` 也不是版本证明。
- 文档上下文 1M、最大输出 384K；本地请求更小：**整个 UTF-8 JSON 请求体**最多 81,920 字节，输入槽 82,944，`max_tokens=4096`。官方取值 1–393216，未设时非思考默认 8K、思考默认 64K（max 为 128K）。超出则不发，不做尾部截断。字节预留不等于供应商分词承诺。
- 显式 `thinking={"type":"disabled"}`，`temperature=0.3`。两参数都省略时默认开启思考，思考时温度不生效。`thinking.type` 显式设置优先；否则 `reasoning_effort` 的 none 关闭思考，low/high/max 开启；默认 high，兼容值 minimal→low，medium/xhigh→high。本协议不传该参数或 top_p，Flash 非思考时 top_p 固定为 1。未见正式支持生成 `seed`，故 `remote_seed=null`、不发送 `seed`。Campaign 的 17 与主训练 `[42,43,44]`、验证训练 `[1042,1043]` 都是本地种子，不保证远端复现。
- 在正式 Harness 中，模型和采样设置之外仅发送 `user_id`、`response_format={"type":"json_object"}` 和两条 `messages`。`user_id` 为 `p201_` 加批次摘要与角色的二次规范摘要前 40 位十六进制数；仅作官方 KV 缓存分区，不是用户编号、种子、凭据或应用权限。系统消息给出 JSON 示例和字段约束；用户消息是一个 JSON 字符串。无原生联网、函数调用、流式增量、历史聊天、重定向、自动代理或自动重试。论文只从 LIVE-B 冻结许可快照投影。

## 接入与回调

`DeepSeek(arm)` 只接 `p7-v15` 中 `runtime.version=p201-a` 的匹配 profile/角色。Harness 先调用 `reserve(operation)`，把**同一字典**连同预算预留持久化；`complete(operation, context)` 只消费匹配的 PENDING 一次。仅协议层经独立审批的 live 执行才进入 `deepseek.authorized()`。仅在 live 预留和外发检查完成后，适配器才读取进程的 `DEEPSEEK_API_KEY`，只用于 HTTPS 认证头，不进 JSON。不读 `.env`。上下文管理器是进程内防误用约束，不是抵御任意本地代码的隔离沙箱。

离线用 `with deepseek.simulated(callback):` 包裹真实 StudyRunner 执行；仅 `live=False` 可用，出口是受信的进程内回调，不能与 live 嵌套或自动回退。回调只接 `body: dict`，不用认证信息；按 `view = json.loads(body['messages'][1]['content'])`、`view['operation']` 分派。返回标准非流式字典。例如下列仅是提案弃权示例，非通用回复脚本：

```python
assert view['operation'] == 'plan_enhanced'
reply = {'status': 'INSUFFICIENT_EVIDENCE', 'reason': 'No defensible change.'}
return {'model': 'deepseek-flash', 'id': 'sim-001',
        'choices': [{'finish_reason': 'stop', 'message': {
            'role': 'assistant', 'content': json.dumps(reply)}}],
        'usage': {'prompt_tokens': 800, 'completion_tokens': 32, 'total_tokens': 832}}
```

`message.content` 必须是字符串，不是字典。回调的 `sent=True` 表示交给模拟传输，`live=False` 明确区分，绝非远端成功证明。样例用量为虚构值。

| operation | 可外发的特有信息与易错点 |
|---|---|
| `plan_enhanced` | LIVE-A。P9 的 `score_contract`、父树、规模、可编辑 DIM/INIT_STD；绝不传 `backbone_structure.*.source`。`change` 是 `score.json / score / {version,tree}` 或 `bpr_mf.py` 单一数值设置。须使用两输入、唯一根规约、满足资源上界，不能照抄父设置。另可用仅含 status/reason 的 NO_OP 或 INSUFFICIENT_EVIDENCE。|
| `research_action_enhanced` | B/C。一次仅 `name,purpose,parameters,evidence_ids`。可用工具随步骤变；取 `tools` 的键，不拿上一步菜单推断。诊断和比较仅受控训练及 Search 汇总，动态种子键为十进制字符串。提交时复制 `legal_changes` 中一项；固定 `sampler.json / NEGATIVE_SAMPLING_EXPONENT`，同父未试选项可能耗尽，此时应弃权。内外引用顺序一致；`EV:action:` 用真实已返回的诊断键，不用占位符。B 的 `read.start` 取命中项非空 `line`，仅一段；三条原文摘录与本地解释按 `paper_evidence.PROMPT` 分开。C 只有验证 B 臂获分配建议，主流程第 4 轮起才可能检索到已激活建议，`adopted_skills` 用 `skill_id@version`。|
| `reflect_enhanced` | `outcome.scores_by_seed` 仅 Search，可能是空表或部分训练种子。`OBSERVED_FACT` 要传 `evidence_index` 的**整数**键列表，不是字符串、EV 文本或完整对象。Harness 映射回证据 ID；仅 C 主流程第 3 轮且 `may_learn=true` 时可加布尔 `request_skill`。|
| `learn_skill_enhanced` | 仅 C 主流程边界。`experiments` 是当前格的字典，复制第 1、2 轮完整 `fact` 对象，按轮次升序；是首训练种子的配对 Search，而不是全种子均值。无外部引用、无前代，`action=new`、`parents=[]`。证据不足、方向或决策不一致应返回 `{"method":null}`，不能补造证据。|

`egress.outbound` 只重建每种操作许可的字段。公共部分限 P7 任务及指标、当前格父模型与 Search、数值余额、已授权近期摘要与记忆。种子、指标、分组、门禁状态（仅 G0–G3）、操作证据、实验 ID、建议版本、引用与表达式按类型分别校验。没有数据库、原始行为、原始代码、工作路径、其他格记录或 Confirm/Test 明细。系统消息来自受信常量，论文、假设和建议只作不可信数据。批次归属、历史可见性、技能资格和论文许可依赖上游 `live_protocol`、`retrieval`、`live_cycle`、`paper_evidence.check_view`；字段过滤不能替代这些来源校验。公开短文本有长度、可打印性和敏感模式检查；可能误拒复杂公式、网址或多行段落，也不能识别任意编码的秘密，真实出站前仍需审查许可文本。

## 失败、回执和复核

- 只接收 HTTP 200、无 `error`、唯一 `choice`、`finish_reason=stop` 的非空 JSON 对象。`length`、`content_filter`、`tool_calls`、`insufficient_system_resource`、`aborted`、未知原因、纯空白、重复键、非有限数、非法 UTF-8、错误 schema 均不进入决策缓存。模型附带的 `reasoning_content` 不读取为决策、不写回执。只对合法对象记 `reply_sha256`，`result_sha256` 由预算层绑定实际缓存（反思已转换索引，两个哈希可不同）。
- 记录本地调用编号、传输状态、耗时、请求体字节与哈希；`request_id` 取安全的 `x-request-id` 或响应 `request_id`，`response_id` 对应 JSON `id`。不合规或缺省元数据记 null，不保存请求头、原始响应、错误正文、异常链或私有推理。
- `usage.prompt_tokens`、`completion_tokens`、`prompt_cache_hit_tokens`、`prompt_cache_miss_tokens` 单独保留；缓存分项一起缺失为 null，不伪作零。能解析时即使决策失败也保留用量。缺失或矛盾的用量不当作免费。`estimated_usd=null`，人民币定价与核账见 `live_budget`。
- 401/403、429、超时、网络失败均不自动再发，进程中断时以已落盘预留为准，未知结果交给预算层暂停核账。连接/读超时和读取截止检查不构成 OS 级硬实时保障（例如系统解析阻塞）；不可据本地超时推断远端未执行。

隔离复核：在 P20 哈希校验后叠加 `p201/` 的全新临时重建树，按交接环境运行 `python -B -m pytest -p no:cacheprovider -q tests/test_p201_provider.py`，初版 36 项通过；最终复验另含多轮摘要与 aborted 用例，见交接。仅验证上述本地行为和合成数据形状，不证明真实模型接受参数、返回质量、价格或计费时点。
