# P20.1-D5.4 反思响应可靠性

## 结果与范围

只做离线工程验收。开发 HEAD `7bc241bfcefe7c1bcbbb5a87a6d8842ce1848541`，Python 3.11.17。承接 [D5.3.1 的真实中断](../p201d531/live_1225.md)，原 D5.3、D5.3.1 批次保留暂停。未执行凭据检查、付费实验、论文访问或真实 Test。合成 CPU 实验和历史上下文回放均在离线钩子下运行。

[构建器](../../ops/p201c/d54_build.py) 以 D5.3.1b 独立候选 `840402642b6c6fd6d7dd1955e3f809bb47ef19f6978733f7d3272ec0b097e4d8` 为基底，按清单仅覆盖七个模块和合成运行测试。新候选 [独立树](../../runs/d54-4ec987f599/source/) 的 PIN 为 `4ec987f599ec4e11ab9c8b9a7eb8a846b7330b3236086ee1b57406d4c8df3034`。历史批次应继续使用原 PIN 复核，不得在旧数据库上切换协议。

## 调用链和边界

StudyRunner 通过 v15、Harness、Campaign 和 ResearchAgent 调用 DeepSeek。原 live_budget 每轮只预留一次反思，故采用**一次回包，四项独立校验和审计，一次事务提交**。四项共享上下文和同一模型输出，不能当作四次独立模型判断。预算仍由 Harness 预留和结算。主流程 37 次，条件式验证臂各 18 次，全局上限 73 次、6,353,920 Token、14.501888 元，自动重试零次。不会增加补问、自动修复或替代模型。

仅适用 LIVE-C 的 bpr-single-v1。批次绑定 component-assessment-v2，反思请求版本 /d54。旧版 LIVE-A、LIVE-B 和非扩展协议保留原入口。原 Worker、Search/Confirm、G0–G4、Memory、技能证据、A/B 与激活阈值不变。

|审计项|模型提交的顶层字段|无效时的处理|
|---|---|---|
|实验反思|OBSERVED_FACT、INTERPRETATION、HYPOTHESIS、INCONCLUSIVE|核心字段、引用、弃权历史覆盖不合规时暂停|
|主预测判定|prediction_verdict|无效时记录错误，判定留空，匹配状态 UNREPORTED，不从正文推断|
|负结果适用性|negative_scope、negative_reason|仅丢弃无效的一组，不虚构适用范围|
|技能归纳选择|induction_choice、induction_reason|仅丢弃无效的一组，不代填拒绝或证据不足|

[外发视图](../../p201d54/src/mle_rec/egress.py)重新计算适用条件。[Provider](../../p201d54/src/mle_rec/deepseek.py)按当轮条件生成扁平 JSON 模板，不给科研答案。[契约](../../p201d54/src/mle_rec/context.py)和 [ResearchAgent](../../p201d54/src/mle_rec/agent.py)将合法分组还原为原有内部结构。没有主张的主动弃权不要求预测判定，仍须引用全部指定历史 Search。没有历史负结果时不要求范围判断。只有被授权的归纳窗口才能给出技能选择。范围和选择的理由各为 8–360 个字符。

只有主流程的已知判断字段局部缺失、类型、枚举或理由长度问题可标记 PARTIAL。底层回执 OK 表示核心契约和结算通过，完整率须另读 reflection_audit。各分项有 VALID、INVALID 或 NOT_APPLICABLE 状态，合规项保存摘要，非法项只保存固定错误码。部分回包的 reply_binding 为 ACCEPTED_FIELDS_ONLY，reply_sha256 仅覆盖合规字段。无效原文不保存，后续只能核验已接受字段及错误分类绑定，不能恢复被丢弃的值。

出现部分错误时，即使保留的合法选择为 REQUEST_INDUCTION，也不产生 request_skill，不消耗唯一生成机会。报告窗口显示 INCOMPLETE_ASSESSMENT。后续窗口依旧必须独立满足原先条件。A/B 验证臂不接受部分反思。未知字段、越权、无效 JSON、引用错误、非公开内容、超限、无法结算和未知付费请求仍停止。没有无条件的六轮完成保证。

[回放验证](../../p201d54/src/mle_rec/live_cycle.py)核验上下文、请求体、合法投影和分项适用性。[研究轨迹](../../p201d54/src/mle_rec/research_trace.py)复核账本与结果缓存，绑定分项状态、摘要和 Memory 归档。[开发报告](../../p201d54/src/mle_rec/v15_report.py)分列各轮反思状态及归纳窗口。没有反思请求的轮次不计作成功或失败的反思。

## 本次离线结果

[故障恢复测试](../../p201d54/tests/test_p201_runtime.py)在真实 CLI、SQLite 和 CPU 作业路径中使用合成数据及模拟传输。注入的错误、干预和判断均由夹具预设，不能解释为模型自主行为。完整证据见 [offline_evidence.json](offline_evidence.json)。

