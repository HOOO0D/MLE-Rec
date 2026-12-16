# 单 Agent 系统架构与信任边界

[验收总览](README.md) · [验证契约](../verification.md) · [记忆库与方法版本](../memory-and-skills.md)

```mermaid
flowchart TD
    CLI[CLI 与 TaskSpec] --> H[串行 Harness]
    H --> DB[(Campaign SQLite 与事件)]
    DB --> H
    H --> K[(共享 Memory 与 Skill)]
    K -->|有预算的检索| A[唯一 Research Agent]
    H -->|任务摘要与 Champion| A
    A <-->|单次 plan 或 reflect| L[可换 Provider]
    A -->|提案与数值替换请求| W[Harness 创建隔离 Git 快照]
    W --> P[G0 协议与预算]
    P --> V[G1 语义与 G2 执行]
    V --> T[G3 训练与独立验证]
    T --> C[G4 配对确认]
    C --> D[Harness 晋升或拒绝]
    P & V & T -->|失败或拒绝| F[分类与记录]
    D & F --> R[反思与记忆更新]
    R --> K
    R -->|还有预算| H
    K --> S[按周期或事件提炼]
    S --> B[隔离的串行 A/B 研究]
    B -->|验证后显式启用或废弃| K
```

## 控制面

| 实现 | 输入与职责 | 输出及边界 |
|---|---|---|
| [cli](../../src/mle_rec/cli.py)、[schemas](../../src/mle_rec/schemas.py) | 解析 YAML、类型、路径与命令 | 初始化 TaskSpec，限制候选可修改范围 |
| [harness](../../src/mle_rec/harness.py)、[storage](../../src/mle_rec/storage.py) | 持久化阶段、处理暂停与中断、分配调用与执行预算 | 同一根目录通过锁串行执行。SQLite 保存当前 Champion 引用与每轮事实 |
| [agent](../../src/mle_rec/agent.py)、[feedback](../../src/mle_rec/feedback.py) | 检索上下文及轨迹反馈，调用 Mock 或兼容 HTTP Provider | 返回假设、计划、修改摘要、单个赋值请求或反思，不能直接写入事实或晋升 |
| [workspace](../../src/mle_rec/workspace.py)、[verification](../../src/mle_rec/verification.py) | 从指定 Parent 生成版本，核对白名单、内容清单、数据与协议指纹 | 独立工作区、commit、diff、逐 Gate 证据 |
| [policy](../../src/mle_rec/policy.py) 与 Harness | 读取优化方向、改善阈值、种子胜数、资源限制与验证结果 | 仅通过所有适用检查后切换 Champion 引用。原始 Baseline 一直保留 |

## 执行与恢复

1. Baseline 先运行固定验证和训练流程，无需调用 Provider。后续每轮只针对一个 Parent 生成一个 Candidate，限额内的修复保留尝试记录。
2. [Adapter](../../src/mle_rec/adapters.py) 定义训练和评价契约。[监督器](../../src/mle_rec/supervisor.py) 管理超时和回执，[工作进程](../../src/mle_rec/worker.py) 执行每项任务。[探针](../../src/mle_rec/probe.py) 在正式训练前做小批次检查。G1、G2 共享验证进程，训练和评价分别启动进程。评价从该种子权重重建模型。
3. G3 首个种子不达标时提前结束。G4 针对配对种子与可选确认集复核。跳过的 Gate 记录 NOT_VERIFIABLE。失败的 Candidate 不会写回当前 Champion。
4. CLI 退出后，已启动的监督器可继续完成工作。resume 根据在途任务和回执对账，避免重复结算。无回执且进程均已消失时按预留额度保守结算并停止。[报告导出](../../src/mle_rec/reporting.py) 可从数据库重建，编辑导出文件不会改写晋升依据。

## 跨 Campaign 状态

每个 Campaign 有自己的 harness.sqlite3、versions.git、环境指纹及逐轮工件。根目录的 knowledge.sqlite3 保存 [Memory](../../src/mle_rec/memory.py)、[Skill](../../src/mle_rec/skills.py) 版本和 [Study](../../src/mle_rec/study.py) 报告。按任务、模型和数据范围排序，跨模型经验显式标记。只有 ACTIVE 方法进入常规检索。验证研究在单独目录依次运行两个实验组，候选方法只注入 B 组。两个实验组共用同一 Agent 实现。

## 验收数据流

[端到端驱动](../../acceptance/scenarios.py) 只控制输入和故障注入。正式训练、验证及晋升通过原控制面运行。[BPR 适配层](../../acceptance/bpr_smoke.py) 将冻结输入复制到独立目录，重放读取首次归档配置。最后由 [独立核账脚本](../../acceptance/collect.py) 只读重载数据库、Git 对象、工件和 JUnit，输出可移交的 JSON。核账脚本不参与晋升。

## 安全假设

Provider 输出按不可信数据解析。Harness、Python 环境、原模型、训练入口、评价入口以及本机数据库管理员属于可信边界。独立进程、参数白名单和哈希用于约束 Agent 的能力，无法限制具备同一操作系统账户权限的任意程序。模型和入口必须经人工审查。敏感数据、密钥及 Test 文件应留在运行账户无法读取的位置。
