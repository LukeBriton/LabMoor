// This service alone converts verified history. Keep the reviewed input and both files bound to it.
import {call,LocalError,reportSeriesPreview} from "./api.js";
import {button,explain,html,note,option,short} from "./common.js";

const format="research-report-series-1";
const axes=["step","epoch","iteration"];
/** @type {Record<ReportSplit,string>} */
const names={train:"训练 · train",val:"验证 · val",test:"测试 · test",recorded:"按原行 · recorded"};
/** @type {Record<string,string>} */
const generic={loss:"loss",accuracy:"accuracy",acc:"accuracy",f1:"f1",uar:"uar",lr:"lr",
  learning_rate:"lr",elapsed_seconds:"elapsed_s",samples:"samples"};
const fixed=/^(train|val|validation|test)_(loss|accuracy)$/;

/** @param {unknown} ok @param {string} [code] */
function check(ok,code="REPORT_SERIES_CHANGED") {
  if (!ok) throw new LocalError(code);
}

/** @param {object} value @param {string} fields */
function exact(value,fields) {
  const keys=fields.split(" ");
  check(value && typeof value==="object" && !Array.isArray(value) &&
    Object.keys(value).length===keys.length && keys.every(key=>Object.hasOwn(value,key)));
}

/** @param {string} value */
const sha=value=>typeof value==="string" && /^[a-f0-9]{64}$/.test(value);
/** @param {number} value @param {number} [max] */
const natural=(value,max=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(value) && value>=0 && value<=max;
/** @param {string[]} values @param {string[]} expected */
const same=(values,expected)=>Array.isArray(values) && values.length===expected.length &&
  expected.every((value,i)=>value===values[i]);
/** @param {string[]} values @param {string[]} expected */
const members=(values,expected)=>Array.isArray(values) && values.length===expected.length &&
  expected.every(value=>values.includes(value));

/** @param {ReportSeriesCatalog} data @param {string} report @param {SavedExperiment} item */
function validateCatalog(data,report,item) {
  exact(data,"format report experiment rows limited warnings axes fields");
  const m=item.metrics,fields=m?.fields ?? [];
  check(data.format===format && data.report===report && data.experiment===item.index &&
    data.rows===(m?.history_rows ?? 0) && data.limited===(m?.limited ?? false) &&
    same(data.warnings,m?.warnings ?? []) && members(data.axes,fields.filter(f=>axes.includes(f))) &&
    Array.isArray(data.fields));
  const expected=fields.filter(f=>Object.hasOwn(generic,f) || fixed.test(f));
  for (const entry of data.fields) {
    exact(entry,"field metric splits n");
    const {field,metric,splits,n}=entry;
    check(expected.includes(field) && natural(n,data.rows) && n>0);
    const match=fixed.exec(field);
    if (match) check(metric===match[2] && same(splits,[match[1]==="validation"?"val":match[1]]));
    else check(metric===generic[field] && members(splits,Object.keys(names)));
  }
  check(members(data.fields.map(f=>f.field),expected));
}

/** @param {Uint8Array} bytes */
async function digest(bytes) {
  const raw=await crypto.subtle.digest("SHA-256",Uint8Array.from(bytes));
  return Array.from(new Uint8Array(raw),b=>b.toString(16).padStart(2,"0")).join("");
}

/** @param {ReportSeriesPreview} p @param {ReportSeriesCatalog} catalog */
function validateSummary(p,catalog) {
  const {summary,used_rows:used,source_rows:rows,skipped_rows:skipped}=p;
  exact(summary,"rows groups");
  check(rows===catalog.rows && natural(used,rows) && used>0 && skipped===rows-used &&
    natural(summary.rows,3*used) && summary.rows>=used && Array.isArray(summary.groups) &&
    summary.groups.length>=1 && summary.groups.length<=3);
  const counts=p.columns.map(()=>0),splits=new Set();
  let total=0;
  for (const group of summary.groups) {
    exact(group,"segment split rows first_step last_step metrics");
    const {split,first_step:first,last_step:last,metrics}=group;
    check(group.segment===0 && ["train","val","test"].includes(split) && !splits.has(split) &&
      natural(group.rows,used) && group.rows>0 && natural(first) && natural(last) &&
      last-first>=group.rows-1 && (group.rows>1 || last===first) &&
      metrics && typeof metrics==="object" && !Array.isArray(metrics) && Object.keys(metrics).length>0);
    splits.add(split);
    total+=group.rows;
    for (const [key,stat] of Object.entries(metrics)) {
      const i=p.columns.findIndex(c=>c.metric===key && (c.split==="recorded" || c.split===split));
      exact(stat,"n missing min max");
      check(i>=0 && natural(stat.n,group.rows) && stat.n>0 && stat.missing===group.rows-stat.n &&
        Number.isFinite(stat.min) && Number.isFinite(stat.max) && stat.min>=0 && stat.min<=stat.max);
      counts[i]+=stat.n;
    }
  }
  check(total===summary.rows && p.columns.every((c,i)=>counts[i]===catalog.fields.find(f=>f.field===c.field)?.n));
}

/** @param {ReportSeriesInput} input @param {ReportSeriesCatalog} catalog */
async function preview(input,catalog) {
  const {value:p,raw}=await reportSeriesPreview(input);
  exact(p,"format report experiment axis columns limited warnings source_rows used_rows skipped_rows summary output index digest");
  check(p.format===format && p.report===input.report && p.experiment===input.experiment && p.axis===input.axis &&
    p.limited===catalog.limited && same(p.warnings,catalog.warnings) && sha(p.digest) &&
    Array.isArray(p.columns) && p.columns.length===input.columns.length);
  for (const [i,c] of p.columns.entries()) {
    exact(c,"field split metric");
    check(c.field===input.columns[i].field && c.split===input.columns[i].split &&
      c.metric===catalog.fields.find(f=>f.field===c.field)?.metric);
  }
  validateSummary(p,catalog);
  for (const file of [p.output,p.index]) {
    exact(file,"file bytes sha256");
    check(sha(file.sha256) && natural(file.bytes,file===p.output?1048576:2097152) && file.bytes>0);
  }
  check(p.output.file==="measurements.jsonl" && p.index.file==="provenance.json" && raw.length<=120*1024);
  // Only extrema can carry Python float tokens. Hash the exact bytes, including 1.0 and 1e-08.
  const normalized=raw.replace(/("(?:max|min)":)([-+.eE0-9]+)/g,(_,key,n)=>key+String(Number(n)));
  const canonical=JSON.stringify(p,(_,v)=>v && typeof v==="object" && !Array.isArray(v)?
    Object.fromEntries(Object.keys(v).sort().map(key=>[key,v[key]])):v);
  const stamp=',"digest":"'+p.digest+'"';
  check(normalized===canonical && raw.includes(stamp) &&
    p.digest===await digest(new TextEncoder().encode(raw.replace(stamp,""))));
  return p;
}

/** @typedef {{input:ReportSeriesInput,preview:ReportSeriesPreview}} Review */
/** @typedef {{catalog:ReportSeriesCatalog,run:string,other:string[],axis:string,splits:string[],allow:boolean,
 *   review:Review|null,error:string,message:string,edited:string}} Session */
/** @type {Session|null} */
let session=null;
let revision=0;

export function close() {
  revision++;
  session=null;
}

/** @param {HTMLFormElement} form @param {string} name */
export function edit(form,name) {
  if (!session) return;
  revision++;
  const reviewed=Boolean(session.review);
  const values=new FormData(form);
  session.axis=String(values.get("axis") ?? "");
  session.splits=session.catalog.fields.map((_,i)=>String(values.get("split-"+i) ?? ""));
  session.allow=values.has("limited");
  session.review=null;
  session.error="";
  session.message="";
  session.edited=name;
  for (const id of ["report-series-error","report-series-review"]) document.getElementById(id)?.remove();
  status(reviewed?"映射已修改，请重新预览。":"");
}

/** @param {string} message */
function status(message) {
  const target=document.getElementById("report-series-progress") || document.getElementById("report-series-status");
  if (target) target.textContent=message;
}

/** @param {Session} s @returns {ReportSeriesInput} */
function request(s) {
  const {catalog,allow}=s;
  const axis=/** @type {ReportAxis} */ (s.axis);
  check(catalog.axes.includes(axis),"REPORT_SERIES_AXIS");
  check(allow===catalog.limited,"REPORT_SERIES_LIMITED");
  /** @type {ReportSeriesColumn[]} */
  const columns=[];
  const targets=new Set();
  for (const [i,f] of catalog.fields.entries()) {
    if (!s.splits[i]) continue;
    const split=/** @type {ReportSplit} */ (s.splits[i]);
    check(f.splits.includes(split),"REPORT_SERIES_MAPPING");
    for (const key of split==="recorded"?["train","val","test"]:[split]) {
      const target=key+"."+f.metric;
      check(!targets.has(target),"REPORT_SERIES_DUPLICATE");
      targets.add(target);
    }
    columns.push({field:f.field,split});
  }
  check(columns.length>0 && columns.length<=8,"REPORT_SERIES_MAPPING");
  return {report:catalog.report,experiment:catalog.experiment,axis,columns,allow_limited:allow};
}

/** @param {Review} review @param {ReportSeriesPart["part"]} part @param {()=>boolean} current */
async function download(review,part,current) {
  const {input,preview:p}=review,file=p[part],all=new Uint8Array(file.bytes);
  let offset=0;
  while (current() && offset<file.bytes) {
    status("正在核验 "+file.file+" · "+offset+" / "+file.bytes+" B");
    const data=await call("report-series-read",{...input,digest:p.digest,part,offset});
    if (!current()) return;
    exact(data,"format digest part offset bytes sha256 data next");
    const end=Math.min(offset+49152,file.bytes);
    check(data.format===format && data.digest===p.digest && data.part===part && data.offset===offset &&
      data.bytes===file.bytes && data.sha256===file.sha256 && data.next===(end===file.bytes?null:end) &&
      typeof data.data==="string" && data.data.length===4*Math.ceil((end-offset)/3));
    let raw="";
    try { raw=atob(data.data); }
    catch { throw new LocalError("REPORT_SERIES_CHANGED"); }
    check(raw.length===end-offset && btoa(raw)===data.data);
    for (let i=0;i<raw.length;i++) all[offset+i]=raw.charCodeAt(i);
    offset=end;
    if (offset<file.bytes) await new Promise(resolve=>setTimeout(resolve,16));
  }
  if (!current()) return;
  check(await digest(all)===file.sha256);
  if (!current()) return;
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([all],{type:"application/octet-stream"}));
  a.download=file.file;
  try { a.click(); }
  finally { setTimeout(()=>URL.revokeObjectURL(a.href),30000); }
}

