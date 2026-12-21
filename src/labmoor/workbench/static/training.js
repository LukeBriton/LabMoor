import {button,bytes,elapsed,html,link,metricLabel,mount,note,option,time} from "./common.js";

/** @type {Record<string,string>} */
const labels={train:"训练",validation:"验证",valid:"验证",val:"验证",test:"测试",dev:"开发集",
  eval:"评估",features:"特征提取",complete:"完成",start:"准备",bound:"已绑定",predict:"推理",
  preprocess:"预处理",epoch:"轮次",step:"步",iteration:"迭代",batch:"批次",completed:"已处理",
  round:"轮",samples:"样本",elapsed_seconds:"脚本用时（秒）",index:"采样序号",auto:"自动"};
const colors=["#0a8074","#4966b6","#be6416","#8a50ab","#577083","#ac4b69","#47792d"];
const priority=["loss","accuracy","acc","uar","wf1","f1","macro_f1","weighted_f1","lr","learning_rate","batch_loss"];
const ratios=new Set(["accuracy","acc","uar","wf1","f1","macro_f1","weighted_f1","micro_f1",
  "recall","precision","auc","top1","top5"]);
const preferences={run:"",stream:"",axis:"auto",smooth:"0",metric:"",minutes:"3"};

/** @param {string} name */
function base(name) { return name.split(".").at(-1) || name; }

/** @param {string} name */
function order(name) {
  const rank=priority.indexOf(base(name));
  return rank<0?priority.length:rank;
}

/** @param {string} name */
function label(name) {
  const [part,k]=name.split(".");
  return k?(labels[part] || part)+" · "+k:name;
}

/** @param {string} key @param {number} value */
function format(key,value) {
  return ratios.has(base(key)) && value>=0 && value<=1?(100*value).toFixed(2)+"%":metricLabel(value);
}

/** @param {TrainingIndex|null} p */
function counter(p) {
  if (!p) return "";
  return (labels[p.unit] || p.unit)+" "+p.value.toLocaleString()+(p.total?" / "+p.total.toLocaleString():"");
}

/** @param {Detail} d */
export function experimentLabel(d) {
  const c=d.context;
  return html`<div class="experiment-label">
    <strong>${c.description || c.entry}</strong>
    ${c.description && html`<code>${c.entry}</code>`}
    ${c.dataset_label && html`<span>数据集标签 · ${c.dataset_label}</span>`}
    ${c.datasets.length>0 && html`<span>登记数据 · ${c.datasets.join("、")}</span>`}
  </div>`;
}

/** @param {Detail} d */
function source(d) {
  if (preferences.run!==d.run) {
    Object.assign(preferences,{run:d.run,stream:"",metric:"",minutes:"3"});
  }
  const traces=d.training;
  return traces.find(t=>t.source===preferences.stream) ||
    (!d.held && traces.find(t=>t.kind==="report" && Object.keys(t.scalars).length)) ||
    traces.find(t=>Object.keys(t.scalars).length) ||
    traces.find(t=>t.progress) || traces.find(t=>t.count) || traces[0];
}

export function followMinutes() {
  return document.getElementById("follow-minutes")?Number(preferences.minutes):3;
}

/** @param {Detail} d */
function follow(d) {
  if (!d.held) return html``;
  if (!d.can_follow) return html`<span class="micro">核实正在运行后可跟踪</span>`;
  return html`<div class="inline follow-launch">
    <label>跟踪时长<select id="follow-minutes">
      ${[["3","3 分钟"],["15","15 分钟"],["60","1 小时"],["240","4 小时"]].map(
        ([value,text])=>option(value,text,preferences.minutes))}</select></label>
    ${button("follow","开始跟踪","pulse","small primary",d.run)}
  </div>`;
}

