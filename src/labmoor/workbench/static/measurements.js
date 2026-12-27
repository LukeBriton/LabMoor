// Private numeric files are independent of training, projects and Agent grants.
import {control,LocalError} from "./api.js";
import {button,byId,bytes,empty,hash,html,icon,link,mount,note,option,pairRow,short,time} from "./common.js";
import {notice,open} from "./dialogs.js";

/** @typedef {{once:()=>string,ack:()=>void,show:(id:string,follow?:boolean)=>Promise<void>,
 * save:(filename:string,contents:Blob)=>void}} FileUI */
export const CHUNK=49152,MAX_SIZE=1048576;
const PAUSE_LIMIT=100;
export const names={loss:"损失",accuracy:"准确率",f1:"F1",uar:"UAR",lr:"学习率",
  epoch:"轮次",samples:"样本数",elapsed_s:"耗时（秒）"};
const metrics=/** @type {SeriesMetric[]} */(Object.keys(names));
export const splits={train:"训练",val:"验证",test:"测试"};
const states={RECEIVING:"等待接收",PAUSED:"接收暂停",QUEUED:"等待核验",READY:"已就绪",CANCELLED:"已取消"};
export const errors={
  UNKNOWN_SERIES:"找不到此指标文件，请返回本机列表核对。",
  SERIES_NOT_READY:"文件尚未完成核验，请重新读取接收状态。",
  SERIES_CHANGED:"原始字节或核验记录不一致。已停止读取，请核对原始文件和本机台账。",
  SERIES_EXISTS:"已有相同摘要的记录。请从指标文件列表打开原记录。",
  SERIES_CONFLICT:"接收状态或位置已经改变。请重新读取后核对。",
  SERIES_LIMIT:"超过文件、行数、分组、暂停次数或本机接收额度。请核对限制。",
  SERIES_DIGEST:"文件摘要不符，已停止发送。请核对原始文件。",
  SERIES_CHUNK:"数据段长度或行尾不符合要求。每个物理行含行尾应在 1024 B 以内。",
  SERIES_LINE:"检测到空行或不受支持的行尾。请使用 LF 或 CRLF。",
  SERIES_FIELDS:"字段不符合格式。请核对 step、split 和指标列，去掉其他列及重复键。",
  SERIES_NUMBER:"数值无效或超出范围。请检查整数、非负数、正学习率及 0–1 比例。",
  SERIES_ORDER:"顺序不符。片段不能回退，同一片段与拆分的 step 必须严格递增。",
  SERIES_FORMAT:"只支持无 BOM 的 UTF-8 数值 CSV 或 JSONL，请核对编码与格式选择。",
  SERIES_EMPTY:"文件中没有可用的数据行。",
  SERIES_NO_DATA:"所选片段、拆分或指标没有数据。",
  FILE_READ:"无法读取所选文件，请确认本机文件可用并重新选择。",
  FILE_MISMATCH:"与原文件大小或完整 SHA-256 不符。未继续接收，请重选未改动的完整文件。",
  FILE_SIZE:"请选择 1 B 至 1 MiB 的单个文件。",
  FILE_BUDGET:"当前剩余接收额度不足，请核对列表中的已收和预留字节。"
};

/** @type {SeriesListing|null} */
let listing=null;
/** @type {SeriesInfo|null} */
let info=null;
/** @type {SeriesPoint[]} */
let points=[];
/** @type {SeriesCurve|null} */
let curve=null;
/** @type {{id:string;pause:boolean;left:boolean}|null} */
let transfer=null;
let marker=0;

export const awaiting=()=>info?.series.state==="QUEUED";
/** @param {string} id */
export const selectedCurve=id=>info?.series.id===id?curve:null;

/** @param {unknown} valid */
function check(valid) {
  if (!valid) throw new LocalError("SERIES_CHANGED");
}

/** @param {SeriesGroup} group @param {SeriesMetric} [wanted] */
function pick(group,wanted) {
  const metric=wanted && group.metrics[wanted]?wanted:metrics.find(k=>group.metrics[k]);
  if (!metric) throw new LocalError("SERIES_CHANGED");
  return metric;
}

/** @param {string} id @param {SeriesGroup} group @param {SeriesMetric} metric */
async function readCurve(id,group,metric) {
  const {segment,split}=group;
  const {curve:c}=await control("series-curve",{series:id,segment,split,metric});
  const stats=group.metrics[metric];
  check(c.segment===segment && c.split===split && c.metric===metric && stats &&
    c.n===stats.n && c.missing===stats.missing && c.min===stats.min && c.max===stats.max &&
    (c.n>200?c.method==="minmax" && c.samples.length>1 && c.samples.length<=200:
      c.method==="all" && c.n>0 && c.samples.length===c.n) &&
    c.samples.every((p,i)=>p.index>0 && Number.isSafeInteger(p.step) && Number.isFinite(p.value) &&
      (i===0 || (p.index>c.samples[i-1].index && p.step>c.samples[i-1].step))));
  return c;
}

