# P20.1-A｜LIVE-B 资料接口

**仅通过离线工程验证。** 本资料专项测试没有实采、外发、训练或付费。以下采集接口是为另行审批准备的，不是执行授权。P18 的 `sampler-evidence-v1` 仍只接受完整固定英文幂规则；P20 旧协议不接收新快照。LIVE-B 采用 `paper-corpus-v2` + `sampler-evidence-v2`，不把论文原句自动转换为参数。

## 两个独立入口

1. **采集方，非模型工具。** `paper_evidence.collection_plan(query, limit)` 生成待批计划，查询限 `sources.WORDS` 中 1–8 个小写词、1–5 条。`Collector` 默认必须注入合成响应；真实模式必须另给 `live=True`、未存在的独立 `archive` 和已批 `collection_pin`（计划的 `skills.digest`），不能注入传输。仅复用 P11 的固定 Europe PMC HTTPS GET、公开地址校验、TLS、禁止跳转和压缩，无代理、认证、模型或本地实验数据。仅限免费；一次开放获取检索、至多一次该结果中的 PMCID 正文 XML，各 ≤10 秒、≤2 MiB，间隔至少一秒，零重试。下载的是 XML，不是仅下载段落。
2. **研究方。** 只收已核准的冻结文件和独立 PIN。`paper_evidence.approve(corpus,pin,live)` 校验并返回 `europepmc`；`sources.policy(...,study=True)` + `SourceTool` 限快照，HTTP 预算为 0。`snapshot` 仅按本地授权题名和已存片段排序；另有单独核查用的 `replay`，查询含 purpose 和阅读范围均须匹配采集原请求。均不回源。LIVE-A/C 无论文工具；新协议不提供 inspect，不允许模型指定网址、文件、代码、权限或通过 DeepSeek 原生联网搜索。

### 采集、复核和冻结顺序

- `Collector.search()` 仅返回具 PMCID、许可、完整题名和署名的题录；无可用项即停。采集方筛选后显式 `read({source_id, kind:'body', start:N, count:1})`。只取同一 PMCID 和许可匹配的一个完整正文段，≤768 字符，不保存摘要、附件、图片、论文代码或整篇 XML。题录与 XML 须一致，限 CC BY 3.0/4.0 或 CC0 1.0，未知、混合或另行声明权限的段落拒绝。还须人工核实实际许可、署名、段落适用范围及第三方材料。
- `plan.json`、`search.json`、`read.json` 先保留预约再结算，成功记录固定端点、请求、HTTP 状态、媒体类型、字节、响应 SHA-256 和保留投影摘要。实采另记 UTC 时间与耗时；模拟 `origin=fixture`、外部请求 0、时间为空。中断或不明确的 PENDING/UNKNOWN 不自动续发、换根、扩搜或签发快照。计量按单次采集根，不跨人工重开根，另需组织级限额。
- `review()` 返回待审内容。核对计划、原始采集回执、参与者、元数据和所选完整段落是否适用于本地采样研究。区分 retain（题录、定位、单段、回执）和 export（已批题录及该段；限定 LIVE-B、指定接收方，含后续上下文中的引用）；**采集授权不等于外发授权**。审核方另给该对象的 `skills.digest` 作为 review_pin，`freeze(review_pin)` 才能生成 `corpus.json`。拒绝时停止并按保留政策处理，不得降级。正式入口的 `--corpus-sha256` 是独立保管的 `corpus.sha256`（对 payload 的规范摘要），不是文件字节哈希。另存原文件哈希。PIN 不是签名，不能凭自算摘要或 `origin=live` 证明实采和资质；须在受信文件系统及独立审批链下比对。本地未保存原 XML，不能只凭快照重建或重新认证远端原响应。
- `source_id` 绑定来源和 PMCID；`version` 是题录摘要，`content_version` 是整份 XML 字节摘要，`sha256` 是规范化段落的 UTF-8 摘要。`location` 保留 `article_version`、章节 ID/标题路径、段落 ID、页码；缺失记 null，不以文章首页或哈希冒充。页码只读段落显式 `page` 属性。`start=N` 按 body/sec 的直接 p 从 1 起算（含不合格段）；段落正文取 `itertext()` 合并空白。定位及引文偏移以规范文本 Unicode 字符从 0 起、左闭右开计。

## 正式动作与提交示例

`paper_evidence.fixture()` 返回 `(corpus, pin)`；虚构题录与段落，仅供模拟。每次动作均按 `actions.PROMPT` 返回 `name`、`parameters`、`purpose`（例如 `Check sampling evidence`）、`evidence_ids`。示例非固定策略：

1. `diagnose`：`{"id":"EV:champion"}`；可另用一次 `memory` 查历史。
2. `search`：`{"source":"europepmc","query":"negative sampling","limit":1}`。
3. `read`：从 `untrusted_hits` 选择 `line` 非空项；`{"source_id":"<命中 ID>","kind":"body","start":1,"count":1}`，其中 start 必须等于该项 line。前三步可仅引 `EV:champion`。
4. `submit`：沿用 `context.PROPOSAL`，内外 `evidence_ids` 顺序一致，至少含 `EV:champion`、父模型 `diagnose` 成功的 `EV:action:…`、实际送达正文 `EV:external:…`，不拿检索/阅读动作号代替正文。`change` 必须选当前 `legal_changes` 中未尝试过的一项。完整示例见 `p201/tests/test_p201_papers.py` 的 `example(view)`。在 `hypothesis` 内新增五个必填字符串：

```json
{
  "external_claim": "The exponent is selected locally.",
  "paper_method": "Sampling weights depend on item frequency.",
  "paper_conditions": "Implicit pairwise ranking uses unseen negatives.",
  "parameter_choice": "A square root gives a moderate positive tilt.",
  "replication_gap": "Our smoothing, fixed BPR and paired seeds are local choices."
}
```

前三项分别是原文事实、方法、适用条件，每项须为本段内唯一定位的连续原文 8–400 字符，方法与条件不得相同。后两项为本地参数理由和不完全复现的差异（≤400 字符）。模型解释用 `suspected_mechanism`，本地条件与可证伪假设用 `assumptions`、`predicted_outcomes`、`falsification_conditions`，当前干预用 `proposed_intervention` 和受限 P17 `change`。引用正确性只证明出处和位置，不保证语义、科学有效性、论文推荐该参数或完整复现。所有题录和原文均是不可信数据，不能赋权或作为指令执行。缺诊断、无适用证据、无可用新参数时用 `abstain`，不得自动回退或重复训练。固定父模型至多三个其他指数，五轮不保证五次提交。

`actions.budget` 使用 `live_budget.slots`，保留反思与终止动作；每轮至多一次资料检索和一次读取。出站前重建题录和段落投影，提交时 `literature.binding` 对照实际回执、上下文、诊断、证据 ID 与冻结范围，将定位、权限、映射和回执摘要加入原 `source_link`。封存和报告沿用 `method_evidence.verify(folder,row,spec)` / `report(row)`；V2 不沿用 V1 的硬编码解释、受支持指数或美元计价。

## 离线验证

在候选重建的独立临时根设置 `PYTHONPATH=src`，关闭 GPU、网络与 pytest 插件自动加载：`python -B -m pytest -p no:cacheprovider -q --tb=short tests/test_p201_papers.py`，18 项通过。含合成采集、未决回执、权限与来源漂移、严格回放、原始动作/提交/绑定/复核、V1 保留和 C 关闭。替身覆盖传输、诊断输入和预算槽位，不是远端服务或完整 Study 验收。真实接口可用性、实际许可、文献覆盖率和付费模型行为均未验证。
