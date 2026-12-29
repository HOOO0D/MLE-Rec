# P20.1-D4.1 · LIVE-C 采样选择与反思证据

本阶段只修改独立候选并做离线验证。真实 D4 的[第 11 次回执](../p201d4/live_1224.md)仍为 SAMPLER_VALUE，无法从它反推失败值。D4.1 的动作编号与细分错误码只适用于新版本，禁止以新契约重签旧请求或续跑旧批次。

## 实现与范围

- [构建入口](../../ops/p201c/d41_build.py) 核验 D4 候选 `d699ea36c1baf7566aed2489163bb3fceda75d713435b8bb381dea9b27411ed9`，叠加 [p201d41](../../p201d41/) 内四个生产模块与三个测试文件。独立候选为 [runs/d41-b850a81aa7/source](../../runs/d41-b850a81aa7/source/)，清单 PIN `b850a81aa7cc8af01c22b5dbd8e6cf57f30ce7db71ca06466bb3e3412b373b5a`。根目录旧入口和 D4 源码未改动。
- 仅该候选的 LIVE-C 主臂和 A/B 臂使用 `live-c-refs-v2`、`paired-feedback-v2`。动作和反思的提示版本增加 `/d4.1`。版本写入冻结协议。回退需选择匹配的旧候选与独立运行根。
- StudyRunner 经 v15、Campaign 和 Harness 的动作循环，由 ResearchAgent 调用 DeepSeek Provider。[egress.py](../../p201d41/src/mle_rec/egress.py) 仅对 Harness 已过滤的 legal_changes 建立 change_index。编号为冻结 sampling.DOMAIN 的一基位置，不随排序、删项或角色改变。公开索引只显示当轮可选项。动作仍需明确说明假设、预测、证伪条件、实验计划、新颖性和证据。
- [deepseek.py](../../p201d41/src/mle_rec/deepseek.py) 要求提交用 parameters.change_id 选择一个整数编号，顶层 refs 单独选择证据。拒绝旧版直接编辑、混合格式和隐式类型转换。即使只剩一个选项也不代选，允许有依据的 abstain。Provider 按当次索引还原完整修改，再走原提案校验与 Harness 复核。响应无效仍暂停，自动重试为零。
- [research_trace.py](../../p201d41/src/mle_rec/research_trace.py) 根据本轮注入的合法集合、每步可见证据和操作缓存重建编号回复，核验菜单、原回复及还原结果的摘要。[live_cycle.py](../../p201d41/src/mle_rec/live_cycle.py) 在提交归档时再从请求上下文核对菜单及修改。Worker 训练、独立评价、G0–G4、Memory 归档、技能归纳资格、验证种子和激活阈值沿用 D4。
- 反思的 feedback.current 与边界时的 feedback.prior 增加 paired_diagnostics。按负样本频次、梯度 L2、头尾召回、活跃及较低活跃两组指标列出父子都有观测的种子。只从已正选的 Search 数据重算，零有效，缺失不补零。提示要求核对逐种子测量和已记录裁决。未扩大可见数据或指定科研策略。

## 拒绝诊断

|错误码|含义|
|---|---|
|CHANGE_ID_REQUIRED / SAMPLER_AMBIGUOUS|缺少编号或仍用原始修改 / 两套表示同时提交|
|CHANGE_ID_TYPE / CHANGE_ID_DOMAIN|编号非严格整数 / 编号超出冻结域|
|SAMPLER_VALUE_TYPE / SAMPLER_VALUE_DOMAIN|旧式原值类型不符 / 数字超出允许域|
|SAMPLER_UNCHANGED|选中父值|
|SAMPLER_UNAVAILABLE|域内非父值已被当前菜单排除，现协议下为同父重复选项|
|CHANGE_INDEX_DRIFT|菜单与本次合法集合或选中结果的绑定不一致|

这些错误不计为模型性能失败。回执保存固定代码及既有脱敏计量，不保存无效回复原文。

## 复核

[历史投影](../../ops/p201c/d41_replay.py) 对固定 SHA-256 的 D4 主库使用只读不可变连接。R1、R2 历史提交可以通过新版编号无损还原。两轮各六类诊断均有三个配对种子，反思请求分别为 9,510、9,547 字节。R3 第 11 次请求的上下文投影为 12,228 字节，菜单仅余编号 4。两个合成选择通过，六个非法选择按预期拒绝。数据库摘要前后一致。合成样例不代表真实 Agent 作出了选择。

### 离线复现

