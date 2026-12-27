// Selection and statistics are calculated only by the operator service.
import {LocalError} from "./api.js";
import {html,short} from "./common.js";
import {digest} from "./measurements.js";

export const errors={
  SELECTION_CHANGED:"选步记录或证据与核对的方案不符。请重新读取并核对来源。",
  SELECTION_REVIEW_REQUIRED:"选步方案或来源已变化。请重新预览并确认分组与来源。"
};
/** @param {LocalHealth} service */
export const supported=service=>service.role==="operator" && service.schema===8011 &&
  Array.isArray(service.features) && service.features.includes("local-selection-1");

/** @param {number[]} steps */
export const valid=steps=>Array.isArray(steps) && steps.length>=2 && steps.length<=8 &&
  steps.every((step,i)=>Number.isSafeInteger(step) && step>=0 && (!i || step>steps[i-1]));

/** @param {string} text */
export function parse(text) {
  const values=text.split(/[,，]/).map(value=>value.trim());
  return values.every(value=>/^\d+$/.test(value))?values.map(Number):[];
}

/** @param {unknown} ok */
function check(ok) {
  if (!ok) throw new LocalError("SELECTION_CHANGED");
}

/** @param {object} record @param {string} fields */
function exact(record,fields) {
  const names=fields.split(" ");
  check(record && typeof record==="object" && Object.keys(record).length===names.length &&
    names.every(name=>Object.hasOwn(record,name)));
}

// The service uses sorted keys, ASCII escapes and compact separators. All numbers
// in the preview (including step 0) are safe integers.
/** @param {object} value */
function canonical(value) {
  return JSON.stringify(value,(_,v)=>v && typeof v==="object" && !Array.isArray(v)?
    Object.fromEntries(Object.keys(v).sort().map(key=>[key,v[key]])):v)
    .replace(/[^\x20-\x7e]/g,c=>"\\u"+c.charCodeAt(0).toString(16).padStart(4,"0"));
}

/** @param {SelectionPreview} preview @param {string} raw */
export async function verifyPreview(preview,raw) {
  const {digest:expected,...body}=preview;
  check(raw===canonical({preview}) && expected===await digest(new TextEncoder().encode(canonical(body))));
}

/** @param {GroupedEvidence} value @param {string} raw */
export async function verifyEvidence(value,raw) {
  // Normalize decimal tokens only for the closed-envelope check. Hash and save
  // the original spelling so Python 1.0, -0.0 and exponents survive a download.
  check(raw.length<=120*1024);
  const normalized=raw.replace(/("(?:value|(?:delta_)?(?:mean|stdev))":)([-+.eE0-9]+)/g,
    (_,key,n)=>key+String(Number(n)));
  check(normalized===canonical(value));
  const stamp=',"evidence":"'+value.result.evidence+'"';
  check(raw.includes(stamp) && value.result.evidence===await digest(new TextEncoder().encode(raw.replace(stamp,""))));
}

/** @param {SelectionReading} point @param {number} step @param {SeriesItem} item */
function reading(point,step,item) {
  exact(point,"step status value line offset length sha256");
  const {line,offset,length,status,sha256,value}=point;
  check(point.step===step && ["OK","NO_STEP","NO_VALUE"].includes(status) &&
    (status==="OK"?Number.isFinite(value):value===null));
  if (status==="NO_STEP") {
    check(line===null && offset===null && length===null && sha256===null);
    return;
  }
  const header=Number(item.format==="csv");
  check(line!==null && Number.isSafeInteger(line) && line>header && line<=item.rows+header &&
    offset!==null && Number.isSafeInteger(offset) && offset>=line-1 &&
    length!==null && Number.isSafeInteger(length) && length>0 && length<=1024 && offset+length<=item.size &&
    typeof sha256==="string" && /^[a-f0-9]{64}$/.test(sha256));
}

/** @param {SelectionCell} cell @param {SelectionDesign} design @param {SeriesItem|undefined} item */
export function validate(cell,design,item) {
  exact(cell,"group unit id checks chosen tied test status");
  const {checks,chosen,tied,test,status}=cell;
  check(Array.isArray(checks));
  if (!item) {
    check(cell.id===null && status==="NO_MEMBER" && !checks.length && chosen===null && tied===0 && test===null);
    return;
  }
  check(checks.length===design.steps.length);
  checks.forEach((point,index)=>reading(point,design.steps[index],item));
  if (checks.some(point=>point.status!=="OK")) {
    check(status==="INCOMPLETE_VAL" && chosen===null && tied===0 && test===null);
    return;
  }
  if (chosen===null || !test) throw new LocalError("SELECTION_CHANGED");
  check(design.steps.includes(chosen) && Number.isSafeInteger(tied) && tied>=1 && tied<=checks.length);
  reading(test,chosen,item);
  check(status===({OK:"OK",NO_STEP:"NO_TEST_STEP",NO_VALUE:"NO_TEST_VALUE"})[test.status]);
}

const missing={NO_MEMBER:"未分配文件",INCOMPLETE_VAL:"验证记录不全，未选步",
  NO_TEST_STEP:"所选步缺测试行",NO_TEST_VALUE:"所选步缺测试指标"};

/** @param {SelectionReading} row @param {string} label */
function readingDetails(row,label) {
  return html`<div class="selection-reading">
    <strong>${label} · 步 ${row.step}</strong>
    ${row.status==="OK"?row.value:html`<span class="warn">${row.status==="NO_STEP"?"缺行":"缺指标"}</span>`}
    ${row.line!==null && html`<span class="sub">行 ${row.line} · 偏移 ${row.offset} B · 长度 ${row.length} B</span>
      <code>${row.sha256}</code>`}
  </div>`;
}

/** @param {SelectionCell} cell @param {string} label */
export function point(cell,label) {
  const {chosen,checks,tied,status,test}=cell;
  return html`<td class="selection-cell" data-label="${label}">
    <div>
      ${status==="OK"?html`<strong>测试 ${test?.value}</strong>`:
        html`<span class="warn">${missing[status]}</span>`}
      ${chosen!==null && html`<span class="sub">选步 ${chosen} · 验证 ${checks.find(p=>p.step===chosen)?.value}
        ${tied>1 && html`<b> · ${tied} 步并列取最早</b>`}</span>`}
      ${cell.id && html`<span class="sub">资料 ${short(cell.id)}</span>
        <details><summary aria-label="逐步核对 · ${label} · 编号 ${cell.unit}">逐步核对</summary>
          ${checks.map(p=>readingDetails(p,p.step===chosen?"验证 · 选中":"验证"))}
          ${test && readingDetails(test,"测试")}
        </details>`}
    </div>
  </td>`;
}
