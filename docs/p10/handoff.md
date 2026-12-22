# P10 语义记忆与混合检索交接

## 验收结论

**本地工程验收 PASS。** 仅实施 P10。以未提交的 P9 工作树为起点，HEAD 为 `0ff5cbc736210a524d0a82359c3e5221eef33a7c`。保留了原 harness.py 和 memory.py 修改。既有 P7、P8、P9 清单、权重和历史数据库未改写。

| 项目 | 状态 | 证据及边界 |
|---|---|---|
| 工程实现 | PASS | 配置和上下文进入原 Campaign、Harness、Memory、ResearchAgent、StudyRunner。四种模式、默认回归、关闭隔离、静态技能独立开关均已测试 |
| 真实编码 | PASS | 本机 BGE 中文权重以 CPU 推理。16 条合成标注查询使用真实向量。伪向量只在单测中用于构造同分、损坏、切换及中断 |
| 主流程注入 | PASS | 离线 MockProvider 驱动原 Harness，真实 BGE 检索。在最终提案视图核对 3 条实验。另用单测确认提案与反思可显式引用已提供的记忆 |
| 权限与恢复 | PASS | 组别、时间、作用域、排除、封存、证据依赖及 Skill 状态过滤。非法召回 0。工具和反思关闭回归、未结算预留、空库、修订、删除、同分、损坏、维度错配、模型切换、中断重建和两层字节裁剪通过 |
| 旧库副本迁移 | PASS | 实际 P9 独立开发库副本重建 1 条，复查复用 1 条，原始 SHA-256 不变。另有合成旧库回归 |
| 科研收益 | CONDITIONAL | 未运行独立 Agent 策略对照。未使用真实 LLM、GPU、网络、下载或真实 Test。无真实训练收益、泛化或最佳融合权重结论 |

本期规定的工程项无 BLOCKED。真实编码器配合合成语料、Mock Agent 的实跑可以验证检索与交付，不能验证自主决策质量。

## 代码与行为

原 `Store._persist → Memory.archive → distill` 在完成归档事务时写 episodes、failures、semantic、skills。semantic 是有证据的归纳观察。Memory.match 的签名与 SequenceMatcher 只判重。上述判重和 G0–G4 晋升规则保持原义。索引在查询时按可见投影增量同步，归档不触发模型调用。

新版路径为 `ExperimentManager._recall → Memory.retrieve → retrieval.search → documents → CosineIndex.search / rank → ResearchContext.build → ablation.prepare_view（Study）→ retrieval.delivery → ResearchAgent`。提案和反思分别留痕。第一个父模型为 Baseline 时使用任务名作查询，后续优先使用当前假设或父假设与任务名，反思用当前假设。未启用新配置时保持旧查询构造。

| 配置 | 最近工作记忆 | 跨轮召回 | Skill 与旁路 |
|---|---|---|---|
| 未设置 retrieval 或 None | 原规则，最近至多 5 条 | 原 metadata、词项、失败和 semantic 路径 | 旧版作用域、Study 注入和外部接口均保持原样 |
| memory-v1 / off | 关闭 | 关闭，跳过模型、索引和外部接口 | 不给动态 Skill、历史比较、novelty、停滞回顾或上一轮反馈。只保留当轮任务、必要 Champion、当前验证及独立授权的静态方法 |
| memory-v1 / legacy | recent，默认 2 | 共用旧词项和元数据打分，在新版可见范围内排序 | 只允许符合快照和证据依赖的 ACTIVE 版本。无模型调用 |
| memory-v1 / dense | 同上 | 精确余弦，低于 0.5 的记录无资格 | 同上，不降级到关键词 |
| memory-v1 / hybrid | 同上 | 有词项交集的词项榜与通过阈值的向量榜做 RRF | 同上，未发起外部检索 |

显式版本仅适用于 ENHANCED_CONTEXT。recent 可设 0–5，先占预算，已放入近期通道的实验不再重复参与排名。静态方法独立于历史注入，仅在 Study 允许 static 且与冻结模板相符时提供。Study 的 memory=false 强制使用 off。新策略不混用旧的 transfer 通道。显式 off 与向 LLM 蒸馏历史证据不兼容。本期没有研究或修改 Skill 的生成算法。

权限先于向量读取。默认只允许本 Campaign、同 scope、已归档、早于当前轮号且不晚于建轮时间的非基线实验，排除当前 ID、隐藏或封存记录。Study 分库，另检查批次标识、Campaign ID、组开关及 sealed.json。跨 Campaign 只允许非 Study 的冻结 `grants={实验ID: 原scope哈希}`，且记录必须在新 Campaign 开始前已存在。标签为 SAME_SCOPE、CONTEXT_REFERENCE 或 CROSS_BACKBONE_REFERENCE。只取 projection 的白名单字段，不投影原始 facts、路径、模型权重或原始调用记录。失败依赖其可见实验，归纳依赖全部证据，动态 Skill 要求 ACTIVE、冻结建议与版本一致、支持和反例均可见。被撤销的版本不可从索引重新获得。

