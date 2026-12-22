# P19 离线建议快照

**这是有来源复核的单条建议，不是正式技能。** `p19-offline-advice-v1` 只接受 `bootstrap-v1 / Active_17` 的合成 CPU 任务。实际批次 `runs/bb235` 的裁决是 `REJECTED`，不应有可发放的建议。下方成功样例仅在隔离测试中成立。未授权联网、真实模型、GPU 或真实 Test；没有科研收益结论。

## 复现已有机制测试

从仓库根运行。使用独占短路径，测试期间勿改源码；环境指纹变化会阻止续跑。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'; $env:CUDA_VISIBLE_DEVICES='-1'; $env:OMP_NUM_THREADS='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; $env:HF_HUB_OFFLINE='1'; $env:MLE_REC_API_KEY=''
$tmp="runs/t-$((New-Guid).ToString('N').Substring(0,7))"
& $py -B -m pytest -p no:cacheprovider -q --basetemp=$tmp --tb=short tests/test_p19_snapshot.py tests/test_p19_paired.py tests/test_p19_policy.py tests/test_p14.py::test_skill_snapshot_transition
```

实测 `runs/t-2987d55`：退出 0，58 通过、0 失败、0 跳过，含快照 14 项。`tests/test_p19_snapshot.py` 复用 `test_p19_paired` 的隔离上游：模拟工作进程、分组装配、父链封存材料和第 4 轮工具回执；保留 P12 校验、指标规则、SQLite 状态转换、激活、`campaign.boundary`、`paired_cycle.verify`、`verify_followup` 与封印比对。夹具不具备生产 `v15.closure` 要求的冻结代码和工作进程证据，不能拿测试文件去签发正式技能。

下游是**真实普通 Campaign**。本轮的 `p190/advice.json` 为 1,381 字节。`p190/new/p19-new` 下 `campaign_spec.json` 锁定快照摘要；基线实际执行合成 P17 训练和 Search/Confirm；`p19-new-0001/research_context_0.json` 的 `active_skills` 恰为一条，历史仅有自己的基线。`record.json` 中 `skill_exposure.provided` 有该版本、`claimed=[]`，一次 `offline_reply` 返回 `INSUFFICIENT_EVIDENCE`，不提交候选。交付不等于采用或获益。

## 操作者接口与示例

[cycle_snapshot.py](../../src/mle_rec/cycle_snapshot.py) 是显式 Python API，默认不调用。仅由独立保管者在受信环境中串行使用。前提是**另有真实合格的离线封存批次**，且保留原路径、输入、环境与同版本源码。以下是接口模板，不是本次已运行的成功批次。`source` 是原 Study 根；`seal_pin` 来自当时 `study_runner.seal()` 的独立留存值；`skill` 是事前授权的完整 `learned-…@1`。不要从待验目录重算一个新值替代外存记录。

```python
from dataclasses import replace
from pathlib import Path
from mle_rec import cycle_snapshot as snap, sampling
from mle_rec.schemas import TaskSpec

# 第一阶段：保管者提供 source、seal_pin、skill。受众从同一公开任务派生。
original = TaskSpec.load(Path("runs/EXAMPLE/public/task.json"))
task = replace(original, campaign_id="p19-reader", provider="offline_reply",
               mutation_mode=sampling.VERSION, distill_interval=3, collect_diagnostics=False,
               max_iterations=1, max_repairs=0, llm_call_budget=2)
path = Path("runs/EXAMPLE-advice.json")  # 父目录已存在，文件不得存在
issued_pin = snap.export(source, path, task, seal_pin=seal_pin, skill=skill)
print(issued_pin)  # 独立留存，经授权渠道交付。不是把 pin 塞回快照。

# 第二阶段：从独立保管记录取得 seal_pin、skill、approved_pin 和授权的目标任务。
grant = dict(seal_pin=seal_pin, skill=skill, pin=approved_pin)
snap.verify(source, path, task, **grant)  # 可选预检；初始化一定重验
h = snap.initialize(Path("runs/EXAMPLE-reader"), source, path, task, **grant)
assert h.run("baseline")["status"] == "READY"
print(h.run("run")["status"])

# 仅在明确撤销时：snap.revoke(source, seal_pin=seal_pin)
```

- `export` 先查外存原封印和批次绑定，再经 `v15.sealed → closure → paired_cycle.verify / verify_followup` 重验来源。必须已完成第 4 轮、报告 `PUBLISHED / VALIDATED`、技能 `ACTIVE` 且未降权；仅接受显式授权版本。核对原模型、同组证据、`scope_of`、协议、P17 训练空间、归纳种子与留种 1042/1043 不相交、独立两臂及原 `study.passes`。A 无建议，B 三轮只分配该候选（置信度 .25），后续快照为激活版（.75）。缺失、伪造、重复、不可核账或未激活均拒绝。
- 文件只含 `SkillLibrary.advice` 白名单投影和复核元数据：版本、来源封印、单元、报告摘要、范围、原模型和协议摘要、训练方法、留种、目标 TaskSpec 摘要及保管位置摘要。没有实验 ID 列表、私有记忆、观测、归纳正文、A/B 明细、调用轨迹或权重。`verify` 先校验独立文件 SHA-256，再从原封存根重建投影逐字节比较；即使篡改者同步更换文件摘要，也不能替代来源。**不能脱离原根验证。**
- `initialize` 只接受不存在的独立根、`p19-` 前缀新 ID、相同起点与任务；固定为 `OFFLINE / STATIC`、最多 900 墙钟秒、2 次本地调用、1 轮、0 修复。只在 `Harness.initialize → campaign.initialize → CampaignSpec.resolve` 首次冻结时放入 `UNTRUSTED_ADVICE`。不授予跨库读取、不写入目标技能表或研究表。普通 `Memory.retrieve → ResearchContext` 使用该冻结投影；不启用需要原实验可见性的 P10 检索、P13 主动工具或 P16 诊断采集。不改变 P17 的训练空间和验证门槛。不得与其他 Campaign 共用该根。
- 每批最多一项。`revoke` 在**原批次父目录**独占创建 `.p19-<seal_pin>.revoked`，重复调用幂等；同源快照副本也不能再导出、验证或新导入。撤销不追溯重写已冻结的 Campaign；需要停止使用时暂停旧任务，另建不带建议的新根。换版必须有新来源、独立验证和新授权，不能改版本号或覆盖原件。不开此 API 即回退到普通 Campaign；正式 `Validated / Evolve` 原凭据和起点要求不变。
- 外部摘要不是身份签名。需要操作者保护原封存根、父目录撤销标记和授权记录，禁止并发改写、删除或回滚。该版本不抵御同权限磁盘攻击，不开放 Agent 自助签发。验证拒绝时不要改历史指纹；核对原始版本或停止。
