# P6.7 离线复现

在仓库根目录使用 Python 3.11+ 和项目依赖。本次使用 Windows 的 torch-learning 环境。每次输出到独占目录。以下命令无研究执行权限，不读取终测目录，也不发出服务请求。

## 复现 dry-run

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
$root = "runs/p67-dry-$(New-Guid)"
& $py -B acceptance/pilot_plan.py --out $root
Get-Content "$root/dry_run.json" -Encoding UTF8
Import-Csv "$root/budget.csv" | Format-Table
```

预期状态是 BLOCKED。脚本专用于本次 P6.6 证据，固定不允许启动真实实验。退出成功只表示生成审查结果。不得用改 JSON 状态的方式证明准入。价格可经 `--prices` 依次传入每百万输入和输出 Token 的非负美元单价，只影响估算列。

默认读取随仓库附带的 [历史聚合](evidence/history.json)。若本机具有原始 p64-v6 和 p65-cpu 目录，可独立重建。以下命令仅核对历史请求数、Token、批次摘要和耗时，读取上下文文件大小，不将模型提示和密钥写入报告。

```powershell
& $py -B acceptance/pilot_plan.py --extract-runs runs --out "runs/p67-source-$(New-Guid)"
```

生成的三个文件分别为 history.json、dry_run.json、budget.csv。源文件换行符变化会影响字节级指纹。跨机器复现需核对原始数据版本、代码和解释器。没有历史本地目录时无需执行第二条命令。

## 将来审计真实块

仅当已有真实批次时才需要以下操作。变量 `$batch` 需指向该批次根目录。审计器接受未封存或已封存的单个块，不执行 freeze、run、resume、seal 或 final。输出可能包含敏感研究记录，保留在本地 runs 下。已存在同名文件将报错。若已知设备计价，可传 `--gpu-hour-usd`。

```powershell
& $py -B acceptance/pilot_audit.py $batch --out "runs/p67-audit-$(New-Guid).json"
```

当前没有真实批次，该步骤标为 NOT_RUN。P6.5 离线 G1/G2 不能送入真实块审计。暂停或中断时先保留原批次目录、SQLite、事件、请求预留和作业回执。检查未决请求和预算，严禁自动重发远端结果未知的请求。已有授权范围内的恢复仍由原 study_runner 对原单元显式 resume，另存每次快照。

## 回归

```powershell
& $py -B -m pytest -q tests/test_pilot.py tests/test_scientific.py tests/test_calibration.py --basetemp="runs/p67-focused-$(New-Guid)"
& $py -B -m pytest -q --basetemp="runs/p67-suite-$(New-Guid)"
```

测试通过合成夹具检查读写和计量边界，不提供真实 Agent 行为证据。

| 本次 Windows 离线检查 | 结果 |
|---|---|
| 相关三文件 | 18 通过，0 失败，0 跳过。补充控制指纹和结构重复统计后再次运行，18 通过，38.99 秒 |
| 全套回归 | 156 通过，0 失败，0 跳过，367.91 秒。全套运行期间补充了审计检查，变更范围由上面的专项复跑覆盖 |
| 原始历史提取与随附汇总复跑 | 两次生成的三个文件 SHA-256 分别相同，文档链接、三组 NOT_RUN 状态和 24 条预算情景均已核对 |
| 历史只读兼容性 | 用原 P6.5 G0 的两轮记录复核均匀动作、提案上下文和资源汇总。历史三组公共控制指纹一致，未将历史成绩计入本期 |
| 真实配对和中断恢复 | NOT_RUN。当前仅验证缺组、暂停、未知调用费用等夹具，未向真实服务发起故障注入 |
