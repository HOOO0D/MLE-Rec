# P20.1-D5.1 / D5.2 离线交接

2026-12-25，北京时间。工程离线验收通过。未启动真实模型或新的真实科研批次。三组合成流程均使用单个 Research Agent、模拟模型回包、CPU 训练和独立开发评价。没有接入凭据、真实推荐数据或真实 Test。

## 版本和入口

[独立构建器](../../ops/p201c/d52_build.py) 校验 D5 源码 PIN `b5dfee0ba5da4723a3c1349fe95ed8c54eeda03ebcb63cd5680c62e4e95120c7`，叠加 [p201d52 稀疏源码](../../p201d52/)，生成[独立候选](../../runs/d52-64e2862dd3/source/)。新 PIN 为 `64e2862dd3fa26eff24015336f7481cbf18199687f21abb491ad795c14bbb940`。

仅新候选的 LIVE-C 在冻结时使用 `--research-space bpr-single-v1` 启用两项变更。cycle_design 使用 live-c-paired-v3，提示版本后缀 /d52，预算和轮次安排一同冻结。默认单方向模式保留原 R3 路径。旧候选、运行根、报告、启动器及原始门禁没有改写。不得跨版本恢复。

## D5.1 预测与反思核对

[审计实现](../../p201d52/src/mle_rec/live_cycle.py)从实际父模型和同种子 Search 测量计算每项差值，独立记录正增益、达标种子、均差、最终裁决，以及头尾召回和三项排序指标的上升、下降、持平、缺测种子。使用未舍入测量。没有从 Confirm 导出数值。因果机制一律记为 NOT_VERIFIABLE。

研究方向、干预、阈值和所需种子数均由 Agent 选择。提交前在 hypothesis.predicted_outcomes 首项声明主预测，D 和 S 代表十进制数，K 为合法种子数。

|规则|判断标准|
|---|---|
|NDCG@10 SEEDS_GE D K|至少 K 个同种子配对增益分别大于或等于 D|
|NDCG@10 MEAN_DELTA_GE D|配对增益的算术平均值大于或等于 D|
|NDCG@10 MEAN_GT S|本轮 Search NDCG@10 均值严格大于 S|

[外发投影](../../p201d52/src/mle_rec/egress.py)从白名单字段重算 feedback.prediction_audit，提供给当轮反思。[提示](../../p201d52/src/mle_rec/deepseek.py)要求在 INTERPRETATION 开头写 SUPPORTED、CONTRADICTED 或 INSUFFICIENT_EVIDENCE。[研究轨迹](../../p201d52/src/mle_rec/research_trace.py)独立重算，保留 reported 与 MATCH、MISMATCH 或 UNREPORTED。未按格式表达、阈值无效或配对不完整时不判定预测成败。没有改变 G0–G4、模型晋升、技能资格或自动重试行为。

局限在于自动核对仅覆盖首项规则和反思明确声明的结论。其余自然语言、证伪条件与具体因果叙述需要人工复核。模型在反思前已看到计算结果，两者一致只能证明它正确报告了结果，无法据此断言它独立完成了计算。集成用例中的旧式模拟反思未声明前缀，正确记为 UNREPORTED。专项测试单独覆盖一致与矛盾。

### 原 D5 真实记录回放

[回放程序](../../ops/p201c/d51_audit.py)将[历史脱敏证据](../p201d5/live_evidence_1224.json)绑定到 SHA-256，人工逐轮对照原始预测和证伪条件，将 R1–R5 编码为逐种子至少 0.001 且至少两个种子，R6 编码为均值严格超过 0.0671。逐种子差值与原回执完全相符。[详细结果](d51_audit.json)保留原主预测和规则，不回填历史记录。

|轮次|父模型|正增益种子|达标种子或实际均值|主预测|候选裁决|
|---|---|---|---|---|---|
|R1|R0|无|无|被否定|拒绝|
|R2|R0|42|无|被否定|拒绝|
|R3|R0|无|无|被否定|拒绝|
|R4|R0|42、43、44|44|被否定|晋升|
|R5|R4|42|42|被否定|拒绝|
|R6|R4|无|0.059502|被否定|拒绝|

- R2 头部召回仅 42、43 上升，44 下降，不能由正均差推断所有种子上升。
- R4 增益分别为 +0.000861、+0.000187、+0.002989。反思将 42 和 44 都算作达到 0.001，实际仅 44 达标。均差 +0.001346、三个种子正增益且通过 Confirm，原晋升有效。头部召回上升、尾部召回下降，不能确认缓解头部过拟合。

## D5.2 归纳时点

