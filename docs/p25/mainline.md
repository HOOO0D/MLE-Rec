# P25.2 开发主线与 P24b 离线重建

本阶段只整合源码并验证兼容性。请在项目根目录工作。日常代码在 `src/mle_rec/`，正式 StudyRunner 入口在根目录 `study_runner.py`，已支持 `p201-a`。开发和核验不需要启动模型。阶段目录和先前运行根均按原状保留，用于历史审计。未引入新 CLI、研究干预或技能策略。

## 两种校验目的

|想核对什么|入口|依赖|
|---|---|---|
|当前源码能否复现 P24b|[ops/p25/rebuild.py](../../ops/p25/rebuild.py)|[固定清单](p24b.json)中的 139 个主线文件、固定环境和 Git 可执行程序。无需 Git 历史、旧运行根、旧版本层、密钥或实验数据。|
|当时真实六轮的回执和归档是否一致|[ops/p201c/p24_audit.py](../../ops/p201c/p24_audit.py) 的 `--verify`|原始封存证据及原路径，沿用原审计工具。|
|整合前的文件如何对应|[ops/p25/audit.py](../../ops/p25/audit.py)|P25.1 本机备份及历史 Git 对象。该入口校验的是整合前的审计快照。|

以下命令默认离线。构建器不导入开发树业务包，不训练，不加载凭据。直接核验与导出都依赖原候选规定的 Python 可执行文件、系统、Python 发行包版本及 Git 版本。换机后即使源码完全相同，环境漂移也会被拒绝。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p25/rebuild.py
```

如需导出一份完整的独立候选，可以使用工作区内尚不存在的空目标路径。以下示例为每次执行生成不同的路径。

```powershell
$dest = Join-Path (Get-Location) ('runs/p24b-check-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
& $py -I -B -S ops/p25/rebuild.py --output $dest
if ($LASTEXITCODE -ne 0) { throw 'P24b rebuild failed' }
$pin = '0392384ea6bd3832b3e3dc9485bc068b46e8823f7217a54a15635b6b3bcdabba'
& $py -I -B (Join-Path $dest 'acceptance/p201_rc.py') --manifest (Join-Path $dest 'docs/p201/candidate-a.json') --pin $pin
```

重建先校验清单摘要和所有来源，再用固定版本的 P20.1 校验器重新计算环境与协议描述。输出仅含 139 项及原格式的候选清单。导出后再执行独立副本的精确目录校验。原仓 `docs/p201/candidate-a.json` 仍属于历史 A 候选。不要把它替换成 P24b，或用历史构建器把整合后的根目录当成原 P20 树。

默认检查的范围是固定清单内的输入。它不能给根目录所有额外文件背书。固定 PIN 对应本次整合点，未来修改清单中的任何字节都应触发漂移，后续实验候选应另行版本化。

## 整合记录

- 以 `6b901ccad6696943c52b076ff59284ba95245d6d` 和 [P25.1 备份](handoff.md) 为回退锚点。先按 [139 项对应表](source_map.csv) 在新空目录独立生成清单，核对与历史 P24b PIN 相同后才切换根目录。构建器只读取当前主线，不再按对应表读取旧版本。
- 93 个路径的输入已正确，32 个旧文件按映射更新，补入 14 个缺失文件。新增的七个模块为 deepseek、egress、live_budget、live_cycle、live_protocol、paper_evidence 和 worker_guard，其余七个为 test_p201 系列。完整变更按对应表的 root_state 列筛选 changed 和 absent。
- 保留其余 22 个根目录测试文件、31 个验收文件和额外配置，保留 calibration、dynamics。只调整 `tests/test_p20_rc.py` 的历史夹具，原有测试用例与断言继续执行。该夹具只从本地固定 Git 版本取 P20 的 124 个允许文件，按旧清单逐项核验后写入隔离临时目录。缺少旧对象的浅克隆无法执行这组历史测试，不影响 P24b 重建。原冻结验收器及其允许范围没有放宽。
- [换行规则](../../.gitattributes) 将两个历史清单 `docs/p7/benchmark_manifest.json`、`docs/p14/candidate-r2.json` 明确为 CRLF，其余固定输入按 LF 检出。不在读取时归一化内容。对现存文件的错误换行仍严格拒绝，避免掩盖字节漂移。
- [独立检出测试](../../tests/test_p25_rebuild.py) 在新的临时本地索引中仅放重建器、属性文件、固定清单和 139 个目标，分别检出到不含 .git 和 runs 的新目录。覆盖两种 autocrlf、原验证器复验、禁止覆盖及五个篡改案例。临时索引不写项目索引，不提交，不使用远程。

## 回退范围

若必须回退，先留存整合后产生的其他修改。使用 [备份说明](handoff.md) 恢复到独立目录，对照清单和原始 HEAD，逐项核对原 32 个更新文件、README 与历史测试夹具。新增路径需单列复核。不要批量复写仓库、清理 runs 或重放历史启动器。本次未执行回退。

## 回归与验收记录

2026-12-28，Python 3.11.17，Windows PowerShell。仅 P25.2。未进行模块拆分、真实模型请求或付费实验，未访问真实 Test。没有修改旧候选、历史实验副本或项目 Git 索引。

|检查|结果|
|---|---|
|整合前备份与 P20 原版核验|4,776 个归档条目、28 个源码快照和 P20 原版 124 个文件均通过|
|独立构建|映射暂存、根目录、独立导出以及两种 Git 换行设置均通过，139 个输入对应同一 PIN|
|候选阶段回归|runs/t252a/stage 下 260 项通过，不计入主线合计|
|根目录 P20.1 和 P24 重点回归|260 项通过，含协议、预算、出站、Provider、技能、引用、断点及设计闭环|
|根目录 P12 至 P20 通用测试|227 项通过|
|根目录旧版兼容性|223 项，首次 222 通过、1 失败，失败项单独复测通过|
|P20 原始发布验收|34 项通过，使用原版隔离副本|
|新增检出与防篡改回归|7 项通过|
|封存回执|旧 P24b 只读复验返回 366ae749b63386d74a6e77830705b2277258c0b9ff4e4016fa0108f7c81d3e4c|

根目录分组累计 **751 个不同测试用例通过**，收集 765 个。未运行其余 14 个 test_p201_runtime.py 长流程用例。没有声称全套通过。P20.1 运行时本次选取的四项为 test_p24_catalog_without_delivery_is_not_citable、test_p24_inquiry_limits、test_p24_settled_then_unknown、test_p22_design_cycle。隔离副本重复的 260 项未计入主线数字。

初次测试中，离线审计钩子也禁止了 tests/test_llm.py 的 test_check_requires_live_flag 在 pytest 临时目录写入合成 .env。仅在该测试自己的新临时目录放行其假文件，复测退出 0。随后额外的联合复测在 g 目录重写合成文件时出现一次 Windows PermissionError，具体占用原因未查明。另建 g2 目录按相同条件运行，8/8 通过。工作区凭据始终禁止读取。历史测试首次搭建时，精简子进程环境缺少 HOME 和 USERPROFILE，Git 找不到用户原有安全配置。恢复这两个目录变量后通过，未修改 Git 全局信任设置。

[逐轮共同结果](regression.json) 保存隔离候选与开发主线 test_p22_design_cycle 的共同字段。两次都使用合成数据、模拟 Provider 和真实 CPU 作业，各 30 次模拟请求。基线加六轮，前三轮各提交一个候选，后三轮合法弃权。父代、修改、动作序列、各门禁状态、逐种子开发测量、裁决、预测与历史证据核查逐项一致。未触发技能 A/B。比较未涵盖所有自由文本、权重、耗时、全部异常或真实模型行为，不能替代后续全量行为等价性验证。

测试均使用 -I -B -S，显式加入当前待测目录的 src、项目根和本机 site-packages，禁用 pytest 自动插件与缓存，设置 CPU 和离线模式，使用新的临时目录。以上分组临时根分别为 runs/t252a/a、f、d、b（复测 b1）、c2 和 e。原始测试集合仅在开发根新增 P25 重建测试，除历史夹具外未改旧测试逻辑。

对照备份中的 854 个原文件，只有映射列出的 32 项替换、README.md 与 tests/test_p20_rc.py 改变。14 项补入文件和本阶段新增的属性文件、构建器、重建测试、清单及交接材料另计。P25.2 止于主线恢复。P25.3 的模块设计未启动。