/** @param {string} id @param {number} cursor @param {number} limit */
export async function read(id,cursor,limit) {
  if (!id) {
    listing=await control("series-list",{...(cursor?{before:cursor}:{}),limit});
    info=null;
    curve=null;
    points=[];
    return listing.next;
  }
  const previous=info?.series.id===id?info:null;
  let detail;
  try {
    detail=await control("series-info",{series:id});
  } catch (error) {
    if (!(error instanceof LocalError) || error.code!=="UNKNOWN_SERIES") throw error;
    info=null;
    curve=null;
    points=[];
    return null;
  }
  const {series:item,summary}=detail;
  check(item.id===id && item.received<=item.size && item.received>=0 &&
    (!previous || (matches(item,previous.series) && item.revision>=previous.series.revision &&
      item.received>=previous.series.received)));
  if (item.state!=="READY") {
    check(!summary && item.receipt===null && !previous?.series.receipt);
    info=detail;
    curve=null;
    points=[];
    return null;
  }
  if (!summary || !summary.groups.length || summary.rows!==item.rows || !item.receipt ||
      item.received!==item.size || (previous?.series.receipt && previous.series.receipt!==item.receipt)) {
    throw new LocalError("SERIES_CHANGED");
  }
  const prior=previous?curve:null;
  const group=summary.groups.find(g=>g.segment===prior?.segment && g.split===prior.split) || summary.groups[0];
  const [chart,rows]=await Promise.all([
    readCurve(id,group,pick(group,prior?.metric)),
    control("series-data",{series:id,after:cursor,limit})
  ]);
  check(rows.items.every((p,i)=>p.index===cursor+i+1) &&
    (rows.next===null?cursor+rows.items.length===item.rows:rows.next===cursor+rows.items.length));
  marker=prior && chart.samples[marker]?marker:chart.samples.length-1;
  info=detail;
  curve=chart;
  points=rows.items;
  return rows.next;
}

/** @param {SeriesItem} item */
function state(item) {
  const s=item.state;
  const tone=s==="READY"?"good":s==="CANCELLED"?"muted":s==="PAUSED"?"warn":"blue";
  return html`<span class="state ${tone}" title="${s}" data-series-state="${s}">${
    item.id===transfer?.id && s==="RECEIVING"?"接收中":states[s]}</span>`;
}

/** @param {SeriesItem} item */
function progress(item) {
  return html`<div class="local-progress">
    <progress max="${item.size}" value="${item.received}" aria-label="已接收字节数"></progress>
    <span class="micro">${item.received} / ${item.size} B</span>
  </div><span class="sub">已收 ${item.rows} 行 · 版本 ${item.revision}</span>`;
}

/** @param {SeriesBudget} room */
export function budget(room) {
  return html`<section class="panel pad measure-budget">
    <div class="spread"><h2>本机接收额度</h2><span class="micro">${room.count} / ${room.max_count} 份</span></div>
    <dl class="facts">
      ${pairRow("可用",html`<strong data-available="${room.available}">${bytes(room.available)}</strong> / ${bytes(room.limit)}`)}
      ${pairRow("已接收",room.used+" B")}
      ${pairRow("未接收预留",room.reserved+" B")}
    </dl>
    <p class="micro">只反映应用额度。创建时为完整文件预留空间，取消后仍保留记录和已收字节。</p>
  </section>`;
}

export function guidance() {
  return html`<details class="measure-format"><summary>查看格式要求与示例</summary>
    <p>UTF-8，无 BOM。每份不超过 1 MiB、8192 条数据行。每行含行尾最多 1024 B，使用 LF 或 CRLF。
      CSV 必须有列名，不加引号。JSONL 每行一个对象，不重复字段。不要留空行。</p>
    <pre class="code-block">step,split,loss,accuracy
0,train,0.65,
0,val,0.70,0.59</pre>
    <pre class="code-block">{"step":0,"split":"train","loss":0.65}
{"step":0,"split":"val","accuracy":0.59}</pre>
    <p>每行必填 step 和 split（train、val 或 test），至少填写一个数值指标。可选 segment 从 0 到 63，
      默认 0。重新计数时递增片段号，同一片段和拆分内的 step 须严格递增。最多 32 组。</p>
    <p>可选 epoch、samples、loss、lr、elapsed_s、accuracy、f1、uar。最后三项是 0–1 比例。
      缺项可省略，CSV 留空位，JSONL 也可用 null。其他字段不支持。</p>
  </details>`;
}

