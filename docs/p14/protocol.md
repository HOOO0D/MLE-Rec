# P14 候选协议与快速开始

## 入口和隔离

历史 G0–G6 仍由 [ablation.json](../../configs/studies/ablation.json) 与 P6.5 分派控制。历史 RC1 只从已有独立副本运行，方法见 [P9 交接](../p9/handoff.md)。进入 P14 需显式指定 `freeze --protocol p7-v15` 和恰好一种模型来源。省略版本走旧入口。不要把新源码拷进旧 RC，不要用旧根恢复新版。

下面的离线命令从仓库根执行，要求与 [本轮候选清单](candidate-r2.json) 一致的 Python、Git、包和平台。每次选择新目录。独立副本只包含候选文件、特定测试与公共锚点，依赖解释器和本地资源，不含原仓库 Git 历史、真实数据、模型权重或凭据。保留此前的 [候选清单](candidate.json) 和 [原验证记录](evidence.json)，旧版只能在对应副本内校验。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTHONIOENCODING='utf-8'
$env:OMP_NUM_THREADS='1'
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:PYTHONPATH='src'
$env:MLE_REC_API_KEY=''
$id=(New-Guid).ToString('N').Substring(0,8)
$rc="runs/rc-$id"
& $py -B acceptance/p14_rc.py
& $py -B acceptance/p14_rc.py --rebuild $rc
& $py -B "$rc/acceptance/p14_rc.py"
Push-Location $rc
& $py -B -m pytest -q -p no:cacheprovider --basetemp="../t-$(New-Guid)" tests/test_p14.py
Pop-Location
& $py -B "$rc/acceptance/p14_study.py" --root "runs/pairs-$id"
& $py -B "$rc/acceptance/p14_study.py" --root "runs/chain-$id" --chain --bge
```

每条命令应退出 0，失败须停下核对。不具备清单中三个 BGE 文件时，显式去掉 `--bge` 可运行另一组 Integration，使用 legacy 检索。该运行不能作为真实向量验收。独立候选的测试范围是 P14。P10 独立检索基准和完整回归在原工作树运行。

若要逐命令复现，以下示例使用刚才生成的合成任务和**另一个新批次**。公开任务内绑定生成时的绝对路径。不能跨源码根搬移已有批次。冻结时只传公开承诺，不传 vault。中断后只用同一批次与单元执行 `run CELL --resume`，禁止重开同名单元。

```powershell
$fixture="runs/pairs-$id"
$b="runs/manual-$id"
& $py -B "$rc/study_runner.py" --help
& $py -B "$rc/study_runner.py" --root $b freeze "$fixture/public/task.json" --protocol p7-v15 --scripted --commitment "$fixture/public/commitment.json" --groups Agent Memory Generated --seeds 17 --rounds 1
& $py -B "$rc/study_runner.py" --root $b run Agent_17 --baseline-only
& $py -B "$rc/study_runner.py" --root $b run Agent_17 --resume
& $py -B "$rc/study_runner.py" --root $b run Memory_17
& $py -B "$rc/study_runner.py" --root $b run Generated_17
$seal=& $py -B "$rc/study_runner.py" --root $b seal
& $py -B "$rc/study_runner.py" --root $b report --output "runs/dev-$id"
```

独立保管者另存 seal 返回的 SHA-256，不能从待评目录重新计算一个值代替。只允许隔离合成样例执行下行。演示中独立子进程共用本地 OS 用户，提供数据流和入口隔离，未证明抵御同权限文件系统篡改。真实隔离需另设保管账号、只读封存副本、独占结果目录和独立承诺保管，当前入口拒绝非合成任务。

```powershell
& $py -B "$rc/p7_final.py" --root $b --vault "$fixture/synthetic-private" --seal $seal
```

入口复算名单、批次、状态、历史和晋升链。复核首种子、配对种子及独立 Confirm，封印也绑定开发摘要、账本和技能验证记录。仅用受信 BPRMF、可验证的数值设置、受限评分树与 `weights_only` 权重，禁止执行参评者提交的源码。验证用户前缀和承诺后在封存根独占写入仅含回执摘要的 `final.reserved`，随后在保管区独占创建 `outcome-<batch>`。中断留下预约也不能重跑，更换 vault 副本无效。输出包含数据承诺、协议、封印、赢家、逐种子权重摘要和指标，只写在保管区。开发报告拒绝 `--outcomes`，不向模型提供终测指标。

## 配对与可见信息

预注册表在 [v15.json](../../configs/studies/v15.json)。每对由 [分派器](../../src/mle_rec/v15.py) 校验仅一个策略字段不同。默认固定数值空间、Agent、legacy 记忆、无外部、无技能、无演化、固定流程。全组同一公开任务、起点、训练和评分协议、诊断权限、预算上限、门禁、单父单候选、反思归档与停止规则。每个单元独立模型目录、SQLite、调用账本、缓存和记忆。没有跨单元授权。仅 Random 用 LocalPolicy，`--scripted` 的 Agent 为明确的离线回复夹具，`--live` 为 OpenAICompatible，模型价格和端点指纹不匹配即拒绝。

| 预注册配对 | 唯一变化和可见信息 |
|---|---|
| Random / Agent | 关闭历史。同一父模型和数值菜单，DIM 从 16、32、64、96 选，INIT_STD 从 .01、.03、.05、.1 选。排除当前值，在所有单字段合法编辑上按 Campaign 种子和轮号等概率抽一个，或由 Agent 选择 |
| Agent / Memory | 启用本单元已完成证据、最近结果与回顾。关闭仍有当前父模型、任务、预算和本轮验证反馈 |
| Memory / Generated | 固定菜单切到 P9 数值与有界评分树。算子、深度、节点、张量和运算上限由 scoring.contract 固定。没有开放空间随机组 |
| Memory / Dense / Hybrid | 三个两两对照，仅改 legacy、BGE 余弦或融合排序。文档权限、投影、上限和轮前截断不变。索引跟随本单元可见证据更新 |
| Memory / Sources | 增加 P11 固定语料的查询、选择、片段与引用，使用 `--corpus`。快照与来源类型均冻结，禁止动态 live 回退。模型 live 与资料 live 是两个不同开关 |
| Memory / Static / Validated | 三个两两对照，仅换无建议、人工建议、经独立验证的 Agent 建议。冻结内容，只注入建议投影。内容比较不含生成成本 |
| Validated / Evolve | 同一已验证起点。Evolve 允许第 3 轮提出归纳，后续轮前限一次独立 A/B，训练种子 1042、1043，每臂 3 轮、9 次调用、3600 秒，合格后下一轮生效。另列归纳和验证成本，失败或无结论不激活 |
| Memory / Active | 同一证据权限。固定自动上下文与主动按需取证对照。动作至多 6 步、4 次工具，工具观察、引用、提交逐步入账 |

Integration 与 IntegrationBGE 是三轮联调组，不参与效应估计。前者使用 legacy，后者用 hybrid。两者启用 P9、固定语料、主动工具和按请求归纳，初始无已验证建议。第 3 轮结束，不能充当 Evolve 的独立验证证据。

Validated 与 Evolve 的 `--snapshot` 要求受信保管者提供仅含 `skill` 与 `report` 的 JSON，并从独立记录传入 `--skill-sha256`。来自 P12 的 ACTIVE、AGENT、LEARNED_V1 内容须同范围、同协议、独立留种、无其他建议且重新满足 A/B 规则。对照 P12 的存档时使用验证前的 0.25 置信度，注入使用激活后未经降权的 0.75。演化时在两臂保留相同的初始建议，排除同 ID 的待换版内容。摘要证明内容一致，不能独自证明签发人身份。缺少合格记录，两组不可运行。单元测试的合成报告只检验接口，未导入正式批次。演化时版本、事件、验证结果与逐轮暴露分别见技能库、实验行、study_result.json 和注入记录。

## 预注册统计

- 训练种子固定为 42、43、44，模型起点的每个张量字节摘要及每个种子的 Search、Confirm 三指标必须相等。真实 P7 另需对齐原清单及 baseline_results.csv，指标容差小于 1e-12。保留 P7 历史源码与结果指纹，当前 Harness 用独立候选清单验真。
- 评价为未见全目录 Top 10，平分按物品编号升序。Recall 分母是全部正例，NDCG 理想截断到 10，用户等权，覆盖至少 95%。Search 和 Confirm 使用不同前缀。首种子筛选、多种子复验和独立 Confirm 由原 G0–G4 控制，最小增益 .001、至少 2 个训练种子获胜。
- 每个组每个 Campaign 种子贡献一个终点。主指标为最后获准 Champion 的 Search NDCG@10 减去初始值。失败保留此前 Champion，未晋升为 0，无可用基线计缺失。Confirm 单列，终测不进入开发分析。差值为后组减前组，按共同 Campaign 种子配对。报告样本量、缺失、均值、中位数和标准差，完整配对至少 10 个才给 5000 次重抽样的 95% 区间，种子 917。
- 逐轮曲线使用累计消耗含基线，未首次晋升记 null。合法率为产生提交版本且通过 G0 的轮数除以决策轮数，有效训练率为至少有一个评价 trial 的轮数除以决策轮数。另列 G0–G4、失败类别及重复次数、弃权、重复率、检索毫秒、训练占用、Token、技能和工具开销。CPU 计时是工作进程墙钟，未定价总费用为 null。脚本调用的计费 Token 为零。研究结果不能由夹具或一次配对推断。
