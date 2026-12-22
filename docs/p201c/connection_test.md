# C1 单次连接验证

2026-12-22 北京时间。**BLOCKED，发送前停止**。本次只完成本地准入检查和官方价格复核。没有调用 Provider、生成请求、预留预算、注入密钥或发送 HTTPS POST。未启动科研批次、读取真实推荐数据、访问账户、论文或终测资源。

## 费用核实

[DeepSeek 官方价格页](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)将 deepseek-flash 对应到 DeepSeek-V4.1-Flash-1214。按高峰人民币每百万 Token 命中输入 0.04、未命中输入 2、输出 8 计算。即使全部输入未命中，C1 规定的上界也仅为 (4096 × 2 + 512 × 8) / 1,000,000 = **0.012288 元**，低于 0.05 元。该计算以严格执行单次 Token 上限为前提。未获得独立外部费用硬限生效证据。

## 本地准入

1. C0 的 live_a.py、credentials.py、test_live_a.py 和计划文件摘要均与交接一致。仅调用 `-I -S -B ops/p201c/live_a.py check-env` 和两个诊断选项。--process 为 MISSING，表示未检出冲突名称。--key 为 MISSING，总检查为 CONFLICT。控制进程未注入凭据。未尝试旧服务密钥。
2. 核对 candidate-a.json 的外存 PIN，以及独立 source 中 deepseek.py、live_budget.py、egress.py、live_protocol.py 的文件摘要，均匹配。deepseek.py 第 21–22、295、310–311 行将输出和预约绑定到原配置。live_budget.py 固定每次预留 82,944 输入、4,096 输出，峰值预留 0.198656 元，超过 C1 的 Token 和金额限制。仅缩短提示不能约束输出或改变预约。
3. live_protocol 仅允许 LIVE-A/B/C。egress.outbound 的真实路径校验 P7 任务字段。未找到已审核、可冻结且使用独立预算的合成单次配置。没有改写常量、伪装任务、跳过投影、调用底层传输或借用 LIVE-A 预约。
4. 只读价格文档访问与模型请求分别计数。模型 POST 0，重试 0，未结算 0，本次消耗 0 Token、0 元。网络、认证、实际型号、finish_reason、JSON 和字段契约均未验证。用量、缓存、账单、延迟、请求 ID 和指纹没有远端回执，JSON 对应值为 null。

[本地预检记录](connection_receipt.json)与[独立运行根原件](../../runs/c1-40cad644e68d/connection_receipt.json)相同。该记录不代表供应商回执。