/** @param {TrainingStream} t */
function recent(t) {
  const fields=Object.entries(t.scalars).sort(([a],[b])=>order(a)-order(b));
  if (!fields.length) return html``;
  const cells=fields.map(([k,s])=>html`<div>
    <span>${label(k)}</span><strong title="${String(s.value)}">${format(k,s.value)}</strong>
    <small>${counter(s.at) || "没有步号"}</small></div>`);
  return html`<div class="recent-scalars">${cells.slice(0,6)}</div>
    ${cells.length>6 && html`<details class="trace-how"><summary>另有 ${cells.length-6} 项指标</summary>
      <div class="recent-scalars">${cells.slice(6)}</div></details>`}`;
}

/** @param {Detail} d @param {TrainingStream} t */
function state(d,t) {
  const last=t.latest;
  const c=t.progress;
  const origin=t.kind==="report"?"已核验结果":t.verified?"已核验日志":t.offset?"未封存的日志片段":"尚未读取日志";
  const phase=[last.stage && labels[last.stage],last.split && labels[last.split]].filter(Boolean);
  const markers=[...new Set(phase)];
  if (last.epoch!=null && c?.unit!=="epoch") markers.push("轮次 "+last.epoch+(last.epochs?" / "+last.epochs:""));
  if (last.step!=null && c?.unit!=="step") markers.push("步 "+last.step);
  if (last.samples!=null && c?.unit!=="samples") markers.push(last.samples+" 样本");
  return html`<div class="trace-facts">
    <div><span>${t.kind==="report"?"报告中的进度":"最近采样"}</span><strong>${counter(c) || markers.shift() || (t.count?"已报告":"等待读取")}</strong>
      ${c?.total && html`<progress class="capacity" value="${c.value}" max="${c.total}"></progress>`}
      <small>${[c?.total?(100*c.value/c.total).toFixed(1)+"%":"",...markers].filter(Boolean).join(" · ") || "没有报告总量"}</small>
    </div>
    <div><span>${d.entry_seconds===null?"从提交到上次核对":"入口运行时长"}</span>
      <strong>${d.entry_seconds===null?elapsed(d.observed_seconds,false):elapsed(d.entry_seconds,d.clock_reversed)}</strong>
      <small>核对于 ${time(d.observed_at,true)}</small></div>
    <div><span>脚本上报用时</span>
      <strong>${last.elapsed_seconds!=null?metricLabel(last.elapsed_seconds)+" 秒":"—"}</strong>
      <small>${last.eta_seconds!=null?"脚本预计剩余 "+metricLabel(last.eta_seconds)+" 秒":
        last.timestamp?time(last.timestamp,true):"仅显示明确上报的时间"}</small></div>
    <div><span>${t.source} · ${origin}</span><strong>${t.count} 条采样</strong>
      <small>${t.synced_at?html`同步于 ${time(t.synced_at,true)}`:"尚无同步记录"}</small></div>
  </div>
  ${t.conflict && note("日志与已封存证据不符，本页暂停显示其曲线。","bad")}
  ${t.truncated && note("该日志已达到远端上限，只保留写入成功的部分。","warn")}
  ${t.pending && note("末行不完整，等下一次同步再解析。")}
  ${t.available!==null && t.offset<t.available && note("同步还有 "+bytes(t.available-t.offset)+"，当前采样可能落后。","warn")}
  ${t.limited && note("下方只展示有界窗口内最近的采样，最多 1,024 条。")}
  ${(last.seconds!=null || last.elapsed!=null) && note(["报告原字段",last.seconds!=null?"seconds = "+metricLabel(last.seconds):"",
    last.elapsed!=null?"elapsed = "+metricLabel(last.elapsed):""].filter(Boolean).join(" · "))}
  ${last.pattern && note("根据完整固定列格式 "+last.pattern+" 解析，请与实验输出约定核对。")}
  ${recent(t)}`;
}

/** @typedef {{x:number;raw:number;y:number;index:number}} PlotPoint */
/** @typedef {{name:string;color:string;groups:PlotPoint[][];points:PlotPoint[]}} PlotLine */
/** @typedef {{lines:PlotLine[];xs:number[];axis:string;name:string;X:(x:number)=>number;Y:(y:number)=>number;low:number;high:number}} Plot */

