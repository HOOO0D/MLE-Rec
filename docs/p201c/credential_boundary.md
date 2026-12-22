# C0 凭据与进程边界

`ops/p201c/credentials.py` 是本阶段唯一读取工作区凭据文件的程序。只在 check-env 文件检查或通过付费启动审批之后解析根目录 .env。check-runtime、prepare-live-a、status、baseline-only 均不加载此文件。未运行旧 CLI 的 --env-file，未检查或使用任何旧凭据值。

- 只接受独立一行的 `DEEPSEEK_API_KEY` 字面量，可有匹配的单引号或双引号及空格后注释，UTF-8 可带 BOM。遵从冻结 Provider 的字符约束。拒绝重复、变量展开、命令替换、拼接、多行、非普通文件和链接。其他变量只识别相关名称，绝不导入。文件中的旧服务变量无权覆盖固定端点与型号。只有旧凭据而无指定键时拒绝映射。DeepSeek 服务覆盖名也会阻止运行。
- check-env 仅输出 PRESENT、MISSING、INVALID_CONFIGURATION、CONFLICT 之一。PRESENT 只证实本地配置可解析。--key 只核对指定键，--process 只检查进程中是否已有冲突名称。当前分别为 MISSING 和 MISSING，总体 CONFLICT，指向文件侧配置问题，不能据此判断旧凭据归属。进程已有 DeepSeek、旧 MLE_REC 或 OpenAI 的检测范围内服务变量时拒绝混用，A 核心还按名称拒绝 MLE_REC_API_KEY。
- 仅在已获准的控制进程临时设置所需变量，finally 移除。无密钥命令参数、子进程传值或环境转储。使用 -I -S -B，不运行用户启动项、.pth 或第三方 dotenv。先校验清单和解释器，再导入受信源码。P20 构建校验器查询 Git 版本可能继承环境，故只在凭据注入前运行。A 运行时 p14_rc、workspace 和 Study Git 均使用 git_environment 正选环境。
- adapters、supervisor、execution 与 worker_guard 从头构造环境。数值作业使用隔离 Python、专属 HOME/临时目录、CPU、关闭多余句柄。启动器额外拒绝持钥时通过常见 CPython 接口隐式继承或显式传入该键。模拟测试覆盖中断清理和环境选择。此举无法清零进程内存、阻止同权限调试、原生系统调用或恶意依赖。
- DeepSeek 在预算预留和消息构造后取键，仅用于认证头。正文不含认证头。HTTP 调试关闭，错误正文和原始异常不外传，标识过滤敏感值，回显密钥、非法 JSON、非公开字段均不得进入结果缓存。模型私有推理字段不入库。SQLite 持久化脱敏回执和结构化操作结果，本地上下文、日志、数据库与权重仍需受控。模拟成功、回显、异常通过，不保证能识别分段或变形泄漏。禁止开启调试、抓取认证头、上传数据库或日志。
- 训练和验证探针按任务使用 train。Search、Confirm 作业分别得到对应 validation_path、协议和权重。完整 training_config 仍含 train_file 路径，评价函数读取相应开发分区。路径分发不能证明文件访问权限隔离。worker_guard 拒绝 CPython socket、解析、派生进程和常见隐私文件审计事件。Windows 当前没有已验证的内核级网络阻断，应按 Worker 仍可能联网处理。绝不靠探测终测目录验收。
