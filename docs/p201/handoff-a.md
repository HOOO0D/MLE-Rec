# P20.1-A｜真实 LLM 运行适配交接（2026-12-21）

**离线工程验收 PASS；真实部署与完整冻结 CONDITIONAL；真实模型/实采 NOT_RUN；Agent 研究收益 NOT_EVALUATED。** 仅本阶段。没有读取真实凭据或 .env，没有调用模型、下载数据、采集论文、运行 GPU、访问真实 Test、修改原门槛、提交或发布。外部查阅限 DeepSeek 官方技术文档。CPU 使用合成公开三分片，不是 MovieLens 实测。所有模型决策均为内存模拟响应，不是远程返回或自主能力证明。

[运行链与原问题](runtime_audit.md) · [DeepSeek](deepseek_adapter.md) · [预算](budget_policy.md) · [协议](live_protocol.md) · [资料](papers.md) · [技能](cycle.md) · [隔离](security_boundary.md) · [唯一有效清单](candidate-a.json)

## 使用哪个版本

- **有效 P20.1-A PIN：** 3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5。入口 acceptance/p201_rc.py 的 SHA-256 为 3a103a262bf9cca129a203ea115b23e899395aa2b5fca3de3e3bf46ef656ef4d。独立留存 PIN、受信入口和白名单原件，摘要不是签名。139 项原字节；清单另计。运行时 Study 再锁定 97 项源码与资源、解释器和依赖、输入、单元、预算、种子、模型与策略。
- **留存副本：** runs/rc201a2。仓库根入口仍是 P20。p201/ 是稀疏替换层，不是独立安装包；只从受信重建入口产生的全新扁平目录运行。不得在原根覆盖复制。回退使用原根或旧 P20 独立副本，按 docs/p20/rebuild.md 操作。原 P20 PIN 32bcfaa8a93a5e749e93d49685cea601f7ba0a786acb7646c669cdb6fbb2bc4c，124 项均未改动。旧版本专用 test_p20_rc.py 在旧树运行，不把新树伪装成能通过原清单的 P20。
- **已撤回**：withdrawn-a1.json / runs/rc201a，PIN 以 fa33a591 开头，禁止作为正式运行依据。它的两档单价正确，但时段分界错误，未设置供应商缓存分区。保留原始字节，未覆盖旧副本。最终版采用 p201-budget-v2、p201-deepseek-v2，按北京时间工作日两个高峰窗口及节假日复核，单独校验匿名 user_id、aborted、跨日和超支；已重新独立构建并复跑。没有混用初版的费用或证据。

## 实际文件和接入

新增 acceptance/p201_rc.py、docs/p201/ 本页及上列八份交付文件、撤回清单。候选中 replacements 列出下述全部 43 个版本层文件（路径加 p201/ 前缀即开发仓实际文件）。原 P20 跟踪和未跟踪修改全部留在原位。

- study_runner.py、acceptance/p14_rc.py。其余模块均在 src/mle_rec/ 下，扩展名 .py。
- 新模块 deepseek、egress、live_budget、live_cycle、live_protocol、paper_evidence、worker_guard。
- 正式 Study 及控制：v15、study_runner、ablation、schemas、v15_report；提案、账本与动作：agent、campaign、campaign_report、actions、context、harness；论文：method_evidence、literature、sources、source_http；技能与归档：learned、memory、skills、research_trace、paired_cycle、p7_integrity；作业边界：workspace、adapters、execution、sandbox、supervisor、worker。
- tests/test_p201_{budget,cycle,harness,papers,protocol,provider,runtime}.py。测试回调只在测试文件内，未注入生产决策。受信训练器、P7 评价器、PromotionPolicy、原 Study 统计规则、G0–G4、P15 判据及封存历史均未改。

## 离线复现

在本机受信开发仓根，用 Windows PowerShell，每个非零码均停。Python 3.11.17，Torch 2.14.1+cu126 仅 CPU，pytest 9.1.1，其他版本见清单。不要加载配置文件或真实凭据。新路径必须短、尚不存在；pytest 不得复用已有 basetemp。下方不含实采或真实模型命令。

