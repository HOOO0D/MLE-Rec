# P20 C｜最小真实开发验收单（待批，禁止照单启动）

**实采、外发、真实模型均 NOT_RUN；没有真实费用授权。** P15 的 sources-live、model-live 仍无本候选实证。旧配置不能发出首次主动决策；新版本显式紧凑窗口已通过本地模拟传输和预算测试，但非真实运行授权，不据此建议完整冻结。下述 M 是单独送审的上界。

## 先检查能否启动

- [P14 旧单](../p14/live_plan.md) 的 IntegrationBGE 三轮不是 P16–P18 的 Active 采样链，也不含独立验证。当前 [v15 分派](../../src/mle_rec/v15.py#L363) 对真实 Campaign 使用 [live_limits](../../configs/studies/v15.json#L27)：每个 Campaign 60000 合计 Token、3 美元估算上限。公开任务限 30 次、未改 [context_bytes 默认值 32768](../../src/mle_rec/schemas.py#L89)，P8 非路径任务摘要已核对，见[公开检查](public-baseline.md)。
- [Campaign 预留](../../src/mle_rec/campaign.py#L207) 以输入 `32768+8192=40960`、输出 `2048` 计一个保守槽 `T=43008`。这是**按字节加余量的预算算法**，不是分词实测。若每百万输入、输出 Token 的美元单价为 `Pi, Po`，每槽 `C=(40960×Pi+2048×Po)/10^6`。价格未核实，C 未知，不能当零。
- [actions.budget/menu](../../src/mle_rec/actions.py#L119) 的槽数取剩余调用、`floor(余量Token/T)`、正价时 `floor(余款/C)` 的最小值；用量或费用不明则为 0。L0 留一槽收尾，故 `60000//43008=1`，`decisions≤0`；[advance](../../src/mle_rec/actions.py#L431) 在调用前结束，可能只得到 SKIPPED，不能算真实弃权或工具闭环。最低两槽 86016 才有终止决策，三槽 129024 才显示观察工具。每次按已用量重算；非主动路径按单槽预留，60000 也不保证跨轮（已用超过 16992 即不能再预留一槽）。
- 新增显式 `--request-window compact-v1`，仅限 --live、Active_17、两轮、P18 方法链、≤1200 秒，拒绝 env 文件、脚本模式及其他组。旧路径保持不变。完整 JSON 去掉排版空白，绝不删字段；传输前硬验 UTF-8 请求体 ≤12000 B，另计 1024 封装余量和 2048 输出，每槽 15072，60000 可预留三槽，扣除收尾能显示观察工具。每次用实际账单重算，余量不足则提前停止，不保证跑满或自动调高限额。超长在本地阻止；缺用量、超预留或模型不匹配暂停，未对账不续发。离线 [窗口测试](../../tests/test_p20_chain_window.py) 用模拟响应和假价格，非真实分词或费用证明；网关仍须提供硬限制。原始 T、C 仅用于未开启窗口的旧路径和下方另案 G/E。

## 分开审批，先资料后模型

**S：来源。** 优先交付有独立采集回执和事前信任锚的 Europe PMC 实采快照，本批资料联网 0。核对采集方、原查询与范围、时间、PMCID、题名、署名、版本、许可、正文位置及内容版本、片段和快照 SHA-256、请求/响应计量及原始回执；`origin=live` 或自算哈希本身不证明实采。若没有，按 [P18 约束](../p18/handoff.md#L37) 另批一次独立 P11 采集，不授予模型权限：

- 仅 `www.ebi.ac.uk:443` HTTPS GET，`/europepmc/webservices/rest/` 下 `search` 一次（`(negative sampling) AND OPEN_ACCESS:Y`、json、core、pageSize=1），返回且许可合格的同一 PMCID 的 `fullTextXML` 至多一次。仅外发这些公共参数、固定 HTTP 元数据，不传任务、实验、指标或个人信息。免费为前提、费用硬限 0、模型 0；含失败共 ≤2 请求、每次 ≤10 秒/2 MiB，总 ≤20 秒/4 MiB，0 重试、拒绝跳转。独立根、预留后只读访问，超限、429、响应异常、来源或许可不明即停，不换词扩搜。[HTTP 实现](../../src/mle_rec/source_http.py#L192) 取 XML 后选段，不是仅下载一段；不归档整篇。不是 `acceptance.p11_sources --live` 题录探针。
- 只准保留许可所及的题录与必要摘要、计量、署名、标识、版本、许可和一段正文（start=1、count=1，≤768 字符）；全文 XML 的许可链接须为 CC BY 3.0/4.0 或 CC0 1.0，另核再外发许可。[Study](../../src/mle_rec/sources.py#L140) 仅固定快照或严格回放，不动态联网；回放未命中即止。`--corpus-sha256` 取核准 `snapshot.sha256`，另存文件哈希，文件 ≤70000 B。需 [approve/interpret/validate](../../src/mle_rec/method_evidence.py#L16) 验证真实来源、单一完整未截断 body，原句须整句匹配训练频次加一的幂规则，指数仅 −1、0.5 或 1。不得补写或翻译凑匹配。只有题录、摘要或不支持该规则时，不批正向方法运行；另记资料可用性和未验证项。`offline_note`、P11 合成片段和 P18 positive 均不是实采证据。

**M：仅申请一个两轮 Active_17。** 最少两轮才能核对归档与下一轮可见性。P7 公开 ml100k、CPU、原始基线、训练种子 42/43/44，Campaign/远端种子 17，单 Agent，P16 诊断 + P18 冻结资料 + P17 采样；每轮同一父模型最多一个提交，G0–G4、独立 Search/Confirm 和 Champion 仍由 Harness 决定。原样记录自然拒绝、证据不足、重复与弃权。单片段可能只支持一次新干预，不承诺第二轮仍可提交。此组 `legacy` 检索、`STATIC`、无起始技能，不使用 BGE、评分树、归纳、独立 A/B 或 bootstrap。非本单步骤一律 0。

注意：[P20 decision-policy](../../study_runner.py#L58) 同样仅收 scripted，不能与 live 混用。M 可以查常规归档和历史动作，但不满足 [research_trace.enabled](../../src/mle_rec/research_trace.py#L112)，不能把这一轮次衔接当作已验证 P19 版本化研究轨迹。

| 待审批项 | 仅 M 的拟议硬边界（全部同时满足） |
|---|---|
| 请求 | 仅指定受控 HTTPS 网关的 JSON 对话 POST，拟锁定 P14 提名的 `gpt-4.1-mini-2025-04-14`，未查可用性或定价；须核实精确版本、端点指纹、JSON、seed、温度 0.5、usage 和实际型号回执，禁别名漂移、降级、跳转。无检查/探活、补发、SDK/网关/无效回复重试或额外修复 |
| 次数 | [每轮 steps=6、tools=4](../../src/mle_rec/v15.py#L342)，但第四个观察后只剩 submit/abstain，故最多 `min(6,4+1)=5` 次 `research_action_enhanced`（含提交，不另加 plan），有提交再至多 1 次 `reflect_enhanced`。[弃权直接归档](../../src/mle_rec/actions.py#L362)，不花反思调用但要预留。两轮上界 **10+2=12 次**，含失败和中断预约。诊断、检索、快照内 search/read 每次选择占一动作；工具执行本身不另发模型或资料请求 |
| Token、钱 | M 每次输入 ≤13024 Token（含封装，网关必须独立核计）、输出 ≤2048。12 个满槽为 180864，但全程合计 **≤60000 Token、≤1 美元**，两者及每次上限同时生效，哪个先到就停止。每百万输入、输出价格 Pi、Po 需先核准；单次保守上界为 (13024×Pi+2048×Po)/10^6 美元。网关和本地预留均需满足，不因本次编码会话额度而获得任何真实服务权限。 |
| 时间、训练 | 请求超时 ≤45 秒且不超剩余墙钟；最多 540 秒请求时间。CPU 基线及至多 2 个候选，各最多 3 种子，最多 9 次训练和相应独立评价。任务原上限 120 秒/作业、600 计量秒/实验、3600 计量秒/Campaign；本单另限全部本地阶段合计 600 秒（含准备、工具、验证、训练和评价），余 60 秒控制开销，**从开始起总墙钟 1200 秒**，到点强制失效。须外部监督执行较小限额，时间不足照实停，不保证完成 |

### 外发和运行环境（逐项批准，不能凭配置推定）

1. [Agent](../../src/mle_rec/agent.py#L229) 会发送系统指令和**整个当次结构化视图**，不是只发摘要哈希。按 [initial](../../src/mle_rec/actions.py#L92)、[context](../../src/mle_rec/context.py#L137) 和 [反思](../../src/mle_rec/harness.py#L554) 逐键审样：只拟批准模型与采样参数、任务/数据集/骨干名称和类型、目标/指标/门槛/种子、预算余额、固定组件名/数值与摘要、训练契约与合法编辑、步骤和工具菜单、公开父模型与实验/证据 ID、同域历史摘要、已授权训练及 Search 聚合/分群与逐种子指标、门禁状态/失败检查、假设与修改、决策和反思所需事实、获准题录及单段原文与引用。工具返回仍不可信。摘要、许可字段或其他文本若可被工具投影且未获批，应在发送前拒绝；不能假定客户端已有字段防火墙。
2. 禁发原始 TSV、逐用户记录/ID、前缀、标签、Confirm 明细与分数、任何终测内容或位置、跨组/私有记忆、整份快照、权重/向量、源码正文、绝对路径、环境、密钥、认证头日志、私有推理。仅受控父进程临时注入凭据用于核准网关认证，不入上下文、子进程、包或落盘日志；不读 `.env`。另核数据/资料/模型许可、保留期、不训练与日志脱敏。归纳的[历史事实、方法版本和父建议](../../src/mle_rec/learned.py#L30)、A/B 两臂视图和技能正文均须另外审批。
3. [适配器](../../src/mle_rec/adapters.py#L113) 过滤环境并以 `-I -B` 启动 supervisor/worker，但仍保留 HOME/USERPROFILE、PATH 等；[L2 隔离自检](../../src/mle_rec/harness.py#L765) 不等于本组 L0 的账号/网络隔离。须以独立低权限身份、干净主目录、受控临时盘和只读挂载实证：训练只见分配源码/配置与 train，评价只见对应开发分区和必要权重，均不能访问父凭据、其他根、私有目录、网络或真实终测区；外发仅经批准的控制端。验身份、ACL、出站阻断和防回滚账本，终测资源不挂载，不靠探测真实路径验收。[本机 BGE 三文件匹配](public-baseline.md) 不等于其他身份有权限或许可。未检查凭据环境、账号、真实来源库存或网关。

## 不在 M 内：夹具实数和真实扩展要分账

- [P16](../p16/evidence.json)、[P17](../p17/evidence.json) 的 on 各 2 轮 9 次本地调用。`runs/e18a42/evidence.json` positive 是 diagnose/search/read/submit 加反思共 5 次，不是所有真实轮固定 5 次。[P14 脚本](../p14/handoff.md#L78) 的 16 是 `3×(3 工具+提交+反思)+1 次空方法归纳`，不是上限。
- [P19 bootstrap-v1](../../src/mle_rec/v15.py#L127) **只接受合成 CPU、scripted、Active_17、4 轮、诊断与采样**，排斥 live、资料、编码器和预装快照。`runs/x19a1/{c,r}/arms/Active_17/` 各自主账 `Active_17/budget_ledger.json` 为 `3+4+5+3=15`（11 动作、3 反思、1 归纳；末轮弃权；[脚本预算检查](../../src/mle_rec/cycle_policy.py#L47) 还留一个收尾槽，因此至少 16，实际配置 24）。`study_result.json` 留种 1042/1043，[每臂](../../src/mle_rec/cycle_policy.py#L54) 3 轮 ×（skills、diagnose、submit、反思）=12，A+B **24** 次、7200 计量秒及 7200 墙钟秒上限；连续根实耗 99.7377 计量秒、117.5808 墙钟秒，恢复根 99.4209、119.1851。每根主+验证 **39 次本地调用**，并非付费次数；外部请求/计费 Token/美元均 0。裁决 REJECTED → DEPRECATED，非真实合格技能。不能把此组改成 `--live`，也不能把它的 24 次当真实 A/B 限额。
- **另案 G：Integration 或 IntegrationBGE** 是生成评分空间、冻结资料、主动动作，后者需真实本地 hybrid 编码器。三轮最多 `3×6+1=19` 次（保守合计 817152 Token）；[第 3 轮反思](../../src/mle_rec/harness.py#L568) 有 trials 且请求 `request_skill`、[此前至少两条有效证据](../../src/mle_rec/learned.py#L136) 且上下文合格才可能再发 `learn_skill_enhanced`，允许空方法。三轮终态没有第 4 轮消费，不能算已验证。若申请四轮，主账上界 `4×6+1=25` 次；只要第 3 轮后仍 READY 且有候选，[execute](../../src/mle_rec/v15.py#L428) 就可能自动进入独立验证，**须在启动前同时获批**。
- **另案 E：Evolve** 是固定数值、非主动，须 `--live`、超过 3 轮和有独立签发/哈希的非空合格初始快照。四轮常规 `4×(plan_enhanced+reflect_enhanced)+1=9` 次；非主动第 3 轮归纳仍需够证据，不靠主动 request_skill。计入 [每轮最多一次 L0 修复](../../src/mle_rec/harness.py#L680) 则至多 13 次；这不是 API 重试。没有真实快照不启动，也不以 E 替代 G 或 P19。
- **G/E 独立验证**：[旧真实边界](../../src/mle_rec/study_runner.py#L188) 仅挑一个 CANDIDATE，1042/1043 与主训练留种分离。两臂各独立基线、3 轮、`STATIC`，[study.validate](../../src/mle_rec/study.py#L122) 并未给子臂装 P13 动作、P18 资料或归纳；正常每臂 6 次 plan/反思，**每臂分配 3×3=9 次**，最多 18 次，单臂 3600 墙钟秒、3600 设备计量秒、最多 8 次训练（含基线）。现有每臂另有 60000 Token/3 美元本地估算限额，不是全局共享；主墙钟等待期间仍流逝。按满槽预留，G 四轮含双臂 `25+18=43` 次、1849344 Token、`43C`；E 四轮含双臂 `13+18=31` 次、1333248 Token、`31C`。与任务配置计数总容量 `30+9+9=48`、现有本地三账名义合计 180000 Token/9 美元区别开；这些都**不是授权**。另案须重算各账与全局墙钟、硬限、实际暴露及同作用域，不能用父账余额自动支付。普通分支发现已有 `study_reservation.json` 会直接返回，缺结果不等于恢复成功；不得套用 [P19 中断证据](../p19/recovery.md)，未对账先挂起，不激活、不再预约。

## 复核与人工止损

以下是只读复算（仓库根 PowerShell，历史 JSON 与槽位算术，退出 0），不初始化 Provider、TaskSpec、Harness 或旧批次。最终候选如有更改，必须重核上述代码和配置。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'; $env:CUDA_VISIBLE_DEVICES='-1'; $env:HF_HUB_OFFLINE='1'; $env:OMP_NUM_THREADS='1'
@'
from pathlib import Path as P
from collections import Counter
from mle_rec.schemas import TaskSpec
import json
J=lambda f:json.loads(P(f).read_bytes())
print(J('docs/p16/evidence.json')['on']['calls'],J('docs/p17/evidence.json')['on']['calls'],J('runs/e18a42/evidence.json')['positive']['calls'])
for z in 'cr':
    root=P('runs/x19a1')/z/'arms/Active_17'
    main=J(root/'Active_17/budget_ledger.json'); o=J(root/'study_result.json')['outcome']
    print(z,main['limits']['max_api_calls'],Counter((c['iteration'],c['operation']) for c in main['entries']),o['decision'],o['usage'],o['total_budgets'])
    assert main['totals']['calls']==15 and [o['arms'][k]['total_calls'] for k in 'AB']==[12,12]
cap=J('configs/studies/v15.json')['live_limits']['max_api_tokens_if_supported']; T=TaskSpec.context_bytes+8192+2048
print('slots,close,observe',cap//T,2*T,3*T)
for n in (12,19,25,31,43): print(n,n*(T-2048),n*2048,n*T)
'@ | & $py -B -
if ($LASTEXITCODE) {throw 'preflight'}
```

**仅为将来审批核对的命令形状，未获授权不可执行。** 只有新候选独立复验通过、S 及外发许可落实、用户明确核准 M 全部字段与额度、受控环境和独占网关硬限生效后，才由指定操作者逐步执行。先只基线，再人工确认，禁止自动串行放行。

```powershell
# & $py -B study_runner.py --root $fresh freeze $publicTask --protocol p7-v15 --live --request-window compact-v1 --commitment $publicCommitment --groups Active --seeds 17 --rounds 2 --wall 1200 --diagnostics p7-observe-v1 --training-method p7-sampler-v1 --method-evidence sampler-evidence-v1 --corpus $approvedCorpus --corpus-sha256 $approvedPin
# & $py -B study_runner.py --root $fresh run Active_17 --live --baseline-only
# & $py -B study_runner.py --root $fresh run Active_17 --live --resume
# & $py -B study_runner.py --root $fresh seal
# & $py -B study_runner.py --root $fresh report --output $freshReport
```

指定人员全程监控，网关按每请求及项目累计预扣，独立时钟自动失效。每次发前复核权限与余额，回执后逐笔对齐模型实际版本、请求 ID、usage、账单、失败和本地预约。出现未批字段、版本/来源/签名漂移、隔离失效、认证失败、未知回执、缺价/缺用量、预算不足或触顶，即关网关授权、暂停控制器、保留脱敏现场并人工核账；禁止自动 resume、补款、重试、换根刷结果。仅已确认无重复副作用且原授权有效的安全点可人工恢复。留存实际可见证据与引用、动作选择、提交或弃权、训练/独立评价、归档与恢复前缀、封印及开发报告。未触发项仍 NOT_RUN；无晋升不是失败，不能从本单推断科研收益。