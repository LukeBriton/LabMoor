// All alignment, sampling and numerical summaries come from the operator API.
import {control,LocalError} from "./api.js";
import {button,byId,hash,html,icon,link,mount,note,option,pairRow,short} from "./common.js";
import {open} from "./dialogs.js";

export const errors={
  COMPARISON_SAME_SOURCE:"基线与候选不能指向同一文件的同一片段。请另选文件或片段。",
  COMPARISON_REVIEW_REQUIRED:"请重新核对两个来源和步号含义，再读取比较结果。",
  COMPARISON_CHANGED:"本次读取与确认的来源或比较摘要不一致。请刷新并重新核对。",
  COMPARISON_EXPORT_LIMIT:"比较导出已达本机目录数量或容量上限。请核对私有根中的 comparisons 目录。"
};
const labels={baseline:"基线",candidate:"候选",delta:"差值"};
const splits={train:"训练",val:"验证",test:"测试"};
const names={loss:"损失",accuracy:"准确率",f1:"F1",uar:"UAR",lr:"学习率",
  epoch:"轮次",samples:"样本数",elapsed_s:"耗时（秒）"};
const metrics=/** @type {SeriesMetric[]} */(Object.keys(names));
const limits=[1,20,50,100];
const sha=/^[a-f0-9]{64}$/;
/** @typedef {{item:SeriesItem;groups:SeriesGroup[];segment:number}} Picked */
/** @type {SeriesItem[]} */
let library=[];
/** @type {Picked|null} */
let baseline=null;
/** @type {Picked|null} */
let candidate=null;
/** @type {SeriesSplit} */
let split="val";
/** @type {SeriesMetric} */
let metric="loss";
/** @type {AlignPage|null} */
let result=null;
/** @type {AlignCursor[]} */
let cursors=[{}];
let marker=0,limit=20;
/** @type {AlignExport|null} */
let receipt=null;
// An unconfirmed publication must remain visible after a manual re-read.
let pending="";

/** @param {unknown} valid */
function check(valid) {
  if (!valid) throw new LocalError("COMPARISON_CHANGED");
}

/** @param {SeriesItem} item @param {number} [wanted] */
async function choose(item,wanted) {
  const {series,summary}=await control("series-info",{series:item.id});
  if (!summary || !summary.groups.length || series.state!=="READY" || series.id!==item.id ||
      series.sha256!==item.sha256 || series.receipt!==item.receipt || !sha.test(series.receipt || "") ||
      series.rows!==item.rows || summary.rows!==series.rows || item.label!==series.label ||
      item.format!==series.format) throw new LocalError("SERIES_CHANGED");
  const groups=summary.groups;
  const group=groups.find(g=>g.segment===wanted) ||
    groups.find(g=>g.split===split && g.metrics[metric]) || groups[0];
  return {item:series,groups,segment:group.segment};
}

/** @param {Picked} source @param {SeriesSplit} key */
const group=(source,key)=>source.groups.find(g=>g.segment===source.segment && g.split===key);

/** @param {Picked} left @param {SeriesSplit} key */
function common(left,key) {
  const a=group(left,key);
  const b=candidate && group(candidate,key);
  return metrics.filter(k=>a?.metrics[k] && (!candidate || b?.metrics[k]));
}

/** @param {Picked} left */
function choices(left) {
  return left.groups.filter(g=>g.segment===left.segment && common(left,g.split).length).map(g=>g.split);
}

function reset() {
  result=null;
  cursors=[{}];
  if (!baseline) return;
  const keys=choices(baseline);
  if (keys.length && !keys.includes(split)) split=keys[0];
  const fields=common(baseline,split);
  if (fields.length && !fields.includes(metric)) metric=fields[0];
}