~~~powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'; $env:PYTHONNOUSERSITE='1'; $env:PYTHONIOENCODING='utf-8'
$env:OMP_NUM_THREADS='1'; $env:CUDA_VISIBLE_DEVICES='-1'; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTEST_ADDOPTS=''; $env:PYTEST_PLUGINS=''; $env:HF_HUB_OFFLINE='1'; $env:TRANSFORMERS_OFFLINE='1'
$env:MLE_REC_API_KEY=$null; $env:DEEPSEEK_API_KEY=$null; $env:GIT_OPTIONAL_LOCKS='0'
$pin='3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5'
$entry='acceptance/p201_rc.py'; $manifest='docs/p201/candidate-a.json'
function Check-Rc {
  if ((Get-FileHash $entry).Hash -ne '3a103a262bf9cca129a203ea115b23e899395aa2b5fca3de3e3bf46ef656ef4d') {throw 'entry drift'}
  & $py -B -I $entry --manifest $manifest --pin $pin
  if ($LASTEXITCODE) {throw 'candidate drift'}
}
Check-Rc
$copy="runs/r$((New-Guid).ToString('N').Substring(0,6))"
$tmp=Join-Path $PWD "runs/t$((New-Guid).ToString('N').Substring(0,6))"
if ((Test-Path $tmp) -or (Test-Path $copy)) {throw 'use fresh roots'}
& $py -B -I $entry --manifest $manifest --pin $pin --rebuild $copy
if ($LASTEXITCODE) { throw 'rebuild' }
Push-Location $copy
try {
  Check-Rc
  & $py -B study_runner.py freeze --help
  if ($LASTEXITCODE) {throw 'CLI'}
  $cases=@(Get-ChildItem tests/test_p201_*.py | ForEach-Object FullName)
  $cases+=@('tests/test_p14.py::test_dispatch','tests/test_p14.py::test_no_fallback',
    'tests/test_p14.py::test_skill_snapshot_transition','tests/test_p20_chain_window.py','tests/test_p20_chain.py')
  & $py -B -m pytest -q -p no:cacheprovider --confcutdir=. -c pyproject.toml --tb=short --basetemp=$tmp @cases
  if ($LASTEXITCODE) {throw 'regression'}
  Check-Rc
} finally { Pop-Location }
~~~

单独重放某组可将测试列表换为 tests/test_p201_runtime.py::test_simulated_cli[LIVE-C] 等一个带引号的节点。传输层只接受进程内回调；模型与工具仍经原 ResearchAgent、Campaign、Harness 和独立 CPU 作业。CLI 的 freeze/run --baseline-only/run --resume/seal/report 和封后拒绝都直接调用实际命令解析器。不能复制已有批次到新路径恢复。

## 实跑与判断

共用上面解释器和选项，以下为各次实际选择器，不重复累计重叠集。所有 pytest 使用新的独占短路径。当前候选测试在临时独立重建副本 r2 内执行，随后用与该副本完全相同的 139 文件清单在 runs/rc201a2 再重建。临时源码路径会随会话失效，历史批次绑定路径；可查下列原始报告和冻结证据，跨环境请用新根重采，不要改写绑定。

|范围|命令或选择器|退出码 / 实测|
|---|---|---|
|改前基线|原树 pytest tests/test_pipeline_closure.py tests/test_p20_rc.py|0，36 通过|
|P20 独立回退|原树、runs/r20a 及新临时副本 -B -I acceptance/p20_rc.py --manifest docs/p20/candidate.json --pin 原PIN；--rebuild 新目录|均 0，124 项；副本完整 --help 退出 0；首次用管道截取输出提前关流，已去掉截流复跑|
|开发故障|第一轮 tests/test_p201_runtime.py|1，2 通过/2 失败：A 多行自动摘要触发拒绝；C 临时装配过早缺 check_views。修复后四条全过，最终版再次复跑|
|开发中兼容回归|早期组装副本 pytest --ignore=tests/test_p201_runtime.py --durations=6，runs/j201r1|0，336 通过（旧专项 227，新单测 109），不作为最终版全量数字|
|**最终版单测**|上述六个 test_p201_*.py，排除 runtime|0，120 通过，38.06 秒|
|**最终版端到端**|tests/test_p201_runtime.py -k 'not LIVE-C'，runs/j201ab5；另跑该文件 ::test_simulated_cli[LIVE-C]，runs/j201c5|0 / 0，3+1 通过，275.27 / 311.96 秒；首批未选的 C 已在第二批执行|
|**最终版旧模式**|复现命令中 P14 三节点和 P20 两文件，runs/j201r5|0，21 通过，125.79 秒|
|**构建和拒绝**|--manifest/--pin/--rebuild、两次副本核验、正式 CLI --help、9 模块导入路径；可丢弃副本改 live_budget.py、错误 PIN、已存在目标|正例均 0；三反例各 1，分别拒绝候选漂移、清单摘要错误和覆盖|

