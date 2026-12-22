# DeepSeek 与 MovieLens 公开条款复核

2026-12-22 北京时间。仅使用获批官方公开文档，无账户查询、端点访问、连接测试或论文检索。

## 适配器

[模型与价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)列出的 Flash 为 DeepSeek-V4.1-Flash-1214，请求 ID 为 `deepseek-flash`，上下文 1M，最大输出 384K。与 A 版 p201-deepseek-v2 一致。本次未更换模型或修改定价版本。别名和指纹不能单独证明实际权重版本，实收型号与版本须另核。

- [Chat Completions](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) 对应 api.deepseek.com:443 上的 HTTPS POST /chat/completions。发送 system 和 user 两条消息，非流式，不带 seed、tools 或历史聊天。[JSON Output](https://api-docs.deepseek.com/zh-cn/guides/json_mode/) 支持 response_format.type=json_object，消息须明确要求 JSON。stop 也可能只有空格。拒绝空白、重复键、截断、错误 schema、多 choice 及工具调用。
- [思考模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)默认开启。显式 thinking.type=disabled 优先，temperature=0.3 在非思考模式生效，思考时忽略。Flash 非思考的 top_p 固定 1。未传 reasoning_effort。若无显式 thinking，none 关闭，low/high/max 开启，默认强度 high。兼容 minimal→low、medium/xhigh→high。max_tokens 范围 1–393216，本批 4096。
- [user_id 隔离](https://api-docs.deepseek.com/zh-cn/quick_start/rate_limit/)支持 KV、安全和调度分区。由批次摘要与角色生成匿名标识，不含行为用户 ID。账户额度仍须独立控制。[硬盘缓存](https://api-docs.deepseek.com/zh-cn/guides/kv_cache/)按前缀命中，闲置缓存通常几小时至几天清理。不能据此推定业务数据、日志的统一删除期限。
- finish_reason 只接受 stop。length、content_filter、tool_calls、insufficient_system_resource、aborted、未知值均停止。usage 检查 prompt_tokens、completion_tokens 和可用的 total_tokens。prompt_cache_hit_tokens 与 prompt_cache_miss_tokens 须同时出现且和等于输入，二者均缺按全未命中估算。用量不明、型号不符、401/403、429 或超时均不自动重试。

## 预算核算

[官方人民币报价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)按百万 Token 计。北京时间周一至周五 09:00–12:00 和 14:00–18:00 为高峰，排除中国法定节假日。周末、法定节假日及其余时间为空闲。冻结日为周二，批次声明 regular。未在允许域名之外查节假日日历，执行前由操作者复核。

|时段|命中输入|未命中输入|输出|
|---|---:|---:|---:|
|高峰|0.04|2|8|
|空闲|0.02|1|4|

每次完整请求体最多 81,920 字节，另预留 1,024，按 82,944 输入、4,096 输出保守预留。每次高峰全未命中上界为 (82,944 × 2 + 4,096 × 8) / 1,000,000 = 0.198656 元，15 次共 1,305,600 Token、**2.979840 元**。与原上限一致。字节预留无法保证服务端分词。回执按本地时段估算，守限按高峰全未命中。实际扣费时点未知。任何涨价、型号或时段变化均先停，重新核价、定版和审批，禁止自行加钱。

## 传输环境

Windows 系统代理启用，未见 PAC，Python urllib 可发现 HTTP、HTTPS、FTP 代理。A 使用 http.client.HTTPSConnection 直接连接，不做系统代理发现，不跳转、不回退。活动虚拟接口地址及其 DNS 服务器在 198.18.0.0/15 段，符合虚拟网络环境特征。本地缓存未取得目标域名有效记录，未发起 DNS 查询，无法确定目标是否返回虚拟地址或 VPN 是否接管直连。文档访问结果不能证明本机模型连接。只依赖显式代理的环境可能失败。

OpenSSL 3.5.9。SSLContext(PROTOCOL_TLS_CLIENT) 加载默认证书，check_hostname 开启、CERT_REQUIRED，模拟 HTTPS 验证了此配置。未核远端证书、路由、代理解密或实际 TLS 握手。须核准控制端出站和系统信任库，拒绝非授权代理与证书替换。不改 DNS、系统代理、TLS 或 HOST。若外部硬限方案必须改端点，当前冻结版不兼容，需另审版本。

## 数据使用

[开放平台服务协议](https://cdn.deepseek.com/policies/zh-CN/deepseek-open-platform-terms-of-service.html)要求开发者具备输入处理权利和合法性基础。[境内开放平台隐私政策](https://cdn.deepseek.com/policies/zh-CN/deepseek-open-platform-privacy-policy.html)于 2026-11-11 生效。本次直开失败，通过限定官方域名的索引正文核对第七、九章。无其他书面约定时，加密和去标识化后的输入输出仍可能用于开发、训练、评估与改进。境内个人信息按目的所需最短期限保存，受法定例外约束。未确认固定的 API 业务数据留存上限、零保留或免训练承诺。核对具体适用合同，项目要求免训练时须取得书面保证。

[GroupLens ML-100K README](https://files.grouplens.org/datasets/movielens/ml-100k-README.txt)允许有条件研究使用。发表需致谢并引用 Harper 与 Konstan (2015)，不得暗示背书、未经许可再分发或从事未经许可的商业及创收使用。原始集合与本地 P7 训练词表规模不同。条款未给出向第三方模型发送衍生科研摘要的明确许可。由数据负责人评估具体字段和用途，有疑义先向权利人确认。付费使用 API 本身不足以判断研究是否商业。未外发数据。
