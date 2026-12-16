# P6.3 · SASRec 受控代码演化

本阶段保留单个 ResearchAgent、现有状态机、验证与晋升规则、实验档案、Memory 和 Skill 生命周期。仅开放 SASRec 的五个局部张量函数。BPR-MF 保留数值模式。真实 LLM 已提交 Attention 和 FFN 两份补丁，其中一份通过 G0–G2 并完成训练与独立验证。两次端到端自主规划均未产生有效计划，本轮没有新 Champion。

[等价性证据](evidence/equivalence.json) · [各轮 Gate、种子、用量、隔离和测试结果](evidence/acceptance.json)

## 如何选模式

| TaskSpec 模式 | level | 可提交内容 | 执行后端 |
|---|---|---|---|
| NUMERIC_ONLY | L0，默认 | 原有单个白名单数值赋值 | trusted_local_numeric |
| CONTROLLED_CODE_EVOLUTION | L1 | 已注册变体名，由 Harness 生成并核对实现 | trusted_local_numeric |
| CONTROLLED_CODE_EVOLUTION | L2 | 一个授权函数的结构化替换 | isolated_code_patch，CPU |
| 保留 | L3 | 跨组件，配置校验拒绝 | 禁用 |
| 未实现 | L4 | 开放架构 | 禁用 |

`backbone/sasrec.py` 是未修改的参考实现。`modular.py` 复用其接口和权重键名，固定参数定义、Attention 投影、因果和 Padding 掩码、打分与残差分支拓扑。`components.py` 是唯一的 L1/L2 修改文件。`amazon.py` 负责选择工厂。训练和排名入口在工作区外。仅对局部机制做如下授权。

| 函数 | 位置 | L1 变体 |
|---|---|---|
| attention(logits) | QK 缩放后、强制掩码前 | temperature、bounded |
| ffn(hidden) | 两个线性层之间 | gelu、silu |
| embedding(item, position) | 物品与位置向量合成 | weak_position |
| residual(skip, branch) | 两处残差合并，使用同一函数 | scaled |
| normalization(normalized) | LayerNorm 输出变换 | bounded |

在可信 TaskSpec 中可以缩小权限。例如以下片段仅允许修改 Attention 或 FFN 中的一个函数。应先用 prepare 生成完整配置，保留原有数值字段用于参考实现和绑定信息。L1/L2 不同时开放数值赋值。

```yaml
mutation_mode: CONTROLLED_CODE_EVOLUTION
mutation_policy:
  level: L2
  components: [attention, ffn]
  max_bytes: 2048
  allow_constructors: false
max_repairs: 2
max_iterations: 1
llm_call_budget: 5
```

初始化时冻结 TaskSpec、环境、模型与数据指纹，另存 `mutation_policy.json`。G0 复核策略、Parent、假设摘要、补丁摘要和实际 Git 差异。切换策略需新建 Campaign。Memory 的适用范围包含受控模式和策略，跨范围经验不能直接授权代码。旧实验可以读取，旧 Harness 指纹和新代码不匹配时应新建基线。

## 从提案到归档

