# P20.1-D5 · LIVE-C 研究空间第一步扩展

## 实验问题与范围

D4.2 真实主臂的同父候选数量为 3 → 2 → 1，且全部针对一个负采样指数。第三轮正确填写唯一的修改编号并不能证明 Agent 善于选择研究方向。该批已验证显式放弃技能归纳的路径，真实技能激活及复用仍缺证据。详见 [D4.2 真实报告](../p201d42/live_1224.md)。

本版把问题限定为一件事。在相同的 BPR-MF 基线、工具和预算下，Agent 能否基于已有证据，在不同干预方向之间做出可检验的选择。沿用工程中已有的 ablation.NUMERIC 与 sampling.DOMAIN。以下是我为第一次扩展采用的范围。固定学习率、优化器、评分函数、损失、数据和训练轮数，不开放任意 Python 修改。

|干预对象|固定编号及取值|基线|首轮可用编号|
|---|---|---|---|
|NEGATIVE_SAMPLING_EXPONENT|1 → −1.0，2 → 0.0，3 → 0.5，4 → 1.0|0.0|1、3、4|
|DIM，嵌入维度|5 → 16，6 → 32，7 → 64，8 → 96|32|5、7、8|
|INIT_STD，初始化标准差|9 → 0.01，10 → 0.03，11 → 0.05，12 → 0.1|0.1|9、10、11|

12 个编号中每个方向都去掉父模型的当前值。基线有有效负采样对比时，首轮可提交 9 个单变量干预之一，也能弃权。没有采样对比时不发放采样选项。同一父模型已尝试的动作不重复，剩余动作不重编号。发生晋升则以新父模型重算。连续弃权、资源耗尽和无选项仍可提前终止，六轮是上限。

## 调用链与保护

|环节|D5 行为|
|---|---|
|StudyRunner → 冻结与恢复|仅 p201-a 的 LIVE-C 可显式使用 `--research-space bpr-single-v1`。冻结 runtime、cycle_design 中的空间与编号表，装载时从受信源码重建比对。省略参数保留原有单方向逻辑。|
|Campaign → ResearchAgent → Provider|主臂与 A/B 采用相同的动作语法和研究空间，提示版本后缀 /d5。请求包含当前父模型设置、可选干预和现有工具，要求说明相对备选方案的研究依据，不推荐选哪个变量或值。只接受当轮可见的整数编号，外发层从白名单重建结构，严格匹配变量、数值类型、原值排除和目标。|
|Harness → Worker → Evaluation → Verification|每轮只提交一个候选。数值修改复用受控常量编辑，保留父模型的采样文件。修改采样时保留全部模型常量。按父快照重算预期文件摘要，检查实际设置、Git 谱系、训练和评价回执、权重张量及采样见证。保留原 G0–G4、Search / Confirm 分离、零重试和费用保护。|
|Memory → 技能归纳 → 独立验证|历史检索、反思和轨迹绑定实际变量及取值。R3 的归纳只允许使用 R1、R2，要求同一目标、配对方向及裁决一致。不同目标不拼为技能。R3 有测量时，模型仍可提出申请，资格不符时不发送归纳生成请求。合法弃权仍先做历史资格检查。主臂与 A/B 一致继承空间，只有 B 交付候选建议。独立验证、激活门槛和后续声明采用的核验不变。|

## 候选、复验与回退

- 当前开发 HEAD `94973339916f538021f1483510a8febf1cd19f0e`。由 [d5_build.py](../../ops/p201c/d5_build.py) 对固定 D4.2 基础 PIN `70f1765e599e7e464be736651ad25108a8216271189b462be75fce28649ccb15` 核验后独立重建，[D5 候选](../../runs/d5-b5dfee0ba5/source/) 的 PIN 为 `b5dfee0ba5da4723a3c1349fe95ed8c54eeda03ebcb63cd5680c62e4e95120c7`。
- 新增 [p201d5](../../p201d5/) 稀疏层，包含 study_runner.py、src/mle_rec/ 下的 ablation、context、deepseek、egress、harness、live_cycle、live_protocol、p7_integrity、paired_cycle、research_trace、workspace 模块，以及 tests/test_p201_provider.py 和 tests/test_p201_runtime.py。另新增构建器、[独立契约检查](../../ops/p201c/test_d5.py)、本文和 evidence.json。原开发入口、D4.2 及历史批次未写入。
- 新研究空间必须在独立候选的 freeze 阶段指定，不能在 run 或 resume 时临时切换。要复验旧版，请使用旧 PIN 和匹配协议的新运行根。禁止跨版本恢复、改写旧清单或复用启动授权。

