# P18 资料到实验交接

**离线工程 PASS，整体 CONDITIONAL。** 续接 HEAD 0ff5cbc 的未提交实现。本次仅补验证及 docs/p18 下交接、[矩阵增量](matrix-delta.md)，没有改写历史记录。真实资料可核验性 CONDITIONAL；联网、真实 LLM 分别 NOT_RUN；无科研收益结论。未使用 GPU、真实 Test 或付费接口。

## 实现、范围与资料映射

普通 Campaign 的 literature.consult 与 P13 主动 search/read 共用 sources-v1。普通 live 受授权、预留和计量约束，Study 只消费冻结快照；snapshot 按授权查找，replay 要求原请求，未命中不联网。P11 的 Europe PMC 分支可按开放获取筛选并按许可取 XML；题录、摘要不能当作方法正文。固定 CPython 3.12.3 random 文档和 PyTorch 2.2.2 activation 源码不是本契约授权的正文类型。P11 的合成示例是 bounded embedding，不是频次采样。没有对真实来源覆盖率作出判定，也未添加网络适配器。

P18 使用 [method_evidence.py](../../src/mle_rec/method_evidence.py) 和 [验收驱动](../../acceptance/p18_evidence.py)。study_runner.py freeze 的 p7-v15 / Active 仅在 `--diagnostics p7-observe-v1 --training-method p7-sampler-v1 --method-evidence sampler-evidence-v1 --corpus <快照> --corpus-sha256 <核准摘要>` 下启用；可另加 `--strict-replay`。v15.resolve → ResearchAgent/OfflineReplies → actions 的 diagnose、search、read、submit 或 abstain → context.proposal 校验本轮证据 → Harness 训练、独立 Search、晋升 → v15.sealed 和 v15_report 复查。只支持严格匹配的完整正文规则，不是通用论文理解。回退时新根去掉资料开关、快照、pin 和回放参数，保留 P17；旧封存根不追加运行。

- `runs/e18a42/positive.json` 是自制 `offline_note`、`synthetic-method-note-v1`、local_fixture，正文第 1 段，非真实出版物。快照 `c684e00cae0054cc2f6e0265206e607da9806ebf12fe6b71f2bf605828f8fa5d`，片段 `47b8ee6e8e8ce570474716e21c607ed7a0bc81329d21ca9647f10b789a3cbdf7`。
- 隐式配对排序，未见负例按训练频次加一的 1 次幂加权。假设改变热门负例暴露可改善 Search；BPR、Adam、训练前缀、配对种子、top-10 是本地选择。唯一编辑为 NEGATIVE_SAMPLING_EXPONENT=1。`positive-report/development.json` 中 Active_17-0001 的方法 `f5948fa0e29b81883fb8ff1edb75545afcdfe1242ab10c434a2daaaba0942508`，训练回执 `0966c092bbf576322b9c2d1d142e3a56b8dfd08d5381eace62753aaaa96cb16f`。种子 42 真实 CPU Search NDCG@10 0.247638，Recall@10 0.5625，Hit@10 0.75，G0–G2 通过、G3 拒绝，未进入 G4。无需晋升才能判工程链通过。
- positive、replay 各 5 次脚本调用、1 次候选训练，约 37.32 / 37.66 秒；结果摘要同为 `732e6a00954f1a1dc357c83649dc513ad2e80c028c326f432f3af60941da894a`。positive/interrupt.json 在第 3 次调用后保存，恢复核对读取与账单前缀。其余四个反例各 4 次脚本调用后弃权；off 无资料查询，仍有一次常规候选训练。所有组无网络请求和传输，资料链记录的已知 API 费用 0，不代表真实成本。测试另覆盖假引用、跨组、漂移、暂停核账、不同指数、错误依据及拒绝回退。

## 复核和重跑

PowerShell，Python 3.11.17、Torch 2.14.1+cu126、pytest 9.1.1。每条检查 `$LASTEXITCODE`。保持原版本源码身份，若后续版本改变冻结清单，应从对应版本复核或新根重跑，不能更新旧签名。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'; $env:PYTHONIOENCODING='utf-8'; $env:OMP_NUM_THREADS='1'
$env:CUDA_VISIBLE_DEVICES='-1'; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; $env:MLE_REC_API_KEY=''
$env:HF_HUB_OFFLINE='1'; $env:TRANSFORMERS_OFFLINE='1'; $env:GIT_OPTIONAL_LOCKS='0'
& $py -B -m acceptance.p18_evidence runs/e18a42 --verify c9f89d9c7b1e2f988968cc13658aaa649e51442eb782d3212dc13ed27b49ff88
& $py -B -m pytest -q -p no:cacheprovider --tb=short --basetemp="runs/t-$((New-Guid).ToString('N').Substring(0,8))" tests/test_p11.py tests/test_p13.py tests/test_p14.py tests/test_p17.py tests/test_p18.py
# 另起一次完整采集时才执行，记录新 PASS 摘要后再 --verify
& $py -B -m acceptance.p18_evidence "runs/e18-$((New-Guid).ToString('N').Substring(0,8))"
```

|本次实际检查|退出码|通过/失败/跳过|
|---|---:|---|
|pytest P11 test_frozen_and_strict、P17 test_menu_contract_novelty_and_fixed_permissions，scratch/runs/t-7955cb40|0|2/0/0|
|上列五文件联合回归，scratch/runs/t-76c91aeb，241.84 秒|1|103/1/0，P18 的 15 项全过；P13 test_activated_skill_in_new_campaign 深层 Git 报 Filename too long|
|相同 pytest 选项仅跑 tests/test_p13.py::test_activated_skill_in_new_campaign，短根 runs/t-a5a79e8|0|1/0/0，40.64 秒；未修改断言或实现|
|上列 --verify，既有七根|0|7/0/0；汇总 runs/e18a42/evidence.json 文件 SHA-256 `9c04523d1ae0c8cd84504c6c3678acc1f1a8f64346305b80288f44179bc2151a`。pin 来自现存摘要，验证内部一致性，不声称有事前第三方签名。未重训。|

## 最小待批单

仅申请 `www.ebi.ac.uk` 的免费只读公开查询 `negative sampling`，1 次搜索、首条符合许可的 1 次正文读取，总计最多 2 次（含失败、重试、跳转，不跟随重定向），单次 10 秒、2 MiB，总 20 秒、4 MiB。独立采集根，P11 普通 Campaign 受控 SourceTool，先预留，许可或结果不明即停止。只保存署名、标识、版本、计量、许可及允许的单段（≤768 字符），核对 CC BY 3.0/4.0 或 CC0 和正文版本。仅摘要、许可不符、规则不匹配均不提交，禁止把改写内容冒充原文。`acceptance.p11_sources --live` 的固定题录探针不是本运行单。批准实采不代表批准外发；当前正式真实来源分支还要求单独批准真实模型、公开任务、传出字段、模型版本、调用/Token/时间/费用和网关上限，按 [P14 运行单](../p14/live_plan.md) 另建新根，使用核准快照和 --live，禁用动态资料请求。无任一批准时保持离线。后续可依赖已核验的受控证据链，不可依赖实采或收益。
