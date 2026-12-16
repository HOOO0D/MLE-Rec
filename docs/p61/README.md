# P6.1 · 真实 API 连接与 SASRec 第一轮

在仓库根目录使用 PowerShell。只想验证代码时可直接跳至文末的离线验收。本次开发没有连接真实服务商。

## 1. 填写本地配置

当前工作区已经预留 `.env`。新检出仓库时才需要从模板创建。不要覆盖已有文件。

```powershell
Set-Location E:\AI\MLE-Rec
$py = 'E:\AI\envs\torch-learning\python.exe'
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
notepad .env
```

其他机器请把 `$py` 改为装有项目依赖的 Python 3.11+ 路径。按服务商提供的实际值填写以下三行。示例域名仅说明格式。

```dotenv
MLE_REC_ENDPOINT=https://provider.example/v1/chat/completions
MLE_REC_MODEL=your-model-id
MLE_REC_API_KEY=
```

- 把密钥填在第三行等号后。只在本机编辑 `.env`，不要改 `.env.example`，不要用命令行参数传密钥。`.env` 是明文文件，已被 Git 忽略。多人共用机器时可改用安全注入的进程环境变量，省略所有 `--env-file .env`。
- 连接器向填写的完整 HTTPS 地址 POST，使用 Bearer 鉴权、Chat Completions 消息、`response_format={"type":"json_object"}` 和 `max_tokens`。它不补路径，不接受 URL 凭据、查询串或重定向。使用兼容这些字段且有权调用的模型。
- 文件按 UTF-8 读取，每行一个键值，允许整行注释和配对引号。不执行脚本、变量替换或行尾注释。只有显式传入 `--env-file` 才加载。文件中的五个设置整体替代进程同名变量，空值不会回退到其他密钥。
- 可选字段 `MLE_REC_INPUT_USD_PER_MILLION` 和 `MLE_REC_OUTPUT_USD_PER_MILLION` 同时填入每百万输入和输出 Token 的美元单价，或同时留空。估算为两项用量乘单价之和除以一百万。缓存、分段价格及其他费用未单独建模，实际费用以服务商账单为准。未提供用量或价格时对应结果显示为 unknown 或 null。当前硬预算使用调用次数，不能代替账户金额上限。

## 2. 从本地检查到一次真实请求

先运行无网络检查。出现 CONFIG_OK 且 requests 为 0 后再继续。这一步无法判断鉴权是否成功。

```powershell
& $py mle.py --env-file .env llm-check
```

确认目标服务和可接受费用后，单独执行以下命令。一次请求只发送固定 JSON 指令和空对象，不读取实验、模型或用户数据。探测上限 128 个输出 Token，超时 45 秒，不自动重试。它独立于 Campaign 的调用额度，可能产生费用。

```powershell
& $py mle.py --env-file .env llm-check --live
```

正常时返回 `status=OK`、`requests=1`、请求模型、延迟及可用的 Token 和费用数据。服务必须返回可解析为 `{"ok":true}` 的消息。通过只表示这次小请求成功，完整实验还要求模型能接收更长上下文并遵循研究提案格式。

## 3. 准备 Campaign

本机已在 `runs/p61/p61-sasrec` 跑完新基线。执行以下命令可只读检查状态。

```powershell
& $py mle.py --root runs/p61 status p61-sasrec
```

如果已有 READY 基线，直接进入第 4 步。其他机器或新检出没有本地运行记录时，执行下面的初始化流程。更改 Harness、Python 环境或数据后需使用新的 ID、数据目录和运行目录。使用 CPU 时把 cuda 换成 cpu。

```powershell
& $py -m backbone.prepare --model sasrec --csv ../rec-learning/SASRec/data/Sports_and_Outdoors.csv --output data/p61-sasrec --campaign-id p61-sasrec --device cuda --users 10000 --epochs 3
& $py mle.py --root runs/p61 init data/p61-sasrec/task.yaml
& $py mle.py --root runs/p61 baseline p61-sasrec
```

