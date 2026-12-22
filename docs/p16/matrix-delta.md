# P15 验收矩阵的 P16 增量

基准为 [p15-v1](../p15/matrix-v1.json)。保留 R2 的签名、脚本、结论与原始记录。P15 检查器限定 R2，旧探针断言的是当时的缺口。本次变更只更新 observe 的工程判定，其余行是回归覆盖说明。未重跑旧 17 项全集。

| 任务 ID | R2 | P16 结果和范围 |
|---|---|---|
| observe | BLOCKED / NOT_CONNECTED | PASS。正式 Active 脚本 7 个动作输入，2 次父模型诊断、1 次历史对照，2 次提交均引用实际诊断。普通 Campaign 独立跑完 1 轮。手算同总体异分群、裁剪、权限、无效输入和绑定破坏均有测试 |
| base | PASS | PASS。两个新根共用同一公开任务，同种子基线逐张量、指标与门禁一致 |
| init | PASS | PASS。0.05 在 G4 被拒，0.03 通过 G0–G4，开关一致。新版两轮未另测第三轮继承 |
| history | PASS | PASS。首轮失败归档，下一轮 memory 交付 Active_17-0001，compare 读取其与基线的配对差异。未把看到历史解释为采纳历史 |
| resume | PASS | PASS。由 read 中断扩展到 diagnose 落盘后中断。前缀一致，5 次观察只执行和结算各一次 |
| off | PASS | PASS。这里对照的是 Active 组关闭诊断，保留原有 memory、submit 及反思。P15 的无历史 Agent 组没有重跑 |
| report | PASS | PASS。两个独立开发报告与 seal 复核，未填终测值。仅一个 Campaign 种子，没有收益推断 |
| score、skill、seal | PASS | 原结论保留。P13–P15 相关回归通过，仅复核本次 Study 开发封存，不扩展评分、技能或终测 |
| regularize、sample、literature、bootstrap、reservation | BLOCKED | 无变更，未扩大任务范围 |
| sources-live、model-live | CONDITIONAL | 未实跑，仍需独立授权与资源 |

## 两条对照记录

执行 `& $py -B -m acceptance.p16_observe runs/o16b54`，退出码 0。再次复现须替换为新根。[evidence.json](evidence.json) 为该根 summary.json 的脱敏记录副本，文件 SHA-256 为 `a4985c816555727583c1a5080b415ab3fc81e47ea2b94ebaa8f8dbc71cab7528`。脚本内预置精度，直接比较完整结果的规范 SHA-256。另已用 `v15.sealed` 和各自 seal 复核两组，核对提交上下文及候选 Confirm 请求，退出码 0。

| 记录 | 关闭 off | 开启 on |
|---|---:|---:|
| Provider 调用，含反思 | 6 | 9 |
| 主动观察，含 memory | 2 | 5 |
| 训练组准备秒 | 0 | 0.006891 |
| 工具秒 | 0.001880 | 0.018984 |
| Worker 秒 | 82.761458 | 83.652010 |
| 总计秒 | 82.763338 | 83.677885 |
| 基线 Search NDCG@10 | 0.149869 | 0.149869 |
| 最后 Champion Search NDCG@10 | 0.167301 | 0.167301 |

两个 records.json 的文件 SHA-256 都是 `828293fabced57be349f0dd0e19e2f830df5f67bec27793f9869039ef40bfdfe`。evidence.json 的 records 字段使用项目的规范 JSON 序列化，不含平台换行差异。开发耗时受本机并发与调度影响。离线脚本固定干预，数值提升不能归因于诊断或 Agent。
