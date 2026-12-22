# P14 · V1.5 候选交接

只处理 P14。基于 HEAD `0ff5cbc736210a524d0a82359c3e5221eef33a7c` 的未提交工作树，保留既有 Harness、Memory、前序实现和原候选。实际源码身份由 [R2 清单](candidate-r2.json) 确定。没有提交、打标签或发布。

## 判定

| 维度 | 状态 | 依据与边界 |
|---|---|---|
| 工程冻结 | **CONDITIONAL** | [重建](protocol.md)、[开发与合成终测](evidence-r2.json)、[中断恢复](recovery.md) 通过。可保留 CPU 脚本开发、真实本地 BGE、固定合成资料及隔离合成终测的离线候选。没有真实资料实采、真实 LLM 生成和主动研究、合格 Agent 技能及演化实跑证据，不建议完整 V1.5 冻结 |
| 真实自主科研运行 | **CONDITIONAL / NOT_RUN** | [待授权计划](live_plan.md) 限定模型、30 次调用、60000 Token、3 美元和 1800 秒，要求网关硬限额、无重试、独立审计和禁用终测。未读取凭证、联网、下载、付费或使用 GPU |
| 科研收益 | **CONDITIONAL / NOT_RUN** | [三对单种子冒烟](evidence-r2.json) 的差值均为 0，区间为空。联调组无配对，不作效应估计。未运行完整矩阵，没有 Agent 胜出、等效或泛化结论。真实 Test 未探测、未访问，未作为冻结前提 |

## 入口与逐项验收

| 条款 | 结果 | 核查依据 |
|---|---|---|
| A1 入口与旧协议 | PASS | 初检 [根入口](../../study_runner.py) 已从 [ablation](../../src/mle_rec/ablation.py) 导入 TRANSFER，`--help` 正常，无需重复修复。旧组 G0–G6 仍走 [原分派](../../src/mle_rec/study_runner.py) 和 [旧配置](../../configs/studies/ablation.json)。[命令记录](evidence-r2.json) 覆盖 freeze、run、resume、seal、report |
| A2 正式主路径 | PASS（离线） | `--protocol p7-v15` → [freeze_batch / resolve / execute](../../src/mle_rec/v15.py) → CampaignSpec → Harness → ResearchAgent、Memory 和独立训练评价 → G0–G4 与 Champion。只有 Random 使用 LocalPolicy，其他组显式选脚本或真实提供方。旧 [heldout](../../src/mle_rec/heldout.py) 拒绝新协议。[分派和缺资源拒绝](../../tests/test_p14.py) |
| A3 冻结与恢复 | PASS | [清单工具](../../acceptance/p14_rc.py) 绑定实际文件、解释器、依赖、Git、BGE 版本与三项资源指纹。批次锁定任务、输入、公开承诺、提示与模型配置、算子和动作、预算、种子、技能与语料。逐单元检查基线、父提交、结构、权重与配对种子。修改冻结评分文件、名单、权重或报告均拒绝，见 [负例](../../tests/test_p14.py) |
| B1 配对与可见信息 | PASS（设计与分派） | [13 组和 12 对](../../configs/studies/v15.json)，[协议](protocol.md) 列出唯一改变量、抽样与权限。单元独立根、缓存、归档和账本。固定输入以外只允许本组的历史、索引、Champion 和按边界批准的技能演化。资料仅可用冻结快照。真实分派只做无调用检查 |
| B2 技能 | CONDITIONAL | [P12](../p12/handoff.md) 未提供真实合格快照。Validated、Evolve 不可用，空集拒绝。修复 P12 验证前后置信度差异，复核留种、内容、暴露、同起点和独立证据。仅在 P14 的 [独立验证](../../src/mle_rec/study.py) 中保留其他初始建议。[合成接口测试](../../tests/test_p14.py) 不算技能资格 |
| B3 统计与费用 | PASS（报告） | [开发报告](../../src/mle_rec/v15_report.py) 按 Campaign 汇总，通过 [统计模块](../../src/mle_rec/statistical_analysis.py) 计算配对差和缺失。基线缺失排除并计数，无晋升沿用原 Champion。完整配对至少 10 个才计算区间。逐轮含 Search、Confirm、首晋升成本、合法率、有效训练率、失败、重复、弃权、各门禁、Token、检索、动作、技能验证及训练。脚本计费 Token 为 0，总费用未知为 null |
| C 独立终测 | PASS（合成） | [独立入口](../../p7_final.py) 复核外存回执、封存状态、名单、首种子 G3、配对 G4、[父链、结构与权重](../../src/mle_rec/p7_integrity.py)。[手算测试](../../tests/test_p14.py) 覆盖多正例、全量未见项、同分、分母、词表、前缀与覆盖。结果只在合成 vault，开发根仅留摘要预约，封后不能续跑或更换 vault 重测。未证明能抵御同一 OS 账号复制或回滚全部现场，真实隔离另需独立保管身份与防回滚存储 |
| D1 旧回归、短跑、恢复 | PASS | 见下表、[命令级驱动](../../acceptance/p14_study.py)、[恢复注入](recovery.md) 及 [脱敏证据](evidence-r2.json) |
| D2 与 D3 交付和判定 | PASS | [重建与快速开始](protocol.md)、[补验条件](live_plan.md) 和本页。完整冻结及研究结论仍受首表限制 |

