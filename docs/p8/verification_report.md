# 可信性与回归验收

2026-12-18，CPU，禁用 pytest 自动插件，真实服务调用为零。[完整命令](reproducibility_report.md)。测试通过说明特定路径得到覆盖。

| 运行 | 实际结果 | 如何处理 |
|---|---|---|
| 开发目录原 168 项 | 167 通过，1 失败，411.67 秒 | test_crash_after_promotion 检出 Harness 字节变化 |
| 同期新增三项 | 2 通过，1 失败，51.45 秒 | test_selector_controls 在批次加载时检出同一漂移 |
| 独立冻结副本 runs/p8-rc | **171 通过，0 失败，0 跳过，448.62 秒** | 从批次快照取 49 项固定文件，重新运行完整套件。未修改期望指纹 |
| 增强 HTTP 断言后复跑 tests/test_p8.py | **3 通过，51.64 秒** | 使用冻结核心，在 G1–G4 投影上额外回放规划与反思。全量计数已含这三个用例，不累加 |
| 独立命令预检 | 主基准准备、校验，Mock init/baseline/step/history 通过。G0_17、G1_17 均 COMPLETED，零 API，封存与报告通过 | 根目录旧 study_runner.py 导入 TRANSFER 失败。保留指纹，交付已运行的[模块调用](research_extension_guide.md)。预检不训练新推荐模型 |

## 故障与保护

用例名可在 [tests](../../tests/) 搜索。工程故障注入和历史实测分列，测试替身不产生科研结果。

| 必验行为 | 离线复测与预期 | 真实补充证据 |
|---|---|---|
| 非法配置 | test_task_validation、test_p7_acceptance_rejects_overlap_and_unregistered_arms，非法任务、目录重叠和未支持组别拒绝 | P7 公共任务校验通过 |
| 越权改码 | test_unsafe_change_is_protocol_violation、test_g0_blocks_tampering、test_evolution.py，拒绝受保护或越界编辑 | [P6.3 隔离与静态检查](../p63/evidence/acceptance.json) |
| 无效候选归档 | test_invalid_stops_without_training，保留失败，零训练 | [P6.4 Full 第 1 轮](../p64/evidence/README.md) |
| 训练异常保留 Champion | test_g3_training_error，注入发散，失败门 G3，索引仍 0 | P8 仅性能拒绝 |
| API 故障和超时 | test_provider_pause_resume_budget_and_no_secret、test_authentication_pauses_and_resume_does_not_rebill，模拟 429、超时、鉴权失败 | P6.4 存在无效回复与有限重试 |
| 预算耗尽 | test_campaign_budget_exhaustion、test_budget_uncertainty_and_wall、test_cost_cap_does_not_treat_unknown_usage_as_free、test_worker_timeout | Full 达请求上限，P8 达轮数上限 |
| 中断后恢复 | test_kill_cli_during_training_and_resume、test_crash_after_promotion、test_atomic_recovery | Pilot 主动暂停恢复，P8 READY 边界恢复 |
| 避免误重复 | test_long_rejects_duplicate_reports_and_skill_snapshot、test_interrupted_reflection_reuses_committed_operation、test_readonly_retry_does_not_replay_workers | P8 前五条 digest 不变。跨 Campaign 只标记，见 P6.4 第 10 轮 |
| 数据与评价不可篡改 | test_evaluator_change_blocks_promotion、test_task_and_vault_contract、test_campaign_tamper_blocked | P8 检测源码漂移后拒绝继续 |
| Agent 不能伪造分数 | test_agent_cannot_claim_pass_or_edit_verifier、test_validation_metric_contract、test_proxy_cannot_supply_a_missing_trial | P8 评分来自训练后独立加载 |
| 未确认不晋升 | test_confirmation_enforcement、test_item_bias_candidate_with_separate_confirmation | [P8 第 4 轮](campaign_acceptance.md) 未复验达标 |
| 终测隔离 | test_temporal_partitions_and_no_future_vocabulary、test_task_and_vault_contract、test_full_catalog_ties_and_partial_multi_hit、test_no_unfrozen_or_partial_batch | P6.5 独立终测，P8 仅传入承诺并核对研究视图，无终测得分 |

封存后不能继续同一批次，见 `test_selector_controls`。`test_optional_proxy_join_and_disabled_parity` 验证关闭等价、投影副本、错配、提前拒绝与完整结果配对。成功与拒绝各走一次，代理值不会写入实验记录。测试不覆盖恶意本机操作者、服务端恰好一次执行或实际外部账单。
