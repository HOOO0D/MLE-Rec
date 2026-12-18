# 组件能力与证据矩阵

状态按该行明确的能力判定。`VERIFIED_REAL` 有真实训练、真实服务或真实产物证据，具体对象见右列。`VERIFIED_OFFLINE` 通过离线契约或测试替身。`IMPLEMENTED` 有可执行实现但缺少充分验证。`EXTENSION_POINT` 仅有接入契约。`MISSING` 无此能力。一个组件的局部通过不外推到其他协议、并发或研究效果。

源码均相对 [src/mle_rec](../../src/mle_rec/)，测试均相对 [tests](../../tests/)。证据编号见表后。

| 模块与责任 | 输入 → 输出 | 依赖与可替换边界 | 状态与实测证据 | 回归文件与限制 |
|---|---|---|---|---|
| TaskSpec · schemas | YAML、固定路径 → 解析配置、输入散列 | MutationPolicy、可信操作者。L0 可替换入口、指标、模型与数据 | VERIFIED_REAL · B、E | test_harness、test_benchmark_p7。仅 validation，不能自动证明样本独立 |
| Harness · 实验控制 | 任务、操作、持久状态 → 记录、回执、Champion | Store、Workspace、BudgetManager、Agent、Adapter。单父串行 | VERIFIED_REAL · A、E | test_harness。恢复到阶段边界 |
| ResearchAgent · 决策 | 投影视图、证据和菜单 → 假设、动作、补丁或弃权、反思 | agent、context、Provider。允许替换提案逻辑，无验证权限 | VERIFIED_REAL · A；P7 上适应历史的 LLM 待验 | test_context、test_p8。正式装配固定 |
| Provider · 生成 | 操作与 JSON → 结构化回复、调用回执 | agent、llm、campaign。Mock、LocalPolicy 或 OpenAICompatible | VERIFIED_REAL · A、D | test_llm。第三方计费与重试依赖连接器 |
| Campaign · 有界运行 | 目标、预算、快照、任务 → 调用账本、停止原因、报告 | campaign、campaign_report、Harness。按模式配置 | VERIFIED_REAL · A、E | test_campaign。长程准入不覆盖 P7 |
| BackboneAdapter · 执行 | 任务、副本、作业、权重 → 探针、训练、检查点、评分 | adapters、supervisor、worker。替换 torch 入口或扩充工厂 | VERIFIED_REAL · B、C、E | test_torch_contract、test_amazon。工厂枚举固定 |
| Mutation · 变更约束 | 父源码、白名单、编辑 → 可审计差异和新版本 | workspace、mutation、architecture。L0 常量、L1 注册式、L2 受限补丁 | VERIFIED_REAL · E、C、D | test_evolution。L1/L2 绑定模块化 SASRec |
| Verification · 门禁 | 任务、探针、trials、确认 → G0–G4 与失败分类 | verification、probe、Adapter。模型可供样本和损失 | VERIFIED_REAL · B、E | test_verification。缺测需保留 |
| PromotionPolicy · 配对比较 | 同协议父子指标与资源 → 差值、胜数、建议 | policy、Harness。任务控制方向与阈值 | VERIFIED_REAL · B 晋升、A/E 拒绝 | test_verification、test_pipeline_closure。decide 单独调用不写指针 |
| ResearchContext · 投影 | 当前父模型、预算、诊断、检索 → 限长提案及反馈视图 | context、comparison、ablation。可关闭各类注入 | VERIFIED_REAL · A、E | test_context、test_scientific。部分分组字段固定为 NDCG@10 |
| Diagnostics · 只读统计 | 前缀、梯度、权重、评分 → 画像、曲线、分组证据 | diagnostics、训练 observer、comparison。任务可关闭 | VERIFIED_REAL · B | test_diagnostics。P7 关闭单正例诊断 |
| Memory · 归档和检索 | 终态记录、scope、查询 → episode、失败和语义引用 | memory、memory.sql、Store。可开关检索和替换 external | VERIFIED_REAL · C、E | test_memory、test_pipeline_closure。库内排序内置 |
| SkillLibrary · 生命周期 | 有来源的候选、A/B 与反证 → 版本、状态、建议 | skills、study、Memory。受控模板与激活边界 | VERIFIED_OFFLINE · F 全流程，A 仅真实生成 | test_memory、test_campaign。无真实正向激活证明 |
| Distillation · 经验提炼 | 事件、证据 ID、方法 → 候选草案或跳过 | memory.distill、distillation、campaign。规则或结构化模型回复 | VERIFIED_REAL · A 规则。LLM 提炼 VERIFIED_OFFLINE · F | test_campaign、test_scientific。草案无自动研究权限 |
| StudyRunner · 对照 | 组别、任务、搜索种子、快照 → 分组运行、封存、统计 | study_runner、ablation、heldout。显式批次和独立目录 | VERIFIED_REAL · C，E 仅单单元 | test_scientific、test_p8。旧 final 只支持 Amazon |
| FidelityObservation · 多保真记录 | 受限候选、Estimate、终态 → 单独成本和配对观测 | campaign、[P8 记录接口](../../acceptance/p8_fidelity.py)。可选可信回调 | VERIFIED_OFFLINE · F | test_p8、test_pipeline_closure。无生产代理作业 |

**细分能力。** `IMPLEMENTED` 包括 P8 路径未实训的其他四种单组配置及带价格的供应商估算在真实付费场景中的应用。`EXTENSION_POINT` 包括部分 epoch、检查点和中间诊断载荷，以及对已投影经验进行自定义筛选。`MISSING` 包括通用训练中断续训、按代理自动分配资源的持久化调度器、正式 Campaign 任意召回器注册、P7 多目标独立终测器。

- A · [P6.4 真实自主运行](../p64/evidence/README.md)，[逐轮原始摘要](../p64/evidence/acceptance.json)。
- B · [P6.2 双模型与诊断](../p62/README.md)，[BPR-MF 晋升](../p62/evidence/bpr-mf.json)。
- C · [P6.5 真实 CPU 与本地策略](../p65/evidence/cpu.json)，[迁移](../p65/evidence/transfer.json)，[终测与成本](../p65/scientific_report.md)。
- D · [P6.3 定向补丁和隔离](../p63/evidence/acceptance.json)。[P6.1](../p61/README.md) CUDA 实测配模拟 HTTP，不能当成真实服务证据。
- E · [P7 真实开发校准](../p7/acceptance_report.md)，[P8 五轮训练](evidence/campaign.json)。
- F · [P6.5 Mock 七组](../p65/evidence/mock.json)，[P6.9 回归](../p69/regression.json)，[P8 故障与复测](verification_report.md)。
- [P6.6](../p66/README.md)、[P6.7](../p67/README.md)、[P6.8](../p68/README.md) 保留独立基准校准和 Pilot 阻塞结论。它们不承担当前主基准或远端效果的验收。
