import {html,metricLabel,percent,short} from "./common.js";

const COLORS=["#0a8074","#4865b3","#c27020","#9a4e9b"];
/** @param {Detail} detail */
export function history(detail) {
  return detail.metrics?.history.length ? detail.metrics.history : detail.logs.stdout.samples;
}

/** @param {Detail} detail */
export function latest(detail) {
  return detail.metrics?.values ?? detail.logs.stdout.samples.at(-1) ?? {};
}

/** @param {MetricValues[]} rows @param {string} field */
function points(rows,field) {
  return rows.flatMap((row,i)=>{
    const x=row.step ?? row.epoch ?? row.iteration ?? (i+1);
    const y=row[field];
    if (typeof y!=="number" || typeof x!=="number" || !Number.isFinite(y) || !Number.isFinite(x)) return [];
    return [{x,y}];
  });
}

/** @param {number} n */
const scale=n=>Math.abs(n)>=1e5 ? n.toExponential(1) : String(Number(n.toPrecision(3)));

/** @param {Series[]} entries @param {string} field @param {string} title */
function chart(entries,field,title) {
  const lines=entries.map(entry=>({...entry,points:points(entry.values,field)})).filter(s=>s.points.length);
  const all=lines.flatMap(s=>s.points);
  if (!all.length) return null;
  const xs=all.map(p=>p.x);
  const ys=all.map(p=>p.y);
  const xmin=Math.min(...xs);
  const xmax=Math.max(...xs);
  const ymin=Math.min(...ys);
  const ymax=Math.max(...ys);
  const padding=(ymax-ymin || Math.max(0.1,Math.abs(ymax)))*0.1;
  const low=ymin-padding;
  const high=ymax+padding;
  /** @param {number} x */
  const X=x=>xmin===xmax ? 238 : 57 + (x-xmin)/(xmax-xmin)*378;
  /** @param {number} y */
  const Y=y=>170-(y-low)/(high-low)*147;
  const sorted=Array.from(new Set(xs)).sort((a,b)=>a-b);
  const ticks=sorted.filter((_,i)=>sorted.length<=5 ||
    [0,1,2,3,4].some(n=>Math.round(n*(sorted.length-1)/4)===i));
  const fractional=["accuracy","train_accuracy","uar","precision","recall"].includes(field) &&
    ymin>=0 && ymax<=1;
  return html`<article class="panel chart">
    <div class="spread"><h3>${title}</h3><span class="micro">${field}</span></div>
    <svg class="curve" viewBox="0 0 456 206" role="img" aria-label="${title}，按步骤显示，共 ${all.length} 个实测点">
      ${[0,1,2,3,4].map(i=>{
        const tick=low+(high-low)*i/4;
        return html`<g><path class="gridline" d="M56 ${Y(tick)} H436"></path>
          <text x="48" y="${Y(tick)+4}" text-anchor="end">${fractional?(tick*100).toFixed(1)+"%":scale(tick)}</text></g>`;
      })}
      ${ticks.map(tick=>html`<text x="${X(tick)}" y="192" text-anchor="middle">${scale(tick)}</text>`)}
      ${lines.map(s=>html`<g><polyline stroke="${s.color}" stroke-width="2.3" fill="none"
        stroke-linecap="round" stroke-linejoin="round"
        points="${s.points.map(p=>X(p.x).toFixed(2)+","+Y(p.y).toFixed(2)).join(" ")}"></polyline>
        ${s.points.map((p,i)=>i===s.points.length-1 || s.points.length<=100 || i%10===0?
          html`<circle cx="${X(p.x)}" cy="${Y(p.y)}" r="${i===s.points.length-1?3.7:2.1}"
           fill="${s.color}"><title>${s.name} · ${p.x} / ${metricLabel(p.y)}</title></circle>`:"")}
      </g>`)}
    </svg>
    <div class="legends">${lines.map(s=>html`<span><svg width="12" height="12" aria-hidden="true">
      <circle fill="${s.color}" cx="6" cy="6" r="4"></circle></svg>${s.name}
      <b>${fractional?percent(s.points.at(-1)?.y):metricLabel(s.points.at(-1)?.y)}</b></span>`)}
    </div>
  </article>`;
}

/** @param {Detail[]} details */
export function charts(details) {
  const series=details.map((d,i)=>({
    name:details.length===1?"最近采样":short(d.run,8),
    values:history(d),color:COLORS[i%COLORS.length]
  }));
  const fields=[
    ["loss","损失"],["accuracy","准确率"],["uar","平均类别召回率"],
    ["validation_loss","验证损失"],["train_accuracy","训练准确率"],["lr","学习率"],
    ["val_loss","验证损失"],["val_accuracy","验证准确率"],["f1","F1"],
    ["mae","绝对误差"],["rmse","均方根误差"],["perplexity","困惑度"]
  ];
  const figures=fields.map(([key,title])=>chart(series,key,title)).filter(Boolean);
  if (!figures.length) return html``;
  return html`<header class="section-heading"><div><h2>训练曲线</h2>
    <span class="micro">横轴为 step / epoch，缺失时按采样序号</span></div></header>
    <div class="chart-grid">${figures}</div>`;
}
