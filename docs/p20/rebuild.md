# P20 · 离线候选重建与快速复核

`p20-offline-v1` 是合成 CPU 开发候选，不是 Git 版本或发布包。**保留清单、独立保存的 PIN、受信校验入口、白名单文件原字节和匹配环境**。清单本身不能恢复已丢失的内容。只在已审核、无凭据、无外网、无私有数据及终测挂载的本地环境操作，使用受信解释器、已安装依赖、Git 和 PATH，不允许其他进程同时修改源或目标。不得用重新生成的清单或从待验文件现算的 PIN 替代原记录。

## 首次建单与日常核验分开

PowerShell，从候选源码根开始。下例适用本机短路径。新环境须预先匹配 `pyproject.toml` 和清单 `environment` 中的 Python、解释器字节摘要、平台、SQLite、Git、PyYAML、filelock、torch、numpy、pytest；不会下载或安装。清单不签发依赖包，也不证明第三方库的完整性。不要使用带外部项目路径的 editable 安装、`.pth`、用户站点或自动加载的插件。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'; $env:PYTHONNOUSERSITE='1'; $env:PYTHONIOENCODING='utf-8'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; $env:PYTEST_ADDOPTS=''; $env:PYTEST_PLUGINS=''
$env:CUDA_VISIBLE_DEVICES='-1'; $env:OMP_NUM_THREADS='1'; $env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'; $env:GIT_OPTIONAL_LOCKS='0'
$manifest='docs/p20/candidate.json'
```

**仅建单人首次执行**，先人工审阅允许路径及内容（含并行新增的 P20 模块和测试），确认没有内嵌私有信息。禁止在已有候选上补签。每轮修订使用新目录、新清单和新 PIN，保留原物。

```powershell
& $py -B -I acceptance/p20_rc.py --create $manifest
if ($LASTEXITCODE) { throw 'create failed' }
```

仅输出一行小写 SHA-256，绑定 JSON **原始字节**，包括末尾换行。将它和本次版本标识独立留存；后续 `$rcPin` 从受信外存记录取得，不从目录内读取。PIN 是内容承诺，不是签名或授权，不能防御同时替换入口、源、清单及外存摘要。

## 从已锁定源重建

**日常复核从这里开始，不执行 `--create`。** 入口本身属于信任根；在执行前从已核 PIN 的清单独立比对它。仅核验可去掉 `--rebuild`。脚本强制 `-B -I`，忽略继承的 PYTHONPATH，不导入 `mle_rec`、采集器或候选中的任何包。它按本地白名单对比字节、历史锚点、依赖和方法元数据，不拿传入 JSON 的键拼接复制路径。只把已核的内存快照写入**不存在**的目录，复读核对后最后发布原始清单。失败立即停止；不修补、不复用失败目录。

```powershell
$rcPin=Read-Host '独立留存的 P20 文件 SHA-256'
function Check-Rc {
    if ($rcPin -cnotmatch '^[0-9a-f]{64}$' -or (Get-FileHash $manifest -Algorithm SHA256).Hash -ne $rcPin) { throw 'pin' }
    $known=(Get-Content -Raw -Encoding UTF8 $manifest | ConvertFrom-Json).files.'acceptance/p20_rc.py'
    if ((Get-FileHash acceptance/p20_rc.py -Algorithm SHA256).Hash -ne $known) { throw 'entry' }
    & $py -B -I acceptance/p20_rc.py --manifest $manifest --pin $rcPin
    if ($LASTEXITCODE) { throw 'candidate drift' }
}
Check-Rc
$copy="runs/r$((New-Guid).ToString('N').Substring(0,6))"
& $py -B -I acceptance/p20_rc.py --manifest $manifest --pin $rcPin --rebuild $copy
if ($LASTEXITCODE) { throw 'rebuild' }
Set-Location -LiteralPath $copy
Check-Rc
```

## 副本内快速开始

以下从新副本根执行。校验后才启动项目进程，进程仅用当前目录和相对 `src`；预检确认导入位置。不要携带原目录的绝对 PYTHONPATH、任务路径或缓存。pytest 显式限定配置、收集路径与父级配置搜索边界；每次换短 GUID，避免 Windows 深层路径超长。全量回归另在主工作树执行，不把全量测试或旧运行目录搬入副本。

```powershell
$env:PYTHONPATH='src'
# 新副本不含 runs；pytest 仅新建末级 basetemp，先在副本内建空父目录。
New-Item -ItemType Directory -Path runs -ErrorAction Stop | Out-Null
$env:HF_HOME=Join-Path $PWD 'runs/hf-empty'; $env:TORCH_HOME=Join-Path $PWD 'runs/torch-empty'
Check-Rc
& $py -B -c 'from acceptance import p20_matrix as m; m._candidate(); print(m.ROOT)'
if ($LASTEXITCODE) { throw 'foreign imports' }
& $py -B study_runner.py --help
if ($LASTEXITCODE) { throw 'CLI' }
$special=@('tests/test_p14.py','tests/test_p16.py','tests/test_p17.py','tests/test_p18.py')
$special+=@(Get-ChildItem tests/test_p19_*.py,tests/test_p20_*.py -File | ForEach-Object FullName)
Check-Rc
& $py -B -m pytest -c pyproject.toml --confcutdir=. -q -p no:cacheprovider --basetemp="runs/t-$((New-Guid).ToString('N').Substring(0,6))" @special
if ($LASTEXITCODE) { throw 'special regression' }
Check-Rc
```

正式采集按下列顺序**串行**，不是快速自检。每次把命令打印的证据摘要独立记录。`Check-Rc` 是启动前门禁，不替代各自的批次封印、账本、权重、技能、回执和证据 PIN；任何漂移都停止。`legacy` 的合成保管区仅由该驱动创建并检查，不传外部路径。`cycle/public` 是本轮生成的合成开发输入，联调与独立技能验证共用它，其余根、缓存、预算和记忆隔离。

```powershell
$root=Join-Path $PWD "runs/m$((New-Guid).ToString('N').Substring(0,6))"
New-Item -ItemType Directory -Path $root -ErrorAction Stop | Out-Null
Check-Rc
& $py -B -m acceptance.p15_collect "$root/legacy" --all
if ($LASTEXITCODE) { throw 'legacy' }
Check-Rc
& $py -B -m acceptance.p17_sampler "$root/sample"
if ($LASTEXITCODE) { throw 'sampler' }
Check-Rc
& $py -B -m acceptance.p19_cycle "$root/cycle"
if ($LASTEXITCODE) { throw 'cycle' }
Check-Rc
& $py -B -m acceptance.p20_chain "$root/link" --public "$root/cycle/public"
if ($LASTEXITCODE) { throw 'chain' }
Check-Rc
& $py -B -m acceptance.p20_matrix $root --record
if ($LASTEXITCODE) { throw 'matrix' }
$matrixPin=Read-Host '独立留存的矩阵 PIN（不是 rcPin）'
Check-Rc
& $py -B -m acceptance.p20_matrix $root --verify $matrixPin
if ($LASTEXITCODE) { throw 'receipts' }
```

## 范围、外部资源与回退

- `files` 绑定正式入口、源码及 SQL、模型、配置、脚本回复、方法、动作与提示、采样、诊断、预算、技能、评价、采集器、专项测试和标量夹具。`study` 记录基准参数和脚本默认值，不覆盖各个驱动预设的特殊预算；实际值按 `batch.json` 和账本核对。`initial_state` 不导入旧库或合格技能；手工建议只按已锁定源码和显式分组生成。`corpus` 是自制离线片段及构造器，不是实采授权或真实模型证据。P15 原判据和 P14 R2 原清单只读；当前 Study 仍用 `p14_rc.candidate()` 绑定本批代码，不调用 R2 专用 `p15_audit --run`。
- 无 `.git`、`runs`、`docs/operator`、用户文件、凭据、数据分区、缓存、数据库或权重。BGE 只登记 `BAAI/bge-small-zh-v1.5` 的指定 revision 和三项文件 SHA-256；本轮不启用 dense/hybrid，不读取默认模型缓存。启用前须另行确认该修订的模型、分词器和权重许可与本地使用权限，提供独立受信快照，`embedding.BGE` 逐项校验后才可用；无许可、缺文件、摘要不符不能启用，不自动下载或降级。
- P7 公开开发分区另验，须具备 MovieLens 100K 本地使用许可。若有单独获准的**仅三分区**目录，可在 `Check-Rc` 之后执行 `& $py -B -I acceptance/p20_rc.py --manifest $manifest --pin $rcPin --public-dir $approvedPublic`，非零即停。只按 P7 主清单核对 `train.tsv`、`search.tsv`、`confirm.tsv` 的字节，不复制、不遍历目录、不读取任务或任何其他分区。通过不代表基线已复现；缺失时单列未验证。Confirm 不是最终 Test。
- 回退用对应的独立原始副本，不改签旧树。核对 P8 RC1 `docs/p8/release_candidate.json` 文件 SHA-256 `55e15ebda301356d75c7975d2639c509e47abc7854a2438c3290380bf7a1698a` 后在该副本执行 `& $py -B acceptance/p8_rc.py`（原 ZIP 白名单恢复见主树 `docs/p9/handoff.md`）。P14 R2 原副本核对 `docs/p14/candidate-r2.json` 文件 SHA-256 `d980e5f097964a4d2ae0e519d194f6f6ccd8e34bf2d106467b9cff5652617012` 后执行 `& $py -B acceptance/p14_rc.py`，需要重建时追加 `--rebuild $newRoot` 并在新副本重验。P20 仅含 R2 历史清单，不含可执行的 R2 快照；不能以 HEAD 或 P20 文件补齐旧字节。
