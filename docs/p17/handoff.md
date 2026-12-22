# P17 受控训练干预交接

**工程验收 PASS。** 只增加训练前缀频次负采样。新根的两轮候选均真实改变样本与更新，随后在 G3 被自然拒绝。旧 Champion 保留。未批准远程调用或真实 Test，未获得科研收益证据。

[方法契约与手算](method.md) · [实跑证据](evidence.json) · [P15 增量及 P18 能力表](matrix-delta.md)

## 实现及可信边界

1. P7 的 `backbone/bpr_mf.py` 负责嵌入和点积，`backbone/train.py` 通过 batch_for 调用 negative，compute_loss 计算 BPR softplus，train 负责打乱、Adam 与更新。P9 的评分树只影响得分。P15 已验证直接提交 NEGATIVE_SAMPLING_EXPONENT 会被原 change_for 拒绝。选择新增独立训练模式，保留原数值与评分校验。
2. 原 [P7 清单](../p7/benchmark_manifest.json) 中 train.py SHA-256 为 `b48107a71910bfbb08cc2e6f2b5c101bf6634b8f958a03d0be54138619800665`。本次实查 10 个源码与配置锚点均一致。未修改 backbone、benchmark_p7、p7_final.py 或旧清单。新增采样实现的源码 SHA-256 为 `8695e4a23fd056104a45bb28a01e4798f1227af862e5f373f22b474f717cee89`。Study 冻结 84 个文件，code 规范摘要 `eb8406b0e62c69eba6544c4693d8933a707a6a14f59715fb5bada83252c41edc`。
3. 普通 Campaign 由 ResearchAgent.propose_structured 进入 check_proposal。正式 Study 由 study_runner.py 冻结 p7-v15 的版本化方法，v15.resolve 派生 Active 和 P16 观察，经过 actions.advance / submit 进入同一个 check_proposal、context.proposal 和 sampling.change_for。提示、可选菜单、重复检查、动作和操作缓存绑定父提交及方法。提交者只有一个数据字段可调。
4. Workspace 生成并提交 sampler.json。Harness 和 G0 检查原始输入、权限、父提交和方法，重建单文件差异。adapter 提交受信请求，supervisor 复用既有作业预留、超时、恢复和结算。worker 只在独立探针与训练进程中将当前加载模块的 negative 函数指向受信采样器。G1 检验采样次数、禁采集及边界，G2 保留原形状、梯度、损失和更新验证。每种子保存初始及终态张量、实际与原均匀样本流的摘要。
5. 独立评价进程验证方法、源码、提交、协议、权重信封和种子，重建原始点积结构，执行原全目录 Search / Confirm。排名不运行采样器。p7_integrity.weights 也供原独立入口解包。开发报告与封存验证覆盖成功训练、被拒候选和 Champion。真实终测未运行。既有实验库继续存储证据。
6. 验收使用合成 8 用户、32 物品、44 个训练事件、1 epoch、batch 8。P16 原夹具频次完全相同，改变指数会等价。P17 在生成时给三名用户增加四件共同训练物品，所有对照使用同一数据。夹具只有开发分割，commitment 是明示的合成占位摘要，没有终测数据。

## 复现和回退