/** @param {SeriesItem|null} item @param {boolean} blocked */
function form(item,blocked) {
  return html`<form id="series-import">
    <label>${item?"重选完整原文件":"选择 CSV 或 JSONL 文件"}
      <span class="measure-picker">
        <span aria-hidden="true">选择文件</span>
        <span id="series-file" aria-live="polite">尚未选择文件</span>
        <input type="file" name="file" aria-label="${item?"重选完整原文件":"选择 CSV 或 JSONL 文件"}"
          accept="${item?"."+item.format:".csv,.jsonl"}" required ${blocked?"disabled":""}>
      </span>
    </label>
    ${!item && html`<div class="measure-fields">
      <label>本机标签
        <input name="label" required maxlength="48" placeholder="例如 验证集复测" autocomplete="off" ${blocked?"disabled":""}>
      </label>
      <label>文件格式<select name="format" ${blocked?"disabled":""}>
        <option value="csv">CSV</option><option value="jsonl">JSONL</option>
      </select></label>
    </div>`}
    <div class="actions">
      <button class="btn primary" type="submit" ${blocked?"disabled":""}>${icon("check")}${item?"核对并继续":"核对文件"}</button>
      <span class="micro">${item?"按完整文件摘要匹配，接续已确认位置。":"先在浏览器计算摘要，确认后再发送。"}</span>
    </div>
  </form>`;
}

/** @param {number} page @param {number|null} next */
function pager(page,next) {
  return html`<nav class="actions end local-pager" aria-label="分页">
    ${button("previous","上一页","back","small","",page===1)}
    <span class="micro">第 ${page} 页</span>
    ${button("next","下一页","right","small","",next===null)}
  </nav>`;
}

/** @param {SeriesListing} result @param {ControllerMode} mode @param {number} page
 * @param {number|null} next @param {boolean} align @param {boolean} cohort @param {boolean} preflight @param {boolean} events @param {boolean} selection */
function library(result,mode,page,next,align,cohort,preflight,events,selection) {
  const room=result.budget;
  const full=room.count>=room.max_count || room.available<=0;
  return html`<div class="measure-intro">
    <section class="panel pad">
      <h2>导入本机指标</h2>
      ${preflight && html`<div class="preview-entry spread">
        <p>可先检查标准文件，或转换 ${events?"Trainer JSON、Lightning CSV 和 TensorBoard 标量":"Trainer JSON 和 Lightning CSV"}。预检不占接收额度。</p>
        ${link("filepreview","预检与转换","search","btn small")}</div>`}
      <p>只读取你选择的数值文件。与项目、训练任务和 Agent 授权分开保存，不会创建实验。</p>
      ${preflight && html`<p class="micro">下方直接接收标准 CSV（含 step、split）或 JSONL。登记后逐段检查，格式出错也保留登记和已收内容。</p>`}
      ${cohort && html`<p class="micro">多次训练已分开记录时，可从已就绪的文件中分组，按共同种子或交叉验证折号核对同一步的指标。</p>`}
      ${selection && html`<div class="preview-entry spread">
        <p>每次训练的最佳步号不同？按验证集选步，再按种子或折号对照测试集结果。</p>
        ${link("selection","验证集选步","compare","btn small")}</div>`}
      ${mode==="DRAINING" && note("正在排空，暂不接收新文件或新数据。","warn")}
      ${full && note("本机接收额度已满，请先核对已接收与预留记录。","warn")}
      ${form(null,full || mode==="DRAINING")}
      ${guidance()}
    </section>
    ${budget(room)}
  </div>
  <section class="panel section">
    <header class="panel-heading"><h2>指标记录</h2><span class="micro">${align?"打开已就绪的文件可按步比较 · ":""}按创建时间倒序</span></header>
    ${result.items.length?html`<ul class="local-list measure-list">
      ${result.items.map(t=>html`<li data-series="${t.id}">
        <div><a class="run-link" href="#measurement/${t.id}">${t.label}</a>
          <span class="sub">${t.format.toUpperCase()} · ${bytes(t.size)} · ${time(t.created)}</span>
          <span class="sub">SHA-256 ${hash(t.sha256)}</span></div>
        <div>${progress(t)}</div>
        ${state(t)}
        ${link("measurement/"+t.id,"详情","right","btn small")}
      </li>`)}
    </ul>`:empty("还没有指标文件","选择已有数值记录，即可按片段和拆分核对曲线与来源。","chart")}
  </section>${pager(page,next)}`;
}

