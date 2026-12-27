// Group assignments are entered by the operator. Alignment and statistics are service results.
import {cohortEvidence,control,LocalError,selectionPreview} from "./api.js";
import {button,byId,empty,html,link,mount,note,option,short} from "./common.js";
import {open} from "./dialogs.js";
import * as selection from "./selection.js";

export const errors={
  COHORT_CHANGED:"来源或结果与本次方案不符，已移除旧结果。请刷新并重新核对。",
  COHORT_REVIEW_REQUIRED:"分组或来源已变化。请重新预览并确认每项分配。",
  COHORT_RANGE:"统计结果超出可表示范围，请检查所选指标的原值与单位。"
};
/** @param {LocalHealth} service */
export const supported=service=>service.role==="operator" && [8009,8010,8011].includes(service.schema ?? 0) &&
  Array.isArray(service.features) && service.features.includes("local-cohort-1");

const metrics={accuracy:"准确率",uar:"UAR",f1:"F1",loss:"损失"};
const splits={val:"验证集",test:"测试集"};
const axes={seed:"种子",fold:"折号"};
const missing={NO_MEMBER:"未分配文件",NO_SPLIT:"无此拆分或片段",NO_STEP:"无此步号",NO_VALUE:"该行无此指标"};
const sha=/^[0-9a-f]{64}$/;
const maxStep=Number.MAX_SAFE_INTEGER;

/** @typedef {{id:string;segment:string;unit:string}} Member */
/** @typedef {{label:string;members:Member[]}} Assignment */
/** @typedef {{axis:string;split:string;metric:string;step:string;select:string;measure:string;steps:string;groups:Assignment[]}} Draft */
const blank=()=>({id:"",segment:"0",unit:""});
/** @returns {Draft} */
const initial=()=>({axis:"seed",split:"val",metric:"accuracy",step:"",select:"loss",measure:"accuracy",steps:"",
  groups:[{label:"基线",members:[blank()]},{label:"候选 1",members:[blank()]}]});
const drafts={cohort:initial(),selection:initial()};
let selecting=false;
let draft=drafts.cohort;
const current=()=>location.hash===(selecting?"#selection":"#cohort");
/** @type {SeriesItem[]} */
let library=[];
/** @type {GroupedPreview|null} */
let review=null;
/** @type {{value:GroupedEvidence;raw:string}|null} */
let evidence=null;
/** @type {GroupedDesign|null} */
let pending=null;
let revision=0;

export function clear() {
  revision++;
  review=null;
  evidence=null;
  pending=null;
  document.getElementById("cohort-match")?.replaceChildren();
  document.getElementById("cohort-output")?.replaceChildren();
  document.getElementById("cohort-warning")?.replaceChildren();
}

/** @param {unknown} value */
function check(value) {
  if (!value) throw new LocalError(selecting?"SELECTION_CHANGED":"COHORT_CHANGED");
}

/** @param {object} value @param {string} keys */
function exact(value,keys) {
  const names=keys.split(" ");
  check(value && typeof value==="object" && Object.keys(value).length===names.length && names.every(key=>Object.hasOwn(value,key)));
}

/** @param {number} n @param {number} [max] */
const count=(n,max=maxStep)=>Number.isSafeInteger(n) && n>=0 && n<=max;

/** @param {number[]} values @param {number[]} expected */
const same=(values,expected)=>Array.isArray(values) && values.length===expected.length &&
  values.every((n,i)=>n===expected[i]);

// The importer accepts only the GUI's own encoding, including its final LF.
const designLimit=32*1024;
/** @param {GroupedDesign} design */
const designText=design=>JSON.stringify(design,null,2)+"\n";

/** @param {Uint8Array} bytes @returns {GroupedDesign} */
function decodeDesign(bytes) {
  check(bytes.length>0 && bytes.length<=designLimit);
  const text=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(bytes);
  const data=/** @type {GroupedDesign} */(JSON.parse(text));
  const encoded=new TextEncoder().encode(designText(data));
  check(bytes.length===encoded.length && bytes.every((byte,i)=>byte===encoded[i]));
  exact(data,selecting?"axis select measure steps groups":"axis split metric step groups");
  if ("steps" in data) {
    check(isMetric(data.select) && isMetric(data.measure) && selection.valid(data.steps));
  } else {
    check(["val","test"].includes(data.split) && isMetric(data.metric) && count(data.step));
  }
  check(["seed","fold"].includes(data.axis) && Array.isArray(data.groups) &&
    data.groups.length>=2 && data.groups.length<=6);
  const names=new Set(),ids=new Set(),units=new Set();
  // The display alphabet rules out paths and URLs. Also exclude the credential
  // markers in identity.label that can occur within that alphabet.
  const sensitive=/private key|ssh-(rsa|ed25519) |sk-[a-z0-9_-]{8}|gh[pousr]_|github_pat_|AKIA[A-Z0-9]{16}|bearer +\S/i;
  for (const group of data.groups) {
    exact(group,"label members");
    const label=group.label;
    check(typeof label==="string" && label.trim()===label && /^[a-zA-Z0-9一-鿿_. -]{1,48}$/.test(label) &&
      /[a-zA-Z0-9一-鿿]/.test(label) && !sensitive.test(label) && !names.has(label.toLowerCase()) &&
      Array.isArray(group.members) && group.members.length>=1 && group.members.length<=12);
    names.add(label.toLowerCase());
    const assigned=new Set();
    for (const member of group.members) {
      exact(member,"id segment unit");
      check(typeof member.id==="string" && /^[0-9a-f]{32}$/.test(member.id) && !ids.has(member.id) &&
        count(member.segment,63) && count(member.unit,999999) && !assigned.has(member.unit));
      ids.add(member.id);
      assigned.add(member.unit);
      units.add(member.unit);
    }
  }
  check(ids.size<=24 && units.size<=12);
  return data;
}

