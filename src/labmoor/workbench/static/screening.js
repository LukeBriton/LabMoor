// One operator preview on one frozen report. The service owns eligibility, ranking and selection.
import {control,LocalError} from "./api.js";
import {button,byId,hash,html,icon,metricLabel,mount,note,option,pairRow} from "./common.js";
import {open} from "./dialogs.js";
import {exclusions,taskLink} from "./paired.js";
import {input,numbers,projectName,rate} from "./planner.js";

const labels={val_loss:"验证损失",accuracy:"准确率",f1:"宏平均 F1",uar:"UAR"};
const blockers={
  SCREEN_GROUPS:"同一轮数下至少要有两档学习率。请改选轮数，或另存报告。",
  SCREEN_SEEDS:"所有学习率至少要有两个共同种子才能排名。请核对下方排除原因。",
  SCREEN_RUNTIME:"训练程序或运行环境无法与当前控制器核对。只能查阅历史结果。",
  SCREEN_NEW_SEEDS:"若要复验，请填写新种子，再计算排名。",
  SCREEN_REUSED:"新种子与原报告重复。请避开报告里所有轮次的种子。",
  SCREEN_GRID:"入选学习率超过 4 档或组合超过 16 项。请减少保留档数或新种子数。"
};
const warnings={
  INCOMPLETE:"部分种子已排除，结果可能偏向容易完成的任务。",
  SINGLE_SEED:"仅有一个共同种子，无法估计样本标准差。",
  NO_PAIRS:"没有共同种子，无法估计均值和样本标准差。",
  TIED_CUTOFF:"截止位并列，实际入选数超过预设档数。",
  IGNORED_EPOCHS:"其他目标轮数的任务不参与排名。",
  SELECTION_BIAS:"在同一验证集上筛选可能高估表现。排名仅供探索，不能证明统计显著性或真实数据上的收益。"
};
const errors={
  INVALID_SEED_LIST:"请用逗号分隔新种子，每项为 0–999999 的整数。",
  INVALID_GRID:"请填写 1–8 个不同的新种子，每项为 0–999999 的整数。",
  INVALID_REQUEST:"请核对目标轮数、指标、保留档数和新种子。",
  PAIRED_RUNTIME_MISMATCH:"所选轮数包含不同的运行环境，无法共同排名。请核对任务来源。"
};
const digest=/^[0-9a-f]{64}$/;
/** @type {Screening|null} */
let shown=null;
let revision=0;

/** @param {LocalHealth} health */
export const supported=health=>health.role==="operator" && Array.isArray(health.features) &&
  health.features.includes("report-screening-1");

/** @param {ScreenMetric} metric */
const direction=metric=>metric==="val_loss"?"越低越好":"越高越好";

/** @param {LocalArchive} record */
export function panel(record) {
  const {groups}=record.comparison;
  const targets=[...new Set(groups.map(g=>g.epochs))].sort((a,b)=>a-b);
  const first=targets.find(n=>groups.filter(g=>g.epochs===n).length>1) ?? targets[0];
  const seeds=[...new Set(record.tasks.map(t=>t.seed))].sort((a,b)=>a-b);
  shown=null;
  return html`<section id="local-screening" class="panel pad section" aria-labelledby="screen-title">
    <div class="spread">
      <h2 id="screen-title">自动筛选学习率</h2><span class="micro">只读预览 · 本机合成实验</span>
    </div>
    <p>按各档共同种子的末轮均值排名。只计入从头训练、成功完成且运行环境已核验的任务。截止位并列时全部入选。</p>
    <form id="screen-form">
      <label>筛选轮数
        <select name="epochs">${targets.map(n=>option(String(n),n+" 轮",String(first)))}</select>
      </label>
      <label>排序指标
        <select name="metric">${Object.entries(labels).map(([key,label])=>
          option(key,label+" · "+direction(/** @type {ScreenMetric} */(key)),"val_loss"))}</select>
      </label>
      <label>保留档数
        <select name="top">${[1,2,3,4].map(n=>option(String(n),"前 "+n+" 档","1"))}</select>
      </label>
      <label>复验新种子（选填）
        <input id="screen-seeds" name="seeds" autocomplete="off" maxlength="90"
          aria-describedby="screen-hint" placeholder="留空只查看排名">
      </label>
      <button class="btn primary" type="submit">${icon("search")}计算排名</button>
    </form>
    <p class="micro" id="screen-hint">用逗号分隔 1–8 个不同的整数（0–999999）。本报告已用 ${seeds.join("、")}。</p>
    <div id="screen-output"></div>
  </section>`;
}

