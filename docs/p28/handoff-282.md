# P28.2 实验管理模块拆分

[重构前基线](README.md) · [核心清单](core-282.json) · [入口回归](../../tests/test_experiment_dispatch.py)

## 沿一次运行读代码

[StudyRunner.run_cell](../../src/mle_rec/study_runner.py#L231) 持有运行锁并分派协议。[runner.execute](../../src/mle_rec/experiment/runner.py#L10) 先校验协议授权，再解析实验单元。只有通过正式授权的调用才进入 DeepSeek 授权作用域，退出及异常都会撤销该作用域。`_open_campaign` 校验基线或恢复状态，`_execute` 调度 [Harness](../../src/mle_rec/harness.py#L952)，保留末轮技能复核，禁止隐式增加轮次。

| 所属模块 | 职责 |
| --- | --- |
| [design](../../src/mle_rec/experiment/design.py) | 实验组与配对约束、任务协议、已有技能资格和编码器 |
| [freeze](../../src/mle_rec/experiment/freeze.py) | 处理冻结请求，持久化源码快照、配置锁及批次摘要 |
| [assignment](../../src/mle_rec/experiment/assignment.py) | 从冻结单元解析 task、study、campaign 配置及可选模拟响应。带 runtime 时使用 [live_protocol](../../src/mle_rec/live_protocol.py#L135) |
| [simulation](../../src/mle_rec/experiment/simulation.py) | 旧协议的脚本化决策和采样响应。正式单元不选用该分支 |
| [integrity](../../src/mle_rec/experiment/integrity.py) | 重验输入、冻结副本、来源、共享基线 |
| [authorization](../../src/mle_rec/experiment/authorization.py) | 对主线和独立验证分支分别核验目录、任务、配置及种子授权 |
| [runner](../../src/mle_rec/experiment/runner.py) | 授权范围、启动与恢复、科研调度及技能验证边界 |
| [sealing](../../src/mle_rec/experiment/sealing.py) | 从持久化证据逐个核验实验单元、晋升谱系、报告和技能裁决，汇总并核对封存回执 |

[v15.py](../../src/mle_rec/v15.py) 由 594 行缩至 18 行，旧入口直接重导出新函数。开发树的 src 模块、根 StudyRunner 与离线入口不再直接导入 v15。历史控制器、验收夹具和旧读者仍可按原路径调用。保留磁盘协议 `p7-v15`、原配置和历史报告接口。新调用点应使用上表中的责任模块。需要模拟内部函数时，应替换实际使用方的引用。

## 版本与复核

- 新版 216 文件，清单 SHA-256 为 `b765cbebe013a14d4f0250a454cd03822f50a51a52320ad50ee86f3754cc5c78`。开发入口对 [构建器](../../ops/p25/release.py) 另行固定摘要。
- [P27.4 差异归档](p274-originals.zip) 只保存旧清单对应的 20 个变更文件和原构建器。恢复后由原构建器验证 205 项，逐字节对照 P27.5 的独立 source。历史 PIN 未变。旧版本恢复测试使用完整恢复链，避免将新开发文件混入旧树。
- 在独立新旧导出中分别用相同合成夹具冻结、加载、解析七个实验配置。规范化目录前缀（含输入哈希表的路径键），剔除版本相关的 code、root_sha256、template_sha256 和派生的 study.batch。其余协议字段、输入文件摘要、任务、实验分组、预算和 Campaign 配置逐项相同。每侧仍由自身加载器完整校验冻结输入。
- 按 [P27.5 离线复核流程](../p27/handoff-275.md) 重建脱敏报告，结果与原记录相等。历史报告由原冻结源码复核。本次没有新模型请求或付费运行，不能据此推断新版已完成在线验证。

在仓库根用指定解释器验证。输出或恢复到新目录时，已有目录会被拒绝。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S experiment.py check
& $py -I -B -S experiment.py plan --experiment intent_review
& $py -I -B -S ops/p25/release.py --verify runs/t282/release
& $py -I -B -S runs/t282/prior/ops/p25/release.py --verify runs/t282/prior
```

首次重建时用 `ops/p25/release.py --output runs/t282/release` 和 `ops/p25/release.py --p274 runs/t282/prior`。旧目录的验证应使用相同版本的构建器。

## 回归与清理

以下为本次离线针对性回归。回执位于本机 `runs/t282/` 下各 QA 目录。未重跑全部历史套件。

| 回执目录 | 验证内容 | 通过数 |
| --- | --- | ---: |
| qa-9f50a499 | 独立 A/B、恢复、技能快照 | 40 |
| qa-d6dc5957 | 协议、授权、预算、Provider、门禁、意图与证据 | 324 |
| qa-8fcbf27d | 兼容导入、异常退出、入口、独立构建与历史版本恢复 | 42 |
| qa-628aa9a5 | P14 调度和封存、P17 采样、P20 链路 | 43 |
| qa-e2098acc | 末轮技能 A/B 中断恢复、未知请求防重发、配置锁与三组离线科研循环 | 13 |

五组最终回执共有 462 个不同的 pytest 用例编号，均完成 setup、call、teardown 并通过，数量与各组 XML 一致。未把改动前的 43 项、早期失败组中的通过项或重复执行计入总数。末轮用例使用模拟模型响应、真实 CPU 作业与合成数据，覆盖预留后及 A 分支完成后的两次中断恢复。

首次回归遇到一次 Windows 测试事件文件占用。P19 合成记录遗漏父轮编号，在 P28.1 备份中可独立复现，已在夹具中补齐，沿用生产校验。旧构建测试迁移时遗漏的 os 导入也已修复。保留中断、失败和复测回执。回收本次重复导出、临时对照副本和一次性测试目录，保留独立新旧版本与原历史证据。