## 配置与复现

本机 Python 3.11.17，PyTorch 2.14.1+cu126，CPU，pytest 9.1.1。PowerShell 从仓库根目录执行，每次使用新目录。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'
$env:PYTHONIOENCODING='utf-8'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:OMP_NUM_THREADS='1'
$env:MLE_REC_API_KEY=''
& $py -B -m pytest -q -p no:cacheprovider --basetemp="runs/t-$(New-Guid)" tests/test_memory.py tests/test_context.py tests/test_pipeline_closure.py tests/test_p10.py tests/test_p8.py tests/test_p9.py
& $py -B -m acceptance.p10_retrieval "runs/p10-$(New-Guid)"
& $py -B -m acceptance.p10_retrieval "runs/p10-migration-$(New-Guid)" --rebuild-copy runs/p9-f350895e-e266-4580-9e78-c28cbe678367/p9-bpr-score-v1
```

两种验收命令都可追加 `--model-dir 本地快照目录`。迁移命令仅面向已完成、静止、无新检索策略的独立开发库。它只读校验任务、输入与原协议摘要，复制 knowledge.sqlite3 到新目录，按原作用域重建新索引，不恢复旧任务。线上正在写入的库不在此流程范围内。

配置示例适用于已构造的 task 和新 base 目录。

```python
from dataclasses import replace
from mle_rec.campaign import CampaignSpec
from mle_rec.harness import Harness

policy = dict(version="memory-v1", mode="hybrid", k=3, recent=2,
              min_cosine=0.5, rrf=60, grants={})
