// Operator view only. The controller owns the trial evidence, statistics and target decision.
import {control,LocalError} from "./api.js";
import {byId,hash,html,icon,link,metricLabel,mount,note,option,pairRow,time,zone} from "./common.js";
import {open} from "./dialogs.js";
import {taskStatus} from "./monitor.js";
import {checkedReview,input,projectName,rate,watchGoal,watchMetrics} from "./planner.js";

/** @typedef {{plan:string,project:string,digest?:string,goal?:WatchScope}} Entry */
/** @typedef {{goal:WatchScope,watch:PlanWatch,tasks:LocalTask[]}} Observation */
/** @typedef {{plan:LocalPlan,metric:ScreenMetric,value:string,example:boolean,minutes:string,
 * result:Observation|null}} View */

/** @type {Entry|null} */
let entry=null;
/** @type {View|null} */
let view=null;
let revision=0;
const id=/^[0-9a-f]{32}$/;
const digest=/^[0-9a-f]{64}$/;

export const errors={
  WATCH_CHANGED:"计划、任务组合、指标或观察证据无法核对。请保留原台账，检查同一控制器的记录。",
  WATCH_UNAVAILABLE:"只有已入队且从头训练的普通计划可以观察。续训请到任务中心查看。",
  WATCH_THRESHOLD:"目标均值最多三位小数。准确率、F1 和 UAR 为 0–1，验证损失为 0–1000。"
};

/** @type {Record<PlanWatch["verdict"],[string,string]>} */
const decisions={
  IN_PROGRESS:["尚未结束","blue"],INCOMPLETE:["未全部成功","warn"],
  UNVERIFIED:["运行环境待核对","warn"],INSUFFICIENT_SEEDS:["种子不足","warn"],
  MET:["有学习率达标","good"],MISSED:["各档均未达标","warn"]
};
/** @type {Record<PlanWatch["next_step"],string>} */
const guidance={
  WAIT:"还有任务在排队或执行中。稍后刷新进度，查看最新轮次。",
  REVIEW_HOLDS:"请打开暂缓项的任务详情，核对调度安排。全局恢复不会解除单项暂缓。",
  CHECK_TRIALS:"打开未成功的组合，核对阻塞、取消或中断等原因。不要用其他组合代替缺失值。",
  CHECK_RUNTIME:"本计划缺少可核验的运行环境记录。可查原任务，暂不判断目标。",
  ADD_SEEDS:"每档至少需要两个种子。如需核对目标，请在新草稿中补足种子并另行审批。",
  REVIEW_RESULTS:"请核对各档末轮均值和种子间差异。可在结果对比页保存本次报告。",
  REVISIT_GRID:"请对照各个种子复查原定目标。如需调整参数，请另建草稿。"
};

/** @param {LocalHealth} service */
export const supported=service=>service.role==="operator" && [8009,8010,8011].includes(service.schema ?? 0) &&
  Array.isArray(service.features) && service.features.includes("plan-watch-1");

/** @param {WatchScope} q */
export const valid=q=>!!q && id.test(q.plan) && digest.test(q.digest) && Object.hasOwn(watchMetrics,q.metric) &&
  Number.isSafeInteger(q.threshold) && q.threshold>=0 && q.threshold<=(q.metric==="val_loss"?1000000:1000);

/** @param {WatchScope|undefined} a @param {WatchScope|undefined} b */
export const same=(a,b)=>a?.plan===b?.plan && a?.digest===b?.digest &&
  a?.metric===b?.metric && a?.threshold===b?.threshold;

/** Keep the metric, threshold and grant out of the URL and browser storage.
 * @param {Entry} source */
export function route(source) {
  entry=source;
  view=null;
  return "watch/"+source.plan;
}

/** Read decimal thousandths without a floating-point conversion or rounding.
 * @param {View} v */
function selection(v) {
  if (!/^(?:\d{1,4}(?:\.\d{1,3})?|\.\d{1,3})$/.test(v.value)) return null;
  const [whole,part=""]=v.value.split(".");
  const q={plan:v.plan.id,digest:v.plan.digest,metric:v.metric,
    threshold:Number(whole)*1000+Number(part.padEnd(3,"0"))};
  return valid(q)?q:null;
}

/** Use the separate operator task index for links only. These two reads may cross an epoch.
 * @param {LocalPlan} p @param {WatchScope} goal @returns {Promise<Observation>} */