/** @param {TrainingStream} data @param {string} name @returns {Plot} */
function plot(data,name) {
  const keys=[...new Set(data.rows.flatMap(row=>Object.keys(row.metrics || {}).filter(k=>base(k)===name)))];
  const rows=data.rows.filter(row=>keys.some(k=>row.metrics?.[k]!=null));
  /** @type {(keyof TrainingSample)[]} */
  const options=["step","epoch","iteration","batch","round","completed","elapsed_seconds"];
  const axis=options.find(k=>(preferences.axis==="auto" || preferences.axis===k) &&
    rows.every(row=>typeof row[k]==="number")) || "index";
  const alpha=Number(preferences.smooth);
  const lines=keys.map((key,i)=>{
    /** @type {PlotPoint[][]} */
    const groups=[];
    /** @type {PlotPoint[]} */
    const points=[];
    for (const [index,row] of data.rows.entries()) {
      const raw=row.metrics?.[key];
      if (raw==null) continue;
      const x=axis==="index"?index+1:Number(row[axis]);
      const prev=points.at(-1);
      const prior=prev && data.rows[prev.index];
      // Reset the curve and moving average at a new fold, run of steps or epoch.
      const restart=!prev || x<=prev.x || (prior && (
        (row.pattern!==prior.pattern) ||
        (row.step!=null && prior.step!=null && row.step<prior.step) ||
        (row.epoch!=null && prior.epoch!=null && row.epoch<prior.epoch) ||
        (row.elapsed_seconds!=null && prior.elapsed_seconds!=null && row.elapsed_seconds<prior.elapsed_seconds)));
      if (restart) groups.push([]);
      const point={x,raw,index,y:restart?raw:alpha*prev.y+(1-alpha)*raw};
      groups[groups.length-1].push(point);
      points.push(point);
    }
    const slot=["train","validation","test","dev","eval"].indexOf(key.split(".")[0]);
    return {name:key,color:colors[slot<0?(keys.length>1?5:i%colors.length):slot],points,groups};
  });
  const all=lines.flatMap(l=>l.points);
  const xs=[...new Set(all.map(p=>p.x))].sort((a,b)=>a-b);
  const ys=all.map(p=>p.raw);
  const min=Math.min(...ys),max=Math.max(...ys);
  const gap=(max-min || Math.max(.01,Math.abs(max)))*.12;
  const low=min-gap,high=max+gap;
  /** @param {number} x */
  const X=x=>xs.length<2?240:62+366*((x-xs[0])/(xs[xs.length-1]-xs[0]));
  /** @param {number} y */
  const Y=y=>158-132*((y-low)/(high-low));
  return {name,axis,lines,xs,low,high,X,Y};
}