/** @param {string} id @param {SeriesCurve|null} curve @param {boolean} navigate */
export async function read(id,curve,navigate) {
  // Catalogue is bounded to 128 records. Read summary data only for chosen sources.
  const pageSize=20;
  /** @type {SeriesItem[]} */
  const items=[];
  let before=0;
  for (let i=0;i<7;i++) {
    const page=await control("series-list",{limit:pageSize,...(before?{before}:{})});
    check(page.items.length<=pageSize);
    items.push(...page.items);
    if (page.next===null) break;
    check(i<6 && Number.isSafeInteger(page.next) && page.next>0 && (!before || page.next<before));
    before=page.next;
  }
  check(items.length<=128 && new Set(items.map(t=>t.id)).size===items.length);
  library=items.filter(item=>item.state==="READY");
  const primary=library.find(t=>t.id===(navigate?id:baseline?.item.id ?? id));
  const secondary=navigate?null:library.find(t=>t.id===candidate?.item.id);
  if (navigate && curve) { split=curve.split;metric=curve.metric; }
  const a=primary?await choose(primary,navigate?curve?.segment:baseline?.segment):null;
  const b=secondary?await choose(secondary,candidate?.segment):null;
  baseline=a;
  candidate=b;
  reset();
}

/** @param {Picked} left */
function problem(left) {
  if (!candidate) return library.length===1 && new Set(left.groups.map(g=>g.segment)).size===1?
    "还需要一份已就绪文件，或同一文件内的另一片段。":"请选择候选文件。也可比较同一文件的不同片段。";
  if (candidate.item.id===left.item.id && candidate.segment===left.segment) return errors.COMPARISON_SAME_SOURCE;
  return common(left,split).includes(metric)?"":"两个片段没有相同拆分下的共同指标，请调整片段或来源。";
}

function input() {
  if (!baseline || !candidate || problem(baseline)) throw new LocalError("SERIES_NO_DATA");
  return {baseline:baseline.item.id,baseline_segment:baseline.segment,
    candidate:candidate.item.id,candidate_segment:candidate.segment,split,metric};
}

/** @param {AlignSide} side @param {Picked|null} source */
function picker(side,source) {
  const id=source?.item.id ?? "";
  const segments=[...new Set(source?.groups.map(g=>g.segment))];
  return html`<div class="align-source">
    <label><span class="align-${side}">${labels[side]}文件</span>
      <select id="align-${side}">
        ${side==="candidate" && option("","选择已就绪的指标文件",id)}
        ${library.map(t=>option(t.id,t.label+" · "+short(t.id,8)+" · "+t.format.toUpperCase(),id))}
      </select>
    </label>
    <label>${labels[side]}片段<select id="align-${side}-segment" ${!source?"disabled":""}>
      ${segments.map(n=>option(String(n),String(n),String(source?.segment)))}
    </select></label>
  </div>`;
}

/** @param {Picked} left */
function filters(left) {
  const issue=problem(left);
  const keys=choices(left);
  return html`<section class="panel pad align-form" id="align-select">
    <div class="spread"><h2>选择两条曲线</h2>
      <span class="micro">${library.length} 份已就绪 · 仅限本机操作员</span></div>
    <div class="align-grid">${picker("baseline",left)}${picker("candidate",candidate)}</div>
    <div class="align-fields">
      <label>共同拆分<select id="align-split" ${!keys.length?"disabled":""}>
        ${keys.map(s=>option(s,splits[s]+" · "+s,split))}</select></label>
      <label>共同指标<select id="align-metric" ${!keys.length?"disabled":""}>
        ${common(left,split).map(k=>option(k,names[k]+" · "+k,metric))}</select></label>
      ${button("align-preview","核对来源","compare","primary","",!!issue)}
    </div>
    <p class="micro" role="status">${issue || "按原始 step 对齐。仅列出两边都有值的指标，差值为候选减基线。"}</p>
  </section>`;
}

export function content() {
  return html`<div id="alignment">
    ${pending && html`<aside class="panel pad align-pending">
      ${note("上次导出结果未确认。请先核对下方私有目录，未自动重交。","warn")}
      <code>comparisons/${pending}</code></aside>`}
    ${baseline?html`<div id="align-controls">${filters(baseline)}</div>
      <div id="align-result">${result && output(result)}</div>`:html`<section class="panel pad">
      ${note("找不到已就绪的基线文件，请返回指标文件核对。","warn")}
      ${link("measurements","指标文件","back")}</section>`}
  </div>`;
}

/** @param {HTMLSelectElement} field */
export function restore(field) {
  const value=[...field.options].find(o=>o.defaultSelected)?.value;
  if (value!==undefined) field.value=value;
}