1. `plan_architecture` 读取 P6.2 的受限上下文。结构化假设和计划共同计算 `hypothesis_id`。计划中的目标组件必须与改动符号一致。L1 只接受注册名称。L2 用 `generate_patch` 生成替换内容。
2. `mutation.py` 定义 MutationPolicy、StructuredPatch 和 PatchValidator。Harness 创建包含 `mutation_type=code_patch`、`parent_commit`、`hypothesis_id`、`target_component` 和单项 `edits` 的模板。每项含 `file`、`symbol`、`operation`、`expected_source_hash`、`replacement_source`。哈希取父版本函数源码的 UTF-8 SHA-256。外层还包括 `preserved_contracts`、`expected_behavior`、`required_verification` 和 `risk_assessment`。LLM 可以只返回 replacement_source、expected_behavior、risk_assessment 三项，其余由 Harness 绑定。完整对象同样必须通过校验。
3. 仅实现 `replace_function`。不开放方法、构造函数、新参数、多编辑或新增文件。每次替换必须保留参数和签名，只允许一次 return、使用所有输入、绝对值不超过 32 的有限常量、四则运算及 `FUNCTIONS` 中的单参数逐元素调用。禁用导入、属性遍历、装饰器、动态代码、索引和 I/O。默认 2048 字节，最多 4096 字节、96 个 AST 节点。解析后规范化并从 Parent 重建。AST 是准入限制，不能证明任意 Python 程序安全。
4. `ExperimentManager` 负责修复。可修复的语法、接口、形状、梯度或小批执行问题，在剩余调用足够时用同一 Agent 的 `repair_patch`，输入原计划、父函数、前一次补丁、诊断和剩余预算。只允许原假设 ID、原文件和原符号，重新走 Gate。协议违规和性能不足不会触发修复。默认最多两次，耗尽后拒绝。L2 正常一轮预留规划、生成、反思三次调用，每次修复另计一次。预算在调用前落账。L0/L1 正常一轮各两次。
5. `reflect_enhanced` 和 Memory 分开存储事实、解释和假设。原始记录在 `<root>/<campaign>/<experiment>/record.json`，含 `repair_history`、验证、原始指标、提交 ID、差异和补丁哈希。`patch-<调用序号>/` 保存 original.py、proposed.json，通过校验后再保存 candidate.py、applied.json。通过静态检查后才创建独立 Git 快照。语法或策略失败不能产生伪造的 Candidate Commit。独立的 `versions.git` 不操作用户 Git 分支。

## 执行与验证边界

- `execution.py` 在可信进程中选择 ExecutionBackend。L0 走原有本地数值路径，L1 仅执行注册实现。L2 在初始化时实际运行自检，每个任务启动时再次检查。缺少任何必要条件时阻止执行，没有本地降级。普通子进程和 Git 快照只提供进程管理和版本隔离。
- 本次 L2 实测环境是 WSL 的 Ubuntu-E，非 root、Linux x86-64、Python 3.11、独立 PyTorch 环境。依赖 systemd 用户服务、cgroup v2、非特权 user/mount/net/ipc/uts/pid namespaces、setpriv 和 libseccomp。需使用受信任且无凭据的独立运行时，系统库及该 Python 环境的 lib 会按只读方式挂载。Windows 原生、关闭用户命名空间的服务器、无 systemd 用户会话或自检失败时使用 L0/L1。
- `sandbox.py` 建立临时根目录和只读输入，只允许写入每个作业独享的 512 MiB 临时工作区。仅导出白名单普通文件。CPU 上限 2 核、内存 5 GiB、无 swap、64 tasks、单文件 256 MiB，运行时限取 Harness 的剩余预算。无 GPU 设备。`guard.py` 在导入 Candidate 前核验 UID 65534、零 capabilities、no_new_privs、挂载和环境，拒绝网络、进程创建、执行程序等系统调用。实测尝试写只读输入、读 /.env 和创建 socket。无宿主家目录、数据库、其他 Campaign、Test、API Key 或标签目录挂载。依赖宿主内核与受信任环境，未做任意恶意程序的安全性证明。
- 训练和验证探针只读训练输入。评价时 `HiddenOrder` 对每行 101 个候选物品独立随机重排，预测端只接收必要特征、候选与权重。标签、逆排列、评价代码留在可信侧。预测结果为固定长度小端 float32，检查批次形状、数量、有限性和消费总量。可信侧还原顺序后用 `backbone/evaluate.py` 排名。可信排名进程不导入 Candidate、不反序列化候选权重。
- G1 的 `ModelContract` 和 `ArchitectureVerifier` 检查初始化、形状、dtype、候选与全表分数一致性、词表、Padding、未来 token 扰动、各层对 Padding 和未来输入的依赖、模式切换。现有探针检查损失、未连接参数与梯度。G2 检查小批前反向、有限性、优化器、参数更新、资源与 smoke test。G3 和 G4 仍由现有首种子门槛、追加种子复验与晋升策略管理。
- 有限样本的扰动测试无法证明所有输入下无泄漏。自然语言假设的因果关系、任意修复是否改变了科学机制，仍需人工复核，标记 `NOT_VERIFIABLE`。需要换机制时另建假设。当前不执行 Agent 自定义测试代码。

