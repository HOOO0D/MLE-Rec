# P8 端到端 Campaign 验收

**本地策略与真实训练通过。新基准上的真实 LLM 自主运行待授权。** [逐轮 JSON](evidence/campaign.json) 从封存后的 SQLite 只读导出。[入口](../../acceptance/p8_campaign.py) 与 [导出器](../../acceptance/p8_evidence.py) 可分别复跑、复核。

## 两条独立证据链

1. [P6.4 v6](../p64/evidence/README.md) 的真实 Research Agent 在原 SASRec/L2 任务完成单轮、5 轮 Pilot 及 10 轮 Full。Full 有 9 轮训练、1 轮无效补丁，33 次请求含 5 次无效，219,760 Token，274.0 秒墙钟，CPU 作业占用 125.76 秒，`MAX_API_CALLS` 结束。金额缺少单价，不能补零。历史授权不延续。Pilot 有实际暂停与恢复。
2. P8 重新验证 P7 的 MovieLens 100K、BPR-MF、L0、12 epoch、CPU，训练种子 42/43/44，搜索种子 801。`G4_801` 是对照组 G4，注入 Memory 和三个静态方法。每轮 LocalPolicy 依轮号从同父菜单选择，假设为 `Frozen parent Offline interface fixture`，反思引用 `EV:champion`，标记 `No agent quality evaluation.`。投影中的历史与失败可用，固定策略未据此推理。P8 没有发送远端请求。

## 真实验证轨迹

Search / Confirm 列是已执行种子的 NDCG@10 算术均值。单种子列对应 seed 42。未执行的评分留空。父模型与每轮结束后的 Champion 均为 `G4_801-0000`。轮号补足四位组成实验 ID。全部通过 G0–G2。各轮的 Git、修改、三个指标、权重、耗时、门禁、反思与记忆明细见 JSON 的 `rounds`。

| 轮 | 修改 | Search 种子数 | Search | Confirm | 工作进程秒 | 结果 | 检索到的实验轮号 |
|---:|---|---:|---:|---:|---:|---|---|
| 0 | DIM 32，INIT_STD 0.1 | 3 | 0.06475800 | 0.06097426 | 51.20 | 基线 G4 通过 | — |
| 1 | DIM 16 | 1 | 0.06491892 | — | 17.45 | G3 拒绝 | 仅近期基线 |
| 2 | DIM 64 | 1 | 0.06135200 | — | 17.85 | G3 拒绝 | 1 |
| 3 | DIM 96 | 1 | 0.06128295 | — | 17.73 | G3 拒绝 | 2、1 |
| 4 | INIT_STD 0.01 | 3 | 0.06546569 | 0.06375204 | 54.43 | G4 拒绝 | 3、2、1 |
| 5 | INIT_STD 0.03 | 1 | 0.06560075 | — | 18.46 | G3 拒绝 | 4、3、2、1 |

- 重新训练的基线在两个验证段、三个种子、三个指标共 18 项均与 [P7 表](../p7/baseline_results.csv) 匹配，容差小于 1e-12。共 10 次种子训练，含基线三次。权重哈希经逐项回读。
- 第 4 轮首种子有利。追加种子相对基线分别为 −0.00091339、+0.00104383，追加均值约 +0.00006522，全体均值提升 +0.00070768，两者都不足 0.001。Confirm 有利也不能覆盖 Search 复验失败。第 5 轮首种子只提升 0.00086131。所有候选均为 PERFORMANCE_FAILURE，未发生模型作业异常。
- 每轮都有 `plan_enhanced` 和 `reflect_enhanced`，写入独立 episode 和失败证据。第五轮投影中 `experiments` 有四条，`failures` 有三条，体现近期历史、检索和字节裁剪的区别。没有触发动态提炼。未读取 Test 标签。
- 候选上限由 10 收紧到 5。单作业 120 秒、单实验 600 秒、Campaign 作业与墙钟各 3600 秒。`live=false`、CPU 和本地策略将实际可用的请求、Token、费用、GPU 秒限制为零。账本继承任务的 30 次名义请求槽，未配置线上报价和 Token 限额，不能原样转为在线任务。
- `COMPLETED / iterations`，177.112968 秒累计 CPU 作业占用，271.825559 秒墙钟含中断。`gpu_seconds` 沿用通用设备占用字段。共 0 次 API、0 Token、0 美元 API 费用，未计本地硬件电费。

## 中断记录

第 4 轮提交后，工作区 `cli.py` 新增注释。下一轮因 `source, split or environment changed` 在创建候选前停止。冻结源文件与基线 Git blob 一致。使用批次 `frozen-code/src` 和原始公开任务路径，通过 `study.load`、P7 verify、驱动与基线检查后调用 `run_cell(..., resume=True)`，未修改指纹。首次检查使用了快照目录下不存在的 P7 表，读取失败，未启动作业。改用原 P7 表核对后仅追加第 5 轮。恢复前后前五条记录的 digest 一致，均为 `d776bc58d4f23aba2576b13809fe8448928d8d5aafe706ded15caef57b06b21e`。当时没有 active job，READY 边界的 resume 未单独持久化为 intervention。完整历史和胜者摘要见 JSON 的 `seal`。

本地完整轨迹位于 `runs/p8-accept/arms/G4_801/G4_801`。批次摘要 `0e8d62cb066a6d4d58dd483f56288d3364de5f9a7fb9e681759bc4db93aa30df`。其他机器复跑应比较指标、门禁和记忆来源，绝对路径与计时参与摘要，不应要求重建同一个批次哈希。
