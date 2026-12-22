# P14 中断与恢复复验

先按 [快速开始](protocol.md) 设置离线环境、生成并验证独立副本 `$rc`。本例只创建合成夹具、开发批次和开发报告。基线和首轮完成后，在第二轮的 `read` 观察和调用账本落盘后抛出一次 KeyboardInterrupt。补丁只包裹存储完成事件，离开作用域即解除。通过独立 CLI 恢复、封存及报告。

```powershell
Push-Location $rc
@'
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import subprocess, sys
from acceptance.p14_study import fixture
from mle_rec.storage import Store
from mle_rec.study_runner import checkpoint,history,run_cell,read
from mle_rec.schemas import dump,write
from mle_rec.skills import digest

base = Path("../i"+uuid4().hex[:8]).resolve()
print(base,flush=True)
fixture(base)
root = base/"batch"
public = base/"public"
cell = "Integration_17"
folder = root/"arms"/cell/cell

def cli(*args):
    return subprocess.check_output([sys.executable,"-B","study_runner.py","--root",str(root),
                                   *map(str,args)],text=True).strip()

print(cli("freeze",public/"task.json","--protocol","p7-v15","--scripted","--groups","Integration",
          "--seeds",17,"--rounds",2,"--commitment",public/"commitment.json","--corpus",public/"corpus.json"))
save = Store.save
def interrupt(db,state,row,event,**kw):
    save(db,state,row,event,**kw)
    if event=="action_observed" and row["iteration"]==2 and row["actions"][-1]["name"]=="read":
        raise KeyboardInterrupt

try:
    with patch.object(Store,"save",interrupt):
        run_cell(root,cell)
except KeyboardInterrupt:
    before=history(folder)
    state=checkpoint(folder)
    assert state["active"]==2 and len(before)==3 and len(before[2]["actions"])==3
else:
    raise AssertionError("missing interrupt")
print(cli("run",cell,"--resume"))
after=history(folder)
done=checkpoint(folder)
assert done["status"]=="COMPLETED" and done["iterations"]==2
assert len(after)==3 and before[:2]==after[:2] and before[2]["actions"]==after[2]["actions"][:3]
assert before[2]["llm_calls"]==after[2]["llm_calls"][:3]
assert all([s["name"] for s in row["actions"]]==["memory","search","read","submit"]
           and row["submission"] and row["trials"] for row in after[1:])
assert state["calls"]==8 and done["calls"]==10
seal=cli("seal")
cli("report","--output",base/"report")
out=dict(status=done["status"],seal=seal,interrupted_iteration=2,observations=digest(before[2]["actions"]),
         calls_before=state["calls"],calls_after=done["calls"],submissions=2,interventions=done["interventions"])
write(base/"recovery.json",dump(out))
print(out)
'@ | & $py -B -
$result=$LASTEXITCODE
Pop-Location
if ($result) { throw 'recovery failed' }
```

通过条件为首轮与基线逐字段不变，第二轮原有三条动作和三份调用记录逐字段不变。恢复只增加一次提交与一次反思，调用数从 8 增到 10。两轮各一次提交并有训练评价，批次能封存并生成开发报告。结果写在新根的 `recovery.json`。