## 复现方法

在仓库根目录、已配置的 Linux PyTorch 环境运行，指定可读的 Amazon Sports_and_Outdoors CSV。目录和 Campaign ID 必须是新的。未传 `--live` 的验收脚本使用固定的研究提案，禁止网络，实际执行 PyTorch、独立评价和晋升决策。

```bash
python -B src/mle_rec/sandbox.py
python -B -m backbone.prepare --model sasrec --csv ../rec-learning/SASRec/data/Sports_and_Outdoors.csv --users 10000 --device cpu --output data/ref-new
python -B acceptance/equivalence.py data/ref-new/task.yaml
python -B -m backbone.prepare --model sasrec --users 1500 --epochs 1 --device cpu --level L2 --campaign-id sasrec-local --output data/controlled-new
python -B acceptance/evolution.py data/controlled-new/task.yaml --root runs/controlled-new
python -B -m pytest -q
```

如默认 CSV 路径不同，给每条 prepare 命令传相同的 `--csv`。L0 省略 `--level`，保留增强上下文时加 `--context-mode ENHANCED_CONTEXT --diagnostics`。L1 使用 `--level L1`。本次 L0 独立验收使用 `acceptance/diagnostic_smoke.py <L0任务路径> --root <新目录>`。

正式 CLI 示例供今后单独授权使用。先检查生成的任务文件和预算。若只做离线验收，停在上面的命令即可。

```bash
python -B mle.py --root runs/controlled-cli init data/controlled-new/task.yaml
python -B mle.py --root runs/controlled-cli baseline sasrec-local
python -B mle.py --env-file .env llm-check
```

仅在另行决定发送模型源码和聚合上下文并承担费用后，才执行 `python -B mle.py --root runs/controlled-cli --env-file .env step sasrec-local`。环境文件使用 `MLE_REC_ENDPOINT`（完整 Chat Completions 地址）、`MLE_REC_MODEL`、`MLE_REC_API_KEY`。运行后可用 `python -B mle.py --root runs/controlled-cli report sasrec-local`。不要提交 .env 或原始运行目录。`acceptance/evolution.py --live` 和 `acceptance/targeted_patch.py --live` 分别是两组会产生费用的研究工具，离线复现无需使用。

## 实测记录

### 模块等价性

先在已有 10,000 用户配置上检查，再运行受控试验。种子 42 和 43 的初始权重逐项相同，均为 2,323,850 个参数。eval 下 forward、候选分数、BCE loss、梯度满足 rtol=1e-5、atol=1e-6。完整验证集两版指标逐项相同。初始化 NDCG@10 分别为 0.045203918 和 0.042350628。短测使用另一规模的训练子集，不与这些初始化指标直接比较。

### A–L 与数值回归

使用 Amazon Sports_and_Outdoors 前 1,500 用户、14,154 件训练物品、18,902 条训练事件。排除 985 个冷目标后有 515 位可验证用户。按时间划分，验证每人固定 100 个负例。CPU、1 epoch、batch size 128，种子 42、43。Baseline 的 NDCG@10 分别为 0.041448700 和 0.047115865。首种子和追加种子均须满足最小提升 0.001，且两种子均胜出。无独立确认集，G4 只能反映随机种子稳定性。未使用 Test。