const discard=()=>button("cohort-discard","取消载入","","small");

/** @param {GroupedDesign} data */
function matches(data) {
  const files=new Map(library.map(t=>[t.id,t.label]));
  const all=data.groups.flatMap(group=>group.members);
  const missing=all.filter(m=>!files.has(m.id)).length;
  pending=missing?null:data;
  return html`<div class="cohort-matches">
    <h3>已匹配 ${all.length-missing} 份 · 缺失或未就绪 ${missing} 份</h3>
    ${context(data)}
    <ul tabindex="0" aria-label="方案中的资料与本机匹配结果">
      ${data.groups.map((g,i)=>g.members.map(m=>html`<li>
        <span>${i?"候选 "+i:"基线"} · ${g.label} · ${axes[data.axis]} ${m.unit} · 片段 ${m.segment}</span>
        <span class="${files.has(m.id)?"good":"warn"}">${files.get(m.id) ?? "缺失或未就绪"}</span>
        <code>${m.id}</code>
      </li>`))}
    </ul>
    ${missing?note("当前清单中找不到全部已就绪资料。请核对原控制根和资料 ID，刷新清单后重新载入。原分组未改动。","warn"):
      note("仅核对了清单里的资料 ID。采用方案将替换当前分组，仍需单独预览并确认来源。")}
    <div class="actions">${button("cohort-adopt","采用方案并替换分组","","primary","",!!missing)}${discard()}</div>
  </div>`;
}

/** @param {HTMLInputElement} input @param {File} file */
async function loadDesign(input,file) {
  clear();
  const at=revision;
  const box=byId("cohort-match");
  mount(box,html`<div class="actions"><span>正在本机检查方案…</span>${discard()}</div>`);
  try {
    check(file.size>0 && file.size<=designLimit);
    const bytes=new Uint8Array(await file.arrayBuffer());
    if (at!==revision || !input.isConnected || input.disabled || !current()) return;
    check(bytes.length===file.size);
    mount(box,matches(decodeDesign(bytes)));
  } catch {
    if (at!==revision || !input.isConnected || input.disabled || !current()) return;
    pending=null;
    mount(box,html`<div role="alert">${note("无法载入，原分组未改动。请选择本工作台下载的方案 JSON（UTF-8，最多 32 KiB），保留原始字段和排版。请勿选择完整证据文件。","bad")}</div>`);
  }
  box.focus();
}

export async function read(useSelection=false) {
  clear();
  const at=revision;
  drafts[selecting?"selection":"cohort"]=draft;
  selecting=useSelection;
  draft=drafts[selecting?"selection":"cohort"];
  // At most 128 series in a root. Never load the file bytes into the editor.
  /** @type {SeriesItem[]} */
  const items=[];
  let before=0;
  for (let i=0;i<7;i++) {
    const page=await control("series-list",{limit:20,...(before?{before}:{})});
    if (at!==revision || !current()) return;
    check(Array.isArray(page.items) && page.items.length<=20);
    items.push(...page.items);
    if (page.next===null) break;
    check(i<6 && count(page.next) && page.next>0 && (!before || page.next<before));
    before=page.next;
  }
  check(items.length<=128 && new Set(items.map(t=>t.id)).size===items.length);
  const ready=items.filter(t=>t.state==="READY");
  for (const item of ready) {
    check(typeof item.id==="string" && /^[a-f0-9]{32}$/.test(item.id) &&
      typeof item.sha256==="string" && sha.test(item.sha256) && typeof item.receipt==="string" && sha.test(item.receipt) &&
      ["csv","jsonl"].includes(item.format) && typeof item.label==="string" && item.received===item.size);
  }
  for (const group of draft.groups) for (const member of group.members) {
    if (!member.id) continue;
    const prior=library.find(t=>t.id===member.id);
    const current=ready.find(t=>t.id===member.id);
    if (!current || !prior || current.sha256!==prior.sha256 || current.receipt!==prior.receipt) {
      member.id="";
      throw new LocalError("SERIES_CHANGED");
    }
  }
  library=ready;
}

/** @param {string} key @param {Record<string,string>} options @param {string} selected @param {string} label */
function choice(key,options,selected,label) {
  return html`<label>${label}<select name="${key}">
    ${Object.entries(options).map(([k,v])=>option(k,v,selected))}
  </select></label>`;
}

