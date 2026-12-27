# P20.1-D5.3.1 反思响应契约

2026-12-25，开发 HEAD `7bc241bfcefe7c1bcbbb5a87a6d8842ce1848541`，Python 3.11.17。旧 D5.3 的第 12 次请求只记录了 PREDICTION_VERDICT。旧批次仍暂停，不能从历史回执判断具体错误，也没有重发或补写。

## 改动边界

[独立构建](../../ops/p201c/d531_build.py) 从已核验的 D5.3 快照 `48678823411c9b590f836f0ef5862a56d296ed7708bb5c0534f72dbb976cdc60` 出发，校验清单中恰好两个文件发生变化。新 PIN 为 `b70fe75c989509ae6843fa062ef01d64cc8699212c5cb1d4694c41b3ea7e61d1`。

- [deepseek.py](../../p201d531/src/mle_rec/deepseek.py) 对 LIVE-C 结构化反思使用 /d531。每次从外发白名单视图生成一份 JSON 模板，包含四个基础字段。有原始主张时加入独立 prediction_verdict，有历史负结果时加入 negative_evidence，有归纳资格时加入 skill_decision。主动弃权不要求预测判定，引用全部已交付的历史 Search。枚举使用占位符，单独列出合法选择，不提供判定答案。决策与归纳操作仍用 /d53。
- [context.py](../../p201d531/src/mle_rec/context.py) 对独立判定严格校验。错误码统一以 PREDICTION_VERDICT_ 开头，MISSING 表示缺字段，NULL 表示空值，TYPE 表示非字符串，CASE 表示仅大小写不合规，ENUM 表示其他非法枚举。只保存固定错误码，不做归一化、正文推断或失败重发。
- StudyRunner 经 v15、Harness 和 Campaign 调用同一 ResearchAgent。Provider 在预算预留后投影外发内容，回包经 ResearchAgent.check_reflection 和 assessment_fields 验证。原训练与独立评价 Worker、G0–G4、Memory、验证条件及激活阈值保持不变。历史记录只用原候选复核。回退时在新目录选用原 PIN 重新冻结，禁止移植批次或重用审批。

## 离线检查

[专项用例](../../ops/p201c/test_d531.py) 16 项通过。另用原 D5.3 R1–R4 的已绑定反思上下文，通过 egress.outbound 生成视图并重建新模板。R1、R2、R4 各五个字段，R3 七个字段。对 R4 仅在内存中构造五个非法回复和一个合法对照，五种错误分别命中各自错误码，合法回复通过。合成输入不写入科研记忆。

离线复核命令使用新临时目录。应在无凭据环境中运行，使用指定解释器及离线审计钩子。六个测试模块和四个运行时测试选择器共覆盖提前及延后申请技能、拒绝归纳、异常停止、未知调用禁止重发等路径。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p201c/d531_build.py
& $py -I -B -S ops/p201c/test_d531.py
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTEST_ADDOPTS = ''
$env:PYTEST_PLUGINS = ''
@'
import sys, uuid
from pathlib import Path
sys.path.insert(0, str(Path.cwd()/'ops/p201c'))
import d531_build as b
print(b.build())
import pytest
tmp = b.ROOT/'runs'/('t531'+uuid.uuid4().hex[:6])
assert not tmp.exists()
tests = ['tests/test_p201_'+n+'.py' for n in ('provider','cycle','budget','protocol','harness','papers')]
tests += ['tests/test_p201_runtime.py::test_'+n for n in
          ('d5_cycle','d52_late_cycle','invalid_indexed_call_stays_paused','unknown_never_repeated[LIVE-C]')]
raise SystemExit(pytest.main(['-p','no:cacheprovider','-q','--tb=short','--basetemp',str(tmp),*tests]))
'@ | & $py -I -B -S -
```

## 验收与冻结

工程离线验收 PASS。专项用例通过隔离解释器内 runpy.run_path 执行，退出码 0。pytest 242 项通过，0 失败，0 跳过，754.20 秒，退出码 0。[不申请](../../runs/t531609ac6/test_d5_cycle_False_0/report/development.json)、[第 3 轮申请](../../runs/t531609ac6/test_d5_cycle_True_0/report/development.json)、[第 5 轮申请](../../runs/t531609ac6/test_d52_late_cycle0/report/development.json) 使用模拟回包及合成数据，零付费。旧 D5.3 运行记录保持原样。

使用同日[官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)和 live_protocol.freeze_batch 独立冻结 [LIVE-C_17](../../runs/j531-b70fe75c98/C/batch.json)。批次摘要 `25d28fd9499127ad712368fd936e7e0e8682a2f43844eff04413aa2adf77ffe5`，一次性启动器 SHA-256 为 `98d0636337794faa1d765a945305453fbfb57051154199f5f49430701f2aa081`。启动前 --check 返回 FROZEN，调用、未知、未结算均为零。模型 deepseek-flash，关闭思考，JSON Object，温度 0.3，最多输出 4096，超时 45 秒，自动重试为零。

主流程 6 轮，最多 37 次请求，CPU 4200 秒，两条条件式验证分支各 3 轮、18 次请求、CPU 2400 秒。全局最多 73 次、6,353,920 Token、14.501888 元、墙钟 13185 秒。单 Agent、MovieLens-100K 公开开发分片、BPR-MF、CPU、Campaign 17、训练种子 42–44。启动器只可执行一次。本次执行不使用历史审批重启旧批次，系统级网络隔离及外部账户硬限没有独立证明。真实结论另见同目录实跑记录。

