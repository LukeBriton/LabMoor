import {
  button, bytes, empty, hash, html, icon, link, metricLabel, note, option, pairRow, percent, short, status, time, zone
} from "./common.js";
import {chart} from "./charts.js";
import {open} from "./dialogs.js";
import {lineage,planState,planVerb,projectName,rate} from "./planner.js";
import {pairedPanel} from "./paired.js";

/** @type {Record<ControllerMode,string>} */
const modes={RUNNING:"正常调度",PAUSED:"调度已暂停",DRAINING:"正在排空",STOPPING:"正在停止"};
/** @type {Record<string,string>} */
const reasons={
  CANCELLED_BY_OPERATOR:"操作员取消",DEPENDENCY_FAILED:"前置任务未成功",
  SERVICE_INTERRUPTED:"控制器中断",TIME_LIMIT:"超过时限",
  EXECUTOR_EXIT:"计算进程提前退出",EXECUTOR_TIMEOUT:"计算进程超时",EXECUTOR_INVALID:"计算结果校验失败",
  TRAINING_FAILED:"训练失败",INPUT_CHANGED:"输入已改变",
  RESTORED_REVIEW_REQUIRED:"恢复后需要重新审阅",
  CHECKPOINT_CHANGED:"检查点校验失败",RUNTIME_CHANGED:"运行环境已更换"
};

/** @type {Record<string,string>} */
export const continuationReasons={
  TASK_NOT_TERMINAL:"任务尚未结束，结束后再核对检查点。",
  CHECKPOINT_MISSING:"没有可用的已完成轮次和检查点。",
  CHECKPOINT_AT_LIMIT:"已完成 200 轮，达到本机程序上限。",
  RUNTIME_UNVERIFIED:"旧记录缺少运行环境证据，无法续训。可选择「复制参数」，核对新草稿后从第 1 轮训练。",
  RUNTIME_CHANGED:"当前运行环境与原任务不一致，无法续训。可复制参数，核对环境后从第 1 轮训练。",
  INPUT_CHANGED:"当前内置程序与原任务不一致，无法续训。"
};

/** @param {string} code */
function reason(code) {
  return html`<span title="${code}">${reasons[code] || code}</span>`;
}
/** @type {Record<ControllerMode,string>} */
const stateNotes={
  RUNNING:"关闭页面后，已入队任务仍按本机计划执行。",
  PAUSED:"已开始的任务仍会执行，排队任务等待恢复调度。",
  DRAINING:"不再接受入队。完成可执行的任务后暂停调度。",
  STOPPING:"等待当前任务结束。重新启动后再核对队列。"
};
/** @type {Record<ServiceOperation,[string,string]>} */
const decisions={
  pause:["暂停调度","暂停领取新任务，正在执行的任务将继续运行。"],
  resume:["恢复调度","控制器将继续领取已批准的本机任务。"],
  drain:["排空队列","拒绝新入队请求。完成可执行的任务后暂停调度。"],
  stop:["停止服务","等待正在执行的本机任务结束，保留未开始的队列。所有客户端将断开。"]
};

/** @param {LocalHealth} health */
export const hasArchive=health=>[8002,8003,8004,8005,8006,8007,8008,8009,8010,8011].includes(health.schema ?? 0);

/** @param {LocalHealth} health */
export function mode(health) {
  const running=health.mode==="RUNNING";
  return html`<span class="state ${running?"good":"warn"}">${modes[health.mode]}</span>`;
}

/** @param {LocalHealth} health @param {boolean} [stop] */
function controls(health,stop=false) {
  const active=health.mode==="RUNNING";
  return html`<div class="actions">
    ${active && button("pause","暂停调度","clock","small")}
    ${health.mode==="PAUSED" && button("resume","恢复调度","run","small primary")}
    ${active && button("drain","排空队列","list","small")}
    ${stop && health.mode!=="STOPPING" && button("stop","停止服务","stop","small danger")}
  </div>`;
}

/** @param {LocalHealth} health @param {ServiceOperation} operation */
export function serviceReview(health,operation) {
  const [title,message]=decisions[operation];
  return open(title,html`
    <dl class="facts">
      ${pairRow("控制器",health.controller)}
      ${pairRow("实例",health.instance)}
      ${pairRow("影响范围","该根下所有本机合成项目")}
      ${pairRow("读取时间",time(health.at,true))}
    </dl>
    ${note(message,"warn")}
    ${health.queue && operation==="drain" && html`<p>暂缓的任务和等待它们的后续任务将保留。
      目前暂缓 ${health.queue.held} 项，等待前置任务 ${health.queue.waiting} 项。</p>`}
    ${health.queue && operation==="resume" && html`<p>单独暂缓的 ${health.queue.held} 项不会随服务恢复。</p>`}
    <p>不会更改独立研究控制器，也不会取消远端实验。</p>
  `,"确认"+title,operation==="stop"?"danger-solid":"primary");
}

/** @param {LocalHealth} [health] No health response is available before pairing. */
export function reopenHelp(health) {
  return html`<p>双击原安装目录的 Open-LabMoor，或在维护窗口选「打开工作台」。
    原服务仍在运行时，已记住的浏览器可直接返回。请使用同一浏览器配置。</p>
    <p>在本机终端把 ROOT 替换为原合成控制根，先核对服务状态。</p>
    <pre class="code-block">labmoor controller --home ROOT status</pre>
    ${health?.features?.includes("browser-revisit-1") && html`
      <p>只想回到原网址，可用下列命令。加 --no-browser 仅显示网址。没有回访设置时会拒绝，保留原会话。</p>
      <pre class="code-block">labmoor controller --home ROOT revisit</pre>`}
    <p>换浏览器或清除站点数据后，若需「重新配对」，请先等当前操作结束。
      维护窗口的「重新配对」和命令行的 <strong>open</strong> 都会撤销记住设置、旧页面和待确认的工作台审批。</p>`;
}

