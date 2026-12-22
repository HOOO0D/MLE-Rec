# P9 受控 BPR-MF 候选生成交接

## 结论与证据边界

| 验收项 | 结果 | 证据 |
|---|---|---|
| 历史基线可恢复 | PASS | 独立 RC 的清单相同，294 个文件逐项通过 SHA-256。P7/P8 清单、评分器、原模型和训练入口均保持原字节 |
| 工程表达能力 | PASS | 固定种子现场组合两棵不同的树，同一模型权重上分数互异，两表梯度有限且非零。DIM=37 经生产解析，INIT_STD=0.073 经合成任务真实训练，均在 Study 菜单外 |
| 表达式可执行及真实开发运行 | PASS | MovieLens 100K 新基线、离线提案、CPU 训练、独立全量评价、G0–G4、晋升、Memory 归档与恢复，见 [生成摘要](generated.json) |
| 关闭回归 | PASS | [固定摘要](fixed.json) 中只改 INIT_STD，未产生表达式和打分见证。新建两条基线的 Search 和 Confirm 各三项指标、三个种子分别与 P7 表误差小于 1e-12 |
| 异常拒绝与恢复 | PASS | 未知算子、越权、错维、错类型、NaN、超限、空改、重复、二次提交、父摘要、权重绑定及评价入口篡改均有负例。模拟训练回执落盘后中断，恢复未改权重时间戳。固定模式 G4 拒绝未污染 Champion |
| 真实 LLM 自主提出 | CONDITIONAL | 本期只接离线结构化回复。无真实服务授权，未验证自主提案质量。当前生成任务的 Harness 初始化只允许 offline_reply。更换环境变量不会开启联网 |
| 科研收益 | CONDITIONAL | 只有开发轨迹。两种模式提交的干预不同，未做独立策略对照。Confirm 参与裁决，未使用真实 Test。无法推断方法普遍有效、Agent 收益或泛化提升 |

P9 规定的本地工程验收无 BLOCKED 项。未启动其他阶段。

## 调用链与授权

旧 BPRMF 的 DIM 为 1 到 256 的整数，INIT_STD 属于 (0,1]。普通 L0 编辑模块字面量。Study 的 NUMERIC 另限维度 16、32、64、96 及四个初始化值，prepare_view 和 ResearchAgent 分别提供与检查 legal_changes。L1 注册变体和 L2 单函数补丁仅适用于模块化 SASRec。L2 仍要求非 root Linux 隔离自检，Windows 拒绝。P8 的固定离线分组入口钉住 P7 源码和旧 Harness，不能用变化后的工作树重放旧签名。

新入口 [p9_campaign.py](../../acceptance/p9_campaign.py) 仅接受公开开发文件。使用 P7 check_task、P8 check_contract、清单中的开发配置、协议、源码哈希和基线表核验，单独冻结变更后的 Harness 与驱动。未调用需要终测区承诺的旧批次入口。study_runner.sources 提供原有源码范围，补充本期数据契约、驱动和 P7 文件，保存 freeze.json 与 frozen-code。各根目录、任务名、Campaign ID、环境指纹、基线和 SQLite 互相隔离。

1. Harness.initialize 使用 CampaignSpec 的 OFFLINE 与 STATIC。Harness 选唯一 Champion，绑定父实验、内部 Git 提交、表达式及摘要。ResearchContext 提供当前参数、输入、原语、限制、可见证据和预算。campaign.invoke 在调用前持久化预留，按轮次读 OfflineReplies，经 ResearchAgent.propose_structured → context.proposal → scoring.change_for。生成模式不要求命中 legal_changes。旧有限 Study 拒绝混入生成任务。
2. 提案原文保留在 structured_proposal，规范修改保留在 change。Workspace 从父源码只改 score.json 或一个数值，保存 manifest、code_diff 和版本库快照。G0 独立重建差异并校验父子关系、原提案、固定输入、预算。已提交后禁止换提案。规范重复按同一父提交拒绝，空改在解析阶段拒绝。探针另拒绝与父模型同权重下 margin 近似不变的公式，不能判定任意代数等价。
3. 现有预算管理器逐作业预留和结算，supervisor 产生一次回执。worker 在可信 build_model 之后以 scoring.bind 绑定已有 BPRMF.score，forward 正负样本和 score_candidates 全量排名走同一实现。G1/G2 检查形状、边际一致性、梯度、损失和更新。训练仍用 backbone/train.py，额外拒绝非有限梯度。权重信封绑定 manifest、commit、score_sha256、protocol、seed。新进程按快照重新构造，先核对文件 SHA-256、信封及严格 state_dict，再由原 benchmark_p7/evaluate.py 排序评分。回执还绑定 output.json。
4. G3 看首种子，G4 看追加种子、整体和独立 Confirm。Harness 裁决后在 SQLite 事务中写 Memory，后轮从 Champion 快照继承结构，每个种子按原协议重新初始化训练。恢复复用持久操作结果和作业回执。未实现 epoch 中途续训。

## 供 P13 使用的提交契约