## 版本和实跑

本机 PowerShell，Python 3.11.17、torch 2.14.1+cu126（仅 CPU）、numpy 2.4.6、filelock 3.32.3、PyYAML 6.0.3、pytest 9.1.1、Git 2.56.1.windows.2。环境变量和新目录命令见 [快速开始](protocol.md)。所有 pytest 使用独占临时目录。

| 实跑入口 | 退出码 | 结果 |
|---|---:|---|
| 改动前 `tests/test_scientific.py tests/test_p14.py` | 0 | 18 通过，0 失败，0 跳过 |
| 初次扩展 `tests/test_p14.py` | 1 | 13 通过，1 失败。测试夹具误用空编码器目录，改用分派默认值。复测其余 13 项通过，1 项另测 |
| 独立目录 `runs/rc1430d2` 的 `tests/test_p14.py` | 0 | 14 通过，0 失败，0 跳过，74.88 秒 |
| 全量离线回归 | 0 | 287 通过，0 失败，0 跳过，843.27 秒 |
| `runs/p8-v1-rc1/acceptance/p8_rc.py` | 0 | 旧 RC1 294 文件核验。两份原清单 SHA-256 均为 `55e15ebda301356d75c7975d2639c509e47abc7854a2438c3290380bf7a1698a`，原 ZIP 提取方法见 [P9](../p9/handoff.md) |
| 原 P14 候选与 R2 分别重建复核 | 0 | 变更前独立保留在 `runs/p14prev30d2`，原 [清单](candidate.json) 82 项通过。R2 `runs/rc1430d2` 82 项通过，清单文件 SHA-256 为 `d980e5f097964a4d2ae0e519d194f6f6ccd8e34bf2d106467b9cff5652617012`，规范化内容摘要为 `71395c20d35de70fd1cf6bb2102351bc986e294e93fe69b8f7cc406155c15c6c` |
| 独立副本 `acceptance/p14_study.py --root runs/a1430d2` | 0 | 18 次命令，10 次成功，8 次预期拒绝，3 对比较及原 Harness 基线复核通过 |
| 同脚本 `--root runs/b1430d2 --chain --bge` | 0 | 15 次命令，7 次成功，8 次预期拒绝，3 轮联调 |
| [观察落盘后中断](recovery.md) | 0 | `runs/i4d652cb5` 第二轮读取后中断，8 次调用恢复至 10 次，原记录未重复，两次提交，封存成功 |
| P7 公开 CPU 基线 `runs/d1430d2` | 0 | 仅 baseline，0 候选、0 模型调用。历史 18 项最大绝对误差为 0 |

每批 8 次拒绝为未封存终测、封后续跑、旧入口终测、开发报告传入结果、错回执、错标签、原 vault 重测、复制 vault 重测。参数拒绝退出 2，其他拒绝退出 1。两次成功的合成评价均只核对输出绑定，未汇出分数。

## 复现与数据核对

先使用 [协议](protocol.md) 中的环境设置和独立重建命令。清单只允许校验及重建，已有文件不可覆盖。R2 首次生成用 `& $py -B acceptance/p14_rc.py --create`，复验不再执行创建。

```powershell
& $py -B runs/p8-v1-rc1/acceptance/p8_rc.py
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_scientific.py tests/test_p14.py
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short --durations=5
```

全量临时目录为 `runs/t-e9002ce0-b32f-41fa-a861-50c8a91fbfc5`，独立测试目录为 `runs/t-6be9fd5f-06f5-4bbf-a509-2d5ad7d77e47`。均不可复用。改动前的专项回归在当前源码会额外收集两个新增测试。P9–P13 分别收集 [13](../../tests/test_p9.py)、[10](../../tests/test_p10.py)、[29](../../tests/test_p11.py)、[26](../../tests/test_p12.py)、[24](../../tests/test_p13.py) 项，覆盖生成和父绑定、真实 BGE、资料权限及中断、技能生命周期、动作预算和重复提交。

### 公开基线

在工作树执行，公开任务中的入口路径绑定该源码根。只将历史清单**公开承诺**复制到新目录，未从任何终测区取值。以下命令只运行原模型的基线训练和开发评价。

