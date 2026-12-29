# 历史版本与证据索引

这里保存 P25.2 以前的稀疏源码及其历史上下文。开发从 [项目首页](../README.md) 和 [当前配置指南](../docs/p25/guide-257.md) 进入。归档目录不加入 Python 导入路径，旧命令应先在独立目录中恢复原布局。历史批准、价格和批次不随恢复生效。

## 查找旧文件

保留原来相对于仓库根的路径，前面加 `archive/legacy/`。例如 `p24b/src/` 现在对应 [legacy/p24b/src/](legacy/p24b/src/)。[清单](manifest.json) 的 `files` 键是原路径，值是原文件的 SHA-256。分组键可为一个完整目录或一份文件。

| 内容 | 当前入口 |
| --- | --- |
| 29 个旧版本层 | [全部层](legacy/) · [P20.1-A](legacy/p201/) · [P20.1-B](legacy/p201b/) · [P22](legacy/p22/) · [P23](legacy/p23/) · [P24b](legacy/p24b/) |
| 旧构建、回放、审计和测试脚本 | [P20.1 后续阶段](legacy/ops/p201c/) · [P21](legacy/ops/p21/) |
| Gate、反思、技能和动作研究 | [C 系列](legacy/docs/p201c/) · [D2](legacy/docs/p201d2/) · [D4.2](legacy/docs/p201d42/) · [D5.4](legacy/docs/p201d54/) |
| 评估、研究空间和记忆 | [P21](legacy/docs/p21/) · [P22](legacy/docs/p22/) · [P23](legacy/docs/p23/) · [P23.8](legacy/docs/p238/) |
| 仍按原路径引用 | [A/B 协议和候选](../docs/p201/) · [受信启动器](../ops/p201c/) · [启动器说明与回执](../docs/p201c/) · [P24](../docs/p24/) |
| 查证原引用 | [跨目录链接](links.md) · [运行目录分类](runs.md) · [阶段交接](../docs/p25/handoff-258.md) |

为保持证据字节一致，未改写原报告。跨目录链接可能仍按旧布局书写，请从链接索引访问。实验目录绑定绝对路径、批准或恢复账本，保持原位。索引只证明存在相应名称或引用，未核实其内容。

## 离线校验与恢复

在开发仓根目录运行。第一条命令只验证。恢复只接受 `runs` 下不存在的一级子目录，重名会拒绝写入。恢复时不导入历史应用代码。

```powershell
$py = 'E:\AI\envs\torch-learning\python.exe'
& $py -I -B -S ops/p25/archive.py
& $py -I -B -S ops/p25/archive.py --restore runs/history-view
& $py -I -B -S ops/p25/archive.py --verify runs/history-view
```

恢复器检查 [P25.1 盘点](../docs/p25/inventory.csv)、381 份归档文件以及 `base.zip` 中的 472 个配套输入。后者从固定 Git 对象提取，按原盘点复原换行，校验后封存。独立恢复不依赖开发仓 Git、原工作目录、历史实验或网络。范围为原盘点中除凭据模板外的 853 个文件。恢复不包含数据、凭据、模型权重、实验数据库和 Python 环境。

P20.1 的旧验收脚本根据稀疏层是否存在决定验证模式。要验证 A、B 原始候选，使用恢复后的目录和指定的 Python 环境。

```powershell
Push-Location -LiteralPath runs/history-view
try {
    & $py -I -B acceptance/p201_rc.py --manifest docs/p201/candidate-a.json --pin 3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5
    & $py -I -B acceptance/p201b_rc.py --manifest docs/p201/candidate-b.json --pin 8ac23c5458511e2eb88c46c2749a9f7a7f6b4e57db44751fd5b21d76d32eaed7
} finally {
    Pop-Location
}
```

部分后期脚本依赖受信运行目录或固定工作区，不能仅靠源码恢复重现运行现场。P24b、P25.4 和当前 P25.7 的独立导出仍使用 [release.py](../ops/p25/release.py)。当前独立导出不携带此归档。
