// Saved research reports are immutable, read from the paired v1 research service only.
import {call,LocalError} from "./api.js";
import {button,empty,explain,html,icon,link,mount,note,option,short,status,time,zone} from "./common.js";
import {eventDialog} from "./dialogs.js";
import * as series from "./reportseries.js";

export {edit as editSeries,close as closeSeries} from "./reportseries.js";

const format="research-report-library-1";
const listSize=6,rowSize=12;
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const digest=/^[0-9a-f]{64}$/;
const schema=/^labmoor-research-report-v[123]$/;
const fields=new Set(("step epoch iteration steps epochs batch batches loss train_loss val_loss test_loss "+
  "eval_loss validation_loss accuracy acc train_accuracy validation_accuracy val_accuracy eval_accuracy "+
  "test_accuracy uar f1 precision recall lr learning_rate elapsed_seconds train_samples validation_samples "+
  "train_size validation_size seed width classes samples best_step completed total duration_seconds peak_mib "+
  "perplexity top1 top5 mae mse rmse avg_loss cer wer auc speed progress throughput samples_per_second "+
  "loss_before loss_after updated_tensors reload_max_error checkpoint_bytes").split(" "));
/** @type {Record<string,string[]>} */
const categories={
  device:["cuda","cpu"],mode:["compat","pilot","train","test","eval","validate"],
  task:["synthetic_spirals","speech_baseline","classification","regression"],
  stage:["start","bound","features","train","validation","test","complete"],
  split:["train","validation","valid","test","eval"],part:["train","validation","valid","test","eval"]
};

/** @param {unknown} condition */
function check(condition) {
  if (!condition) throw new LocalError("REPORT_RESPONSE");
}

/** @param {object} value @param {string} keys */
function exact(value,keys) {
  const names=keys.split(" ");
  check(value && typeof value==="object" && !Array.isArray(value) &&
    Object.keys(value).length===names.length && names.every(k=>Object.hasOwn(value,k)));
}