/** @param {Member} member @param {string} key @param {boolean} removable */
function memberRow(member,key,removable) {
  return html`<div class="cohort-member">
    <label class="cohort-file">指标文件<select name="file-${key}" required>
      ${option("","选择已就绪文件",member.id)}
      ${library.map(t=>option(t.id,t.label+" · "+t.format.toUpperCase()+" · "+short(t.id),member.id))}
    </select></label>
    <label>片段<input name="segment-${key}" type="number" min="0" max="63" required value="${member.segment}"></label>
    <label><span data-cohort-unit>${draft.axis==="seed"?"种子":"折号"}</span>
      <input name="unit-${key}" type="number" min="0" max="999999" required value="${member.unit}"></label>
    <div class="actions">
      ${!selecting && button("cohort-segments","查片段","","small",key,!member.id)}
      ${button("cohort-drop","移除","","small subtle",key,!removable)}
    </div>
    <div class="cohort-hint" id="cohort-hint-${key}"></div>
  </div>`;
}

function editor() {
  const size=draft.groups.flatMap(group=>group.members).length;
  return html`<section class="panel pad">
    <div class="spread"><h2>1 · 分配文件</h2>
      <span class="micro">已就绪 ${library.length} 份 · 已设 ${size} / 24 个位置</span></div>
    <p>首组是基线。请按实际训练分配编号，同一编号在各组中代表对应的种子或交叉验证折。</p>
    <div class="cohort-options">
      ${choice("axis",axes,draft.axis,"按什么配对")}
      ${selecting?html`
        ${choice("select",metrics,draft.select,"验证集选步指标")}
        ${choice("measure",metrics,draft.measure,"测试集对照指标")}
        <label>候选步号<input name="steps" required maxlength="180" aria-describedby="selection-rule"
          value="${draft.steps}" placeholder="如 0, 100, 200"></label>`:
        html`${choice("split",splits,draft.split,"数据拆分")}
        ${choice("metric",metrics,draft.metric,"指标")}
        <label>精确步号<input name="step" type="number" min="0" max="${maxStep}" required
          value="${draft.step}" placeholder="填写共同 step"></label>`}
    </div>
    ${selecting && html`<p id="selection-rule" class="selection-rule">用逗号分隔 2 至 8 个递增步号。每份文件只在这些步中选验证损失最低或其他验证指标最高的一步，并列取最早一步。验证值缺一项即不选。
      仅对照同一步的测试记录，缺失不改选，测试集不排名。</p>`}
    <p class="micro">每份文件仅用一次，重启片段不能充当重复训练。同组编号不能重复，全表最多 12 个编号。${selecting?"请按日志填写片段号（默认 0），预览时核对验证步号范围。":"可先查片段和步号范围。"}</p>
    ${draft.groups.map((group,i)=>html`<fieldset class="cohort-group">
      <legend>${i?"候选组 "+i:"基线组"}</legend>
      <div class="spread"><label class="inline">组名
        <input name="label-${i}" required maxlength="48" value="${group.label}">
      </label>
      ${i>0 && draft.groups.length>2 && button("cohort-remove","移除组","","small subtle",String(i))}</div>
      ${group.members.map((member,j)=>memberRow(member,i+"-"+j,group.members.length>1))}
      ${button("cohort-add","添加文件","plus","small",String(i),size>=Math.min(24,library.length))}
    </fieldset>`)}
    <div id="cohort-warning" role="alert"></div>
    <div class="spread"><div class="actions">
      ${button("cohort-group","添加候选组","plus","small","",draft.groups.length>=6 || size>=Math.min(24,library.length))}
      ${button("cohort-reset","重置方案","","small subtle")}
    </div><button class="btn primary" type="submit">预览分组与来源</button></div>
    <p class="micro">方案仅在当前页面会话中保留，关闭或重新载入标签页前可下载。请勿在组名中填写隐私信息。</p>
  </section>`;
}

export function content() {
  const load=html`<section class="panel pad cohort-load">
    <div class="spread">
      <span>已有下载的${selecting?"选步":""}方案？先在浏览器中匹配本机资料，无需提交文件。</span>
      ${button("cohort-load","载入方案 JSON","","small")}
    </div>
    <input type="file" id="cohort-file" accept=".json,application/json" aria-label="选择已下载的分组方案" hidden>
    <div id="cohort-match" tabindex="-1" aria-live="polite"></div>
  </section>`;
  if (library.length<2) return html`<div class="cohort">${load}<section class="panel">
    ${empty("至少需要两份已就绪文件","请逐份接收指标文件并等候核验。每份文件只能分配给一组中的一个编号。","compare")}
    ${link("measurements","返回指标文件","back","btn center")}
  </section></div>`;
  return html`<div class="cohort">${load}
    <form id="cohort-design" autocomplete="off">${editor()}</form>
    <div id="cohort-output"></div>
  </div>`;
}