/** @param {HTMLSelectElement} field */
export async function change(field) {
  const {id,value}=field;
  restore(field);
  if (!baseline) return;
  if (id==="align-limit" && result && limits.includes(Number(value))) {
    return rows(result,[{}],Number(value));
  }
  if (id==="align-baseline" || id==="align-candidate") {
    const item=library.find(t=>t.id===value);
    if (id==="align-baseline" && item) baseline=await choose(item);
    else if (id==="align-candidate") candidate=item?await choose(item):null;
  } else if (id==="align-baseline-segment") baseline.segment=Number(value);
  else if (id==="align-candidate-segment" && candidate) candidate.segment=Number(value);
  else if (id==="align-split") split=choices(baseline).find(k=>k===value) ?? split;
  else if (id==="align-metric") metric=common(baseline,split).find(k=>k===value) ?? metric;
  else return;
  reset();
  mount(byId("align-controls"),filters(baseline));
  mount(byId("align-result"),html``);
  byId(id).focus({preventScroll:true});
}

/** @param {AlignSource} source @param {Picked|null} picked */
function same(source,picked) {
  if (!picked) return false;
  const {item,segment}=picked;
  const selected=group(picked,split);
  return !!selected && source.id===item.id && source.label===item.label && source.format===item.format &&
    source.sha256===item.sha256 && source.receipt===item.receipt && source.segment===segment &&
    source.rows===selected.rows && source.n===selected.metrics[metric]?.n &&
    source.first_step===selected.first_step && source.last_step===selected.last_step;
}

/** @param {AlignPreview} preview */
function verify(preview) {
  check(preview.format==="local-alignment-1" && preview.direction==="candidate_minus_baseline" &&
    preview.metric===metric && preview.split===split && sha.test(preview.digest) &&
    same(preview.baseline,baseline) && same(preview.candidate,candidate));
}

/** @param {AlignReference|null} ref */
function validReference(ref) {
  return ref===null || (Number.isSafeInteger(ref.line) && ref.line>0 && Number.isSafeInteger(ref.offset) &&
    ref.offset>=0 && Number.isSafeInteger(ref.length) && ref.length>0 &&
    (ref.value===null || Number.isFinite(ref.value)));
}

/** @param {AlignPoint} point */
function validSample(point) {
  const both=point.baseline!==null && point.candidate!==null;
  return Number.isSafeInteger(point.step) && point.step>=0 &&
    [point.baseline,point.candidate].every(v=>v===null || Number.isFinite(v)) &&
    (both?Number.isFinite(point.delta):point.delta===null);
}

/** @param {AlignPreview} preview @param {AlignCursor} cursor @param {number} size @param {string} [evidence] */
async function readPage(preview,cursor,size,evidence) {
  const page=await control("series-compare",{...input(),reviewed:preview.digest,limit:size,
    ...cursor});
  if (!("comparison" in page)) throw new LocalError("COMPARISON_REVIEW_REQUIRED");
  verify(page.preview);
  const {comparison:c,items,next}=page;
  check(page.preview.digest===preview.digest && sha.test(c.evidence) && (!evidence || evidence===c.evidence) &&
    [c.n,c.baseline_only,c.candidate_only,c.neither].every(n=>Number.isSafeInteger(n) && n>=0) &&
    c.total===c.n+c.baseline_only+c.candidate_only+c.neither && c.total>0 &&
    c.total<=preview.baseline.rows+preview.candidate.rows && c.total>=Math.max(preview.baseline.rows,preview.candidate.rows) &&
    c.n+c.baseline_only===preview.baseline.n && c.n+c.candidate_only===preview.candidate.n &&
    [c.low,c.high,c.last].every(p=>c.n>0?p && validSample(p) && p.delta!==null:p===null));
  const points=c.samples;
  check((c.total<=128?c.sampling==="all" && points.length===c.total:
    c.sampling==="bucket_extrema" && points.length>1 && points.length<=128) &&
    points[0].index===1 && points.at(-1)?.index===c.total &&
    points.every((p,i)=>Number.isSafeInteger(p.index) && validSample(p) &&
      (!i || (p.index>points[i-1].index && p.step>points[i-1].step))));
  const last=items.at(-1);
  check(items.length>0 && items.length<=size &&
    (cursor.after!==undefined || cursor.from_step!==undefined || items[0]?.index===1) &&
    items.every((r,i)=>Number.isSafeInteger(r.index) && r.index>=1 && r.index<=c.total &&
      (i===0?r.step>(cursor.after ?? -1) && r.step>=(cursor.from_step ?? 0):r.step>items[i-1].step && r.index===items[i-1].index+1) &&
      (r.baseline || r.candidate) && validReference(r.baseline) && validReference(r.candidate) &&
      validSample({...r,baseline:r.baseline?.value ?? null,candidate:r.candidate?.value ?? null})) &&
    (next===null?last?.index===c.total:last && last.index<c.total && next===last.step));
  return page;
}

