# P25.1 正式链路与依赖边界

行号均指向 2026-12-28 的 P24b 受信副本 `runs/k24d-0392384ea6/source/`。下表中的包内文件相对于 `src/mle_rec/`。[源码对应表](source_map.csv) 可以按第一列查到每个文件在开发树中内容相同的路径。启动器和构建器是源码清单以外的依赖。

## 从启动到封存

|环节|代码位置|输入、输出和权限|
|---|---|---|
|选择版本和启动|独立根 `launch.py` 87–107、139–155、196–211，候选顶层 `study_runner.py` 22–23、70–73、117|启动器将实际模块固定到独立源码，核对冻结批次和价格日期。先执行基线，再在控制进程中经受信注入调用 run_cell。候选 CLI 支持 p201-a，开发根同名文件第 22 行仅有 legacy 和 p7-v15。|
|配置与调度|`study_runner.py` 230–242，`v15.py` 115–118、329–330、459–511，`live_protocol.py` 28–55、132、178|StudyRunner 解析冻结输入和运行授权，v15 进入 Harness。扩展 LIVE-C 学习组启用 p24-evidence-v1。记忆对照组具有不同的技能设置，不能替代该路径。|
|同一 Agent 的动作|`harness.py` 100、560–572、1019、1119，`actions.py` 129–166、520–525、553–615，`agent.py` 327–329|Harness 持有 ResearchAgent，由状态机推进提案。先 acquire，再 assess，然后工具和终局提交或弃权。历史通过 prior 按组和时间取回，fact_checks 单独归档。不得把 acquire 和 assess 拆成独立研究者。|
|计量与恢复|`campaign.py` 283–288，`live_budget.py` 377–419，`harness.py` 202–211|campaign.invoke 包裹实际 Agent 调用。匹配操作键时可复用已结算结果，否则先预留再调模型，结果写回操作缓存和数据库。重构要保留未知请求拦截以及跨阶段余额。|
|通信与证据|`deepseek.py` 165、890–938、1009，`egress.py` 547、632、829，`context.py` 270–281|按操作生成白名单视图和请求，校验返回，解析当次整数引用。已交付 episode 可作为历史实验，目录可见不自动获得引用权。不得把调用凭据、原始行为、其他组记忆或 Confirm 明细写入公开视图。|
|候选和结构检查|`harness.py` 668–695，`actions.py` 475–493，`workspace.py`，`verification.py`|候选从唯一父代生成，绑定上下文、合法动作及提交回执，执行协议、重复与机制检查。保留 G0–G4 及全部拒绝语义。|
|进程与数据|`harness.py` 280–307，`adapters.py` 50–73、114–127，`supervisor.py` 54–55，`worker.py` 73、184–203|Harness 预留作业，适配器按阶段构造请求并只在评价时加载权重。独立监督进程按路径启动 worker。训练和评价使用各自入口，Search 与 Confirm 分开传参。不能单靠 Python 白名单断言具有完整系统隔离。|
|评价与晋升|`harness.py` 409–449、695–710，`live_protocol.py` 319、345、367、439|先完整 Search，再判定是否准入独立 Confirm，按真实父模型逐种子配对并由 Harness 裁决。封存阶段重新核对拒绝。|
|反思与记忆|`harness.py` 550–552、743–820，`agent.py` 393–397，`storage.py` 82–89，`memory.py` 139–170，`research_trace.py` 188、356|反思也经原有预算通道。完成记录与 Memory 归档处于 Store 的持久化事务中。实验事实、自由文本反思和对照判定须可分别追溯。|
|技能与独立验证|`distillation.py` 43，`learned.py` 53–85、248–275，`v15.py` 508，`study_runner.py` 190–196，`live_cycle.py` 625–647|窗口资格和选择决定是否申请归纳，合格分支走 paired_cycle。P24b 实际两次放弃，真实批次未运行技能 A/B。本次仅查代码和封存记录。|
|复核|`live_cycle.py` 235–260、454，`live_protocol.py` 274–297，工作区 `ops/p201c/p24_audit.py`|按历史父代、操作顺序、调用回执及公开请求摘要复核。旧审计入口依赖源目录、封存文件、数据库和结果，继续按原路径保留。|

## 需要保留的依赖

- **构建**。26 个 `ops/p201c/*build.py` 引用 25 个不同的 `runs/.../source` 基版。P24b → P24 → P23.8 → P23.7 → P23.6b → P23.6 → P23 → P22b 实验副本。P23.5 是旁支。还需复核历史入口采用的受信验证器、环境和文件清单。构建链依赖与源码内容来源是两件事。
- **路径与摘要**。P24b 的构建器通过 `ops/p201c` 导入旧助手。真实启动器还固定了协议文档、旧批次、旧封存和失败数据库。源码 PIN 不涵盖全部启动依赖。旧脚本不得批量改路径。新开发线应另建版本化入口，不复用历史单次启动标记。
- **代码依赖**。[依赖表](dependencies.csv) 记录全部 483 个在册 Python 文件的静态导入和路径、摘要线索。70 个 ops 脚本中 49 个有 runs 字面量，9 个有盘符路径，54 个有固定摘要或校验调用线索，集合重叠。字符串命中包括注释和示例，不能据此判断运行期一定需要该资源。动态加载、子进程、配置和文件名依赖需结合上表。特别保留 worker_guard、按文件名启动的 supervisor、memory.sql、benchmark_p7、backbone 及清单引用的文档。
- **解释器与包**。本机为 Windows PowerShell，Python 3.11.17。读取本地发行包元数据得到 PyYAML 6.0.3、filelock 3.32.3、numpy 2.4.6、torch 2.14.1+cu126、pytest 9.1.1。未执行 GPU、导入训练模型或修改环境。pyproject.toml 仅声明最低版本或包名，torch 和测试为可选组。默认脚本是 mle-rec → mle_rec.cli:entry，pytest 的 testpaths 仅列 tests，ops 中 14 个 test_ 脚本不在默认配置目录内。
- **审计边界**。以上是静态代码、文件字节和历史封存核对。没有启动 Campaign，没有从零安装、运行全套测试，也没有证明所有历史工具均能脱离其原始运行根。未向模型提交项目数据。