/** @type {Record<string,string>} */
const issues={
  REPORT_SERIES_MAPPING:"请为 1 至 8 个不同的原字段选择允许的分区。",
  REPORT_SERIES_DUPLICATE:"同一分区内不能重复映射到同一指标。按原行会占用这个指标的所有分区。",
  REPORT_SERIES_SPLIT:"原行分区缺失、冲突或与选择不符。请核对 split 与 part。eval 只能明确指定验证或测试。",
  REPORT_SERIES_AXIS:"含入选数值的每行都需要横轴。请选择非负整数步，最大为 2⁵³ − 1。",
  REPORT_SERIES_LIMITED:"历史已截断，需确认接受不完整记录才能继续。",
  REPORT_LIMIT:"导出超限。数值文件最多 1 MiB，来源索引最多 2 MiB。请减少映射列再核对。",
  REPORT_NO_DATA:"所选列没有可用的历史数值。请核对原行。",
  SERIES_ORDER:"每个分区内步数须严格递增，样本数和用时不能倒退。请核对原行及横轴。",
  SERIES_NUMBER:"请核对数值范围。准确率、F1 和 UAR 应为 0 至 1，学习率应大于 0，样本数须为非负整数。",
  SERIES_LIMIT:"数值序列超出文件、行数或单行大小限制。请减少映射列再核对。",
  SERIES_EMPTY:"没有可输出的测量行。请核对原报告。"
};

