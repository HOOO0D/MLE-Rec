# P25.4 主线拆分与功能核验

2026-12-29 · 仅离线整理 · 单 ResearchAgent，多次独立计量的模型调用

从 [P25.2](mainline.md) 整合的 P24b 出发，按 [P25.3 的拆分计划](migration.md) 完成决策和知识模块整理。主线入口仍是根目录 `study_runner.py`。未改变单轮一个父代、至多一个候选、合法弃权、Search 与 Confirm 独立评价、G0–G4、预算、零自动重试、技能资格与激活标准。没有创建新的付费批次。本文的 PIN 和测试只用于离线开发。

## 从哪里读代码

|问题|实现与保留入口|
|---|---|
|同一研究者如何执行多次调用|`agent.ResearchAgent` 仍调用一次 Provider。`decision/stages.py` 按当前回合选取 acquire、assess 或 design。`decision/inquiry.py` 通过调用方提供的 fetch 和 grade 处理一次取证或判断，分别返回视图及离线核查结果。`actions.advance` 仍拥有步骤预留、恢复和终局提交。|
|谁约束动作和反思|`decision/contracts.py` 校验动作、证据、反思及技能决策，`actions.validate` 和 `ResearchAgent.check_reflection` 保留原入口。`decision/prompts.py` 保留原公开指令，`decision/replies.py` 负责索引还原、预检及分项结果处理。`deepseek.py` 继续负责传输、认证、响应封装、用量与脱敏回执，保留旧版回放需要的函数。|
|谁能访问实验事实|`knowledge/history.py` 按组与截止点核验归档、配对原父代、还原预测与历史包。`live_cycle.py` 保留原导出、审计和验证边界。`egress.py` 仍对每步执行外发白名单。|
|谁能修改知识|`knowledge/tools.py` 处理本地查询与截断，`actions.observe` 负责计量、轨迹与交付。`Memory.archive/distill` 转入 `knowledge/archive.py`，仍在 `Store._persist` 的原事务内写入实验事实、失败记录、语义知识、技能及轨迹。`learned`、`skills`、`paired_cycle` 的验证规则没有改动。|
|如何防止新增子包漏收|`package_files.py` 递归收集包内 Python 和 SQL，使用带子目录的相对路径。`harness.environment` 与 `study_runner.sources` 使用同一来源。`.gitattributes` 约束嵌套源码换行和历史 ZIP 二进制格式。|

这是职责拆分，现有部分调用仍传递 Manager，模型预检仍含 BPR 相关规则。没有在本阶段全面重构 Harness、抽象新任务或增加科研方向。Python 接口分开不代表已证明操作系统级隔离。

## 构建与回退

[当前清单](p254.json) 固定 153 个输入，其中包括 74 个包内 Python / SQL 文件。独立导出额外包含清单和构建器，共 155 个文件。P25.4 清单 PIN 为 `80fcf6402cac39168a60c50d2a2566e044046acde9b37eb5894983505f71472c`。默认校验核对包内文件集合、清单输入、P7 锚点、协议与环境。严格独立树校验额外拒绝清单外文件和目录。使用 `-B` 避免在独立源码目录生成字节码。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p25/mainline.py
if ($LASTEXITCODE -ne 0) { throw 'P25.4 drift' }
$dest = 'runs/check254-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
& $py -I -B -S ops/p25/mainline.py --output $dest
if ($LASTEXITCODE -ne 0) { throw 'Export failed' }
& $py -I -B -S ops/p25/mainline.py --verify $dest
```

`ops/p25/rebuild.py` 与 `dependencies.py` 继续绑定旧版，供恢复出的 P24b 树使用。不要在新主线上以修改旧 PIN 的方式消除旧验证器报告的漂移。`p24b-originals.zip` 仅包含被拆分替换的 8 个旧版输入。`--legacy` 将它们与其余原版输入合并，按旧清单逐一核验，再写到新的独立目录。根目录的历史 A 清单保留原样。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
$old = 'runs/check24-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
& $py -I -B -S ops/p25/mainline.py --legacy $old
if ($LASTEXITCODE -ne 0) { throw 'P24b restore failed' }
& $py -I -B -S (Join-Path $old 'ops/p25/rebuild.py')
& $py -I -B -S (Join-Path $old 'ops/p25/dependencies.py') --check
```

P24b 原 139 项 PIN 为 `0392384ea6bd3832b3e3dc9485bc068b46e8823f7217a54a15635b6b3bcdabba`。`runs/t254/old` 是拆分前导出，`runs/t254/recovered` 为旧版恢复验证，`runs/t254/new` 为新版导出。完整工作区开发文件备份位于 `runs/t254/before.zip`，对应 `before.json`。共 885 个在册文件，含当时未提交的开发文件，排除被忽略的本机凭据、数据和运行目录。已核验 CRC、文件集与逐项 SHA-256。ZIP 摘要为 `60e18491620533de9cd03b21ce989f1cd88e2865967259dbbf4e40b04a65f016`。若需回退开发改动，先在空目录恢复备份核对清单，保留之后的用户修改，不在工作区批量覆盖。

## 新旧版本同输入对照

使用 `tests/test_p201_runtime.py::test_p22_design_cycle`。两个隔离版本使用相同合成开发任务、模拟回包与真实 CPU 作业。对照结果见 [逐轮摘要](p254-parity.json)。在保留本机测试产物的情况下，可从根目录运行下列只读检查。它只接受两组不同的合成测试根，不负责重跑训练。

