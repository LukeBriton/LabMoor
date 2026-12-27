// A read-only view of one immutable report. Statistics and exclusions come from the service.
import {control, LocalError} from "./api.js";
import {
  button, byId, hash, html, link, metricLabel, mount, note, option, pairRow, short
} from "./common.js";
import {rate} from "./planner.js";

/** @typedef {LocalPairQuery & {sha:string;result:LocalPaired|null;problem:string}} Selection */
/** @type {Selection|null} */
let current=null;

/** @type {[LocalMetric,string][]} */
const metrics=[["loss","训练损失"],["val_loss","验证损失"],["accuracy","准确率"],["f1","宏平均 F1"],["uar","UAR"]];
export const exclusions={
  ABSENT:"报告中无此项",CANCELLED:"已取消",BLOCKED:"已阻塞",INTERRUPTED:"已中断",FAILED:"失败",
  CONTINUATION:"从检查点续训",RUNTIME_UNVERIFIED:"运行环境未核验"
};
const warnings={
  INCOMPLETE:"仅计入两侧都符合条件的种子。未配对的记录可能使结果偏向较易完成的任务。",
  SINGLE_SEED:"只有一对记录，无法估计样本标准差。",
  NO_PAIRS:"没有可用的配对，均值和样本标准差均无法估计。"
};
const failures={
  PAIRED_GROUP_MISSING:"所选轮次缺少对应的学习率组。请重新读取报告并核对选择。",
  PAIRED_RUNTIME_MISMATCH:"两组任务包含不同的运行环境，不能合并配对。请检查各项来源和运行环境摘要。"
};

/** @param {LocalArchive} record @param {number} epochs */
function rates(record,epochs) {
  return record.comparison.groups.filter(g=>g.epochs===epochs).map(g=>g.rate).sort((a,b)=>a-b);
}

/** @param {LocalArchive} record */
function choices(record) {
  const {id,sha256}=record.report;
  const counts=[...new Set(record.comparison.groups.map(g=>g.epochs))]
    .filter(n=>rates(record,n).length>1).sort((a,b)=>a-b);
  if (!counts.length) {
    current=null;
    return null;
  }
  if (current?.report!==id || current.sha!==sha256) {
    const epochs=counts[0];
    const [baseline,candidate]=rates(record,epochs);
    current={report:id,epochs,baseline,candidate,sha:sha256,result:null,problem:""};
  }
  return {selection:current,counts};
}

/** @param {number} n */
const rateText=n=>rate(n)+"（"+n+"/1000）";

/** @param {LocalMetric} key */
const loss=key=>key==="loss" || key==="val_loss";

/** @param {LocalMetric} key @param {number|null} value @param {boolean} [signed] */
function change(key,value,signed=true) {
  if (value===null) return "—";
  return (signed && value>0?"+":"")+metricLabel(loss(key)?value:100*value);
}

/** @param {LocalMetric} key @param {number} value */
const observed=(key,value)=>loss(key)?metricLabel(value):metricLabel(value*100)+"%";

/** @param {LocalPaired} data */
function summary(data) {
  return html`<div class="table-wrap" role="region" tabindex="0" aria-label="各指标的配对差值统计">
    <table class="paired-means">
      <thead><tr><th scope="col">指标</th><th scope="col">平均差值</th><th scope="col">样本标准差</th></tr></thead>
      <tbody>${metrics.map(([k,label])=>html`<tr data-metric="${k}">
        <th scope="row">${label}<span>${loss(k)?"nat":"百分点"}</span></th>
        <td>${change(k,data.metrics[k].mean)}</td>
        <td>${change(k,data.metrics[k].stdev,false)}</td>
      </tr>`)}</tbody>
    </table>
  </div>`;
}

