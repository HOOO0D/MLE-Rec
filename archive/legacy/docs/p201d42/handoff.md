# P20.1-D4.2 · LIVE-C 第三轮弃权与技能归纳

## 变更边界

本阶段只做离线工程验证。开发仓 HEAD 为 `6ec2160b0014be1256af235d57dcce419787f741`。从核验后的 D4.1 独立树 `b850a81aa7cc8af01c22b5dbd8e6cf57f30ce7db71ca06466bb3e3412b373b5a` 构建 [D4.2 独立候选](../../runs/d42-70f1765e59/source/)，清单 PIN 为 `70f1765e599e7e464be736651ad25108a8216271189b462be75fce28649ccb15`。[构建器](../../ops/p201c/d42_build.py) 限定十二个差异文件，复核来源和重建结果。保留 D4.1 失败批次，既未切换仓根 CLI，也未创建真实批次。

[历史记录](../p201d41/live_1224.md)中第 11 次调用因弃权参数不合规停在 R3。用只读不可变连接复核主库和记忆库后，D4.2 仍把该行判为无资格，状态为 PAUSED，回执为 INVALID_RESPONSE / ACTION_ABSTENTION。在该轮原动作视图上分别构造空对象和夹带 reason 的参数，前者通过，后者仍返回 ACTION_ABSTENTION。单独按原选择器核对记忆，R1、R2 有两条相容的配对证据。这个检查只回答当时有没有历史材料，无法推断模型本来会选什么。

## 实际调用链

1. StudyRunner 经 v15、Campaign、Harness 进入动作循环。[deepseek.py](../../p201d42/src/mle_rec/deepseek.py) 给 ResearchAgent 明确的 LIVE-C 弃权格式。固定四个字段，例如 `{"name":"abstain","purpose":"现有证据不足以支持本轮新实验","parameters":{},"refs":[1]}`。公开理由仅写在 purpose，8–200 字符。refs 取当前请求的非空、不重复整数索引。禁止额外参数、占位理由和越界引用。错误不自动修正，也不补发。
2. [actions.py](../../p201d42/src/mle_rec/actions.py) 和 [harness.py](../../p201d42/src/mle_rec/harness.py) 只为 LIVE-C_17 主臂第三轮已结算的合法 ABSTAINED 开放 PROPOSAL → REFLECTION。必须没有提交、训练尝试、测量、错误及安全事件。正常提交仍走原 Worker、独立评价、Verification、反思和 Memory。其余轮次和验证臂不因弃权获得归纳权限。
3. [learned.py](../../p201d42/src/mle_rec/learned.py) 从同组 Memory 读取此前已归档、非重复、可核验父模型的实验。两轮必须干预同一目标、配对 Search 方向一致且裁决一致，使用主种子 42、43、44。对弃权分支先核验历史，未达资格或归纳上下文超限分别记录 INCOMPATIBLE_PAIRED_EVIDENCE、INDUCTION_CONTEXT_LIMIT，跳过归纳决策调用。完整性错误直接阻断。系统跳过与 Agent 自己选择证据不足分开记录。
4. [ablation.py](../../p201d42/src/mle_rec/ablation.py)、[live_cycle.py](../../p201d42/src/mle_rec/live_cycle.py)、[egress.py](../../p201d42/src/mle_rec/egress.py) 将弃权理由和前两轮配对 Search 证据交付反思。当前轮无新分数、门禁结论或可证伪的实验预测，不外发 Confirm 明细。[agent.py](../../p201d42/src/mle_rec/agent.py) 要求引用两轮 Search，并明确给出 skill_decision.choice 和公开 reason。
5. REQUEST_INDUCTION 允许尝试归纳，仍需单独通过候选技能校验。DECLINE_INDUCTION 和 INSUFFICIENT_EVIDENCE 都可正常结束。只有实际存在候选才进入原 A/B，种子 1042、1043。A 无候选建议，B 可见候选建议。没有修改验证标准、激活门槛、采样域、G0–G4、预算或停止规则。
6. [research_trace.py](../../p201d42/src/mle_rec/research_trace.py) 核对动作回执、缓存及引用。[live_cycle.py](../../p201d42/src/mle_rec/live_cycle.py) 在验证与封存时复核历史摘要、动作上下文和反思视图。[v15_report.py](../../p201d42/src/mle_rec/v15_report.py) 将 induction_basis、induction_decision、induction 和 study_decision 分列。VOLUNTARY_ABSTENTION 表示边界来源，不能用于判断是否生成或采用了技能。