以 [p9_reply.json](../../configs/benchmarks/p9_reply.json) 为完整离线样例。提交对象是其中的 `plan_enhanced`，不是整个回放文件。一次提出一个假设。保持 context.PROPOSAL 的精确字段集合，status 为 PROPOSED。hypothesis 包含 observation、evidence_ids、suspected_mechanism、target_component、proposed_intervention、uncertainty（风险）、alternative_explanations、predicted_outcomes、falsification_conditions 和 assumptions。证据 ID 必须在视图中可见。experiment_plan 使用原主次指标，novelty_check 只能引用已知实验。也可仅返回 status 为 NO_OP 或 INSUFFICIENT_EVIDENCE 和非空 reason。禁止自带父版本、评分、权限或执行指令。

- change 恰含 file、variable、value，variable 必须匹配 target_component。可提交 `score.json / score / {"version":"bpr-score-v1","tree":...}`，或 `bpr_mf.py / DIM|INIT_STD / 数值`。单次只有一种修改。结构化提案按项目 dump 最多 8192 字节，含反思的离线回复最多 16384 字节。多轮可将每轮一份回复按顺序传给 Harness.initialize 的 replies 参数。
- u、i 为 CPU float32，成对输入 [B,D]，目录输入 [B,1,D] 与 [B,N,D]。两者必须参与。向量支持 tanh、square、add、sub、mul 和 scale，标量绝对值在 (0,4] 且不能为 1。仅根节点可用 sum 或 mean 归约最后一维。输出 [B] 或 [B,N]。前缀数组，最大深度 7、21 个节点，含常数。add/mul 的两子树按紧凑 JSON 字节排序，标量转 float，键排序，无 NaN。score_sha256 对规范 JSON 求 SHA-256，文件字节哈希另计换行。
- 每批按 U=配对数 × D × (节点数+4) 预检，训练上界计 8U 操作单位和 48U 字节，排名按最多 64 名用户计 U 和 8U。硬限 1.6 亿操作单位和 768 MiB 表达式张量估算，执行时复检。数值范围还受该限制约束。这是张量规模上界，未限制整个进程 RSS。可信解释器仅调用固定 PyTorch 原语，无 Agent Python、导入、I/O、eval 或 exec。
- 消费方可从记录取 parent_commit、parent_score_sha256、proposal_sha256、score_spec、score_sha256、manifest、git_commit、verification、trials、confirmation 和 score_witnesses。拒绝或弃权可没有权重。loss、负采样、正则和训练策略仍为可信入口权限。未来如需开放，应为各自输入、返回类型和资源另行版本化，分别验证参考损失、禁采集合、梯度及训练步数，继续一次只改一个因素。真实模型接入还需授权、正式预算和可恢复的 Provider 装配，当前无可直接启动的真实调用命令。

## 实跑与复现

仓库 HEAD 为 `0ff5cbc736210a524d0a82359c3e5221eef33a7c`。本机 Python 3.11.17、PyTorch 2.14.1+cu126、pytest 9.1.1。以下命令从仓库根目录执行。每次使用独立目录。原先 harness.py、memory.py 的未提交修改及 docs/codex 保留。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'
$env:PYTHONIOENCODING='utf-8'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:OMP_NUM_THREADS='1'
$env:MLE_REC_API_KEY=''
Get-FileHash docs/p8/release_candidate.json,runs/p8-v1-rc1/docs/p8/release_candidate.json
& $py -B runs/p8-v1-rc1/acceptance/p8_rc.py
$gen = "runs/p9-$(New-Guid)"
& $py -B -m acceptance.p9_campaign data/p7-public/task.yaml $gen --mode bpr-score-v1
& $py -B -m acceptance.p9_campaign data/p7-public/task.yaml $gen --mode bpr-score-v1 --resume
& $py -B -m acceptance.p9_campaign data/p7-public/task.yaml "runs/p9-$(New-Guid)" --mode fixed
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" tests/test_pipeline_closure.py tests/test_benchmark_p7.py tests/test_verification.py tests/test_p8.py tests/test_p9.py
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" tests/test_campaign.py tests/test_context.py tests/test_evolution.py::test_no_unisolated_fallback
```

回退时用新根目录和 fixed（默认），对应原 NUMERIC_ONLY。旧 P7/P8 应在独立 runs/p8-v1-rc1 里使用旧入口。两份 RC 清单 SHA-256 同为 `55e15ebda301356d75c7975d2639c509e47abc7854a2438c3290380bf7a1698a`。原树已漂移，不在原树重签。本机还只读核验了原 ZIP，清单字节相同，294 项全部匹配，退出码 0。若副本丢失，按以下命令只提取清单允许的文件到新目录，再复核。

```powershell
$rc = @'
import hashlib, json, zipfile
from pathlib import Path
from uuid import uuid4
root = Path("runs") / ("rc-check-" + uuid4().hex)
root.mkdir(exist_ok=False)
index = "docs/p8/release_candidate.json"
with zipfile.ZipFile("runs/MLE-Rec-v1.0-research-pipeline-rc1.zip") as z:
    raw = z.read(index)
    assert hashlib.sha256(raw).hexdigest() == "55e15ebda301356d75c7975d2639c509e47abc7854a2438c3290380bf7a1698a"
    for name, sha in json.loads(raw)["files"].items():
        data = z.read(name)
        assert hashlib.sha256(data).hexdigest() == sha
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(data)
    (root / index).write_bytes(raw)