/** @param {LocalPaired} data @param {LocalPaired["pairs"][number]} row @param {number} index */
function pairValues(data,row,index) {
  const {baseline:b,candidate:c}=row;
  return html`<details class="paired-seed" data-pair-seed="${row.seed}" ${index===0?"open":""}>
    <summary>种子 ${row.seed}<span>验证损失差 ${change("val_loss",row.delta.val_loss)} nat</span></summary>
    <div class="inline">
      ${link("report/"+data.report+"/"+b.task,"基线曲线 "+short(b.task,8),"chart")}
      ${link("report/"+data.report+"/"+c.task,"候选曲线 "+short(c.task,8),"chart")}
    </div>
    <div class="table-wrap" role="region" tabindex="0" aria-label="种子 ${row.seed} 的末轮指标和差值">
      <table><thead><tr><th scope="col">指标</th><th scope="col">基线值</th><th scope="col">候选值</th>
        <th scope="col">差值</th></tr></thead>
        <tbody>${metrics.map(([k,label])=>html`<tr data-metric="${k}">
          <th scope="row">${label}</th>
          <td title="${b.point[k]}">${observed(k,b.point[k])}</td>
          <td title="${c.point[k]}">${observed(k,c.point[k])}</td>
          <td>${change(k,row.delta[k])} <span class="paired-unit">${loss(k)?"nat":"个百分点"}</span></td>
        </tr>`)}</tbody>
      </table>
    </div>
  </details>`;
}

/** @param {LocalArchive} record @param {string} id */
export function taskLink(record,id) {
  const t=record.tasks.find(t=>t.id===id);
  return t && t.epoch>0?link("report/"+record.report.id+"/"+id,"曲线 "+short(id,8),"chart"):
    link("task/"+id,"原任务 "+short(id,8),"flask");
}

/** @param {LocalArchive} record @param {LocalPairExclusion} item @param {string} label */
function side(record,item,label) {
  return html`<div class="inline">
    <span>${label} · ${item.reason?exclusions[item.reason]:"符合条件"}</span>
    ${item.task && taskLink(record,item.task)}
  </div>`;
}

/** @param {LocalArchive} record @param {LocalPaired} data */
function omissions(record,data) {
  return html`${data.excluded.length>0 && html`<h3>未配对的种子</h3>
    <ul class="paired-omissions">${data.excluded.map(row=>html`<li data-excluded="${row.seed}">
      <strong>种子 ${row.seed}</strong>
      ${side(record,row.baseline,"基线")}${side(record,row.candidate,"候选")}
    </li>`)}</ul>`}
    ${data.ignored.length>0 && html`<details class="paired-other">
      <summary>范围外的任务（${data.ignored.length}）</summary>
      <p class="micro">学习率或轮数不在本次选择内，未计入种子总数。</p>
      <ul>${data.ignored.map(row=>html`<li class="spread">
        <span>种子 ${row.seed} · 学习率 ${rate(row.rate)} · ${row.epochs} 轮</span>
        ${taskLink(record,row.task)}
      </li>`)}</ul>
    </details>`}`;
}

/** @param {LocalArchive} record @param {LocalPaired} data */
function results(record,data) {
  return html`<div class="paired-output">
    <div class="spread">
      <div><h3 id="paired-result" tabindex="-1">${data.epochs} 轮 · 候选 ${rate(data.candidate)} − 基线 ${rate(data.baseline)}</h3>
        <p class="paired-count">共 ${data.total} 个种子 · <strong>${data.n} 对计入</strong> · ${data.missing} 个未配对</p>
      </div>
      ${button("paired","下载配对 JSON","down","small","download")}
    </div>
    <div class="local-warnings">${data.warnings.map(w=>note(w==="INCOMPLETE" && !data.n?
      "每个种子至少有一侧不符合配对条件，具体原因见下方记录。":warnings[w] || w,"warn"))}</div>
    ${data.n>0 && html`<p class="micro">负值表示候选值较低。准确率、F1 和 UAR 的差值用百分点表示。
      例如比例增加 0.02 对应增加 2 个百分点。— 表示无法估计。</p>
      ${summary(data)}
      <h3>查看每对的末轮值</h3>
      ${data.pairs.map((row,i)=>pairValues(data,row,i))}`}
    ${omissions(record,data)}
    <details class="paired-proof"><summary>配对依据与摘要</summary>
      <dl class="facts">
        ${pairRow("报告 SHA-256",hash(data.report_sha256))}
        ${pairRow("任务输入",hash(data.input_sha256))}
        ${pairRow("训练程序",hash(data.source))}
        ${pairRow("运行环境",data.runtime?hash(data.runtime):"无符合条件的运行环境摘要")}
        ${pairRow("配对证据",hash(data.evidence))}
      </dl>
    </details>
    <p class="micro">仅描述本报告中两组记录的差异。不同种子共享同一数据划分，不能据此推断统计显著性。
      JSON 含原始比例、任务标识和摘要，请私下保管。</p>
  </div>`;
}

