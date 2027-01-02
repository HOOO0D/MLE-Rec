# P28.6 统一实验入口

从项目根运行 [experiment.py](../../experiment.py)。只接受已核验清单内的 LIVE-C 配置。运行名为 1 至 24 个小写字母、数字、连字符或下划线，首字符必须是字母或数字。默认在 `runs/demo-<name>` 下使用合成数据、模拟回复及 CPU 训练。显式加 `--live` 时使用独立的 `runs/live-<name>`，同名演示不会被转换为真实实验。

## 离线分步执行

```powershell
Set-Location -LiteralPath 'E:\AI\MLE-Rec'
$py = 'E:\AI\envs\torch-learning\python.exe'
$id = 'review01'
& $py -I -B -S experiment.py check
& $py -I -B -S experiment.py plan --experiment intent_review
& $py -I -B -S experiment.py freeze --name $id --experiment intent_review
& $py -I -B -S experiment.py baseline --name $id
& $py -I -B -S experiment.py status --name $id
& $py -I -B -S experiment.py resume --name $id
& $py -I -B -S experiment.py results --name $id
```

也可以用新名称执行 `run --name review02 --experiment intent_review` 一次跑完。对已冻结但还没有基线的批次，执行 `run --name review01`，不再提供配置名。原演示的 `run --baseline-only` 和 `continue` 仍可使用，后者只接受从未进入科研决策的演示基线。

| 命令 | 何时使用 | 结果 |
| --- | --- | --- |
| `check`、`plan` | 执行前 | 清单、配置、模型及预算。真实预览附上冻结价格表，不能据此认定当日价格有效 |
| `freeze` | 新批次 | 冻结配置、路径、代码、输入和传输，返回批次摘要 `batch` |
| `baseline` | 已冻结、未启动 | 只运行原模型训练与独立开发评价，模型调用为零。墙钟已开始计时 |
| `run` | 未启动 | 运行基线后继续科研决策，可用 `--baseline-only` 提前停下 |
| `status` | 已冻结至封存后 | 核验批次，显示状态、预留、未知请求、剩余预算。主线剩余时间见 `remaining.wall_seconds` |
| `resume` | 基线后或中断后 | 使用原账本和检查点。若基线未完成，先恢复基线并停止。未知或未结算请求会阻止恢复 |
| `seal` | 实验已完成但封存或生成报告时中断 | 不调用模型，复核闭环并补建封存或缺失的报告目录。不会覆盖已有报告 |
| `results` | 已封存且报告完整 | 重新核对封存证据及 `report/development.json`，返回逐轮摘要。损坏或篡改会被拒绝 |

若 `blocked` 为真或存在未结算请求，应保留现场并审计账本。不要清除预留、重新冻结同一目录、回拨时间或手工改写回执。旧批次仍依赖对应版本的启动器和冻结源码。

## 真实 LIVE-C 的额外条件

以下为操作说明。本阶段没有核准任何新批次或价格。没有获得独立批准时，只做预览。入口不接收密钥、任意任务路径、第三方模型节点或任意环境变量文件。

1. 使用受信 Windows 工作区及指定解释器。用 `plan --live --experiment intent_review` 查看模型、价格版本、时段、费率和预算。对照执行日官方规格与人民币价格，确认北京时间日期和法定节假日。模型、价格或合同不匹配时停止，不要仅复制版本字符串。
2. 在新的 `runs/live-<name>/public/` 放置已获准的 P7 开发输入副本，仅使用 `train.tsv`、`search.tsv`、`confirm.tsv`、`commitment.json` 和 `task.yaml`。禁止链接和硬链接。只改新任务副本的路径。三个数据路径可分别写对应文件名，`training_config.train_file` 需要本次 train.tsv 的绝对路径。源码目录、训练入口、评价入口分别指向 `../source/benchmarks/recommendation/backbones`、`../source/benchmarks/recommendation/training/train.py`、`../source/benchmarks/recommendation/evaluation/evaluate.py`。冻结阶段会建立并核验该独立源码目录。TaskSpec 沿用 P7 的模板标记，实际模型由冻结协议绑定。
3. 使用 `freeze --live --name <name> --experiment <profile> --price-date <YYYY-MM-DD> --price-calendar <regular或cn-holiday> --review-pricing <已核实的版本>` 冻结。核对输出的配置、价格日期、研究单元、分层预算和批次摘要，独立批准该批次。跨日不能沿用旧核价启动或恢复。
4. 按当前研究协议确认外部费用硬限和进程隔离。确认账户实际限额与预算一致，训练、评价及 Git 子进程无凭据，Worker 的网络和数据权限有独立的操作系统级证据。入口只接收操作者确认，无法代查账户或证明内核隔离。
5. 执行 `baseline`、`run` 或 `resume` 时，每次都必须带 `--live --name <name> --authorize-live --approve-batch <独立批准的摘要> --price-date <已核实日期> --attest-controls`。基线不读取密钥。进入真实科研决策前，控制器重验基线、账本和剩余时间，再通过受信模块临时注入密钥。外部条件未落实时禁止声明已确认。
6. 查看 `status --live --name <name>` 或 `results --live --name <name>`，均不提供执行授权。实际账单以供应商结算为准。回执中的发送标志表示已尝试发送，不能证明对端已收到。金额字段区分预留、用量估计与实际账单。

## 维护入口

[CLI](../../src/mle_rec/experiment/cli.py) 负责参数和源码暂存，[batch](../../src/mle_rec/experiment/batch.py) 负责配置加载与批次绑定，[launch](../../src/mle_rec/experiment/launch.py) 负责阶段分派。[demo](../../src/mle_rec/experiment/demo.py) 只接入合成回包。[live](../../src/mle_rec/experiment/live.py) 负责真实批准和基线校验，[transport_guard](../../src/mle_rec/experiment/transport_guard.py) 限制凭据与网络开放时段。[presentation](../../src/mle_rec/experiment/presentation.py) 从原账本和封存报告生成摘要。执行始终经过 StudyRunner、Harness 和原有 Provider。
