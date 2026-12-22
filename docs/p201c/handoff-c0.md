# P20.1-C0 交接 · 2026-12-22

**本地工程验证已完成，正式运行 BLOCKED。** 本阶段不签发许可，不进入 C1。真实 DeepSeek 请求 0、付费 Token 0、费用 0 元。未访问账户或探测模型端点，未启动真实批次、公开基线、论文采集或终测。只查授权的 DeepSeek、GroupLens 公开页面。研究能力及收益未评价。

## 交付与回退

新增 `ops/p201c/live_a.py`、`credentials.py`、`test_live_a.py` 及本目录 [readiness.md](readiness.md)、[credential_boundary.md](credential_boundary.md)、[provider_review.md](provider_review.md)、[live_a_plan.json](live_a_plan.json)、[operator_guide.md](operator_guide.md)、本交接。未改开发根、A/B 源码层、历史候选、已有批次或 .env。无提交、推送、标签或发布。停用独立启动器即可回退，不要用旧 CLI 替代真实入口。

|新增文件|SHA-256|
|---|---|
|live_a.py|101e276951fb786fc560d1ba315f1c397ccadcb10659ddb3a5bd1adf5c92016c|
|credentials.py|4b8c9b84886eaf0c38cef1bf6f3d92ce4c3b0693a00dd6caef11ad0294f18bc9|
|test_live_a.py|11d23d7c665002cee9714b9c7c6f5a055d0e9643025246d6e0c2b626cb95d259|
|live_a_plan.json|291c628cc03e5c9ad7e57f6b6630d3476fce8c5ade9c6120e0aa330361fbb923|

## 本次执行

本机默认沙箱初始化失败，使用经过审批的本地 PowerShell 命令执行。核验和测试在无服务凭据环境内进行，实际文件只交由 check-env 本地受信解析，未展示内容。首轮只读检查和最终复核均验证了原树 A、B，留存副本和 paid 源码。各用 `-I -B acceptance/p201_rc.py --manifest docs/p201/candidate-a.json --pin <A独立PIN>` 或 B 的 p201b_rc.py、candidate-b.json 与 B PIN，均退出 0。详见[身份与调用链](readiness.md)。

|检查|退出码|结果|
|---|---:|---|
|A 新建 runs/cb1a780，测试后再校验|0 / 0|139 项|
|A 定向 pytest，runs/tb1a780|0|96 通过，0 失败，0 跳过，53.09 秒|
|启动器 unittest，独立临时目录|0|最终连续两次 9/0/0，3.698 秒和 3.195 秒，不重复计数|
|check-runtime、prepare-live-a、status、无参数|0|A 源码、规范批次摘要、公开输入和角色核验成功，FROZEN，0 预约|
|check-env --process、--key、总检查|2 / 2 / 2|MISSING / MISSING / CONFLICT。指定键尚未就绪|

新增测试首次拦截了 platform.platform 调用的本机 gethostname，已只放行该本机查询，仍拒绝网络 socket 和地址解析。扩展命令分派测试后有一次 Windows 临时测试文件清理遇 WinError 32，已仅对测试夹具清理增加有限等待，旧临时根 runs/tmpm3_hti1e 可能留有合成审批文件。不重试模型或作业。最终共 **105 项不同测试通过**。交接中的 484 和 608 为历史数字。未重复全量预演。旧回归的 test_unknown_never_repeated 用合成 CPU 基线和一次中断模拟，恢复两次仍只有一次传输，整槽保留，状态 PAUSED。新测试用内存 HTTPS 替身覆盖成功、认证信息回显与异常，使用模拟审批与替身 run_cell 覆盖执行分派。

复现下列离线子集前以干净的无凭据会话启动，每次用新短目录，非零退出即停。基线样例只使用合成输入。

~~~powershell
Set-Location E:\AI\MLE-Rec
$py = 'E:\AI\envs\torch-learning\python.exe'
$env:PYTHONNOUSERSITE='1'
$env:PYTHONIOENCODING='utf-8'
$env:CUDA_VISIBLE_DEVICES='-1'
$env:OMP_NUM_THREADS='1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:PYTEST_ADDOPTS=''
$env:PYTEST_PLUGINS=''
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:GIT_OPTIONAL_LOCKS='0'
$pin='3f764e5e92c46a4b204de69de0e416e47ca0877b14efa19a5df5bf91298470a5'
$id=(New-Guid).ToString('N').Substring(0,6)
$base=Join-Path $PWD "runs/c$id"
$temp=Join-Path $PWD "runs/t$id"
if ((Test-Path $base) -or (Test-Path $temp)) {throw 'fresh paths required'}
& $py -I -B acceptance/p201_rc.py --manifest docs/p201/candidate-a.json --pin $pin --rebuild $base
if ($LASTEXITCODE) {throw 'rebuild failed'}
Push-Location $base
try {
  $env:PYTHONPATH='src'
  & $py -B -m pytest -p no:cacheprovider -q --tb=short --confcutdir=. -c pyproject.toml --basetemp=$temp tests/test_p201_provider.py tests/test_p201_protocol.py tests/test_p201_budget.py tests/test_p201_harness.py tests/test_p201_runtime.py::test_unknown_never_repeated
  if ($LASTEXITCODE) {throw 'offline tests failed'}
  & $py -I -B acceptance/p201_rc.py --manifest docs/p201/candidate-a.json --pin $pin
  if ($LASTEXITCODE) {throw 'source drift'}
} finally { Pop-Location }
& $py -I -S -B ops/p201c/test_live_a.py -v
if ($LASTEXITCODE) {throw 'launcher tests failed'}
~~~

## 下一阶段

本地启动器 PASS。凭据注入 BLOCKED。协议和数据外发各 CONDITIONAL。环境隔离、外部费用硬限、正式运行各 BLOCKED。等用户明确授权 C1 后，先按[操作手册](operator_guide.md)补齐实际配置、隔离、日历、外发和外部限额证据。仅获准的基线可单独执行，再由人工复核是否申请付费。原审批与历史数字都不能授权新请求。