/** @param {SeriesCurve} data */
function graphic(data) {
  const samples=data.samples;
  const first=samples[0],last=samples[samples.length-1];
  const selected=samples[marker];
  // Render only server-selected points. Leave gaps between nonconsecutive steps.
  const xy=samples.map(p=>({
    x:first.step===last.step?350:12+676*((p.step-first.step)/(last.step-first.step)),
    y:data.min===data.max?98:181-166*((p.value-data.min)/(data.max-data.min))
  }));
  const lines=xy.map(({x,y},i)=>((i && samples[i].step===samples[i-1].step+1)?"L":"M")+x+" "+y).join(" ");
  const label=splits[data.split]+" · 片段 "+data.segment+" · "+data.metric;
  return html`<div class="measure-axis"><span>${data.max}</span>
    ${data.min!==data.max && html`<span>${data.min}</span>`}</div>
    <svg class="measure-plot" viewBox="0 0 700 196" preserveAspectRatio="none" role="group"
      aria-label="${label}，横轴为 step，使用左右方向键选择点，按回车核对原行">
      ${[15,56.5,98,139.5,181].map(y=>html`<path class="gridline" d="M12 ${y}H688"></path>`)}
      <path class="measure-path" d="${lines}" fill="none"></path>
      <path class="measure-guide" d="M${xy[marker].x} 6V190"></path>
      ${samples.map((p,i)=>html`<circle cx="${xy[i].x}" cy="${xy[i].y}" r="${i===marker?5:3}"
        data-series-point="${i}" role="button" tabindex="${i===marker?0:-1}" aria-current="${String(i===marker)}"
        aria-label="第 ${p.line} 行，step ${p.step}，${data.metric} ${p.value}">
        <title>第 ${p.line} 行 · step ${p.step} · ${data.metric} ${p.value}</title>
      </circle>`)}
    </svg>
    <div class="spread micro measure-x"><span>step ${first.step}</span>
      ${last!==first && html`<span>${last.step}</span>`}</div>
    <div class="spread measure-marker">
      <div>
        <strong>${data.metric} · ${selected.value}</strong>
        <p class="micro">step ${selected.step} · 文件第 ${selected.line} 行</p>
      </div>
      <div class="inline">
        ${button("series-prev","上一点","","small","",marker===0)}
        ${button("series-next","下一点","","small","",marker===samples.length-1)}
        ${button("series-point","查看原行","right","small primary")}
      </div>
    </div>`;
}

/** @param {SeriesSummary} summary @param {SeriesCurve} data @param {string} comparison */
function chart(summary,data,comparison) {
  const segments=[...new Set(summary.groups.map(g=>g.segment))];
  const groups=summary.groups.filter(g=>g.segment===data.segment);
  const group=groups.find(g=>g.split===data.split);
  if (!group) throw new LocalError("SERIES_CHANGED");
  return html`<div class="spread"><div class="inline"><h2>指标曲线</h2>
    <span class="micro">${group.rows} 行 · step ${group.first_step} – ${group.last_step}</span></div>
    ${comparison && link("alignment/"+comparison,"按步比较","compare","btn small primary")}</div>
    <div class="measure-filters">
      <label>片段<select id="series-segment">
        ${segments.map(n=>option(String(n),String(n),String(data.segment)))}</select></label>
      <label>拆分<select id="series-split">
        ${groups.map(g=>option(g.split,splits[g.split]+" · "+g.split,data.split))}</select></label>
      <label>指标<select id="series-metric">
        ${metrics.filter(k=>group.metrics[k]).map(k=>option(k,names[k]+" · "+k,data.metric))}</select></label>
    </div>
    <dl class="measure-stats">
      <div><dt>有效记录</dt><dd data-stat="n">${data.n}</dd></div>
      <div><dt>缺失记录</dt><dd data-stat="missing">${data.missing}</dd></div>
      <div><dt>最小值</dt><dd data-stat="min">${data.min}</dd></div>
      <div><dt>最大值</dt><dd data-stat="max">${data.max}</dd></div>
    </dl>
    <div id="series-graphic">${graphic(data)}</div>
    <p class="micro" data-method="${data.method}">${data.method==="minmax"?
      "按区间保留极值及首末点，显示 "+data.samples.length+" 点，统计覆盖全部有效记录。":
      "显示全部 "+data.n+" 个有效点。"}仅连接连续步，缺项不补值。点击或用左右键选点，按回车查看原行。</p>`;
}

/** @param {SeriesMetric} metric */
function sourceRows(metric) {
  return html`<div class="table-wrap" tabindex="0" role="region" aria-label="文件内的原始行">
    <table><thead><tr>
      <th scope="col">文件行号</th><th scope="col">片段 / 拆分</th><th scope="col">step</th>
      <th scope="col">${metric}</th><th scope="col">来源</th>
    </tr></thead><tbody>${points.map(p=>html`<tr data-file-row="${p.index}">
      <th scope="row">${p.line}</th><td>${p.segment} · ${p.split}</td><td>${p.step}</td>
      <td>${p.values[metric] ?? "—"}</td>
      <td>${button("series-row","查看原行","right","small",String(p.index))}</td>
    </tr>`)}</tbody></table></div>`;
}