以下是合并复验命令。实际分组使用相同参数和四个独立临时根。仅使用无凭据的 PowerShell 会话、合成输入及模拟模型，构建器安装离线审计钩子。两个运行时用例在正式 CLI 的 freeze 命令上增加 `--protocol p201-a --unit LIVE-C --simulate --research-space bpr-single-v1`。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTEST_ADDOPTS = ''
$env:PYTEST_PLUGINS = ''
& $py -I -B -S ops/p201c/test_d5.py -v
@'
from pathlib import Path
import sys, uuid
sys.path.insert(0,str(Path.cwd()/'ops/p201c'))
import d5_build
print(d5_build.build())
import pytest
tmp = d5_build.ROOT/'runs'/('t5'+uuid.uuid4().hex[:6])
assert not tmp.exists()
tests = ['tests/test_p201_'+n+'.py' for n in ('provider','cycle','protocol','budget','harness','papers')]
tests += ['tests/test_p201_runtime.py::test_'+n for n in
          ('d5_cycle', 'invalid_indexed_call_stays_paused', 'unknown_never_repeated[LIVE-C]')]
raise SystemExit(pytest.main(['-p','no:cacheprovider','-q','--tb=short','--basetemp',str(tmp),*tests]))
'@ | & $py -I -B -S -
```

## 本次执行与证据

|运行根或入口|内容|通过 / 失败 / 跳过|退出码|耗时秒|
|---|---|---|---|---|
|runs/u5b|六个 pytest 模块，含主臂、A、B 选择与拒绝契约|237 / 0 / 0|0|25.59|
|runs/u5a|test_d5_cycle[False]，跨方向|1 / 0 / 0|0|149.87|
|runs/u5c|test_d5_cycle[True]，同目标证据及独立验证|1 / 0 / 0|0|329.93|
|runs/u5d|默认 LIVE-C 非法编号与未知请求恢复保护|2 / 0 / 0|0|78.41|
|ops/p201c/test_d5.py|晋升后的合成父模型菜单、关闭回归、数值技能证据投影与拒绝|3 / 0 / 0|0|3.118|

合计 241 项 pytest 和 3 项独立 unittest。未跑全仓测试。两个预演都用合成数据、模拟模型、真实 CPU 训练及独立开发评价。模拟决策在测试代码中事先指定，不由测量结果筛选。合计 65 次模拟回包，真实模型 POST 0，费用 0 元。未读取凭据、真实推荐数据或真实 Test，未开启 GPU 或论文工具。

- [跨方向预演](../../runs/u5a/test_d5_cycle_False_0/report/development.json) 主臂 20 次模拟调用。R1 选择 DIM=16，参数量 1,312 → 656。R2 单独选择 INIT_STD=0.03，参数量仍为 1,312，初始张量变化。R3 单独选择采样指数 0.5。三轮均从原基线出发，每轮完成三个种子。R1 与 R2 目标不同，即使都得到 REJECTED，申请也被记为 INCOMPATIBLE_PAIRED_EVIDENCE，没有生成或验证技能。
- [独立验证预演](../../runs/u5c/test_d5_cycle_True_0/report/development.json) 主臂 21 次模拟调用，R1 和 R2 的同目标采样证据用于归纳，R3 修改 DIM，未计入支持样本。A、B 各 12 次模拟调用，分别尝试维度、初始化、维度。A 收到 0 次建议，B 收到 3 次。两臂净收益差为 0，PUBLISHED / REJECTED，未激活。数值方向的技能生成契约通过独立模拟检查，本次实际走完配对验证的候选来自采样方向。
- 两个主臂可提交数均为 9、8、7、6、6、6，R4–R6 是测试预设的连续弃权，结束原因为 CONSECUTIVE_UNINFORMATIVE。A、B 各为 9、8、7。合成批次无未结算、未知、超限记录。分别对两份 development.json、对应 sealed.json 和只读 SQLite 状态复核，按 live_cycle.available 重算各轮可选集合，并与实际注入及每次动作回执的索引摘要比对。结果见[脱敏证据](evidence.json)，SHA-256 为 `70c0ef9616dfef3c3cf761d5402fa047feceec6508743797c1a574020d481ce9`。

## 验收和后续准入

- **PASS**　D5 选择、单变量执行、历史检索、配对测量、归纳资格和条件式 A/B 已完成离线验证。旧模式保持显式隔离，未更改既有批次。
- **CONDITIONAL**　真实 Agent 的选题能力、从负结果提炼方法、技能激活和实际复用仍待检验。扩大方向后，R1、R2 选择不同目标将减少符合原归纳标准的机会。不能把这种资格不足计为 Agent 主动放弃或技能效果差。也不能通过奖励切换方向或要求重复一个方向来制造成功。
- **下批观察重点**　逐轮记录可用方向、是否主动查询历史、实际引用、选择相对备选方案的理由、预测与配对结果是否相符，以及反思是否影响后续选择。分别统计有资格、申请、生成、验证和采用次数。不能用单次模拟或与 D4.2 的非随机前后对比证明科研能力提升。
- **真实运行条件**　如获准实跑，需重新核价、核验受信启动器对 D5 新 PIN 和批次差异的绑定、复核隔离与预算，按新参数独立冻结并确认批次。D4.2 的一次性启动器不适用。本阶段停在离线验收。