async function observe(p,goal) {
  const {watch:w}=await control("plan-watch",goal);
  const rates=[...p.rates].sort((a,b)=>a-b), seeds=[...p.seeds].sort((a,b)=>a-b);
  if (!w || w.format!=="plan-watch-1" || w.plan_digest!==goal.digest || w.metric!==goal.metric ||
      w.threshold!==goal.threshold || w.direction!==(goal.metric==="val_loss"?"minimize":"maximize") ||
      w.epochs!==p.epochs || w.total!==seeds.length*rates.length || w.total_epochs!==p.epochs*w.total ||
      !digest.test(w.evidence) || !Object.hasOwn(decisions,w.verdict) || !Object.hasOwn(guidance,w.next_step) ||
      ![w.finished,w.succeeded,w.held,w.completed_epochs].every(n=>Number.isSafeInteger(n) && n>=0) ||
      w.succeeded>w.finished || w.finished+w.held>w.total || w.completed_epochs>w.total_epochs ||
      w.groups.length!==rates.length || w.trials.length!==w.total ||
      w.groups.some((g,i)=>g.rate!==rates[i] || !Number.isInteger(g.n) || g.n<0 || g.n>seeds.length ||
        (g.reached===null?g.mean!==null || g.stdev!==null:
          typeof g.reached!=="boolean" || !Number.isFinite(g.mean) || !Number.isFinite(g.stdev)))) {
    throw new LocalError("WATCH_CHANGED");
  }
  const {items,next}=await control("tasks",{project:p.project,plan:p.id,limit:20});
  if (next!==null || items.length!==w.total || new Set(items.map(t=>t.id)).size!==w.total) {
    throw new LocalError("WATCH_CHANGED");
  }
  const tasks=w.trials.map((t,i)=>{
    const task=items.find(item=>item.rate===t.rate && item.seed===t.seed);
    if (!task || task.plan!==p.id || task.project!==p.project || !id.test(task.id) ||
        task.continuation || task.epochs!==p.epochs || t.rate!==rates[Math.floor(i/seeds.length)] ||
        t.seed!==seeds[i%seeds.length] || !Number.isInteger(t.epoch) || t.epoch<0 || t.epoch>w.epochs ||
        (t.epoch===0?t.value!==null:!Number.isFinite(t.value)) || typeof t.held!=="boolean") {
      throw new LocalError("WATCH_CHANGED");
    }
    return task;
  });
  return {goal,watch:w,tasks};
}

/** Only explicit reads, never a background poll. Keep edits made during an in-flight response.
 * @param {string} key @param {LocalProject[]} projects */
export async function read(key,projects) {
  const start=revision;
  const previous=view?.plan.id===key?view:null;
  const origin=entry?.plan===key?entry:null;
  const {items,next}=await control("plans",{plan:key,limit:1});
  const p=items[0];
  if (!p || p.state!=="CONSUMED" || p.continuation) {
    view=null;
    return;
  }
  if (next!==null || items.length!==1 || p.id!==key || checkedReview(p).status!=="CONSUMED" ||
      !projects.some(row=>row.id===p.project) || (origin && (origin.project!==p.project ||
        (origin.digest && origin.digest!==p.digest))) || (previous && previous.plan.digest!==p.digest)) {
    throw new LocalError("WATCH_CHANGED");
  }
  const preset=origin?.goal;
  /** @type {View} */
  const nextView=previous || {plan:p,metric:preset?.metric ?? "accuracy",value:rate(preset?.threshold ?? 825),
    example:!preset,minutes:"15",result:null};
  const q=selection(nextView);
  if (!previous && preset && (!q || !same(q,preset))) throw new LocalError("WATCH_CHANGED");
  const result=q?await observe(p,q):null;
  if (start!==revision && previous) return;
  view={...nextView,plan:p,result};
}

/** @param {ScreenMetric} metric */
const hint=metric=>metric==="val_loss"?"0–1000 nat，均值不高于目标即达标。":"0–1 的比例，均值不低于目标即达标。";

/** @param {HTMLFormElement} form */
export function edit(form) {
  if (!view) return;
  if (form.id==="watch-share") {
    view.minutes=input(form,"minutes");
    return;
  }
  const metric=input(form,"metric");
  if (!Object.hasOwn(watchMetrics,metric)) throw new LocalError("INVALID_REQUEST");
  revision++;
  view.metric=/** @type {ScreenMetric} */(metric);
  view.value=input(form,"threshold");
  view.example=false;
  view.result=null;
  byId("watch-hint").textContent=hint(view.metric)+"最多三位小数。";
  byId("watch-submit").textContent="核对目标";
  mount(byId("watch-output"),pending());
}

function pending() {
  return html`<p class="watch-pending" role="status">目标已更改。请核对目标，再查看进度或签发观察授权。</p>`;
}

/** @param {HTMLFormElement} form */
export function validate(form) {
  if (!view) throw new LocalError("WATCH_UNAVAILABLE");
  if (view.metric!==input(form,"metric") || view.value!==input(form,"threshold")) edit(form);
  if (!selection(view)) throw new LocalError("WATCH_THRESHOLD");
}

export function focus() {
  const target=document.getElementById("watch-result");
  target?.focus({preventScroll:true});
  target?.scrollIntoView({block:"nearest"});
}

