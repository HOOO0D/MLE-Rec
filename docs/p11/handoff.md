# P11 外部科研检索、阅读、引用和离线回放

## 结论

仅实施 P11。基于工作树中已有的 P9、P10 和用户改动，起始 HEAD 为 `0ff5cbc736210a524d0a82359c3e5221eef33a7c`。**整体 CONDITIONAL，live=NOT_RUN**。本轮只获准离线开发，未访问外网、调用真实 LLM、读取真实凭证、下载资料、使用 GPU 或接触真实 Test。历史归档和冻结指纹保持原样。

| 验收项 | 判定 | 证据与边界 |
|---|---|---|
| 工程实现 | PASS | Europe PMC 按公开词检索、按 PMC ID 读取开放 JATS 正文。固定版本技术文档和源码按行检索。真实请求构造、响应检查、解析、去重和截断走生产代码 |
| 离线真实运行 | PASS | HTTP 层注入合成响应。原单 Agent 接口、P9 Candidate、CPU 训练、独立评价、门禁及归档实际运行两次。引用、文件清单、评分表达式和结果一致 |
| 授权与隔离 | PASS | off、旧 Study 及未授权组零请求。新授权组仅查冻结材料。严格回放不匹配即拒绝。篡改批次、快照、片段或引用会失败 |
| 异常与恢复 | PASS | 空结果、重复、许可缺失、429、超时、畸形响应、重定向、超限、压缩、来源变动、非法参数、诱导内容、请求预算、缓存错误与中断均有测试 |
| 真实网络 | CONDITIONAL | 已实现 HTTPS 传输，未实采。实际 DNS、TLS、第三方响应、许可字段、可用性与覆盖率待单独授权后核查 |
| 科研收益 | CONDITIONAL | 使用预先冻结的 Agent 回复、合成段落和极小合成数据。未验证真实 Agent 自主选文能力或独立对照收益。候选未晋升 |

## 主路径和边界

普通 Campaign 在 PROPOSAL 用当前假设或父假设加任务名构造记忆查询。默认 `Memory.retrieve` 还会以骨干、数据集和查询搜索 `ExternalKnowledge` 本地登记库。原 `References` 和 Study 跳过这条外部检索的逻辑保留。P10 启用时仍遵守它自己的记忆开关。P11 无需 BGE 或额外依赖。

`CampaignSpec.literature` 缺省时不增加动作或配置字段。显式版本为 `sources-v1`。模式如下。

| mode | 行为 |
|---|---|
| off | 关闭自动本地登记库及 P11 动作。不开启网络 |
| local | 沿用原本地登记库分支，遵守旧记忆路径的可见性规则 |
| snapshot | 在固定题名、允许保存的摘要及已存片段上按公共词重排，可提出新查询。仅可读留存的题录、摘要或匹配的原片段范围 |
| replay | 校验快照摘要、查询全字段与选择全字段的摘要、来源及内容。未命中终止本次操作，无 live 回退 |
| live | 普通 Campaign 需配置加每次运行时 `Harness.run("run", authorize_sources=True)` 授权。恢复同理。测试只注入 `source_transport` 并记录 fixture |

后三种要求 `ENHANCED_CONTEXT`。Harness 在组别过滤后、写提案视图前调用 `literature.consult`。同一 ResearchAgent 从任务和 Champion 指标提出一次可跳过的查询，由已返回的排序题录选择一次阅读。只把成功且装得下的片段放入 `external_evidence`。检索结果、文字和 ID 都不能直接写入本地实验或有效 Skill。提案通过 `context.proposal` 校验，引用要有 `EV:champion` 和 `external_claim`。提交及验证前比对最终上下文文件、回执、快照、可见 ID 和提案。反思的本地观测列表不接纳外部 ID。门禁和晋升规则未变。归档的 `source_link` 和 `source_result` 关联外部主张、假设摘要、干预、父版本、实验、候选提交与内部评价。程序验证证据出处和可见性，主张是否被原文支持仍需科研审阅。

## P13 可复用契约

复用 `literature.consult(manager, row, view)` 的授权、阶段检查、回执和交付，不要在其外再自动搜索。底层 `sources.SourceTool(config, get)` 负责查询和只读能力，生产调用的 get 由 `literature.run_step` 绑定预算。传输适配器接收 host、path、timeout，返回 HTTP 状态、小写响应头和原始字节。Agent 不接触该适配器。