**最终版 145 通过 / 0 失败 / 0 跳过**，不是全仓回归。原树 git diff --check 与暂存检查通过。测试运行未启动付费 API 或真实检索。

### 从原始 SQLite、回执与封印复算

每条从 8 用户、32 物品、1 epoch 的 P17 合成开发夹具独立起步，主训练种子 42/43/44，Campaign 17，远程 seed 不发送。仅模拟响应提供每次 1,800 输入（800 命中）及 250 输出；下列金额为计费算法示例，**不是账单**。所有完成组无未结算、未知或超额；独立重算 v15_report.development 与保存报告逐值相同。主动组与固定父模型不得重复同一采样指数，弃权不试训。

|单元|观察到的研究过程|模拟调用 / Token / CNY 估算|CPU 计量秒|
|---|---|---|---|
|A|5 轮，3 次候选（含评分树）、2 次弃权，3 次真实训练后反思回包；G3 拒 2，G4 拒 1|8 / 16400 / 0.016128|100.6847|
|B|5 轮，3 诊断、4 记忆、3 次本地查读并引用、3 次独立评价后反思、2 次弃权；3 次 G3 拒绝，资料 HTTP 为 0|21 / 43050 / 0.042336|73.6638|
|C|主 6 轮：15 动作、3 反思、1 归纳；第 3 轮后独立 A/B 各 3 轮和 12 次调用，留种 1042/1043。原规则 REJECTED，第 4–6 轮查建议均为空，连续三次无新实验后停止|19+12+12=43 / 88150 / 0.086688|76.2052 + 63.7757 + 62.9508|

- A 已结算的提案和反思、B 首个动作、C 归纳结果与预约、A 完成、B 在途、裁决、激活处理后分别注入中断。核对恢复前缀、调用唯一性和封后拒绝。三组分别 1、1、3 个匿名缓存分区，最大请求体 6558、12956、9598 B。另在交付回包前中断，两次恢复仍只 1 次请求，状态 PAUSED，未知 1，保留 0.198656 CNY，估算总额 null。
- 报告路径依次为 runs/j201ab5/test_simulated_cli_LIVE_A_0、runs/j201ab5/test_simulated_cli_LIVE_B_0、runs/j201c5/test_simulated_cli_LIVE_C_0 下 report/development.json；同级 b/ 为对应批次。报告文件 SHA-256 依次为 166d9d5b7fe774b89486d5b959bf9f3e934793b59b5f48f55b7aa2187c3e52f5、cd6332a16c7c27d6c88177a2e26cea72fd060b02747d00a93fa6bf628d37af77、f77269c25d02b0f8b664431c5be15c835e561436ec8016d0c980b309f89adffc。封印摘要依次为 3bc46f7fac040df96c402e611b1f5a7a86778a34346276747b43a11b860e4328、ef270d5a96d6a6f58e9754fbbd1e54b99b9dfd7301b97d7e6c08e3fa6d1d3312、b7964c319f9484d8fb6e779ff73c09bcf4c58a6afaddda8f9e4378594db0dfc6。上述为本地一致性记录，非独立第三方签名。

## P20.1-B 可依赖的接口与尚未验证事项

1. **PASS（工程）**：live_protocol、deepseek.profile / simulated、egress.outbound、live_budget.design / summary、paper_evidence.collection_plan / Collector / approve、live_cycle.verify / verify_followup、research_trace.report、v15_report.development。真实同价复核通过 --price-date 和冻结 --price-calendar；费率/模型改变时修订候选再审，不修改历史批次。具体授权输入见各专项文档。
2. **CONDITIONAL**：真实服务当前可用性、具体模型回执、供应商计费时间/缓存分区、真实资料许可和适用性、真实 P7 公共开发数据联调、真实技能资格未验证。真实票据要另行授权核对；不从模拟结果推断真实可用或技能成功。实采授权、保存许可、外发授权与付费授权分别核准。不能把论文可引用当成方法复现。
3. **正式运行前的阻断条件**：必须具备独立受控身份、只读授权开发输入、无终测挂载、OS 级训练出站阻断、批准的控制端出口、账户硬限额/外部墙钟监督及防回滚核账；本地 Python 审计钩子、批级费用封顶和哈希不能替代这些控制。任何未知请求只允许暂停人工核账。没有实测上述部署条件，当前不放行真实运行。
4. 未改变统计判据、模型晋升门槛或启动正式研究。本交接即停止，不进入 P20.1-B。
