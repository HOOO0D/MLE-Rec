# P20.1-C2 交接

北京 2026-12-22。**冻结与基线 PASS，首轮离线预览 PASS，真实模型运行 BLOCKED。** 正式根 `runs/paid-ae943988/A`，批次摘要 `40e3192d0add7311be8b045572ccc8b682717bfb012dc5d73f0f8f5ffae1cbf6`。READY 仅表示基线已建立，不授予付费权限。

## 获批后的执行

- 依据用户对既有批次的确认，新增 ops/p201c/c2_baseline.py 和 [c2_baseline_consent.json](c2_baseline_consent.json)。仅用于无凭据、无模型的首次基线。入口核验 C0 文件与 PIN，使用独立批准摘要 2fe3bbd4948cfd07520ae345aa72dcf05f9f55e84eb0921e18cc03b401b4d08b。首次使用标记在 paid 根 c2-同摘要.used。未替用户认证外部系统安全条件，未更改 C0、原 StudyRunner 或任何候选源码。不可重跑旧批次。
- 在没有服务凭据的本地 PowerShell 会话运行指定解释器 -I -B -S 下的 c2_baseline.py --check，退出 0。以 --authorize-baseline、--approve-batch、--price-date、--approval-pin 绑定批准，调用原 study_runner.run_cell，baseline_only=True、resume=False。退出 0。初始化后触发基线、核验 P7、直接返回。正式账 1 条实验，10 个作业全部 OK，模型和费用均 0。实际结果见[报告](baseline_report.md)。本次使用的工作区沙箱初始化失败，经命令审批在本机运行。
- 控制端拒绝网络 socket、凭据文件和含常见认证变量名的子进程环境，限定 Git、本地版本检查与隔离 CPU Python，加载 Windows Job Object 进程树终止保护。凭据未注入。正式 Worker 使用原环境正选和 python-audit-v1，十份回执均通过。隔离依据为启动检查、固定源码和回执，无同权限防护、OS 级断网或外部防回滚证明。真实运行仍受阻。调试中修正了 Windows 审计事件可缺 executable 及系统版本查询，均发生在运行前检查。
- 新增 ops/p201c/c2_audit.py。通过只读数据库、权重及回执重新核算。预览首次因内存记录缺少 phase 中止，补充 PROPOSAL 标签后复核与 --record 均退出 0，无实际轮次写入。[脱敏证据](../../runs/paid-ae943988/c2_audit.json)保存在正式 A 目录之外。仍处于基线状态时可从工作区用指定 Python 的 -I -B -S ops/p201c/c2_audit.py 只读复核，不重复 --record。
- 独立合成测试共 81 通过，0 失败，0 跳过。-I -S -B ops/p201c/test_live_a.py Checks.test_controller_to_mock_https Checks.test_cleanup_and_child_environment -v 退出 0，2 项。runs/cb1a780 独立副本重验 139 文件后，pytest -q -p no:cacheprovider --confcutdir=. -c pyproject.toml --basetemp=绝对路径至runs/c2t-ae94b6d --tb=short tests/test_p201_provider.py tests/test_p201_budget.py 退出 0，79 项。该临时路径仅用于本次，复跑须新建路径。合成回包不进入正式账，也不证明真实 API 认证成功。
- 本批墙钟绝对截止为北京 15:58:42.763841，等待继续计时。正式科研决策为 0。后续条件见[授权范围](live_a_authorization.md)。

## 首次审批暂停时的核验记录

- HEAD `426197fbcc4d83dfe87583e1c9465640b302da7a`。开发根、runs/rc201a2、paid 目录 source 分别用 A 独立 PIN 调用 acceptance/p201_rc.py，均退出 0，各 139 项。C0 三个程序和计划摘要均与交接一致。隔离 PowerShell 预检使用指定 Python 3.11.17，Torch 2.14.1+cu126 仅 CPU、NumPy 2.4.6、filelock 3.32.3、PyYAML 6.0.3。默认沙箱初始化失败，使用经审批的本地只读核验命令。
- `& 'E:\AI\envs\torch-learning\python.exe' -I -S -B ops/p201c/live_a.py prepare-live-a` 退出 0，重验源码镜像、任务、公开分片、承诺、日期和运行配置。无写入批次。C1 两份预检 JSON 摘要相同，均为 NOT_SENT，零未决。此阶段未运行凭据检查，未读 .env，未调用模型。
- [官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)仍为 DeepSeek-V4.1-Flash-1214。人民币每百万 Token 命中、未命中、输出分别为空闲 0.02/1/4、高峰 0.04/2/8。与 p201-deepseek-v2、p201-budget-v2、deepseek-flash-cny-calendar-v2-2026-12-21 一致。
- Windows 防火墙三个活动策略配置均关闭，默认出站允许。未取得 OS 隔离、墙钟硬停和防回滚的独立验收记录。未启动 Worker，未实测本批凭据继承。C1 的密钥及费用问题仍影响后续付费运行。
- 新增本页、[基线报告](baseline_report.md)、[首轮请求静态核查](first_request_audit.md)、[待批单](live_a_authorization.md)。未改源码、门禁、历史数据或已有审批证据。训练 0，评价 0，模型 0，费用 0 元。不推断研究结果。

以上为批准前的历史状态。审批后结果见本页首节。未经另批不得进入科研决策。