```powershell
& 'E:\AI\envs\torch-learning\python.exe' -I -B -S ops/p25/compare.py runs/t254/a/t runs/t254/f/t
```

|范围|两版共同结果|
|---|---|
|基线|0 次模型操作，Search 和 Confirm 各 3 个种子|
|第 1–3 轮|各 6 次模拟操作。依次提交评分函数、正则化、损失函数方向的单个提案。各完成 3 个 Search 种子，G4 的 paired_search 未通过，未进入独立 Confirm|
|第 4–6 轮|各 4 次模拟操作。合法弃权，无候选和性能测量，门禁状态为 NOT_VERIFIABLE|
|证据和归档|每版 9 项历史判断核对通过。检查实验、父代、证据引用、预测、反思、实际修改、门禁状态及失败项、逐种子测量和技能使用记录|
|传输与权重|每版 27 次动作和 3 次反思的公开请求摘要均按本批次上下文重建。调用缓存摘要一致。各自核对 12 份权重文件回执，跨版本逐项比较 24 个张量存储块，内容相同|

**观察到的差异**。两次新建实验的源码指纹、提交、路径、操作 ID、计时和权重容器摘要可能不同。模拟器按当步公开字典顺序遍历证据，引用编号按当步 ID 排序。因此第 4、5 轮的评估条目及编号顺序变化，第 4–6 轮的弃权引用顺序也变化。比较器先验证两边各自的证据映射和事实核查，保留原始顺序差异，再按历史实验号和工具步骤对齐，比较完整内容及引用重数。提交动作的引用顺序仍严格校验。没有修改原始记录。跨批次不要求原始 HTTP 请求、二进制容器、路径或时间逐字节相等。

用内存副本分别改动门禁、种子、权重、父代判断、弃权引用、提交引用顺序和反思，比较器均检出差异。对照仅覆盖这些合成路径，无法证明真实模型的选择保持一致。

## 中断恢复和独立技能验证

上述六轮样例的两个归纳窗口均缺少兼容的配对证据，结果为 NO_CANDIDATE。为单独覆盖写入和验证路径，另在开发根运行 `test_d54_partial_resume`，使用合成数据、模拟 Provider 和 CPU。

- 第 3 轮在结构化反思结果写入后中断。恢复复用结果，反思只请求一次。有效分项保留，不合规的失败证据分项被标记。窗口状态为 INCOMPLETE_ASSESSMENT，不能借此归纳。
- 第 5 轮窗口为 CANDIDATE，生成操作只执行一次。两臂各完成 3 轮验证决策，裁决 REJECTED，发布状态 PUBLISHED。没有放宽门槛或激活该技能。模拟账本共 56 次调用，未阻塞。
- 此路径验证恢复与裁决机制，未覆盖真实 DeepSeek 行为或技能通过后在真实任务中的复用。证据在 `runs/t254/i/t/test_d54_partial_resume0/`。

## 回归结果与限制

拆分中首次测试发现反思函数参数 `context` 遮蔽了同名模块，造成合法回包被拒。恢复 `research` 模块别名后重新测试，保留原有校验。一次未完成的综合测试组没有产生完整报告，随后按文件分组复测。按最终 XML 中的测试类与参数化用例名去重，共 **765 个不同用例通过**，覆盖 46 个测试文件。此数字跨开发根和独立副本汇总，未把旧树的参考运行或同名复测重复计入。

|本机结果文件，均位于 `runs/t254/`|本组通过|去重后新增|
|---|---:|---:|
|`e/results.xml`，Provider 与历史 P24b 重建|178|178|
|`f/results.xml`，P25.4 独立副本协议、运行时及拆分测试|273|102|
|`g/results.xml`，拆分、Campaign、Memory 与 P16|53|40|
|`h0` 至 `h3` 的 `results.xml`，其他开发根测试|105、112、169、58|444|
|`i/results.xml`，局部反思、恢复和技能 A/B|1|1|

`tests/test_p201_runtime.py` 仅执行 `test_p24_catalog_without_delivery_is_not_citable`、`test_p24_inquiry_limits`、`test_p24_settled_then_unknown`、`test_p22_design_cycle` 与 `test_d54_partial_resume`。其余 13 个参数化运行时场景没有重跑，不作全套测试通过的声明。两种 `core.autocrlf` 设置均在本地临时索引检出 155 个文件，逐字节比对并通过严格独立树复验，未写项目 Git 索引。未读取工作区 .env 或真实终测，未使用 GPU，真实 API 请求 0 次，费用 0 元。

## 交接范围

变更集中在 `src/mle_rec/` 下的 `actions.py`、`agent.py`、`deepseek.py`、`egress.py`、`harness.py`、`live_cycle.py`、`memory.py`、`study_runner.py`，新增 `decision/`、`knowledge/` 和 `package_files.py`。开发辅助文件包括 `.gitattributes`、`README.md`、`tests/test_p25_rebuild.py` 的旧版输入夹具、新增 `tests/test_p254*.py`、`ops/p25/mainline.py`、`ops/p25/compare.py` 和本阶段的清单、旧版输入存档及对照记录。未修改旧版源码层、原候选清单、历史实验、门禁或预算策略。

P25.4 至此停止。若继续 P25.5，应先固定当前版本和通过的对照，再以保持现有行为为约束拆分 Harness 和推荐任务适配。旧批次不应切换到新源码恢复。