- `source_query_enhanced` 可返回 `{"skip":true}` 或 `{"query":"bounded embedding","purpose":"Can bounding item vectors help low Search NDCG","source":"europepmc","limit":3}`。仅 1–8 个小写白名单公共词，目的限 200 字符，条数 1–5。目的、任务、分数和路径不发给检索服务。
- `source_read_enhanced` 可跳过，或返回 `{"source_id":"本次命中的 SRC-…","kind":"body","start":1,"count":1}`。题录 metadata、摘要 abstract 只允许 1,1。body 从可读段落 1 开始，documentation 和 code 按行，从 1 开始，最多 3 单位。
- `AVAILABLE` 返回来源、标准 ID、标题、署名、许可、资料及内容版本、获取时间、范围、截断标记、文本 SHA-256 和 `EV:external:…`。ID 绑定内容及定位，排除获取时间。只认本次实际交付的版本。不可用返回 `UNAVAILABLE` 和限制，不能引用。单片段上限 768 字符。快照上限 64 KiB，含请求摘要、去重题录和允许保留的一次阅读结果。摘要最多存 1000 字符。只存响应必要投影，不保存原始整篇正文或仓库。
- 只支持 Europe PMC 有 PMC ID 的结果。题录缺少署名或许可不在允许集合时仅保留题录。正文须再次核对文章 ID 和 JATS 中的 CC BY 3.0、4.0 或 CC0 链接。仅取正文普通段落，排除带独立权限或媒体的段落。XML 实体声明拒绝。技术源限 CPython v3.12.3 的 random.rst 和 PyTorch v2.2.2 的 activation.py，按行匹配全部查询词，重读核对文件哈希。只有操作者核准相应摘录权并设置 `tech_excerpt=True` 后才保留技术片段。默认只给定位和题录。再传播前需另核许可及署名。
- `campaign.invoke` 计入原有 Agent 调用和费用检查。每次检索或阅读先记 PENDING，HTTP 另预留一次请求及响应上限，结束按耗时和响应字节结算。收到回执复用，未知结果保守按上限计一次并阻止重发。失败不自动重试。限额覆盖 Campaign，默认 2 次、最多 8 次，相邻发起至少 1 秒，每步最多 10 秒并受剩余实验及 Campaign 预算限制。使用本轮持久化回执和固定快照，不建立跨组查询缓存。

## 配置、复现及回退

```python
from mle_rec import study_runner as study
from mle_rec.campaign import CampaignSpec

# path 指向独立来源快照 JSON。读取前核对清单、来源和许可。
frozen = dict(version="sources-v1", mode="snapshot", sources=["europepmc"],
              snapshot=study.read(path))
config = CampaignSpec("核查低排序指标", 1200, skill_mode="STATIC", literature=frozen)
# 新离线 Study 的示意。仅 G2 可查，不允许把 live 带进批次。
policy = dict(frozen, offline_kind="body", offline_query=dict(
    query="bounded embedding", purpose="Can bounding item vectors help low Search NDCG",
    source="europepmc", limit=3))
study.freeze(new_root, task, ["G1", "G2"], [17], literature_by_group={"G2": policy})
```

上例中 task 为测试里的增强上下文 mock 任务。offline_query 和 offline_kind 给 Mock 或 Study 的本地策略使用。P9 的 `offline_reply` 则冻结两个额外动作的回复。Study 冻结批次与每组 Campaign 分别校验摘要，分组独立目录，不共享查询账本。快照仅携带请求哈希，查询原文保留在本组回执。更换语料要开新批次。live 导出的 `source_snapshot.json` 核准后才可用于新批次。哈希可核对内容一致性，不能证明来源真实或替代许可审核。回退时新建 Campaign 省略 literature、Study 省略 literature_by_group。若连本地库一起关闭则设 `dict(version="sources-v1", mode="off")`。已有冻结任务须使用匹配的源码与配置。

### 本次离线实跑