仓库根 PowerShell，Python 3.11.17、Torch 2.14.1+cu126、pytest 9.1.1，CPU。每次换新根，检查每个命令的退出码。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONPATH='src'
$env:OMP_NUM_THREADS='1'
$env:MLE_REC_API_KEY=''
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$base="runs/s17-$(New-Guid)"
& $py -B -m acceptance.p17_sampler $base
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" --tb=short tests/test_p9.py tests/test_torch_contract.py tests/test_verification.py tests/test_benchmark_p7.py tests/test_p14.py tests/test_p16.py tests/test_p13.py tests/test_p17.py
```

验收驱动会在新根先写 criteria.json，固定指数 1、−1 和种子 42/43/44，运行 on、off、legacy、ordinary。新采集完成后保存打印的 PASS 后摘要供独立复核。只读复核本次留存根使用下列命令。

```powershell
& $py -B -m acceptance.p17_sampler runs/s17a91 --verify 9e68b054578f2656710489678848b978e3be681bf943ce0f15a056aecab72d4d
```

单独开启正式 Study 时，可复用上述新根的公开合成夹具。

```powershell
$batch="runs/study17-$(New-Guid)"
& $py -B study_runner.py --root $batch freeze "$base/public/task.json" --protocol p7-v15 --scripted --groups Active --seeds 17 --rounds 2 --commitment "$base/public/commitment.json" --diagnostics p7-observe-v1 --training-method p7-sampler-v1
& $py -B study_runner.py --root $batch run Active_17
& $py -B study_runner.py --root $batch seal
& $py -B study_runner.py --root $batch report --output "$batch-report"
```

中断后用同一未封存根的 `run Active_17 --resume`。普通入口见 [ordinary](../../acceptance/p17_sampler.py)，对已核验 P7 任务用 `replace(task, mutation_mode="p7-sampler-v1")` 及 OFFLINE、STATIC 配置，按 [方法契约](method.md) 提案。回退须新建根，恢复原任务与回复，Study 省略 training-method 即恢复 P16，连同 diagnostics 一起省略则回到原 Active。历史版本只在相应冻结副本运行。

## 实跑与验收

HEAD `0ff5cbc736210a524d0a82359c3e5221eef33a7c`。下表省略共同的 `& $py -B` 和上面的 pytest 选项。所有 pytest 均用不同的 GUID 根。

| 命令或检查 | 退出码 | 结果 |
|---|---:|---|
| 修改前 pytest，test_torch_contract.py 和 test_verification.py | 0 | 28 通过，0 失败，0 跳过 |
| 最终 pytest，复现命令中前七个文件 | 0 | 101 通过，0 失败，0 跳过，298.51 秒，runs/t-a098dfc5-50d3-4bde-8efa-037c984802fc |
| 最终 pytest，tests/test_p17.py | 0 | 22 通过，0 失败，0 跳过，4.73 秒，runs/t-019e2bd4-fbc6-4c1c-97a9-bdc93162186b |
| `-m acceptance.p17_sampler runs/s17a91` | 0 | 四条路径 PASS，0 失败，0 跳过 |
| 上述 `--verify` | 0 | 两组封印及请求复核 PASS。开启组全部 5 条 Search 用原 BPRMF 独立重算，逐值相同。关闭组有 6 条 Search |
| `runs/r16a75/acceptance/p14_rc.py --rebuild runs/r17b93` 及 `runs/r17b93/acceptance/p14_rc.py` | 0 | 旧 R2 独立重建、复核均为 82 文件，摘要 71395c20d35de70fd1cf6bb2102351bc986e294e93fe69b8f7cc406155c15c6c |
| 旧 R2 独立 Harness 基线及五路逐项比对 | 0 | 从 runs/r17b93 导入旧 Harness，替换公开任务的源码、训练和评价路径为该副本，用旧 OFFLINE 单轮配置执行 baseline。runs/s17r2/baseline.json 与四条路径的原始记录一致 |

### 实际训练与计算证据

[脱敏证据](evidence.json) 复制自 runs/s17a91/evidence.json，文件 SHA-256 为 `97bf0ab627f6d6d4ee11ee2644885b449dd2a5001cbd44b4b20fd632b2f0b007`。验证 pin 使用项目的规范序列化。on、off 各有 records.json、batch.json、sealed.json，报告为 on-report 和 off-report 下的 development.json。原始动作、作业回执和权重在各组 arms/Active_17/Active_17。普通路径在 legacy/legacy 和 ordinary/ordinary。大文件保留在 runs。

| 42 号种子 | 基线 0 | 第一轮 1 | 第二轮 −1 |
|---|---:|---:|---:|
| 相对原均匀流变化的负例 | 0/44 | 16/44 | 12/44 |
| 负例平均训练频次 | 1.0000 | 1.1364 | 1.0000 |
| Search NDCG@10 | 0.284476 | 0.247638 | 0.236662 |
| Search Recall@10 | 0.6250 | 0.5625 | 0.5000 |
| 物品表终态摘要前 12 位 | 5968e7c10cf4 | 548aca7d4d79 | 38046ee07423 |
| 裁决 | BASELINE | G3 拒绝 | G3 拒绝 |

三者用户和物品表的初始张量分别完全相同，原均匀流摘要相同，两个候选的负例流和两张终态表均改变。第二轮的频次均值恰好与基线相同，仍可由抽样流摘要和不同位置计数验证变化。候选均未进入 G4，额外种子和 Confirm 均无测量，不能当成 0 分。

| 验收能力 | 判定 | 依据 |
|---|---|---|
| 概率、重复性、资源与拒绝 | PASS | 四组各 50000 次抽样，最大绝对误差约 0.00610，小于预设 0.01。测试含禁采、未来项、全满、单项、极端权重、空改、等价、超限及组合越权 |
| 旧版与关闭 | PASS | 五条基线的设置、三个种子的张量字节、Search 与 Confirm 全等，容差 0，规范摘要 903ac337c1902e1d067bf493a77401e0000740a5d2ccb6ec02d343499f4a91bc |
| 主动观察和普通提案 | PASS | 两轮均引用实际 diagnose ID，第二轮还查询首轮历史。普通直接提案与开启组首轮张量及指标一致。开启组 9 次本地调用约 47.10 秒，关闭组 4 次约 56.45 秒。实际作业数量不同，不比较速度 |
| 中断、谱系与封存 | PASS | 首轮 train 落盘后评价前中断，on/interruption.json 保存 3 次调用时的提交和作业摘要。恢复后前缀未变，作业唯一，每轮仅一次提交，第二轮仍从 0 号基线继承。重复提交、权重或方法替换、跨种子绑定和两个封存根继续运行均被拒绝 |
| 非零指数晋升 | CONDITIONAL | 本次自然拒绝，未观察到非零指数通过 G4 后的下一轮。未改变门槛或追加候选择优 |
| 真实服务与科研收益 | CONDITIONAL | 只运行脚本和本地合成 CPU，未运行远程模型、真实数据试验、GPU 或终测。两轮下降不支持收益主张。若另有授权，须提供锚定公开任务、定价及预算，在新根以 --live 替代 --scripted 并在 run 明示 --live。收益仍需独立对照 |

本次新增 src/mle_rec/sampling.py、acceptance/p17_sampler.py、tests/test_p17.py 和 docs/p17 下四份交付物。改动沿既有 Agent、Campaign、Harness、工作区、受信作业、验证与 Study 路径。未重置、暂存或提交既有差异。P18 可引用的接口与未实现方法见 [能力表](matrix-delta.md)。仅完成 P17。
