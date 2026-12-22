# P16 科研观察、诊断与实验比较交接

**工程验收 PASS，范围为离线合成 CPU 的 P7 固定数值任务。** 普通 Campaign 和正式 Study 都通过主动动作读到可引用的训练与分群证据。真实远程服务未运行。提案由离线脚本预先指定，不能据此判断 Agent 的科研收益。

[指标字典与手算](metrics.md) · [开关对照记录](evidence.json) · [P15 矩阵增量](matrix-delta.md)

## 路径与边界

1. P15 R2 的观察菜单可见，但 12 个动作输入没有实际诊断，旧单正例采集器按候选首项分组。新版 `p7-observe-v1` 通过根目录 study_runner.py 的 freeze 进入 v15.freeze_batch / resolve，复用原 P7 任务校验，在冻结批次、派生任务和 CampaignSpec 中显式记录开关。选择 Active 组，保留原政策、预算和 G0–G4。未改历史清单、训练器、评价器、修改权限、门槛或裁决代码。
2. Harness.initialize 校验普通与 Study 任务。基线 verify 前，observations.profile 通过 literature.run_step 预留、落盘和结算。DatasetProfiler 从训练前缀确定分组。adapters 的现有分派只给 Torch train、evaluate 附加诊断，worker 对版本化分组走 P7Search。backbone/train.py 的既有观察点提供损失、步数和梯度。benchmark_p7/evaluate.py 的 measure 仍负责指标。Confirm 继续独立运行。
3. Harness.run_job 将训练和 Search 产物合入原有 SQLite 实验记录，按种子绑定并核对权重及输入。没有另建诊断数据库。ExperimentComparator 负责种子对齐，feedback.trajectory 保留原有内部轨迹。context 标注 P7 口径，actions.initial 不预填诊断，主动模式反思不注入逐种子原始诊断。
4. actions.menu / validate / observe 通过 P13 有界入口请求。observations.observe 只接受 EV:champion 或本轮 memory 已返回的同域本 Campaign 历史。核对完成状态、时间顺序、权限、协议与产物。历史只与自己的可见直接父模型或直接父基线比较。隐藏、未来、外组和非法参数被拒。仅投影 Search、训练、门禁状态和失败检查名。无 Confirm 新明细、无任意读路径、无新候选试训。
5. actions.advance 保存请求、预算、结果摘要、显示及引用 ID。动作输入由 OfflineReplies.complete 边界实际捕获并和步骤哈希、提交视图逐一核对。离线回复中的占位符只在成功收到诊断后解析为当次真实证据 ID。正式提交仍由 check_proposal 与 Harness 校验。随后进入原归档、下一轮 memory、Study seal / report，封存时再验诊断产物。

## 开关、复现与回退

