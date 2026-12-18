# 研究接入指南

## Backbone 与数据

1. 从 [TaskSpec](../../src/mle_rec/schemas.py) 和 [P7 准备器](../../benchmark_p7/prepare.py) 开始。为新协议建立独立任务、公开开发文件和私有终测区。固定训练词表、用户分母、时间顺序、重复处理、已见项、排序、平分和 seed。生成各段哈希，异常数据应失败。勿复写 P7 清单。
2. 通用 torch 路径使用 `build_model(source, config)` ，权重严格加载。训练入口实现 `train(model, data, config, seed)`，原位更新参数。按 [probe](../../src/mle_rec/probe.py) 提供 verification_batch、compute_loss 和 smoke_test。独立评分入口重建模型，实现 `evaluate(model, validation_path, protocol, seed)`，返回恰好声明的有限指标。诊断开启时应支持 observer。参照 [train](../../backbone/train.py) 和 [evaluate](../../benchmark_p7/evaluate.py)。
3. 模型文件只开放明确的 L0 数值常量并绑定模块属性。普通 Harness 不用改状态机。有限对照还需登记 [NUMERIC](../../src/mle_rec/ablation.py) 菜单，独立组装新协议的校验和终测。更改核心会产生新指纹，保留旧任务，重建新版本的基线。
4. 用 [异构模型测试](../../tests/test_torch_contract.py)、[数据与评价负例](../../tests/test_benchmark_p7.py) 检查回读、独立确认、分母、时间边界和异常值。其他模型不能沿用 P7 的可信度结论。

## 示例 A · 替换选择策略

```powershell
python -B -m pytest -q -p no:cacheprovider --basetemp="runs/select-$(New-Guid)" tests/test_p8.py::test_selector_controls tests/test_pipeline_closure.py::test_replay_visible_memory_and_candidate_selection
```

[完整示例](../../tests/test_p8.py) 在同一 17 号搜索种子下用 G0 均匀抽取和 G1 固定顺序选择。候选都是 `{file, variable, value}`，输入是同一父模型的 legal_changes。G2 加经验、G3 加静态方法、G4 都加。对 G1–G4 拦截 HTTP，重放同一组的提案与反思。检查同一任务、起点、菜单、门禁、归档和封存拒绝续跑。Mock 分数只用于测试。

若要自行选择，可在 [回放示例](../../tests/test_pipeline_closure.py) 中复用 `LocalPolicy.complete` 的回复结构，在 plan_enhanced 按证据选择一个菜单下标，再交给 `replay_proposal(task, view, policy, rank=...)`。假设引用已有证据，计划声明固定指标。反思以已观察到的反馈为依据。回放不训练，生产接入需在新版本显式注册装配、来源、预算和恢复规则，不能把未记账的远端调用隐藏在本地回调中。

## Memory 与 Skill

从 `Memory.archive` 的 episode 追溯父提交、门禁、失败和上下文。`retrieve` 按任务范围、排除 ID 和字节限额检索。G1/G2 可切换经验注入而保持归档。上述回放测试将相同投影的实验顺序由默认改为 `[1, 0]` 或空集，保留原始菜单和证据范围。替换外部资料可实现 `ExternalKnowledge.search(query, limit)`。要改库内召回需另行冻结实现和匹配规则。

技能按 `PROPOSED → CANDIDATE → VALIDATED → ACTIVE` 管理。修订新建版本，独立研究不能复用提炼证据作为验证结论。反证、拒绝或替代可能进入 DEPRECATED。普通任务需显式激活，StudyRunner 只在定义的边界更新快照。验证使用新的隔离根目录和独立预算。参阅 [Skill 操作与验证](../memory-and-skills.md) 及以下无网络测试。

```powershell
python -B -m pytest -q -p no:cacheprovider --basetemp="runs/skill-$(New-Guid)" tests/test_memory.py tests/test_campaign.py
```

## 示例 B · 可选代理记录

```powershell
python -B -m pytest -q -p no:cacheprovider --basetemp="runs/proxy-$(New-Guid)" tests/test_p8.py::test_optional_proxy_join_and_disabled_parity tests/test_pipeline_closure.py::test_proxy_cannot_supply_a_missing_trial
```

[接口](../../acceptance/p8_fidelity.py) 接收通过 G0–G2 的未训练候选。`observe(row)` 默认直接返回 None。[测试](../../tests/test_p8.py) 只在 MockAdapter 首次训练前调用 `observe(row, stub)`，回调仅见候选副本，返回标量 Estimate。由外层照常训练，终态后 `pair(observation, task, row)` 单独写 JSON。用协议、父子提交、实验 ID、编辑、指标和种子绑定，拒绝错配。代理耗时是回调墙钟秒，完整路径占用含探针、训练和评价。不能把二者都归为 GPU 消耗。

PAIRED 表示已取到全种子 Search 目标并满足配置的确认覆盖，可用于后续校准。INCOMPLETE 没有完整标签。配对不代表晋升或预测准确。测试预测值固定为 1，epoch、检查点摘要和诊断均为接口样例。未实际训练部分 epoch。真实作业的成本预留、幂等恢复、失败回退、检查点校验与资源分配策略尚需独立设计。当前接口不写入 trials、验证或 Champion。

## Study 与消融

以下 PowerShell 命令调用已实测的 P6.5 Python 接口，使用标量任务。根目录旧脚本导入 TRANSFER 时失败，勿直接调用。组别见 [ablation.json](../../configs/studies/ablation.json)。正式设计参阅[对照协议](../p65/protocol.md)。

```powershell
@'
from pathlib import Path
from dataclasses import replace
from uuid import uuid4
import sys
sys.path.insert(0, "src")
from mle_rec.study_runner import TaskSpec, freeze, run_cell, seal
from mle_rec.statistical_analysis import generate

root = Path("runs") / ("study-" + uuid4().hex)
task = replace(TaskSpec.load(Path("configs/tasks/mock.yaml")),
               max_iterations=1, context_mode="ENHANCED_CONTEXT")
batch = freeze(root, task, ["G0", "G1"], [17])
for cell in batch["cells"]:
    state = run_cell(root, cell["id"])
    print(cell["id"], state["status"], state["calls"])
seal(root)
generate(root, root/"report")
print(root/"report")
'@ | python -B -
```

每次仅改变一个因素，保持协议、父起点、菜单、种子块、完整训练和 API 上限、修复与晋升规则一致。冻结顺序和终测决策，按 Campaign 统计实际总成本及失败率。旧 Amazon 批次只能在全体终态封存后由可信操作者调用 final。上述 Mock 批次和 P7 单单元都没有这一终测入口。