在工作区根目录无凭据的 PowerShell 中执行。构建器拒绝环境凭据冲突，禁用网络和 GPU。使用新建临时目录，需本机已有 D4 独立候选和上述历史库。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
& $py -I -B -S ops/p201c/d41_build.py
& $py -I -B -S ops/p201c/d41_replay.py
@'
import sys, uuid
from pathlib import Path
sys.path.insert(0, str(Path.cwd()/'ops/p201c'))
import d41_build
print(d41_build.build())
import pytest
tmp = d41_build.ROOT / 'runs' / ('q' + uuid.uuid4().hex[:7])
assert not tmp.exists()
tests = ['tests/test_p201_' + n + '.py' for n in ('provider','cycle','protocol','budget','harness','papers')]
tests += ['tests/test_p201_runtime.py::' + n for n in (
    'test_simulated_cli[LIVE-C]', 'test_invalid_indexed_call_stays_paused', 'test_unknown_never_repeated[LIVE-C]')]
raise SystemExit(pytest.main(['-p','no:cacheprovider','-q','--tb=short','--basetemp',str(tmp)] + tests))
'@ | & $py -I -B -S -
```

## 验收记录

|项目|结果|证据与边界|
|---|---|---|
|构建与历史投影|PASS|上方构建与投影命令均退出 0。D4 旧批仍然暂停。|
|动作、反馈、协议和预算|PASS|最终 PIN 在 runs/q41de5 执行 provider、cycle、protocol、budget 共 198 通过、0 失败、0 跳过，退出 0。|
|Harness、Worker、论文工具边界|PASS|最终 PIN 在 runs/q41ea3 执行 harness、papers 共 26 通过、0 失败、0 跳过，退出 0。使用合成夹具，未采集论文。|
|离线技能链路|PASS|[开发报告](../../runs/q41bc2/test_simulated_cli_LIVE_C_0/report/development.json) 与 [脱敏复核](evidence.json)。合成数据、真实 CPU 训练与独立评价、模拟模型。|
|实际模型遵循程度和科研收益|CONDITIONAL|本阶段无真实回包，尚不能证明真实 Agent 对动作或诊断的使用得到改善。|
|旧批继续运行|BLOCKED|旧批已消耗启动许可且含无效回执，不能恢复、补发或替换失败记录。|

上方测试命令为合并复现方式。实际分组使用相同解释器、隔离参数和 pytest 参数，分别指定所列文件与独立临时根。调试过程保留如下。

1. runs/q41a9c 的初版回归为 166 通过、1 失败、7 个准备错误，退出 1。手工构造的 LIVE-C 归档缺少 v2 编号和回执，已修改测试样例以生成双索引绑定。
2. runs/q41bc2 的四组回归及三个运行时测试在 PIN `54cf078b1728d430ad297be86df401c40a3037d6e07d32b91f77848bff46a12e` 上执行，200 通过、1 失败、0 跳过，退出 1，耗时 436.45 秒。三个运行时用例全部通过，包括完整主臂与 A/B、无效响应暂停、结果未知禁止重发。单独定位 runs/q41c4d 为 9 通过、1 失败，退出 1。验证臂的独立弃权样例仍用旧 evidence_ids，已改为 refs。没有放宽生产校验。
3. 最终 PIN 与预演 PIN 逐文件核对 139 项，仅 tests/test_p201_cycle.py 的上述弃权样例不同。最终 PIN 对原预演库重新执行 research_trace.check_calls，并从提交上下文重建请求，核对菜单、实际修改和回复摘要。未重复训练。三个运行时用例的结果与最终 PIN 的 224 项结果分列，未跑全仓测试。

主臂 15 次模拟请求，验证 A、B 各 12 次。训练种子分别为主臂 42、43、44，验证 1042、1043。模拟决策申请归纳，生成候选。A 未收到技能，B 三轮提交时均收到，未声明采用。三轮选择和两臂测量一致，净收益与晋升率差值均为 0。事务 PUBLISHED，裁决 REJECTED，未激活。主臂以 SEARCH_SPACE_EXHAUSTED 正常停止。覆盖动作、归纳、预留、A 完成、B 运行中、裁决和激活事务恢复。正常预演未决、未知和超限均为 0。

脱敏复核 SHA-256 为 `a26133639cad39bbd55adde40c4c191436570639831f3f8ae191a23626689c76`。真实 POST 0，费用 0 元。未读取凭据、使用 GPU、访问真实 Test、修改门禁或新建真实批次。下一次真实运行须按执行日核价，用新候选独立冻结并确认批次。重点观察合法提交率、反思是否识别实际交付的配对测量、达到第三轮边界后的自主技能选择。不得用模拟结果代替真实行为。
