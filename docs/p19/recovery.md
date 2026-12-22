# P19 冷启动与恢复协议

本阶段只给 p7-v15 / Active_17 / bootstrap-v1 开通合成 CPU 分支。旧 Integration 使用 generated（评分树），Evolve 使用 fixed（数值）、需 live 和合格快照，二者的 scope_of 不同；原 scripted 最多三轮。不能把 Integration 的结果当作 Evolve 的建议。新分支固定 P17 训练空间，A、B 和后续复用也必须匹配该作用域，保留旧门禁。原 validate_boundary 看到预约文件直接返回；新分支在此之前分派，文件本身不再表示验证成功。

## 权威记录与转换

StudyRunner 持批次锁，Harness 负责实验和门禁。mem.episodes 和 experiments 通过同一 ATTACH 事务保存研究记录；mem.studies 的 report 保存验证状态。技能状态变化和裁决/激活分别在相应事务提交。JSON 是投影，不是第二个许可来源。主组训练种子 42/43/44，A、B 的隔离子任务各 1042/1043，每臂三轮、12 次离线调用、零网络额度。运行前核对候选、证据、预算和作用域。每组从各自根恢复，不复制兄弟组的记忆。

|提交的状态|下次可执行的工作|恢复检查|
|---|---|---|
|第三轮归档|仅取前两轮已完成配对事实。无候选输出 NO_CANDIDATE|重复、不一致或不够两条不能签发技能|
|RESERVED|核对计划、补齐预约投影，启动 A|校验批次和唯一候选，不能从文件名推断已完成|
|A_RUNNING|核对 A 的 Harness，补未完成的实验|有不确定账单、缺失或损坏记录则暂停核账|
|A_DONE|核对 A 成本与回执，启动 B|不重复 A，不改变留种或规则|
|B_RUNNING|复核已完成 A 和 B 前缀，继续 B|逐次核对动作、实际投递、作业、评估、版本和费用|
|DECIDED|仅 VALIDATED 可以激活|按 study.metrics/passes 重算；REJECTED 废弃，INCONCLUSIVE 不激活|
|ACTIVATED|发布报告和结果|这是激活处理已结束的状态名，拒绝时没有 ACTIVE 事件，不能据此认定通过|
|PUBLISHED|复核所有账本后才可开始第四轮|只在合法边界刷新快照，封存后拒绝继续；快照与第四轮实际交付一致|

一般恢复命令：`& $py -B study_runner.py --root $batch run Active_17 --resume`。发现 PAUSED 先核账，不删除预约、不更换留种、不改保护文件重试。无可靠完成证据不得宣称有效，数据不可信的暂停与已完整对账但比较证据不足的 INCONCLUSIVE 分开处理。

## 验收方式

[验收驱动](../../acceptance/p19_cycle.py) 的 c 为不中断对照，r 对同一实验批次依次在预约、A 完成、B 首轮、裁决、激活处理结束后注入中断。逐个 interruption 证据从最终历史前缀、技能事件和结果重建。每个根单独逐项核算预留、实际秒数和余额；根之间只比固定方案、结果、调用数、非时间余额与可见版本，不要求运行 ID、Git 时间戳或墙钟相同。实测记录见 [交接](handoff.md)。
