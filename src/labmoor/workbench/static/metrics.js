import {
  button, byId, empty, explain, hash, html, link, metricLabel, mount, note, option, pairRow, percent
} from "./common.js";
import {history,latest} from "./charts.js";

/** @type {Record<string,string>} */
const stages={train:"训练",test:"测试",valid:"验证",validation:"验证",eval:"评估",features:"特征提取",
  complete:"完成",start:"启动",bound:"绑定"};
const units={item:"样本进度",epoch:"轮次",step:"步骤",step_epochs:"step / epochs",batch:"批次"};
const ratios=new Set(["accuracy","acc","train_accuracy","val_accuracy","validation_accuracy",
  "eval_accuracy","test_accuracy","uar","f1","precision","recall","top1","top5","auc"]);

/** @param {string} key @param {number|string|undefined} value */
export function formatted(key,value) {
  if (typeof value==="string") return value;
  return ratios.has(key)?percent(value):metricLabel(value);
}

/** @param {Detail} d */
export function source(d) {
  const report=d.metrics;
  if (!report) return d.logs.stdout.samples.length?"stdout · 最近采样":"尚无采样";
  return report.source+(report.origin==="summary"?" · 报告汇总":" · 最后一条记录");
}

/** @param {Detail} d */
export function chooseSource(d) {
  const valid=d.metric_sources.filter(x=>!x.error);
  if (valid.length<2) return html``;
  return html`<label class="metric-select">查看指标来源
    <select name="metric" data-run="${d.run}">
      ${valid.map(x=>option(x.source,x.source+(x.rows?" · "+x.rows+" 条历史":""),d.metrics?.source || ""))}
    </select></label>`;
}

/** @type {Record<string,string>} */
const validationLabels={
  loss_before:"更新前损失",loss_after:"更新后损失",
  updated_tensors:"已更新张量",reload_max_error:"重载最大误差"
};

/** @param {Detail} d */
export function overviewMetrics(d) {
  const latestPoint=latest(d);
  const report=d.metrics;
  const keys=Object.keys(latestPoint);
  const priority=["loss_before","loss_after","updated_tensors","reload_max_error",
    "step","epoch","iteration","loss","accuracy","acc","uar","f1","validation_loss",
    "val_loss","test_loss","train_loss","validation_accuracy","val_accuracy","test_accuracy","precision",
    "recall","mae","mse","rmse","perplexity","completed","total","elapsed_seconds","samples"];
  const main=priority.filter(k=>typeof latestPoint[k]==="number").slice(0,4);
  const rest=Object.entries(latestPoint).filter(([k])=>!main.includes(k));
  const split=stages[latestPoint.split] || "";
  return html`<section class="panel pad measure">
    <div class="spread"><h3>${split}指标</h3><span class="micro">${source(d)}</span></div>
    ${chooseSource(d)}
    ${keys.length?html`
      ${main.length>0 && html`<div class="metric-grid">${main.map(k=>html`<div>
        <span title="${k}">${validationLabels[k] || k}</span><b title="${latestPoint[k]}">${formatted(k,latestPoint[k])}</b></div>`)}</div>`}
      ${rest.length>0 && html`<details><summary>其他字段 · ${rest.length}</summary>
        <dl class="facts">${rest.map(([k,v])=>pairRow(k,formatted(k,v)))}</dl></details>`}
      ${report?.limited && note("曲线仅使用最近 1,024 条历史采样。")}
    `:report?.matrix?note("当前报告提供分类计数，可在下方查看复算结果。"):
      empty("尚未取得指标","同步训练日志或已封存的 JSON、CSV 结果。","chart")}
    ${report && html`<div class="report-origin"><span>已核验 · ${report.format.toUpperCase()}</span>
      <span>SHA-256 ${hash(report.sha256,10)}</span></div>`}
    ${d.metric_sources.filter(m=>m.error).map(m=>note(m.source+" · "+explain(m.error || ""),"warn"))}
    ${report?.warnings.map(w=>note(explain(w),"warn"))}
    <div class="actions end">${link("detail/"+d.run+"/outputs","查看结果","box")}
      ${link("detail/"+d.run+"/logs","查看日志","log")}</div>
  </section>`;
}

/** @param {Detail} d */
export function progress(d) {
  if (!d.stages.length) return html``;
  return html`<section class="panel pad stage-progress">
    <div class="spread"><h3>最近报告的进度</h3><span class="micro">${d.stages[0].source}</span></div>
    <div class="stage-grid">${d.stages.map(s=>{
      const split=s.part?stages[s.part]:"";
      const stage=s.stage?stages[s.stage]:"";
      const unit=units[s.unit];
      const title=[split,stage,stage && s.unit==="item"?"":unit].filter(Boolean).join(" · ");
      return html`<label><span>${title}</span>
        <progress class="capacity" max="${s.total}" value="${s.completed}"></progress>
        <span class="micro">${s.completed.toLocaleString()} / ${s.total.toLocaleString()}</span></label>`;
    })}</div>
  </section>`;
}