/** @param {HTMLFormElement} form @param {string} name */
function field(form,name) {
  const el=form.elements.namedItem(name);
  if (!(el instanceof HTMLInputElement || el instanceof HTMLSelectElement)) throw new LocalError("COHORT_CHANGED");
  return el;
}

/** @param {HTMLFormElement} form */
function capture(form) {
  const names=selecting?/** @type {const} */(["axis","select","measure","steps"]):
    /** @type {const} */(["axis","split","metric","step"]);
  for (const name of names) draft[name]=field(form,name).value;
  draft.groups.forEach((group,i)=>{
    group.label=field(form,"label-"+i).value;
    group.members.forEach((member,j)=>{
      const key=i+"-"+j;
      member.id=field(form,"file-"+key).value;
      member.segment=field(form,"segment-"+key).value;
      member.unit=field(form,"unit-"+key).value;
    });
  });
}

/** @param {HTMLInputElement|HTMLSelectElement} input */
export function edit(input) {
  if (input.id==="cohort-file" && input instanceof HTMLInputElement) {
    const file=input.files?.[0];
    input.value="";
    if (file && !input.disabled && input.isConnected && current()) void loadDesign(input,file);
    return;
  }
  if (input.id==="cohort-consent" && input instanceof HTMLInputElement) {
    const action=byId("cohort-confirm");
    if (action instanceof HTMLButtonElement) action.disabled=!input.checked;
    return;
  }
  if (input.form?.id!=="cohort-design") return;
  clear();
  capture(input.form);
  if (input.name==="axis") for (const label of input.form.querySelectorAll("[data-cohort-unit]"))
    label.textContent=input.value==="seed"?"种子":"折号";
  if (input.name.startsWith("file-")) {
    const key=input.name.slice(5);
    const button=input.form.querySelector('[data-action="cohort-segments"][data-value="'+key+'"]');
    if (button instanceof HTMLButtonElement) button.disabled=!input.value;
    byId("cohort-hint-"+key).replaceChildren();
  }
}

/** @param {HTMLFormElement} form @param {string} name @param {string} message */
function problem(form,name,message) {
  mount(byId("cohort-warning"),note(message,"bad"));
  field(form,name).focus();
  return null;
}

/** @param {unknown} name @returns {name is CohortDesign["metric"]} */
function isMetric(name) {
  return typeof name==="string" && Object.hasOwn(metrics,name);
}

/** @param {HTMLFormElement} form @returns {GroupedDesign|null} */
function design(form) {
  capture(form);
  const {axis,split,metric,step,groups,select,measure}=draft;
  if ((axis!=="seed" && axis!=="fold") || (split!=="val" && split!=="test") ||
      !isMetric(metric) || !isMetric(select) || !isMetric(measure))
    throw new LocalError("INVALID_REQUEST");
  const steps=selection.parse(draft.steps);
  if (selecting && !selection.valid(steps))
    return problem(form,"steps","请按严格递增顺序填写 2 至 8 个整数，用逗号分隔。步号范围为 0 至 9007199254740991。");
  if (!selecting && (!/^\d+$/.test(step) || !count(Number(step))))
    return problem(form,"step","步号必须是 0 至 9007199254740991 的整数。");
  const labels=new Set(),ids=new Set(),units=new Set();
  for (const [i,group] of groups.entries()) {
    const name=group.label.toLowerCase();
    if (labels.has(name) || name.trim()!==name || !/[a-z0-9一-鿿]/.test(name) || /[^a-z0-9一-鿿_. -]/.test(name))
      return problem(form,"label-"+i,"请使用不同的组名，限制 1 至 48 个汉字、英文字母、数字、空格、句点、下划线或短横线，首尾不留空格。");
    labels.add(name);
    const assigned=new Set();
    for (const [j,member] of group.members.entries()) {
      const key=i+"-"+j;
      if (ids.has(member.id) || !library.some(t=>t.id===member.id))
        return problem(form,"file-"+key,"请选择尚未分配的文件。同一资料的不同片段不能作为独立样本。");
      ids.add(member.id);
      if (!/^\d+$/.test(member.segment) || !count(Number(member.segment),63))
        return problem(form,"segment-"+key,"请填写 0 至 63 的片段号。");
      const unit=Number(member.unit);
      if (!/^\d+$/.test(member.unit) || !count(unit,999999) || assigned.has(unit))
        return problem(form,"unit-"+key,"请填写 0 至 999999 的整数，同组内不能重复编号。");
      units.add(unit);
      assigned.add(unit);
      if (units.size>12) return problem(form,"unit-"+key,"所有组最多使用 12 个不同编号。");
    }
  }
  const assignments=groups.map(group=>({label:group.label,
    members:group.members.map(m=>({id:m.id,segment:Number(m.segment),unit:Number(m.unit)}))}));
  return selecting?{axis,select,measure,steps,groups:assignments}:{axis,split,metric,step:Number(step),groups:assignments};
}