/** @param {AlignSide} side @param {AlignSource} item */
function reviewSource(side,item) {
  return html`<div class="align-review-source">
    <h3 class="align-${side}">${labels[side]} · ${item.label}</h3>
    <p>片段 ${item.segment} · ${item.format.toUpperCase()} · ${item.n} / ${item.rows} 行有值
      <br>step ${item.first_step} – ${item.last_step}</p>
    <dl class="facts">${pairRow("资料 ID",hash(item.id))}${pairRow("文件 SHA-256",hash(item.sha256))}
      ${pairRow("核验摘要",hash(item.receipt))}</dl>
  </div>`;
}

function unit() {
  if (["accuracy","f1","uar"].includes(metric)) return "按原比例显示";
  return metric==="elapsed_s"?"单位为秒":"沿用来源单位";
}

const fieldName=()=>names[metric].toLowerCase()===metric?names[metric]:names[metric]+" · "+metric;

async function review() {
  const start=await control("series-compare",input());
  check(!("comparison" in start));
  const {preview:p}=start;
  verify(p);
  const accepted=await open("核对比较条件",html`
    <h3>${splits[split]} · ${split} / ${fieldName()}</h3>
    <p>候选减基线，${unit()}。仅按相同的原始 step 比较，不平移、插值或补齐缺项。</p>
    <div class="align-review">${reviewSource("baseline",p.baseline)}${reviewSource("candidate",p.candidate)}</div>
    <p>预览 SHA-256</p><code id="align-digest">${p.digest}</code>
    ${note("请自行核对样本集、时钟和计数规则。文件格式不能证明两侧可比。","warn")}`,
    "查看比较","primary","我已核对指标定义、单位、拆分和步号含义，确认可比");
  if (!accepted || document.visibilityState!=="visible") return;
  const page=await readPage(p,{},limit);
  result=page;
  cursors=[{}];
  marker=page.comparison.samples.length-1;
  mount(byId("align-result"),output(page));
  focus("align-summary");
}

/** @param {string} id */
function focus(id) {
  const panel=byId(id);
  panel.focus({preventScroll:true});
  panel.scrollIntoView({block:"start"});
}

/** @param {number|null} value @param {boolean} [signed] */
function valueText(value,signed=false) {
  return value===null?"—":(signed && value>0?"+":"")+String(value);
}

/** @param {number|null} value */
function compactDelta(value) {
  const full=valueText(value,true);
  if (value===null || Number.isSafeInteger(value)) return full;
  const rounded=Number(value.toPrecision(6));
  if (!Number.isFinite(rounded) || !rounded || rounded===value) return full;
  return html`<span class="align-rounded" title="${full}">
    <span aria-hidden="true">≈ ${valueText(rounded,true)}</span>
    <span class="align-exact">${full}</span></span>`;
}

/** @param {number} value */
function tick(value) {
  if (String(value).length<=10) return String(value);
  const rounded=Number(value.toPrecision(5));
  // At the finite double boundary a short decimal may round past the range.
  if (!Number.isFinite(rounded)) return value.toExponential(5);
  const text=String(rounded);
  return text.length<=10?text:value.toExponential(3);
}

/** @param {number} min @param {number} max @param {number} value */
function fraction(min,max,value) {
  if (min===max) return .5;
  // Opposite-signed finite deltas may span more than Number.MAX_VALUE.
  return Number.isFinite(max-min)?(value-min)/(max-min):(value/2-min/2)/(max/2-min/2);
}

/** @param {AlignPoint[]} samples @param {AlignSide|"delta"} key
 * @param {number} min @param {number} max @param {(step:number)=>number} x */