/** @param {LocalHealth} health */
export function settings(health) {
  return html`<section class="detail-grid">
    <article class="panel pad">
      <header class="spread"><h2>后台服务</h2>${mode(health)}</header>
      <dl class="facts">
        ${pairRow("执行目标","本机 CPU · 合成分类")}
        ${pairRow("控制器 ID",hash(health.controller))}
        ${pairRow("本次实例",hash(health.instance))}
        ${pairRow("运行容量",health.capacity+" 项并发")}
        ${pairRow("最后读取",time(health.at,true))}
        ${pairRow("应用版本",health.version)}
        ${pairRow("构建",html`<code>${health.build}</code>`)}
        ${pairRow("服务契约",health.api)}
        ${health.schema && pairRow("台账版本",health.schema)}
        ${pairRow("会话角色","本机操作员")}
      </dl>
      <p>${stateNotes[health.mode]}</p>
      ${controls(health,true)}
    </article>
    <article class="panel pad local-help">
      <h2>重新打开工作台</h2>
      ${reopenHelp(health)}
      <p>服务已停止时，先启动同一控制根，再从原入口配对。</p>
      <pre class="code-block">labmoor controller --home ROOT start</pre>
      <p>控制器和 MCP 客户端独立运行，关闭浏览器不会终止它们。</p>
      <p>此根只运行随包的合成 CPU 程序。原项目请继续从原启动器进入，勿复制活动台账。</p>
      ${hasArchive(health) && html`<div class="local-client">
        <h3>本机诊断</h3>
        <p>读取构建、组件版本、队列和存储计数、采样时间。下载前可核对全部内容，请私下保管。</p>
        <div class="actions">${button("diagnostics","预览诊断","pulse","small")}</div>
      </div>`}
    </article>
  </section>`;
}

/** @param {LocalDiagnostics} receipt */
export function diagnosticReview(receipt) {
  const d=receipt.diagnostics;
  return open("核对本机诊断",html`
    <p>只读采样于 ${time(d.at,true)} ${zone()}。导出前可展开完整 JSON 检查内容。</p>
    <dl class="facts">
      ${pairRow("应用 / 台账",d.version+" / "+d.schema)}
      ${pairRow("构建",hash(d.build))}
      ${pairRow("平台与组件",d.platform+" · Python "+d.python+" · SQLite "+d.sqlite)}
      ${pairRow("待处理 / 上限",d.queue.pending+" / "+d.queue.limit)}
      ${pairRow("运行中",d.queue.running)}
      ${[8007,8008,8009,8010,8011].includes(d.schema) && pairRow("待审 / 批准过期",d.queue.requested_reviews+" / "+d.queue.expired_approvals)}
      ${[8007,8008,8009,8010,8011].includes(d.schema) && pairRow("已拒绝 / 已撤回批准",d.queue.plans.DECLINED+" / "+d.queue.plans.WITHDRAWN)}
      ${[8006,8007,8008,8009,8010,8011].includes(d.schema) && pairRow("单份报告授权",d.active_grants.report+" 份有效")}
      ${[8009,8010,8011].includes(d.schema) && d.active_grants.watch!==undefined && pairRow("单计划观察授权",d.active_grants.watch+" 份有效")}
      ${d.schema===8011 && d.active_grants.race!==undefined && pairRow("单次搜索观察授权",d.active_grants.race+" 份有效")}
      ${[8010,8011].includes(d.schema) && d.queue.active_races!==undefined && pairRow("未结束搜索 / 上限",d.queue.active_races+" / "+d.queue.race_limit)}
      ${[8010,8011].includes(d.schema) && d.queue.races!==undefined && pairRow("累计搜索 / 已入队轮次",d.queue.races+" / "+d.queue.race_rounds)}
      ${[8008,8009,8010,8011].includes(d.schema) && d.storage.templates!==undefined && pairRow("参数模板",d.storage.templates+" / "+d.storage.template_limit)}
      ${[8008,8009,8010,8011].includes(d.schema) && d.storage.template_versions!==undefined &&
        pairRow("模板版本",d.storage.template_versions+" / "+d.storage.template_versions_limit)}
      ${pairRow("台账页总量",bytes(d.storage.ledger_bytes))}
      ${pairRow("报告正文",d.storage.reports+" 份 · "+bytes(d.storage.reports_bytes))}
      ${pairRow("备份大小上限",bytes(d.storage.backup_max_bytes))}
      ${pairRow("诊断摘要",hash(receipt.sha256))}
    </dl>
    <p class="micro">台账总量包含空闲页和报告正文。大小上限不代表可用磁盘空间。</p>
    <details class="local-client"><summary>检查完整 JSON</summary>
      <pre class="code-block" id="diagnostic-data">${JSON.stringify(receipt,null,2)}</pre>
    </details>
    ${note("包含本机运行时间、版本和活动计数。下载后请保存在私有目录，分享前再次核对。","warn")}
  `,"下载诊断 JSON");
}

/** @type {Record<LocalTaskState|"HELD"|"",string>} */
const states={
  "":"全部状态",QUEUED:"排队中",HELD:"仅看暂缓",RUNNING:"运行中",CANCEL_REQUESTED:"取消待确认",
  SUCCEEDED:"已完成",FAILED:"失败",INTERRUPTED:"已中断",BLOCKED:"已阻塞",CANCELLED:"已取消"
};