/** @param {SeriesItem} item @param {ControllerMode} mode */
function transferPanel(item,mode) {
  if (item.state==="READY") return "";
  if (item.state==="CANCELLED") return note("已取消接收。已收字节和记录仍保留在本机与备份中。");
  if (item.state==="QUEUED") return note(mode==="PAUSED"?
    "原始字节已收齐。全局调度已暂停，恢复服务后才会开始核验。":
    "原始字节已收齐，正在等待核验结果。关页不影响核验。");
  if (transfer?.id===item.id) return html`<div class="measure-active" role="status">
    <p>正在逐段发送。暂停在当前段完成后生效，最后一段收齐后自动核验。离开本页将停止后续发送。</p>
    ${button("series-halt","暂停接收","clock","small","",transfer.pause)}
  </div>`;
  const limit=item.revision>=PAUSE_LIMIT;
  return html`<div class="measure-resume">
    <div class="spread"><h3>继续接收</h3><div class="inline">
      ${item.state==="RECEIVING" && !limit && button("series-pause","暂停接收","clock","small",item.id)}
      ${button("series-cancel","取消导入","stop","small danger",item.id)}
    </div></div>
    ${mode==="DRAINING" && note("正在排空，暂不接收数据。","warn")}
    ${limit && note("此记录已达暂停版本上限，仍可继续或取消。","warn")}
    ${form(item,mode==="DRAINING")}
  </div>`;
}

/** @param {string} id @param {ControllerMode} mode @param {number} page
 * @param {number|null} next @param {boolean} align @param {boolean} cohort */
export function content(id,mode,page,next,align,cohort,preflight=false,events=false,selection=false) {
  if (!id && listing) return library(listing,mode,page,next,align,cohort,preflight,events,selection);
  if (!info || info.series.id!==id) return html`<section class="panel pad">
    ${note(errors.UNKNOWN_SERIES,"bad")}${link("measurements","返回指标文件","back")}</section>`;
  const {series:item,summary}=info;
  return html`<section class="panel pad measure-record" data-series="${item.id}">
    <header class="spread"><div>
      <div class="inline"><h2>${item.label}</h2>${state(item)}</div>
      <p class="micro">${item.format.toUpperCase()} · 操作员提供的文件 · 未关联训练任务</p>
    </div>${item.state==="READY" && html`<div class="actions">
      ${cohort && link("cohort","多组比较","compare","btn small")}
      ${selection && link("selection","验证集选步","compare","btn small")}
      ${button("series-download","下载原文件","down","small",item.id)}
    </div>`}</header>
    <div id="series-progress" aria-live="polite">${progress(item)}</div>
    <details class="measure-proof"><summary>文件来源与核验摘要</summary>
      <dl class="facts">
        ${pairRow("资料 ID",hash(item.id))}${pairRow("文件 SHA-256",hash(item.sha256))}
        ${pairRow("核验摘要",item.receipt?hash(item.receipt):"尚无")}
        ${pairRow("创建",time(item.created,true))}${pairRow("最后更新",time(item.updated,true))}
      </dl>
    </details>
    ${transferPanel(item,mode)}
  </section>
  ${summary && curve && html`<section class="panel pad section" id="series-chart">${chart(summary,curve,align?id:"")}</section>
    <section class="panel section" id="series-rows" tabindex="-1">
      <header class="panel-heading"><h2>原始行</h2>
        <span class="micro">按文件顺序，含所有片段和拆分 · — 表示未记录</span></header>
      <div id="series-table">${sourceRows(curve.metric)}</div>
    </section>${pager(page,next)}`}`;
}

/** @param {Uint8Array} data */
export async function digest(data) {
  const hash=await crypto.subtle.digest("SHA-256",Uint8Array.from(data));
  return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,"0")).join("");
}

/** @param {Uint8Array} data */
export function encode(data) {
  let binary="";
  for (let i=0;i<data.length;i+=8192) binary+=String.fromCharCode(...data.subarray(i,i+8192));
  return btoa(binary);
}

/** @param {SeriesItem} item @param {number} offset */
async function source(item,offset) {
  const part=await control("series-source",{series:item.id,offset});
  let data;
  try {
    data=Uint8Array.from(atob(part.data),c=>c.charCodeAt(0));
  } catch {
    throw new LocalError("SERIES_CHANGED");
  }
  check(part.offset===offset && data.length>0 && data.length===Math.min(item.size-offset,CHUNK) &&
    encode(data)===part.data && part.next===(offset+data.length===item.size?null:offset+data.length) &&
    await digest(data)===part.sha256);
  return data;
}

/** @param {SeriesFile} file */
function identity(file) {
  return html`<dl class="facts">
    ${pairRow("本机标签",file.label)}
    ${pairRow("格式 / 字节",file.format.toUpperCase()+" · "+file.size+" B")}
  </dl><p>原始文件 SHA-256</p><pre class="code-block measure-sha">${file.sha256}</pre>`;
}

