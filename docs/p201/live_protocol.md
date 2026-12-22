# P20.1-A｜冻结的 P7 研究运行协议

本阶段只做 CPU 离线工程验收，不批准付费调用、真实论文采集或真实 Test。下列路径相对**独立重建后的候选根目录**；原 P20 工作树的同名入口仍属旧版。一次冻结只有一个单元、一个独立新根目录、一个主 Campaign。不提供自动运行矩阵。

## 运行设计

`study_runner.py` → `mle_rec.v15.freeze_batch/resolve` → `study_runner.run_cell`（批次锁）→ `v15.execute` → `Harness` → `ResearchAgent` → `DeepSeek`。模拟与真实均使用该链；不是 `offline_reply`，不传 `replies`，不继承 P20 决策脚本、P19 bootstrap、P18 请求窗口或传统 OpenAI 兼容服务配置。

| 单元 / cell | 主轮上限 | 主调用上限 | 输入与决策 |
|---|---:|---:|---|
| LIVE-A / `LIVE-A_17` | 5 | 15 | 历史记忆、结构化提案、受控评分表达式、反思；最多一次提交前修复。无主动工具、论文、技能。 |
| LIVE-B / `LIVE-B_17` | 5 | 30 | 主动记忆与 P16 诊断、冻结论文证据、P17 负采样、反思与研究轨迹。无技能。 |
| LIVE-C / `LIVE-C_17` | 6 | 37 | 与 B 相同的采样、诊断、记忆及轨迹，无论文。第 3 轮才可请求一次技能归纳；从空技能库开始。 |

B/C 冻结为 6 步、最多 4 个工具、一个终止决策、预留反思，无修复。C 的独立验证至多一次，每臂 3 轮、18 次调用；角色 `A` 无建议，`B` 仅获待验证建议，均为 STATIC，独立根和缓存，不归纳。无候选时不启动验证。主流程只允许经校验的本批次技能进入第 4 轮起的快照，实际可见与采纳须分别核验，模拟不构成真实资格。

**动作空间限制：** P17 指数仅 `-1, 0, 0.5, 1`。固定父模型最多三个不同替代值，不能保证 B/C 有五或六个可训练候选；没有新父模型时可能只能弃权或提前停止。不得重试重复实验、调整门槛或将弃权计作训练。保留 Search、Confirm、G0–G4、单父模型及每轮至多一个正式候选。搜索种子 17，训练种子 42/43/44，验证训练种子 1042/1043，不声称有远程生成种子。

## 离线接口

使用 `acceptance.p17_sampler.fixture(base)` 创建合成公开任务（`base` 已存在且为空），用 `base/public/commitment.json`，不需要标签或私有目录。命令示例：

```text
python -B study_runner.py --root BATCH freeze PUBLIC/task.json --protocol p201-a --unit LIVE-A --commitment PUBLIC/commitment.json --simulate
python -B study_runner.py --root BATCH seal
python -B study_runner.py --root BATCH report --output NEW_REPORT_DIR
```

在 freeze 与 seal 之间通过**同进程**回调执行 `run`；普通 shell 不会注入回调，单独 `run LIVE-A_17 --simulate` 将拒绝。B 必须额外提供 `--corpus FILE.json --corpus-sha256 PIN`，其中 PIN 是经独立审核的快照对象摘要（模拟使用 `paper_evidence.fixture()` 的第二项），不是 JSON 文件排版字节摘要。A/C 不接受资料。各单元必须使用不同 BATCH。

```python
from types import SimpleNamespace
from mle_rec import deepseek, study_runner, v15
from mle_rec.v15_report import report

# public、root、output 为 Path，callback(body: dict) 返回模拟 Chat Completions 响应字典。
args = SimpleNamespace(protocol="p201-a", unit="LIVE-A", root=root,
    task=public/"task.json", commitment=public/"commitment.json", simulate=True, live=False)
spec = v15.freeze_batch(args)  # 已通过 CLI 冻结时改用 spec, _ = study_runner.load(root)
cell = spec["cells"][0]["id"]
with deepseek.simulated(callback):
    state = study_runner.run_cell(root, cell, simulate=True, baseline_only=True)
    if state["status"] == "READY":
        state = study_runner.run_cell(root, cell, simulate=True, resume=True)
if state["status"] in ("COMPLETED", "FAILED"):
    seal = study_runner.seal(root)
    report(root, output)
```

也可在回调作用域中直接 `study_runner.run_cell(root, cell, simulate=True)`。CLI 等价参数为 `--root BATCH run CELL --simulate [--baseline-only | --resume]`。回调仅供受信测试，读取 `body["messages"][1]["content"]` 中的 JSON；无回调、错误模式、模拟与真实互换均拒绝。

使用与旧供应商隔离的进程环境，不要注入 `MLE_REC_API_KEY`（按变量名拒绝混用）。模拟进程不应带任何服务凭据。不要移动、复制复用或复写批次根；原始任务文件和公共分片需原位保留。

## 后续真实入口（仅说明接口，本阶段禁止执行）

冻结：`--root BATCH freeze PUBLIC/task.yaml --protocol p201-a --unit UNIT --commitment PUBLIC/commitment.json --live --price-date YYYY-MM-DD --price-calendar regular`（当日为中国法定节假日则将 regular 换为 cn-holiday，必须先由操作者核对），B 另加经审核的真实来源快照和 PIN。只允许通过 P7/P8 锚点与公开三分片校验的 CPU MovieLens-100K 任务。保留原始任务文件和冻结源码供复核。`--live` 冻结不等于发送授权。

每次真实执行或恢复都必须另获批准：`--root BATCH run CELL --live --approve-batch SHA256 --price-date YYYY-MM-DD [--resume]`。程序接口为 `run_cell(root, cell, authorize_live=True, approve_batch=sha, price_date=date, resume=...)`。SHA256 为独立审核并保管的 freeze 输出值（`digest(spec)`，含根目录绑定、提供方、预算、论文权限和源码）；不得临时从待执行批次盲取。授权值并非签名；本地受信目录、源码和操作者仍是信任边界。操作者须当天重新核对官方模型与费率。`--price-date` 确认当天与受信版本相同，冻结、执行、恢复及回执须为同一北京日期。跨日停止，原账保留；同价可经新审批另立批次，变价或模型版本变化则须更新受信版本再冻结。不能用改系统时间、修改旧批次或重复请求绕过核账。拒绝 `--env-file`、`--scripted`、分组、轮数、种子、时限、迁移、外部技能及旧协议扩展参数。

`batch.json.version=p7-v15`，`runtime.version=p201-a`。旧 `plan.live_limits` 仅随原计划留档，真实上限取 `runtime.budget`，`gpu_budget` 的历史字段表示 CPU 时间。以 `live_budget.summary(root)` 查看全批次主流程及验证账目。未知请求保持暂停，禁止自动重发。封存复查冻结输入、原始比较和任务、归档、调用回执、门禁、Champion、论文证据、轨迹和独立验证；报告只用于开发复核，不授予 Test 权限。封存后不可恢复。源码快照仍沿用 P14 的文件清单与旧 scope 字段，它本身不是联网授权。