/** @param {LocalArchive} record */
function contents(record) {
  const choice=choices(record);
  if (!choice) return html`<h2>按种子配对</h2>
    <p>此报告中没有同一轮数下的两档学习率。请在${link("tasks","任务中心")}选择相同轮数、不同学习率的任务并另存报告。</p>`;
  const {selection:s,counts}=choice;
  const values=rates(record,s.epochs);
  const same=s.baseline===s.candidate;
  return html`<div class="spread"><h2>按种子配对</h2><span class="micro">只读 · 候选减基线</span></div>
    <p>固定轮数，比较相同种子的末轮指标。仅计入两侧均从头训练、成功完成且运行环境可核对的记录。</p>
    <div class="paired-choices">
      <label>目标轮数
        <select id="pair-epochs">${counts.map(n=>option(String(n),n+" 轮",String(s.epochs)))}</select>
      </label>
      <label>基线学习率
        <select id="pair-baseline">${values.map(n=>option(String(n),rateText(n),String(s.baseline)))}</select>
      </label>
      <label>候选学习率
        <select id="pair-candidate">${values.map(n=>option(String(n),rateText(n),String(s.candidate)))}</select>
      </label>
      <div class="inline">
        ${button("paired","交换两组","","","swap",same)}
        ${button("paired","计算配对差值","compare","primary","read",same)}
      </div>
    </div>
    ${same && html`<p role="status" class="warn">请选择两档不同的学习率。</p>`}
    ${s.problem && html`<div id="paired-result" tabindex="-1" role="alert">${note(s.problem,"bad")}</div>`}
    ${s.result && results(record,s.result)}`;
}

/** @param {LocalArchive} record */
export function pairedPanel(record) {
  return html`<section id="local-paired" class="panel pad section">${contents(record)}</section>`;
}

/** @param {LocalArchive} record @param {Selection} selection @param {string} focus */
function refresh(record,selection,focus) {
  selection.result=null;
  selection.problem="";
  const panel=byId("local-paired");
  mount(panel,contents(record));
  const target=panel.querySelector(focus);
  if (target instanceof HTMLElement) target.focus({preventScroll:true});
}

/** @param {LocalArchive} record @param {HTMLSelectElement} field @param {boolean} locked */
export function pairFilter(record,field,locked) {
  const s=choices(record)?.selection;
  const slot=field.id.slice(5);
  if (!s || (slot!=="epochs" && slot!=="baseline" && slot!=="candidate")) return;
  if (locked) {field.value=String(s[slot]);return;}
  const value=Number(field.value);
  if (s[slot]===value) return;
  s[slot]=value;
  if (slot==="epochs") [s.baseline,s.candidate]=rates(record,value);
  refresh(record,s,"#"+field.id);
}

/** @param {LocalArchive} record @param {string} action */
export async function pairAction(record,action) {
  const s=choices(record)?.selection;
  if (!s || s.baseline===s.candidate) return null;
  if (action==="download") return s.result;
  if (action==="swap") {
    [s.baseline,s.candidate]=[s.candidate,s.baseline];
    refresh(record,s,'button[data-value="swap"]');
    return null;
  }
  if (action!=="read") return null;
  const {report,epochs,baseline,candidate}=s;
  try {
    const {paired:p}=await control("report-paired",{report,epochs,baseline,candidate});
    if (p.format!=="local-paired-1" || p.direction!=="candidate_minus_baseline" ||
        p.report!==report || p.report_sha256!==s.sha || p.input_sha256!==record.report.input_sha256 ||
        p.project!==record.report.project || p.source!==record.comparison.source ||
        p.epochs!==epochs || p.baseline!==baseline || p.candidate!==candidate ||
        p.pairs.length!==p.n || p.excluded.length!==p.missing || p.total!==p.n+p.missing ||
        !/^[a-f0-9]{64}$/.test(p.evidence)) throw new LocalError("REPORT_CHANGED");
    s.result=p;
    s.problem="";
  } catch (error) {
    if (!(error instanceof LocalError) || (error.code!=="PAIRED_GROUP_MISSING" &&
        error.code!=="PAIRED_RUNTIME_MISMATCH")) throw error;
    s.result=null;
    s.problem=failures[error.code]+" · "+error.code;
  }
  mount(byId("local-paired"),contents(record));
  const target=byId("paired-result");
  target.focus({preventScroll:true});
  target.scrollIntoView({block:"nearest"});
  return null;
}