/** @param {LocalArchive} record @param {Screening} s */
function observations(record,s) {
  return html`<details class="screen-values">
    <summary>逐种子末轮值与排除原因</summary>
    ${s.seeds.map(seed=>html`<div class="screen-seed" data-seed="${seed}">
      <strong>种子 ${seed}<span class="sub">${s.used_seeds.includes(seed)?"计入各档":"各档均排除"}</span></strong>
      <ul>${s.groups.map(g=>{
        const v=g.values.find(item=>item.seed===seed);
        if (!v) throw new LocalError("REPORT_CHANGED");
        return html`<li>
          <span>学习率 ${rate(g.rate)}</span>
          <span class="${v.reason?"warn":""}" title="${v.reason || v.value}">
            ${v.reason?exclusions[v.reason]:metricLabel(v.value)}</span>
          ${v.task && taskLink(record,v.task)}
        </li>`;
      })}</ul>
    </div>`)}
  </details>`;
}

/** @param {Screening} s */
function ranking(s) {
  return html`<div class="table-wrap" tabindex="0" role="region" aria-label="学习率筛选结果">
    <table class="screen-ranks"><thead><tr>
      <th scope="col">名次</th><th scope="col">学习率</th><th scope="col">均值</th>
      <th scope="col">样本标准差</th><th scope="col">筛选</th>
    </tr></thead><tbody>${s.groups.map(g=>html`<tr data-rate="${g.rate}" data-selected="${String(g.selected)}">
      <td>${g.rank ?? "—"}</td><th scope="row">${rate(g.rate)}</th>
      <td title="${g.mean}">${metricLabel(g.mean)}</td><td title="${g.stdev}">${metricLabel(g.stdev)}</td>
      <td>${g.selected?"入选":g.rank===null?"—":"未选"}</td>
    </tr>`)}</tbody></table>
  </div>`;
}

/** @param {LocalArchive} record @param {Screening} s */
function results(record,s) {
  const p=s.proposal;
  return html`<div class="screen-results">
    <div class="spread">
      <h3 id="screen-result" tabindex="-1">${s.epochs} 轮 · ${labels[s.metric]}（${direction(s.metric)}）</h3>
      ${button("screen","下载筛选 JSON","down","small","download")}
    </div>
    <p><strong>${s.n} 个共同种子</strong> ${s.used_seeds.join("、")} · 排除 ${s.missing} 个种子 · 其他轮数 ${s.ignored} 项</p>
    ${ranking(s)}
    <p class="micro">${s.metric==="val_loss"?"单位为 nat":"指标为 0–1 的比例"}。按原始均值排名。— 表示数据不足。</p>
    <ul class="screen-warnings">${s.warnings.map(w=>html`<li data-warning="${w}">${warnings[w] || w}</li>`)}</ul>
    ${p && html`<div class="spread screen-next">
      <div><strong>复验 ${p.rates.length*p.seeds.length} 项 · 每项 ${p.epochs} 轮</strong>
        <p>学习率 ${p.rates.map(rate).join("、")} × 新种子 ${p.seeds.join("、")}</p>
      </div>
      ${button("screen","核对复验草稿","right","primary","draft")}
    </div>`}
    ${s.blocker && html`<div class="spread screen-blocked" data-blocker="${s.blocker}">
      ${note(blockers[s.blocker],s.blocker==="SCREEN_NEW_SEEDS"?"info":"warn")}
      ${(s.blocker==="SCREEN_NEW_SEEDS" || s.blocker==="SCREEN_REUSED") &&
        button("screen","填写新种子","","small","seeds")}
    </div>`}
    ${observations(record,s)}
    <details><summary>筛选依据与摘要</summary>
      <dl class="facts">
        ${pairRow("原报告",hash(s.report))}
        ${pairRow("报告 SHA-256",hash(s.report_sha256))}
        ${pairRow("任务输入",hash(s.input_sha256))}
        ${pairRow("训练程序",hash(s.source))}
        ${pairRow("运行环境",s.runtime?hash(s.runtime):"无可核对的运行环境")}
        ${pairRow("筛选证据",hash(s.evidence))}
      </dl>
      <p class="micro">筛选结果不写回报告。JSON 含任务标识、数值和摘要，请私下保管。</p>
    </details>
  </div>`;
}

/** @param {LocalArchive} record @param {HTMLFormElement} form @returns {ScreenQuery} */
function query(record,form) {
  const seeds=input(form,"seeds");
  const metric=input(form,"metric");
  if (!Object.hasOwn(labels,metric)) throw new LocalError("INVALID_REQUEST");
  return {report:record.report.id,epochs:Number(input(form,"epochs")),top:Number(input(form,"top")),
    metric:/** @type {ScreenMetric} */(metric),...(seeds?{seeds:numbers(seeds)}:{})};
}

/** @param {number[]} a @param {number[]} b */
const same=(a,b)=>Array.isArray(a) && a.length===b.length && a.every((item,i)=>item===b[i]);

/** Bind the response to the displayed report and the operator's choices.
 * @param {LocalArchive} record @param {ScreenQuery} q */
