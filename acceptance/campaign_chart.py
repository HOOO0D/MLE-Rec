"""Build an offline view from audited campaign JSON and best-so-far CSV exports."""
import argparse
import csv
import json
from pathlib import Path

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MLE-Rec · P6.4 验证曲线</title>
<style>
body{max-width:1040px;margin:36px auto;padding:0 16px;background:#faf9f6;color:#152d3b;
font:16px/1.6 system-ui,sans-serif}h1{font-size:28px}h2{font-size:18px}p{color:#445965}
select{font:inherit;color:inherit;padding:5px;background:white;border:1px solid #97abb3}
section{background:white;border:1px solid #dde3e6;border-radius:12px;padding:10px 20px;margin:10px 0}
svg{display:block;width:100%;height:auto}text{font:14px system-ui;fill:#36505d}
table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
td,th{text-align:right;padding:7px;border-bottom:1px solid #dbe2e6}td:nth-child(2){text-align:left}
label{display:inline-block;margin:0 16px 10px 0}.wide{overflow:auto}
</style>
<h1>MLE-Rec · SASRec 自主科研记录</h1>
<p>Amazon 验证集 · 3 个 epoch · CPU · 未使用 Test</p>
<label>阶段 <select id="stage"></select></label>
<label>主图 <select id="metric">
<option value="0">首种子 NDCG@10</option><option value="1">确认种子 NDCG@10</option>
<option value="2">历史最优与累计设备秒数</option><option value="3">累计 API Token</option>
<option value="4">累计精确重复比例</option></select></label>
<section><div id="headline"></div><div id="plot"></div><p id="note"></p></section>
<section class="wide"><h2>轮次与证据</h2><table><thead><tr><th>轮</th><th>组件</th><th>种子 42</th>
<th>种子 43</th><th>判定</th><th>失败 Gate</th><th>API</th><th>新候选 Skill</th></tr></thead>
<tbody id="rows"></tbody></table></section>
<p>缺失值用 — 表示。第 0 轮为基线。设备秒数是单设备作业占用时间，本次未使用 GPU。未配置价格，金额未知。</p>
<script>
const studies=__DATA__;
const el=id=>document.getElementById(id);
studies.forEach((s,i)=>el("stage").add(new Option(s.archive+" · "+s.stage,i)));
el("stage").selectedIndex=studies.length-1;
function draw(){
 const s=studies[+el("stage").value],m=+el("metric").value;
 const data=s.records, c=s.curve;
 const score=(r,k)=>r.trials[k]?.metrics["NDCG@10"]??null;
 const fmt=x=>x==null?"—":x.toFixed(6);
 el("headline").textContent=s.iterations+" 轮 · "+s.measured+" 轮实际评价 · "+s.usage.calls+" 次请求 · Champion 第 "+s.champion+" 轮";
 const p=data.map((r,i)=>[m===2?+c[i].reserved_device_seconds:i,m<2?score(r,m):m===2?+c[i].best_so_far:
 m===3?(c[i].cumulative_tokens===""?null:+c[i].cumulative_tokens):
 i?+c[i].repeated_proposal_rate:null]).filter(a=>a[1]!=null);
 const ys=p.map(a=>a[1]), lo=Math.min(...ys, ...(m>2?[0]:[])),hi=Math.max(...ys);
 const gap=Math.max((hi-lo)*0.15,m>2?0.01:0.0003),y0=lo-gap,y1=hi+gap;
 const X=x=>105+x*790/Math.max(1,...p.map(a=>a[0])), Y=y=>260-(y-y0)*230/(y1-y0);
 let svg='<svg viewBox="0 0 960 310" role="img" aria-label="实测趋势">';
 if(p.length){
 for(let j=0;j<5;j++){
 const v=y0+j*(y1-y0)/4;
 svg+='<path d="M105 '+Y(v)+'H905" stroke="#dde6e9"/><text x="96" text-anchor="end" y="'+(Y(v)+5)+'">'+v.toFixed(m<3?5:m===3?0:2)+'</text>';
 }
 if(m<2)svg+='<path d="M105 '+Y(ys[0])+'H905" stroke="#b25d23" stroke-dasharray="6 5"/>';
 if(m>=2)svg+='<polyline stroke="#10675e" stroke-width="2" fill="none" points="'+p.map(([x,y])=>X(x)+","+Y(y)).join(" ")+'"/>';
 for(const [x,y] of p){
 svg+='<circle cx="'+X(x)+'" cy="'+Y(y)+'" r="5" fill="#10675e"><title>'+x+' · '+y+'</title></circle>';
 svg+='<text text-anchor="middle" x="'+X(x)+'" y="286">'+(m===2?x.toFixed(1):x)+'</text>';
 }
 }
 el("plot").innerHTML=p.length?svg+"</svg>":"暂无实测数据";
 el("note").textContent=m<2?"横轴为轮次，虚线为同种子基线。未进入该种子评价的轮次无数据点。":m===2?"横轴为累计设备秒数。仅通过确认的候选才能改变历史最优。":"横轴为轮次。";
 el("rows").replaceChildren();
 for(const r of data){
 const row=el("rows").insertRow();
 for(const value of [r.iteration,r.component||"—",fmt(score(r,0)),fmt(score(r,1)),r.promotion_status,
 Object.keys(r.gates).filter(k=>r.gates[k]==="FAIL").join(",")||"—",r.usage.calls,r.skill_event?.versions.length||0])
 row.insertCell().textContent=value;
 }
}
el("stage").onchange=el("metric").onchange=draw;draw();
</script></html>"""


def generate(path):
    studies = json.loads(path.read_text(encoding="utf-8"))["studies"]
    for study in studies:
        key=study["archive"]+"-"+study["stage"].lower()
        with (path.parent/(key+".csv")).open(encoding="utf-8") as stream:
            study["curve"]=list(csv.DictReader(stream))
        if len(study["curve"])!=len(study["records"]):
            raise ValueError("curve does not match archive")
    data=json.dumps(studies,allow_nan=False).replace("<","\\u003c")
    with (path.parent/"curves.html").open("x",encoding="utf-8") as f:
        f.write(PAGE.replace("__DATA__",data))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence",type=Path)
    generate(parser.parse_args().evidence)