- [局部失败及恢复](../../runs/t54a12c43/test_d54_partial_resume0/report/development.json) 共 46 次模拟请求。R1 缺 prediction_verdict，主张和测量保留。R2 成功调用 memory 和 history 获取 R1 的测量及未解决问题。R3 提交非法 negative_scope 和合法归纳请求，保留预测判定与请求意图，拒绝激活归纳权限。故意在 R3 原子结算后中断，恢复时仅取缓存。该反思共调用一次。
- R5 合法弃权后使用先前证据归纳，唯一一次生成在 R5，A/B 完整执行并发布 REJECTED 裁决。R6 完成，主流程共三轮正式候选、三轮弃权。全部七条主流程记录含基线均与 Memory 归档一致。四次主流程反思中两次完整、两次部分有效，无无效值进入归档。两臂共六次完整反思。已测试篡改分项状态遭拒。
- [两次历史上下文回放](../../ops/p201c/d54_replay.py)以只读方式校验旧批次、脱敏证据和原反思上下文。对 D5.3 R4 合成判定缺失，对 D5.3.1 R3 合成非法范围，两次均保留核心反思并拒绝生成权限，合法对照均完整。历史无效回复没有留存，不能推断当时实际错值。

|合成对照|模拟请求|第 3 轮|第 5 轮|最终裁决|
|---|---:|---|---|---|
|[错误注入与恢复](../../runs/t54a12c43/test_d54_partial_resume0/report/development.json)|46|分项不完整|生成候选|拒绝技能|
|[不满足配对资格](../../runs/t54a12c43/test_d5_cycle_False_0/report/development.json)|20|配对不合格|配对不合格|无候选|
|[提前申请](../../runs/t54a12c43/test_d5_cycle_True_0/report/development.json)|45|生成候选|生成额度已用|拒绝技能|
|[延后申请](../../runs/t54a12c43/test_d52_late_cycle0/report/development.json)|46|主动放弃|生成候选|拒绝技能|

四组共 157 次模拟请求，均封存，未结算、未知与超限均为零。四组主流程的 28 条 Memory 记录均复核通过。合成对照的拒绝不支持对真实技能收益作结论。

本次 pytest 243 通过，0 失败，0 跳过，1039.33 秒，退出码 0。[专项用例](../../ops/p201c/test_d54.py) 7 项通过，0 失败，0 跳过，退出码 0。独立回放校验通过，offline_evidence.json 的 SHA-256 为 `2180fc24f71deab7ee1d0b000186e3fadf258ae7cee82453f5b0fc9a3f9a55fb`。

## 离线复现

在仓库根目录运行，使用无凭据环境。回放脚本最后一个参数使用本次或新生成的测试目录名。复核只读旧证据和合成测试目录，不启动模型。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p201c/d54_build.py
& $py -I -B -S ops/p201c/test_d54.py -v
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTEST_ADDOPTS = ''
$env:PYTEST_PLUGINS = ''
@'
import sys, uuid
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'ops/p201c'))
import d54_build as b
print(b.build())
import pytest
tmp = b.ROOT/'runs'/('t54'+uuid.uuid4().hex[:6])
assert not tmp.exists()
print(tmp)
tests = ['tests/test_p201_runtime.py::test_d54_partial_resume']
tests += ['tests/test_p201_'+n+'.py' for n in ('provider','cycle','budget','protocol','harness','papers')]
tests += ['tests/test_p201_runtime.py::test_'+n for n in
          ('d5_cycle','d52_late_cycle','invalid_indexed_call_stays_paused','unknown_never_repeated[LIVE-C]')]
raise SystemExit(pytest.main(['-p','no:cacheprovider','-q','--tb=short','--basetemp',str(tmp),*tests]))
'@ | & $py -I -B -S -
& $py -I -B -S ops/p201c/d54_replay.py t54a12c43
```

## 验收和限制

- 工程实现、冻结候选、部分有效的反思归档、预算与无重发恢复、原验证标准保持均为 PASS。合成测试为零真实请求，零费用。合成账本中的 Token 和费用只检验计量。
- 真实响应可靠性及策略改善为 CONDITIONAL。本阶段没有真实 D5.4 批次，没有真实模型对新提示的服从率数据。错误分项无法重建，也不会成为 Agent 的负面科研判断。局部错误仅在主流程的已定义边界内隔离。
- 后续若开展真实实验，需核对执行日价格和运行环境、为上述 PIN 更新独立启动器的批次差异检查，在新目录冻结并取得运行授权。旧批次启动器和审批不能沿用。建议分别统计核心反思合规率、各判断项合规率、部分有效率、因技术问题未执行的归纳窗口及合规的主动拒绝。不得把协议失败统计为科研失败。