/** @param {SavedReport} doc @param {SavedExperiment} item @param {string} action @param {()=>boolean} current */
export async function act(doc,item,action,current) {
  const at=++revision;
  const active=()=>at===revision && current();
  try {
    if (action==="saved-series") {
      if (session) return;
      const catalog=await call("report-series",{report:doc.sha256,experiment:item.index});
      if (!active()) return;
      validateCatalog(catalog,doc.sha256,item);
      const other=(item.metrics?.fields ?? []).filter(f=>!axes.includes(f) && !catalog.fields.some(c=>c.field===f));
      session={catalog,run:item.run,other,axis:"",splits:catalog.fields.map(()=>""),allow:false,review:null,
        error:"",message:"",edited:""};
      return;
    }
    const s=session;
    if (!s || s.catalog.report!==doc.sha256 || s.catalog.experiment!==item.index) return;
    s.edited="";
    s.error="";
    s.message="";
    if (action==="saved-series-preview") {
      s.review=null;
      document.getElementById("report-series-error")?.remove();
      document.getElementById("report-series-review")?.remove();
      status("正在复核原件、映射和输出摘要…");
      const input=request(s);
      const value=await preview(input,s.catalog);
      if (active()) s.review={input,preview:value};
    } else if (s.review && (action==="saved-series-output" || action==="saved-series-index")) {
      const part=action==="saved-series-output"?"output":"index";
      const review=s.review;
      document.getElementById("report-series-message")?.remove();
      check(JSON.stringify(review.input)===JSON.stringify(request(s)));
      await download(review,part,active);
      if (active()) s.message="已核验并发起 "+review.preview[part].file+" 下载，请检查实际文件名和保存位置。";
    }
  } catch (err) {
    if (!(err instanceof LocalError)) throw new LocalError("REPORT_SERIES_CHANGED");
    if (["SESSION_REQUIRED","PAIRING_DENIED","PAIRING_EXPIRED","BROWSER_CHANGED","BROWSER_STORAGE"].includes(err.code)) throw err;
    if (!active()) return;
    if (!session || !Object.hasOwn(issues,err.code)) throw err;
    session.review=null;
    session.error=err.code;
  }
}

