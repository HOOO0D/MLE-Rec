# P20.1-B｜交接：公开任务离线预演通过，真实论文与正式准入受阻

**工程预演 PASS（限下述输入）；资料采集 BLOCKED；正式运行 NO-GO；真实模型 NOT_RUN；科研收益 NOT_EVALUATED。** 这是本阶段的实际交付，不代表所有预定目标均达到。不进入 P20.1-C，不调用真实模型、不访问真实 Test、不提交、不发布。

[原批准计划](literature_search.md) · [采集结果](literature_search_result.md) · [空实采清单及回执摘要](literature_manifest.json) · [映射及缺口](method_mapping.md) · [协议](experiment_protocol.md) · [预演报告](dry_run_report.md) · [18 项矩阵](acceptance_matrix.md) · [待审批运行单](live_authorization.md) · [候选 B](candidate-b.json)

## 六个问题的结论

1. **未成功采集论文。** 按 B-LIT-01 对 7 个主机串行发起规则页访问尝试；全部在发出 HTTP 前失败。7 次配额、约 24.54 秒、0 次已发送 HTTP、0 B TLS、0 元；DNS 流量未独立计量。没有取得任何来源的许可、规则或限速证明，因此没有请求论文题录或正文。地址检查未绕过，不使用代理、跳转、替代域名或换根重试。
2. 方法级证据 **0**，没有真实冻结资料或可外发授权。A/B/C 的命名是预注册单元名，不是实际联网状态。B 预演从未把自制段落标成实采。
3. 仅有题录或摘要 **0**。用户给出的 6 个 ID 均为未核线索；论文方法映射无法逐篇完成。已提供 A–F 判定表，不把推荐实验与 Agent 能力混淆。
4. **A、C** 的公开任务离线预演通过，正式运行仍缺共同准入。**B** 仅夹具资料的公开任务工程路径通过，真实方法引用和许可实证缺失。全部 3 组都不能启动真实模型。
5. 需另核实际执行日 DeepSeek 官方文档、模型状态和费率、数据集使用与衍生摘要披露权限、隔离账号/只读挂载/训练断网/终测不挂载、受控网关与跨批预算硬限、外发字段和付费授权。当前七域名审批不含 DeepSeek 或 GroupLens。未读取真实凭据、未访问未批准站点、未用 GPU。
6. 公开 P7 CPU 实跑 5/5/6 轮，C 的 A/B 各 3 轮。按本次动作频率约 7/20/53 次（合计 80）；以模拟字节估计和 A 版费率作全未命中情景为 0.241427–0.482854 元，不是实付或预测保证。拟议三组硬上界合计 **118 次、10,270,720 Token、23.441408 元、16,200 计量秒、23,010 墙钟秒**。实际模型调用与费用均 0。详见待批运行单。

## 源码身份和实际改动

- HEAD 0ff5cbc736210a524d0a82359c3e5221eef33a7c；原有 23 个已跟踪改动及既有未跟踪文件均保留。A 原件、A 留存副本 runs/rc201a2 与 A 三份历史报告摘要均通过复核。A PIN：3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5。未使用撤回版。
- **B PIN：8ac23c5458511e2eb88c46c2749a9f7a7f6b4e57db44751fd5b21d76d32eaed7**。受信入口 acceptance/p201b_rc.py SHA-256：0a2df2d9a11292b7b4715007fe0ab70daa13f2e54be3309bc8028afd734bca2b。192 项，不含其本身的清单字节。保留外存摘要、受信入口和所有原件；PIN 是完整性承诺，不是身份签名或付款授权。开发根的默认 CLI 不是 B，p201b/ 为稀疏层，使用独立扁平副本 runs/b2src。不要覆盖原树，不在该副本下放测试、实验、缓存或输入文件。
- 版本层 20 项的完整路径见 candidate-b.json 的 replacements（开发仓加 p201b/ 前缀）。正式分派与冻结：study_runner.py、src/mle_rec 下 live_protocol、v15、harness、v15_report。请求与资格隔离：deepseek、egress、learned、live_cycle、p7_integrity。论文授权：actions、method_evidence、paper_evidence。另有 acceptance/p201b_collect.py、p201b_dry.py 及 tests/test_p201b_{collect,driver,papers,protocol,rc}.py。清单 regression 为独立回归补充依赖。原 P7 源码、采样域、门禁、预算版本及评价策略未修改。
- B 保留底层 p201-a 运行契约，额外绑定 runtime.rehearsal=p201-b。原来离线必须是合成数据、来源性质跟随模型传输；B 仅允许明确模拟回调 + 已锚定 MovieLens-100K，额外绑定 paper_origin。B 的真实来源投影还必须为仅本地审核版本，绝不把真实来源改标 fixture；测试与真实技能资格仍严格隔离。预演驱动对每次最终请求重编码、记录字段长度和摘要、从原 SQLite 验账，不改变模型和训练回包以强行过门。真实来源正例仍缺，当前正式快照仅支持单一 Europe PMC 段落，未实现任意多篇正文同时注入。

## 实际运行与复现

环境：Windows PowerShell，Python 3.11.17，Torch 2.14.1+cu126 仅 CPU，pytest 9.1.1，依赖和解释器指纹见候选。pytest 统一 -B -p no:cacheprovider -q --tb=short 及全新独占 basetemp；重建根再指定 -c pyproject.toml --confcutdir=.。以下执行结果不叠加计数：