/** @param {GroupedPreview} p @param {GroupedDesign} expected */
function validatePreview(p,expected) {
  exact(p,"format design units sources digest");
  const d=p.design;
  exact(d,selecting?"axis select measure steps groups":"axis split metric step groups");
  if ("steps" in expected) {
    check(p.format==="local-selection-1" && "steps" in d && d.select===expected.select &&
      d.measure===expected.measure && same(d.steps,expected.steps));
  } else {
    check(p.format==="local-cohort-1" && "split" in d && d.split===expected.split &&
      d.metric===expected.metric && d.step===expected.step);
  }
  check(typeof p.digest==="string" && sha.test(p.digest) && d.axis===expected.axis &&
    Array.isArray(d.groups) && d.groups.length===expected.groups.length);
  const all=expected.groups.flatMap(g=>g.members);
  const units=[...new Set(all.map(m=>m.unit))].sort((a,b)=>a-b);
  check(same(p.units,units) && Array.isArray(p.sources) && p.sources.length===all.length);
  for (const [i,g] of d.groups.entries()) {
    exact(g,"label members");
    const group=expected.groups[i];
    check(g.label===group.label && Array.isArray(g.members) && g.members.length===group.members.length);
    for (const [j,m] of g.members.entries()) {
      exact(m,"id segment unit");
      const original=group.members[j];
      check(m.id===original.id && m.segment===original.segment && m.unit===original.unit);
    }
  }
  check(new Set(p.sources.map(s=>s?.sha256)).size===all.length);
  for (const [i,s] of p.sources.entries()) {
    exact(s,"id label format sha256 receipt segment rows n first_step last_step");
    const item=library.find(t=>t.id===all[i].id);
    check(item && s.id===item.id && s.label===item.label && s.sha256===item.sha256 &&
      s.receipt===item.receipt && s.format===item.format && s.segment===all[i].segment &&
      count(s.rows,item.rows) && count(s.n,s.rows) &&
      (s.rows===0?s.first_step===null && s.last_step===null:
        s.first_step!==null && s.last_step!==null && count(s.first_step,s.last_step) && count(s.last_step)));
  }
}

/** @param {GroupedPreview} p @param {GroupedEvidence["result"]} r */
function validateResult(p,r) {
  exact(r,(selecting?"selection_direction ":"")+"direction verdict common excluded cells groups evidence");
  const d=p.design;
  if ("steps" in d) check("selection_direction" in r &&
    r.selection_direction===(d.select==="loss"?"minimize":"maximize"));
  const metric="steps" in d?d.measure:d.metric;
  check(typeof r.evidence==="string" && sha.test(r.evidence) &&
    r.direction===(metric==="loss"?"minimize":"maximize") &&
    Array.isArray(r.cells) && r.cells.length===p.units.length*d.groups.length &&
    Array.isArray(r.groups) && r.groups.length===d.groups.length &&
    Array.isArray(r.common) && Array.isArray(r.excluded));
  const n=r.common.length;
  check(r.verdict===(n<2?"INSUFFICIENT":"steps" in d || d.split==="test"?"DESCRIPTIVE":"RANKED"));
  for (const [i,c] of r.cells.entries()) {
    const group=Math.floor(i/p.units.length),unit=p.units[i%p.units.length];
    const member=d.groups[group].members.find(m=>m.unit===unit);
    check(c && c.group===group && c.unit===unit && c.id===(member?.id ?? null));
    if ("checks" in c && "steps" in d) {
      selection.validate(c,d,library.find(t=>t.id===c.id));
      continue;
    }
    exact(c,"group unit id status line offset length value");
    check("value" in c && "split" in d &&
      (member?["OK","NO_STEP","NO_SPLIT","NO_VALUE"].includes(c.status):c.status==="NO_MEMBER") &&
      (c.status==="OK"?Number.isFinite(c.value):c.value===null));
    const row=c.status==="OK" || c.status==="NO_VALUE";
    check("line" in c && (row?c.line!==null && count(c.line) && c.line>0 && c.offset!==null && count(c.offset) &&
        c.length!==null && count(c.length,1024) && c.length>0:
      c.line===null && c.offset===null && c.length===null));
  }
  const common=p.units.filter(u=>r.cells.every(c=>c.unit!==u || c.status==="OK"));
  check(same(r.common,common) && same(r.excluded,p.units.filter(u=>!common.includes(u))));
  for (const [i,g] of r.groups.entries()) {
    exact(g,"group available n mean stdev delta_mean delta_stdev wins ties losses rank");
    check(g.group===i && g.n===n && g.available===r.cells.filter(c=>c.group===i && c.status==="OK").length &&
      [g.wins,g.ties,g.losses].every(v=>count(v,n)) &&
      g.wins+g.ties+g.losses===(i && n>=2?n:0) &&
      (n>=2?Number.isFinite(g.mean) && Number.isFinite(g.stdev):g.mean===null && g.stdev===null) &&
      (n>=2 && i?Number.isFinite(g.delta_mean) && Number.isFinite(g.delta_stdev):
        g.delta_mean===null && g.delta_stdev===null) &&
      (r.verdict==="RANKED"?g.rank!==null && count(g.rank,r.groups.length) && g.rank>0:g.rank===null));
  }
}