/** @param {ReportSeriesCatalog|ReportSeriesPreview} data */
function alerts(data) {
  return html`${data.limited && note("原历史已截断。转换仅覆盖保留的部分，无法恢复更早的测量。","warn")}
    ${data.warnings.map(w=>note(explain(w)+" · "+w,"warn"))}`;
}

/** @param {ReportSeriesPreview} p @param {ReportSeriesPart["part"]} part */
function fileCard(p,part) {
  const file=p[part];
  return html`<article>
    <div class="spread"><strong>${part==="output"?"数值序列":"来源与原行索引"}</strong>
      <span class="micro">${file.bytes} B</span></div>
    <code>${file.file}</code><code class="saved-digest">${file.sha256}</code>
    ${button("saved-series-"+part,part==="output"?"下载数值 JSONL":"下载来源索引","down","small")}
  </article>`;
}

/** @param {ReportSeriesPreview} p @param {string} message */
function reviewed(p,message) {
  const columns=p.columns.map(c=>" --column "+c.field+"="+c.split).join("");
  return html`<section id="report-series-review" tabindex="-1" aria-labelledby="report-series-heading">
    <div class="spread"><h3 id="report-series-heading">转换预览 · 实验 ${p.experiment}</h3>
      <strong class="good">已核验预览摘要</strong></div>
    <p>原历史 ${p.source_rows} 行 · 使用 ${p.used_rows} 行 · 因所选列无值跳过 ${p.skipped_rows} 行
      · 按分区输出 <strong>${p.summary.rows} 行</strong></p>
    ${alerts(p)}
    <div class="saved-values">
      <span><code>${p.axis} → step</code></span>
      ${p.columns.map(c=>html`<span><code>${c.field} → ${c.split}.${c.metric}</code></span>`)}
    </div>
    ${p.summary.groups.map(group=>html`<div class="saved-measure">
      <div class="spread"><strong>${names[group.split]}</strong>
        <span>${group.rows} 行 · 步 ${group.first_step} 至 ${group.last_step}</span></div>
      ${Object.entries(group.metrics).map(([metric,v])=>html`<div class="spread">
        <code>${metric} · ${v.min} 至 ${v.max}</code><span class="micro">有值 ${v.n} · 缺 ${v.missing}</span></div>`)}
    </div>`)}
    <p class="micro">预览 SHA-256</p><code class="saved-digest">${p.digest}</code>
    <p>请核对分区和步数。将两份文件按原名保存在同一个全新私有目录，留意浏览器自动改名。下列摘要均为整份文件的 SHA-256。</p>
    <div class="saved-cards">${fileCard(p,"output")}${fileCard(p,"index")}</div>
    <div id="report-series-progress" role="status"></div>
    ${message && html`<p role="status" tabindex="-1" id="report-series-message" class="good">${message}</p>`}
    <details><summary>从原研究根复核两份下载</summary>
      <p>把 ROOT 换成创建报告时的研究控制根，DIR 换成根外只含这两份原名文件的目录。保留原路径写法和所有映射。请选用私有位置，确保文件、目录和上一级目录仅本人可访问。</p>
      <code class="saved-digest">labmoor --home "ROOT" research report-series --report ${p.report} --experiment ${p.experiment} --axis ${p.axis}${columns}${p.limited?" --allow-limited":""} --expect ${p.digest} --check "DIR"</code>
    </details>
    <p class="micro">来源索引记录实验身份、原行号、偏移和摘要，请与原报告私存。若需比较，仅在独立的本机 CPU 工作台中另行预检并批准导入 measurements.jsonl。这里不会自动导入。</p>
  </section>`;
}