async function read(record,q) {
  const {screen:s}=await control("report-screen",q);
  const {report:r}=record;
  const p=s.proposal;
  if (s.format!=="report-screening-1" || s.report!==r.id || s.report_sha256!==r.sha256 ||
      s.input_sha256!==r.input_sha256 || s.project!==r.project || s.source!==record.comparison.source ||
      s.epochs!==q.epochs || s.metric!==q.metric || s.top!==q.top || !digest.test(s.evidence) ||
      s.direction!==(q.metric==="val_loss"?"minimize":"maximize") || !same(s.replication_seeds,q.seeds ?? []) ||
      s.n!==s.used_seeds.length || s.n+s.missing!==s.seeds.length ||
      (s.blocker===null)!==(p!==null) || (s.blocker!==null && !Object.hasOwn(blockers,s.blocker)) ||
      (p && (Object.keys(p).length!==5 || p.project!==r.project || p.epochs!==q.epochs || p.priority!==5 ||
        !digest.test(s.runtime || "") || !q.seeds || !same(p.seeds,q.seeds) ||
        !same(p.rates,s.groups.filter(g=>g.selected).map(g=>g.rate))))) throw new LocalError("REPORT_CHANGED");
  return s;
}

export function clear() {
  revision++;
  shown=null;
  byId("screen-output").replaceChildren();
}

/** @param {LocalArchive} record @param {HTMLFormElement} form */
export async function preview(record,form) {
  clear();
  const output=byId("screen-output");
  const initial=revision;
  try {
    const q=query(record,form);
    const s=await read(record,q);
    if (!form.isConnected || initial!==revision) return;
    mount(output,results(record,s));
    shown=s;
  } catch (error) {
    if (!(error instanceof LocalError) || !Object.hasOwn(errors,error.code)) throw error;
    if (!form.isConnected || initial!==revision) return;
    const message=errors[/** @type {keyof typeof errors} */(error.code)];
    mount(output,html`<div role="alert" id="screen-result" tabindex="-1">${note(message+" · "+error.code,"bad")}</div>`);
  }
  const target=byId("screen-result");
  target.focus({preventScroll:true});
  target.scrollIntoView({block:"nearest"});
}

/** @param {LocalArchive} record */
export function result(record) {
  if (!shown || shown.report!==record.report.id || shown.report_sha256!==record.report.sha256) {
    throw new LocalError("REPORT_CHANGED");
  }
  return shown;
}

/** @param {LocalArchive} record @param {LocalProject[]} projects @param {()=>string} once */
export async function create(record,projects,once) {
  const s=result(record),p=s.proposal,form=byId("screen-form");
  if (!p || s.blocker || !(form instanceof HTMLFormElement)) return;
  const current=()=>shown===s && form.isConnected && location.hash==="#report/"+s.report &&
    document.visibilityState==="visible";
  if (!current()) return;
  const accepted=await open("核对复验草稿",html`
    <h3>${projectName(projects,p.project)} · ${p.rates.length*p.seeds.length} 项本机 CPU 实验</h3>
    <dl class="facts screen-review">
      ${pairRow("项目 ID",html`<code>${p.project}</code>`)}
      ${pairRow("学习率",p.rates.map(rate).join("、"))}
      ${pairRow("新种子",p.seeds.join("、"))}
      ${pairRow("每项轮数",p.epochs)}
      ${pairRow("优先级",p.priority)}
      ${pairRow("筛选条件",labels[s.metric]+" · "+direction(s.metric)+" · 前 "+s.top+" 档（含并列）")}
      ${pairRow("原报告",hash(s.report))}
      ${pairRow("训练程序",hash(s.source))}
      ${pairRow("运行环境",hash(s.runtime))}
    </dl>
    <p>筛选证据 SHA-256</p>
    <pre class="code-block confirm-digest">${s.evidence}</pre>
    ${note("新种子只在本报告内查重。独立草稿不保存报告或筛选来源，请另存证据。")}
    <p>从头训练，无前置任务或检查点。仍须分别批准和入队。</p>`,
    "确认创建草稿","primary","我已核对项目和全部复验参数");
  if (!accepted || !current()) return;
  const fresh=await read(record,query(record,form));
  if (!current()) return;
  if (fresh.evidence!==s.evidence) throw new LocalError("REPORT_CHANGED");
  clear();
  const {plan}=await control("draft",{...p,request:once()});
  if (plan.state!=="DRAFT" || plan.actor!=="operator" || plan.expires!==null || plan.after!==null ||
      plan.template || plan.continuation || plan.project!==p.project || plan.source!==s.source ||
      plan.runtime!==s.runtime || plan.epochs!==p.epochs || plan.priority!==p.priority ||
      !same(plan.rates,p.rates) || !same(plan.seeds,p.seeds) ||
      !/^[0-9a-f]{32}$/.test(plan.id) || !digest.test(plan.digest)) throw new LocalError("LOCAL_ERROR");
  return plan;
}