/** @param {keyof typeof states} current */
export function stateFilter(current) {
  return html`<label class="local-filter">状态
    <select id="task-state" aria-label="筛选任务状态">
      ${Object.entries(states).map(([key,label])=>option(key,label,current))}
    </select>
  </label>`;
}

/** @param {LocalQueue} q */
export function queueStats(q) {
  return html`<section class="panel local-queue" aria-label="全部项目的队列占用">
    <div class="local-load">
      <header class="spread"><h2>队列占用</h2><span class="micro">全部项目</span></header>
      <div class="local-progress">
        <progress max="${q.limit}" value="${q.pending}" aria-label="队列占用">${q.pending} / ${q.limit}</progress>
        <span data-queue="pending">${q.pending} / ${q.limit}</span>
      </div>
    </div>
    <dl>
      <div><dt>执行中</dt><dd class="blue" data-queue="running">${q.running}</dd></div>
      <div><dt>已就绪</dt><dd data-queue="ready">${q.ready}</dd></div>
      <div><dt>等前置</dt><dd data-queue="waiting">${q.waiting}</dd></div>
      <div><dt>已暂缓</dt><dd class="${q.held?"warn":""}" data-queue="held">${q.held}</dd></div>
    </dl>
    <details id="queue-help">
      <summary>队列计数与领取顺序</summary>
      <p>执行中含取消待确认。全局暂停时，就绪任务也会等待。单项暂缓仍占名额，同时等待前置任务时只计入暂缓。</p>
      <p>列表按入队时间从新到旧排列。领取时优先级高的先执行，同级按入队顺序。每 8 次领取中，第 8 次优先选择最早入队的就绪任务。</p>
    </details>
  </section>`;
}

/** @type {Record<LocalDispatch["status"],string>} */
const dispatchLabel={
  READY:"已就绪",PAUSED:"全局暂停",HELD:"单项暂缓",DEPENDENCY:"等待前置任务",
  ACTIVE:"已领取",TERMINAL:"已结束"
};
const scheduleLimit=128;

/** @param {LocalTask} task */
function order(task) {
  const d=task.dispatch;
  return d && d.priority!==task.priority?
    html`<span class="local-origin">调度 ${d.priority}</span>（审批 ${task.priority}）`:
    "优先级 "+task.priority;
}

/** @param {LocalTask} task */
function scheduleButton(task) {
  if (task.state!=="QUEUED" || !task.dispatch) return "";
  const full=task.dispatch.revision>=scheduleLimit;
  return button("schedule",full?"调度只读":"调度","","small",task.id,full,
    full?"已达到调度调整上限":"调整本项优先级或暂缓状态");
}

/** @param {LocalTask} task @param {LocalProject[]} projects */
export async function scheduleReview(task,projects) {
  const d=task.dispatch;
  if (task.state!=="QUEUED" || !d || d.revision>=scheduleLimit) return null;
  const left=scheduleLimit-d.revision;
  const identity=html`
    ${pairRow("项目",projectName(projects,task.project))}
    ${pairRow("任务",html`<code>${task.id.slice(0,16)}<wbr>${task.id.slice(16)}</code>`)}
    ${pairRow("参数","种子 "+task.seed+" · 学习率 "+rate(task.rate)+" · "+task.epochs+" 轮")}
    ${task.after && pairRow("前置任务",html`<code>${task.after.slice(0,16)}<wbr>${task.after.slice(16)}</code>`)}
    ${pairRow("审批优先级",task.priority)}
    ${pairRow("当前调度",dispatchLabel[d.status]+" · 版本 "+d.revision+" · 还可调整 "+left+" 次")}
  `;
  const edit=open("调整单项调度",html`
    <dl class="facts">${identity}</dl>
    <div class="local-dispatch">
      <label>调度优先级
        <select id="schedule-priority">${Array.from({length:10},(_,i)=>
          option(String(i),String(i)+(i===9?" · 最高":i===0?" · 最低":""),String(d.priority)))}</select>
      </label>
      <label class="check"><input type="checkbox" id="schedule-held"
        ${d.held?"checked":""} ${left===1 && !d.held?"disabled":""}>单独暂缓此项</label>
    </div>
    ${left===1 && note(d.held?"最后一次调整必须解除暂缓。请取消勾选，确认是否同时修改优先级。":
      "最后一次调整只能更改优先级。提交后本项调度只读。","warn")}
    <p>仅限尚未领取的任务。数字越大越优先，同级按入队顺序。暂缓仍占队列名额。</p>`,"核对调整");
  const rank=document.getElementById("schedule-priority");
  const hold=document.getElementById("schedule-held");
  const submit=document.getElementById("dialog-approve");
  if (!(rank instanceof HTMLSelectElement && hold instanceof HTMLInputElement &&
      submit instanceof HTMLButtonElement)) return null;
  const invalid=()=> (left===1 && hold.checked) ||
    (Number(rank.value)===d.priority && hold.checked===d.held);
  const check=()=>{submit.disabled=invalid();};
  rank.onchange=hold.onchange=check;
  check();
  if (!await edit || invalid()) return null;
  const priority=Number(rank.value), held=hold.checked;
  const effect=held?"暂缓期间不会领取此项，依赖它的任务仍需等待。":
    "调度开启且前置条件满足时，此项可能立即被领取。解除暂缓不会恢复已暂停的服务。";
  if (!await open("核对单项调度",html`
    <dl class="facts">${identity}
      ${pairRow("调度优先级",d.priority+" → "+priority)}
      ${pairRow("单项暂缓",(d.held?"是":"否")+" → "+(held?"是":"否"))}
    </dl>
    ${note(effect,"warn")}
    ${left===1 && html`<p>这是最后一次调整。提交后本项调度只读。</p>`}
  `,"确认调整","primary","仅调整这一项，保留已审批的实验参数和原优先级")) return null;
  return {task:task.id,revision:d.revision,priority,held};
}

