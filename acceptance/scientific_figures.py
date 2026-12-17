"""Portable panels based entirely on the generated campaign CSV files."""
from argparse import ArgumentParser
import csv
from html import escape
from pathlib import Path

TITLES=("历史最优与 GPU 小时","终测 NDCG@10","有效提案比例","精确重复提案比例",
        "失败次数","每 GPU 小时增益","每美元增益","技能生成与注入","跨数据集迁移","跨模型迁移")


def build(out):
    charts=[]
    for i,title in enumerate(TITLES,1):
        path,=out.glob(f"{i:02}_*.csv")
        with path.open(encoding="utf-8") as f:
            rows=list(csv.reader(f))[1:]
        content=""
        if not rows:
            content="<p>EMPTY · 未开展或无可用观测</p>"
        elif i==8:
            content="<p>按组、搜索种子、轮次、技能、版本和事件列出。</p><div class='scroll'>"
            for row in rows:
                content+="<div>"+escape(" · ".join(row))+"</div>"
            content+="</div>"
        else:
            values=[float(row[-1]) for row in rows]
            lo,hi=min([0.]+values),max([0.]+values)
            span=hi-lo or 1
            zero=100*(-lo)/span
            for row,v in zip(rows,values):
                name=escape(" / ".join(row[:-1]))
                end=100*(v-lo)/span
                content+=f'<div class="row"><span>{name}</span><div class="track"><b style="left:{min(end,zero)}%;width:{abs(end-zero)}%"></b></div><code>{v:.6g}</code></div>'
        charts.append(f'<section><h2>{i:02}　{escape(title)}</h2>{content}<a href="{escape(path.name)}">CSV</a></section>')
    page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>P6.5 | 对照数据</title><style>
body{font:15px/1.6 system-ui;background:#f5f6f3;color:#163134;max-width:1080px;margin:28px auto;padding:0 18px}
h1{font-size:25px}h2{font-size:17px;margin:0 0 14px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(440px,100%),1fr));gap:14px}
section{background:white;border:1px solid #d9e3dd;border-radius:10px;padding:18px}
a{font-size:13px;color:#087970}.row{display:grid;grid-template-columns:1.6fr 1fr 78px;gap:8px;align-items:center;margin:5px auto}
span{font-size:13px;overflow-wrap:anywhere}.track{position:relative;background:#eef3f0;height:12px}
b{position:absolute;background:#19786a;height:100%}code{text-align:right}.scroll{max-height:220px;overflow:auto;font-size:12px}
</style><h1>P6.5 · 工程对照数据</h1><p>"""+escape(out.name)+""" · 每行对应方法与搜索种子。不同批次不可合并。空白面板没有填入模拟值。</p><main>"""
    (out/"figures.html").write_text(page+"".join(charts)+"</main></html>",encoding="utf-8")


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("results",type=Path)
    build(parser.parse_args().results)