初始化和基线不依赖密钥。沿用 [P5 数据和门控协议](../p5/README.md)，两个种子为 42、43，NDCG@10 改善门槛为 0.001。每个 Campaign 最多 5 轮和 12 次调用，每轮最多一次实现修复。

## 4. 执行第一个真实候选

这一步会向指定服务发送可编辑的 SASRec 源码、指标、预算、相关实验摘要、记忆与 Skill。先确认这些内容允许发给服务商。独立的 `runs/p61` 不包含 P5 或离线模拟提案。训练和评价子进程不会继承 MLE_REC 凭据。

```powershell
& $py mle.py --root runs/p61 --env-file .env step p61-sasrec
& $py mle.py --root runs/p61 report p61-sasrec
Get-Content -LiteralPath runs/p61/p61-sasrec/report.md -Encoding utf8 -TotalCount 35
```

- 一轮通常调用两次。plan 一次性返回假设、实验方案、改动摘要和一个数值修改，reflect 在判定后生成反思。每次请求最多 2,048 个输出 Token，45 秒超时。允许修改 DIM、HEADS、BLOCKS 或 DROPOUT 中的一个，禁止任意生成脚本。
- 核对报告的 LLM usage、Decision 和 Verification，查看 `p61-sasrec-0001/record.json` 的 hypothesis、plan、code_diff、trials、reflection 和 llm_calls。即使指标未提升，只要请求、训练、评价和归档均正常，REJECTED 也是有效科研结果。注意排查 INVALID_RESPONSE 或 Fallback，不能仅凭 CLI 正常退出认定 LLM 通过验收。
- 确认首轮记录后可运行 `& $py mle.py --root runs/p61 --env-file .env run p61-sasrec -n 2` 追加两轮。每次尝试发送前记账，失败和中断也占用次数。用量合计有任何一项缺失时，该项总计标记 unknown。

## 5. 故障排查与恢复

| 现象 | 处理 |
|---|---|
| missing provider settings | 检查文件路径、三个必填字段和全局参数位置 |
| HTTP 401 / 403 | 核对密钥、服务权限和模型授权 |
| HTTP 404 | 核对完整接口地址和模型 ID |
| HTTP 400 / invalid provider JSON | 检查 JSON 模式、max_tokens 和回复结构，排查输出截断或代码围栏 |
| HTTP 429 / 连接超时 | 检查配额、限流和网络。先看 status，避免连续扣费 |
| provider model, endpoint, prompt or pricing changed | 恢复原设置，或新建 Campaign。可在原服务上轮换密钥 |

遇到 HTTP 或网络失败且重试预算充足时，Campaign 在当前阶段暂停，CLI 返回错误。修复后手动恢复会重新发送当前请求并占用一次额度。若停在反思阶段，不会重复训练或晋升。报告中的 PENDING 表示只保存了请求预留，无法确定服务端是否已计费。预算不足时安全终止或保存回退反思。

```powershell
& $py mle.py --root runs/p61 status p61-sasrec
& $py mle.py --root runs/p61 --env-file .env resume p61-sasrec
```

## 6. 离线验收

```powershell
& $py -m pytest -q tests/test_llm.py --basetemp="runs/p61-test-$(New-Guid)"
& $py acceptance/amazon_smoke.py data/p61-sasrec/task.yaml --root "runs/p61-offline-$(New-Guid)"
```

第一条在 HTTP 层拦截请求，验证本地检查、模拟探测响应、异常 JSON、密钥脱敏、调用预算、暂停恢复和三轮 Mock 研究。第二条使用真实 Amazon 数据与 PyTorch 训练，只有 HTTP 回复为预设内容。两条均不读取本地密钥文件。验收时 CUDA 基线的平均 NDCG@10 为 0.044397，两个固定提案首种子分别为 0.045989 和 0.042046，均在 G3 未达到相对同种子基线 0.045665 的绝对增量要求。四次模拟调用已记录，未返回 Token 用量，费用未知。
