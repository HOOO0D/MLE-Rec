# P20.1-C0 真实运行准备审计

北京时间 2026-12-22，唯一工作区 `E:\AI\MLE-Rec`。正式运行 **BLOCKED**。本次只核验和做离线测试。未创建或执行付费实验，未签发许可。

|项目|判定|依据|
|---|---|---|
|本地启动器|PASS|独立 A 源码和批次原地复核成功。默认只读，执行入口用替身验证|
|API Key 安全注入|BLOCKED|合成凭据通过。实际 check-env 为 CONFLICT，指定键检查 MISSING，进程冲突项检查 MISSING|
|模型协议兼容性|CONDITIONAL|公开文档、费率和模拟 HTTPS 契约匹配。未验证直连、认证、响应和计费|
|数据及外发权限|CONDITIONAL|公开输入和 P7 规则匹配。只批准本地检查，衍生摘要外发和供应商使用条款尚待批准|
|环境隔离|BLOCKED|Windows 当前防火墙三个配置均关闭。没有独立身份、只读挂载及训练出站阻断证据|
|费用硬限|BLOCKED|本地上界符合要求，外部硬限、计时强停及防回滚未证实。未访问账户|
|LIVE-A 正式运行|BLOCKED|以上缺口未补齐，无本阶段启动授权|

## 本机身份和输入

初始 `git status -sb` 为 main...origin/main，未发现工作区或暂存差异。HEAD `426197fbcc4d83dfe87583e1c9465640b302da7a`，交接中的旧 HEAD 不再代表当前工作树。按外存 PIN 核验原字节与环境。

|清单|PIN|通过的实际目录|
|---|---|---|
|docs/p201/candidate-a.json|3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5|原树和 p201/ 层、runs/rc201a2、runs/paid-ae943988/source、新建 runs/cb1a780，各 139 项|
|docs/p201/candidate-b.json|8ac23c5458511e2eb88c46c2749a9f7a7f6b4e57db44751fd5b21d76d32eaed7|原树和 p201b/ 层、runs/b2src，各 192 项|

两个受信重建入口 SHA-256 分别为 `3a103a262bf9cca129a203ea115b23e899395aa2b5fca3de3e3bf46ef656ef4d`、`0a2df2d9a11292b7b4715007fe0ab70daa13f2e54be3309bc8028afd734bca2b`。Python `E:\AI\envs\torch-learning\python.exe` 3.11.17，Torch 2.14.1+cu126（仅 CPU），NumPy 2.4.6，PyYAML 6.0.3，filelock 3.32.3，pytest 9.1.1，SQLite 3.53.4，Git 2.56.1.windows.2。与候选环境匹配。

`runs/paid-ae943988/A` 的规范对象摘要、freeze.json 和外存 PIN 同为 `40e3192d0add7311be8b045572ccc8b682717bfb012dc5d73f0f8f5ffae1cbf6`。study_runner.load 重算根绑定、97 项源码和 frozen-code 镜像、环境、任务、承诺和单元。唯一 LIVE-A_17，FROZEN，未封存、无基线、0 调用、0 未决，未写批次锁。冻结日为北京 2026-12-22，regular。跨日须重新核价、另建独立批次并取得用户确认，旧批次只供审计。

仅使用同级 public 的五个已批准文件，原始记录未打印。任务为 ml100k-bpr-basket-v1，BPR-MF，12 epoch。共 943 个训练用户、1,670 个训练物品，93,975 条交互。Search 940 人、Confirm 942 人。P7 校验词表、前缀扩展、三分片 SHA-256 和公开承诺，不需要终测数据。

|文件|SHA-256|
|---|---|
|task.yaml|9b3b5bf1811134e365f21e8193332da6f0b4c854440b5ec37cf70e312b5952bc|
|commitment.json|7a469a5a423dd0b205ba147ba1cffb1c4a2dbee094f143079058b1728a9a316e|
|train.tsv|34a545d96f31291ccfd05bcfdedb718be78e7e09e67f8027f130e701d48dd93e|
|search.tsv|55d3c13d390f121831b153c8dcb933b736c956f13b602e6d246d92183c327c9a|
|confirm.tsv|373eb868ac479a0fc4570bc3ae4fd1aa13900ac64e67a9b8f95d04f9a296b04d|

## 实际路径与科研边界

- 开发根 study_runner.py 只识别 legacy 和 p7-v15。B 协议 p201-b 强制 simulate。启动器固定使用 paid 目录中 A 版 source 的 `mle_rec.study_runner.run_cell`，与该副本 study_runner.py 同入口。v15.verify、live_protocol.resolve 将旧模板 openai_compatible 替换为 deepseek，并将模板 30 次收紧至 15 次。v15.execute 先检查同日、独立 PIN 和传输授权，再进入 Harness。
- Harness 的 ExperimentManager 为该 Campaign 装配单个 ResearchAgent。campaign.invoke → live_budget.invoke → charge_call 先持久预留，再由 propose_structured 或 reflect_structured 调用 DeepSeek。egress.outbound 逐字段投影。结构化决策回 Harness 验证。5 轮、Campaign 17、训练 42/43/44。每轮唯一 Champion 父模型，最多一个正式候选，允许有据弃权，至多一次门禁约束的修复，无多选试训。自主反思可用，弃权不训练。legacy 记忆和受控评分开启，无主动工具、论文、归纳、技能验证或外部建议。
- verification.protocol、探针、首种子 Search、配对多种子和 Confirm 仍按 G0–G4 执行。adapters → supervisor → worker 分作业调用 backbone/train.py 与 benchmark_p7/evaluate.py，严格回读权重，推理模式独立评价。未见训练目录全排序 Top 10，同分按物品编号，NDCG@10 主指标，辅 Recall、Hit。最小改善 0.001，至少两胜。PromotionPolicy 决定晋升。Memory.archive 同事务归档，可产生本域语义摘要，STATIC 阻止技能归纳。无 Test 步骤。
- 研究解释限制：A 版 deepseek.instruction 已含具体评分树和数值编辑示例，可能影响选题。未增补答案、修改提示或更换版本。后续分析要区分示例复用与自主设计。若研究要求完全去除具体示例，须另审新候选与新批次。
- 公开数据条款、直连和计费见[供应商复核](provider_review.md)。控制端和子进程见[凭据边界](credential_boundary.md)。[操作手册](operator_guide.md)列出补验步骤。