function trace(samples,key,min,max,x) {
  const delta=key==="delta";
  const y=/** @param {number} v */v=>(delta?216:126)-(delta?68:116)*fraction(min,max,v);
  let path="";
  const marks=samples.map((p,i)=>{
    const value=p[key];
    if (value===null) return "";
    const cx=x(p.step),cy=y(value);
    const prior=samples[i-1];
    const joined=prior && prior[key]!==null && p.index===prior.index+1 && p.step===prior.step+1;
    path+=(joined?"L":"M")+cx+" "+cy;
    const title=html`<title>step ${p.step} · ${labels[key]} ${valueText(value,delta)}</title>`;
    const r=i===marker?5:3;
    return key==="candidate"?html`<rect x="${cx-r}" y="${cy-r}" width="${r*2}" height="${r*2}"
      data-align-point="${i}">${title}</rect>`:
      html`<circle cx="${cx}" cy="${cy}" r="${r}" data-align-point="${i}">${title}</circle>`;
  });
  return html`<g class="align-${key}">
    ${delta && html`<path class="align-zero" d="M8 ${y(0)}H792"></path>`}
    <path data-align-path="${key}" d="${path}"></path>${marks}</g>`;
}

/** @param {AlignComparison} comparison */
function graph(comparison) {
  const samples=comparison.samples;
  const first=samples[0],last=samples[samples.length-1],point=samples[marker];
  const x=/** @param {number} step */step=>8+784*fraction(first.step,last.step,step);
  const values=samples.flatMap(p=>[p.baseline,p.candidate]).filter(v=>v!==null);
  const min=Math.min(...values),max=Math.max(...values);
  const low=Math.min(0,comparison.low?.delta ?? 0),high=Math.max(0,comparison.high?.delta ?? 0);
  const hasDelta=comparison.n>0;
  const desc="step "+point.step+"，基线 "+valueText(point.baseline)+"，候选 "+
    valueText(point.candidate)+"，差值 "+valueText(point.delta,true);
  return html`<div class="align-scale">
    <div class="align-ticks"><span title="${max}">${tick(max)}</span>
      ${min!==max && html`<span title="${min}">${tick(min)}</span>`}</div>
    ${hasDelta && html`<div class="align-ticks"><span title="${high}">${tick(high)}</span>
      ${low!==high && html`<span title="${low}">${tick(low)}</span>`}</div>`}
  </div>
  <svg id="align-plot" viewBox="0 0 800 ${hasDelta?226:136}" preserveAspectRatio="none"
    role="slider" aria-valuemin="1" aria-valuemax="${samples.length}" aria-valuenow="${marker+1}"
    aria-valuetext="${desc}" aria-label="按显示顺序选择步号，回车查看来源行" tabindex="0">
    ${[10,39,68,97,126,...(hasDelta?[148,182,216]:[])].map(y=>html`<path class="gridline" d="M8 ${y}H792"></path>`)}
    <path class="measure-guide" d="M${x(point.step)} 2V${hasDelta?224:134}"></path>
    ${trace(samples,"candidate",min,max,x)}${trace(samples,"baseline",min,max,x)}
    ${hasDelta && trace(samples,"delta",low,high,x)}
    ${samples.map((p,i)=>p.baseline===null && p.candidate===null &&
      html`<path class="align-empty" d="M${x(p.step)} 124v9" data-align-point="${i}"><title>step ${p.step} · 均缺值</title></path>`)}
  </svg>
  <div class="spread micro align-x"><span>step ${first.step}</span>
    ${first!==last && html`<span>${last.step}</span>`}</div>
  <div class="spread align-marker">
    <div class="inline" role="status"><strong>step ${point.step}</strong>
      <span class="align-baseline">基线 ${valueText(point.baseline)}</span>
      <span class="align-candidate">候选 ${valueText(point.candidate)}</span>
      <span class="align-delta">差值 ${compactDelta(point.delta)}</span>
    </div>
    <div class="inline">
      ${button("align-prev-point","上一点","","small","",marker===0)}
      ${button("align-next-point","下一点","","small","",marker===samples.length-1)}
      ${button("align-point","查看来源","right","small primary")}
    </div>
  </div>`;
}

/** @param {number} index */
export function mark(index) {
  if (!result?.comparison.samples[index]) return;
  marker=index;
  mount(byId("align-graph"),graph(result.comparison));
  byId("align-plot").focus({preventScroll:true});
}