```powershell
$ref="runs/d"+(New-Guid).ToString("N").Substring(0,8)
New-Item -ItemType Directory -Path $ref -ErrorAction Stop
$manifest=Get-Content -Raw -Encoding utf8 docs/p7/benchmark_manifest.json | ConvertFrom-Json
$manifest.primary.final.commitment | ConvertTo-Json | Set-Content -Encoding ascii "$ref/commitment.json"
& $py -B study_runner.py --root "$ref/batch" freeze data/p7-public/task.yaml --protocol p7-v15 --scripted --commitment "$ref/commitment.json" --groups Agent --seeds 17 --rounds 1
if ($LASTEXITCODE) { throw 'public freeze' }
& $py -B study_runner.py --root "$ref/batch" run Agent_17 --baseline-only
```

[原始 P7 表](../p7/baseline_results.csv) 的 primary/ml100k 对照，943 用户、1670 物品、Search 940 用户、Confirm 942 用户，12 epoch。训练种子 42、43、44 各按 Hit、Recall、NDCG@10 分开比较，由 [check_baseline](../../acceptance/p8_campaign.py) 拒绝误差达到 1e-12 的结果。实测 NDCG@10 均值分别为 0.06475800444、0.06097425600。批次保持 READY，不继续提案。

### 合成配对和联调

- 8 用户、32 物品，每个分区每用户两个正例，1 epoch，3 个训练种子，Campaign 种子 17。额外原 Harness 基线与新批次逐种子的张量字节摘要、数值设置、Search 与 Confirm 完全相同。两批基线摘要同为 `874f3262d53f5d14da2fbb3f06ea9b6456013b2b421ad152d7bea56bb70224ed`。
- 4 个单轮 Campaign。Random、Generated 在 G3 未通过，Agent、Memory 在 G4 未通过。共 20 次训练含各自基线，4 次决策均有合法候选与有效训练，0 次晋升，首次晋升成本均为空。三对共用对照单元，每对仅 n=1。
- IntegrationBGE 三轮均经 memory、search、read、submit，使用本机真实 BGE 混合检索、P11 固定合成片段、P9 受限评分树和脚本反思。共 16 次本地调用和 8 次训练。第 2 轮首次晋升，累计 10 次调用、7 次训练，Search 从 0.149869 到 0.167301，Confirm 从 0.174501 到 0.206862。第 3 轮 P12 返回空方法，留下弃权事件。没有合格的技能候选。
- [脱敏证据](evidence-r2.json) 取自上述命令的 `commands.json`、`verified.json`、`report/development.json`、公开基线和 `recovery.json`。复核候选、报告文件、封印、命令退出码与成本，再按 Campaign 摘录。没有收录终测结果、私有路径、原始权重或凭据。

## 回退、文件和未验证能力

- 回退时另建根并省略新协议选项，或按 [P9 交接](../p9/handoff.md) 使用独立 RC1。此前的 P14 快照仅在 `runs/p14prev30d2` 内复核。不能混用旧批次、代码或清单，不为消除漂移重签。
- 可依赖的接口为 [配置和分派](../../src/mle_rec/v15.py)、`study_runner.py` 的 freeze/run/seal/report、`p7_final.py` 的合成专用回执消费和开发 JSON。开发报告中终测字段固定为空，真实终测未实现授权路径。
- 未跑真实模型、真实资料实采与动态 live、真实技能对照及演化、完整矩阵、跨机器重建、GPU 或真实终测。真实技能补验另需独立签发的 P12 ACTIVE 证据，固定 `--snapshot` 与 `--skill-sha256`，选 `--groups Validated Evolve` 且超过 3 轮，另行审批验证成本。最低限度的真实模型补验见 [方案](live_plan.md)。不得拿合成夹具代替。
- P14 相对 HEAD 的新增文件为 `acceptance/p14_rc.py`、`acceptance/p14_study.py`、`configs/studies/v15.json`、`p7_final.py`、`src/mle_rec/p7_integrity.py`、`src/mle_rec/v15.py`、`src/mle_rec/v15_report.py`、`tests/test_p14.py` 和 `docs/p14/` 下的清单、证据、协议、补验计划、恢复步骤及本交接。已有的根入口与 src 下 Study、Harness、Campaign、检索和报告兼容改动均保留。本次在既有 P14 基础上新增 `candidate-r2.json`、`evidence-r2.json`、`recovery.md` 和 `handoff.md`。原候选与原证据不覆盖。

本轮相对原 P14 清单改变的文件仅为 `acceptance/p14_rc.py`、`acceptance/p14_study.py`、`p7_final.py`、`src/mle_rec/study.py`、`src/mle_rec/v15.py` 和 `tests/test_p14.py`。另更新 [协议](protocol.md)。工作树中其余前序变更未清理或暂存。