/** @param {unknown} text @param {RegExp} pattern */
const valid=(text,pattern)=>typeof text==="string" && pattern.test(text);
/** @param {unknown} value */
const sha=value=>valid(value,digest);
/** @param {number} n @param {number} [max] */
const count=(n,max=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(n) && n>=0 && n<=max;
/** @param {TimeValue} text */
const utc=text=>typeof text==="string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(text) &&
  Number.isFinite(Date.parse(text));
/** @param {string[]} codes */
const codesOK=codes=>Array.isArray(codes) && codes.every(c=>valid(c,/^[A-Z][A-Z0-9_]{0,79}$/));
/** @param {SavedRun} item */
const terminal=item=>valid(item.run,uuid) && utc(item.finished_at) &&
  ["SUCCEEDED","FAILED","CANCELLED","REJECTED"].includes(item.execution);
/** @param {SavedExperiment} item */
const rowCount=item=>item.metrics?item.metrics.history_rows+
  Number(item.metrics.origin==="summary" && Object.keys(item.metrics.values).length>0):0;

/** @param {MetricValues} values */
function validateValues(values) {
  check(values && typeof values==="object" && !Array.isArray(values));
  for (const [field,v] of Object.entries(values)) {
    check(fields.has(field)?Number.isFinite(v):typeof v==="string" &&
      Object.hasOwn(categories,field) && categories[field].includes(v));
  }
}

/** @param {SavedIndex} page @param {string} after */
function validateIndex(page,after) {
  exact(page,"format items total skipped next");
  check(page.format===format && count(page.total,4096) && count(page.skipped,4096-page.total) &&
    Array.isArray(page.items) && page.items.length<=Math.min(page.total,listSize) &&
    (after || page.items.length===Math.min(page.total,listSize)) &&
    (page.next===null || page.items.length===listSize && page.next===page.items.at(-1)?.sha256));
  let previous=after;
  for (const item of page.items) {
    exact(item,"sha256 state schema rows experiments");
    check(sha(item.sha256) && item.sha256>previous && Array.isArray(item.experiments));
    previous=item.sha256;
    if (item.state==="UNAVAILABLE") {
      check(item.schema===null && item.rows===null && !item.experiments.length);
      continue;
    }
    check(item.state==="FILES_ONLY" && valid(item.schema,schema) && item.rows!==null && count(item.rows,4100) &&
      item.experiments.length>=1 && item.experiments.length<=4);
    for (const itemRun of item.experiments) {
      exact(itemRun,"run execution finished_at");
      check(terminal(itemRun));
    }
  }
}

/** @param {SavedReport} doc @param {string} key */
function validateReport(doc,key) {
  exact(doc,"format verified sha256 schema legacy csv experiments comparison");
  check(doc.format===format && doc.verified===true && doc.sha256===key && valid(doc.schema,schema) &&
    doc.legacy===!doc.schema.endsWith("-v3") && Array.isArray(doc.experiments) &&
    doc.experiments.length>=1 && doc.experiments.length<=4);
  exact(doc.csv,"bytes rows sha256");
  check(count(doc.csv.bytes) && doc.csv.bytes>0 && count(doc.csv.rows,4100) && sha(doc.csv.sha256));
  const runs=new Set();
  for (const [i,item] of doc.experiments.entries()) {
    exact(item,"index run attempt execution exit_code approved_at started_at finished_at plan origin snapshot "+
      "environment_sha256 runner_version runner_sha256 metrics");
    check(terminal(item) && item.index===i+1 && !runs.has(item.run) && valid(item.attempt,uuid) &&
      (item.exit_code===null || Number.isSafeInteger(item.exit_code)) && utc(item.approved_at) &&
      (item.started_at===null || utc(item.started_at)) && valid(item.runner_version,/^research-\d+\.\d+$/) &&
      [item.plan,item.origin,item.snapshot,item.runner_sha256].every(sha) &&
      (item.environment_sha256===null || sha(item.environment_sha256)));
    runs.add(item.run);
    const m=item.metrics;
    if (m===null) continue;
    exact(m,"format origin sha256 limited warnings values history_rows file_index fields");
    check(["json","csv"].includes(m.format) && ["summary","last_row"].includes(m.origin) &&
      sha(m.sha256) && typeof m.limited==="boolean" && codesOK(m.warnings) &&
      count(m.history_rows,1024) && count(m.file_index) && m.file_index>0 && Array.isArray(m.fields) &&
      m.fields.every((f,j)=>fields.has(f) && (!j || f>m.fields[j-1])) && (m.history_rows || !m.fields.length));
    validateValues(m.values);
  }
  check(doc.csv.rows===doc.experiments.reduce((n,item)=>n+rowCount(item),0));
  const c=doc.comparison;
  if (c===null) return;
  exact(c,"baseline warnings snapshots_match environments_match rows");
  check(doc.experiments.length>=2 && c.baseline===doc.experiments[0].run && codesOK(c.warnings) &&
    typeof c.snapshots_match==="boolean" && typeof c.environments_match==="boolean" && Array.isArray(c.rows));
  for (const row of c.rows) {
    exact(row,"field values deltas rate same score units_known");
    check(fields.has(row.field) && [row.same,row.score,row.rate,row.units_known].every(v=>typeof v==="boolean") &&
      Array.isArray(row.values) && row.values.length===runs.size && row.values.every(n=>n===null || Number.isFinite(n)) &&
      (row.deltas===null || Array.isArray(row.deltas) && row.deltas.length===runs.size && row.deltas.every(Number.isFinite)));
  }
}

/** @param {SavedSlice} part @param {SavedReport} doc @param {SavedExperiment} item */
function verifySlice(part,doc,item) {
  check(part.format===format && part.verified===true && part.sha256===doc.sha256 &&
    part.experiment===item.index && part.csv_sha256===doc.csv.sha256);
}

/** @param {SavedRows} page @param {SavedReport} doc @param {SavedExperiment} item
 * @param {number} start @param {SavedCurve|null} graph */
function verifyRows(page,doc,item,start,graph) {
  exact(page,"format verified sha256 experiment csv_sha256 total items next");
  verifySlice(page,doc,item);
  check(page.total===rowCount(item) && Array.isArray(page.items) &&
    page.items.length===Math.min(rowSize,page.total-start) &&
    page.next===(start+rowSize<page.total?start+rowSize:null));
  const offset=doc.experiments.slice(0,item.index-1).reduce((n,e)=>n+rowCount(e),0);
  for (const [i,row] of page.items.entries()) {
    exact(row,"section row line offset length sha256 values");
    const n=start+i+1,history=n<=(item.metrics?.history_rows ?? 0);
    const prior=page.items[i-1];
    check(row.section===(history?"history":"summary") && row.row===(history?n:1) && row.line===offset+n+1 &&
      count(row.offset) && row.offset>0 && count(row.length) && row.length>=2 && row.offset+row.length<=doc.csv.bytes &&
      (!prior || row.offset===prior.offset+prior.length) && sha(row.sha256));
    validateValues(row.values);
    check(Object.keys(row.values).length>0);
    if (history && graph) check((row.values[graph.field] ?? null)===graph.values[n-1]);
  }
}

/** @param {SavedCurve} graph @param {SavedReport} doc @param {SavedExperiment} item @param {string} field */
function verifyCurve(graph,doc,item,field) {
  exact(graph,"format verified sha256 experiment csv_sha256 total field limited n values");
  verifySlice(graph,doc,item);
  check(graph.field===field && graph.total===item.metrics?.history_rows && graph.limited===item.metrics.limited &&
    Array.isArray(graph.values) && graph.values.length===graph.total &&
    graph.values.every(n=>n===null || Number.isFinite(n)) &&
    graph.n>0 && graph.n===graph.values.filter(n=>n!==null).length);
}

/** @type {SavedIndex|null} */
let listing=null;
/** @type {SavedReport|null} */
let report=null;
/** @type {SavedRows|null} */
let rows=null;
/** @type {SavedCurve|null} */
let curve=null;
let cursors=[""],selected=1,start=0,point=1,highlight=0,error="",field="";

function clear() {
  series.close();
  listing=null;
  report=null;
  rows=null;
  curve=null;
  field="";
  start=0;
  point=1;
  highlight=0;
}

/** @param {string} name */
export function choose(name) {
  if (!report?.experiments[selected-1].metrics?.fields.includes(name) || field===name) return false;
  field=name;
  curve=null;
  rows=null;
  start=0;
  point=1;
  highlight=0;
  return true;
}

export function leave() {
  clear();
  document.getElementById("saved-library")?.replaceChildren();
}

/** @param {string} key @param {()=>boolean} current */
async function events(key,current) {
  const preview=await call("tensorboard",{report:key,confirm:null});
  if (!current()) return;
  check(!preview.saved && preview.report_sha256===key && sha(preview.confirm) && sha(preview.index_sha256));
  if (!await eventDialog(preview) || !preview.files || !current()) return;
  const saved=await call("tensorboard",{report:key,confirm:preview.confirm});
  if (!current()) return;
  check(saved.saved && saved.report_sha256===key && saved.confirm===preview.confirm &&
    saved.index_sha256===preview.index_sha256 && saved.files===preview.files &&
    saved.directory==="research/reports/"+key+"/tensorboard");
  await eventDialog(saved);
}

/** @param {string|null} key @param {string} action @param {string} value @param {()=>boolean} current */
export async function read(key,action,value,current) {
  error="";
  try {
    if (key!==null && !sha(key)) throw new LocalError("INVALID_REPORT");
    if (report && report.sha256===key && action.startsWith("saved-series")) {
      await series.act(report,report.experiments[selected-1],action,current);
      return;
    }
    if (report && report.sha256===key && action==="saved-events") {
      await events(key,current);
      return;
    }
    const box=document.getElementById("saved-library");
    if (box) mount(box,html`<p role="status">${key?"正在按原证据重新核验报告…":"正在核对本机文件目录…"}</p>`);
    if (key===null) {
      if (action==="saved-next" && listing?.next) cursors.push(listing.next);
      if (action==="saved-prev" && cursors.length>1) cursors.pop();
      if (action==="saved-first") cursors=[""];
      clear();
      const after=cursors.at(-1) || "";
      const page=await call("report-list",{limit:listSize,...(after?{after}:{})});
      if (!current()) return;
      validateIndex(page,after);
      listing=page;
      return;
    }
    if (!report || report.sha256!==key || !["saved-curve","saved-rows","saved-point"].includes(action)) {
      const next=action==="saved-experiment"?Number(value):report?.sha256===key?selected:1;
      clear();
      const doc=await call("report-show",{report:key});
      if (!current()) return;
      validateReport(doc,key);
      check(count(next,doc.experiments.length) && next>0);
      report=doc;
      selected=next;
      const keys=doc.experiments[next-1].metrics?.fields || [];
      field=["loss","val_loss","accuracy","f1","uar"].find(f=>keys.includes(f)) || keys[0] || "";
      return;
    }
    const doc=report,item=doc.experiments[selected-1];
    const query={report:key,experiment:selected};
    if (action==="saved-curve") {
      check(item.metrics?.fields.includes(value));
      const data=await call("report-curve",{...query,field:value});
      if (!current()) return;
      verifyCurve(data,doc,item,value);
      curve=data;
      field=value;
      rows=null;
      start=0;
      highlight=0;
      point=1;
    } else {
      const target=Number(value);
      check(count(target,rowCount(item)) && target>0);
      const after=Math.floor((target-1)/rowSize)*rowSize;
      const page=await call("report-rows",{...query,after,limit:rowSize});
      if (!current()) return;
      verifyRows(page,doc,item,after,curve);
      rows=page;
      start=after;
      highlight=action==="saved-point"?target:0;
      if (highlight && curve && highlight<=curve.total) point=highlight;
    }
  } catch (err) {
    clear();
    if (err instanceof LocalError && ["SESSION_REQUIRED","PAIRING_DENIED","PAIRING_EXPIRED",
      "BROWSER_CHANGED","BROWSER_STORAGE"].includes(err.code)) throw err;
    error=err instanceof LocalError?err.code:"REPORT_RESPONSE";
  }
}

/** @type {Record<string,string>} */
const problems={
  INVALID_REPORT:"请从私存副本复制报告 JSON 的完整 SHA-256，仅填 64 位小写十六进制字符。",
  REPORT_INDEX_LIMIT:"报告目录超过 4,096 项，无法列出。可用已知摘要直接复核。",
  REPORT_INDEX_UNAVAILABLE:"扫描时目录发生变化或暂时无法读取。请手动重新读取，或按完整摘要复核。",
  REPORT_RESPONSE:"收到的报告、实验或原行信息与本次请求不符。请核对原控制根再读取。",
  REPORT_SERIES_CHANGED:"目录、转换预览或下载内容与已核验的信息不一致，已停止本次转换。请重新复核，勿混用先前下载的文件。",
  REPORT_FILE_CHANGED:"报告文件缺失、内容变化或无法安全读取。请保留现有文件并核对原副本。",
  REPORT_CHANGED:"原报告与可重放的证据不一致，无法确认原始内容。",
  REPORT_HISTORY_UNAVAILABLE:"现有台账无法还原保存时的历史证据。请核对原始台账和审计链。",
  LOCAL_CHECK_FAILED:"本机证据核验未通过。请核对原批准、源码、运行器和已接收的结果。",
  REPORT_LIMIT:"报告超出本机复核或单次响应的大小限制。请保留原始副本。",
  REPORT_NO_DATA:"该列没有可核对的历史数值。请重新打开报告确认原有列。",
  UNKNOWN_EXPERIMENT:"原报告没有该序号的实验。",
  EVENT_CONFLICT:"事件目录存在不同文件。已停止写入，请先核对原事件目录。"
};

/** @param {string} key */
function lookup(key) {
  return html`<form id="saved-search" class="panel pad" autocomplete="off">
    <label>按报告 SHA-256 复核
      <input type="text" name="report" spellcheck="false" autocapitalize="off"
        required pattern="[a-f0-9]{64}" placeholder="64 位小写十六进制摘要" value="${sha(key)?key:""}">
    </label><button type="submit" class="btn primary">复核并打开</button>
  </form>`;
}

/** @param {SavedIndex} page */
function catalogue(page) {
  const index=cursors.length;
  return html`<section class="panel pad" id="saved-catalogue">
    <div class="spread"><h2>本机目录 · ${page.total} 项</h2>
      <div class="actions">${button("saved-first","首页","","small subtle","",index===1)}
        ${button("saved-prev","上一页","back","small","",index===1)}
        <span class="micro">第 ${index} 页</span>${button("saved-next","下一页","arrow","small","",!page.next)}</div>
    </div>
    <p class="micro">按摘要升序，含异常项，另跳过 ${page.skipped} 项。显示实验终态时间（<span data-saved-zone>${zone()}</span>），保存时间和作者未知。</p>
    ${note("目录只检查文件头与文件状态。打开时才用本机台账、源码和片段重放原报告，并逐字节核对 JSON 和 CSV。")}
    ${!page.items.length && empty(index===1?"尚无报告记录":"本页没有记录",
      index===1?"可从已结束的实验或结果对比生成报告。":"目录可能已变化，请返回首页重新读取。","source")}
    <div class="saved-cards">${page.items.map(item=>html`<article data-saved-key="${item.sha256}">
      <div class="spread">
        ${item.state==="FILES_ONLY"?html`<strong>待核验 · ${item.schema?.slice(-2)} · ${item.rows} 行</strong>`:
          html`<strong class="warn">文件异常或不可读</strong>`}
        <a href="#saved-report/${item.sha256}" class="btn small" aria-label="复核并打开报告 ${short(item.sha256,12)}">
          ${icon("arrow")}复核并打开</a>
      </div>
      <code class="saved-digest">${item.sha256}</code>
      ${item.experiments.map(run=>html`<div class="saved-run"><code title="${run.run}">${short(run.run,8)}</code>
        ${status(run.execution)}${time(run.finished_at,true)}</div>`)}
      ${!item.experiments.length && html`<p class="micro">文件缺失、超出目录检查上限或格式异常，可单独尝试复核。</p>`}
    </article>`)}</div>
  </section>`;
}

/** @param {MetricValues} values */
function valuesView(values) {
  return html`<div class="saved-values">${Object.entries(values).map(([k,v])=>html`<span>
    <span class="micro">${k}</span> <code>${String(v)}</code></span>`)}</div>`;
}

/** @param {SavedReport} doc */
function comparison(doc) {
  const c=doc.comparison;
  if (!c) return doc.experiments.length>1?note("原报告未提供对比，保留各项记录。"):null;
  const unknown=doc.experiments.some(e=>!e.environment_sha256);
  return html`<section class="panel pad saved-comparison">
    <h2>原报告对比</h2>
    <p class="micro">实验 1 为对照 · 快照${c.snapshots_match?"相同":"不同"} · 环境指纹${unknown?"部分未提供":c.environments_match?"相同":"不同"}。保持原始单位与顺序，空缺用 — 表示。</p>
    ${doc.legacy && note("旧版按项目同名判断，不能证明来自同一登记。差值仅供追溯旧口径，请另核对数据与划分。","warn")}
    ${c.warnings.map(w=>note(w==="DIFFERENT_REGISTRATION"?"项目同名，登记不同。":
      w==="REGISTRATION_UNKNOWN"?"项目登记无法核验。":explain(w),"warn"))}
    ${c.rows.length?html`<div class="table-wrap" role="region" tabindex="0" aria-label="原报告对比数值">
      <table><thead><tr><th scope="col">原字段</th>
        ${doc.experiments.map(e=>html`<th scope="col">实验 ${e.index} · ${short(e.run,8)}</th>`)}
      </tr></thead><tbody>${c.rows.map(row=>html`<tr>
        <th scope="row">${row.field}${!row.units_known && html`<span class="sub warn">单位待核对</span>`}</th>
        ${row.values.map((v,i)=>html`<td data-experiment="实验 ${i+1}">${v ?? "—"}${!doc.legacy && i>0 && row.deltas &&
          html`<span class="sub">相对首列 ${row.deltas[i]}</span>`}</td>`)}
      </tr>`)}</tbody></table>
    </div>`:note("此报告没有可并排显示的数值。")}
    ${doc.legacy && c.rows.some(r=>r.deltas) && html`<details>
      <summary>查看旧版保存的差值</summary>
      ${c.rows.map(r=>r.deltas && html`<p>${r.field} · ${r.deltas.map((d,i)=>"实验 "+(i+1)+" = "+d).join(" · ")}</p>`)}
    </details>`}
  </section>`;
}

/** @param {SavedExperiment} item */
function source(item) {
  const m=item.metrics;
  return html`<div class="spread">
    <h3>实验 ${item.index} · ${short(item.run,8)} ${status(item.execution)}</h3>
    <div class="actions">
      ${button("saved-series","转换数值序列","down","small")}
      ${link("detail/"+item.run,"切换到当前 Run","arrow","btn small saved-current")}
    </div>
  </div>
  <p class="micro">终态 ${time(item.finished_at,true)} <span data-saved-zone>${zone()}</span> · 退出码 ${item.exit_code ?? "未记录"}
    · 当前 Run 可能已有后续同步。下列内容只取自旧报告。</p>
  <details class="saved-origin"><summary>查看原实验身份与来源</summary>
    <dl>${[["Run",item.run],["Attempt",item.attempt],["计划",item.plan],["来源",item.origin],["快照",item.snapshot],
      ["环境",item.environment_sha256 || "未提供"],[item.runner_version,item.runner_sha256]].map(([k,v])=>html`
        <div><dt>${k}</dt><dd><code>${v}</code></dd></div>`)}
      ${m && html`<div><dt>指标文件 ${m.file_index}</dt><dd><code>${m.sha256}</code></dd></div>`}
    </dl>
    <p>原批准 ${time(item.approved_at,true)} · 启动 ${time(item.started_at,true)}</p>
  </details>
  ${m?html`<div class="saved-measure">
    <div class="spread"><h3>${m.origin==="summary"?"原汇总":"最后一条历史记录"}</h3>
      <span class="micro">${m.format.toUpperCase()} · 文件序号 ${m.file_index} · 历史 ${m.history_rows} 行</span>
    </div>
    ${Object.keys(m.values).length?valuesView(m.values):note("原报告没有可展示的汇总字段。")}
    ${m.limited && note("原报告仅保留最近一段历史，以下序号从保留的第一条算起。","warn")}
    ${m.warnings.map(w=>note(explain(w),"warn"))}
  </div>`:note("该实验在原报告中没有核验指标。后续同步的结果不会填入旧报告。","warn")}`;
}

const width=900,top=12,bottom=194,left=8,right=width-left;
/** @param {number} ordinal @param {number} total */
const x=(ordinal,total)=>total===1?width/2:left+(ordinal-1)/(total-1)*(right-left);
/** @param {SavedCurve} data */
function description(data) {
  return "历史 "+point+" · "+data.field+" = "+(data.values[point-1] ?? "缺值");
}

/** @param {SavedCurve} data */
function chart(data) {
  const values=data.values.flatMap(v=>v===null?[]:[v]);
  const min=Math.min(...values),max=Math.max(...values);
  const span=max-min;
  let connected=false;
  const path=[];
  for (const [i,value] of data.values.entries()) {
    if (value===null) { connected=false;continue; }
    const y=span===0?(top+bottom)/2:bottom-(value-min)/span*(bottom-top);
    const pos=x(i+1,data.total)+","+y;
    // A zero-length round-capped subpath makes isolated measurements visible.
    path.push((connected?"L":"M")+pos+"L"+pos);
    connected=true;
  }
  const marker=x(point,data.total);
  return html`<div id="saved-plot">
    <div class="spread"><strong id="saved-reading" aria-live="polite">${description(data)}</strong>
      <span class="micro">有值 ${data.n} / ${data.total} · 缺 ${data.total-data.n}</span></div>
    <span class="saved-bound">${max}</span>
    <svg id="saved-graph" viewBox="0 0 ${width} 206" preserveAspectRatio="none" tabindex="0"
      role="slider" aria-label="按历史记录序号核对 ${data.field}" aria-valuemin="1"
      aria-valuemax="${data.total}" aria-valuenow="${point}" aria-valuetext="${description(data)}"
      aria-describedby="saved-keys">
      ${[top,103,bottom].map(y=>html`<line x1="${left}" y1="${y}" x2="${right}" y2="${y}"/>`)}
      <path d="${path.join(" ")}" fill="none" vector-effect="non-scaling-stroke"/>
      <line id="saved-marker" x1="${marker}" y1="1" x2="${marker}" y2="205" vector-effect="non-scaling-stroke"/>
    </svg>
    <div class="spread"><span class="saved-bound">${min}</span>
      <span class="micro">历史记录序号 1 至 ${data.total}</span></div>
    <p id="saved-keys" class="micro">缺值处断开，不含汇总行。点击图中位置查原行，或用方向键、Home、End 逐条定位后按 Enter。</p>
  </div>`;
}

/** @param {MouseEvent|KeyboardEvent} event @returns {number|null} */
export function inspect(event) {
  const svg=document.getElementById("saved-graph");
  if (!curve || !svg || !(event.target instanceof Element) || !svg.contains(event.target)) return null;
  if (event instanceof MouseEvent) {
    const box=svg.getBoundingClientRect();
    const scaled=((event.clientX-box.left)/box.width*width-left)/(right-left);
    return Math.min(curve.total,Math.max(1,1+Math.round(scaled*(curve.total-1))));
  }
  if (event.key==="Enter" || event.key===" ") { event.preventDefault();return point; }
  const next=event.key==="Home"?1:event.key==="End"?curve.total:
    event.key==="ArrowLeft" || event.key==="ArrowDown"?point-1:
    event.key==="ArrowRight" || event.key==="ArrowUp"?point+1:null;
  if (next===null) return null;
  event.preventDefault();
  point=Math.max(1,Math.min(next,curve.total));
  const marker=document.getElementById("saved-marker");
  for (const key of ["x1","x2"]) marker?.setAttribute(key,String(x(point,curve.total)));
  const label=description(curve);
  svg.setAttribute("aria-valuenow",String(point));
  svg.setAttribute("aria-valuetext",label);
  const target=document.getElementById("saved-reading");
  if (target) target.textContent=label;
  const input=document.getElementById("saved-number");
  if (input instanceof HTMLInputElement) input.value=String(point);
  return null;
}

/** @param {SavedExperiment} item */
function controls(item) {
  const count=rowCount(item);
  if (!count) return null;
  const columns=item.metrics?.fields || [];
  return html`<section class="panel pad saved-history" id="saved-history" tabindex="-1">
    <div class="spread"><h2>历史与原行</h2>
      <span class="micro">每次读取都重新核验 · 仅使用本机记录</span></div>
    <div class="saved-actions">
      ${columns.length?html`<form id="saved-column">
        <label>历史数值列<select name="field">${columns.map(f=>option(f,f,field))}</select></label>
        <button type="submit" class="btn primary">读取曲线</button>
      </form>`:html`<p>原报告没有历史数值列。</p>`}
      <form id="saved-jump">
        <label>第几条（1–${count}）<input id="saved-number" type="number" required name="row"
          min="1" max="${count}" step="1" value="${highlight || point}"></label>
        <button type="submit" class="btn">核对原行</button>
      </form>
    </div>
    ${curve && chart(curve)}
    ${!rows && html`<div class="actions">
      ${button("saved-rows","浏览原行","list","small","1")}
      ${count>1 && button("saved-point",item.metrics?.origin==="summary"?"核对汇总行":"核对最后一条","","small",String(count))}
    </div>`}
  </section>`;
}

/** @param {SavedRows} page */
function records(page) {
  return html`<section class="panel pad" id="saved-rows" tabindex="-1">
    <div class="spread"><h2>原行 · ${start+1}–${start+page.items.length} / ${page.total}</h2>
      <div class="actions">
        ${button("saved-rows","上一页","back","small",String(start),!start)}
        ${button("saved-rows","下一页","arrow","small",String((page.next ?? 0)+1),page.next===null)}
      </div>
    </div>
    <p class="micro">按原 CSV 排列，表头为第 1 行。偏移从 0 字节起，长度和行 SHA-256 含 CRLF 行尾。</p>
    ${page.items.map((row,i)=>html`<article id="saved-row-${start+i+1}" tabindex="-1"
      class="saved-row ${start+i+1===highlight?"saved-focus":""}">
      <div><strong>${row.section==="summary"?"汇总":"历史"} ${row.row}</strong>
        <span class="sub">CSV 第 ${row.line} 行</span></div>
      <div>${valuesView(row.values)}
        <details ${start+i+1===highlight?"open":""}>
          <summary>偏移 ${row.offset} B · 长度 ${row.length} B · 行摘要</summary>
          <code class="saved-digest">${row.sha256}</code>
        </details>
      </div>
    </article>`)}
    ${curve && button("saved-back","返回曲线","back","small")}
  </section>`;
}

/** @param {SavedReport} doc */
function contents(doc) {
  const item=doc.experiments[selected-1];
  return html`<section class="panel pad">
    <div class="spread">
      <h2 class="good">原件与历史证据已核验 · ${doc.schema.slice(-2)}</h2>
      ${doc.csv.rows>0 && button("saved-events","预览 TensorBoard 导出","chart","small")}
    </div>
    <div class="saved-identity">
      <span>报告 · SHA-256</span><code class="saved-digest">${doc.sha256}</code>
      <span>CSV · SHA-256</span><code class="saved-digest">${doc.csv.sha256}</code>
    </div>
    <p class="micro">${doc.experiments.length} 项实验 · CSV ${doc.csv.rows} 行 · ${doc.csv.bytes} B。
      可按实验另存数值序列，或确认后导出整份报告的事件文件。原报告保持不变。</p>
  </section>
  <section class="panel pad" id="saved-experiment" tabindex="-1">
    <div class="actions" role="group" aria-label="按原报告序号切换实验">
      ${doc.experiments.map(e=>html`<button type="button" class="btn small ${selected===e.index?"primary":""}"
        aria-pressed="${String(selected===e.index)}" data-action="saved-experiment" data-value="${e.index}">
        实验 ${e.index} · ${short(e.run,8)}</button>`)}
    </div>
    ${source(item)}
  </section>
  ${series.content()}${controls(item)}${rows && records(rows)}${comparison(doc)}`;
}

/** @param {string|null} key */
export function content(key) {
  return html`<div id="saved-library">
    ${(key===null || error) && lookup(key || "")}
    ${error?html`<section class="panel pad" id="saved-error" role="alert" tabindex="-1">
      <h2>${key===null?"目录读取失败":"复核或操作未完成"}</h2>
      ${note((problems[error] || explain(error))+" · "+error,"bad")}
      ${key!==null && html`<p>请使用创建报告时的原研究控制根，并保持当时的路径写法。不要重建控制根、重新提交实验或用后来的结果补旧报告。</p>`}
      ${button("reload","重新读取","refresh","small")}
      ${key===null && cursors.length>1 && button("saved-first","返回首页","back","small")}
    </section>`:report?contents(report):listing?catalogue(listing):null}
    <p class="micro">请私下保管原始 JSON 与 CSV。复查还需要原台账、源码、归档、审计链和片段证据。摘要不证明作者或保存时间。</p>
  </div>`;
}

/** @param {string} action */
export function focus(action) {
  if (!error && action.startsWith("saved-series")) return series.focus();
  const id=error?"saved-error":action==="saved-curve"?"saved-graph":
    action==="saved-rows"?"saved-rows":action==="saved-point"?"saved-row-"+highlight:
    action==="saved-experiment"?"saved-experiment":"main";
  const target=document.getElementById(id);
  target?.focus({preventScroll:true});
  if (id==="main") window.scrollTo(0,0);
  else target?.scrollIntoView({block:action==="saved-point" || action==="saved-curve"?"center":"start"});
}