从仓库根使用 PowerShell，每个命令检查退出码。合成任务由 P14 fixture 在新目录创建，开发流程只消费公开输入和 commitment。保持离线，不加载密钥文件。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:OMP_NUM_THREADS='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONPATH='src'
$env:MLE_REC_API_KEY=''
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$root="runs/o16-$(New-Guid)"
& $py -B -m acceptance.p16_observe $root
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_diagnostics.py tests/test_dynamics.py tests/test_context.py tests/test_p13.py tests/test_p14.py tests/test_p15.py tests/test_p16.py
```

验收脚本依次跑开启组、关闭组和独立普通 Campaign。以下命令复用刚生成的公开夹具，在另一个新根独立运行 Study。省略 `--diagnostics p7-observe-v1` 即关闭，仍保留原 Active 的 memory 与 submit。

```powershell
$batch="runs/s16-$(New-Guid)"
& $py -B study_runner.py --root $batch freeze "$root/public/task.json" --protocol p7-v15 --scripted --groups Active --seeds 17 --rounds 2 --commitment "$root/public/commitment.json" --diagnostics p7-observe-v1
& $py -B study_runner.py --root $batch run Active_17
& $py -B study_runner.py --root $batch seal
& $py -B study_runner.py --root $batch report --output "$batch-report"
```

中断时在同版本未封存根执行 `run Active_17 --resume`。普通 Campaign 见 [ordinary](../../acceptance/p16_observe.py)，用 `replace(task, collect_diagnostics=True)` 和 `CampaignSpec(..., stage="OFFLINE", skill_mode="STATIC", retrieval=..., actions={"version":"actions-v1","diagnostics":"p7-observe-v1"})`。关闭时恢复原任务和原回复，去掉 actions 中的 diagnostics，并使用新根。不得在旧批次原地切换。旧 R2 复核使用独立副本，新版 83 个冻结文件的 code 对象规范摘要为 `32fbe5329d6dea2a5849b7b70b76e81cdf89ac7182c0956b3a777e9a2de6f3c3`。

## 实跑与判定

HEAD 为 `0ff5cbc736210a524d0a82359c3e5221eef33a7c`，沿用已有未提交工作树。Python 3.11.17、Torch 2.14.1+cu126、pytest 9.1.1，CPU 单线程。下表省略公共的 `& $py -B`。pytest 各用独立 GUID 目录及上面的选项。

| 命令或检查 | 退出码 | 结果 |
|---|---:|---|
| 改动前 `acceptance/p14_rc.py --rebuild runs/r16a75` 和改动后 `runs/r16a75/acceptance/p14_rc.py` | 0 | PASS，旧 R2 均为 82 文件，摘要 71395c20d35de70fd1cf6bb2102351bc986e294e93fe69b8f7cc406155c15c6c |
| 改动前 `-m acceptance.p15_audit --root runs/a15c821 --pin 8435e8c85a1076c179fa2975ef469054e60cfdd4bcab0e10d266a2cf44b77628 --task observe` | 0 | 检查器 PASS，原能力 BLOCKED / NOT_CONNECTED |
| 改动前 pytest，diagnostics、dynamics、context | 0 | 17 通过，0 失败，0 跳过 |
| 最终 pytest，复现命令中前六个文件 | 0 | PASS，64 通过，0 失败，0 跳过，173.59 秒，runs/t-7fd61b6e-0a37-4a0b-9bb9-4887416c7197 |
| 最终 pytest，tests/test_p16.py | 0 | PASS，19 通过，0 失败，0 跳过，2.09 秒，runs/t-43a8d2fa-bbb8-4f9a-906f-8d8d7bd1cb3b |
| `-m acceptance.p16_observe runs/o16a86` | 0 | 首轮三条路径完成。随后单列基线准备预算，并增强指标绑定和账本核对 |
| `-m acceptance.p16_observe runs/o16b54` | 0 | 最终三条路径 PASS，0 失败，0 跳过。对照、封存、报告和恢复证据见下文 |

最终根 `runs/o16b54` 的 criteria.json 在开跑前固定张量字节完全一致、指标容差为 0、门禁完全一致。summary.json 保存两组协议、封存摘要、耗时及普通 Campaign 提交。on 和 off 各有 records.json、views.json、batch.json、sealed.json、arms/Active_17/Active_17 下的数据库及实验归档。on/interrupt.json 为首次诊断落盘中断点。开发报告在 on-report 和 off-report。大文件保留在 runs。

| 验收项 | 状态 | 证据 |
|---|---|---|
| 多正例、覆盖与缺失 | PASS | 手算 A/B 总体相同，活跃度和流行度结论相反。另测平分、已见、空组、单人、冷项、非有限分数和前缀错误 |
| 真实训练等价与关闭 | PASS | 同一 8 用户、32 物品、1 epoch 任务，基线与两轮 INIT_STD 0.05、0.03，每轮 3 种子。9 对张量集合、Search 和 Confirm 指标、设置及裁决逐项一致。关闭组无诊断文件、动作或版本提示 |
| 观察和比较 | PASS | 父模型 42 号种子损失 0.702890，4 次更新，梯度 L2 0.202274，头尾 Recall 为 0.75 和 1/6。第一轮 Search NDCG 差为 +0.025548、+0.007724、−0.026195，G4 paired_seeds 拒绝，第二轮通过并晋升 |
| 可见、引用和归档 | PASS | 两次诊断各 4495 字节，比较 1644 字节。7 次动作输入最大 11086 字节。提交引用 EV:action:1aaeffd472299749f2f38e9d 和 EV:action:4fe82cdad345533ccd46c537。第二轮收到第一轮归档，比较 ID 为 EV:action:733cccb8e5821a25627028ab。超限测试确认整项裁掉 |
| 中断与费用 | PASS | 调用计数从 2 到 9。已完成基线、步骤前缀和账单前缀摘要不变。5 次观察与 1 次准备各预留及结算一次。每轮作业按阶段与种子唯一。总秒数按 worker、工具和准备复算。脚本 Provider 无外部费用 |
| 隔离和完整性 | PASS | 非法参数、未来、隐藏、异组、异协议、未训练、部分种子、篡改文件与绑定均有检查。封存再次校验。全程未访问真实 Test |
| 真实服务与科研收益 | CONDITIONAL | 未授权真实模型、远程检索、GPU 或长时研究。只有一个 Campaign 种子，提案已固定。需独立授权、符合条件的公开任务、定价和预算后才可在新根替换 scripted 为 live 并显式授权运行。收益另需独立重复对照，本阶段无该结论 |

## P17 可依赖的接口与限制

- 在 actions-v1 中用 `diagnose` 或 `compare`，参数仅 `{"id":"EV:champion"}` 或当轮 memory 提供的实验 ID，evidence_ids 须包含该目标。实际可见结果在 `action_evidence["EV:action:…"]`，检查 status、value、各种子的可用性与 G4。submit 及 hypothesis 对同一交付 ID 引用。不得把脚本占位符传给真实模型。
- 本版只开放固定数值 Active 与对应普通 Campaign。未覆盖生成式评分、架构编辑、多组迁移或长序列。Search 分组额外做排序，时间数据不能用于推断性能收益。合成正式链前缀等长，高活跃为空，非空对比由手算测试补足。P15 其他缺口保持原状态。
- 本次新增 observations.py、acceptance/p16_observe.py、tests/test_p16.py 和 docs/p16 下四份文件。修改根 study_runner.py 以及 src/mle_rec 的 actions、agent、context、diagnostics、harness、v15、worker。未改其他已有差异，未提交。仅 P16。