/** @param {SeriesItem} item @param {FileUI} ui */
async function download(item,ui) {
  if (item.state!=="READY") return;
  if (!await open("核对原始文件下载",html`${identity(item)}
    <p>逐段核验后按原字节下载，请保存在私有位置。下载完成后可使用以上摘要核对本地副本。</p>`,
  "下载原文件")) return;
  check(item.size>0 && item.size<=MAX_SIZE && ["csv","jsonl"].includes(item.format));
  const data=new Uint8Array(item.size);
  let offset=0;
  while (offset<item.size) {
    const part=await source(item,offset);
    data.set(part,offset);
    offset+=part.length;
  }
  check(offset===item.size && await digest(data)===item.sha256);
  ui.save("series-"+short(item.sha256,16)+"."+item.format,new Blob([data],{type:"application/octet-stream"}));
}

/** @param {SeriesItem} item @param {SeriesPoint} row */
async function inspect(item,row) {
  const data=await source(item,row.offset);
  check(row.length>0 && row.length<=data.length);
  const raw=data.slice(0,row.length);
  check(await digest(raw)===row.sha256);
  const eol=raw.at(-1)!==10?"无换行":raw.at(-2)===13?"CRLF":"LF";
  const text=new TextDecoder("utf-8",{fatal:true}).decode(raw);
  await open("核对文件第 "+row.line+" 行",html`
    <p>数据行 ${row.index} · 片段 ${row.segment} · ${row.split} · step ${row.step}</p>
    <pre class="code-block measure-raw">${text}</pre>
    <p class="micro">起始偏移 ${row.offset} B（从 0 起） · 共 ${row.length} B · ${eol}</p>
    <dl class="facts">
      ${metrics.map(k=>row.values[k]!==undefined && pairRow(k,row.values[k]))}
      ${pairRow("已核对行摘要",hash(row.sha256))}
      ${pairRow("文件摘要",hash(item.sha256))}
    </dl>
    <p class="micro">行摘要和字节数包含实际行尾。数值按来源记录展示。</p>`);
}

/** @param {number} index @param {boolean} [focus] */
function select(index,focus=false) {
  if (!curve || !curve.samples[index]) return;
  marker=index;
  const panel=byId("series-graphic");
  mount(panel,graphic(curve));
  const active=panel.querySelector("circle[tabindex='0']");
  if (focus && active instanceof SVGElement) active.focus({preventScroll:true});
}

/** @param {number} i */
export async function point(i) {
  if (!curve || !info?.summary || !curve.samples[i]) return;
  select(i,true);
  const p=curve.samples[i];
  const rows=await control("series-data",{series:info.series.id,after:p.index-1,limit:1});
  const row=rows.items[0];
  check(row && row.index===p.index && row.step===p.step && row.line===p.line &&
    row.segment===curve.segment && row.split===curve.split && row.values[curve.metric]===p.value);
  await inspect(info.series,row);
}

/** @param {string} code @param {number} i */
export async function key(code,i) {
  if (!curve) return;
  if (code==="Enter" || code===" ") return point(i);
  const last=curve.samples.length-1;
  select(code==="Home"?0:code==="End"?last:Math.max(0,Math.min(last,i+(code==="ArrowRight"?1:-1))),true);
}

/** @param {HTMLSelectElement|HTMLInputElement} field */
export function restore(field) {
  if (!curve || !(field instanceof HTMLSelectElement)) return;
  if (field.id==="series-segment") field.value=String(curve.segment);
  if (field.id==="series-split") field.value=curve.split;
  if (field.id==="series-metric") field.value=curve.metric;
}

/** @param {HTMLSelectElement|HTMLInputElement} field @param {boolean} align */
export async function change(field,align) {
  if (field instanceof HTMLInputElement && field.type==="file") {
    const chosen=field.files?.[0];
    const name=chosen?.name.toLowerCase();
    byId("series-file").textContent=chosen?chosen.name+" · "+chosen.size+" B":"尚未选择文件";
    const format=field.form?.elements.namedItem("format");
    if (format instanceof HTMLSelectElement && name && /\.(csv|jsonl)$/.test(name)) {
      format.value=name.endsWith(".jsonl")?"jsonl":"csv";
    }
    return;
  }
  if (!info?.summary || !curve || !(field instanceof HTMLSelectElement)) return;
  const {groups}=info.summary;
  const segment=field.id==="series-segment"?Number(field.value):curve.segment;
  const split=field.id==="series-split"?field.value:curve.split;
  const group=groups.find(g=>g.segment===segment && g.split===split) || groups.find(g=>g.segment===segment);
  const metric=field.id==="series-metric"?metrics.find(k=>k===field.value):curve.metric;
  restore(field);
  if (!group) return;
  curve=await readCurve(info.series.id,group,pick(group,metric));
  marker=curve.samples.length-1;
  mount(byId("series-chart"),chart(info.summary,curve,align?info.series.id:""));
  mount(byId("series-table"),sourceRows(curve.metric));
  byId(field.id).focus({preventScroll:true});
}