/** @param {Pick<LocalTask,"state">} task */
export function taskStatus(task) {
  switch (task.state) {
    case "QUEUED":return status("WAITING","排队中");
    case "INTERRUPTED":return status("UNCERTAIN","已中断");
    case "BLOCKED":return status("BLOCKED","已阻塞");
    default:return status(task.state);
  }
}

/** @param {LocalTask} task */
const cancellable=task=>task.state==="QUEUED" || task.state==="RUNNING";

/** @param {LocalTask} task */
function progress(task) {
  const label=task.epoch+" / "+task.epochs;
  return html`<div class="local-progress">
    <progress max="${task.epochs}" value="${task.epoch}" aria-label="训练进度 ${label}">${label}</progress>
    <span class="micro">${label} 轮</span>
  </div>`;
}

/** @param {LocalTask} task @param {LocalProject[]} projects */
export function cancellation(task,projects) {
  return open("请求取消本机任务",html`
    <dl class="facts">
      ${pairRow("项目",projectName(projects,task.project))}
      ${pairRow("任务",task.id)}
      ${pairRow("原 Attempt",task.attempt)}
      ${pairRow("上次读取",taskStatus(task))}
    </dl>
    ${note("请求仅针对这一项。请核对最终状态，已提交请求不表示取消已完成。","warn")}
  `,"请求取消","danger-solid");
}

/** @param {LocalProject[]} projects @param {LocalTask[]} tasks @param {LocalTask[]|null} selected */
export function taskRows(projects,tasks,selected) {
  if (!tasks.length) return empty("没有匹配的任务",selected?"请调整筛选条件或返回上一页。":
    "批准计划并入队后，可在此查看各项进度和训练曲线。","list");
  return html`<ul class="local-tasks">
    ${tasks.map(t=>html`<li data-job="${t.id}">
      <div class="local-job">
        ${selected && html`<input type="checkbox" name="compare-local" value="${t.id}"
          aria-label="选择任务 ${short(t.id)} 比较" ${selected.some(s=>s.id===t.id)?"checked":""}>`}
        <div>
          <a class="run-link" href="#task/${t.id}">${projectName(projects,t.project)} · ${short(t.id,8)}</a>
          <p class="micro">种子 ${t.seed} · 学习率 ${rate(t.rate)} · ${order(t)}</p>
          ${t.continuation && html`<span class="sub local-origin">从第 ${t.continuation.epoch} 轮检查点续训</span>`}
        </div>
      </div>
      <div class="local-condition">${taskStatus(t)}
        ${t.state==="QUEUED" && t.dispatch?
          html`<span class="sub" data-dispatch="${t.dispatch.status}">${dispatchLabel[t.dispatch.status]}</span>`:
          html`<span class="sub">${t.reason?reason(t.reason):(t.after?"依赖 "+short(t.after):time(t.updated))}</span>`}
      </div>
      ${progress(t)}
      <div class="local-score"><strong>${percent(t.metrics?.accuracy)}</strong><span class="sub">验证准确率</span></div>
      <div class="actions end">
        ${selected && scheduleButton(t)}
        ${selected && cancellable(t) && button("cancel","取消","","small danger",t.id)}
        ${link("task/"+t.id,"详情","right","btn small")}
      </div>
    </li>`)}
  </ul>`;
}

/** @param {LocalHealth} h @param {LocalProject[]} projects @param {LocalTask[]} tasks
 * @param {LocalPlan[]} plans */
export function overview(h,projects,tasks,plans,watching=false) {
  /** @type {[LocalTaskState,string,string][]} */
  const counters=[["RUNNING","运行中","blue"],["QUEUED","排队",""],
    ["BLOCKED","阻塞","warn"],["SUCCEEDED","已完成","good"],
    ["FAILED","失败","bad"],["INTERRUPTED","中断","warn"]];
  return html`<section class="panel local-overview">
    <header class="panel-heading">
      <div><div class="inline"><h2>本机 CPU</h2>${mode(h)}</div>
        <p class="micro">合成分类 · 并发上限 ${h.capacity} 项 · ${stateNotes[h.mode]}</p>
      </div>
      ${controls(h)}
    </header>
    <div class="stats">${counters.map(([key,label,tone])=>html`<div class="stat">
      <span class="stat-label">${label}</span><strong class="${tone}">${h.counts[key] ?? 0}</strong>
    </div>`)}</div>
    ${h.queue && h.queue.held>0 && html`<footer class="micro">
      排队中有 ${h.queue.held} 项单独暂缓。可在${link("tasks","任务中心")}筛选并解除暂缓。</footer>`}
    ${(h.counts.CANCEL_REQUESTED || h.counts.CANCELLED)?html`
      <footer class="micro">另有 ${h.counts.CANCEL_REQUESTED ?? 0} 项取消待确认，${h.counts.CANCELLED ?? 0} 项已取消。</footer>`:""}
  </section>
  ${!projects.length?html`<div class="section">${registrar()}</div>`:html`
    <section class="panel section">
      <header class="panel-heading"><h2>最近任务</h2>${link("tasks","全部任务","list")}</header>
      ${taskRows(projects,tasks,null)}
    </section>
    <section class="detail-grid section">
      <article class="panel">
        <header class="panel-heading"><h2>最近计划</h2><div class="actions">
          ${h.features?.includes("plan-review-1") && button("review-inbox","查看已送审","","small")}
          ${link("plans","审阅与入队","right")}</div></header>
        ${plans.length?html`<ul class="local-list">${plans.map(p=>html`<li>
          <div class="spread"><span class="inline"><strong>${projectName(projects,p.project)}</strong>
            ${p.review && planState(p)}</span>${hash(p.id)}</div>
          <div class="spread"><span class="micro">${p.seeds.length*p.rates.length} 项 · ${p.epochs} 轮 · ${time(p.created)}</span>
            <div class="actions">
              ${watching && p.state==="CONSUMED" && !p.continuation &&
                button("watch-plan","观察进度","pulse","small",p.id)}
              ${button("inspect-plan",planVerb(p),"right","small",p.id)}
            </div>
          </div>
        </li>`)}</ul>`:empty("还没有计划","新建实验并保存草稿，执行前可以逐项核对。","flask")}
      </article>
      <article class="panel">
        <header class="panel-heading"><h2>登记项目</h2>${link("projects","查看全部","source")}</header>
        <ul class="local-list">${projects.slice(0,4).map(p=>html`
          <li><div class="spread"><strong>${p.name}</strong>${hash(p.id)}</div>
          <div class="actions">${button("new-in","新建实验","plus","small",p.id)}
          ${button("view-tasks","查看任务","","small subtle",p.id)}</div></li>`)}</ul>
      </article>
    </section>`}
  `;
}

