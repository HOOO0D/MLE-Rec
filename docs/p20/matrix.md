# P20 · 17 项离线工程验收矩阵

本轮按 [P15 原表](../p15/matrix-v1.json) 17 项判据，在独立副本 runs/r20a 的 runs/m1 重新采集、记录并通过外存 PIN 的只读复算。**14 PASS、2 CONDITIONAL、1 BLOCKED（未选择的正则分支）；离线采样分支已满足二选一，完整工程冻结仍为 CONDITIONAL。** 见 [机器结果](matrix.json)、[运行记录与摘要](handoff.md) 和 [工程报告](engineering.md)。未改 P15 原表或 R2 门槛。

## 范围和读法

- 所有行共用重建目录的 `docs/p20/candidate.json` 和 `p7-v15`（标量夹具另列）。`matrix.json` 中 `candidate`、`matrix` 分别是候选清单和原表的文件 SHA-256；`tasks.<ID>.evidence` 给出复算结果。`pins` 是三份新链 `evidence.json` 的规范摘要，`receipts` 另绑定选定开发回执的文件摘要。候选按实际文件校验，不按 HEAD 推断。
- 下表路径相对本次独占 `<root>`：`L=legacy/chain`，`C=legacy/controls`，`K=legacy/skill`，`S=sample`，`Y=cycle`，`P=link`。`I=L/batch/arms/Integration_17/Integration_17`；`A(x)=x/arms/Active_17/Active_17`。`DB` 指相应目录的 `harness.sqlite3`。所有证据均来自本轮；测试链接指本候选需复跑的断言，不作本次已跑证明。
- 限单 Agent、离线合成 CPU、脚本回复和本地工具，Harness 决定 G0–G4、Champion 与记账。Search、Confirm 均为开发数据。以 Campaign 为独立样本，训练种子 42/43/44 不是三个独立研究。计量秒按既有账本字段（含 CPU 占用）读取，`api_usd=0` 仅指可核对的脚本部分；未定价总成本为 `null`。同一轨迹在多行复用，不能逐行相加。

## 原表逐项复算

