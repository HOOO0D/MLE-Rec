# P24 工程验收

候选 PIN 为 `a131143e56a95714a2edcaf6be3286983c57837f117510b66fff70504d1c9437`。开发层在 p24/，独立重建在 runs/p24-a131143e56/source。旧源码、历史清单和实验不原位升级。

|文件|职责|
|---|---|
|[构建器](../../ops/p201c/p24_build.py)|核对 P23.8、限定覆盖清单、独立描述和重建，默认离线|
|[live_protocol.py](../../p24/src/mle_rec/live_protocol.py)|冻结决策版本，仅对扩展 LIVE-C 技能协议主组启用|
|[actions.py](../../p24/src/mle_rec/actions.py)|按阶段限制菜单，记录本轮请求、公开判读和每步输入，复用原始操作键与预留|
|[deepseek.py](../../p24/src/mle_rec/deepseek.py)|分阶段提示，保留原有动作格式与每步重新编号的引用|
|[egress.py](../../p24/src/mle_rec/egress.py)|投影目录、请求、按种子配对的证据、原评估编号表，重算公开结论|
|[live_cycle.py](../../p24/src/mle_rec/live_cycle.py)|按父提交构造证据，独立审计判读，重建请求体摘要并逐步核对|
|[test_p201_runtime.py](../../p24/tests/test_p201_runtime.py)|离线集成、恢复、证据错配与审计漂移测试|

### 复验

在工作区 PowerShell 中运行，需使用未占用的临时目录。先以隔离模式构建，经验证后才导入独立源码。构建器限制网络，运行时测试只注入合成 HTTP 回包。测试仍包含实际 CPU 训练及独立评价。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S -c "import os,sys,uuid;sys.path.insert(0,'ops/p201c');import p24_build as b;print(b.build());os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1';import pytest;sys.exit(pytest.main(['-p','no:cacheprovider','--basetemp='+str(b.ROOT/'runs'/('t24'+uuid.uuid4().hex[:6])),'-q','tests/test_p201_provider.py','tests/test_p201_protocol.py','tests/test_p201_harness.py','tests/test_p201_cycle.py','tests/test_p201_budget.py','tests/test_p201_runtime.py::test_d5_cycle[True]','tests/test_p201_runtime.py::test_d54_partial_resume','tests/test_p201_runtime.py::test_p24_inquiry_limits','tests/test_p201_runtime.py::test_p24_settled_then_unknown']))"
```

### 验收口径

仅计最终候选本轮执行的测试。早期版本 a8c2655f0e 额外跑通一条模拟六轮及两组验证分支，未计入。历史次数均不计。另以合成第三轮事实核实上下文单独检查 10 项，覆盖额外私有字段过滤、非先行父代、均差篡改、预测判定篡改、缺失父种子、外组角色、重复目录、目录错配、长记录标注及未测量弃权。均符合预期。

未知回包测试在需求判断已入库后中断并恢复，在核实请求发出后再模拟丢失响应。两次尝试恢复后实际合成调用仍仅各一次，账本状态 PAUSED，未结算一笔，无候选训练。此处的未知状态是专用故障注入测试，不计作生产未结算。

最终候选共 **242 项 pytest 通过**，分四次执行，依次为 3、1、59、179。另列的 10 项离线检查不计入 pytest。两次完整预演都已封存并生成开发报告，技能裁决均为 REJECTED，均未激活。表中合成调用的真实费用为零。

|用例|运行目录|窗口 3 / 5|模拟调用|封存摘要|
|---|---|---|---:|---|
|早期归纳|runs/t24c/test_d5_cycle_True_0|CANDIDATE / GENERATION_USED|55|a42d89ce13aa5bb5e27c395d9fb500c82785a5a058bb802daed9cbf942187dbe|
|部分反思中断后恢复|runs/t24b/test_d54_partial_resume0|INCOMPLETE_ASSESSMENT / CANDIDATE|56|36e358e3ec70492e6d12dc0e43530257ff0f20ef7d5a5e99d3a3d5b84ab57403|

每个用例六轮共核对九条历史记录，模拟判断均与测量匹配。交换两条引用时均被识别，篡改审计结果时拒绝通过。独立 A/B 两组各完成三轮并发布裁决。模拟选择用于覆盖工程分支，不参与真实 Agent 科研表现判定。