/** @param {GroupedDesign} d */
function context(d) {
  if ("steps" in d) return html`<p>按${axes[d.axis]}配对 · 验证集选步
    ${metrics[d.select]}（${d.select==="loss"?"取最低":"取最高"}，并列取最早） · 测试集对照 ${metrics[d.measure]}
    <br>候选步号 · ${d.steps.join("、")}</p>`;
  return html`<p>按${axes[d.axis]}配对 · ${splits[d.split]} · ${metrics[d.metric]}（${d.metric}） · 步号 ${d.step}</p>`;
}

/** @param {GroupedPreview} p */
function sources(p) {
  const d=p.design;
  let index=0;
  return html`<div class="cohort-sources">
    ${d.groups.map((g,i)=>g.members.map(m=>{
      const s=p.sources[index++];
      return html`<article>
        <h3>${i?"候选 "+i:"基线"} · ${g.label} · ${axes[d.axis]} ${m.unit}</h3>
        <p>${s.label} · ${s.format.toUpperCase()} · 片段 ${s.segment}</p>
        <p class="${s.n?"micro":"warn"}">${"steps" in d?"验证集":splits[d.split]} ${s.rows} 行 · 指标有效 ${s.n} 行 ·
          ${s.rows?"步号 "+s.first_step+" 至 "+s.last_step:"无此拆分或片段"}</p>
        <dl>${[["资料 ID",s.id],["文件 SHA-256",s.sha256],["核验回执",s.receipt]].map(([key,value])=>
          html`<div><dt>${key}</dt><dd><code>${value}</code></dd></div>`)}
        </dl>
      </article>`;
    }))}
  </div><p class="micro">来源预览 SHA-256</p><code class="cohort-digest">${p.digest}</code>`;
}

const download=()=>button("cohort-design","下载方案 JSON","down","small");

/** @param {GroupedPreview} p */
function confirmation(p) {
  return html`<section id="cohort-review" class="panel pad section" tabindex="-1">
    <header class="spread"><h2>2 · 核对分组与来源</h2>${download()}</header>
    ${context(p.design)}
    <p>编号并集 · ${p.units.join("、")}</p>
    <p class="micro">下列计数覆盖对应片段和拆分的全部记录。步号在范围内，也可能没有该步或指标。</p>
    ${sources(p)}
    ${selecting && note("提交后逐份按验证集选步，只对照对应步的测试指标。日志无法证明测试时使用了对应的模型权重。")}
    <label class="cohort-consent"><input type="checkbox" id="cohort-consent">
      我已核对文件、片段与编号的对应关系，确认各组的数据拆分、预处理、指标定义、单位和步号含义可比。${selecting && "我也核对了训练预算、选步规则和同一步对应的模型权重。"}
    </label>
    <button class="btn primary" type="button" id="cohort-confirm" data-action="cohort-confirm" disabled>
      ${selecting?"确认选步并查看测试集对照":"确认并计算"}
    </button>
  </section>`;
}

/** @param {CohortCell} cell @param {string} label */
function point(cell,label) {
  return html`<td data-label="${label}">${cell.status==="OK"?html`<strong>${cell.value}</strong>`:
    html`<span class="warn">${missing[cell.status]}</span>`}
    ${cell.line!==null && html`<span class="sub">行 ${cell.line} · 偏移 ${cell.offset} B · 长度 ${cell.length} B</span>`}
    ${cell.id && html`<span class="sub">资料 ${short(cell.id)}</span>`}</td>`;
}

/** @param {MaybeNumber} value */
const number=value=>value===null?"—":String(value);

