# P22 工程验收与复现

2026-12-27。工程范围和测量口径见 [protocol.md](protocol.md)。原始工程、P7 基准、D5.4 和两个运行副本均独立保留。没有 Git 提交、推送或发布。 

## 两个候选

|项目|P22 首版|P22.3b 修订版|
|---|---|---|
|构建入口|[p22_build.py](../../ops/p201c/p22_build.py)|[p22b_build.py](../../ops/p201c/p22b_build.py)|
|独立源码|runs/p22-a677b3cb79/source|runs/p22b-3b2ec0f8ba/source|
|完整候选 PIN|`a677b3cb79f6a922c05d362add26ff2979e3a996e13eff95412cdcf1d403488b`|`3b2ec0f8ba785c6733e2b0020b69e8f4a921b1e57145f1d36ae77f0875fe6e8b`|
|真实根目录|`runs/j22-a677b3cb79`|`runs/j22b-3b2ec0f8ba`|
|批次 SHA-256|`4fe7508a1c1548acdb727ac7de3774f5e10ffd1ca1a02bdc2446d8d21c4398a8`|`13d1312f6d5fe7cbacdf7d38cba651004bd31a79f3227440d36037196bf8fb16`|
|一次性启动器 SHA-256|`7c787c97a7c825da15e5a07c33ccc176b89ec9e940643e265d52c3d196901d55`|`5bdd883195b4fb07597184184ae73aede204381e498e883fcfc62cb05671095b`|

在工作区运行以下离线命令，先复核基版，再以该基版为输入核验修订版。这两个入口只负责构建和校验。真实启动器限于本地各自运行根内的 launch.py，显式绑定阶段、日期和批次，创建 start.used 后不可二次启动。原入口和历史清单不做原位升级。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p201c/p22_build.py
& $py -I -B -S ops/p201c/p22b_build.py
```

## 链路

- StudyRunner 由独立副本的 study_runner.py 选择 bpr-design-v2。live_protocol 与 live_cycle 将设计语法、预算、分组、反思和归纳窗口冻结。Campaign 经 Harness、actions、ResearchAgent 调用 DeepSeek。egress 仅投影受控语法、设置、汇总证据和可用工具。动作编号、可用设计、主动弃权同属一次终局决策。
- ablation、context、workspace、sampling 核验单项修改、父代继承、资源、制品和语法。adapters 向独立 worker 传递已绑定的任务。probe 对照独立损失公式并核对评分。评价按同一制品还原评分。Verification 的 Search/Confirm 判定和 G0–G4 阈值保留。动作记录、反思、Memory、learned 和 research_trace 绑定每轮变更及最终证据，重建时校验响应摘要。
- 首批在 R2 收到 TARGET_COMPONENT。命中该分支时，Harness 已解析动作，但假设目标名与动作不一致。在保留响应脱敏规则的前提下无法还原具体值。没有接受、训练或自动修复这一轮提交。[首批脱敏证据](paused.json)记录了该失败。
- 修订版仅在 P22 的线上提交结构中移除重复目标。Harness 用动作变量构造内部 target_component，遇到额外目标直接拒绝。声明的机制、预测、干预理由、证据引用和是否归纳仍来自 Agent。从接受的内部结构逆向构造线上回复时，先校验变量一致，再移除派生字段并比对摘要。该约束保证结构一致，不能证明自然语言机制在数学上成立。
- 首版稀疏层为 [p22](../../p22)，修订叠加层为 [p22b](../../p22b)。后者仅覆盖 deepseek、research_trace、live_cycle 及两份测试。完整覆盖清单见两个构建入口中的 FILES。

## 本次实际运行的离线检查

|候选|范围|结果|
|---|---|---|
|P22 首版最终 PIN|provider、budget、cycle、protocol、harness 五个测试文件|236 通过，20.53 秒，runs/t2260032a|
|P22 首版最终 PIN|新设计六轮、含验证的 D5、局部反思恢复、未知请求防重发、非法索引暂停|5 通过，768.06 秒，runs/t22e22022|
|P22 首版最终 PIN|离线内存张量，2 种评分 × 3 种正则化 × 4 种损失设置|24 组目标值、梯度、Search 与 Confirm 评分差一致。独立于 pytest 计数|
|P22.3b|同五个文件，增加目标单一来源与篡改校验|237 通过，22.18 秒，runs/t22ba3b88|
|P22.3b|新设计六轮、含独立 A/B 验证的六轮|2 通过，437.89 秒，runs/t22652305|

只报告对应最终 PIN 的测试结果。开发时曾把制品末尾换行期待值写成字面反斜线，修正断言后重新执行。两版本覆盖有重叠，不能相加作为不重复测试数。合成数据上三个设计方向均完成三种子训练、评价与反思。模拟的独立验证来自另一个预设决策序列，不能视为真实 Agent 生成或使用技能。

复核 pytest 时使用上述解释器和隔离参数，禁用自动插件加载。在同一进程先把 ops/p201c 加入 sys.path，导入所选构建程序并执行 build()，再从已切换的独立源码目录调用 pytest.main。传入 -p no:cacheprovider 和独立新建的工作区临时目录。具体测试选择如下。

```text
tests/test_p201_provider.py
tests/test_p201_budget.py
tests/test_p201_cycle.py
tests/test_p201_protocol.py
tests/test_p201_harness.py
tests/test_p201_runtime.py::test_p22_design_cycle
tests/test_p201_runtime.py::test_d5_cycle[True]
# 仅首版额外执行
tests/test_p201_runtime.py::test_d54_partial_resume
tests/test_p201_runtime.py::test_unknown_never_repeated[LIVE-C]
tests/test_p201_runtime.py::test_invalid_indexed_call_stays_paused
```