/** @param {boolean} leave */
export function halt(leave) {
  if (!transfer) return;
  if (leave) transfer.left=true;
  else {
    transfer.pause=true;
    const button=document.querySelector('[data-action="series-halt"]');
    if (button instanceof HTMLButtonElement) {
      button.disabled=true;
      button.textContent="正在停止发送";
    }
  }
}

/** @param {SeriesFile} expected @param {SeriesFile} actual */
function matches(expected,actual) {
  return expected.sha256===actual.sha256 && expected.size===actual.size &&
    expected.label===actual.label && expected.format===actual.format;
}

/** @param {SeriesItem} old @param {SeriesItem} current @param {SeriesState} state @param {number} received */
function verify(old,current,state,received) {
  check(matches(old,current) && old.id===current.id && current.state===state &&
    current.revision===old.revision+1 && current.received===received);
}

/** @param {"series-resume"|"series-pause"|"series-cancel"} action
 * @param {SeriesItem} item @param {FileUI} ui */
async function update(action,item,ui) {
  const {series}=await control(action,{series:item.id,revision:item.revision,request:ui.once()});
  ui.ack();
  verify(item,series,action==="series-resume"?"RECEIVING":action==="series-pause"?"PAUSED":"CANCELLED",item.received);
  return series;
}

/** @param {HTMLFormElement} form @param {SeriesItem|null} old */
async function preview(form,old) {
  const input=form.elements.namedItem("file");
  if (!(input instanceof HTMLInputElement) || !input.files?.length) throw new LocalError("FILE_READ");
  const chosen=input.files[0];
  input.value="";
  byId("series-file").textContent="尚未选择文件";
  if (chosen.size<1 || chosen.size>MAX_SIZE) throw new LocalError("FILE_SIZE");
  if (!old && (!listing || chosen.size>listing.budget.available)) throw new LocalError("FILE_BUDGET");
  if (old && chosen.size!==old.size) throw new LocalError("FILE_MISMATCH");
  const fields=new FormData(form);
  const format=old?.format || fields.get("format");
  const label=old?.label || String(fields.get("label") || "").trim();
  if (format!=="csv" && format!=="jsonl") throw new LocalError("SERIES_FORMAT");
  let data;
  try {
    data=new Uint8Array(await chosen.arrayBuffer());
  } catch {
    throw new LocalError("FILE_READ");
  }
  if (chosen.size!==data.length) throw new LocalError("FILE_READ");
  /** @type {SeriesFile} */
  const file={format,label,size:data.length,sha256:await digest(data)};
  if (old && !matches(old,file)) throw new LocalError("FILE_MISMATCH");
  return approve(form,file,data,old);
}

/** @param {HTMLFormElement} form @param {SeriesFile} file @param {Uint8Array} data
 * @param {SeriesItem|null} old @param {string} [expires] @param {boolean} [converted] */
export async function approve(form,file,data,old,expires="",converted=false) {
  if (!form.isConnected || document.visibilityState!=="visible") return null;
  const first=!old && data.length>CHUNK;
  const accepted=await open(old?"核对继续接收":"核对指标文件",html`${identity(file)}
    ${expires && html`<p data-preview-review>本次将为以上 ${file.size} B 预留接收额度。
      ${converted?"只接收转换后的 JSONL，不保存原日志和来源索引。续传需要同一份完整 JSONL。":"续传需要同一份完整原文件。"}</p>`}
    ${old && html`<p>完整摘要一致。将从已确认的 ${old.received} B 处继续，当前版本 ${old.revision}。</p>`}
    <p>只发送上述标签、格式和文件内容。控制器将逐段检查格式与顺序，收齐后核验。仅导入有权留存的数值数据，勿含个人信息或凭据。</p>
    ${note("标签、已收字节与记录将保留在本机和备份中。取消或后续格式出错也不会删除已收内容。","warn")}
    ${first && html`<label class="check"><input type="checkbox" id="series-first">接收第一段后暂停</label>`}`,
    old?"继续接收":"开始接收","primary","我已核对内容和摘要，允许在本机及备份中保留",expires);
  if (!accepted || !form.isConnected || document.visibilityState!=="visible") return null;
  const toggle=document.getElementById("series-first");
  return {file,data,pause:first && toggle instanceof HTMLInputElement && toggle.checked};
}

/** @param {Uint8Array} data @param {number} offset */
function partEnd(data,offset) {
  if (data.length-offset<=CHUNK) return data.length;
  // Read only complete physical lines except the final line of the file.
  const max=offset+CHUNK;
  for (let end=max;end>max-1024;end--) if (data[end-1]===10) return end;
  throw new LocalError("SERIES_CHUNK");
}