/** @param {GroupedEvidence} packet */
function results({preview:p,result:r}) {
  const d=p.design;
  const ranked=r.verdict==="RANKED";
  const enough=r.verdict!=="INSUFFICIENT";
  const label={INSUFFICIENT:"共同编号不足",DESCRIPTIVE:"测试集描述",RANKED:"验证集排名"};
  return html`<section id="cohort-result" class="panel pad section" tabindex="-1">
    <div class="spread"><h2>3 · ${label[r.verdict]}</h2>
      <div class="actions">${download()}${button("cohort-evidence","下载完整证据 JSON","down","primary small")}</div>
    </div>
    ${context(d)}
    <div class="cohort-samples">
      <div><strong>共同编号 · ${r.common.length} 个</strong><p>${r.common.join("、") || "无"}</p></div>
      <div><strong>已排除 · ${r.excluded.length} 个</strong><p>${r.excluded.join("、") || "无"}</p></div>
    </div>
    ${!enough && note("至少需要 2 个所有组都有有效值的编号。这里只列出覆盖情况和原始测量，不计算统计量或名次。","warn")}
    ${("steps" in d || d.split==="test") && note("测试集只做描述，不排名、不推荐参数。")}
    <h3>各组汇总</h3>
    <p class="micro">有效数含本组所有有效编号，n 仅计所有组共同有效的编号，每个编号等权。
      差值为候选减基线，标准差均为样本标准差。${r.direction==="maximize"?"原比例，越高越好。":"原损失单位，越低越好。"}
      ${ranked && "按全精度均值排名，同均值并列。"}— 表示不适用。</p>
    <div class="table-wrap" tabindex="0" role="region" aria-label="分组统计">
      <table class="cohort-table"><thead><tr><th scope="col">组名</th>
        ${ranked && html`<th scope="col">名次</th>`}
        <th scope="col">有效数</th><th scope="col">n</th><th scope="col">均值</th><th scope="col">标准差</th>
        <th scope="col">差值均值</th><th scope="col">差值标准差</th><th scope="col">胜 / 平 / 负</th>
      </tr></thead><tbody>${r.groups.map((g,i)=>html`<tr>
        <th scope="row">${d.groups[i].label}${!i && html`<span class="sub">基线</span>`}</th>
        ${ranked && html`<td data-label="名次">${g.rank}</td>`}
        <td data-label="有效数">${g.available}</td><td data-label="n">${g.n}</td>
        <td data-label="均值">${number(g.mean)}</td><td data-label="标准差">${number(g.stdev)}</td>
        <td data-label="差值均值">${number(g.delta_mean)}</td><td data-label="差值标准差">${number(g.delta_stdev)}</td>
        <td data-label="胜 / 平 / 负">${i && enough?[g.wins,g.ties,g.losses].join(" / "):"—"}</td>
      </tr>`)}</tbody></table>
    </div>
    <h3>逐编号测量矩阵</h3>
    <p class="micro">${selecting?"逐步核对可查看各验证行与所选测试行的值和 SHA-256。缺测试值不改选。":"只对齐精确步号，不插值、不补零。"}原行号从 1 起，偏移从 0 起，长度含原行尾。</p>
    <div class="table-wrap" tabindex="0" role="region" aria-label="逐编号测量矩阵">
      <table class="cohort-table cohort-matrix"><thead><tr><th scope="col">${axes[d.axis]}</th>
        ${d.groups.map(g=>html`<th scope="col">${g.label}</th>`)}</tr></thead>
        <tbody>${p.units.map((unit,j)=>html`<tr>
          <th scope="row">${axes[d.axis]} ${unit}<span class="sub ${r.common.includes(unit)?"good":"warn"}">${r.common.includes(unit)?"共同":"排除"}</span></th>
          ${d.groups.map((g,i)=>{
            const cell=r.cells[i*p.units.length+j];
            return "checks" in cell?selection.point(cell,g.label):point(cell,g.label);
          })}
        </tr>`)}</tbody>
      </table>
    </div>
    ${note("只描述已提供的记录，不能推断显著性、独立性或数据划分一致。请另行核对训练预算、检查点选择及测试集使用情况。")}
    <details><summary>复查各组来源与预览摘要</summary>${sources(p)}</details>
    <p class="micro">完整证据 SHA-256 · 下载含资料标签与来源信息，请私下保管。</p>
    <code class="cohort-digest">${r.evidence}</code>
    ${selecting && html`<details class="selection-verify"><summary>在本机重新核验证据</summary>
      <p>将完整证据放在私有目录。使用原控制根或已核对的恢复根和原始资料，将下方的 ROOT 与 FILE 分别替换为控制根和证据文件路径。</p>
      <code>labmoor controller --home "ROOT" series-select --verify "FILE"</code>
    </details>`}
  </section>`;
}

/** @param {ReturnType<typeof html>} section @param {string} id */
function show(section,id) {
  mount(byId("cohort-output"),section);
  const target=byId(id);
  target.focus({preventScroll:true});
  target.scrollIntoView({block:"start"});
}

/** @param {HTMLFormElement} form */
export async function preview(form) {
  clear();
  const input=design(form);
  if (!input) return;
  const at=revision;
  mount(byId("cohort-output"),html`<p role="status">正在核对所选的本机指标文件…</p>`);
  const {value:packet,raw}="steps" in input?await selectionPreview(input):
    {value:await control("series-cohort",{design:input}),raw:""};
  if (at!==revision || !current() || !form.isConnected) return;
  exact(packet,"preview");
  validatePreview(packet.preview,input);
  if (packet.preview.format==="local-selection-1") await selection.verifyPreview(packet.preview,raw);
  if (at!==revision || !current() || !form.isConnected) return;
  review=packet.preview;
  show(confirmation(review),"cohort-review");
}

async function confirm() {
  const ok=byId("cohort-consent");
  const form=byId("cohort-design");
  if (!review || !(ok instanceof HTMLInputElement) || !ok.checked || !(form instanceof HTMLFormElement)) return;
  const input=design(form);
  if (!input) { clear();return; }
  validatePreview(review,input);
  const prior=review;
  clear();
  const at=revision;
  mount(byId("cohort-output"),html`<p role="status">正在重新核对原件并计算共同编号…</p>`);
  const response=await cohortEvidence(input,prior.digest);
  if (at!==revision || !current() || !form.isConnected) return;
  exact(response.value,"preview result");
  const {preview:p,result}=response.value;
  validatePreview(p,input);
  check(p.digest===prior.digest && JSON.stringify(p)===JSON.stringify(prior));
  validateResult(p,result);
  if (p.format==="local-selection-1") {
    await selection.verifyEvidence(response.value,response.raw);
  }
  if (at!==revision || !current() || !form.isConnected) return;
  evidence=response;
  review=p;
  show(results(response.value),"cohort-result");
}