/** @param {string} key */
export async function key(key) {
  if (!result) return;
  const samples=result.comparison.samples;
  if (key==="Enter" || key===" ") return jump(result,samples[marker].step);
  const last=samples.length-1;
  mark(key==="Home"?0:key==="End"?last:marker+(key==="ArrowLeft"?-1:1));
}

/** @param {string} name @param {AlignPoint|null} p */
function highlight(name,p) {
  if (!p) return "";
  return html`<button class="align-highlight" type="button" data-action="align-jump" data-value="${p.step}"
    title="定位 step ${p.step}"><span>${name}</span><strong>${compactDelta(p.delta)}</strong>
    <span>step ${p.step} ${icon("right",14)}</span></button>`;
}

/** @param {AlignPage} page */
function output(page) {
  const {preview:p,comparison:c}=page;
  const counts={n:"两侧都有值",baseline_only:"仅基线有值",candidate_only:"仅候选有值",neither:"均无值"};
  return html`<section class="panel pad" id="align-summary" tabindex="-1" data-evidence="${c.evidence}">
    <div class="spread">
      <div class="inline"><h2>${fieldName()}</h2>
        <span class="state blue">${splits[split]} · ${split}</span></div>
      ${button("align-export","导出完整比较","box","small")}
    </div>
    <div class="align-legend">
      <span class="align-baseline">● 基线 · ${p.baseline.label} / 片段 ${p.baseline.segment}</span>
      <span class="align-candidate">■ 候选 · ${p.candidate.label} / 片段 ${p.candidate.segment}</span>
      <span class="align-delta">差值 · 候选减基线，${unit()}</span>
    </div>
    <dl class="measure-stats align-counts">
      <div><dt>步号并集</dt><dd data-count="total">${c.total}</dd></div>
      ${(/** @type {(keyof typeof counts)[]} */(Object.keys(counts))).map(k=>
        html`<div><dt>${counts[k]}</dt><dd data-count="${k}">${c[k]}</dd></div>`)}
    </dl>
    ${c.n?html`<div class="align-highlights">
      ${highlight("最小差值",c.low)}${highlight("最大差值",c.high)}${highlight("末次差值",c.last)}
    </div>`:note("没有同一步两侧都有值的记录。保留步号并集与来源，不计算差值。","warn")}
    <div class="spread align-caption"><h3>按原始 step 绘制</h3>
      <span class="state ${c.sampling==="all"?"muted":"warn"}" data-sampling="${c.sampling}">
        ${c.sampling==="all"?"全部步号":"分区极值取样"} · ${c.samples.length} / ${c.total}
      </span></div>
    <div id="align-graph" class="${c.n?"has-delta":""}">${graph(c)}</div>
    <p class="micro">${c.n?"上图为原值，下图为差值。":""}只连接连续且未省略的步号。点击点或用左右键选择，回车查看来源。
      ${c.sampling!=="all" && "保留首末和 21 个区间的极值。表格、计数与导出均为全量。"}</p>
    <details class="measure-proof"><summary>来源摘要与比较口径</summary>
      <div class="align-review">${reviewSource("baseline",p.baseline)}${reviewSource("candidate",p.candidate)}</div>
      <dl class="facts">${pairRow("预览摘要",hash(p.digest))}${pairRow("比较证据",hash(c.evidence))}</dl>
      <p class="micro">同值极值取首次，末次取两侧都有值的最后一步。≈ 表示按 6 位有效数字显示，完整差值见逐步表。
        不同步号不代表独立种子，不作显著性或胜负推断。</p>
    </details>
    <div id="align-saved">${receipt?.evidence===c.evidence && saved(receipt)}</div>
  </section>
  <section class="panel" id="align-rows" tabindex="-1" aria-label="按原始步号核对来源">${table(page)}</section>`;
}

/** @param {AlignSide} side @param {AlignRow} row */
function cell(side,row) {
  const ref=row[side];
  return html`<td data-label="${labels[side]}">${ref?html`<span>${ref.value===null?"缺此指标":ref.value}</span>
    <button class="text-link small" type="button" data-action="align-line" data-value="${side}/${row.index}"
      aria-label="${labels[side]}文件第 ${ref.line} 行，起始 ${ref.offset} 字节，长度 ${ref.length} 字节">
      第 ${ref.line} 行 · ${ref.offset} + ${ref.length} B ${icon("right",13)}
    </button>`:html`<span class="muted">无记录</span>`}</td>`;
}

