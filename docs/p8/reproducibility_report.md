# 复现与冻结边界

## 版本记录

- 2026-12-18，Git 基线 `eaa67382f055f34df29139cc3ee29a7434b7eae6`。工作区还含 P6.9、P7、P8 等未提交交付物。单独检出此提交不足以还原 RC。以 [RC1 文件清单](release_candidate.json) 为准，清单自身不参与自哈希。项目包元数据保持 0.3.0。
- Windows-10-10.0.22631-SP0，AMD64，Python 3.11.17，PyTorch 2.14.1+cu126，NumPy 2.4.6，filelock 3.32.3，PyYAML 6.0.3，pytest 9.1.1。禁用 GPU，作业 CPU。依赖版本、绝对路径与代码都可能影响复现。按原字节保留换行，使用 Git 时注意 autocrlf。
- `p7-v1` 主任务 `ml100k-bpr-basket-v1`，Campaign `p6.4-v6`、有限空间 `p65-finite-v1`。P7 清单 SHA-256 为 `e03053b12313352ffbac5617b4c31823f5a3c661339f8067ec6aeefe77627abd`。Harness 37 项摘要 `31a84e144fb3e67a200ef8beb441ffdb971577f3fae1b6f8b52a77acfdfc436f`。StudyRunner 49 项摘要 `6ac462a32167aad552fff6f621b96d46c89794980638436314c58950ef56898a`。后二者使用 `skills.digest` 对文件哈希映射计算。
- 运行中 `src/mle_rec/cli.py` 发生注释变动。RC 采用已验证的原始 SHA-256 `742088e145cfcbc53115e1aa9ac3b5b739919d6e4fd477e5a38f7007de734e22`。当前工作区版本保留。`acceptance.p8_rc --output` 仅对清单中声明的该文件允许从基线 Git 取回并核对，在新目录写入。其他差异直接拒绝。无需修改旧数据库、Git 索引或工作区。单独验证命令对不一致的开发树应报错。工具仅校验清单所列文件，使用可信清单和新目录，清单并非签名。
- [P7 Manifest](../p7/benchmark_manifest.json) 固定原始 MovieLens 100K 完整活动、943 用户、1670 个训练物品、93975 条训练交互。用户内最后三个不同时间戳形成 Search、Confirm、Test，前两段有效用户分别 940、942。按训练目录全量未见排序，同分按物品 ID。BPR-MF 固定 DIM 32、INIT_STD 0.1、Adam、lr 0.01、batch 1024、最后第 12 轮。种子与门禁见[架构](architecture.md)。Amazon 仅作原协议回归。

| 输入 | SHA-256 |
|---|---|
| u.data | `06416e597f82b7342361e41163890c81036900f418ad91315590814211dca490` |
| train | `34a545d96f31291ccfd05bcfdedb718be78e7e09e67f8027f130e701d48dd93e` |
| Search | `55d3c13d390f121831b153c8dcb933b736c956f13b602e6d246d92183c327c9a` |
| Confirm | `373eb868ac479a0fc4570bc3ae4fd1aa13900ac64e67a9b8f95d04f9a296b04d` |
| Test 承诺，未评分 | `1497ab1ecf10bca8843dae7345c9ca32138ffcb24b4fb2a1720649dda5ddcee8` |

## 重跑和恢复

按[快速开始](README.md)准备独立版本并重建公共目录。每次实验用新根目录。复现依次核对固定来源、逐种子 Search/Confirm、胜者、门禁、已执行种子数与成本。确认重复训练与外部 API 可用性是两个不同问题。全量回归命令如下。

```powershell
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
python -B -m pytest -q -p no:cacheprovider --basetemp="runs/rc-test-$(New-Guid)" --tb=short --durations=3
```

已经开始的单元如中断，先核对原路径、环境、P7 清单和承诺、批次 freeze、驱动及源码哈希。仅在活动批次与这些输入都匹配且无其他运行者时，通过同一环境中的 `study_runner.load(root)` 和 `run_cell(root, cell_id, resume=True)` 恢复。检查终态、`check_baseline`、调用账本后再 `seal(root)`。遇到未知远端结果先核账，不能自动重发。已封存批次只读复核。`p8_evidence` 需要原始权重、公开输入和相同环境。分发的脱敏 JSON 支持查看和配对检查，不含数据库、私有 Test 或模型权重。

本次恢复与真实耗时见[运行报告](campaign_acceptance.md)。未重新执行历史远端请求、旧 GPU 训练及历史私有 Checkpoint 全量审计。历史归档用原版本读取。