|范围|执行与证据|退出码 / 结果|
|---|---|---|
|原开发树完整回归|python -B -m pytest … --durations=5 tests，runs/b0-ff48b|0，484/0/0，1001.47 秒；含 P20 原始清单专用测试|
|资料安全专项|独立临时树 test_p201b_collect、test_p201b_papers、test_p201_papers|0，30/0/0；采集器单独预检 9 项有重叠|
|初次 B 专项|临时独立重建，test_p201b_*.py，runs/bt0-201|0，34/0/0，19.18 秒|
|首版完整回归|runs/b1src，runs/b1t1；同错误复现 runs/b1err|1，607/1/0，1483.51 秒；P4 动态引用的 acceptance/ranking/train_entry.py 未入包。只修构建清单，补三份原始合成夹具，更新回归补充摘要|
|公开开发预演|runs/b1src 独立运行三次 -m acceptance.p201b_dry，根 runs/b1run/{a,b,c}；B 加 --fixture-paper|均 0。三个封印、三份开发报告及五个角色预算重算一致。主流程真实作业数、测量、技能裁决和摘要见预演报告|
|最终 B 全量|runs/b2src，共 47 个文件、608 项收集，四个互斥文件分组，runs/b2t1–b2t4|四组均 0；158+227+152+71=**608 通过 / 0 失败 / 0 跳过**，分别 546.21、481.80、465.26、344.68 秒|
|最终独立构建|源根、测试后 runs/b2src 和全新临时副本各用同一 PIN 核验；CLI 帮助和 11 个导入路径|均 0，192 项。三组各 97 个冻结文件与最终清单一致。源/配置漂移、额外文件、错误 PIN、覆盖、链接和未隔离启动负例包含在重建测试中|

分组为 test_p201*（含 B）、其余 test_p12–p20、acceptance/amazon/benchmark_p7/calibration/campaign/context/diagnostics/dynamics/evolution/harness/llm/memory/verification、其余 8 个文件。首版与最终版运行源码及驱动完全相同，只差构建入口与 P4 三个回归夹具；**没有以最终重建路径冒充原预演路径**。旧 P20 精确白名单测试仅适用于原树，未改断言，已在原树全量中覆盖。

### 离线独立重建与测试（不联网）

以下从开发仓根开始，每个非零码停止。新路径必须位于本地受信短路径且不存在。复核用外存 PIN，不从待验目录签发。全量测试只用受控夹具，真实 Test 不可挂载。旧版由对应原件及独立 PIN 回退，不在 B 树内改签。

~~~powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'; $env:PYTHONNOUSERSITE='1'; $env:PYTHONIOENCODING='utf-8'
$env:OMP_NUM_THREADS='1'; $env:CUDA_VISIBLE_DEVICES='-1'; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTEST_ADDOPTS=''; $env:PYTEST_PLUGINS=''; $env:GIT_OPTIONAL_LOCKS='0'
$env:HF_HUB_OFFLINE='1'; $env:TRANSFORMERS_OFFLINE='1'; $env:MLE_REC_API_KEY=$null; $env:DEEPSEEK_API_KEY=$null
$pin='8ac23c5458511e2eb88c46c2749a9f7a7f6b4e57db44751fd5b21d76d32eaed7'
$entry='acceptance/p201b_rc.py'; $m='docs/p201/candidate-b.json'
$base=Join-Path $PWD ('runs/b'+(New-Guid).ToString('N').Substring(0,6))
if(Test-Path $base){throw 'fresh root required'}
if((Get-FileHash $entry).Hash -ne '0a2df2d9a11292b7b4715007fe0ab70daa13f2e54be3309bc8028afd734bca2b'){throw 'entry'}
& $py -B -I $entry --manifest $m --pin $pin --rebuild "$base/src"
if($LASTEXITCODE){throw 'rebuild'}
Push-Location "$base/src"
try {
  & $py -B -I $entry --manifest $m --pin $pin
  if($LASTEXITCODE){throw 'pin'}
  & $py -B -m pytest -p no:cacheprovider -c pyproject.toml --confcutdir=. -q --basetemp="$base/t" --tb=short tests
  if($LASTEXITCODE){throw 'suite'}
  & $py -B -I $entry --manifest $m --pin $pin
  if($LASTEXITCODE){throw 'drift'}
} finally { Pop-Location }
~~~

### 公开数据预演复核（仅已获准开发数据）

另建干净公开输入目录 PUBLIC，严格按 docs/p20/public-baseline.md 的公开副本步骤核验已批准的 task.yaml（SHA-256 ee922144325347a06a3db23d29af6457a7c8a11b87cc0b907036adf9b550ad84）与 train.tsv / search.tsv / confirm.tsv 三份字节。只改任务的 source_dir、train_entrypoint、evaluation_entrypoint、training_config.train_file 指向本次副本或新 PUBLIC；公开 commitment.json 仅取 docs/p7/benchmark_manifest.json 的 primary.final.commitment。不运行原始数据准备器，不取得真实 Test 或其他分区。输入、输出均在扁平源码副本以外。进入核验过的副本后，每组单独执行，ROOT_A/B/C 为不存在的独占新根：

~~~text
python -B -m acceptance.p201b_dry LIVE-A ROOT_A --public PUBLIC
python -B -m acceptance.p201b_dry LIVE-B ROOT_B --public PUBLIC --fixture-paper
python -B -m acceptance.p201b_dry LIVE-C ROOT_C --public PUBLIC
~~~

真实资料缺口只能另获批准后补。若提供受信的仅本地实采快照，接口以 --corpus FILE --pin PIN --mapping FILE 替换 --fixture-paper；字段和引用要求见驱动 check_mapping 及 paper_evidence。不要直接执行采集命令或把脚本回复当成真实科研。至此停止。
