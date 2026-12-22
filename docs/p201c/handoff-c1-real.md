# P20.1-C1 真实单次连接验证

2026-12-22 北京时间 15:30:04 完成。**PASS**。先前的 [NOT_SENT 预检](connection_test.md) 保留。本次独立运行在用户更新费用和限额要求后执行，未沿用原单测的 0.05 元外部硬限及 512 输出配置。采用 A 版原始 Provider 及预算预留，限定一次请求，未核实账户级外部封顶。

## 实际结果

|项目|实测值|
|---|---|
|协议|官方 HTTPS POST /chat/completions 一次，HTTP 200，零重试|
|请求 / 返回模型|deepseek-flash / deepseek-flash|
|参数|thinking disabled，temperature 0.3，json_object，max_tokens 4096，超时 45 秒|
|结果|finish_reason 为 stop，JSON、公开文本、字段和证据引用校验通过|
|用量|输入 602，命中 0，未命中 602，输出 186，合计 788 Token|
|Provider 用时|3283.18 ms|
|预算|原生单次预留 82,944 输入、4,096 输出、0.198656 元。结算 ESTIMATED，未决 0|
|标识|request_id 未取得。response_id 为 a93f3cf9-1510-428d-ab22-489c28304d22，system_fingerprint 为 73542ed2c8053d571c85d712aa4ac397|

按当天 [DeepSeek 官方价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 的高峰费率，未命中输入每百万 2 元，输出每百万 8 元。按 usage 计算 (602 × 2 + 186 × 8) / 1,000,000 = **0.002692 元**。未读取供应商账单。官方定价页列出的版本为 DeepSeek-V4.1-Flash-1214，响应仅报告别名。

## 验证范围

[独立启动入口](../../ops/p201c/connection.py) 使用 runs/rc201a2 的受信候选及 C0 的凭据注入。先模拟 HTTPS 并检查请求体，再用同一配置发起真实请求。预算和出站投影使用 LIVE-A 的协议字段。所有示例指标及编号均为人工构造，明确标注为虚构，不加载训练数据、正式账本或历史经验。独立测试仅调用 ResearchAgent 的 reflect_structured，复用 campaign.invoke、Harness 预约、DeepSeek Provider、外发检查、结算和 SQLite 缓存。没有创建正式 Campaign。

模型引用了 EV:champion，并指出缺少按种子配对的基线分数，无法据此确认因果关系。该回复只用于协议验证。未验证真实模型提案、候选训练、晋升或后续科研记忆环路。未修改旧候选、门禁和历史回执。C1 不计入 LIVE-A。

## 持久化与复核

- [冻结测试配置](../../runs/c1-deepseek-20261222/batch.json) 的摘要为 `852404f01d3e4a80c7a41d2736f2131db33b95a89d2e0a550dcdb3c988be6c18`。离线和真实请求体均为 2,474 字节，摘要相同。
- [脱敏回执](../../runs/c1-deepseek-20261222/connection_receipt.json) 和 [独立账本](../../runs/c1-deepseek-20261222/arms/main/main/harness.sqlite3) 已只读复核。状态 COMPLETED，一次调用，结算金额与用量重算一致。缓存反思摘要及契约复核通过。无 PENDING、UNKNOWN 或 OVERRUN。
- 此次真实调用已用完。保留独立目录作为一次性标记，不重复发送。后续正式运行需另核对批次时效、运行条件及授权。