function registrar() {
  return html`<section class="panel pad local-start">
    <header class="inline">${icon("flask",22)}<h2>从一个分类实验开始</h2></header>
    <p>在独立项目中比较多组种子和学习率。程序与数据来自本机，不读取已有研究目录。</p>
    <ol>
      <li><strong>登记项目</strong><p>为这组试验命名，记录内置程序的指纹。</p></li>
      <li><strong>保存参数网格</strong><p>检查轮数、任务依赖和完整参数组合。</p></li>
      <li><strong>审批与入队</strong><p>后台执行后，查看逐轮指标和检查点摘要。</p></li>
    </ol>
    ${link("projects","登记项目","plus","btn primary")}
  </section>`;
}

/** @param {LocalTask[]} selected @param {LocalTask[]} tasks */
export function basket(selected,tasks) {
  if (!selected.length) return html`<span class="micro">勾选同一项目的任务比较，最多 16 项。</span>`;
  const outside=selected.filter(t=>!tasks.some(row=>row.id===t.id)).length;
  return html`<div class="actions">
    ${outside>0 && html`<span class="micro">本页外已选 ${outside} 项</span>`}
    ${button("compare-local","比较 "+selected.length+" 项","compare","primary small")}
    ${button("clear-selection","清空选择","","small subtle")}
  </div>`;
}

/** @type {[LocalMetric,string][]} */
const metrics=[["loss","训练损失"],["val_loss","验证损失"],["accuracy","验证准确率"],
  ["f1","宏平均 F1"],["uar","平均类别召回率 UAR"]];

/** @param {LocalMetric} key @param {number|null} n */
function measure(key,n) {
  return key==="loss" || key==="val_loss"?metricLabel(n):percent(n);
}

/** @param {LocalPoint[]} points @param {boolean} archived @param {number} inherited */
function measurements(points,archived,inherited) {
  return html`<section class="panel section sample-table">
    <header class="panel-heading"><h2>逐轮记录</h2>
      ${archived?html`<span class="micro">报告保存时的原值</span>`:html`<div class="actions">
        ${button("export-csv","导出 CSV","down","small")}
        ${button("export-trace","导出 JSON","down","small")}
      </div>`}
    </header>
    <div class="table-wrap" tabindex="0" role="region" aria-label="逐轮指标原值">
      <table><thead><tr><th scope="col">epoch</th>
        ${metrics.map(([key,label])=>html`<th scope="col">${label}<span class="sub">${key}</span></th>`)}
        <th scope="col">学习率</th><th scope="col">累计训练样本</th>
      </tr></thead><tbody>
        ${points.map(point=>html`<tr class="${point.epoch<=inherited?"local-inherited":""}">
          <th scope="row">${point.epoch}${point.epoch<=inherited && html`<span class="micro"> · 沿用</span>`}</th>
          ${metrics.map(([key])=>html`<td>${point[key]}</td>`)}
          <td>${point.lr}</td><td>${point.samples}</td>
        </tr>`)}
      </tbody></table>
    </div>
  </section>`;
}

/** @param {LocalTask} task @param {LocalPoint[]} points @param {boolean} archived */
function curves(task,points,archived) {
  const inherited=task.continuation?.epoch || 0;
  const series=[{name:archived?"历史报告":"本机 CPU",values:points,color:"#0a8074"}];
  return html`<section class="section">
    <header class="section-heading"><div><h2>${archived?"已保存的训练曲线":"训练曲线"}</h2>
      <span class="micro">已读取 ${points.length} 轮 · 选择采样点可核对原值</span></div>
    </header>
    ${inherited>0 && note("前 "+inherited+" 轮沿用原任务记录，此次新增 "+(points.length-inherited)+" 轮。")}
    <div class="chart-grid">
      ${metrics.map(([key,label])=>chart(series,key,label))}
    </div>
  </section>${measurements(points,archived,inherited)}`;
}

/** @param {LocalPoint} point */
export function sample(point) {
  return open("第 "+point.epoch+" 轮 · 原始记录",html`<dl class="facts">
    ${metrics.map(([key,label])=>pairRow(label,point[key]))}
    ${pairRow("学习率",point.lr)}
    ${pairRow("累计训练样本",point.samples)}
  </dl>`);
}