/** @param {PlanWatch} w */
function summary(w) {
  const [text,tone]=decisions[w.verdict];
  return html`<section class="panel pad watch-summary" aria-labelledby="watch-result">
    <div class="spread">
      <div class="inline">
        <h2 id="watch-result" tabindex="-1">${watchGoal(w)}</h2>
        <strong class="state ${tone}" data-verdict="${w.verdict}">${text}</strong>
      </div>
      <div class="inline micro">观察证据 ${hash(w.evidence)}</div>
    </div>
    <p data-advice="${w.next_step}">${guidance[w.next_step]}</p>
    <div class="watch-progress">
      <div>
        <div class="spread"><span>累计训练轮数</span><strong>${w.completed_epochs} / ${w.total_epochs}</strong></div>
        <div class="local-progress">
          <progress value="${w.completed_epochs}" max="${w.total_epochs}" aria-label="累计训练轮数"
            aria-valuetext="已记录 ${w.completed_epochs} 轮，计划 ${w.total_epochs} 轮"></progress>
        </div>
      </div>
      <dl>
        ${pairRow("已结束",w.finished+" / "+w.total)}
        ${pairRow("成功",w.succeeded)}
        ${pairRow("暂缓",w.held)}
      </dl>
    </div>
    <ul class="watch-groups" aria-label="各学习率末轮统计">${w.groups.map(g=>html`
      <li data-rate="${g.rate}" data-reached="${String(g.reached)}">
        <div class="spread"><strong>学习率 ${rate(g.rate)}</strong>
          <span>${g.reached===null?"暂不判断":g.reached?"达标":"未达标"}</span>
        </div>
        <dl>${pairRow("成功项",g.n)}
          ${pairRow("末轮均值",html`<span title="${g.mean}">${metricLabel(g.mean)}</span>`)}
          ${pairRow("样本标准差",html`<span title="${g.stdev}">${metricLabel(g.stdev)}</span>`)}
        </dl>
      </li>`)}</ul>
    <p class="micro">所有任务成功、运行环境可核验且每档至少两个种子时，按未舍入的末轮均值判断。— 表示数据不足。
      取消或中断也计入已结束，轮数只计实际记录。</p>
  </section>`;
}

/** @param {Observation} result */
function trials({watch:w,tasks}) {
  return html`<section class="panel watch-trials" aria-label="逐项观察">
    <header class="panel-heading">
      <div><h2>任务进度</h2>
        <p class="micro">显示每项最新一轮的${watchMetrics[w.metric]}。打开任务可查看曲线和调度记录。</p>
      </div>
      <button type="button" class="btn small" data-action="watch-compare">${icon("compare")}比较全部 ${w.total} 项</button>
    </header>
    <ul>${w.trials.map((t,i)=>html`<li data-watch-task="${tasks[i].id}">
      <strong>学习率 ${rate(t.rate)}<span class="sub">种子 ${t.seed}</span></strong>
      <div>${t.held?html`<span class="state warn">单项暂缓</span>`:taskStatus(t)}</div>
      <div class="local-progress">
        <progress max="${w.epochs}" value="${t.epoch}" aria-label="种子 ${t.seed} 的训练轮数"></progress>
        <span class="micro">${t.epoch} / ${w.epochs} 轮</span>
      </div>
      <span class="watch-value" title="${t.value}">${t.value===null?"暂无记录":metricLabel(t.value)}</span>
      <a href="#task/${tasks[i].id}" class="text-link" aria-label="查看学习率 ${rate(t.rate)}、种子 ${t.seed} 的任务详情">
        任务详情${icon("right",15)}
      </a>
    </li>`)}</ul>
  </section>`;
}

/** @param {string} minutes @param {Observation} result */
function results(minutes,result) {
  return html`${summary(result.watch)}
    <section class="panel pad watch-access" aria-label="观察授权">
      <div><h2>限时共享进度</h2>
        <p class="micro">允许 Agent 只读此计划的进度、参数和所选指标曲线。目标仅用于描述，不触发早停或重试。</p>
      </div>
      <form id="watch-share" class="local-share-terms">
        <label>有效时长（分钟）
          <input type="number" id="watch-minutes" name="minutes" min="1" max="1440" required
            value="${minutes}" aria-describedby="watch-term">
        </label>
        <button class="btn" type="submit">${icon("shield")}核对观察授权</button>
        <span class="micro" id="watch-term">1–1440 分钟，不自动续期</span>
      </form>
    </section>
    ${trials(result)}`;
}

