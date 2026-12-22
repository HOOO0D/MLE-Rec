# 待授权的最小真实模型补验

**NOT_RUN，当前没有执行授权。** 目标是核对同一个真实 Research Agent 在三轮里使用受限评分树、主动工具、历史证据和反思，允许有据弃权。仅作可操作性检查，不估计收益。

1. 预定一个支持 JSON、seed 和使用量回执的受控 OpenAI 兼容网关，模型标识拟固定为 `gpt-4.1-mini-2025-04-14`。这只是拟选型号，须先确认网关实际支持、版本、价格、外发范围和数据许可。不能自动换模型。独立审批真实模型、受信网关和公开任务数据外发，不读取本地 .env。由运行方注入 MLE_REC_ENDPOINT、MLE_REC_MODEL、MLE_REC_API_KEY 及 MLE_REC_INPUT_USD_PER_MILLION、MLE_REC_OUTPUT_USD_PER_MILLION。只留脱敏端点指纹、版本和账单。
2. 另行批准 P11 最小实采或提供已经审核、来自真实实采的 Europe PMC 固定快照。一次允许的公开查询和一次范围内读取，不传私有路径和指标，冻结版本、许可、正文片段、引用和 SHA。实采的请求和费用单列。无符合授权的快照则不启动本组。正式 Study 禁止动态外联资料。审批前不得用 fixture 替代。
3. 使用重新核对过的 P7 主任务 train/search/confirm 与公开 commitment.json。确认本地 BGE 三份文件、源码清单、CPU 预算、日志脱敏和网络白名单，确保真实终测区及任何结果均未挂载。候选目录和密钥必须对训练子进程隔离。单 Campaign 种子 17，训练种子 42、43、44，三轮，单轮最多一次提交。第 3 轮后不安排独立技能验证和激活。
4. 本地上限为 30 次模型调用、60000 合计 Token、最多 2048 输出 Token 每次、3 美元、1800 秒墙钟，零自动重试。动作上限每轮 6 步、4 次工具，另计反思与可能的归纳。网关须提前配置独占项目硬上限 30 次、60000 输入输出合计 Token、3 美元、30 分钟自动失效且禁用网关重试。即使本地计费估算偏低也不能越过网关限制。无硬限额、缺价格或无法审计则不运行。
5. 在网关和脚本两侧核对用量。遇到版本不符、证据越权、来源漂移、未知调用结果、费用或 Token 缺失、隔离失效或任一上限，立即停止，保留现场对账。不可盲重试、续费或改写批次。未满三轮或无真实评分树生成、无主动观察后提交则该项继续 CONDITIONAL。另记拒绝、合法弃权和无改进。

仅在全部条件另行获批并满足后可采用以下最小命令。使用经批准的变量指向新根、公开输入和固定语料，核对每一步返回码再前进。禁止执行终测，不传任何 vault 路径。

```powershell
& $py -B study_runner.py --root $newRoot freeze $publicTask --protocol p7-v15 --live --commitment $publicCommitment --corpus $approvedCorpus --groups IntegrationBGE --seeds 17 --rounds 3 --wall 1800
& $py -B study_runner.py --root $newRoot run IntegrationBGE_17 --live
& $py -B study_runner.py --root $newRoot seal
& $py -B study_runner.py --root $newRoot report --output $newReport
```

真实技能处理另需受信的已验证建议、单独审批生成与验证成本及独立 A/B 证据。上述最小运行不会解决该缺口，也不包含完整科研矩阵。
