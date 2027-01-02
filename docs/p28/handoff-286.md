# P28.6 实验入口整合与验收

[操作指南](entry-286.md) · [核心清单](core-286.json) · [上阶段](handoff-285.md)

## 改动范围

保留根目录 `experiment.py` 作为本地受信入口。它清理继承环境、校验构建器和清单，再根据明确选择加载开发树或独立源码。可选配置名从清单读取。入口本身是信任起点，单独分发时需一并核对入口文件及其构建器摘要。对仅有核心导出的副本，入口文件需要另附。

| 职责 | 文件 |
| --- | --- |
| 参数、目录和独立源码暂存 | [experiment.py](../../experiment.py)、[cli.py](../../src/mle_rec/experiment/cli.py) |
| 套用配置、冻结、重验任务和传输 | [batch.py](../../src/mle_rec/experiment/batch.py) |
| 分派基线、启动、恢复、封存 | [launch.py](../../src/mle_rec/experiment/launch.py) |
| 模拟传输与重建调用位置 | [demo.py](../../src/mle_rec/experiment/demo.py)、[simulated_transport.py](../../acceptance/simulated_transport.py) |
| 真实审批、基线锚点、凭据窗口与进程保护 | [live.py](../../src/mle_rec/experiment/live.py)、[transport_guard.py](../../src/mle_rec/experiment/transport_guard.py)、原 [credentials.py](../../ops/p201c/credentials.py) |
| 预算摘要、封存和结果复核 | [presentation.py](../../src/mle_rec/experiment/presentation.py) |

原测试中的 Wire、DesignWire 和 MemoryWire 已迁到验收模块。运行演示无需动态执行测试文件。新增 [入口测试](../../tests/test_unified_entry.py)，同步更新原入口、流程、运行时、清单及历史恢复测试。未修改 Agent、Memory、Tool、Skill、模型训练实现、Provider、评价门禁、价格常量或预算裁决。

## 可复现证据

- 工作区 HEAD 为 `e4fab6de9006221955c7df9aad68072fad464c1a`，含前期未提交工作。迁移前 `runs/t286/before.zip` 中的 1,062 个开发文件均已回读，备份摘要为 `0d124451f530e24f2f258ab3a179049a1f62bc463bd898bf679fc4920bc88e4c`。
- 本版入口 SHA-256 为 `de763f7b31ac76960bb102a03bed0c4167edccbfc35b3bdd847057d1ce4ca216`，构建器为 `c5d82b8a93bee0be67a0753eacd76f567c7ce6eb19d42d265055c57a2b03e294`。独立核心 `runs/t286/core` 共 282 个文件，清单 PIN 为 `160c8dd4f4987eeda9363655138ed4d99498e8bce3ced51099fd1e513346526b`。
- [差异归档](p285-originals.zip) 含 5 个改动前文件。通过 `--p285` 重建的 `runs/t286/prior` 与上一阶段 `runs/t285/core` 的 270 个文件逐字节相同。
- `runs/t286/staging` 使用占位文件测试独立源码装载。确认没有混用开发树模块，核验 191 个 StudyRunner 候选文件和 7 个配置，真实传输窗口始终关闭。占位数据不能用于实验。
- `runs/demo-p286first` 是整合过程中的早期模拟演示，运行了基线和 3 次模拟弃权。后续调整了恢复逻辑，当前源码不能接续此开发中间版本。最终版本以下面的独立回归为准。

## 关键场景

1. `intent_review` 使用合成数据，经过统一分派、真实 CPU 训练与独立开发评价。在首轮取证结果已结算、动作名称尚未归档时中断。恢复使用已结算回执确定模拟计数，继续原批次。基线及前三轮各测量三个种子，后三轮合法弃权，全部六轮完成，30 个模拟响应编号唯一，未知和待结算均为 0。封存后重复查看结果一致，拒绝再次执行。
2. 真实执行路径离线核对错误批次、旧日期、缺少外部控制确认、未结算请求、非授权子进程环境和超出请求数等情况。使用测试替身核对基线验证、开启窗口、分派、关闭窗口的顺序。未使用真实凭据、未执行付费请求。
3. 开发入口的演示和真实模式使用不同目录，默认离线。真实执行需要独立源码、受审配置、当日价格确认、显式批次批准和外部控制确认。真实续跑不重置计时器。基线中断后恢复只补齐基线。未结算或未知请求必须停下。

## 验收回执

迁移前 `runs/qa-297962ae` 的 31 项通过。开发中 `runs/qa-72eb8367` 的 268 项通过。二者不重复计入最终回归。

| 最终回执 | 范围 | 通过 |
| --- | --- | ---: |
| `runs/qa-e7efb8c8` | 统一入口、授权与凭据窗口、分阶段中断恢复、配置、调度、Provider 和预算 | 272 |
| `runs/qa-3b94effe` | 独立副本、旧命令兼容、结果篡改拒绝、历史版本重建 | 34 |
| `runs/qa-a064b1e4` | StudyRunner 原流程、三种模拟条件、已结算操作恢复、未知请求和非法响应暂停 | 13 |

319 个不同的测试编号，逐项核对 setup、call、teardown 和 JUnit XML。均通过。工作树差异检查通过，两个既有 calibration 文件仍有 Git 换行提示。

**边界**　本次真实请求 0 次，费用 0 元。未读取真实密钥、推荐数据、真实 Test 或终测保管区。没有进行执行日核价、真实批次冻结、账户费用硬限或系统级隔离验收。外部条件需独立落实，不能由命令行确认代替。离线测试无法证明真实服务可用。

止于 P28.6。P28.7 可使用上述清单、独立副本、迁移前备份和回执开展完整回归与独立重建。