| ID · 判定范围 | 版本和实际调用路径 | 输入 → 必须核对的观察 | 允许读取或操作 | 费用和恢复点 | 本轮证据 | 剩余限制 |
|---|---|---|---|---|---|---|
| `base` · PASS | V15 `freeze/run` → Harness → `p7_integrity.baseline` | 两批相同合成开发输入和原 Harness → 5 个 Study 单元的初始张量、设置、逐种子 Search/Confirm 与原始入口一致 | 公开合成三分区、基线权重及回执 | 基线训练计入各账本；`baseline-only` 到 READY 再恢复 | `L/batch/baseline.json`、`C/batch/baseline.json`、`C/original/reference/DB`、`C/verified.json` | 不是公开 P7 基线；S 用不同训练前缀，单独比对 |
| `init` · PASS | V15 `Integration` → 离线提交 → G0–G4 → Champion | 第 2 轮父模型与脚本 `INIT_STD=0.03` → 实际配置变化、评分继承、三种子双分区过门、下轮继承 | 父版本、冻结回复及数值白名单 | L 第 2 轮调用和配对训练；从已读动作恢复 | `I/DB` 的 `experiments`、`campaign`，`L/report/development.json` | 指令来自脚本，不证明自主提出 |
| `score` · PASS | `bpr-score-v1` → 受信评分树 → CPU 训练与独立评价 | 第 1 轮点积父模型 → 非点积树、种子 42 训练和评价见证相等、G3 自然拒绝 | 仅合法树与本轮见证，不能改训练协议 | 已实际训练，拒绝仍入账；下一轮父模型不变 | `I/DB` 的 `score_spec`、`score_witnesses`、`verification` | 不是新模型族，不把拒绝当晋升 |
| `observe` · PASS | `p7-observe-v1` → `actions.observe` → `observations.observe` → 提交视图 → 引用 | S 父实验的训练统计、Search 分群 → 重算摘要等于实际交付，提交和假设引用真实 ID；P 联调再验可见性 | 同域、已完成、当轮可见父记录；无 Confirm 新明细 | 工具和准备计入账本；复用已提交的视图与动作 | `A(S/on)/DB`、各实验 `research_context_actions.json`、`P/adaptive/views.json`；[手算与权限](../../tests/test_p16.py) | 不能用 L 的空菜单替代；只验证交付和引用 |
| `regularize` · **BLOCKED，未选** | `bpr-score-v1` → `scoring.change_for` | L 数值白名单下尝试 `L2_REG` → 精确拒绝 `forbidden BPR change` | 只读父配置、调用本地解析器 | 无新增训练或外部调用；无提交可恢复 | `I/DB`、[探针](../../acceptance/p15_audit.py) `regularize`、[解析器](../../src/mle_rec/scoring.py) | 没有正则损失和梯度见证；与 sample 二选一，不删除此行 |
| `sample` · PASS，选中 | `p7-sampler-v1` → `sampling.change_for` → worker → 原点积独立 Search | 频次不均的训练前缀，同父指数 0 → 1、−1；起始张量和均匀参照相同，样本流与终态确实改变；独立重算 Search、核对普通入口 | 采样器只见训练前缀；验证和训练请求无未来分区 | S 开关组分别记账；首轮训练完成、评价前恢复，作业和提交唯一 | `S/criteria.json`、`S/on/interruption.json`、`A(S/on)/DB`、`S/ordinary/ordinary/DB`、`S/evidence.json`；[概率测试](../../tests/test_p17.py) | G3 拒绝无候选 Confirm，不填零；无非零指数晋升证明 |
| `literature` · PASS，合成 | `p20-chain-v1` + `sampler-evidence-v1` → `search/read` → 方法核验 → 提交或弃权 | P 同策略换支持与不支持的正文 → 正例从片段追至指数 1 的训练、G3 拒绝和反思；反例及关闭组均不训练候选；次轮引用历史后弃权 | 仅固定本地合成片段；文本无执行权限 | 工具、提交、反思按各组账本；以持久动作和结算为界，不重发 | `P/{positive,unsupported}.json`、`P/{manual,fixed,adaptive,unsupported,off}/views.json`、`P/evidence.json#cases`；[更换指数和拒绝](../../tests/test_p18.py) | 只有受限正文规则；不等于实采、通用理解或科研收益 |
| `history` · PASS | V15 `Memory.archive` → `actions.memory` → submit | 首轮已拒绝 → 下轮检索返回该失败，交付 ID 在提交视图中；单列 `cited` | 同组、早于本轮的可见记录 | 归档与检索计入 L；中断前动作前缀不可重做 | `I/../knowledge.sqlite3`、`I/DB` 的 `retrievals`、`actions` | 已归档、看见、引用、采纳是不同事件 |
| `skill` · PASS，拒绝机制 | P12 `mock-v1` → `learned` → `study.validate` → Memory | 空库标量 4 轮，独立 103/104 两臂各 3 轮 → 从 DB 重算指标，拒绝、废弃、后续空快照 | 只准同任务候选、独立留种 A/B 及跟随任务 | 主臂及验证臂独立调用数、秒数；按 study ID 和生命周期核对 | `K/summary.json`、`K/knowledge.sqlite3`、`K/studies/<id>/report.json`、两臂及 `K/p12follow/DB` | Mock 夹具不能替代 Y 或签发技能 |
| `bootstrap` · PASS，离线机制；资格 **CONDITIONAL** | `bootstrap-v1` → 第 3 轮归纳 → `paired_cycle` → 第 4 轮 `skills` | Y 从空库起步，在同一采样空间用 1042/1043 独立 A/B，查裁决与下一轮实际可见；P 和 Y 作用域、起点一致 | 仅冻结同域历史，验证前禁止激活；拒绝或无结论时不得交付 | Y 主组与 A/B 各有预算；结果发布后才过归纳边界 | `Y/evidence.json#matched`、`Y/{c,r}/arms/Active_17/study_result.json`、`P/evidence.json`；[快照隔离夹具](../../tests/test_p19_snapshot.py) | 自然拒绝只验防误用。成功导入另列夹具，不是实际合格快照或正式 Validated/Evolve 资格 |
| `reservation` · PASS | `bootstrap-v1` → `validate_boundary` → `paired_cycle.verify` | Y 连续 c 与中断 r → 预约、A 完成、B 在途、裁决、激活处理五个前缀及终态核账一致 | 仅原预约、独立两臂和已发布结果；未决不得激活 | 比较次数、实际秒数和各自剩余；不重开已完成作业 | `Y/r/interruptions/{reserved,a_done,b_running,decided,activated}.json`、`Y/evidence.json#r`；[未知与超支](../../tests/test_p19_paired.py) | `activated` 是边界名，并非一定产生 ACTIVE；未模拟真实网关扣费 |
| `resume` · PASS | V15 `run --resume`，另接 P17 训练、P19 验证与 P20 自适应策略恢复 | L 第 2 轮 read 后中断 → 已完成历史、3 个动作与账单前缀不变，最终三轮各提交一次；P 在读取、提交、训练后分别核对前缀 | 只恢复原根、原版本与原账本 | L 8 → 16 次本地调用；S 训练前缀、Y 五点、P 三点另核 | `L/interrupt.json`、`I/DB`、`S/on/interruption.json`、`Y/r/interruptions/`、`P/adaptive/stops.json` | 不是任意 epoch 断点，也不重试未知远端结果 |
| `off` · PASS | V15 `Agent_17`、S 关闭采样、P 关闭联调扩展 | 相同组内已知起点 → C 固定菜单无历史、技能、资料、主动工具；S 无采样器；P 核对关闭路径 | 只查本组菜单、注入、请求及调用 | C 仅计划与反思两次；S/P 各自账本，切换须新根 | `C/batch/arms/Agent_17/Agent_17/DB`、`S/off`、`P/evidence.json` | S 仍可用 P16，不能与 C 的全关闭混同 |
| `seal` · PASS，合成 | V15 `seal` → `p7_final.py` 合成演练 → 开发侧复核 | C 命令日志 → 未封、封后续跑、旧入口、报告导入、错封印、错标签、原/复制保管区重复均按原因拒绝 | 矩阵只读开发侧摘要，绝不进入保管区 | 命令退出码与一次预约核对；封后不续跑、不重测 | `C/commands.json`、`C/verified.json`、`C/batch/{sealed.json,final.reserved}` | 不验证真实 Test 或同账号整体回滚防护；无结果回流 |
| `report` · PASS，开发 | V15 `sealed` → `v15_report` → 独立核算 | L/C 五单元逐轮重算 Champion、门禁、用量及配对单位；S/Y/P 分别复核方法、轨迹和开发记录 | 仅实验库、账本、开发封印与报告 | 已知调用、训练、秒数分列；未知总费用不补零；核验不重生成报告 | `L/report/development.json`、`C/report/development.json`、`S/{on,off}-report`、`Y/{c,r}-report`、`P/evidence.json` | 单 Campaign 种子不估计收益；不将不同合成输入合并统计 |
| `sources-live` · **CONDITIONAL / NOT_RUN** | `sources-v1` → `open_snapshot` 检查来源类型 | L 冻结语料为 fixture；P 仅本地材料 → 无获批真实采集或受信实采回执 | 只查合成来源元数据，未授权外联 | 没有实采；真实费用未知，不能恢复或代发请求 | `L/batch/batch.json#corpus`、`P/evidence.json` | 另批来源、查询、许可、片段范围、字节和时间，核对实采回执再回放 |
| `model-live` · **CONDITIONAL / NOT_RUN** | V15 `provider` → `OfflineReplies` → 调用账本 | 本轮脚本及本地替换策略 → 无真实模型多轮回执 | 仅本地提供方标识、开发元数据与账本；无外发 | 真实用量和费用未知；没有可重放的远端请求 | `L/batch/batch.json#provider`、`I/DB` 的 `llm_calls`、`P/evidence.json` | 另批版本、外发、请求、Token、费用、重试、墙钟、隔离与网关硬限额 |