## 版本与复核

冻结设计包含 `abstention=history-review-v1` 和 `induction_decision=explicit-choice-v2`，LIVE-C 提示版本后缀为 `/d4.2`。通过独立版本启用，无新增通用运行开关。回退时选择已核验的 D4.1 树及其对应协议，在独立新目录开始。禁止用两个版本交叉恢复或改写旧回执。

在工作区根使用无凭据的 PowerShell 会话。以下为合并复验命令。实际分组见下表，均使用新的 basetemp，禁用 GPU、pytest 插件自动发现及缓存，构建时安装原有离线审计钩子。合成输入和模拟 HTTP 回包仅用于工程测试，训练和独立评价在本地 CPU 执行。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTEST_ADDOPTS = ''
$env:PYTEST_PLUGINS = ''
@'
import sys, uuid
from pathlib import Path
sys.path.insert(0, str(Path.cwd()/'ops/p201c'))
import d42_build
print(d42_build.build())
import pytest
tmp = d42_build.ROOT/'runs'/('q42'+uuid.uuid4().hex[:5])
assert not tmp.exists()
tests = ['tests/test_p201_'+x+'.py' for x in ('provider','cycle','protocol','budget','harness','papers')]
tests += ['tests/test_p201_runtime.py::test_'+x for x in (
    'simulated_cli[LIVE-C-skip]', 'simulated_cli[LIVE-C]',
    'invalid_indexed_call_stays_paused', 'unknown_never_repeated[LIVE-C]')]