本次选择在 R3 和 R5 预注册机会，保留 R6 作为可能的后续使用轮次。最多一次真实生成调用、一个候选技能、一组独立 A/B。主臂 37 次、A/B 各 18 次、总计 73 次的调用上限保持不变。没有提高 Token、费用、CPU、墙钟或重试上限。

1. R3 只使用 R1、R2。明确放弃、证据不足或资格不符而没有发出生成请求，均保留 R5 机会。合法弃权先检查历史资格，技术失败和非法回复不能进入弃权路径。
2. R5 最多使用 R1–R4 的同批、同臂、已归档、非重复、完整配对证据，排除当前轮、未来轮、验证臂和隐藏记录。按干预目标、方向和裁决分组，至少两个一致样本。Agent 自选一组，支持记录按轮次升序引用，同目标其余记录必须列为反证。没有按得分挑选支持样本。
3. 生成调用一旦返回，包括返回空方法，都消耗唯一生成机会。R3 已消耗时 R5 报 GENERATION_USED。未知请求仍进入对账保护。窗口状态及公开选择逐项保存在 development.json 的 induction_windows 中。只看顶层 induction 会遗漏另一窗口。
4. 验证在实际生成边界执行，无生成时在最后窗口结算。StudyRunner、Harness、归档复核和报告从同一批的历史重建边界，跟踪截止轮次的来源摘要。只有 B 得到候选建议。独立训练种子 1042、1043，A/B 各三轮，仍要求净增益和晋升率同时改善并守住其他约束。成功才允许从下一轮激活。可用轮数不等同于实际复用。

## 独立候选验收

[脱敏验收摘要](offline_evidence.json)来自三份封存开发报告和本地预算账本，含批次与文件摘要。以下合计 111 次模拟回包，仅统计这三条最终集成路径。未结算、未知和超限均为 0。

|合成路径|R3|R5|模拟调用|独立验证|后续轮次|
|---|---|---|---:|---|---|
|[不兼容证据](../../runs/t524afe53/test_d5_cycle_False_0/report/development.json)|申请但资格不符|合法弃权，证据不符|20|未启动|R6|
|[早归纳](../../runs/t524afe53/test_d5_cycle_True_0/report/development.json)|用 R1、R2 生成|机会已耗用|45|PUBLISHED / REJECTED|R4–R6|
|[晚归纳](../../runs/t523cfd39/test_d52_late_cycle0/report/development.json)|主动放弃|合法弃权，用 R2、R3 生成|46|PUBLISHED / REJECTED|R6|

开发中还发现 Campaign 和 StudyRunner 保留原 R3 校验，已修正。首个晚归纳样例的两条合成记录方向相反，虽均被拒仍不兼容。最终正向流程测试沿用 D5 已有同方向合成夹具，固定移至 R2、R3，并保留反方向单测。模拟动作预先指定，无运行中试训择优。两条生成路径均未激活。该验证只证明流程和保护机制可执行，不能证明真实 Agent 会申请、生成或复用技能。

- 最终候选分组运行 239 + 3 项 pytest，全部通过。其中有跨方向、早归纳、晚归纳、非法动作暂停与未知请求不重发。另有 [12 项专项 unittest](../../ops/p201c/test_d52.py) 通过，包含历史回放、临界值、方向、缺测、反思冲突、R5 有测量时的外发投影、反证和预算。未跑全仓测试。
- R5 的完整 CPU 集成路径使用合法弃权。R5 有测量的场景覆盖到外发投影。未单独在 R5 每个持久化阶段注入中断，未在本轮得到真实技能激活或实际复用证据。

### 离线复验

在仓根执行，使用无凭据会话。构建器安装离线审计钩子，每次 pytest 使用新的临时根。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p201c/test_d52.py -v
& $py -I -B -S ops/p201c/d51_audit.py
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTEST_ADDOPTS = ''
$env:PYTEST_PLUGINS = ''
@'
import sys, uuid
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/'ops/p201c'))
import d52_build as b
print(b.build())
import pytest
tmp = b.ROOT/'runs'/('t52'+uuid.uuid4().hex[:6])
assert not tmp.exists()
tests = ['tests/test_p201_'+n+'.py' for n in ('provider','cycle','budget','protocol','harness','papers')]
tests += ['tests/test_p201_runtime.py::test_'+n for n in
          ('d5_cycle','d52_late_cycle','invalid_indexed_call_stays_paused','unknown_never_repeated[LIVE-C]')]
raise SystemExit(pytest.main(['-p','no:cacheprovider','-q','--tb=short','--basetemp',str(tmp),*tests]))
'@ | & $py -I -B -S -
```

下一阶段如需真实验证，先核准执行日模型、费率、隔离和启动器与新 PIN 的绑定，重新冻结独立批次，取得真实运行授权。本阶段新增付费请求 0 次，费用 0 元。
