# P19 跨轮研究与技能验证交接

**离线机制 PASS。真实合格技能、真实模型与收益证据 CONDITIONAL。** HEAD 0ff5cbc 的未提交工作树。没有访问真实 Test、联网或使用 GPU。不以技能胜出为通过条件。见 [状态迁移](recovery.md)、[快照契约与用例](snapshot.md)、[P15 增量](matrix-delta.md)。

## 接口与实现

显式 p7-v15 / Active_17 / --skill-cycle bootstrap-v1。仅限 CPU 合成、scripted、4 轮、P16 诊断和 P17 采样，禁混入资料或真实提供方。旧脚本最多三轮，Integration 是评分树空间，Evolve 是数值空间且需要真实起始证明；均不能替代本路径。没有开放真实技能签发。回退须新根移除 skill-cycle，恢复原轮数及原参数，不用当前源码改签历史。

根 study_runner.py → v15.freeze_batch / resolve → cycle_policy、OfflineReplies → Harness 的 P13 诊断、提交与反思 → 第三轮 request_skill → learned.prepare / persist 在 Memory.archive 事务内归纳；research_trace 将假设版本、预期、父模型、证据、异议、待解项和下一步存回原实验和假设投影。study_runner.validate_boundary → paired_cycle.boundary，A/B 各自独立 Harness，先预约和预留，再按原 study.metrics / passes 裁决。验证和发布后第四轮才可通过 campaign.boundary 和 skills 看见合格建议。v15.closure、v15_report._bootstrap、acceptance.p19_cycle 从原记录复算预算、封印、交付与研究轨迹。新增 src/mle_rec/{cycle_policy,paired_cycle,research_trace,cycle_snapshot}.py、acceptance/p19_cycle.py、tests/test_p19_{policy,paired,trace,snapshot}.py、docs/p19 四份文档。修改两个 study_runner.py、agent、harness、memory、p7_integrity、v15 和 v15_report，保留旧接口与未提交工作。

## 本次证据

新根 runs/x19a1，c 连续、r 中断，共享同一公开合成夹具。独立留存 PIN 为 **fc1c5983bdd292e2846863c2d400d2884e91b1a5887691ed2f51a5dde0d50346**，evidence.json 文件 SHA-256 为 6afa31359e1449a582fd588feeaeac4d9514532457027705ff7b55c96b2fd865。两份封印分别 08bc1410dda26673e0dd181489ad2a6f2239c1d855e3fbc22238e5a916f3d795 与 6df65ead03d9026c3e066aa2738e613505fbd0da25078c22cb94fc516ac3e8db。研究报告在 c-report、r-report 的 development.json，主臂 arms/Active_17 下有 study_result.json 及 studies 子目录。旧开发根 b70bc 曾暴露操作回执被提前清理，已限新分支保留；之后 bb235 跑通，最终以新版本双根为准。

|研究版本 / 实验|种子 42 相对父模型的负例平均频次差 / NDCG@10 差|下一步|
|---|---|---|
|1 / Active_17-0001，指数 1|+0.136364 / −0.036839|真实训练，Search 改善预期遇反例，继续预定对照|
|2 / 0002，指数 −1|0 / −0.047815|不从均值相等推断样本流相同。继续第三个固定对照|
|3 / 0003，指数 0.5|+0.068182 / −0.018450|三次都被拒绝。仅前两轮已完成证据用于第三轮归纳，候选 learned-a6a221978e0ca8cf7b13d692@1|
|3 / 0004，未修订|无测量，不计零|memory、skills EMPTY、明确弃权；可见版本和使用记录均空|

A/B 留种 1042、1043 各三轮，初始条件和脚本相同，仅 B 收到候选。未声明采用，按既定联合门槛 REJECTED → DEPRECATED，无 ACTIVE 事件；不能据此推断建议无用或真实 Agent 会采用。对照/恢复主组分别 15 次、59.8353 / 57.6679 计量秒；A+B 分别 24 次、99.7377 / 99.4209 秒，剩余 0 次和 7100.2623 / 7100.5791 秒；按各自实际结算，无外部请求或付费。两份结果和非时间余额一致，验证 ID ff1807c9027eae7b / ee47cd3e8322c8b6。脚本只测机制，无独立科研收益对照。

|r/interruptions/ 下的落盘点|主 / A / B 已用调用|结果|
|---|---|---|
|reserved|12 / — / —|PENDING|
|a_done|12 / 12 / —|PENDING|
|b_running|12 / 12 / 4|PENDING，B 已完整归档一轮|
|decided|12 / 12 / 12|REJECTED|
|activated|12 / 12 / 12|仍 DEPRECATED，结果尚未发布|

五个前缀、实验与费用唯一性、后续可见性均复核通过。真正成功激活的两个边界、伪造、撤销、超支、缺失、无结论等另由隔离测试覆盖，不把夹具混入真实结果。

## 复现与计数

PowerShell，Python 3.11.17、Torch 2.14.1+cu126、pytest 9.1.1；在匹配冻结源码上运行，每次换短新根并查退出码。不要重启已封存批次。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src';$env:PYTHONIOENCODING='utf-8';$env:OMP_NUM_THREADS='1';$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:CUDA_VISIBLE_DEVICES='-1';$env:HF_HUB_OFFLINE='1';$env:TRANSFORMERS_OFFLINE='1';$env:MLE_REC_API_KEY='';$env:GIT_OPTIONAL_LOCKS='0'
& $py -B -m pytest -q -p no:cacheprovider --tb=short --basetemp="runs/t-$((New-Guid).ToString('N').Substring(0,7))" tests/test_memory.py tests/test_evolution.py tests/test_p12.py tests/test_p13.py tests/test_p14.py tests/test_p19_paired.py tests/test_p19_policy.py
& $py -B -m pytest -q -p no:cacheprovider --tb=short --basetemp="runs/t-$((New-Guid).ToString('N').Substring(0,7))" tests/test_p19_trace.py tests/test_p19_snapshot.py
& $py -B -u -m acceptance.p19_cycle "runs/x$((New-Guid).ToString('N').Substring(0,5))"
& $py -B -m acceptance.p19_cycle runs/x19a1 --verify fc1c5983bdd292e2846863c2d400d2884e91b1a5887691ed2f51a5dde0d50346
```

- 改前 memory / evolution / P14 选测 runs/t-9a05352：退出 0，3 通过、42 未选。上述两套联合回归 runs/t-12c7263 与 runs/t-3bc3603：退出均为 0，138+28=166 通过、0 失败、0 跳过。旧限制、关闭、同域、隔离、恢复和快照包含在内。
- 上述采集实际根 runs/x19a1，退出 0，两个批次和五个中断点均通过；--verify 退出 0，verified REJECTED PASS。study_runner.py --root runs/x19a1/r run Active_17 --resume 按预期退出 1，batch sealed。git diff --check 通过。
- 下一阶段可使用本驱动、双根摘要和独立导入检查；真实模型另需授权预算与隔离，当前 bootstrap-v1 禁止切换 live。真实技能须具备符合原正式组的独立报告、作用域与签发资格，不可以本批次替代。