/** @param {Session} s */
function editor(s) {
  const c=s.catalog;
  if (!c.rows || !c.axes.length || !c.fields.length) return note(!c.rows?"没有历史行，汇总值不能代替历史。":
    !c.axes.length?"缺少 step、epoch 或 iteration。历史序号不能代替横轴。":"没有支持转换的历史指标列。","warn");
  return html`<form id="report-series-form" autocomplete="off">
    <div class="report-series-axis">
      <label>输出步数的原横轴<select name="axis" required>
        ${option("","请选择横轴",s.axis)}${c.axes.map(a=>option(a,a,s.axis))}</select></label>
      <p class="micro">所选行必须有非负整数步，同一分区严格递增。保留原顺序，不补值、不推断重启。</p>
    </div>
    <p><strong>选择 1 至 8 个指标的目标分区</strong></p>
    <div class="report-series-fields">
      ${c.fields.map((f,i)=>html`<label>
        <span><code>${f.field} → ${f.metric}</code> <span class="sub">有值 ${f.n} / ${c.rows} 行</span></span>
        <select name="split-${i}" aria-label="${f.field} 的目标分区">
          ${option("","不使用",s.splits[i])}${f.splits.map(k=>option(k,names[k],s.splits[i]))}
        </select>
      </label>`)}
    </div>
    <p class="micro">按原行需逐行提供明确的 split 或 part。eval 只能明确指定验证或测试。列名已指定分区时只提供对应选项。准确率、F1 和 UAR 使用 0 至 1 的比例，不自动换算百分数。</p>
    ${c.limited && html`<label class="check warn"><input type="checkbox" name="limited" required ${s.allow?"checked":""}>
      我确认仅转换原报告保留的不完整历史</label>`}
    <div class="actions">
      <button type="submit" class="btn primary">预览转换</button>
      <span id="report-series-status" class="micro" role="status"></span>
    </div>
  </form>`;
}

export function content() {
  if (!session) return null;
  const s=session,c=s.catalog;
  return html`<section id="report-series" class="panel pad" tabindex="-1" aria-labelledby="report-series-title">
    <div class="spread"><h2 id="report-series-title">转换数值序列 · 实验 ${c.experiment}</h2>
      ${button("saved-series-close","关闭转换","back","small")}</div>
    <p class="micro">Run ${short(s.run,8)} · 仅转换本实验的 ${c.rows} 条历史。排除汇总、未选列和其他实验。
      ${s.other.length>0 && "不支持的数值列有 "+s.other.join("、")+"。"}</p>
    ${alerts(c)}
    ${editor(s)}
    ${s.error && html`<div role="alert" tabindex="-1" id="report-series-error">${note(issues[s.error]+" · "+s.error,"bad")}</div>`}
    ${s.review && reviewed(s.review.preview,s.message)}
  </section>`;
}

export function focus() {
  const s=session;
  const target=!s?document.querySelector('[data-action="saved-series"]'):
    s.edited?document.getElementById("report-series-form")?.querySelector('[name="'+CSS.escape(s.edited)+'"]'):
    document.getElementById(s.error?"report-series-error":s.message?"report-series-message":
      s.review?"report-series-review":"report-series");
  if (!(target instanceof HTMLElement)) return;
  target.focus({preventScroll:true});
  target.scrollIntoView({block:!s || s.edited || s.message || s.error?"nearest":"start"});
}