/** @param {Detail} d */
export function matrix(d) {
  const m=d.metrics?.matrix;
  if (!m) return html``;
  const split=stages[d.metrics?.values.split || ""] || "";
  return html`<section class="section matrix">
    <header class="section-heading"><div><h2>${split}混淆矩阵</h2>
      <span class="micro">行表示真实类别，列表示预测类别 · 按索引展示</span></div>
      <label class="check"><input type="checkbox" id="normalize">按行显示占比</label>
    </header>
    <div class="panel">
      <div class="matrix-totals">
        <b>正确 ${m.hits.toLocaleString()} / ${m.total.toLocaleString()}</b>
        <span>复算准确率 <b>${percent(m.accuracy)}</b></span>
        <span>复算 UAR <b>${percent(m.uar)}</b></span>
        <span class="micro">${d.metrics?.source}</span>
      </div>
      <div class="table-wrap" tabindex="0" role="region" aria-label="分类计数表">
        <table><thead><tr><th scope="col">真实 / 预测</th>
          ${m.counts.map((_,i)=>html`<th scope="col">${i}</th>`)}
          <th scope="col">样本数</th><th scope="col">召回率</th>
        </tr></thead>
        <tbody>${m.counts.map((row,i)=>{
          const info=m.classes[i];
          return html`<tr><th scope="row">${i}</th>
            ${row.map((n,j)=>{
              const ratio=info.support?n/info.support:null;
              const weight=ratio==null || ratio===0 ? 0 : Math.ceil(5*ratio);
              return html`<td class="heat ${i===j?"correct":"error"} shade-${weight}"
                title="真实 ${i} · 预测 ${j} · ${n} / ${info.support}">
                <span class="raw">${n.toLocaleString()}</span><span class="ratio">${percent(ratio)}</span></td>`;
            })}
            <td>${info.support.toLocaleString()}</td><td>${percent(info.recall)}</td></tr>`;
        })}</tbody>
        <tfoot>
          <tr><th scope="row">预测数</th>${m.classes.map(c=>html`<td>${c.predicted.toLocaleString()}</td>`)}
            <td>${m.total.toLocaleString()}</td><td></td></tr>
          <tr><th scope="row">精确率</th>${m.classes.map(c=>html`<td>${percent(c.precision)}</td>`)}<td colspan="2"></td></tr>
          <tr><th scope="row">F1</th>${m.classes.map(c=>html`<td>${percent(c.f1)}</td>`)}<td colspan="2"></td></tr>
        </tfoot></table>
      </div>
    </div>
    <p class="micro">颜色深浅表示每行的占比。分母为零的值留空。${m.uar===null?"存在没有真实样本的类别，无法复算全部类别的 UAR。":""}</p>
  </section>`;
}

const WINDOW=25;
/** @param {Detail} d @param {number} [index] */
export function rows(d,index=0) {
  const data=history(d);
  const count=Math.ceil(data.length/WINDOW);
  const last=Math.max(0,count-1);
  const page=Number.isInteger(index)&&index>=0&&index<=last?index:0;
  const end=data.length-WINDOW*page;
  const start=Math.max(0,end-WINDOW);
  const current=data.slice(start,end);
  const names=Array.from(new Set(data.flatMap(row=>Object.keys(row))));
  const best=d.metrics?.history.length?d.metrics.values.best_step:null;
  return html`<div class="panel-heading"><span class="micro">第 ${start+1}–${end} 条 · 共 ${data.length} 条</span>
    <div class="actions">
      ${button("sample-page","上一页","back","small",String(page+1),page===last)}
      ${button("sample-page","下一页","arrow","small",String(page-1),page===0)}
    </div></div>
    <div class="table-wrap" tabindex="0" role="region" aria-label="历史采样表">
      <table><thead><tr><th>序号</th>${names.map(key=>html`<th scope="col">${key}</th>`)}</tr></thead>
      <tbody>${current.map((row,i)=>{
        const highlighted=typeof best==="number" && row.step===best;
        return html`<tr class="${highlighted?"selected-step":""}" data-ordinal="${start+i}" tabindex="-1">
          <th scope="row">${start+i+1} ${highlighted && html`<span>最佳</span>`}</th>
          ${names.map(k=>html`<td><code>${String(row[k] ?? "—")}</code></td>`)}</tr>`;
      })}</tbody></table>
    </div>`;
}

/** @param {Detail} d @param {number} index */
export function inspectSample(d,index) {
  const size=history(d).length;
  if (!Number.isInteger(index) || index<0 || index>=size) return;
  const holder=byId("sample-rows");
  const panel=holder.closest("details");
  if (!panel) return;
  panel.open=true;
  mount(holder,rows(d,Math.floor((size-1-index)/WINDOW)));
  const row=holder.querySelector('[data-ordinal="'+index+'"]');
  if (row instanceof HTMLTableRowElement) {
    row.classList.add("inspected");
    row.focus({preventScroll:true});
    row.scrollIntoView({block:"center"});
  }
}

/** @param {Detail} d */
export function samples(d) {
  if (!history(d).length) return html``;
  return html`<details class="panel sample-table">
    <summary>核对原始数值 <span class="micro">${d.metrics?.history.length?d.metrics.source:"stdout"}
      · ${history(d).length} 条采样</span></summary>
    <div id="sample-rows">${rows(d)}</div>
    <p class="micro">按记录顺序列出已识别的数值。带百分号的文本在解析时已换算为比例。标有“最佳”的轮次来自报告的 best_step。</p>
  </details>`;
}
