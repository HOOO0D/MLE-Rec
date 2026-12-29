# P20.1-D1｜科研交互协议稳定性（离线）

范围：单 Research Agent，真实历史请求的本地契约回放、合成数据、模拟模型回包、CPU 集成。没有执行真实 API、付费、论文采集、真实 Test、真实批次恢复或新一轮真实实验。D1 不做 D2 的记忆/反馈实验，不判断科研收益。

## 版本及边界

- 检查工作树时 HEAD 为 f548b60ddf803e075b90db3259638730b49c8494。指定解释器 Python 3.11.17，pytest 9.1.1，Torch 2.14.1+cu126（仅 CPU）。
- CV4 基座：runs/cd-0721bc2c43/source，PIN 0721bc2c4366c51e28e1d97503acfdf0f5e2d87a7246071c1a21e0225b5d4f77。
- [D1 重建器](../../ops/p201c/d1_build.py) 先验证 CV4，再按白名单叠加 [D1 版本层](../../p201d1)。最终独立候选 runs/d1-8664366f52/source，PIN 8664366f523d94b1a0ade5baa788675d854644d4cf452d7b61bab452cc1af33f。它是源码摘要，不是付费批次批准摘要。原启动器未切换。
- 文件清单相对 CV4 仅变更 src/mle_rec 下 deepseek.py、egress.py、live_cycle.py、research_trace.py 和 tests 下 test_p201_provider.py、test_p201_runtime.py。未修改预算、模型配置、工具权限、Gate、Search/Confirm、采样域、Worker 或 Memory。回退时使用原候选另建**离线**运行根，禁止跨版本恢复、重签或复用历史批次。

## 契约审计

原先提交需要在外层和内层照抄同一组长 ID，工具还要复制被操作的 ID。工具名、动作回执、可引用的测量、实验标识和技能版本不能互换；查询成功不代表查询回执本身是实验测量。CV4 已提供失败分类，不能由分类反推丢失的原始回复。

D1 的 LIVE-C 主臂与验证 A/B 在 cycle_design.action_format 绑定 live-c-refs-v1。仅改变动作消息格式。LIVE-A 仍使用原提案编号；LIVE-B 仍使用原论文契约。两者不接收 D1 短格式。反思和技能归纳的编号空间各自独立。

1. [egress](../../p201d1/src/mle_rec/egress.py) 从**当前已投影的公开视图**重建 action_index；1 为 Champion，其余按规范 ID 排序。输入自带的编号表没有授权作用。工具菜单仍由当前步骤决定。编号只在当次请求内解释，不能跨轮保存；不同请求可能复用同一数字，不是持久证据标识。
2. [Provider](../../p201d1/src/mle_rec/deepseek.py) 提示只要求四个外层字段：name、purpose、parameters、refs。refs 是有序、非空、互异的整数编号；布尔、浮点、混合、重复和越界均拒绝。示例不指定研究方案。短格式与旧格式通过不同字段显式区分；无 refs 的旧客户端仍须满足完整 evidence_ids 契约，不尝试猜测或修补坏回复。
3. 提交时只写一次 refs，必须引用父模型，且只能使用 submit_refs 允许的证据。空工具回执可以说明信息不足，不可作为提交测量。短格式禁止另写内层 evidence_ids；本地只将同一组引用按原顺序展开至两处，旧长格式仍严格要求两处一致。具体假设、改动、预测、实验计划、相关实验和技能采纳声明仍由模型明确给出。
4. diagnose / compare / history 的 parameters.id 是明确选定且必须列入 refs 的目标；前两者只允许父模型或当前检索到的同域实验，history 不允许直接指向 Champion。memory / skills 仍只接受非空 query；abstain 仍须给出明确的公开目的和空参数。工具参数、合法改动、技能可见性、空观察、外发内容及大小限制继续由原验证链复核。
5. StudyRunner → v15 → Harness → actions.advance → campaign.invoke → live_budget.invoke 先持久化预留，ResearchAgent.act → DeepSeek 在公开回复校验之后、结果缓存之前解析并预检。Harness 再按实际任务校验、排除重复工具、限制单提交，随后 Worker → 独立评价 → G0–G4 及 Memory 按原路径工作。没有第二次模型请求、候选修补、自动重试或额外工具权限。
6. [research_trace](../../p201d1/src/mle_rec/research_trace.py) 从逐步 visible 重算编号表摘要，逆向还原短回复核验 reply_sha256，规范长 ID 动作另验 result_sha256、操作键、动作签收和提交绑定。无效回复不持久化原文；只保留固定错误码。旧格式仍走原始摘要检查。已知无效响应有 usage 时按原规则计量并暂停；未知响应占用完整预留，不能凭恢复动作重新发送。