/** @param {AlignPage} page */
function table(page) {
  const {items,next,comparison:c}=page;
  const first=items[0],target=cursors.at(-1)?.from_step;
  return html`<div class="panel-heading">
    <div><h2>逐步核对</h2><p class="micro">行号按原文件计算，字节位置为偏移 + 长度，含行尾。</p></div>
    <form id="align-find" class="inline">
      <label>从 step 开始
        <input name="step" type="text" inputmode="numeric" autocomplete="off" pattern="0|[1-9][0-9]{0,15}"
          placeholder="${first.step}" maxlength="16" required></label>
      <button type="submit" class="btn small">${icon("search")}定位</button>
    </form>
  </div>
  <div class="spread align-nav">
    <div class="inline"><span role="status">第 ${first.index}–${items.at(-1)?.index} 行，共 ${c.total} 行</span>
      <label>每页<select id="align-limit">
        ${limits.map(size=>option(String(size),String(size),String(limit)))}</select></label></div>
    <nav class="inline" aria-label="比较结果分页">
      ${button("align-first","开头","","small","",first.index===1)}
      ${button("align-prev","上一页","back","small","",cursors.length<2)}
      ${button("align-next","下一页","right","small","",next===null)}
    </nav>
  </div>
  ${target!==undefined && html`<p class="align-match micro" role="status">${first.step===target?"已定位 step "+target:
    "没有 step "+target+" 的记录，从下一步 "+first.step+" 开始显示。"}</p>`}
  <table class="align-table" aria-label="按步比较的完整记录">
    <thead><tr><th scope="col">step</th><th scope="col">基线</th><th scope="col">候选</th>
      <th scope="col">差值</th></tr></thead>
    <tbody>${items.map(row=>html`<tr data-align-step="${row.step}">
      <th scope="row"><span class="align-small">step </span>${row.step}</th>
      ${cell("baseline",row)}${cell("candidate",row)}
      <td data-label="差值">${valueText(row.delta,true)}</td>
    </tr>`)}</tbody>
  </table>
  ${items.length>3 && html`<div class="actions end align-bottom">
    ${button("align-up","返回分页栏","","small")}
    ${button("align-next","下一页","right","small","",next===null)}
  </div>`}`;
}

/** @param {AlignPage} page @param {AlignCursor[]} trail @param {number} [size] */
async function rows(page,trail,size=limit) {
  const next=await readPage(page.preview,trail.at(-1) ?? {},size,page.comparison.evidence);
  cursors=trail;
  result=next;
  limit=size;
  mount(byId("align-rows"),table(next));
  focus("align-rows");
}

/** @param {AlignPage} page @param {number} step */
async function jump(page,step) {
  const samples=page.comparison.samples;
  if (!Number.isSafeInteger(step) || step<0 || step>samples[samples.length-1].step) {
    await open("请核对步号",note("请输入 0 至 "+samples[samples.length-1].step+" 之间的整数。","warn"));
    return;
  }
  // after is exclusive. The initial page has no cursor; after:0 must survive paging.
  await rows(page,[{from_step:step}]);
}

/** @param {HTMLFormElement} form */
export async function find(form) {
  if (!result) return;
  const step=Number(new FormData(form).get("step"));
  await jump(result,step);
}

/** @param {AlignPage} page @param {string} value */
async function inspect(page,value) {
  const [side,index]=value.split("/");
  if (side!=="baseline" && side!=="candidate") return;
  const row=page.items.find(r=>r.index===Number(index));
  const ref=row?.[side];
  if (!row || !ref) return;
  const source=page.preview[side];
  const position=ref.line-(source.format==="csv"?1:0);
  const {items}=await control("series-data",{series:source.id,after:position-1,limit:1});
  const line=items[0];
  check(line && line.index===position && line.line===ref.line && line.offset===ref.offset &&
    line.length===ref.length && line.segment===source.segment && line.split===split &&
    line.step===row.step && (line.values[metric] ?? null)===ref.value && sha.test(line.sha256));
  await open(labels[side]+"文件第 "+line.line+" 行",html`<h3>${source.label}</h3>
    <p>${source.format.toUpperCase()} · 片段 ${source.segment} · ${split} · step ${line.step}</p>
    <dl class="facts">${pairRow(metric,ref.value ?? "缺此指标")}
      ${metrics.map(k=>k!==metric && line.values[k]!==undefined && pairRow(k,line.values[k]))}
      ${pairRow("起始偏移",line.offset+" B")}${pairRow("含行尾长度",line.length+" B")}
      ${pairRow("原行摘要",hash(line.sha256))}${pairRow("文件摘要",hash(source.sha256))}
    </dl><p class="micro">已核对行号、字节位置、片段、拆分、步号及所选指标。这里只读取解析后的数据行。</p>`);
}