task = replace(task, context_mode="ENHANCED_CONTEXT")
spec = CampaignSpec("Local retrieval check", 240, skill_mode="STATIC", retrieval=policy)
runner = Harness.initialize(base, task, config=spec)
runner.run("baseline")
runner.run("run", 1)
```

示例使用离线 Mock 任务。Study 通过 `study_runner.freeze(..., retrieval=policy)` 显式冻结。切换模式或回退时新建任务与目录。关闭记忆用 off，恢复旧版默认路径用 retrieval=None。不要在已有任务中替换配置、源码、索引摘要或模型。

## 本地编码与索引

默认目录为 `~/.cache/huggingface/hub/models--BAAI--bge-small-zh-v1.5/snapshots/7999e1d3359715c523056ef9478215996d62a620`。本地只读取 config.json、tokenizer.json、model.safetensors。逐文件 SHA-256 见 [embedding.py](../../src/mle_rec/embedding.py) 的 FILES。后端指纹为 `ea4201787c977c84fcc2cbc2b1bbc558ca8b99292f8453c766cca488eead254c`。不执行模型目录中的代码，不读 pickle，不请求网络。缺文件、校验错误或不可用时显式报错。

该后端仅实现这一固定快照。按 tokenizer.json 的词元编号，保留大小写，分隔中文与标点，贪心 WordPiece。先截至 1024 个字符，最多 126 个正文词元，首尾 CLS 和 SEP。4 层、8 头 BERT 的 CLS 输出 512 维，L2 归一化，索引存小端 float32。查询前 512 字符。实验按假设、修改摘要、反思用换行连接，分别最多 240、160、160 字符。失败按类别、检查项、修改前 320 字符拼接，归纳取前 480 字符，Skill 按步骤、前提、预期结果拼接取前 640 字符。

SQLite 的 mem.retrieval_v1 仅在 dense/hybrid 查询时按需建立，以 owner、记录 ID 分区，保存内容指纹、向量及校验和。正文每次从原库重新投影。模型指纹、维度、规范或投影文本变化使相应缓存失效，删除和撤销在下一次同步时清除。SAVEPOINT 保护重建，损坏项重新编码，维度错误拒绝，空库无命中。精确扫描适合小库，未评估大规模成本。混合得分按每个入榜通道的 `1/(60+rank)` 求和，名次从 1 开始，缺失通道贡献 0，同分按 ID 升序。词项由原 terms 函数产生，连续中文通常视作一个词。授权后先去重，取前 k 个，逐项检查 memory_context_bytes，再受 context_bytes 和 Study 裁剪。

## 冻结评测与主链证据

[标注集](../../configs/benchmarks/p10.json) 在编码实跑前冻结，SHA-256 为 `e2d695ed5bccb9c218b3b5ef8682597787f5a89ccada94bb268a84a6bd70813e`。含 12 条可见实验及其他组、未来、异域三条诱饵。每条可回答查询只有一个正确 ID。Recall@3 的分母为 12，MRR 使用前 3 位的倒数名次，未命中计 0，分母相同。4 条无答案查询含一条无关问题和三条越权问题，只要返回任意记录即计一次误召。非法召回按候选或返回集合中不属于可见集的 ID 计数，逐查询相加。

| 模式 | Recall@3 | MRR@3 | 无答案误召 | 非法数 | 平均毫秒 | 首次毫秒 |
|---|---:|---:|---:|---:|---:|---:|
| off | 0/12 | 0 | 0/4 | 0 | 0.069 | 0.139 |
| legacy | 3/12 | 0.1528 | 4/4 | 0 | 0.510 | 0.890 |
| dense | 8/12 | 0.5833 | 2/4 | 0 | 123.567 | 1804.034 |
| hybrid | 8/12 | 0.5833 | 2/4 | 0 | 18.787 | 120.544 |

延迟含每模式首次重建，按 16 次求均值。dense 首次还包含模型及依赖加载，hybrid 复用内存模型。不能据此推断 hybrid 更快。全部模式使用 recent=0，不靠最近通道命中。此集中文词项交集少，融合未提高指标。无答案误召是可见但无关的实验，仍需谨慎使用。

同查询「负采样太耗时如何加速？」与目标按原 terms 的交集为 0。legacy 返回 0001、0002、0003，dense 和 hybrid 均将加速负采样的 0009 放在第一位，其次为误选历史正例的 0004。冷启动问题三种检索都未命中，保留在原分母中。

主流程使用冻结集首问「反传时导数过大，怎样裁剪才不会数值溢出？」。Harness 在 p10-0001 的 PROPOSAL 阶段预留 15 秒，排除自身并核对 12 条明确授权。corpus-0001「梯度爆炸导致训练发散」词项未入榜，余弦 0.548003，向量第一，RRF 得分 1/61。查询及编码耗时 198.377 毫秒。最终提供 0001、0008、0012，首条证据 ID 为 `EV:memory:798cba6e848ed4a4a3ff`。Mock 回复只引用 Champion，记忆引用列表为空。检索、提供、显式引用和实际采纳分别解释，最后一项没有测量。

- 运行根 `runs/p10-7e9a5420-3195-4a62-a72b-5afd87a3fd41` 下有 freeze.json、四个模式的逐条排名与耗时、summary.json、knowledge.sqlite3 和 p10/。p10/p10-0001/research_context_0.json 的规范对象摘要为 `1994bc55a6d7fa6c59e6d5733cff0f86c2a97cabddd067a7795784c01790fe6b`。文件字节摘要因 Windows 换行而不同。record.json 的 retrievals 分别记录提案与反思。两次本地 Provider 调用，作业与检索合计 1.980 秒。
- [evidence.json](evidence.json) 是 summary.json 的原样副本，SHA-256 为 `0b061297e2c4889aa0378e862d7d11d182656006b90d99080e6d2cd07d4e2d03`。[migration.json](migration.json) 来自 `runs/p10-migration-804f9d9f-c259-4c20-bdf5-c519c79601dc`，SHA-256 为 `35b9efb34810716c9ae3b1ff445b90d9e8bae8013f3157aad03cd7d92fac162a`。
- 修改前按上述 pytest 命令仅跑前三个文件，退出 0，12 通过、0 失败、0 跳过。开发中单跑 test_p10.py 退出 0，7 通过。最终六文件回归退出 0，38 通过、0 失败、0 跳过。最终评测与迁移均退出 0，git diff --check 退出 0。
- 开发阶段首轮驱动退出 0，但词表分行导致编号偏移，指标作废。修正为直接读取 tokenizer.json 并验证已知词元后，冷启动查询未达到阈值，注入断言退出 1。随后将演示改为首问，并用任务名代替 Baseline 占位文字作为首轮查询，重新验证交付。16 条评测文本、标签、阈值及权重均未变。

## P12 / P13 可复用接口

- `embedding.Encoder` 约定 fingerprint、dimension、encode(texts)。`retrieval.Document` 携带通道、ID、受限正文和编码文本。`CosineIndex.search` 与 `rank` 分离索引和排序。更换后端需新版本和新指纹。
- 受信控制器用 `Memory.retrieve(task, state, text, exclude=..., trace=..., rebuild=True)` 重建当前授权分区，默认增量。禁止将 task、state、权限、数据库句柄或重建开关交给 Agent。旧 CLI 的 episode 等命令属于操作者接口。
- 未来主动查询仅暴露 `ExperimentManager.query_memory(query)` 的文本参数。由已持有 runner 锁的控制器在活动 PROPOSAL 或 REFLECTION 持久化边界调用，调用后从 Store 重新读取行。最长 512 字符，复核 Campaign 签名，同一权限和字节边界。预留与实际耗时写 events 和 retrievals，计入原实验及 Campaign 秒数。进程失联留下 PENDING 时按整笔预留保守结算。当前没有注册远程工具。
- 新增文件为 src/mle_rec/embedding.py、src/mle_rec/retrieval.py、acceptance/p10_retrieval.py、configs/benchmarks/p10.json、tests/test_p10.py 和 docs/p10 下本交接与两份证据。P10 只接入了已有 memory.py、context.py、harness.py、ablation.py、campaign.py、study_runner.py。未提交、发布或开始后续阶段。