## 历史回放（非原响应重试）

[只读回放](../../ops/p201c/d1_replay.py) 为两份已暂停的归档限定源码、批次、SQLite 摘要。校验候选时仅在离线保护下检查依赖和 Git 版本；回放阶段拒绝子进程与套接字。逐步还原本地动作输入、核对长度及摘要，再用每一版原始投影和提示核对出站请求长度及散列。D1 再验证可见证据、菜单和合法改动不扩大。历史 SQLite 打开方式为 mode=ro&immutable=1，前后摘要一致。

| 历史批次 | 已核原请求 | 有效动作等价转换 | 失败位置 | 格式通过/拒绝的合成例 | 备注 |
|---|---:|---:|---|---:|---|
| CV2 / cv-13f464f60d | 3 | 2 | R1 步骤 3，CONTENT_DUPLICATE_KEY | 8 / 12 | 3 个可见 ID，2 个可作提交证据；其中一个合法格式的 diagnose 与此前目标重复，不可再次执行 |
| CV3 / cw-2a41e43ed8 | 9 | 6 | R3 步骤 1，CONTRACT | 6 / 11 | 仅父模型可引用，唯一剩余的采样改动仍须显式选择，不能代选 |

原请求共 10 个动作、2 个反思。8 个历史有效动作包括 2 个实际提交，均能经旧格式预检及短格式往返，恢复后的规范对象摘要与原始一致。合成例包含各个可选改动的结构夹具，未执行任何历史候选；23 个反例按预期拒绝。重复查询判断另按同轮已用工具及参数摘要核对，不把格式通过等同于实际执行。两次被拒的原回复未存，**不能确定重复的键、第二批失败字段或声称新格式能修复原回复**。

10 个动作请求的完整编码合计 76,049 → 73,369 字节；8 个有效动作以相同紧凑 JSON 编码合计 7,275 → 6,873 字节。请求使用历史线上配置在本地计算，不分派。数值不是原始回复文本长度、真实 Token 节省或模型表现。

## 复现

仅在指定工作区的无凭据、无服务覆盖变量的独立 PowerShell 进程执行；不用根目录 CLI，不加载 .env。pytest 的完整验收目录须为从未使用的短路径，保留历史证据，不复用现有目录。

~~~powershell
$ErrorActionPreference = 'Stop'
Set-Location 'E:\AI\MLE-Rec'
$py = 'E:\AI\envs\torch-learning\python.exe'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; $env:PYTEST_ADDOPTS=''; $env:PYTEST_PLUGINS=''
$env:OMP_NUM_THREADS='1'; $env:CUDA_VISIBLE_DEVICES='-1'
$env:HF_HUB_OFFLINE='1'; $env:TRANSFORMERS_OFFLINE='1'; $env:GIT_OPTIONAL_LOCKS='0'
$pin = & $py -I -B -S ops\p201c\d1_build.py
if ($LASTEXITCODE -or $pin -ne '8664366f523d94b1a0ade5baa788675d854644d4cf452d7b61bab452cc1af33f') {throw 'D1 drift'}
& $py -I -B -S ops\p201c\d1_replay.py
if ($LASTEXITCODE) {throw 'replay failed'}
$out = Join-Path $PWD ('runs/d' + [guid]::NewGuid().ToString('N').Substring(0,5))
if (Test-Path $out) {throw 'use a new root'}
Push-Location runs/d1-8664366f52/source
try {
  $env:PYTHONPATH='src'
  & $py -B -m pytest -q -p no:cacheprovider --confcutdir=. -c pyproject.toml --tb=short tests/test_p201_provider.py tests/test_p201_cycle.py tests/test_p201_runtime.py tests/test_p201_budget.py tests/test_p201_harness.py tests/test_p201_protocol.py tests/test_p201_papers.py --basetemp=$out
  if ($LASTEXITCODE) {throw 'D1 regression failed'}
} finally {Pop-Location}
~~~