/** @param {LocalProject[]} projects @param {LocalTrace} trace @param {boolean} archival */
export function detail(projects,trace,archival,watching=false) {
  const t=trace.task;
  const cause=trace.continuation_reason;
  const reason=cause?(continuationReasons[cause] || cause):"目前无法核对续训条件。";
  return html`<section class="panel pad">
    <div class="spread">
      <div>
        <div class="inline"><h2>${projectName(projects,t.project)}</h2>${taskStatus(t)}</div>
        <p class="micro">种子 ${t.seed} · 学习率 ${rate(t.rate)} · ${order(t)}</p>
      </div>
      <div class="actions">
        ${watching && !t.continuation && button("watch-plan","观察整个计划","pulse","small",t.plan)}
        ${scheduleButton(t)}
        ${button("clone-task","复制参数","copy","small","",false,"复制参数，从第 1 轮开始训练")}
        ${button("depend","设为前置任务","plus","small")}
        ${archival && !cancellable(t) && t.state!=="CANCEL_REQUESTED" &&
          button("save-task","保存报告","box","small",t.id)}
        ${cancellable(t) && button("cancel","请求取消","stop","danger small",t.id)}
      </div>
    </div>
    ${progress(t)}
    ${t.reason && note((reasons[t.reason] || "控制器记录的原因")+" · "+t.reason,"warn")}
    ${t.state==="CANCEL_REQUESTED" && note("正在等待执行方确认。请刷新核对最终结果。","warn")}
    ${t.state==="INTERRUPTED" && note("未取得完整终态。控制器不会自动重投，重新运行需另建计划。","warn")}
    ${typeof trace.can_continue==="boolean" && html`<div class="local-resume">
      <div><h3>${trace.can_continue?"可续训 · 已完成 "+t.epoch+" 轮":"检查点续训"}</h3>
        <p class="micro">${trace.can_continue?
          "另存草稿，保留原任务。需要操作员再次批准和入队。":reason}</p></div>
      ${button("continue-task","从检查点续训","run","small primary",t.id,!trace.can_continue,
        trace.can_continue?"沿用当前检查点，另建草稿":reason)}
    </div>`}
    <div class="detail-grid">
      <dl class="facts">
        ${pairRow("任务 ID",hash(t.id))}
        ${pairRow("Run",hash(t.run))}
        ${pairRow("Attempt",hash(t.attempt))}
        ${pairRow("所属计划",hash(t.plan))}
        ${pairRow("程序 SHA-256",hash(t.source))}
      </dl>
      <dl class="facts">
        ${pairRow("入队",time(t.created,true))}
        ${pairRow("最后更新",time(t.updated,true))}
        ${t.dispatch && html`
          ${pairRow("调度状态",html`<span data-dispatch="${t.dispatch.status}">${dispatchLabel[t.dispatch.status]}</span>`)}
          ${pairRow("优先级","审批 "+t.priority+" · 调度 "+t.dispatch.priority)}
          ${pairRow("调度调整",t.dispatch.changed?
            html`${t.dispatch.revision} 次 · ${time(t.dispatch.changed,true)}`:"无")}
        `}
        ${pairRow("前置任务",t.after?link("task/"+t.after,short(t.after),"right"):"无")}
        ${pairRow("检查点 SHA-256",trace.checkpoint?hash(trace.checkpoint):"暂无封存摘要")}
      </dl>
    </div>
    ${t.continuation && lineage(t.continuation)}
  </section>
  ${trace.points.length?curves(t,trace.points,false):html`<div class="panel section">
    ${empty("尚无逐轮记录","等待执行后读取。任务状态、控制器连接和指标可用性分别显示。","chart")}
  </div>`}`;
}

/** @type {Record<string,string>} */
const warnings={
  INCOMPLETE:"部分任务缺少成功终态或完整指标，未纳入统计。",
  SINGLE_SEED:"部分组只有一个有效种子，无法估计组内标准差。",
  DIFFERENT_EPOCHS:"训练轮数不同，比较时请核对每组设置。",
  UNPAIRED_SEEDS:"各组使用的种子不完全一致，不能按配对试验解释。",
  LEGACY_EVIDENCE:"部分旧记录缺少运行环境或逐轮检查点证据，无法按新版核对全部来源。"
};

/** @param {LocalProject[]} projects @param {LocalComparison} report
 * @param {boolean} archival @param {LocalReport} [saved] @param {boolean} [share] */
