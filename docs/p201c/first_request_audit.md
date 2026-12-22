# 首轮请求离线预览（未发送）

2026-12-22。以正式 Champion 和本批只读记忆库为输入，使用原 ResearchContext、retrieval、prepare_view、egress.outbound、deepseek.instruction 和 _encode 在内存重建首轮两条消息及完整 JSON。没有建立第 1 轮实验、调用 Agent、注入密钥、申请预约或向模型发请求。仅保存[脱敏审计](../../runs/paid-ae943988/c2_audit.json)。预览不含实际检索耗时，未来计时字段、大小和摘要可变化。

|项目|本次预览|
|---|---|
|本地上下文|9,417 字节|
|system / user 内容|2,380 / 2,007 UTF-8 字节|
|完整 JSON|4,988 UTF-8 字节，实际分词量未知|
|请求体 SHA-256|51a3f0679abb04df7cc9ddffeecdc06521cfd41a12890f24717827e18f42e640|

实测 16 个顶层字段。非空字段为 operation、task_specification、research_objective、champion_summary、remaining_budget、verification、score_contract、backbone_structure。其余八项 active_skills、recent_experiments、retrieved_memory、dataset_profile、training_diagnostics、gradient_statistics、embedding_statistics、evaluation_diagnostics 均为空。验证项仅允许 G0–G3，检查可编辑设置与父模型一致。未检出本机路径、TSV、认证字段或 Confirm 指标。首轮视图按进入本轮后的状态计算，iterations=4 是该轮之后的余额。正式数据库仍为 0 轮。模型视图的预算实际只含 iterations、calls 和 seconds，Token 和费用由本地账本独立控制。

- 复核 source/src/mle_rec 的 live_protocol、egress、deepseek 和 live_budget。单 Research Agent，五轮，单父、每轮最多一个正式候选，可弃权。只允许单一数值设置或受控评分树。研究记忆与自主反思开启，主动工具、论文、技能归纳和独立技能验证关闭，不允许任意 Python 编辑。
- plan_enhanced 经 egress.outbound 重建任务摘要、目标、父模型 Search 汇总、预算、受限近期历史和同域记忆、可用的受控测量、评分契约和可编辑字段。技能列表为空。禁止原始记录、源码正文、绝对路径、凭据、私有数据库、跨组信息、Confirm 明细与 Test。晋升状态和已有提示中的具体编辑示例需列入正式外发及研究偏差审核。
- deepseek-flash，JSON Object，thinking disabled，temperature 0.3，max_tokens 4096。两条消息，按批次和角色派生匿名 user_id，无远端 seed、工具或自动重试。没有注入凭据。
- 视图上限 65,536 字节，完整 JSON 上限 81,920 字节。每次预留输入 82,944、输出 4,096，合计 87,040 Token，按高峰全未命中预留 0.198656 元，超时 45 秒。字节预留不代表服务端实际分词。

北京 14:47:05 复算，剩余 15 次、1,305,600 Token、2.979840 元、CPU 计量 3,549.41965 秒、墙钟 4,297.75 秒。墙钟自 14:42:27.763841 开始，绝对截止为 2026-12-22 15:58:42.763841，含人工等待。后续以原始截止时间减当前时间为准，耗尽即停。不能用预览作为批准或重置时间的依据。
