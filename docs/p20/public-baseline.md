# P20 B2｜P7 公开输入与历史基线（只读）

**P20 B2 公开开发基线 PASS：新副本复现原模型，18/18 指标、6/6 张量摘要完全一致。** 下方预检是历史记录核对；末节才是本轮新候选的独立运行。未访问真实 Test 或终测区。Confirm 是开发确认集。

## 可用性与锚点

核对 [P7 主清单](../p7/benchmark_manifest.json) 的 `primary` 和 `results_sha256`，不取 compatibility 分支。清单文件 SHA-256 为 `e03053b12313352ffbac5617b4c31823f5a3c661339f8067ec6aeefe77627abd`。`primary.source_sha256`（311–322 行）白名单内 10/10 一致，含原 backbone、独立评价和准备器、配置。`task.yaml` 的协议与 `primary.protocol`、训练设置与 `primary.config.training` 加规模和 train_file 一致；按 [P8 任务约束](../../acceptance/p8_campaign.py#L14) 补齐默认值、剔除路径后摘要为 `9fb47d1aa2b78fb74c6df537914756fb26fbd2f5249ec5c689e435b58b8a2c4b`。清单中的**公开承诺对象**与 `runs/d1430d2/commitment.json`、`batch/batch.json` 的 commitment 相同，只比较对象，不用它定位、验证任何标签文件。

| `data/p7-public/` 文件 | 内容核对 | SHA-256（文件字节） |
|---|---|---|
| `task.yaml` | 原 ml100k / BPR-MF，CPU、12 epoch、batch 1024、lr 0.01 | `ee922144325347a06a3db23d29af6457a7c8a11b87cc0b907036adf9b550ad84` |
| `train.tsv` | 371220 B，943 用户、1670 物品、93975 事件 | `34a545d96f31291ccfd05bcfdedb718be78e7e09e67f8027f130e701d48dd93e` |
| `search.tsv` | 374233 B，940 用户、1887 正例 | `55d3c13d390f121831b153c8dcb933b736c956f13b602e6d246d92183c327c9a` |
| `confirm.tsv` | 386153 B，942 用户、1982 正例 | `373eb868ac479a0fc4570bc3ae4fd1aa13900ac64e67a9b8f95d04f9a296b04d` |

按 [public / extend](../../src/mle_rec/p7_integrity.py#L12) 口径检查：训练用户和物品词表连续；每行用户唯一，训练前缀至少两项，正例与历史不重复、索引合法；Search 前缀等于 train，Confirm 前缀等于逐用户追加有效 Search 正例后的历史。两集各用自己的有效用户分母（均 ≥95%），每位至少 10 个未见候选；不重划分。原[评价](../../benchmark_p7/evaluate.py#L18) 是训练词表全量未见排序、同分按物品 ID、多正例二值相关、用户宏平均，再等权汇总种子，不是采样排名。

## R2 留存值对原表

`runs/d1430d2/batch/baseline.json` 文件哈希 `1484bc98d7d00b0acab944ae9399e17f255a3097188d80949635a30792675f33` 与 [R2 公开证据](../p14/evidence-r2.json#L858) 对应；[原表](../p7/baseline_results.csv#L24) 哈希 `cd20b090037421a77541f2b434cb1c01731045fc3ed7837e6e3caa122fce1c99`。只选第 24–29 行 `primary,ml100k`，按 stage、seed 一一对应，不用 Random、筛选值或其他方法。下表只为阅读舍入；全精度按 [check_baseline](../../acceptance/p8_campaign.py#L58) 的严格 `<1e-12` 逐值比较，**18/18 一致，最大绝对差 0.0**，两个阶段的数组也与 R2 公开摘录全等。

| 阶段 | 种子 | Hit@10 | Recall@10 | NDCG@10 |
|---|---:|---:|---:|---:|
| Search | 42 | 0.184042553 | 0.106374536 | 0.064739449 |
| Search | 43 | 0.186170213 | 0.106358916 | 0.065852806 |
| Search | 44 | 0.187234043 | 0.110472391 | 0.063681759 |
| Confirm | 42 | 0.192144374 | 0.109739494 | 0.062457274 |
| Confirm | 43 | 0.180467091 | 0.101372039 | 0.063455678 |
| Confirm | 44 | 0.174097665 | 0.097070569 | 0.057009817 |

Search / Confirm 平均 NDCG@10 约 `0.06475800444 / 0.06097425600`。旧批 `arms/Agent_17/Agent_17/{campaign_summary,budget_ledger}.json`：READY、完成候选 0、调用 0、计量 55.0099 秒、墙钟 58.4472 秒，**不是本次耗时**。旧设置 `bpr_mf.py: DIM=32, INIT_STD=0.1`；`baseline.json` 60–73 行按 42/43/44 保存三对 user/item 训练后张量字节摘要，`digest(tensors)=b021dc54625d59aed209d995f65073689ea1812a0d712027e10080c95a2a0ae5`。这是对旧摘要列表的指纹，不是重算权重，也不证明新候选张量一致。

## 环境及只读复核命令

指定解释器 Python 3.11.17，包元数据 torch 2.14.1+cu126、numpy 2.4.6、PyYAML 6.0.3、filelock 3.32.3；包名不代表用过 GPU。公开输入/原表、编码器两个只读检查退出码均为 0。下方为可从仓库根运行的合并复核命令；仅取数据类字段默认值，不构造 TaskSpec（其校验会访问凭据环境），不导入批次、不执行旧签名的 `study_runner.load`，不用 pytest 或任何训练命令。

```powershell
$py='E:\AI\envs\torch-learning\python.exe'
$env:PYTHONPATH='src'; $env:CUDA_VISIBLE_DEVICES='-1'; $env:HF_HUB_OFFLINE='1'; $env:OMP_NUM_THREADS='1'
@'
from pathlib import Path as P
from dataclasses import fields, MISSING
import csv, json, yaml, hashlib, statistics
from mle_rec.schemas import TaskSpec
from mle_rec.skills import digest
J=lambda f:json.loads(P(f).read_bytes())
H=lambda f:hashlib.sha256(P(f).read_bytes()).hexdigest()
a=P('data/p7-public'); b=P('runs/d1430d2/batch'); c=P('docs/p7/baseline_results.csv')
f=P('docs/p7/benchmark_manifest.json'); m=J(f); p=m['primary']; e=J('docs/p14/evidence-r2.json')['public_cpu_baseline']
assert H(f)=='e03053b12313352ffbac5617b4c31823f5a3c661339f8067ec6aeefe77627abd'
assert H(a/'task.yaml')=='ee922144325347a06a3db23d29af6457a7c8a11b87cc0b907036adf9b550ad84'
t=yaml.safe_load((a/'task.yaml').read_bytes()); q=t['protocol']
assert m['status']=='PASS' and q==p['protocol'] and p['config']==J('configs/benchmarks/p7.json')
src={f'backbone/{x}.py' for x in ('amazon','bpr_mf','train')}|{f'benchmark_p7/{x}.py' for x in ('__init__','calibrate','check','evaluate','prepare','report')}|{'configs/benchmarks/p7.json'}
assert set(p['source_sha256'])==src and all(H(n)==p['source_sha256'][n] for n in src)
assert H('configs/benchmarks/p7.json')==q['config_sha256'] and H('benchmark_p7/prepare.py')==q['prepare_sha256']
assert all(P(t[k])==P(n).absolute() for k,n in zip(('source_dir','train_entrypoint','evaluation_entrypoint'),('backbone','backbone/train.py','benchmark_p7/evaluate.py')))
assert t['training_config']==dict(p['config']['training'],train_file=str((a/'train.tsv').absolute()),n_items=1670,n_users=943)
assert [t[x+'_path'] for x in ('dataset','validation','confirmation')]==['train.tsv','search.tsv','confirm.tsv']
assert J(b.parent/'commitment.json')==p['final']['commitment']==J(b/'batch.json')['commitment']
u=dict(t,training_config=dict(t['training_config']))
for x in fields(TaskSpec):
    if x.name not in u: u[x.name]=x.default if x.default is not MISSING else x.default_factory()
for k in ('dataset_path','validation_path','confirmation_path','source_dir','train_entrypoint','evaluation_entrypoint'): del u[k]
del u['training_config']['train_file']
assert digest(u)=='9fb47d1aa2b78fb74c6df537914756fb26fbd2f5249ec5c689e435b58b8a2c4b'
h={}
for name,key,num in [('train','train',943),('search','validation',940),('confirm','confirmation',942)]:
    path=a/(name+'.tsv'); assert H(path)==q[key+'_sha256']; seen=set(); n=0
    for r in path.read_text('ascii').splitlines():
        if name=='train':
            i,*y=map(int,r.split()); z=[]; assert len(y)>=2
        else:
            i,y,z=r.split('\t'); i=int(i); y=list(map(int,y.split())); z=list(map(int,z.split())); assert h[i]==z and 1670-len(z)>=10 and y
        assert i not in seen and len(set(z+y))==len(z+y) and 1<=min(z+y)<=max(z+y)<=1670
        seen.add(i); h[i]=z+y; n+=len(y)
    if name=='train': assert seen==set(range(943)) and set().union(*h.values())==set(range(1,1671))
    assert len(seen)==num; print(name,len(seen),n,H(path))
assert H(c)==m['results_sha256']==e['csv_sha256'] and H(b/'baseline.json')==e['baseline_sha256']
s=J(b/'baseline.json'); d=J(b/'arms/Agent_17/Agent_17/campaign_summary.json')
assert (d['status'],d['calls']['calls'],d['completed'])==('READY',0,0)
rows=[r for r in csv.DictReader(c.read_text('utf8').splitlines()) if (r['benchmark'],r['method'])==('primary','ml100k')]
assert len(rows)==6 and s['settings']=={'bpr_mf.py':{'DIM':32,'INIT_STD':0.1}} and len(s['tensors'])==3
delta=[]
for st,num in [('search',940),('confirm',942)]:
    assert s[st]==e['metrics'][st] and [x['seed'] for x in s[st]]==[42,43,44]
    for x in s[st]:
        r,=[y for y in rows if y['stage']==st and int(y['seed'])==x['seed'] and y['epochs']=='12' and int(y['users'])==num]
        delta.extend(abs(x['metrics'][k]-float(r[k])) for k in ('Hit@10','NDCG@10','Recall@10'))
    print(st,statistics.mean(x['metrics']['NDCG@10'] for x in s[st]))
assert len(delta)==18 and all(v<1e-12 for v in delta)
print(len(delta),max(delta),digest(s['tensors']))
'@ | & $py -B -
if ($LASTEXITCODE) {throw 'public check'}
@'
from pathlib import Path
import hashlib,json
from mle_rec.embedding import DEFAULT,REVISION,FILES,BGE
m=json.loads(Path('docs/p14/candidate-r2.json').read_bytes())['optional_encoder']
assert REVISION==m['revision'] and FILES==m['required_files']
print(REVISION,BGE.dimension,BGE.fingerprint)
for n,sha in FILES.items():
    f=Path(DEFAULT).expanduser()/n
    print(n,f.is_file(),f.stat().st_size if f.is_file() else None)
    with f.open('rb') as raw: assert hashlib.file_digest(raw,'sha256').hexdigest()==sha
'@ | & $py -B -
if ($LASTEXITCODE) {throw 'encoder check'}
```

**编码器条件**：[本地 BGE](../../src/mle_rec/embedding.py#L19) 与 [R2 资源锚点](../p14/candidate-r2.json#L148) 一致。当前账号默认缓存内 BAAI/bge-small-zh-v1.5 修订 `7999e1d3359715c523056ef9478215996d62a620` 的 config.json、tokenizer.json、model.safetensors 分别 776、439125、95827648 字节，三项 SHA-256 全匹配；声明 512 维、指纹 `ea4201787c977c84fcc2cbc2b1bbc558ca8b99292f8453c766cca488eead254c`。仅核字节，未实例化、推理、访问凭据或探测其他账号。公开 Agent 基线不需要它；Dense/Hybrid/IntegrationBGE 在实际隔离身份下另核只读挂载、许可、分词与向量，缺失不得下载或降级。参见[待批单](live-plan.md)。

## P20 新候选实际重跑

独立根 `runs/r20a`，候选文件 PIN `32bcfaa8a93a5e749e93d49685cea601f7ba0a786acb7646c669cdb6fbb2bc4c`。仅在候选的 runs/pub1 内单独投放已核准三份公开文件，未打包进白名单。先用 p20_rc.py 的 --public-dir 检查三个文件，另查 task.yaml 原字节为上表摘要。在全新目录将 source_dir、train_entrypoint、evaluation_entrypoint 指向副本的 backbone、backbone/train.py、benchmark_p7/evaluate.py，training_config.train_file 指向新目录 train.tsv。其余内容不变，公开承诺仅取 P7 清单 primary.final.commitment。未挂接结果或标签。

在 [重建](rebuild.md) 的独立根按下列步骤再现。$public 是单独批准的公开目录，$run 每次换新根。示例在载入项目代码前先检查源清单和分区。

```powershell
Check-Rc
$run="runs/pub-$((New-Guid).ToString('N').Substring(0,6))"
& $py -B -I acceptance/p20_rc.py --manifest $manifest --pin $rcPin --public-dir $public
if ($LASTEXITCODE) {throw 'public drift'}
@'
import sys, json, yaml, hashlib
from pathlib import Path
src, out=map(Path,sys.argv[1:]); out=out.resolve(); out.mkdir(parents=True,exist_ok=False)
root=Path.cwd(); H=lambda b:hashlib.sha256(b).hexdigest()
raw=(src/'task.yaml').read_bytes(); assert H(raw)=='ee922144325347a06a3db23d29af6457a7c8a11b87cc0b907036adf9b550ad84'
t=yaml.safe_load(raw); approved=json.loads(Path('docs/p20/candidate.json').read_bytes())['external']['public_p7']['sha256']
for name in ('train.tsv','search.tsv','confirm.tsv'):
    b=(src/name).read_bytes(); assert H(b)==approved[name]; (out/name).write_bytes(b)
t.update(source_dir=str(root/'backbone'),train_entrypoint=str(root/'backbone/train.py'),evaluation_entrypoint=str(root/'benchmark_p7/evaluate.py'))
t['training_config']['train_file']=str(out/'train.tsv')
(out/'task.yaml').write_bytes(yaml.safe_dump(t).encode())
m=json.loads(Path('docs/p7/benchmark_manifest.json').read_bytes())
(out/'commitment.json').write_bytes(json.dumps(m['primary']['final']['commitment']).encode())
'@ | & $py -B - $public $run
if ($LASTEXITCODE) {throw 'rebind'}
& $py -B study_runner.py --root "$run/b" freeze "$run/task.yaml" --protocol p7-v15 --scripted --commitment "$run/commitment.json" --groups Agent --seeds 17 --rounds 1
if ($LASTEXITCODE) {throw 'freeze'}
& $py -B study_runner.py --root "$run/b" run Agent_17 --baseline-only
if ($LASTEXITCODE) {throw 'baseline'}
if ((Get-FileHash "$run/b/baseline.json").Hash -ne '1484bc98d7d00b0acab944ae9399e17f255a3097188d80949635a30792675f33') {throw 'reference drift'}
```

本次重绑 YAML SHA-256 为 98cb4c2de33e607a15c69f764930c90f31cca7625651b8a8354118d766fcb3ac（随绝对路径变动）。批次 code 规范摘要 59c9e37be853d743542112ed5ff37467698669d6580ecf3747ffda15d668fad1。分区复核、投放、冻结、原始 CPU 基线、加载原记录和独立复算均退出 0。READY、0 提案、0 模型调用、计量 58.4900 秒。check_baseline 和按原表逐项复算最大绝对差 0；从三份权重重新计算全部 6 个张量摘要，列表摘要 b021dc54625d59aed209d995f65073689ea1812a0d712027e10080c95a2a0ae5，设置和完整 baseline.json 字节与历史值完全一致。未继续搜索。