/** @param {string} key @param {HTMLFormElement} form */
async function segments(key,form) {
  const series=field(form,"file-"+key).value;
  const item=library.find(t=>t.id===series);
  if (!item) return;
  const at=revision;
  const {series:t,summary}=await control("series-info",{series});
  if (revision!==at || !current() || !form.isConnected || field(form,"file-"+key).value!==series) return;
  if (!summary || t.id!==series || t.state!=="READY" || t.receipt!==item.receipt ||
      t.sha256!==item.sha256 || summary.rows!==item.rows) throw new LocalError("SERIES_CHANGED");
  const panel=byId("cohort-hint-"+key);
  mount(panel,html`<details open><summary>${item.label} · 按拆分查看片段</summary>
    ${[...new Set(summary.groups.map(g=>g.segment))].map(segment=>html`<div class="inline">
      ${button("cohort-pick","选片段 "+segment,"","small",key+"-"+segment)}
      ${summary.groups.filter(g=>g.segment===segment).map(g=>html`<span>
        ${g.split==="train"?"训练集":splits[g.split]} · 步号 ${g.first_step} 至 ${g.last_step} · ${g.rows} 行
      </span>`)}
    </div>`)}
  </details>`);
  panel.querySelector("summary")?.focus();
}

/** @param {string} action @param {string} value @param {(filename:string,data:Blob)=>void} save */
export async function act(action,value,save) {
  if (!current()) return;
  if (action==="cohort-load") {
    clear();
    byId("cohort-file").click();
    return;
  }
  if (action==="cohort-discard") {
    clear();
    document.querySelector('[data-action="cohort-load"]')?.closest("button")?.focus();
    return;
  }
  if (action==="cohort-confirm") return confirm();
  if (action==="cohort-design" && review) {
    save(selecting?"selection-design.json":"cohort-design.json",new Blob([designText(review.design)],{type:"application/json"}));
    return;
  }
  if (action==="cohort-evidence" && evidence) {
    save(selecting?"selection-evidence.json":"cohort-evidence.json",new Blob([evidence.raw],{type:"application/json"}));
    return;
  }
  const form=byId("cohort-design");
  if (!(form instanceof HTMLFormElement)) return;
  if (action==="cohort-adopt" && pending) {
    const {axis,groups}=pending;
    const options="steps" in pending?
      {select:pending.select,measure:pending.measure,steps:pending.steps.join(", ")}:
      {metric:pending.metric,split:pending.split,step:String(pending.step)};
    clear();
    draft={...initial(),axis,...options,groups:groups.map(g=>({label:g.label,
      members:g.members.map(m=>({id:m.id,segment:String(m.segment),unit:String(m.unit)}))}))};
    mount(form,editor());
    mount(byId("cohort-match"),note("已替换分组，尚未提交。请检查分配，再预览并核对来源。"));
    field(form,"axis").focus();
    return;
  }
  // series-info includes test minima and maxima, even for a single test row.
  if (!selecting && action==="cohort-segments") return segments(value,form);
  const [i,j,segment]=value.split("-").map(Number);
  if (action==="cohort-pick") {
    const target=field(form,"segment-"+i+"-"+j);
    target.value=String(segment);
    edit(target);
    target.focus();
    return;
  }
  capture(form);
  const groups=draft.groups;
  const size=groups.flatMap(g=>g.members).length;
  const room=size<Math.min(library.length,24);
  let focus="axis";
  if (action==="cohort-reset") {
    if (!await open("重置比较方案",html`<p>将清空本页分组、预览和结果。已接收的指标文件仍会保留。</p>`,"重置方案")) return;
    draft=initial();
  }
  else if (action==="cohort-group" && groups.length<6 && room) {
    let index=1;
    while (groups.some(g=>g.label==="候选 "+index)) index++;
    focus="label-"+groups.length;
    groups.push({label:"候选 "+index,members:[blank()]});
  } else if (action==="cohort-remove" && i>0 && groups.length>2) {
    if (groups[i].members.some(m=>m.id) && !await open("移除候选组",
      html`<p>将移除「${groups[i].label}」的全部文件分配。已接收的指标文件仍会保留。</p>`,"移除组")) return;
    groups.splice(i,1);
    focus="label-"+Math.min(i,groups.length-1);
  } else if (action==="cohort-add" && room) {
    focus="file-"+i+"-"+groups[i].members.length;
    groups[i].members.push(blank());
  } else if (action==="cohort-drop" && groups[i].members.length>1) {
    groups[i].members.splice(j,1);
    focus="file-"+i+"-"+Math.min(j,groups[i].members.length-1);
  } else return;
  clear();
  mount(form,editor());
  field(form,focus).focus();
}
