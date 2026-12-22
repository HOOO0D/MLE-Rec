# P20 交接｜p20-offline-v1

**工程 CONDITIONAL：可保留离线 CPU 候选，不建议完整冻结。真实端到端 NOT_RUN；Agent 科研收益 NOT_EVALUATED。** 已完成当前授权下的离线工作，无真实服务、付费、GPU 或真实 Test。没有提交、打标签或发布。

[工程报告](engineering.md) · [逐项矩阵](matrix.md) · [机器结果](matrix.json) · [候选清单](candidate.json) · [重建与快速开始](rebuild.md) · [公开基线](public-baseline.md) · [真实补验单](live-plan.md)

## 实际版本和调用路径

基于 0ff5cbc736210a524d0a82359c3e5221eef33a7c 的未提交工作树，身份以本轮 124 个白名单文件及清单摘要为准。根 study_runner.py 的 freeze/run/seal/report 走 v15，三种 --decision-policy（manual-v1 另传 --manual-intent favor-frequent、fixed-v1、adaptive-v1）只允许显式 scripted 两轮 Active，沿用 actions、method_evidence、sampling、独立门禁和研究归档。P19 的 --skill-cycle bootstrap-v1 在同作用域独立实跑；未在联调组伪造成功技能。真实模型不能复用脚本权限。需要回退时新根省略新策略开关，原模式保持；历史运行只用匹配副本，不改旧清单或重新签发。

- 新增 acceptance/p20_rc.py、p20_chain.py、p20_matrix.py，src/mle_rec/p20_decision.py，tests/test_p20_rc.py、test_p20_chain.py、test_p20_chain_window.py、test_p20_matrix.py 及 docs/p20 本页与上述交付物。相关接入在根 study_runner.py、src/mle_rec 的 agent、v15、v15_report、memory、research_trace 等；另在 actions、campaign、harness 与传输入口统一可选紧凑请求预留。保留其他工作树差异。
- 实跑解释器 E:\AI\envs\torch-learning\python.exe，Python 3.11.17、Torch 2.14.1+cu126 仅 CPU、pytest 9.1.1。版本依赖详见清单。环境变量和短路径按 [快速开始](rebuild.md)，另将 MLE_REC_API_KEY 置空。每批新根，不复用 pytest basetemp。

## 实跑与复核

|命令（省略 & $py -B）|退出码|通过 / 失败 / 跳过，或实际观测|
|---|---:|---|
|旧入口 runs/p8-v1-rc1/acceptance/p8_rc.py 和 runs/r17b93/acceptance/p14_rc.py|0 / 0|294、82 文件复核；R2 摘要 71395c20d35de70fd1cf6bb2102351bc986e294e93fe69b8f7cc406155c15c6c|
|改前 pytest test_pipeline_closure.py、P14 dispatch/no_fallback/skill_snapshot_transition|0|runs/t-87f28a5，10/0/0|
|窗口专项 tests/test_p20_chain_window.py|0|runs/t-4da10e2，6/0/0；开发中替身不支持上下文管理，已修正并复跑|
|-m pytest -q -p no:cacheprovider --basetemp=runs/t-唯一短名 --tb=short --durations=5|1 → 0|首次 runs/t-4058ca2 为 483/1/0；P9 失败项 runs/t-205a3f4 单跑 1/0/0；完整重跑 runs/t-b9bfa1b 为 **484/0/0**，1124.71 秒|
|-I acceptance/p20_rc.py --create、--manifest … --pin … --public-dir … --rebuild runs/r20a，副本同入口复查，study_runner.py --help|均 0|124 个文件、公开三分区及模块路径检查通过；原始清单字节保存在 docs/p20/candidate.json|
|副本 pytest -c pyproject.toml --confcutdir=.，P14、P16–P20，见快速开始|0|副本 runs/t-9b15f3，**202/0/0**，272.49 秒，与全量有重叠|
|副本 -m acceptance.p15_collect $root/legacy --all|0|集成三轮、标量技能和四对照单元；18 个控制命令含 8 次预期拒绝|
|副本 -m acceptance.p17_sampler $root/sample|0|4 路实跑，开关、采样与恢复通过|
|副本 -m acceptance.p19_cycle $root/cycle|0|双根、五点中断复核成功，实际技能拒绝|
|副本 -m acceptance.p20_chain $root/link --public $root/cycle/public|0|5 个两轮单元完成，三种可比策略、关闭和不支持资料|
|副本 -m acceptance.p20_matrix $root --record 和 --verify 下方 PIN|0 / 0|17 项原判据重算，14 PASS、2 CONDITIONAL、1 BLOCKED（未选正则分支）；重验前后文件摘要未变|
|公开根 runs/pub1/b，Agent_17 --baseline-only|0|18 个指标全等、6 个张量匹配，0 调用，原始模型未编辑|

### 本机仅复核，不重训

清单外存 PIN：**32bcfaa8a93a5e749e93d49685cea601f7ba0a786acb7646c669cdb6fbb2bc4c**。矩阵外存 PIN：**63ea07859d4660f62615f2dd7967c127663d8e9dab2a7357aeb7be7377dad358**。两个 PIN 分开，不能从待验输入重新签发。三份子证据 PIN 见 [矩阵](matrix.json) 的 pins。留存副本路径绑定本机；换路径须从清单重建、用独立新根重采。

~~~powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src';$env:PYTHONNOUSERSITE='1';$env:PYTHONIOENCODING='utf-8';$env:OMP_NUM_THREADS='1'
$env:CUDA_VISIBLE_DEVICES='-1';$env:HF_HUB_OFFLINE='1';$env:TRANSFORMERS_OFFLINE='1';$env:MLE_REC_API_KEY='';$env:GIT_OPTIONAL_LOCKS='0'
$pin='32bcfaa8a93a5e749e93d49685cea601f7ba0a786acb7646c669cdb6fbb2bc4c'
& $py -B -I acceptance/p20_rc.py --manifest docs/p20/candidate.json --pin $pin
if ($LASTEXITCODE) { throw 'source drift' }
Push-Location runs/r20a
try {
  & $py -B -I acceptance/p20_rc.py --manifest docs/p20/candidate.json --pin $pin
  if ($LASTEXITCODE) { throw 'copy drift' }
  & $py -B -m acceptance.p20_matrix runs/m1 --verify 63ea07859d4660f62615f2dd7967c127663d8e9dab2a7357aeb7be7377dad358
  if ($LASTEXITCODE) { throw 'invalid evidence' }
} finally { Pop-Location }
~~~

回退仅在另一个新目录用原副本执行 P8 的 --output 或 P14 的 --rebuild，分别见 [P9 旧版恢复](../p9/handoff.md) 和 [R2](../p14/protocol.md)。本次不扩展正式研究范围；真实来源和模型需独立授权、许可、网关和隔离，资格与收益另验。