/** @param {unknown} error @param {string} id @param {FileUI} ui */
async function reconcile(error,id,ui) {
  if (!(error instanceof LocalError) ||
      ["SERIES_CHANGED","SESSION_REQUIRED","CONTROLLER_CHANGED"].includes(error.code)) throw error;
  // Never replay an unacknowledged write. Re-read the private ledger before another explicit review.
  await ui.show(id);
  if (["CONNECTION_LOST","LOCAL_ERROR","LOCAL_IO"].includes(error.code)) {
    ui.ack();
    await open("发送已停止",html`${note("本次操作的回执未能确认，未自动重试。已重新读取本机台账。","warn")}
      ${id && info?.series.id===id?html`<p>请核对当前状态和已收位置，再决定是否重选完整原文件。</p>
        ${state(info.series)}${progress(info.series)}`:html`<p>请先在指标文件列表中核对标签和文件摘要。</p>`}`);
    return;
  }
  throw error;
}

/** @param {HTMLFormElement} form @param {string} id @param {FileUI} ui */
export async function receive(form,id,ui) {
  const old=id && info?.series.id===id?info.series:null;
  if (id && (!old || !["RECEIVING","PAUSED"].includes(old.state))) throw new LocalError("SERIES_CONFLICT");
  const review=await preview(form,old);
  if (!review) return;
  return send(review,ui,old);
}

/** @param {{file:SeriesFile;data:Uint8Array;pause:boolean}} review @param {FileUI} ui
 * @param {SeriesItem|null} [old] */
export async function send(review,ui,old=null) {
  const id=old?.id || "";
  const {file,data,pause}=review;
  const session={id,pause,left:false};
  transfer=session;
  /** @type {SeriesItem} */
  let item;
  try {
    if (!old) {
      item=(await control("series-create",{...file,request:ui.once()})).series;
      ui.ack();
      check(matches(file,item) && item.state==="RECEIVING" && item.revision===0 && item.received===0);
      session.id=item.id;
    } else {
      item=old;
      const {series:live}=await control("series-info",{series:id});
      if (!matches(item,live) || live.id!==id || item.revision!==live.revision ||
          item.received!==live.received || item.state!==live.state) throw new LocalError("SERIES_CONFLICT");
      if (!session.left && live.state==="PAUSED") item=await update("series-resume",live,ui);
    }
    if (!session.left) {
      await ui.show(item.id);
      if (info?.series.id!==item.id || info.series.revision!==item.revision ||
          info.series.state!=="RECEIVING" || info.series.received!==item.received ||
          !matches(file,info.series)) throw new LocalError("SERIES_CONFLICT");
    }
    while (!session.left && item.received<item.size) {
      const offset=item.received;
      const end=partEnd(data,offset);
      const {series:next}=await control("series-append",{series:item.id,revision:item.revision,
        offset,data:encode(data.subarray(offset,end)),request:ui.once()});
      ui.ack();
      verify(item,next,end===data.length?"QUEUED":"RECEIVING",end);
      item=next;
      if (session.left) break;
      mount(byId("series-progress"),progress(item));
      if (session.pause && item.state==="RECEIVING") {
        if (item.revision<PAUSE_LIMIT) item=await update("series-pause",item,ui);
        else notice("已停止发送。记录仍在等待接收，已达暂停版本上限。");
        break;
      }
    }
  } catch (error) {
    transfer=null;
    if (session.left && location.hash!=="#measurement/"+session.id) throw error;
    return reconcile(error,session.id,ui);
  } finally {
    transfer=null;
  }
  if (session.left && ["#measurements","#filepreview"].includes(location.hash) && document.visibilityState!=="visible") {
    await ui.show("");
  } else if (!session.left || location.hash==="#measurement/"+item.id) {
    await ui.show(item.id,!session.left && item.state==="QUEUED");
  }
}

/** @param {string} action @param {string} value @param {FileUI} ui */
export async function act(action,value,ui) {
  const item=info?.series;
  if (!item) return;
  if (action==="series-point") return point(marker);
  if (action==="series-prev" || action==="series-next") return select(marker+(action==="series-prev"?-1:1),true);
  if (action==="series-row") {
    const row=points.find(p=>p.index===Number(value));
    if (row) await inspect(item,row);
    return;
  }
  if (value!==item.id) return;
  if (action==="series-download") return download(item,ui);
  if (action!=="series-cancel" && action!=="series-pause") return;
  if (action==="series-cancel" && !await open("取消这次导入？",html`
    ${identity(item)}${progress(item)}
    ${note("取消后无法继续接收。未接收部分的预留空间将释放，已收字节和记录仍保留在本机和备份中。","warn")}`,
    "确认取消导入","danger-solid")) return;
  try {
    await update(action,item,ui);
  } catch (error) {
    return reconcile(error,item.id,ui);
  }
  await ui.show(item.id);
}