function statistics(projects,report,archival,saved,share=false) {
  return html`<section class="panel pad">
    <div class="spread">
      <div>
        <h2>${projectName(projects,report.project)} · ${report.groups.length} 组参数</h2>
        ${saved && html`<p class="micro">保存于 ${time(saved.created,true)} · ${saved.rows} 条逐轮记录</p>`}
      </div>
      ${saved?button("report-export","导出 JSON 和 CSV","down","small primary",saved.id):
        html`<div class="actions">
          ${button("export-report","下载对比 JSON","down","small")}
          ${archival && button("report-save","保存报告","box","small primary")}
        </div>`}
    </div>
    <p>所选 ${report.total} 项中有 ${report.n} 项计入，${report.missing} 项缺失。
      仅统计成功任务最后一轮。样本量来自内置合成数据，每轮训练 ${report.training_samples} 例、验证 ${report.validation_samples} 例。</p>
    ${saved?html`<div class="inline micro">报告 ${hash(saved.id)} · 摘要 ${hash(saved.sha256)} · ${saved.format}</div>`:
      html`<div class="inline micro">程序 ${hash(report.source)} · 证据 ${hash(report.evidence)} · ${report.format}</div>`}
    <div class="local-warnings">${(saved?.warnings || report.warnings).map(w=>note(warnings[w] || w,"warn"))}</div>
    ${saved && share && html`<form id="share-report" class="local-share">
      <div>
        <h3>${icon("shield",17)}仅共享这份报告</h3>
        <p class="micro">让本机 Agent 限时读取这份报告的数值和配对结果。项目及后续实验不在范围内。</p>
      </div>
      <div class="local-share-terms">
        <label>有效时长（分钟）
          <input name="minutes" type="number" min="1" max="1440" step="1" value="15" required>
        </label>
        <button class="btn" type="submit">核对共享范围${icon("right",16)}</button>
      </div>
    </form>`}
  </section>
  <section class="panel section">
    <header class="panel-heading"><h2>种子间统计</h2>
      <span class="micro">均值 ± 样本标准差 · — 为无法估计</span></header>
    <div class="table-wrap" role="region" tabindex="0" aria-label="参数组统计结果">
      <table><thead><tr><th scope="col">学习率</th><th scope="col">轮数</th>
        <th scope="col">有效 / 缺失</th><th scope="col">有效种子</th>
        ${metrics.map(([,name])=>html`<th scope="col">${name}</th>`)}
      </tr></thead><tbody>${report.groups.map(g=>html`<tr>
        <th scope="row">${rate(g.rate)}</th><td>${g.epochs}</td>
        <td>${g.n} / ${g.missing}</td><td>${g.used_seeds.join(", ") || "—"}</td>
        ${metrics.map(([key])=>html`<td>
          ${measure(key,g.metrics[key].mean)} ± ${measure(key,g.metrics[key].stdev)}</td>`)}
      </tr>`)}</tbody></table>
    </div>
  </section>`;
}

/** @param {LocalProject[]} projects @param {LocalComparison} report
 * @param {LocalTask[]} selected @param {boolean} archival */
export function results(projects,report,selected,archival) {
  return html`${statistics(projects,report,archival)}
  <section class="panel section">
    <header class="panel-heading"><h2>来源任务</h2>${link("tasks","调整选择","back")}</header>
    <ul class="local-list">${selected.map(t=>html`<li><div class="spread">
      ${link("task/"+t.id,short(t.id),"flask")}
      <span>种子 ${t.seed} · 学习率 ${rate(t.rate)} · ${t.epochs} 轮</span>
      ${button("unselect","从对比移除","close","small subtle",t.id)}
    </div></li>`)}</ul>
  </section>`;
}

/** @param {LocalProject[]} projects @param {LocalComparison} report */
export function saveReview(projects,report) {
  return open("保存本机报告",html`
    <p>保存全部 ${report.total} 项任务的终态、来源、检查点、逐轮记录和统计结果。任务必须全部结束。</p>
    <dl class="facts">
      ${pairRow("项目",projectName(projects,report.project))}
      ${pairRow("计入 / 缺失",report.n+" / "+report.missing)}
      ${pairRow("比较证据",hash(report.evidence))}
    </dl>
    ${report.warnings.map(w=>note(warnings[w] || w,"warn"))}
    ${note("报告保存在本机控制根。保存后不能修改，重复保存同一组任务会打开原报告。")}
  `,"确认保存");
}

/** @param {LocalProject[]} projects @param {LocalReport[]} reports */
export function archiveList(projects,reports) {
  if (!reports.length) return html`<section class="panel">
    ${empty("尚无匹配的历史报告","在已结束任务的详情或结果对比页选择「保存报告」。","box")}
    ${link("tasks","选择任务","list","btn center")}
  </section>`;
  return html`<section class="panel">
    <header class="panel-heading"><h2>本机存档</h2><span class="micro">按保存时间倒序 · 本页 ${reports.length} 份</span></header>
    <ul class="local-list local-archive">${reports.map(r=>html`<li data-report="${r.id}">
      <div><div class="inline"><strong>${projectName(projects,r.project)}</strong> ${hash(r.id)}</div>
        <p class="micro">${time(r.created,true)} · ${r.rows} 条逐轮记录</p></div>
      <div><strong>${r.total} 项任务 · ${r.n} 项计入</strong>
        <p class="micro">${r.missing} 项缺失 · ${r.warnings.length} 条说明</p></div>
      ${link("report/"+r.id,"查看报告","right","btn small")}
    </li>`)}</ul>
  </section>`;
}

/** @param {LocalReportTask} t */
function sourceEvidence(t) {
  return html`<details class="local-proof"><summary>任务来源与摘要</summary>
    <div class="detail-grid">
      <dl class="facts">
        ${pairRow("任务",hash(t.id))}
        ${pairRow("计划",hash(t.plan))}
        ${pairRow("Run",hash(t.run))}
        ${pairRow("Attempt",hash(t.attempt))}
      </dl>
      <dl class="facts">
        ${pairRow("计划摘要",hash(t.plan_sha256))}
        ${pairRow("运行环境摘要",t.runtime?hash(t.runtime):"旧记录未提供")}
        ${pairRow("逐轮记录摘要",hash(t.history_sha256))}
        ${pairRow("检查点",t.checkpoint?hash(t.checkpoint):"无")}
      </dl>
    </div>
    ${t.continuation && lineage(t.continuation)}
  </details>`;
}

/** @param {LocalProject[]} projects @param {LocalArchive} archive @param {boolean} pairing
 * @param {boolean} [share] @param {ReturnType<typeof html>} [screening] */
