# P25.5–P25.7 开发与复现

## 当前范围

本轮只整理单 Research Agent 的现有能力。保留一个父模型、每轮至多一个正式候选、合法弃权、禁止试训择优、G0–G4、独立 Search 和 Confirm、独立技能验证与原激活阈值。所有演练使用合成数据和离线响应。真实 Test、付费实验和仓库清理均在本阶段范围之外。

## P25.5 职责和依赖

| 入口 | 职责 |
| --- | --- |
| `study_runner.py` 和 `src/mle_rec/{study_runner,v15,live_protocol}.py` | 冻结、重新构造合法实验、验证和恢复 |
| `src/mle_rec/decision/`、`knowledge/` | 单 Agent 多次决策、可见证据、记忆、工具与技能接口 |
| `harness.py` 和 `experiment/control.py` | 请求预留、记账、种子顺序、Search 资格、Confirm 调度及晋升流程 |
| `adapters.py` 和 `experiment/jobs.py` | 构造任务请求，沿原 Worker 边界执行 |
| `benchmarks/recommendation/datasets/`、`protocols/` | MovieLens 开发分片、前缀、覆盖、P7 协议校验 |
| `backbones/`、`interventions/` | 推荐模型参数、12 个稳定动作编号、评分表达式、正则化、损失、父子转换及合法性 |
| `training/`、`evaluation/`、`diagnostics/` | 训练绑定、单一开发评价分片选择和诊断前置条件 |

表中最后两行均相对于 `benchmarks/recommendation/`。开发树和包均使用 `mle_rec.experiment.recommendation` 导入。旧 `ablation` 等接口保留。新增环境源码进入 Harness 环境摘要和 StudyRunner 冻结快照。

边界仍有两处保留。为保持历史哈希，模型实现、训练和独立评价仍在 `backbone/` 和 `benchmark_p7/`，隔离 Worker 加载的 `sampling.py` 和 `scoring.py` 仍提供原始执行域和表达式校验。推荐环境引用这些定义。SASRec 仅保留已有参数权限。新增任务仍须提供受信适配、验证、协议和外发规则，配置不能加载任意模块。

## P25.6 使用方式

在项目根目录执行。预览只解析配置并计算摘要。下方离线测试会构造合成任务，在临时目录冻结、执行 CPU 基线、恢复、封存和报告。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p25/release.py
& $py -I -B study_runner.py plan --experiment configs/experiments/memory_with_skill.yaml
& $py -B -m pytest -q -p no:cacheprovider tests/test_experiment_flow.py
```

若已有合成任务，使用新目录冻结。运行模拟需要同进程注入离线传输，可参考上述测试的 `test_configured_cycle`。直接运行 CLI 无法自动代替模型作答。

```powershell
& $py -I -B study_runner.py --root runs/new-simulation freeze runs/synthetic/public/task.json --commitment runs/synthetic/public/commitment.json --experiment configs/experiments/active_memory.yaml --simulate
```

| 配置名 | 历史与工具 | 技能 |
| --- | --- | --- |
| no_memory | 关闭目录、上轮摘要和主动记忆接口 | 关 |
| passive_memory | 原 M0，目录与上轮摘要 | 关 |
| related_memory | 原 M1，相关记忆查询 | 关 |
| active_memory | 原 M2，含按实验编号读取 | 关 |
| memory_with_skill | 原 P24 多次调用，获取、核实与设计 | 第 3、5 轮有机会申请，至多生成一次，独立 A/B |

前四组共享决策协议和预算，适合比较记忆交付。第五组同时改变决策过程、技能和预算，不能单独归因于记忆。无记忆组仍保留父模型、当前实验反馈、可行动作过滤和 Harness 审计记录，不能把它解释为抹掉先前决策对环境的影响。

可复制 `configs/experiments/*.yaml` 并更换合规的实验名。当前 v1 只支持表中五种成套条件，字段必须逐项匹配对应的受审协议。新增任意轮数、模型、协议或预算需要扩展受信定义和回归测试。名称不决定处理条件，应核对 `memory.retrieval` 和摘要。禁止重复键、未知字段、标签、锚点、别名和命令行覆盖。实验配置、规范化摘要及批次摘要写入 `experiment.lock.json`，加载时检查锁与对应批次，并独立重建允许的协议。YAML 不包含密钥、路径、批准或联网开关。

配置中的价格版本仅记录历史协议。当前没有重新核价，没有生成真实运行批准。以后真实运行仍需执行日复核价格、数据权限、隔离和外部限额，使用新批次和独立授权。模拟用合成数据替代目标数据集，不能视为 MovieLens 实验结果。

## P25.7 测试和恢复

单独选层可使用 `& $py -B -m pytest -q -p no:cacheprovider -m security`。将最后一项替换为下列任一标记。建议串行运行长 CPU 用例。历史 P20 复建测试使用开发仓的本地 Git 对象，完整历史套件应在开发仓执行。

| 标记 | 重点 |
| --- | --- |
| unit | 字段、动作编号、类型与边界、任务输入 |
| integration | Agent、Memory、Tool、Skill、配置冻结 |
| regression | 历史验收、版本重建、协议及结果一致性 |
| security | 预算、未知请求、授权、外发、跨组隔离与配置漂移 |
| e2e | 完整科研生命周期、独立评价、断点恢复 |

`tests/conftest.py` 在筛选前按用例或模块分层。新用例可用显式标记，多个层标记会报错。保留历史用例。重点可按 `-k` 选择 `settled_then_unknown`、`duplicate_submission`、`only_explicit_abstention`、`p23_equal_summary_and_isolation`、`comparison_partial_failure`、`llm_skill_evidence_and_no_activation` 和 `prediction_not_gate`。

独立导出只能写新目录。旧版还原使用逐文件比对的差量归档与原始清单。开发树可存在额外的自定义 YAML，独立包只分发五份受审配置。源码变化需发布新清单，旧清单不可重签。

```powershell
& $py -I -B -S ops/p25/release.py --output runs/export-257
& $py -I -B -S ops/p25/release.py --verify runs/export-257
& $py -I -B -S ops/p25/release.py --legacy runs/restore-254
& $py -I -B -S runs/restore-254/ops/p25/mainline.py --verify runs/restore-254
& $py -I -B -S ops/p25/release.py --p24b runs/restore-24b
& $py -I -B -S runs/restore-24b/ops/p25/rebuild.py
```