/** @param {Plot} graph @param {number} position */
function cursor(graph,position) {
  const x=graph.xs[position];
  const points=graph.lines.flatMap(l=>l.points.filter(p=>p.x===x).map(p=>({p,name:l.name,color:l.color})));
  return html`<strong>${labels[graph.axis]} ${metricLabel(x)}</strong>
    ${points.slice(-8).map(({p,name})=>html`<span>${label(name)} <b>${format(name,p.raw)}</b>
      ${preferences.smooth!=="0" && " · 平滑 "+format(name,p.y)} · #${p.index+1}</span>`)}
    ${points.length>8 && html`<span>此处共 ${points.length} 项，显示最后八项</span>`}`;
}

/** @param {number} n */
function tick(n) {return n===0?"0":Math.abs(n)<.001 || Math.abs(n)>9999?n.toExponential(1):String(Number(n.toPrecision(4)));}

/** @param {Plot} graph @param {number} id */
function chart(graph,id) {
  const {name,lines,xs,axis,low,high,X,Y}=graph;
  const last=xs.length-1;
  const latest=lines.map(l=>l.points[l.points.length-1]).reduce((a,b)=>a.index>b.index?a:b);
  const position=xs.indexOf(latest.x);
  const ticks=xs.filter((_,i)=>xs.length<=4 || [0,1,2,3].some(t=>Math.round(t*last/3)===i));
  const smoothing=preferences.smooth!=="0";
  const split=lines.some(line=>line.groups.length>1);
  return html`<article class="panel chart trace-chart" data-plot="${id}">
    <div class="spread"><h3>${name}</h3><span class="micro">横轴 · ${labels[axis]}
      ${axis==="index" && !["index","auto"].includes(preferences.axis)?"（所选轴缺失）":""}</span></div>
    <svg class="curve" viewBox="0 0 460 195" role="img" aria-label="${name}，横轴为${labels[axis]}">
      ${[0,1,2,3,4].map(i=>{
        const level=low+(high-low)*i/4;
        return html`<g><path class="gridline" d="M62 ${Y(level)} H428"></path>
          <text x="55" y="${Y(level)+4}" text-anchor="end">${tick(level)}</text></g>`;
      })}
      ${ticks.map(x=>html`<text x="${X(x)}" y="180" text-anchor="middle">${tick(x)}</text>`)}
      ${lines.map(l=>html`<g stroke="${l.color}" fill="none" stroke-linejoin="round">
        ${l.groups.map(g=>{
          const p=g[g.length-1];
          return html`${smoothing && html`<polyline opacity=".28" stroke-width="1.3"
            points="${g.map(v=>X(v.x)+","+Y(v.raw)).join(" ")}"></polyline>`}
            ${g.length>1 && html`<polyline stroke-width="2.2"
              points="${g.map(v=>X(v.x).toFixed(2)+","+Y(v.y).toFixed(2)).join(" ")}"></polyline>`}
            <circle cx="${X(p.x)}" cy="${Y(p.y)}" r="3" fill="${l.color}"></circle>`;
        })}</g>`)}
      <line class="trace-marker" x1="${X(xs[position])}" x2="${X(xs[position])}" y1="24" y2="159"></line>
    </svg>
    <input type="range" class="trace-slider" min="0" max="${last}" step="1" value="${position}"
      aria-label="检查 ${name} 采样" ${last?"":"disabled"}>
    <output class="trace-cursor">${cursor(graph,position)}</output>
    <div class="trace-legend">${lines.map(l=>{
      const values=l.points.map(p=>p.raw);
      return html`<div><span><svg width="12" height="12" aria-hidden="true">
          <circle cx="6" cy="6" r="5" fill="${l.color}"></circle></svg>
          ${label(l.name)}</span><span>最近 ${format(l.name,values[values.length-1])}</span>
          <span>范围 ${format(l.name,Math.min(...values))} – ${format(l.name,Math.max(...values))}</span></div>`;
    })}</div>
    ${split && html`<small>横轴重复、计数回退或格式变化时分段显示，平滑从头计算。</small>`}
  </article>`;
}

/** @param {Detail} d @param {boolean} compact */
export function trainingPanel(d,compact) {
  const t=source(d);
  const names=[...new Set(t.rows.flatMap(row=>Object.keys(row.metrics || {}).map(base)))].sort((a,b)=>order(a)-order(b));
  const filter=names.includes(preferences.metric)?preferences.metric:"";
  const charts=filter?[filter]:names.slice(0,8);
  const text=d.held && !t.synced_at?"还没有同步日志，核对状态后可开始跟踪。":
    "没有可识别的采样。请让脚本逐行输出 JSON 并立即刷新，运行结束后也可读取已核验的结果。";
  return html`<section id="training" class="training-panel" aria-label="训练追踪">
    <div class="panel pad">
      <div class="spread">
        <div class="inline"><h3>${compact?"训练进展":"训练追踪"}</h3>
          ${compact?link("detail/"+d.run+"/training","查看曲线","chart","text-link small"):
            html`<label class="trace-choice">数据来源<select id="trace-source">
              ${d.training.map(v=>option(v.source,v.source+" · "+v.count+" 条",t.source))}
            </select></label>`}
        </div>
        ${follow(d)}
      </div>
      ${state(d,t)}
      ${!t.count && !t.conflict && note(text)}
      ${!compact && html`<details class="trace-how"><summary>怎样报告进度？</summary>
        <p>在训练循环中按固定间隔输出一行。只上报实际得到的数值，未评测的阶段可以省略。</p>
        <pre>print(json.dumps({"step": step, "steps": total, "train": {"loss": loss.item()}, "elapsed_seconds": elapsed}), flush=True)</pre>
        <p>支持 train、validation、dev 和 test。不同来源各自绘图，已核验的结果汇总不追加到训练步序列。同步时间指控制端的读取时间，日志可能早已写出。</p>
      </details>`}
    </div>
    ${!compact && charts.length>0 && html`<div class="trace-options">
      <label>指标<select id="trace-metric">${option("","全部指标",filter)}
        ${names.map(name=>option(name,name,filter))}</select></label>
      <label>横轴<select id="trace-axis">${["auto","step","epoch","batch","iteration","round","completed","elapsed_seconds","index"].map(
        name=>option(name,labels[name],preferences.axis))}</select></label>
      <label>指数平滑<select id="trace-smooth">${[["0","原始值"],["0.6","0.6"],["0.9","0.9"]].map(
        ([key,value])=>option(key,value,preferences.smooth))}</select></label>
      <span class="micro">移动指针或拖动滑块查看采样。${preferences.smooth!=="0"?"浅线为原始值。":""}
        ${!filter && names.length>8?"显示前八项，其他指标可单独选择。":""}</span>
    </div>
    <div class="chart-grid">${charts.map((name,i)=>chart(plot(t,name),i))}</div>`}
    ${!compact && !charts.length && t.count>0 && note("目前只有进度或汇总值，还没有可绘图的标量历史。")}
  </section>`;
}

/** @param {Detail} d */
export function connectTraining(d) {
  const box=document.getElementById("training");
  if (!box) return;
  const trace=source(d);
  const compact=!box.querySelector("#trace-source");
  for (const select of box.querySelectorAll("select")) {
    select.onchange=()=>{
      if (select.id==="follow-minutes") { preferences.minutes=select.value; return; }
      if (select.id==="trace-source") { preferences.stream=select.value; preferences.metric=""; }
      if (select.id==="trace-metric") preferences.metric=select.value;
      if (select.id==="trace-axis") preferences.axis=select.value;
      if (select.id==="trace-smooth") preferences.smooth=select.value;
      const replacement=document.createElement("div");
      mount(replacement,trainingPanel(d,compact));
      box.replaceWith(...replacement.childNodes);
      connectTraining(d);
      document.getElementById(select.id)?.focus({preventScroll:true});
    };
  }
  for (const item of box.querySelectorAll(".trace-chart")) {
    const svg=item.querySelector("svg");
    const line=item.querySelector("line");
    const slider=item.querySelector("input");
    const out=item.querySelector("output");
    const name=item.querySelector("h3")?.textContent;
    if (!svg || !slider || !out || !line || !name) continue;
    const graph=plot(trace,name);
    /** @param {number} index */
    function inspect(index) {
      if (!slider || !line || !out) return;
      const x=String(graph.X(graph.xs[index]));
      line.setAttribute("x1",x);
      line.setAttribute("x2",x);
      slider.value=String(index);
      mount(out,cursor(graph,index));
    }
    slider.oninput=()=>inspect(Number(slider.value));
    svg.onpointermove=e=>{
      const matrix=svg.getScreenCTM();
      if (!matrix) return;
      const x=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse()).x;
      let index=0;
      for (let i=1;i<graph.xs.length;i++) {
        if (Math.abs(graph.X(graph.xs[i])-x)<Math.abs(graph.X(graph.xs[index])-x)) index=i;
      }
      if (index!==Number(slider.value)) inspect(index);
    };
  }
}