在仓库根目录使用 PowerShell，Python 3.11.17、pytest 9.1.1、Torch 2.14.1+cu126，固定 CPU。每次使用新目录。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTHONIOENCODING='utf-8'
$env:OMP_NUM_THREADS='1'
$env:PYTHONPATH='src'
$env:MLE_REC_API_KEY=''
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" tests/test_memory.py tests/test_campaign.py tests/test_context.py
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" tests/test_p11.py tests/test_memory.py tests/test_campaign.py tests/test_context.py tests/test_p8.py tests/test_p9.py --tb=short
$dir="runs/p11-$(New-Guid)"
& $py -B -m acceptance.p11_sources $dir
```

| 实跑 | 退出码 | 通过 / 失败 / 跳过 |
|---|---|---|
| 改动前指定旧回归 | 0 | 26 / 0 / 0，120.16 秒 |
| 最终联合回归 | 0 | 71 / 0 / 0，281.63 秒，含 29 项 P11 测试 |
| 合成响应采集和严格回放 | 0 | 2 / 0 / 0，均完成一轮候选评价 |
| 核对清单、两份归档及脱敏证据 | 0 | 归档与数据库链接、裁决相同，源码及证据哈希一致 |

[本次脱敏摘要](evidence.json) 是 `runs/p11-3beba906-3783-48b9-bbcc-11b0811d8f9f/summary.json` 的逐字节副本，SHA-256 为 `3ef8851fdf6406a5fa3422043099665c6333192baafd5fcf5c782655dddbcbb5`。同目录 `sources.json` 源码清单摘要为 `a9c0a080ee7d8d4f3b291f56b16f502f4fcabab5ff0d1e51610409cbdfd71309`。实验目录分别为 `capture/p11tiny/p11tiny-0001`、`replay/p11replay/p11replay-0001`。前者保留 `source_snapshot.json`。两边都有 `research_context_2.json`、`record.json`、`verification.json`。重新运行会有新时间、路径、提交和快照摘要。

- 2 个用户、15 个物品、种子 42、一轮 CPU 训练。实测 Champion Search NDCG@10 为 0.400515，低于夹具预设的 0.5。离线 Agent 查询 bounded embedding，选择排名第一的合成资料并读取正文第 1 段，提出用 tanh 限制物品坐标、可能改善排序的假设。夹具的 PMC 编号、署名、许可标记与段落只供解析测试，无真实文献主张。
- 查询和阅读共 2 次替代传输、920 字节，回放 0 次、0 字节。两个流程各 4 次本地 Agent 动作。片段 SHA-256 均为 `cce1bc4e6f4514ca486b69ed6335a794c2b6cfb4e6eea9280ebe8070bb85915d`。独立工作区提交 ID 各自留存，按文件清单、评分表达式和证据摘要比较。
- 两边 G0–G2 通过，Candidate 的 Search NDCG@10 均为 0.400515，改进为零，G3 FAIL，G4 NOT_VERIFIABLE，均 REJECTED。此结果确认引用不能绕过独立验证。
- 附加检查用内存响应拦截 OpenAICompatible 的两个动作，核对结构、占位密钥不在正文且零连接，退出码 0。未使用真实服务。
- 开发中修复了子进程路径、跨工作区误比提交 ID、Windows 短操作计时及测试参数问题。以上表格列修复后的最终验收。未复用失败目录。

### 仅在另行授权后发起的最小公开查询

先取得外联和流量授权，核对 Europe PMC 使用条件和本机可信 CA、公开 IPv4 直连环境。使用上面的 PowerShell 环境。**本轮没有执行下列命令。**

```powershell
& $py -B -m acceptance.p11_sources "runs/p11-public-$(New-Guid)" --live --authorize-public-query
```

只对 `www.ebi.ac.uk` 的 Europe PMC REST search 发起 1 次固定公开查询 matrix factorization，加开放访问过滤，最多 1 条。只在结果已给出许可摘要时本地读取。无全文请求、技术源、API 密钥、LLM、付费服务调用或自动重试。应用层响应正文上限 2 MiB，超长检测最多多读 1 字节，另有 DNS、TLS、请求和响应头开销，运营商流量费另计。时限 10 秒。目录含预留与用量记录，成功解析另存快照。EMPTY 或不可读摘要不能证明可用全文，真实技术源和正文仍需分项授权补验。

Campaign 同样只准固定 HTTPS 路径，技术源为 `raw.githubusercontent.com`。拒绝非公开地址、重定向、错误 MIME、压缩和超长响应。按检查过的地址连接并核验主机证书，无代理、Cookie 或凭证传递。授权只针对检索。P9 的生成路径仍只接受 offline_reply，真实远程 Agent 另需原流程授权。

## 交付文件

新增 `src/mle_rec/source_http.py`、`sources.py`、`literature.py`，`acceptance/p11_sources.py`、`tests/test_p11.py`、`docs/p11/evidence.json` 和本交接。接入点为同包下 agent、context、campaign、harness、memory、ablation、study_runner。已有未提交差异保留，未提交、发布或推进 P13。
