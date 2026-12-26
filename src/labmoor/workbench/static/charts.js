import {html,metricLabel,percent,short} from "./common.js";

const COLORS=["#0a8074","#4865b3","#c27020","#9a4e9b"];
const RATES=new Set(["accuracy","acc","train_accuracy","validation_accuracy","val_accuracy",
  "eval_accuracy","test_accuracy","uar","f1","precision","recall","top1","top5","auc"]);
/** @param {Detail} detail */
export function history(detail) {
  return detail.metrics?.history.length ? detail.metrics.history : detail.logs.stdout.samples;
}

/** @param {Detail} detail */
export function latest(detail) {
  return detail.metrics?.values ?? detail.logs.stdout.samples.at(-1) ?? {};
}

/** @param {number} n */
const scale=n=>Math.abs(n)>=1e5 ? n.toExponential(1) : String(Number(n.toPrecision(4)));

/** @param {MetricValues[]} rows @param {string} field */
function data(rows,field) {
  return rows.flatMap((row,i)=>{
    const y=row[field];
    if (row.stage==="complete" || typeof y!=="number" || !Number.isFinite(y)) return [];
    return [{index:i,row,y}];
  });
}

/** @param {{x:number;y:number}[]} points */
function segments(points) {
  /** @type {{x:number;y:number}[][]} */
  const groups=[];
  for (const p of points) {
    const current=groups.at(-1);
    if (!current || current[current.length-1].x>=p.x) groups.push([p]);
    else current.push(p);
  }
  return groups;
}

/** @param {Series[]} entries @param {string} field @param {string} title */
export function chart(entries,field,title) {
  const sets=entries.map(entry=>({...entry,points:data(entry.values,field)})).filter(s=>s.points.length);
  if (!sets.length) return null;
  const horizontal=["step","epoch","iteration","batch"].find(key=>
    sets.every(s=>s.points.every(p=>typeof p.row[key]==="number")));
  const lines=sets.map(s=>({...s,points:s.points.map(p=>({
    x:horizontal?Number(p.row[horizontal]):p.index+1,y:p.y,index:p.index
  }))}));
  const all=lines.flatMap(s=>s.points);
  const xs=all.map(p=>p.x);
  const ys=all.map(p=>p.y);
  const xmin=Math.min(...xs);
  const xmax=Math.max(...xs);
  const ymin=Math.min(...ys);
  const ymax=Math.max(...ys);
  const fractional=RATES.has(field) && ymin>=0 && ymax<=1;
  const padding=(ymax-ymin || Math.max(0.1,Math.abs(ymax)))*0.1;
  const low=fractional ? Math.max(0,ymin-padding) : ymin-padding;
  const high=fractional ? Math.min(1,ymax+padding) : ymax+padding;
  const single=entries.length===1;
  const best=single && horizontal==="step" ? entries[0].best : undefined;
  const axis=horizontal || "采样序号";
  /** @param {number} x */
  const X=x=>xmin===xmax ? 246 : 61 + (x-xmin)/(xmax-xmin)*369;
  /** @param {number} y */
  const Y=y=>170-(y-low)/(high-low)*147;
  const sorted=Array.from(new Set(xs)).sort((a,b)=>a-b);
  const ticks=sorted.filter((_,i)=>sorted.length<=5 ||
    [0,1,2,3,4].some(n=>Math.round(n*(sorted.length-1)/4)===i));
  return html`<article class="panel chart">
    <div class="spread"><h3>${title}</h3><span class="micro">${field} · ${axis}</span></div>
    <svg class="curve" viewBox="0 0 456 206" role="${single?"group":"img"}"
      aria-label="${title}，横轴 ${axis}，共 ${all.length} 个实测点">
      ${[0,1,2,3,4].map(i=>{
        const tick=low+(high-low)*i/4;
        return html`<g><path class="gridline" d="M60 ${Y(tick)} H431"></path>
          <text x="52" y="${Y(tick)+4}" text-anchor="end">${fractional?(tick*100).toFixed(1)+"%":scale(tick)}</text></g>`;
      })}
      ${ticks.map(tick=>html`<text x="${X(tick)}" y="192" text-anchor="middle">${scale(tick)}</text>`)}
      ${lines.map(s=>html`<g>
        ${segments(s.points).map(group=>html`<polyline stroke="${s.color}" stroke-width="2.3" fill="none"
          stroke-linecap="round" stroke-linejoin="round"
          points="${group.map(p=>X(p.x).toFixed(2)+","+Y(p.y).toFixed(2)).join(" ")}"></polyline>`)}
        ${s.points.map((p,i)=>{
          const last=i===s.points.length-1;
          const selected=p.x===best;
          if (!last && !selected && s.points.length>100 && i%10!==0) return html``;
          const caption=s.name+" · "+axis+" "+p.x+" · "+field+" "+p.y+(selected?" · 报告最佳轮次":"");
          return html`<circle cx="${X(p.x)}" cy="${Y(p.y)}" r="${selected?4.8:last?3.7:2.3}"
            class="${selected?"best-step":""}" fill="${selected?"#bf6819":s.color}"
            ${single && html`data-sample="${p.index}" role="button" tabindex="${last || selected?0:-1}"
              aria-label="查看采样 ${caption}"`}><title>${caption}</title></circle>`;
        })}
      </g>`)}
    </svg>
    <div class="legends">${lines.map(s=>html`<span><svg width="12" height="12" aria-hidden="true">
      <circle fill="${s.color}" cx="6" cy="6" r="4"></circle></svg>${s.name}
      <b>${fractional?percent(s.points.at(-1)?.y):metricLabel(s.points.at(-1)?.y)}</b></span>`)}
      ${typeof best==="number" && xs.includes(best) && html`<span class="best-legend">最佳 step ${best}</span>`}
    </div>
  </article>`;
}

/** @param {Detail[]} details */
export function charts(details) {
  const single=details.length===1;
  const series=details.map((d,i)=>({
    name:single?(d.metrics?.history.length?d.metrics.source:"stdout"):short(d.run,8),
    values:history(d),color:COLORS[i%COLORS.length],
    best:d.metrics?.history.length?d.metrics.values.best_step:undefined
  }));
  const fields=[
    ["loss","损失"],["accuracy","准确率"],["uar","平均类别召回率"],
    ["validation_loss","验证损失"],["train_accuracy","训练准确率"],["lr","学习率"],
    ["val_loss","验证损失"],["val_accuracy","验证准确率"],["f1","F1"],
    ["validation_accuracy","验证准确率"],["train_loss","训练损失"],["acc","准确率"],
    ["eval_loss","评估损失"],["eval_accuracy","评估准确率"],["learning_rate","学习率"],
    ["precision","精确率"],["recall","召回率"],["auc","AUC"],
    ["mae","平均绝对误差"],["mse","均方误差"],["rmse","均方根误差"],["perplexity","困惑度"],
    ["wer","词错误率"],["cer","字符错误率"],["throughput","吞吐量"],
    ["samples_per_second","样本 / 秒"]
  ];
  const figures=fields.map(([key,title])=>chart(series,key,title)).filter(Boolean);
  if (!figures.length) return html``;
  return html`<header class="section-heading"><div><h2>训练曲线</h2>
    <span class="micro">${single?"选择采样点可核对数值":"横轴优先采用共同索引，缺少时按采样序号"}
      · 重复或回退的索引不连线</span></div></header>
    <div class="chart-grid">${figures}</div>`;
}