raise SystemExit(pytest.main(['-p','no:cacheprovider','-q','--tb=short','--basetemp',str(tmp),*tests]))
'@ | & $py -I -B -S -
```

本次修改还包括 [Provider 测试](../../p201d42/tests/test_p201_provider.py)、[运行时测试](../../p201d42/tests/test_p201_runtime.py) 和本目录两份交付文件。未执行全仓回归。

## 离线结果

|运行根|内容|通过 / 失败 / 跳过|退出码|
|---|---|---|---|
|runs/z42af|Provider、Cycle、Protocol、Budget、Harness、Papers 六个文件，26.45 秒|234 / 0 / 0|0|
|runs/z42ad|LIVE-C-skip，339.22 秒|1 / 0 / 0|0|
|runs/z42ae|LIVE-C 正常提交、非法索引、未知请求保护，447.94 秒|3 / 0 / 0|0|
|runs/z42ag、z42ah、z42ai|额外分支检查，两次独立命令，单独计数|3 / 0 / 0|均为 0|

最终 PIN 上 pytest 共 238 项通过。额外三组是内存中替换模拟回包的端到端断言，未计入 pytest 数量。[脱敏证据](evidence.json) 的 SHA-256 为 `2c3531124e43bbf1d47de417e5b84419c89dd1652e878f9cd906c5c36bdd0e75`。在同一解释器执行 d42_build.build() 后，从每个运行根的 report/development.json 选取轮次、裁决和计量，用 sqlite3 只读核对实验行、来源及回执唯一性，按运行根记录报告相对路径、批次、封存及报告摘要。可用 `Get-FileHash docs/p201d42/evidence.json -Algorithm SHA256` 复核。

|场景|R3 结果|归纳决策|模拟调用，主 / A / B|验证与后续|
|---|---|---|---|---|
|[弃权后申请](../../runs/z42ad/test_simulated_cli_LIVE_C_skip0/report/development.json)|无提交，零测量|REQUEST_INDUCTION|18 / 12 / 12|REJECTED，第五轮正常停止|
|[提交后申请](../../runs/z42ae/test_simulated_cli_LIVE_C_0/report/development.json)|三种子测量|REQUEST_INDUCTION|15 / 12 / 12|REJECTED，第三轮搜索空间耗尽|
|[自主放弃](../../runs/z42ag/report/development.json)|无提交|DECLINE_INDUCTION|17 / 0 / 0|NO_CANDIDATE|
|[自主判定证据不足](../../runs/z42ah/report/development.json)|无提交|INSUFFICIENT_EVIDENCE|17 / 0 / 0|NO_CANDIDATE|
|[历史只有一轮合格测量](../../runs/z42ai/report/development.json)|无提交|资格检查跳过，无模型选择|13 / 0 / 0|NO_CANDIDATE|

两次申请都仅使用 R1、R2 生成候选。两次验证都完成并发布裁决，A 收到建议 0 次，B 收到 3 次，B 声明采用 0 次。净验证收益和实验成功率的 B−A 差均为 0。技能未激活。五个正常封存批次均无未决、未知或超限记录。负向测试中，无效索引与结果未知分别暂停，尝试恢复两次均未重发。弃权路径额外覆盖在弃权动作结果和反思结果已落库时中断恢复。

此前 runs/z42ab 的模拟主臂在 R3–R5 连续弃权，第五轮触发原有 CONSECUTIVE_UNINFORMATIVE。初版用例错误预期六轮、44 次调用和第三轮采样见证，未完成封存，原进程退出码不可取回。本次只改该用例预期，要求五轮、42 次调用且 R3 无采样见证。早期运行根未改动，未计入通过数。

### 额外分支的复验方法

在上面的 Python 片段执行完 `import pytest` 后，将其余部分替换为下段。两类自主选择只替换归纳决策，最后一组让第二轮也弃权。生产代码和评价器保持原样。

```python
import runpy
mod = runpy.run_path('tests/test_p201_runtime.py')
from mle_rec import deepseek
for choice in ('DECLINE_INDUCTION', 'INSUFFICIENT_EVIDENCE', 'INCOMPATIBLE_PAIRED_EVIDENCE'):
    tmp = d42_build.ROOT/'runs'/('q42'+uuid.uuid4().hex[:5])
    tmp.mkdir()
    missing = choice == 'INCOMPATIBLE_PAIRED_EVIDENCE'
    class Choice(mod['Wire']):
        def decide(self, v):
            ans = super().decide(v)
            if v.get('may_learn'):
                assert not missing
                ans['skill_decision'] = dict(choice=choice, reason='Two contrasts alone leave uncertainty about transfer.')
            if missing and v['operation']=='research_action_enhanced' and self.rounds['LIVE-C_17']==2 and ans['name']=='submit':
                return mod['act']('abstain','No supported further contrast.',{})
            return ans
    wire = Choice('LIVE-C', True)
    with pytest.MonkeyPatch.context() as mp:
        base, cell, folder, run = mod['setup'](tmp, mp, 'LIVE-C')
        with deepseek.simulated(wire):
            run('run', cell, '--simulate')
        assert mod['checkpoint'](folder)['status']=='COMPLETED'
        run('seal')
        run('report', '--output', tmp/'report')
        report, = mod['read'](tmp/'report'/'development.json')['campaigns']
        assert report['induction']==choice and report['study_decision']=='NO_CANDIDATE'
        assert not report['validation_comparison']['arms']
        assert not any(v['operation']=='learn_skill_enhanced' for v in wire.calls)
        assert not report['budget']['blocked'] and len(wire.calls)==report['budget']['calls']
```

## 验收与下一步

- **PASS**　弃权格式、证据引用、归纳选择、条件式 A/B、封存和恢复通过离线验证。用户可依赖报告中分开的实验结果、归纳决策及技能裁决字段。
- **BLOCKED**　旧 D4.1 无效回执不能补写或恢复。禁止将技术失败解释为自主弃权。
- **CONDITIONAL**　真实模型遵约、科研收益和后续复用仍待观察。固定模拟策略只验证流程行为，不能证明真实 Agent 会申请、采纳或受益于技能。未执行完整仓库回归，未新增操作系统隔离证明。
- 真实 DeepSeek HTTP POST 为 0，实际费用 0 元。未读取凭据，未访问真实 Test，未启动真实 Campaign。下一步如要实跑，需要核对执行日模型、费率、预算与隔离，用新 PIN 独立冻结并按协议确认批次后，再观察真实决策与技能验证。