print(root)
'@ | & $py -B -
if ($LASTEXITCODE) { throw 'RC extraction failed' }
& $py -B "$rc/acceptance/p8_rc.py"
```

补充核查了历史 Git blob。HEAD 中清单原始 SHA-256 为 `ab3640d02585e397a19ff57a1077b226e55e4da1e9b8d9151fbb8f31bce8de47`，与本机清单只差行尾，解析出的对象相同。按清单对比 HEAD 的 294 个原始 blob，有 38 个不匹配。仅 from_base 许可的 src/mle_rec/cli.py 可用 base_commit 取回并通过，仍有 37 个差异。勿据此重签、转换历史文件或声称 Git 单独即可原字节恢复。以上独立 RC 和 ZIP 是已验证的恢复来源。

| 检查 | 退出码 | 结果 |
|---|---:|---|
| 独立 RC | 0 | 294/294 |
| 修改前上面主回归去掉 test_p9.py | 0 | 34 通过，0 失败，0 跳过 |
| 开发中单跑 tests/test_p9.py | 0 | 12 通过，0 失败，0 跳过 |
| 修改后主回归 | 0 | 46 通过，0 失败，0 跳过。之后追加的 tests/test_p9.py::test_numeric_child_preserves_expression_snapshot 同参数新目录单跑退出 0，1 通过，0 失败，0 跳过 |
| Campaign、Context、Windows L2 拒绝回归 | 0 | 22 通过，0 失败，0 跳过。合计最终覆盖 69 项 |
| 新生成、新 fixed、生成恢复 | 均 0 | 两条轨迹均 COMPLETED。恢复前后 6 份权重和 20 份作业回执的路径与摘要相同，调用及秒数未增加 |
| git diff --check | 0 | Git 提示未来 LF 转 CRLF，未改行尾配置 |

## 一条真实候选的审计路径

生成根为 `runs/p9-f350895e-e266-4580-9e78-c28cbe678367`。freeze.json 的 SHA-256 为 `bfa12cae6430fc4e5c9ca6d1f9979146e12bffd28da469392cdbb83f30930718`。子目录 p9-bpr-score-v1 下可查 harness.sqlite3、versions.git、champion_manifest.json、budget_ledger.json、p9-bpr-score-v1-0001/record.json、verification.json、research_context_0.json 和分作业回执。上层 knowledge.sqlite3 归档同名 episode。此前开发自检 `runs/p9-57b0ac4c-ebb0-41f9-b526-fae98218bf62` 与最终冻结分开，结果相同，未择优。

父快照 `8b8e61833adb1cf9740b9f8b7da89788debaa9f4` → 候选 `dd35b7e88bdea766484f02aefb79389927678d5a`。仅 score.json 改为 sum(u × tanh(i))，规范摘要 `cc44ba3ca2c41112b193f18108028649eaa0ae368001144d5d639319cd15f737`。12 epoch，83,648 参数。每个种子训练末尾与独立 Search、Confirm 的前 4 用户 × 前 16 个物品分数摘要完全相同，见 score_witnesses。该核对仅抽样，实际评价仍为完整目录。

| NDCG@10 | 42 | 43 | 44 | 均值 |
|---|---:|---:|---:|---:|
| 候选 Search | 0.066128 | 0.064908 | 0.066830 | 0.065956 |
| 候选 Confirm | 0.062973 | 0.066630 | 0.058352 | 0.062652 |

基线均值依次为 0.064758 和 0.060974。Search 的 43 号种子下降约 0.000944，整体提升 0.001198，追加种子平均提升约 0.001102。Confirm 三个种子均胜，平均提升 0.001677。按原阈值 0.001、至少两胜自然晋升为 Champion 1。基线与候选分别计 53.469、59.378 秒，合计 112.847 秒，其中候选训练 30.954 秒。账本 gpu_seconds 在 CPU 下表示作业占用时间。两次 LOCAL 操作，无远程 API、Token、费用及 GPU 使用。

fixed 根为 `runs/p9-6d2f6b27-a54d-42aa-9556-09355a58e381`。INIT_STD=0.05 的 Search 均值 0.065149，追加种子改善不足，G4 拒绝，Champion 0 未变。总占用 114.276 秒。两份小型证据均由以上命令生成的 summary.json 原样复制为 generated.json、fixed.json，SHA-256 分别为 `e7a9125f2a2727734d1932cdf30c64ff038efff839cf24c6e95d3bdf01853dd8`、`03bb7ebaf97c708df8ad93402a1e1f19b43e4142d0108e2afc44a4a14a22d642`。内部提交号、耗时和权重容器哈希随新任务变化。

新增文件为 acceptance/p9_campaign.py、backbone/score.json、configs/benchmarks/p9_reply.json、src/mle_rec/scoring.py、tests/test_p9.py 与本目录的 handoff.md、generated.json、fixed.json。未提交、打标签或发布。