CV4 复核用 cycle_diagnostics_build.py 和 runs/cd-0721bc2c43/source。上述 pytest 的测试选择改为 'tests/test_p201_runtime.py::test_simulated_cli[LIVE-C]' tests/test_p201_runtime.py::test_unknown_never_repeated tests/test_p201_cycle.py tests/test_p201_provider.py tests/test_p201_budget.py；同样使用独立新短路径。

## 实跑结果与准入

| 验收 | 结论 | 证据 |
|---|---|---|
| CV4 原版完整 LIVE-C、周期、Provider、预算与未知请求 | PASS | `runs/d1cv4`，退出 0；133 通过 / 0 失败 / 0 跳过，334.82 秒。主流程及验证两臂均完成，37 次模拟调用，0 笔未结算 |
| D1 七组完整回归 | PASS | `runs/d1ok`，退出 0；196 通过 / 0 失败 / 0 跳过，633.60 秒。与 CV4 有重叠，计数不相加 |
| 历史失败上下文离线覆盖 | PASS | `d1_replay.py` 退出 0；12 份原请求匹配，8 个已验收动作等价，合成结果见上表 |
| 预算、异常与恢复 | PASS | 正常模拟流程各操作键在角色及轮次内唯一。LIVE-A、LIVE-C 各注入一次未知请求，分别尝试两次恢复，回调仍各仅一次，保留一笔 UNKNOWN、账本阻塞。另一个 LIVE-C 越界编号测试在已预留后分派一次，计量 100 个模拟 Token，ACTION_REF_UNKNOWN，未执行候选，恢复两次仍暂停 |
| 真实 LLM 连续决策稳定性 | CONDITIONAL | 尚未重新进行真实模型试验。模型是否遵循新格式及原先缺失的错误字段均不能从离线结果推出。无真实技能有效性或策略改进结论 |

最终 D1 三份独立合成报告，路径 `runs/d1ok/test_simulated_cli_LIVE_{A,B,C}_0/report/development.json`：

| 单元 | 模拟回调 | 报告 SHA-256 |
|---|---:|---|
| LIVE-A | 8 | `2a9574ea99b9ce7ca574f2be9aa7b4219aa146d7f22cc987716a043d026f9e7e` |
| LIVE-B（本地论文夹具） | 21 | `51e0bf611685ecdd740f3005d98d9ecea4b0a63232a8e3745da0bd9ba70b0854` |
| LIVE-C | 37 | `5c62749eae791e284d99815e26508310a1692976aff7acda0bc6e8d3a0099256` |

三组均已封存，正常账本均 `live=false`、0 未决、0 超限。A/B 无短编号动作。C 主流程 13 次、验证 A/B 各 12 次，计 27 个短格式动作、9 次反思、1 次归纳。主流程与各验证分支分别三轮；主流程种子 42/43/44，子臂 1042/1043。主流程 R3 进入三种子 Confirm。B 三轮均交付建议，最终技能 REJECTED，事务 PUBLISHED，主流程 SEARCH_SPACE_EXHAUSTED。技能未激活不是协议失败。断点覆盖动作落盘、归纳落盘、预留、A 完成、B 运行中、裁决、激活事务；保留了所有原断言，另检查回包、索引表和规范结果摘要篡改拒绝。上述为合成数据、真实本机 CPU 作业和模拟回包，不计入历史付费实验。

**复现限制**：此前在深层会话临时目录执行 CV4（90 通过 / 1 失败）、D1（159 / 3、193 / 3）均退出 1，Git 在候选目录报 `Filename too long`，触发连续失败保护。临时盘符尝试（195 / 1）也退出 1，子臂基线 Git 路径仍超限，无法触发 B 运行中断点。该问题按项目要求使用仓内全新短路径保存完整集成证据解决，未放宽断点、计数、门禁或修改系统 Git 配置。初次回放预检的禁子进程钩子误拦清单核对 `git --version`，调整为先离线核清单再禁止派生，未跳过完整性检查。

**阶段停止**：本阶段真实模型 POST 0，付费 0 元，无新增真实批次。后续可以在 D1 独立候选上做 D2 只读反馈审计。任何真实试验需另行授权、核验执行日模型价格、数据外发、环境与费用限制、独立冻结、批次确认和受信启动器绑定；旧两批保持暂停，不在 D1 恢复。