## 重建副本内复核

先由候选验证入口校验全新副本。以下命令只说明四个独占目录的接口；由集成操作者在同一重建根串行执行，每步非零即停。`$root` 是本轮新短根，`$py` 是已核准的 CPU Python；不要复用旧目录或在原工作树补证。

```powershell
$env:PYTHONPATH='src'; $env:CUDA_VISIBLE_DEVICES='-1'; $env:HF_HUB_OFFLINE='1'
$env:OMP_NUM_THREADS='1'; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
& $py -B -m acceptance.p15_collect "$root/legacy" --all
if ($LASTEXITCODE) { throw 'legacy' }
& $py -B -m acceptance.p17_sampler "$root/sample"
if ($LASTEXITCODE) { throw 'sample' }
& $py -B -m acceptance.p19_cycle "$root/cycle"
if ($LASTEXITCODE) { throw 'cycle' }
& $py -B -m acceptance.p20_chain "$root/link" --public (Resolve-Path "$root/cycle/public").Path
if ($LASTEXITCODE) { throw 'link' }
& $py -B -m acceptance.p20_matrix $root --record
if ($LASTEXITCODE) { throw 'record' }
# 将上一步打印的 pin 独立留存；复核时由操作者提供该原值 $pin。
& $py -B -m acceptance.p20_matrix $root --verify $pin
if ($LASTEXITCODE) { throw 'verify' }
```

[复算工具](../../acceptance/p20_matrix.py) 只调用 P15 的 12 个保留探针和三个新链 `verify`，不调用锁定旧 R2 的 `audit_batch`。S 独立重算 Search，不训练。P 必须与 Y 主臂的 `scope_of` 和首轮基线摘要匹配；S 另核同一基线，不把不同输入路径当同一作用域。人工意图、固定脚本、可替换决策提供方只在 P 的相同条件下核可比性，不排名。归纳验证是 Y 的独立批次，不声称是 P 内的同一次提交。

`--record` 仅在所有核验成功后排他新建 `<root>/matrix.json`；PIN 为该文件 SHA-256，亦等于 `digest(read(...))`。`--verify` 先核外存 PIN，再完整复算并比对，不从矩阵读取历史判定，不改写证据。首次采集和候选副本须受控；摘要不能证明签发者身份，也不能防止同时替换整个现场和外存 PIN。[专项测试](../../tests/test_p20_matrix.py) 覆盖缺项、漂移、错误 PIN、重签伪结论与只读重验。旧版本仍在各自副本按原入口回退，不用本工具重签。

**冻结边界：** 即使本矩阵完整复核，工程上限仍为 **CONDITIONAL**。缺失或漂移使相应复核阻塞，不降级为脚本成功；真实端到端为 **NOT_RUN**，实际技能资格未证明，Agent 科研收益未评估。完整工程冻结还需要独立重建、全量回归、隔离、开关、预算与后续授权下的真实实证。
