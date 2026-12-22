# P19 对 P15 的矩阵增量

[原始矩阵](../p15/matrix-v1.json) 保持不动；此处仅判 bootstrap-v1 合成 CPU 新路径。证据见 [交接](handoff.md)。

|任务|判定|范围|
|---|---|---|
|bootstrap|PASS|空库，四轮、三轮归纳边界、留种 A/B、第四轮实际读取。与后续建议接收者均为 P17 采样空间；不冒充旧 Validated/Evolve。|
|reservation、resume|PASS|五点顺序中断后原账本恢复，对照组和恢复组各 15+24 次调用。重复证据、超支、伪造及状态不明不放行。|
|skill|PASS 机制；实际资格 CONDITIONAL|自然拒绝、废弃，A 未见建议、B 三轮收到但未声明采用；未激活。激活后发布与新 Campaign 读取仅在隔离测试覆盖，不能签发正式技能。|
|history、report、seal|PASS 开发|四条版本记录、反例、技能请求、预算、剩余和可见性可反查，封后拒绝继续。|
|sample、observe|沿用 P17，新增独立臂|仅精确匹配冻结合成子任务才能使用留种。主组与普通入口不放宽。|
|其他|保留前判|P18 离线链仍限自制材料；真实资料、模型无新授权。regularize 非选中分支。|