/** @param {AlignExport} delivery */
function saved(delivery) {
  return html`<div class="align-receipt" tabindex="-1" role="status" id="align-receipt">
    <h3>${icon("check")} 已核实本机导出</h3>
    <code>${delivery.directory}</code>
    <dl class="facts">${[delivery.json,delivery.csv].map(f=>
      pairRow(f.file,html`${f.bytes} B · ${hash(f.sha256)}`))}</dl>
    <p class="micro">文件位于当前控制根下，不随备份复制。使用摘要核对后再引用。</p>
  </div>`;
}

/** @param {AlignPage} page @param {(active:boolean)=>void} writing */
async function publish(page,writing) {
  const {comparison:c,preview:p}=page;
  const directory="comparisons/"+c.evidence;
  const ok=await open("核对本机导出",html`
    <h3>${fieldName()} / ${split}</h3>
    <p>候选 ${p.candidate.label}（片段 ${p.candidate.segment}）
      减去基线 ${p.baseline.label}（片段 ${p.baseline.segment}）。${unit()}。</p>
    <p>共 ${c.total} 行，${c.n} 行可计算差值。导出覆盖全部步号，包含两侧原行位置。</p>
    <p>当前私有控制根中的目录</p>
    <code id="align-directory">${directory}</code>
    <p>comparison.json 含标签、来源、完整数据及比较口径。aligned.csv 只含数字与来源位置，缺失留空。</p>
    ${note("请保留在受信位置。文件夹不随备份复制，已有文件不一致时会拒绝覆盖。","warn")}`,
    "确认导出","primary","我已核对所选内容和保存位置");
  if (!ok || document.visibilityState!=="visible") return;
  receipt=null;
  mount(byId("align-saved"),html``);
  writing(true);
  let delivery;
  try {
    delivery=await control("series-compare-export",{...input(),reviewed:p.digest,evidence:c.evidence});
    check(delivery.directory===directory && delivery.evidence===c.evidence &&
      delivery.json.file==="comparison.json" && delivery.json.sha256===c.evidence &&
      delivery.csv.file==="aligned.csv" && sha.test(delivery.csv.sha256) &&
      [delivery.json,delivery.csv].every(f=>Number.isSafeInteger(f.bytes) && f.bytes>0));
  } catch (error) {
    if (!(error instanceof LocalError) ||
        ["CONNECTION_LOST","LOCAL_IO","LOCAL_ERROR","COMPARISON_CHANGED"].includes(error.code)) {
      pending=c.evidence;
    }
    throw error;
  }
  writing(false);
  receipt=delivery;
  if (pending===delivery.evidence) {
    pending="";
    document.querySelector("#alignment .align-pending")?.remove();
  }
  mount(byId("align-saved"),saved(delivery));
  focus("align-receipt");
}

/** @param {string} action @param {string} value @param {(active:boolean)=>void} writing */
export async function act(action,value,writing) {
  if (action==="align-preview") return review();
  if (!result) return;
  if (action==="align-line") return inspect(result,value);
  if (action==="align-first") return rows(result,[{}]);
  if (action==="align-prev" && cursors.length>1) return rows(result,cursors.slice(0,-1));
  if (action==="align-next" && result.next!==null) return rows(result,[...cursors,{after:result.next}]);
  if (action==="align-prev-point") return mark(marker-1);
  if (action==="align-next-point") return mark(marker+1);
  if (action==="align-point") return key("Enter");
  if (action==="align-jump") return jump(result,Number(value));
  if (action==="align-up") return focus("align-rows");
  if (action==="align-export") return publish(result,writing);
}