/** @param {LocalProject[]} projects @param {LocalHealth} service */
export function content(projects,service) {
  if (!view) return html`<section class="panel pad">${note(errors.WATCH_UNAVAILABLE,"warn")}
    ${link("plans","返回草稿与审批","back")}</section>`;
  const {plan:p,metric,value,minutes,result,example}=view;
  return html`<section class="panel pad watch-setup" aria-label="观察范围">
    <div class="spread">
      <div class="inline"><h2>${projectName(projects,p.project)}</h2><span class="micro">计划 ${hash(p.id)}</span></div>
      <span class="micro">读取于 ${time(service.at,true)} <span data-zone>${zone()}</span> · 手动刷新</span>
    </div>
    <p class="micro">${p.rates.length} 档学习率 × ${p.seeds.length} 个种子 · 每项 ${p.epochs} 轮 · 计划摘要 ${hash(p.digest)}</p>
    <form id="watch-target">
      <label>主指标
        <select id="watch-metric" name="metric">${Object.entries(watchMetrics).map(([key,label])=>
          option(key,label,metric))}</select>
      </label>
      <label>末轮均值目标
        <input id="watch-threshold" name="threshold" value="${value}" required inputmode="decimal"
          maxlength="8" autocomplete="off" aria-describedby="watch-hint">
      </label>
      <button type="submit" id="watch-submit" class="btn primary">
        ${icon(result?"refresh":"search")}${result?"刷新进度":"核对目标"}
      </button>
      <p class="micro" id="watch-hint">${example && "当前为示例目标，可调整。"}${hint(metric)}最多三位小数。</p>
    </form>
  </section>
  <div id="watch-output">${result?results(minutes,result):pending()}</div>`;
}

/** Bind actions to the visible goal even if an input changed without firing an event.
 * @param {string} key */
function reviewed(key) {
  const form=byId("watch-target");
  if (!view?.result || view.plan.id!==key || !(form instanceof HTMLFormElement) ||
      view.metric!==input(form,"metric") || view.value!==input(form,"threshold") ||
      !same(view.result.goal,selection(view) ?? undefined) || location.hash!=="#watch/"+key) {
    throw new LocalError("WATCH_CHANGED");
  }
  return view.result;
}

/** @param {string} key @param {LocalTask[]} selected */
export async function comparison(key,selected) {
  const result=reviewed(key);
  if (selected.some(row=>!result.tasks.some(t=>t.id===row.id)) &&
      !await open("替换对比选择",html`<p>当前选择含其他任务。改为比较这一计划的全部 ${result.tasks.length} 项？
        已保存的报告不受影响。</p>`,"替换并比较")) return null;
  return reviewed(key).tasks;
}

/** The grant binds the immutable plan and target, never a particular progress snapshot.
 * @param {string} key @param {HTMLFormElement} form @param {LocalProject[]} projects
 * @param {()=>string} once */
export async function share(key,form,projects,once) {
  const {goal,watch:w}=reviewed(key);
  const p=view?.plan;
  const minutes=Number(input(form,"minutes"));
  if (!p || !Number.isInteger(minutes) || minutes<1 || minutes>1440) throw new LocalError("INVALID_REQUEST");
  const ok=await open("核对单计划观察授权",html`
    <p>Agent 可查看此网格的学习率、种子、进度、暂缓状态、目标结果和一项指标的逐轮值。进度会随任务更新。</p>
    <dl class="facts watch-scope">
      ${pairRow("登记项目",projectName(projects,p.project))}
      ${pairRow("登记 ID",html`<code class="local-grant-id">${p.project}</code>`)}
      ${pairRow("限定计划",html`<code class="local-grant-id">${p.id}</code>`)}
      ${pairRow("完整网格",w.total+" 项 · 每项 "+w.epochs+" 轮")}
      ${pairRow("随机种子",p.seeds.join("、"))}
      ${pairRow("学习率",p.rates.map(rate).join("、"))}
      ${pairRow("末轮均值目标",watchGoal(goal))}
      ${pairRow("有效时长",minutes+" 分钟，不自动续期")}
    </dl>
    <p>完整计划摘要</p><pre class="code-block confirm-digest">${p.digest}</pre>
    <p>项目名称和项目、计划、任务的 ID 均不公开。不能读取其他指标、报告或文件，不能提交、取消或调整任务。其他授权不变。</p>
    ${note("只记录授权与撤销，不逐次记录读取。已披露的内容无法收回，同一系统账号下没有强隔离。使用外部模型前请核对数据去向。","warn")}
  `,"签发观察授权","primary","我已核对单个计划、指标目标、披露范围和有效期");
  if (!ok) return null;
  if (!form.isConnected || minutes!==Number(input(form,"minutes")) || !same(reviewed(key).goal,goal)) {
    throw new LocalError("WATCH_CHANGED");
  }
  const {grant}=await control("grant",{project:p.project,role:"watch",seconds:minutes*60,...goal,request:once()});
  if (grant.role!=="watch" || grant.project!==p.project || grant.revoked!==null || !same(grant.watch,goal)) {
    throw new LocalError("GRANT_CHANGED");
  }
  return grant;
}