export function archiveDetail(projects,archive,pairing,share=false,screening) {
  const {report:r,comparison:c,tasks,definitions}=archive;
  return html`${statistics(projects,c,true,r,share)}
  ${screening}
  ${pairing && pairedPanel(archive)}
  <section class="panel section pad local-definitions">
    <details>
      <summary>查看指标定义和报告摘要</summary>
      <div class="detail-grid">
        <dl class="facts">
          ${pairRow("程序 SHA-256",hash(c.source))}
          ${pairRow("比较证据",hash(c.evidence))}
          ${pairRow("任务输入",hash(r.input_sha256))}
          ${pairRow("CSV 摘要",hash(r.csv_sha256))}
        </dl>
        <p>每轮结束后用固定验证集评估。损失为平均二元交叉熵，单位为 nat。
          准确率使用 0.5 阈值。F1 和 UAR 分别取两类 F1 与召回率的算术平均。
          样本数包含同一样本在不同轮次的重复训练。</p>
      </div>
      <dl class="facts local-terms">${Object.entries(definitions).map(([k,v])=>pairRow(k,v))}</dl>
    </details>
  </section>
  <section class="panel section">
    <header class="panel-heading"><h2>保存的任务</h2><span class="micro">按保存时的记录查看</span></header>
    <ul class="local-list">${tasks.map(t=>html`<li data-record="${t.id}">
      <div class="spread">
        <div>
          <div class="inline">
            <strong>种子 ${t.seed} · 学习率 ${rate(t.rate)}</strong>
            ${taskStatus(t)}
          </div>
          <p class="micro">${short(t.id)} · 完成 ${t.epoch} / ${t.epochs} 轮
            ${t.continuation && html` · 沿用 ${t.continuation.epoch} 轮`}
            ${t.reason && html` · ${reason(t.reason)}`}</p>
        </div>
        <div class="local-final">
          ${t.metrics?html`<span>末轮准确率 ${percent(t.metrics.accuracy)}</span>
            <span class="sub">验证损失 ${metricLabel(t.metrics.val_loss)}</span>`:
            html`<span class="micro">无逐轮记录</span>`}
        </div>
        <div class="actions">
          ${link("task/"+t.id,"原任务","flask","btn subtle small")}
          ${t.epoch>0 && link("report/"+r.id+"/"+t.id,"报告曲线","chart","btn small")}
        </div>
      </div>${sourceEvidence(t)}
    </li>`)}</ul>
  </section>`;
}

/** @param {LocalProject[]} projects @param {LocalReport} report
 * @param {LocalReportTask} t @param {LocalPoint[]} points */
export function archiveSeries(projects,report,t,points) {
  return html`<section class="panel pad">
    <div class="spread">
      <h2>${projectName(projects,t.project)} · 种子 ${t.seed} · 学习率 ${rate(t.rate)}</h2>${taskStatus(t)}
    </div>
    <div class="inline micro"><span>报告 ${hash(report.id)}</span><span>任务 ${hash(t.id)}</span>
      ${time(report.created,true)}</div>
    ${sourceEvidence(t)}
  </section>
  ${points.length?curves(t,points,true):note("报告里没有这项任务的逐轮记录。","warn")}`;
}

/** @param {LocalReport} report */
export function exportReview(report) {
  return open("导出到本机控制根",html`
    <p>在控制根下写入 report.json 和 measurements.csv，共 ${report.rows} 条逐轮记录。
      若文件已存在，控制器将核对原内容，冲突时停止。</p>
    <pre class="code-block">reports/${report.sha256}</pre>
    ${note("JSON 含计划、检查点和任务记录。请保存在私有目录，勿公开分享。","warn")}
  `,"确认导出");
}

/** @param {LocalReportExport} result */
export function exportReceipt(result) {
  return open("本机报告已导出",html`
    <p>文件位于本机控制根下，以下是相对目录和文件摘要。</p>
    <pre class="code-block local-report-path">${result.directory}</pre>
    ${[result.json,result.csv].map(f=>html`<div class="spread"><strong>${f.file}</strong>
      <span class="micro">${bytes(f.bytes)}</span></div>
      <pre class="code-block local-file-hash">${f.sha256}</pre>`)}
  `);
}

/** @type {Record<string,string>} */
const reviewEvents={REVIEW_REQUESTED:"已送审",REVIEW_DECLINED:"已拒绝计划",APPROVAL_WITHDRAWN:"已撤回批准",
  TEMPLATE_SAVED:"已保存参数模板"};

/** @param {LocalProject[]} projects @param {LocalEvents} records */
export function events(projects,records) {
  return html`<section class="panel">
    <header class="panel-heading"><h2>按发生顺序</h2>
      <span class="micro">本页 ${records.items.length} 项，读至序号 ${records.next} · ${zone()}</span>
    </header>
    ${records.items.length?html`<div class="table-wrap" tabindex="0" role="region" aria-label="控制器事件日志">
      <table><thead><tr>
        <th scope="col">序号</th><th scope="col">时间</th><th scope="col">事件</th>
        <th scope="col">状态</th><th scope="col">项目</th><th scope="col">任务</th><th scope="col">操作方</th>
      </tr></thead><tbody>
        ${records.items.map(e=>html`<tr><th scope="row">${e.seq}</th>
          <td>${time(e.at,true)}</td><td>${Object.hasOwn(reviewEvents,e.kind) && html`${reviewEvents[e.kind]}<br>`}
            <code>${e.kind}</code></td><td>${e.state || "—"}</td>
          <td>${e.project?projectName(projects,e.project):"—"}</td>
          <td>${e.task?link("task/"+e.task,short(e.task),"right"):"—"}</td>
          <td>${e.actor && /^[0-9a-f]{32}$/.test(e.actor)?hash(e.actor):e.actor || "—"}</td>
        </tr>`)}
      </tbody></table>
    </div>`:empty("当前范围没有后续事件","返回上一页或重新读取台账。","log")}
  </section>`;
}
