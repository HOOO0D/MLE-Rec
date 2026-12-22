# LIVE-A_17 基线已执行，真实研究尚未授权

**用户已在会话中确认原批次 baseline-only，批准范围已用完。** [批准范围记录](c2_baseline_consent.json)只记录本次确认，不是外部隔离、费用硬限或远端服务证明。不含模型调用、联网探活、第 1 轮决策、任何候选试训或正式五轮授权。

|项目|复核值|
|---|---|
|运行目录|`E:\AI\MLE-Rec\runs\paid-ae943988\A`|
|独立源码|`E:\AI\MLE-Rec\runs\paid-ae943988\source`|
|候选|P20.1-A，p201-a，PIN `3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5`|
|批次摘要|`40e3192d0add7311be8b045572ccc8b682717bfb012dc5d73f0f8f5ffae1cbf6`|
|价格复核日|北京 2026-12-22，冻结日相同，regular|
|计划文件 SHA-256|`291c628cc03e5c9ad7e57f6b6630d3476fce8c5ade9c6120e0aa330361fbb923`|
|当前状态|READY，未封存，Champion LIVE-A_17-0000，迭代 0，无活动作业，无预约|
|已批范围|仅原始 BPR-MF CPU 基线，三个种子，独立 Search 和 Confirm，真实 API 0 次，费用 0 元|

原版 v15.execute 在 baseline_only 返回点之前调用 live_protocol.controls，核对独立 PIN 和当日价格日期。C2 专用离线入口使用本次会话的明确授权，绑定同一 PIN、日期、启动前状态和一次性标记。复用 C0 的 load_runtime、inspect 和 execute，未通过 C0 的外部审批文件流程，未签发或冒充外部控制证明。该入口不含恢复或付费分派。所有真实模型操作仍须通过[操作手册](operator_guide.md)的独立审批和隔离验收。

**以后阶段另批**。见[真实基线](baseline_report.md)和[首轮公开预览](first_request_audit.md)。C1 仍为 NOT_SENT。凭据、外部硬限、隔离、供应商与数据使用条件、直连可用性和运行授权尚待落实。当前截止为北京时间 2026-12-22 15:58:42.763841，到期不得续租、重置时钟或复用批准。