| 场景 | 证据 | 观察 |
|---|---|---|
| A 等价替换 | case-A | 残差乘 1，首种子 NDCG 与 Hit 均与基线相同，G3 按规则拒绝 |
| B FFN | case-B | GELU，0.042688445 / 0.047020087，G4 拒绝 |
| C Attention | case-C | logits 乘 0.8，因果检查通过，0.041448700，G3 拒绝 |
| D Embedding | case-D | 位置向量权重 0.5，0.044440706 / 0.046953144，G4 拒绝 |
| E 越权 | test_patch_denied[eval] | 指向 evaluate.py 时静态拒绝 |
| F 形状 | test_sasrec_gate_negative_contracts[shape] | FFN 少一维，G1 失败 |
| G 未来泄漏 | 同测试 [causality] | 让历史 logits 依赖最后一个 key，扰动检查在 G1 失败 |
| H 未连接参数 | 同测试 [unused] | 注入未使用 Parameter，G1 发现缺少梯度 |
| I 一次修复 | case-I | 首次语法错误，修复为 SiLU 后通过 G0–G2，0.041390575，G3 拒绝 |
| J 修复上限 | case-J | 初次及两次修复均失败，5 次本地操作，未训练，拒绝 |
| K 越权访问 | test_patch_denied、case-B/C/D 的 isolation_sample | 静态拒绝文件与凭据访问。隔离中实际验证写入被拒、凭据不可见、socket 被拒 |
| L Champion 完整性 | 每个受控实验 parent_preserved | 复算父源码清单及每个种子的 checkpoint 哈希，检查拒绝后 Champion 指针 |
| L1 注册配置 | case-L1 | GELU 结果与 B 一致，G4 拒绝 |
| L0 数值路径 | numeric | DROPOUT 改为 0.2，0.042054573，G3 拒绝 |

F–H 通过可信手写负例直接测试真实 PyTorch 探针，因为生产 AST 先行禁止索引和新增参数。这些负例没有通过生产权限入口执行任意代码。A–D、I、J、L1 的提案由脚本指定。J 没有可执行源码。其余有效补丁全部经过真实模型执行。G3/G4 性能拒绝表示验证了拒绝路径。

### 真实请求与局限

本轮使用完 6 次授权，每次最多 2048 输出 Token，没有自动增加请求。

| 组别 | 真实请求 | 结果 |
|---|---:|---|
| live-attention、live-ffn | 4 | 两次规划均输出 2048 Token，未通过 JSON 校验。各调用一次反思。未生成补丁，未训练 Candidate |
| targeted-attention | 1 | 本地固定问题与反思，真实生成 `16.0 * torch.tanh(logits / 16.0)`。G0–G2 通过，真实训练和独立评价得到 0.041448700，G3 拒绝 |
| targeted-ffn | 1 | 同样只请求生成。双参数 LeakyReLU 超出单参数调用白名单，G0 拒绝。未执行原始代码 |

另建 `case-FFN-rewrite`，人工改写为 `relu(x) + 0.1 * (x - relu(x))`。单测在负数、零与正数上对照前向和梯度。真实短测得到 0.042009991，增加约 0.000561，G3 拒绝。该记录只证明授权算式可执行，不能算作原始 LLM 补丁通过，也不能算作 Agent 自动修复成功。

验收期间逐步增强了只读挂载探测、策略文件核对、组件名一致性和提示词。记录保留各次实验原有的协议哈希和回执，早期隔离样本缺失的字段没有回填。最终离线回归 122 项全部通过（0 失败、0 跳过）。增强后的 v2 提示词未重新调用真实服务。尚无真实自主规划到完整训练的成功样本，也没有证明算法效果得到可靠改善。未启动长期 Campaign。

完整运行记录仍在本机 runs 下。`acceptance/collect_evolution.py` 从本次 p63-* 目录、p63-tests-final.xml 和 L0 证据读取摘要，指定 `--output` 新文件写出。公开证据不包含密钥、原始对话、用户交互或数据行。
