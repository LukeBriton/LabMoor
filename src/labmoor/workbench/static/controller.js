// Entry point served only by the paired controller/1 service.
import {control, LocalError, pair} from "./api.js";
import {browserButton, browserPanel, copyReturnURL, manageBrowser} from "./browser.js";
import {
  button, byId, empty, explain, html, icon, link, mount, note, short, stamp, toggleZone, zone
} from "./common.js";
import {copy, notice, open} from "./dialogs.js";
import {pairAction, pairFilter} from "./paired.js";
import * as screening from "./screening.js";
import * as watch from "./watch.js";
import * as files from "./measurements.js";
import * as preflight from "./filepreview.js";
import * as align from "./alignment.js";
import * as cohort from "./cohort.js";
import * as selection from "./selection.js";
import * as racing from "./racing.js";
import * as grids from "./grids.js";
import {
  continueDraft, delegation, editor, grantReview, grantRole, permitReview, gridSummary, input, projectFilter, proposals,
  checkedReview, isReviewState, planState, readGrid, registrations, review, reviewChange, reviewFilter,
  revokeReview, roleHelp, shareReview
} from "./planner.js";
import {
  archiveDetail, archiveList, archiveSeries, basket, cancellation, continuationReasons, detail,
  diagnosticReview, events, exportReceipt, exportReview, hasArchive, mode, overview, queueStats, results,
  reopenHelp, sample, saveReview, scheduleReview, serviceReview, settings, stateFilter, taskRows
} from "./monitor.js";

const routes={
  home:["home","总览"],projects:["source","项目登记"],new:["plus","新建实验"],
  plans:["flask","草稿与审批"],grids:["nodes","参数模板"],races:["search","分轮搜索"],
  tasks:["list","任务中心"],compare:["compare","结果对比"],
  reports:["box","历史报告"],measurements:["chart","指标文件"],
  events:["log","事件记录"],agents:["shield","Agent 授权"],settings:["settings","服务与诊断"]
};
const shell=byId("shell");
const modal=/** @type {HTMLDialogElement} */(byId("dialog"));
const rows=12;
const maxSelection=16;
const request=()=>crypto.randomUUID().replaceAll("-","");
let page="home", taskKey="", scope="";
/** @type {LocalTaskState|"HELD"|""} */
let taskState="";
/** @type {ReviewState|""} */
let reviewState="";
let planKey="";
let watchKey="";
let raceKey="";
let gridKey="",gridVersion=0;
let reportKey="", seriesKey="", archiveError="";
let fileKey="";
let busy=false, connected=false, deferred=false, stale=false, writing=false;
let unresolvedWrite=false,issuingObserver=false;
let comparisonError="";
let latest=true, milestones=true;
let followUntil=0, timer=0;
let cursors=[0];
/** @type {number|null} */
let next=null;
/** @type {LocalHealth} */
let health;
/** @type {LocalProject[]} */
let projects=[];
/** @type {LocalTask[]} */
let selected=[];
/** @type {LocalTask[]} */
let tasks=[];
/** @type {LocalPlan[]} */
let plans=[];
/** @type {LocalGrant[]} */
let grants=[];
/** @type {LocalTrace|null} */
let trace=null;
/** @type {LocalComparison|null} */
let report=null;
/** @type {LocalReport[]} */
let archived=[];
/** @type {LocalArchive|null} */
let archive=null;
/** @type {{task:LocalReportTask,points:LocalPoint[]}|null} */
let series=null;
/** @type {LocalEvents} */
let records={items:[],next:0,more:false};
/** @type {LocalGrid|null} */
let seed=null;

const tracking=()=>followUntil>performance.now();
const grouped=()=>page==="cohort" || page==="selection";
/** @param {LocalHealth} info */
const canGroup=info=>page==="selection"?selection.supported(info):page==="cohort" && cohort.supported(info);
const filePage=()=>page==="measurements" || page==="measurement" || page==="alignment" || grouped() || page==="filepreview";
const racePage=()=>page==="races" || page==="race";
const trackable=()=>page==="tasks" || page==="task" || (page==="race" && racing.active()) ||
  (page==="measurement" && files.awaiting());
const archival=()=>hasArchive(health);
/** @param {LocalHealth} service */
const hasFiles=service=>[8005,8006,8007,8008,8009,8010,8011].includes(service.schema ?? 0);
/** @param {LocalHealth} service */
const hasReviews=service=>Array.isArray(service.features) && service.features.includes("plan-review-1");
/** @param {LocalHealth} service */
const hasAlignment=service=>hasFiles(service) && Array.isArray(service.features) &&
  service.features.includes("local-alignment-1");
const sinceDev10=()=>health.schema===8004 || hasFiles(health);
const reportSharing=(service=health)=>[8006,8007,8008,8009,8010,8011].includes(service.schema ?? 0);
const title=()=>page==="selection"?"验证集选步":page==="filepreview"?"预检与转换":page==="race"?"搜索详情":page==="cohort"?"多组比较":page==="watch"?"计划观察":page==="grid"?"模板详情":page==="alignment"?"按步比较":page==="measurement"?"指标详情":
  page==="task"?"任务详情":page==="report"?(seriesKey?"报告曲线":"报告详情"):
  routes[/** @type {keyof typeof routes} */(page)][1];
const visiblePoints=()=>page==="task"?trace?.points:page==="report"?series?.points:null;

function menu() {
  const current=filePage()?"measurements":racePage()?"races":page==="watch"?"plans":page==="grid"?"grids":
    page==="task"?"tasks":page==="report"?"reports":page;
  return html`<aside class="sidebar" id="sidebar">
    <a href="#home" class="brand"><img src="/mark.svg" alt="" width="33" height="33">
      <span>LabMoor</span></a>
    <nav aria-label="主导航">
      ${Object.entries(routes).filter(([key])=>(key!=="reports" || archival()) &&
        (key!=="grids" || grids.supported(health)) &&
        (key!=="races" || racing.supported(health)) &&
        (key!=="measurements" || hasFiles(health))).map(([key,[glyph,label]])=>html`
        ${key==="home" && html`<p>实验</p>`}${key==="events" && html`<p>控制器</p>`}
        <a href="#${key}" class="nav-item" aria-current="${current===key?"page":"false"}">
          ${icon(glyph,19)}${label}
        </a>`)}
    </nav>
    <div class="nav-foot">
      ${browserButton()}
      ${button("theme",document.documentElement.dataset.theme==="dark"?"浅色":"深色","","nav-item")}
      <div class="local"><span></span>
        <div><b>合成研究 · 本机 CPU</b><small>LabMoor ${health.version}</small>
          <small>控制器 ${short(health.controller,8)}</small>
        </div>
      </div>
    </div>
  </aside>
  <button class="scrim" data-action="menu" type="button" aria-label="收起导航" tabindex="-1"></button>`;
}

function paginated() {
  const eventPage=page==="events";
  const queue=page==="tasks" && health.queue;
  return html`${queue && queueStats(queue)}
  <div class="spread local-filters">
    ${page==="plans" && hasReviews(health)?html`<div class="inline local-criteria review-criteria">
      ${projectFilter(projects,scope)}${reviewFilter(reviewState,planKey)}
    </div>`:queue?html`<div class="inline local-criteria">
      ${projectFilter(projects,scope)}${stateFilter(taskState)}
    </div>`:projectFilter(projects,scope)}
    ${eventPage && html`<div class="actions">
      <label class="check"><input type="checkbox" id="milestones" ${milestones?"checked":""}>仅看关键事件</label>
      ${button("recent-events","最近 20 项","clock","small","",latest)}
      ${button("first-events","从头读取","back","small","",!latest && cursors.length===1)}
    </div>`}
    ${page==="tasks" && html`<div id="basket" aria-live="polite">${basket(selected,tasks)}</div>`}
  </div>
  ${page==="plans"?proposals(projects,plans,sinceDev10(),grids.supported(health),watch.supported(health)):
    page==="reports"?archiveList(projects,archived):
    eventPage?events(projects,records):html`<section class="panel">${taskRows(projects,tasks,selected)}</section>`}
  ${eventPage && latest?html`<p class="micro local-pager">仅显示最近一页。选择「从头读取」可依序翻阅全部记录。</p>`:
    html`<nav class="actions end local-pager" aria-label="分页">
    ${button("previous","上一页","back","small","",cursors.length===1)}
    <span class="micro">第 ${cursors.length} 页</span>
    ${button("next",eventPage?"后续事件":"下一页","right","small","",next===null)}
  </nav>`}`;
}

function content() {
  switch(page) {
    case "home":return overview(health,projects,tasks,plans,watch.supported(health));
    case "watch":return watch.content(projects,health);
    case "races":return racing.list(projects,scope,health,cursors.length,next);
    case "race":return racing.detail(projects,health);
    case "projects":return registrations(projects);
    case "new":return editor(projects,scope,seed);
    case "grids":return grids.list(projects,scope,cursors.length,next);
    case "grid":return grids.detail(projects);
    case "plans":
    case "tasks":
    case "reports":
    case "events":return paginated();
    case "measurements":
    case "measurement":return files.content(fileKey,health.mode,cursors.length,next,hasAlignment(health),
      cohort.supported(health),preflight.supported(health),preflight.events(health),selection.supported(health));
    case "filepreview":return preflight.content(health.mode,preflight.events(health));
    case "alignment":return align.content();
    case "selection":
    case "cohort":return cohort.content();
    case "report":
      if (!archive) return html`<section class="panel pad">${note(messages[archiveError] || archiveError,"bad")}
        ${link("reports","返回历史报告","back")}</section>`;
      return series?archiveSeries(projects,archive.report,series.task,series.points):
        archiveDetail(projects,archive,sinceDev10(),reportSharing(),
          screening.supported(health)?screening.panel(archive):undefined);
    case "task":return trace?detail(projects,trace,archival(),watch.supported(health)):html`<section class="panel pad">
      ${note(messages.UNKNOWN_TASK,"bad")}${link("tasks","返回任务中心","back")}</section>`;
    case "compare":return comparisonError?html`<section class="panel pad">
      ${note(messages[comparisonError] || comparisonError,"bad")}
      <div class="actions">${link("tasks","调整选择","back")}${button("clear-selection","清空选择","","small")}</div>
    </section>`:report?results(projects,report,selected,archival()):html`<section class="panel">
      ${empty("还没有选择任务","在任务中心勾选同一项目下的变体，按学习率和训练轮数比较。","compare")}
      ${link("tasks","选择任务","list","btn center")}</section>`;
    case "agents":return delegation(projects,scope,grants,sinceDev10(),
      reportSharing()?{index:cursors.length,more:next!==null}:undefined,watch.supported(health),racing.observing(health));
    case "settings":return settings(health);
  }
  throw new LocalError("INVALID_PAGE");
}

function headline() {
  if (trackable()) return html`<div class="actions">
    ${page==="task" && link("tasks","任务中心","back")}
    ${page==="race" && link("races/"+scope,"搜索列表","back","btn small")}
    ${page==="measurement" && link("measurements","指标文件","back","btn small")}
    ${button("follow",tracking()?"停止跟踪":"跟踪 2 分钟",tracking()?"stop":"pulse","small")}
  </div>`;
  if (page==="race") return link(scope?"races/"+scope:"races","搜索列表","back","btn small");
  if ((page==="projects" || page==="plans") && projects.length && racing.supported(health))
    return html`<div class="actions">${link("races","分轮搜索","search","btn small")}
      ${link("new","新建实验","plus","btn primary small")}</div>`;
  if (page==="measurements" && cohort.supported(health)) return link("cohort","按种子或折号比较","compare","btn primary small");
  if (page==="measurement" || grouped() || page==="filepreview") return link("measurements","指标文件","back","btn small");
  if (page==="watch") return html`<div class="actions">
    ${button("watch-source","原计划","back","small",watchKey)}
    ${link("agents","Agent 授权","shield","btn small")}
  </div>`;
  if (page==="alignment") return link("measurement/"+fileKey,"指标详情","back","btn small");
  if (page==="grids") return link("plans","从计划保存","plus","btn small primary");
  if (page==="grid") return link("grids","参数模板","back","btn small");
  if (page==="new") return grids.supported(health) && projects.length?html`<div class="inline">
    ${link("grids","从模板新建","nodes","btn small")}${link("projects","登记项目","source")}
  </div>`:link("projects","登记项目","source");
  if (page==="reports") return link("tasks","选择任务","list","btn small");
  if (page==="report") return seriesKey?link("report/"+reportKey,"返回报告","back","btn small"):
    link("reports","历史报告","back","btn small");
  if (page==="home" && !projects.length) return "";
  if (["home","projects","plans"].includes(page)) return link("new","新建实验","plus","btn primary");
  return "";
}

/** @param {boolean} navigate */
function render(navigate) {
  const helpOpen=!navigate && !!shell.querySelector("#queue-help[open]");
  const sections=!navigate && page==="race"?[...shell.querySelectorAll(".race details[open][id]")].map(d=>d.id):[];
  // A pending progress read can finish just as the operator opens mobile navigation.
  const keepMenu=!navigate && document.body.classList.contains("menu-open");
  const active=document.activeElement;
  const focus=active instanceof HTMLElement && shell.contains(active)?active:null;
  const action=focus?.dataset.action;
  const value=focus?.dataset.value;
  const top=html`<div class="toolbar">
    <div class="inline">
      <button class="icon-btn mobile-menu" id="menu-open" data-action="menu"
        aria-controls="sidebar" aria-expanded="false" type="button" aria-label="展开导航">${icon("menu",20)}</button>
      <span class="crumb">本机工作台</span>${icon("right",14)}
      ${page==="home" || page==="settings"?html`<strong>合成研究</strong>`:
        html`<a href="#settings" aria-label="管理调度，当前${health.mode}">${mode(health)}</a>`}
      <span class="micro" id="as-of">读取于 ${stamp(health.at,true).slice(11)}</span>
    </div>
    <div class="tools">
      ${button("theme",document.documentElement.dataset.theme==="dark"?"浅色":"深色","","subtle small")}
      ${button("zone",zone(),"","subtle small")}
      ${button("reload","刷新","refresh","small","",false,"仅重新读取本机控制器")}
    </div>
  </div>`;
  document.title=title()+" · LabMoor";
  document.body.classList.remove("menu-open");
  mount(shell,html`${menu()}<div class="workspace local-workspace">${top}
    <main id="main" tabindex="-1">
      <div id="local-warning" role="alert"></div>
      <header class="page-heading"><h1>${title()}</h1>${headline()}</header>
      ${(page==="home" || page==="settings") && browserPanel()}
      ${trackable() && tracking() && html`<p class="local-tracking micro">
        ${filePage()?"每 2 秒读取本机核验状态，最多跟踪 2 分钟。离开页面不会取消核验。":
          "每 2 秒读取本机进度 · 离开页面或切到后台即停止跟踪，不影响任务。"}
      </p>`}
      ${content()}
    </main></div><div class="busy-line" aria-hidden="true"></div>`);
  if (helpOpen) shell.querySelector("#queue-help")?.setAttribute("open","");
  for (const id of sections) document.getElementById(id)?.setAttribute("open","");
  const grid=document.getElementById("local-grid");
  if (grid instanceof HTMLFormElement) {
    if (page==="grid") grids.restore(grid);
    else mount(byId("grid-summary"),gridSummary(grid,projects));
  }
  if (keepMenu) {
    menuOpen(true);
  } else if (navigate) {
    byId("main").focus({preventScroll:true});
    window.scrollTo(0,0);
  } else if (focus) {
    const replacement=focus.id?document.getElementById(focus.id):action?
      [...shell.querySelectorAll("button")].find(b=>b.dataset.action===action&&b.dataset.value===value):
      focus instanceof HTMLInputElement?
        [...shell.querySelectorAll("input")].find(x=>x.name===focus.name && x.value===focus.value):null;
    replacement?.focus({preventScroll:true});
  }
}

/** Each page may observe more completed epochs. Preserve a contiguous prefix
 * from one Attempt and stop at the endpoint observed on the last page.
 * @param {string} key */
async function readTrace(key) {
  /** @type {LocalPoint[]} */
  const points=[];
  let attempt="";
  for (let round=0;round<4;round++) {
    const view=await control("task",{task:key,after:points.length,limit:50});
    if (view.task.id!==key || (attempt && view.task.attempt!==attempt) ||
        view.points.some((p,i)=>p.epoch!==points.length+i+1)) {
      throw new LocalError("METRICS_GAP");
    }
    attempt=view.task.attempt;
    points.push(...view.points);
    if (view.next===null && points.length===view.task.epoch) return {...view,points};
    if (view.next!==points.length || !view.points.length) break;
  }
  throw new LocalError("METRICS_GAP");
}

/** Read the immutable series, never the live task as a fallback.
 * @param {LocalArchive} record @param {string} key */
async function readSeries(record,key) {
  const found=record.tasks.find(t=>t.id===key);
  if (!found) throw new LocalError("UNKNOWN_TASK");
  /** @type {LocalPoint[]} */
  const points=[];
  for (let round=0;round<4;round++) {
    const result=await control("report-series",{report:record.report.id,task:key,after:points.length,limit:50});
    if (result.report!==record.report.id || result.task!==key ||
        result.points.some((p,i)=>p.epoch!==points.length+i+1)) break;
    points.push(...result.points);
    if (result.next===null && points.length===found.epoch) return {task:found,points};
    if (result.next!==points.length || !result.points.length) break;
  }
  throw new LocalError("REPORT_CHANGED");
}

function route() {
  const raw=location.hash.slice(1);
  if (raw==="main") return;
  const match=/^task\/([a-f0-9]{32})$/.exec(raw);
  const observation=/^watch\/([a-f0-9]{32})$/.exec(raw);
  const race=/^race\/([a-f0-9]{32})$/.exec(raw);
  const raceProject=/^races\/([a-f0-9]{32})$/.exec(raw);
  const saved=/^report\/([a-f0-9]{32})(?:\/([a-f0-9]{32}))?$/.exec(raw);
  const file=/^measurement\/([a-f0-9]{32})$/.exec(raw);
  const alignment=/^alignment\/([a-f0-9]{32})$/.exec(raw);
  const template=/^grid\/([a-f0-9]{32})\/([1-9]|[12][0-9]|3[0-2])$/.exec(raw);
  const nextPage=match?"task":observation?"watch":saved?"report":file?"measurement":alignment?"alignment":template?"grid":
    race?"race":raceProject?"races":raw==="selection" || raw==="cohort" || raw==="filepreview"?raw:Object.hasOwn(routes,raw)?raw:"home";
  raceKey=race?.[1] ?? "";
  if (nextPage==="races") {
    const selected=page==="new"?shell.querySelector('#local-grid select[name="project"]'):null;
    const key=raceProject?.[1] ?? (selected instanceof HTMLSelectElement?selected.value:scope);
    if (scope!==key && projects.some(p=>p.id===key)) chooseScope(key);
    cursors=[0];
  }
  if (nextPage!==page || (file && fileKey!==file[1])) cursors=[0];
  fileKey=file?.[1] ?? alignment?.[1] ?? "";
  watchKey=observation?.[1] ?? "";
  gridKey=template?.[1] ?? "";
  gridVersion=Number(template?.[2] ?? 0);
  page=nextPage;
  if (page!=="plans") {reviewState="";planKey="";}
  taskKey=match?.[1] ?? "";
  reportKey=saved?.[1] ?? "";
  seriesKey=saved?.[2] ?? "";
  if (page!=="new") seed=null;
  if (page==="home") scope="";
}

/** @param {LocalGrant} grant @param {LocalHealth} [service] */
function validGrant(grant,service=health) {
  if (grant?.role==="race") return racing.observing(service) && racing.validGrant(grant);
  if (!grant || Object.hasOwn(grant,"search")) return false;
  if (!/^[a-f0-9]{32}$/.test(grant.id) || !Number.isFinite(Date.parse(grant.expires))) return false;
  if (grant.role==="watch") return watch.supported(service) && !grant.snapshot && !grant.permit &&
    /^[a-f0-9]{32}$/.test(grant.project) && watch.valid(grant.watch);
  if (grant.watch) return false;
  if (grant.role==="report") return !!grant.snapshot && !grant.permit &&
    /^[a-f0-9]{32}$/.test(grant.snapshot.report) && /^[a-f0-9]{64}$/.test(grant.snapshot.sha256);
  return !grant.snapshot && (grant.role==="submit"?!!grant.permit:
    ["read","prepare","execute"].includes(grant.role) && !grant.permit);
}

/** @param {string} id */
function focusGrant(id) {
  const item=shell.querySelector('[data-grant="'+id+'"]');
  if (item instanceof HTMLElement) {
    item.focus({preventScroll:true});
    item.scrollIntoView({block:"nearest"});
  }
}

/** @param {LocalPlan[]} list @param {LocalHealth} service @param {boolean} [filtered] */
function checkedPlans(list,service,filtered=false) {
  if (!hasReviews(service)) return list;
  for (const p of list) {
    const r=checkedReview(p);
    if (grids.supported(service) && p.template) grids.checkReference(p);
    if (filtered && ((reviewState && reviewState!==r.status) || (planKey && planKey!==p.id) ||
        (scope && scope!==p.project))) throw new LocalError("REVIEW_DAMAGED");
  }
  if (filtered && planKey && list.length>1) throw new LocalError("REVIEW_DAMAGED");
  return list;
}

/** @param {boolean} [navigate] */
async function load(navigate=false) {
  if (page==="filepreview") preflight.clear();
  if (grouped()) cohort.clear();
  if (racePage()) racing.clear();
  if (navigate) route();
  const fragment=location.hash;
  const info=await control("health",{});
  if (info.api!=="controller/1" || info.target!=="local-cpu" || info.role!=="operator" ||
      (health && (health.controller!==info.controller || health.instance!==info.instance))) {
    throw new LocalError("CONTROLLER_CHANGED");
  }
  if (!hasArchive(info) && (page==="reports" || page==="report")) page="home";
  if (!hasFiles(info) && filePage()) page="home";
  if (page==="alignment" && !hasAlignment(info)) page="measurement";
  if (grouped() && !canGroup(info)) page="measurements";
  if (page==="filepreview" && !preflight.supported(info)) page="measurements";
  if ((page==="grids" || page==="grid") && !grids.supported(info)) page="home";
  if (page==="watch" && !watch.supported(info)) page="home";
  if (racePage() && !racing.supported(info)) page="home";
  const index=await control("projects",{});
  if (scope && !index.projects.some(p=>p.id===scope)) throw new LocalError("UNKNOWN_PROJECT");
  const cursor=cursors.at(-1) || 0;
  const filter=scope?{project:scope}:{};
  const query={...filter,...(cursor?{before:cursor}:{}),limit:rows};
  switch (page) {
    case "races": {
      const requested=/^#races\/([a-f0-9]{32})$/.exec(fragment)?.[1];
      const project=requested?(index.projects.some(p=>p.id===requested)?requested:""):
        (scope || (index.projects.length===1?index.projects[0].id:""));
      const more=await racing.readList(index.projects,project,cursor);
      if (location.hash!==fragment) return;
      if (scope!==project) chooseScope(project);
      next=more;
      if (project && fragment==="#races") history.replaceState(null,"","#races/"+project);
      break;
    }
    case "race": {
      const project=await racing.readDetail(raceKey,index.projects);
      if (location.hash!==fragment) return;
      if (scope!==project) chooseScope(project);
      if (!racing.active()) stopFollow();
      break;
    }
    case "watch":
      await watch.read(watchKey,index.projects);
      break;
    case "grids":
      next=await grids.readList(query);
      break;
    case "grid":
      await grids.readVersion(gridKey,gridVersion,!navigate);
      break;
    case "alignment":
      await align.read(fileKey,files.selectedCurve(fileKey),navigate);
      break;
    case "selection":
    case "cohort":
      await cohort.read(page==="selection");
      break;
    case "filepreview":
      await preflight.read();
      break;
    case "measurements":
    case "measurement":
      next=await files.read(fileKey,cursor,rows);
      if (!files.awaiting()) stopFollow();
      break;
    case "home": {
      const [recent,pending]=await Promise.all([control("tasks",{limit:5}),control("plans",{limit:4})]);
      tasks=recent.items;
      plans=checkedPlans(pending.items,info);
      break;
    }
    case "plans": {
      const result=await control("plans",{...query,
        ...(hasReviews(info) && reviewState?{review_state:reviewState}:{}),
        ...(hasReviews(info) && planKey?{plan:planKey}:{})});
      plans=checkedPlans(result.items,info,true);
      next=result.next;
      break;
    }
    case "reports": {
      const result=await control("reports",query);
      archived=result.items;
      next=result.next;
      break;
    }
    case "report": {
      archive=null;
      series=null;
      archiveError="";
      try {
        const result=await control("report",{report:reportKey});
        if (result.report.id!==reportKey) throw new LocalError("REPORT_CHANGED");
        if (seriesKey) series=await readSeries(result,seriesKey);
        archive=result;
      } catch (error) {
        if (!(error instanceof LocalError) ||
            !["UNKNOWN_REPORT","REPORT_CHANGED","UNKNOWN_TASK"].includes(error.code)) throw error;
        archiveError=error.code;
      }
      break;
    }
    case "tasks": {
      const result=await control("tasks",!info.queue || !taskState?query:
        taskState==="HELD"?{...query,state:"QUEUED",held:true}:{...query,state:taskState});
      tasks=result.items;
      next=result.next;
      if (!info.counts.RUNNING && !info.counts.QUEUED && !info.counts.CANCEL_REQUESTED &&
          tasks.every(t=>!["RUNNING","QUEUED","CANCEL_REQUESTED"].includes(t.state))) stopFollow();
      break;
    }
    case "events":
      records=await control("events",{...filter,...(latest?{latest}:{after:cursor}),milestones,limit:20});
      next=records.more?records.next:null;
      break;
    case "task":
      try {
        trace=await readTrace(taskKey);
      } catch (error) {
        if (!(error instanceof LocalError) || error.code!=="UNKNOWN_TASK") throw error;
        trace=null;
      }
      if (!trace || !["RUNNING","QUEUED","CANCEL_REQUESTED"].includes(trace.task.state)) stopFollow();
      break;
    case "agents": {
      const paged=reportSharing(info);
      const result=await control("grants",paged?{limit:20,...(cursor?{before:cursor}:{})}:{});
      const after=result.next;
      if (paged && (result.grants.length>20 || !result.grants.every(g=>validGrant(g,info)) ||
          (after!==null && (after===undefined || !Number.isSafeInteger(after) || after<=0 ||
            (cursor>0 && after>=cursor))))) throw new LocalError("GRANT_CHANGED");
      grants=result.grants;
      next=paged?after ?? null:null;
      break;
    }
    case "compare":
      comparisonError="";
      report=null;
      try {
        if (selected.length) report=(await control("compare",{tasks:selected.map(t=>t.id)})).report;
      } catch (error) {
        if (!(error instanceof LocalError) || !["DUPLICATE_TRIAL","DIFFERENT_PROJECT",
          "INCOMPATIBLE_SOURCE","INVALID_COMPARISON","UNKNOWN_TASK"].includes(error.code)) throw error;
        comparisonError=error.code;
      }
      break;
  }
  health=info;
  projects=index.projects;
  stale=false;
  unresolvedWrite=false;
  render(navigate);
}

/** @type {Record<string,string>} */
const messages={
  ...continuationReasons,
  ...files.errors,
  ...align.errors,
  ...cohort.errors,
  ...selection.errors,
  ...racing.errors,
  ...grids.errors,
  ...watch.errors,
  REVIEW_CHANGED:"审阅版本已经变化。请核对最新决定和计划摘要。",
  REVIEW_CLOSED:"此计划已永久关闭。可复制参数重建独立草稿。",
  REVIEW_CONFLICT:"当前状态不允许这项操作。请核对最新决定。",
  REVIEW_REQUIRED:"必须先核对当前送审版本。",
  REVIEW_DAMAGED:"无法核对本机计划与审阅记录，已停用操作。请保留原台账并检查控制器。",
  SCHEDULE_CHANGED:"调度记录与事件核对失败，请在原控制器检查台账。",
  SCHEDULE_LIMIT:"每项任务最多可调整 128 次。最后一次必须保持未暂缓，或解除现有暂缓。",
  SCHEDULE_UNCHANGED:"优先级和暂缓状态与当前记录一致，未写入调整。",
  UNKNOWN_REPORT:"找不到这份历史报告，请返回列表核对。",
  DIAGNOSTICS_CHANGED:"诊断记录与当前服务构建不一致，请重新读取控制器。",
  PERMISSION_DENIED:"当前会话没有执行此操作的权限。",
  REPORT_CHANGED:"历史报告或逐轮记录核对失败，已停止显示该报告。",
  REPORT_FILE_CHANGED:"导出目录中的文件与记录不符。已停止导出，请核对原文件并保留现场。",
  REPORT_LIMIT:"已达到本机报告数量或大小限制。请核对控制根的存储情况。",
  REPORT_REQUIRES_TERMINAL:"请等待所有选中的任务结束，再保存报告。可以先下载当前的对比结果。",
  INVALID_CONTINUATION:"续训总轮数必须高于已完成的轮次，最多 200 轮。",
  CONTROLLER_CHANGED:"服务版本、角色或实例已更换，请使用原控制根重新配对。",
  CONNECTION_LOST:"无法联系控制器。先检查同一根的服务状态，再重新读取。",
  INVALID_GRID:"请核对参数范围。每项取值不可重复，每份计划最多 16 个组合。",
  INVALID_SEED_LIST:"种子应为逗号分隔的非负整数，每项不超过 999999。",
  INVALID_DECIMAL_LIST:"学习率应为 0.001 至 1，用逗号分隔，最多三位小数。",
  INVALID_RATE:"学习率范围是 0.001 至 1，最多三位小数。",
  INVALID_NAME:"项目名称无效，请核对长度及允许的字符。",
  PROJECT_EXISTS:"名称已登记，请区分新项目和原项目。",
  PROJECT_LIMIT:"已达合成项目登记上限。",
  GRANT_LIMIT:"已达授权记录上限。请核对原控制器的授权记录。",
  GRANT_DENIED:"授权已变更或绑定证据无法核对。请刷新列表，核对原授权和撤销状态。",
  GRANT_WRITE_INCOMPLETE:"凭据未能完整写入。请核对本机磁盘、授权列表与原请求。不要手动复制凭据。",
  GRANT_ROLLBACK_UNCONFIRMED:"未证实授权凭据的回滚结果。请保留本机原根，核对授权列表与诊断，勿重复签发或删除文件。",
  GRANT_CHANGED:"授权范围或回执与原记录不符。请重新读取原控制器核对，勿重复签发。",
  PAGINATION_REQUIRED:"授权记录超过单次读取上限，请用支持授权分页的版本查看。",
  DEPENDENCY_MISMATCH:"前置任务必须与新计划属于同一登记项目。",
  INVALID_SEED:"种子须为 0 至 999999 之间的整数。",
  TASK_TERMINAL:"任务已结束，请重新读取原任务的最终状态。",
  UNKNOWN_PROJECT:"找不到原登记，未扩大查询范围。请重新选择项目。",
  UNKNOWN_TASK:"无法读取这一任务，请核对项目和任务 ID。",
  UNKNOWN_PLAN:"无法读取原计划，请重新核对计划记录。",
  DEPENDENCY_FAILED:"前置任务没有成功，后续任务已阻塞。",
  DIFFERENT_PROJECT:"请只选择同一项目下的任务。",
  INVALID_COMPARISON:"无法核实所选任务的指标，请检查原任务记录。",
  DUPLICATE_TRIAL:"同一轮数和学习率下，每个种子只能计入一次。请调整选择。",
  INCOMPATIBLE_SOURCE:"程序指纹不同，无法合并统计。",
  APPROVAL_EXPIRED:"批准已经过期。请刷新计划列表并重新审阅。",
  ALREADY_APPROVED:"该计划仍有有效批准，请刷新并核对记录。",
  ALREADY_CONSUMED:"一次性批准已使用，请在任务中心查看原任务。",
  APPROVAL_REQUIRED:"需要操作员审阅并批准原计划，请刷新核对。",
  APPROVAL_CHANGED:"审批已更新，请刷新后核对新期限，再决定是否委托。",
  QUEUE_FULL:"队列已满，请等待部分任务完成。",
  DRAINING:"控制器正在排空队列，暂不接受新任务。",
  METRICS_GAP:"逐轮记录不连续，已停止显示该次读取的曲线。",
  METRICS_CHANGED:"指标记录与摘要不符，请核对原始台账。",
  CHECKPOINT_CHANGED:"检查点校验未通过，已停止读取。",
  INPUT_CHANGED:"原计划或程序身份已改变，请核对原记录。",
  INVALID_REQUEST:"请求内容不符合约定，请核对参数和依赖。",
  SESSION_REQUIRED:"当前标签页的配对已失效。"
};

/** @param {string} code */
function locked(code) {
  preflight.clear();
  connected=false;
  stopFollow();
  document.body.classList.remove("menu-open");
  mount(shell,html`<main id="main" class="local-lock">
    <section class="welcome panel">
      <img src="/mark.svg" alt="" width="40" height="40">
      <h1>${code==="STOPPING"?"已请求停止服务":"需要重新连接"}</h1>
      <p>${code==="STOPPING"?"等待当前任务结束。请用 status 核对服务是否已停止。":
        (messages[code] || explain(code))}</p>
      <code>${code}</code>
      ${code==="STOPPING"?html`<pre class="code-block">labmoor controller --home ROOT status</pre>`:
        reopenHelp(health)}
      ${(writing || unresolvedWrite) &&
        note("本次写入结果待核对。请在原控制器核对记录，不要重复提交。","warn")}
    </section>
  </main>`);
}

/** @param {unknown} error */
async function showError(error) {
  if (page==="filepreview") preflight.clear();
  const code=error instanceof LocalError?error.code:"LOCAL_ERROR";
  if (grouped()) cohort.clear();
  if (racePage()) racing.clear();
  stopFollow();
  if (!health || ["SESSION_REQUIRED","PAIRING_DENIED","PAIRING_EXPIRED","CONTROLLER_CHANGED","BROWSER_CHANGED","BROWSER_STORAGE"].includes(code)) {
    locked(code);
    return;
  }
  const unknown=writing && ["CONNECTION_LOST","LOCAL_ERROR","LOCAL_IO","GRANT_ROLLBACK_UNCONFIRMED",
    "GRANT_CHANGED","GRANT_WRITE_INCOMPLETE","RACE_DAMAGED"].includes(code);
  if (["CONNECTION_LOST","LOCAL_ERROR","LOCAL_IO","METRICS_GAP","CHECKPOINT_CHANGED",
    "METRICS_CHANGED","INPUT_CHANGED","REPORT_CHANGED","SCHEDULE_CHANGED","SERIES_CHANGED",
    "COMPARISON_CHANGED","COMPARISON_REVIEW_REQUIRED","COHORT_CHANGED","SELECTION_CHANGED","REVIEW_DAMAGED","TEMPLATE_DAMAGED","WATCH_CHANGED",
    "GRANT_CHANGED","GRANT_DENIED","GRANT_WRITE_INCOMPLETE","GRANT_ROLLBACK_UNCONFIRMED"].includes(code) ||
    (page==="watch" && ["WATCH_UNAVAILABLE","UNKNOWN_PLAN","UNKNOWN_TASK"].includes(code)) ||
    (racePage() && ["RACE_DAMAGED","UNKNOWN_RACE","RACE_REVIEW_REQUIRED","RACE_CLOSED"].includes(code)) || stale) {
    stale=true;
    const pendingGrant=issuingObserver && racing.grantPending(raceKey);
    unresolvedWrite ||= unknown || pendingGrant;
    const warning=byId("local-warning");
    for (const field of shell.querySelectorAll("main button, main input, main select")) {
      field.setAttribute("disabled","");
    }
    const status=grouped()?"已清除预览和比较结果，请重新读取后核对。":"当前页面保留上次读取的内容，写入已停用。";
    mount(warning,html`${note(status+(messages[code] || explain(code))+" · "+code,"bad")}
      ${unresolvedWrite && note(pendingGrant?"观察授权签发结果待核对。请查看「Agent 授权」，切勿重复签发。":
        racePage()?"搜索写入结果待核对，请先刷新原项目记录与事件，切勿重复提交。":"本次写入结果待核对，请勿重复提交。","warn")}
      ${button("reload","重新读取","refresh","small")}`);
    warning.scrollIntoView({block:"start"});
    return;
  }
  const hint=page==="plans" && code==="INVALID_NAME"?"模板名称支持 1 至 48 个汉字、英文字母、数字、句点、空格、下划线或短横线。请至少填写一个汉字、字母或数字。":
    filePage() && code==="INVALID_NAME"?"标签请用 1 至 48 个汉字、英文字母、数字、句点、空格、下划线或短横线，至少含一个汉字、字母或数字。请勿填写隐私信息。":
    filePage() && code==="DRAINING"?"控制器正在排空队列，暂不接收新文件或新数据。":messages[code] || explain(code);
  await open("无法完成操作",html`${note(hint,"bad")}
    <code>${code}</code><p>如有其他客户端同时操作，请刷新核对台账。</p>`);
}

/** @param {()=>Promise<unknown>} work @param {boolean} [silent] */
async function perform(work,silent=false) {
  if (busy) return;
  busy=true;
  shell.setAttribute("aria-busy","true");
  if (!silent) document.body.classList.add("busy");
  try {
    await work();
  } catch (error) {
    await showError(error);
  } finally {
    writing=false;
    issuingObserver=false;
    busy=false;
    shell.removeAttribute("aria-busy");
    document.body.classList.remove("busy");
    if (deferred && connected) {
      deferred=false;
      void perform(()=>load(true));
    }
  }
}

/** @param {string} target @param {boolean} [track] */
function go(target,track=false) {
  stopFollow();
  if (track) followUntil=performance.now()+120000;
  history.pushState(null,"","#"+target);
  cursors=[0];
  return load(true).then(schedule);
}

function stopFollow() {
  clearTimeout(timer);
  followUntil=0;
}

function schedule() {
  clearTimeout(timer);
  if (!trackable() || !tracking() || document.visibilityState!=="visible") return;
  timer=window.setTimeout(async()=>{
    if (!tracking()) {
      const toggle=shell.querySelector('[data-action="follow"]');
      if (toggle) toggle.textContent="跟踪 2 分钟";
      shell.querySelector(".local-tracking")?.remove();
      return;
    }
    if (!busy && !modal.open && !document.body.classList.contains("menu-open") &&
        !(document.activeElement instanceof HTMLSelectElement) && !document.activeElement?.closest("#race-share")) {
      await perform(()=>load(),true);
    }
    schedule();
  },2000);
}

/** @param {string} project */
function chooseScope(project) {
  if (project && selected.some(t=>t.project!==project)) selected=[];
  scope=project;
  cursors=[0];
}

/** @param {string} message */
function written(message) {
  writing=false;
  notice(message);
}

function once() {
  writing=true;
  return request();
}

const fileUI={
  once,ack:()=>{writing=false;},save,
  /** @param {string} id @param {boolean} [follow] */
  async show(id,follow=false) {
    if (id!==fileKey || page==="filepreview") return go(id?"measurement/"+id:"measurements",follow);
    if (follow) followUntil=performance.now()+120000;
    await load();
    schedule();
  }
};

/** @param {HTMLFormElement} form */
async function submit(form) {
  if (stale || !connected) return;
  if (form.id==="review-search" && page==="plans" && hasReviews(health)) {
    const id=input(form,"plan");
    if (id && !/^[0-9a-f]{32}$/.test(id)) throw new LocalError("INVALID_REQUEST");
    planKey=id;
    cursors=[0];
    await load();
  } else if (form.id==="align-find" && page==="alignment" && hasAlignment(health)) {
    await align.find(form);
  } else if (form.id==="cohort-design" && canGroup(health)) {
    await cohort.preview(form);
  } else if (form.id==="race-form" && page==="races" && racing.supported(health)) {
    await racing.preview(form,projects,scope,health);
  } else if (form.id==="race-share" && page==="race" && racing.observing(health)) {
    const fragment=location.hash;
    issuingObserver=true;
    const grant=await racing.share(raceKey,form,projects,once);
    if (!grant) return;
    issuingObserver=false;
    written("已签发单次搜索观察授权 · "+short(grant.id));
    if (deferred || location.hash!==fragment) return;
    await go("agents");
    focusGrant(grant.id);
  } else if (form.id==="watch-target" && page==="watch" && watch.supported(health)) {
    watch.validate(form);
    await load();
    watch.focus();
  } else if (form.id==="watch-share" && page==="watch" && watch.supported(health)) {
    const grant=await watch.share(watchKey,form,projects,once);
    if (!grant) return;
    if (!validGrant(grant)) throw new LocalError("GRANT_CHANGED");
    written("已签发单计划观察授权 · "+short(grant.id));
    await go("agents");
    focusGrant(grant.id);
  } else if (page==="filepreview" && preflight.supported(health)) {
    await preflight.submit(form,fileUI);
  } else if (form.id==="series-import" && filePage() && hasFiles(health)) {
    await files.receive(form,fileKey,fileUI);
  } else if (form.id==="screen-form" && page==="report" && archive && !seriesKey && screening.supported(health)) {
    await screening.preview(archive,form);
  } else if (form.id==="share-report" && page==="report" && reportSharing() && archive && !seriesKey) {
    const saved=archive.report;
    const minutes=Number(input(form,"minutes"));
    if (saved.id!==reportKey || !/^[a-f0-9]{64}$/.test(saved.sha256)) throw new LocalError("REPORT_CHANGED");
    if (!Number.isInteger(minutes) || minutes<1 || minutes>1440) throw new LocalError("INVALID_REQUEST");
    const seconds=minutes*60;
    if (!await shareReview(saved,projects,seconds)) return;
    const {grant}=await control("grant",{request:once(),project:saved.project,role:"report",
      seconds,report:saved.id,digest:saved.sha256});
    if (!validGrant(grant) || grant.role!=="report" || grant.revoked!==null ||
        grant.project!==saved.project || grant.snapshot.report!==saved.id ||
        grant.snapshot.sha256!==saved.sha256) throw new LocalError("GRANT_CHANGED");
    written("已签发单份报告只读授权 · "+short(grant.id));
    await go("agents");
    focusGrant(grant.id);
  } else if (form.id==="registration") {
    const name=input(form,"name");
    const {project}=await control("register",{request:once(),name});
    written("已登记项目 "+project.name);
    chooseScope(project.id);
    seed=null;
    await go("new");
  } else if (form.id==="local-grid" && page==="grid" && grids.supported(health)) {
    await applyTemplate(form);
  } else if (form.id==="local-grid" && page==="new") {
    const grid=readGrid(form);
    const {plan}=await control("draft",{...grid,request:once()});
    written("草稿已保存 · "+short(plan.id));
    chooseScope(plan.project);
    seed=null;
    await go("plans");
  } else if (form.id==="delegate") {
    const project=projects.find(p=>p.id===input(form,"project"));
    if (!project) throw new LocalError("UNKNOWN_PROJECT");
    const role=grantRole(input(form,"role"));
    const seconds=Number(input(form,"minutes"))*60;
    if (!await grantReview(project,role,seconds,hasReviews(health))) return;
    const {grant}=await control("grant",{request:once(),project:project.id,role,seconds});
    written("已签发授权 · "+short(grant.id));
    cursors=[0];
    await load();
  }
}

/** @param {LocalPlan} p */
function planTarget(p) {
  return {plan:p.id,digest:p.digest,...(hasReviews(health)?{revision:checkedReview(p).revision}:{})};
}

/** Return to the exact record if the old status filter would hide a decision.
 * @param {LocalPlan} p @param {boolean} [exact] @returns {Promise<LocalPlan|undefined>} */
async function readDecision(p,exact=false) {
  const select=hasReviews(health) && (exact || !!reviewState || !!planKey);
  if (select) {reviewState="";planKey=p.id;cursors=[0];}
  if (page!=="plans") {chooseScope(p.project);await go("plans");}
  else await load();
  if (!hasReviews(health)) return;
  if (!plans.some(t=>t.id===p.id) && !select) return readDecision(p,true);
  const current=plans.find(t=>t.id===p.id);
  if (!current || current.digest!==p.digest || current.project!==p.project ||
      checkedReview(current).revision<checkedReview(p).revision) throw new LocalError("REVIEW_DAMAGED");
  const row=shell.querySelector('[data-plan="'+p.id+'"]');
  if (row instanceof HTMLElement) {
    row.focus({preventScroll:true});
    row.scrollIntoView({block:"nearest"});
  }
  return current;
}

/** @param {LocalPlan} p @param {()=>Promise<void>} decide */
async function decidePlan(p,decide) {
  try {
    await decide();
  } catch (error) {
    if (!hasReviews(health) || !(error instanceof LocalError) ||
        !["REVIEW_CHANGED","REVIEW_CLOSED","REVIEW_CONFLICT","REVIEW_REQUIRED","ALREADY_CONSUMED",
          "ALREADY_APPROVED","APPROVAL_REQUIRED","APPROVAL_EXPIRED","APPROVAL_CHANGED"].includes(error.code)) throw error;
    writing=false;
    const current=await readDecision(p,true);
    if (!current) throw error;
    await open("计划状态已变化",html`
      ${note("本次操作未生效。已重新读取该计划，请核对最新状态。","warn")}
      <dl class="facts">
        <div><dt>计划</dt><dd><code>${p.id}</code></dd></div>
        <div><dt>当前状态</dt><dd>${planState(current)}</dd></div>
        <div><dt>决定版本</dt><dd>#${checkedReview(p).revision} → #${checkedReview(current).revision}</dd></div>
      </dl>
      <p>${current.state==="CONSUMED"?"计划已入队，不能撤回批准。如需取消，请到任务中心逐项核对。":
        messages[error.code]}</p><code>${error.code}</code>`);
  }
}

/** @param {LocalPlan} p @param {boolean} send */
async function changeReview(p,send) {
  const r=checkedReview(p);
  const choice=await reviewChange(p,projects,send);
  if (!choice) return;
  const target={plan:p.id,digest:p.digest,revision:r.revision,request:once()};
  const {review:receipt}="intent" in choice?
    await control("review-request",{...target,...choice}):await control("review-close",{...target,...choice});
  const expected="intent" in choice?"REQUESTED":choice.decision==="DECLINE"?"DECLINED":"WITHDRAWN";
  if (!receipt || checkedReview(p,receipt).status!==expected || receipt.revision<=r.revision ||
      ("intent" in choice?receipt.intent!==choice.intent:receipt.reason!==choice.reason)) {
    throw new LocalError("REVIEW_DAMAGED");
  }
  writing=false;
  const current=await readDecision(p);
  if (!current || checkedReview(current).revision<receipt.revision) throw new LocalError("REVIEW_DAMAGED");
  if (checkedReview(current).revision!==receipt.revision) {
    notice("操作已记录，随后状态有更新，请查看最新决定");
    return;
  }
  notice(expected==="REQUESTED"?"已送审，尚未批准":expected==="DECLINED"?"已拒绝此计划":"已撤回批准");
}

/** @param {LocalPlan} plan */
async function inspect(plan) {
  const decision=await review(plan,projects);
  if (!decision) return;
  const target=planTarget(plan);
  if (decision==="approve") {
    await control("approve",{...target,request:once()});
    writing=false;
    if (hasReviews(health)) {
      const current=await readDecision(plan);
      notice(current?.review?.status==="APPROVED"?"已批准一次，尚未入队":"已记录批准，状态随后有更新，请核对最新决定");
    } else {
      notice("已批准一次，尚未入队");
      chooseScope(plan.project);
      if (page==="plans") await load(); else await go("plans");
    }
  } else if (decision==="enqueue") {
    const result=await control("enqueue",{...target,request:once()});
    written(result.tasks.length+" 项任务已入队");
    chooseScope(plan.project);
    taskState="";
    await go("tasks",true);
  }
}

/** @param {string[]} tasks */
async function saveReport(tasks) {
  const {report:current}=await control("compare",{tasks});
  if (page==="compare" && report?.evidence!==current.evidence) {
    report=current;
    render(false);
    await open("对比结果已更新",note("任务状态或指标发生变化。请核对最新结果，再选择保存报告。","warn"));
    return;
  }
  if (!await saveReview(projects,current)) return;
  const saved=await control("report-save",{tasks,request:once()});
  written("已保存本机报告 · "+short(saved.report.id));
  if (scope && scope!==saved.report.project) chooseScope(saved.report.project);
  await go("report/"+saved.report.id);
}

/** @param {LocalReport} saved */
async function exportReport(saved) {
  if (!await exportReview(saved)) return;
  writing=true;
  const result=await control("report-export",{report:saved.id});
  writing=false;
  if (result.report.id!==saved.id || result.directory!=="reports/"+saved.sha256 ||
      result.json.sha256!==saved.sha256 || result.csv.sha256!==saved.csv_sha256 ||
      result.json.file!=="report.json" || result.csv.file!=="measurements.csv") {
    throw new LocalError("REPORT_CHANGED");
  }
  await exportReceipt(result);
}

/** @param {LocalTask} task */
async function adjustSchedule(task) {
  const adjustment=await scheduleReview(task,projects);
  if (!adjustment) return;
  try {
    await control("schedule",{...adjustment,request:once()});
  } catch (error) {
    if (!(error instanceof LocalError) || error.code!=="SCHEDULE_CONFLICT") throw error;
    writing=false;
    await load();
    await open("调度记录已变化",html`
      ${note("任务可能已被领取或由其他客户端调整。本次未写入，已重新读取当前页面。","warn")}
      <p>请核对任务 ${short(task.id)} 的最新状态。若任务不在列表中，请取消筛选后再查看。</p>
      <code>${error.code}</code>`);
    return;
  }
  written("已调整任务 "+short(task.id)+" 的调度");
  await load();
}

/** @param {number} version */
async function selectVersion(version) {
  if (page!=="grid" || !grids.supported(health)) return;
  const target=await grids.switchTo(version);
  if (target) {
    await go(target);
    byId("grid-version").focus({preventScroll:true});
  }
}

/** @param {LocalPlan} plan @param {string} [error] */
async function openExactPlan(plan,error="TEMPLATE_DAMAGED") {
  chooseScope(plan.project);
  planKey=plan.id;
  reviewState="";
  await go("plans");
  if (plans.length!==1 || plans[0].id!==plan.id || plans[0].digest!==plan.digest || plans[0].project!==plan.project) {
    throw new LocalError(error);
  }
}

/** @param {HTMLFormElement} form */
async function applyTemplate(form) {
  try {
    const plan=await grids.apply(form,projects,once);
    if (!plan) return;
    written("已创建独立草稿 · "+short(plan.id));
    await openExactPlan(plan);
  } catch (error) {
    if (!(error instanceof LocalError) || error.code!=="TEMPLATE_CHANGED") throw error;
    writing=false;
    await load();
    await open("模板版本已更新",html`
      ${note("本次未创建草稿，已保留输入。请核对所选版本和当前最新版，再决定是否保存。","warn")}
      <code>${error.code}</code>`);
    byId("grid-version").focus();
  }
}

/** @param {string} action @param {string} value */
async function gridAction(action,value) {
  if (page==="grids" && action==="grid-first") {
    cursors=[0];
    await load();
    byId("main").focus();
  } else if (page==="grid") {
    if (action==="grid-select") await selectVersion(Number(value));
    if (action==="grid-reset") await grids.reset();
    if (action==="grid-plan") {
      const original=await grids.original(Number(value));
      if (original) await openExactPlan(original);
    }
  } else if (page==="plans") {
    const p=plans.find(item=>item.id===value);
    if (!p) throw new LocalError("UNKNOWN_PLAN");
    if (action==="grid-origin") {
      const target=await grids.origin(p,projects);
      if (target) await go(target);
    } else if (action==="grid-save") {
      await decidePlan(p,async()=>{
        const row=await grids.save(p,projects,once);
        if (!row) return;
        written("已保存参数模板 · v"+row.version);
        chooseScope(row.project);
        await go(grids.route(row));
      });
    }
  }
}

/** @param {string} action @param {string} value */
async function act(action,value) {
  if (!connected) return;
  if (action==="browser-session") return manageBrowser();
  if (action==="browser-copy") return copyReturnURL();
  if (action==="reload") {
    await load();
    return;
  }
  if (stale) {
    notice("请重新读取控制器，再操作");
    return;
  }
  if (action==="watch-plan" && watch.supported(health)) {
    if (page==="task" && trace?.task.plan===value && !trace.task.continuation) {
      await go(watch.route({project:trace.task.project,plan:value}));
    } else if (page==="plans" || page==="home") {
      const plan=plans.find(p=>p.id===value);
      if (!plan || plan.state!=="CONSUMED" || plan.continuation) throw new LocalError("WATCH_UNAVAILABLE");
      await go(watch.route({project:plan.project,plan:value,digest:plan.digest}));
    }
  } else if (action==="watch-open" && page==="agents" && watch.supported(health)) {
    const grant=grants.find(g=>g.id===value);
    if (grant?.role!=="watch" || !validGrant(grant)) throw new LocalError("GRANT_CHANGED");
    const goal=grant.watch;
    await go(watch.route({project:grant.project,plan:goal.plan,digest:goal.digest,goal}));
  } else if (action==="watch-source" && page==="watch" && watch.supported(health) && value===watchKey) {
    chooseScope("");
    reviewState="";
    planKey=watchKey;
    await go("plans");
    const row=shell.querySelector("li[data-plan]");
    if (row instanceof HTMLElement) row.focus();
  } else if (action==="watch-compare" && page==="watch" && watch.supported(health)) {
    const all=await watch.comparison(watchKey,selected);
    if (!all) return;
    chooseScope(all[0].project);
    selected=all;
    await go("compare");
  } else if (action.startsWith("grid-") && grids.supported(health)) {
    await gridAction(action,value);
  } else if (action.startsWith("align-") && page==="alignment" && hasAlignment(health)) {
    await align.act(action,value,flag=>{writing=flag;});
  } else if (action.startsWith("cohort-") && canGroup(health)) {
    await cohort.act(action,value,save);
  } else if (action.startsWith("race-") && racePage() && racing.supported(health)) {
    const fragment=location.hash;
    if (action==="race-history" && page==="races") {
      byId("race-list").focus();
      byId("race-list").scrollIntoView({block:"start"});
    } else if (action==="race-checked") {
      if (await racing.acknowledge(scope) && location.hash===fragment) await load();
    } else if (action==="race-grant-checked" && page==="race" && value===raceKey && racing.observing(health)) {
      if (await racing.acknowledgeGrant(value) && location.hash===fragment) {
        await load();
        document.getElementById("race-minutes")?.focus();
      }
    } else if (action==="race-plan" && page==="race" && racing.hasPlan(raceKey,value)) {
      planKey=value;
      reviewState="";
      await go("plans");
    } else if ((action==="race-start" && page==="races") || (action==="race-close" && page==="race")) {
      const receipt=page==="races"?await racing.start(projects,scope,once):await racing.close(projects,raceKey,once);
      if (!receipt) return;
      written((action==="race-start"?"已批准分轮搜索 · ":"已停止后续分轮 · ")+short(receipt.id));
      if (!deferred && location.hash===fragment) {
        if (action==="race-start") await go("race/"+receipt.id);
        else await load();
      }
    }
  } else if (action.startsWith("preview-") && page==="filepreview" && preflight.supported(health)) {
    await preflight.act(action,fileUI);
  } else if (action.startsWith("series-") && filePage() && hasFiles(health)) {
    await files.act(action,value,fileUI);
  } else if (action==="previous" || action==="next") {
    if (action==="next" && next!==null) cursors.push(next);
    if (action==="previous" && cursors.length>1) cursors.pop();
    await load();
    const list=document.getElementById("grant-list") || document.getElementById("race-list");
    (list || document.getElementById("series-rows") || byId("main")).focus();
    if (list) list.scrollIntoView({block:"start"});
  } else if (action==="recent-events" || action==="first-events") {
    latest=action==="recent-events";
    cursors=[0];
    await load();
  } else if (action==="new-in" || action==="view-plans" || action==="view-tasks") {
    chooseScope(value);
    seed=null;
    if (action==="view-tasks") taskState="";
    await go(action==="new-in"?"new":action==="view-plans"?"plans":"tasks");
  } else if (action==="review-inbox" && page==="home" && hasReviews(health)) {
    chooseScope("");
    reviewState="REQUESTED";
    planKey="";
    await go("plans");
  } else if (action==="review-clear" && page==="plans" && hasReviews(health)) {
    planKey="";
    reviewState="";
    cursors=[0];
    await load();
    byId("review-state").focus();
  } else if ((action==="review-request" || action==="review-close") && page==="plans" && hasReviews(health)) {
    const p=plans.find(item=>item.id===value);
    if (!p) throw new LocalError("UNKNOWN_PLAN");
    await decidePlan(p,()=>changeReview(p,action==="review-request"));
  } else if (action==="permit-plan" && page==="plans" && sinceDev10()) {
    const p=plans.find(item=>item.id===value);
    if (!p || !p.expires || p.state!=="APPROVED" || p.continuation || p.review_blocker) {
      throw new LocalError("APPROVAL_REQUIRED");
    }
    const expiry=p.expires;
    await decidePlan(p,async()=>{
      if (p.review && p.review.status!=="APPROVED") throw new LocalError("APPROVAL_REQUIRED");
      if (!await permitReview(p,projects)) return;
      const target=planTarget(p);
      const {grant}=await control("grant",{request:once(),project:p.project,role:"submit",
        seconds:300,...target,approved_until:expiry});
      if (!validGrant(grant) || grant.role!=="submit" || grant.project!==p.project ||
          grant.permit.plan!==p.id || grant.permit.digest!==p.digest || grant.permit.approved_until!==expiry ||
          (target.revision!==undefined && grant.permit.approval!==target.revision)) throw new LocalError("GRANT_CHANGED");
      written("已签发单计划授权 · "+short(grant.id));
      chooseScope(p.project);
      await go("agents");
    });
  } else if (action==="inspect-plan" || action==="clone") {
    const plan=plans.find(p=>p.id===value);
    if (!plan) throw new LocalError("UNKNOWN_PLAN");
    if (action==="inspect-plan") await decidePlan(plan,()=>inspect(plan));
    else {
      seed={project:plan.project,seeds:plan.seeds,rates:plan.rates,epochs:plan.epochs,
        priority:plan.priority,...(plan.after?{after:plan.after}:{})};
      await go("new");
    }
  } else if (action==="continue-task" && trace?.task.id===value && page==="task") {
    const settings=await continueDraft(projects,trace);
    if (!settings) return;
    const {plan}=await control("continuation",{...settings,request:once()});
    written("已保存续训草稿 · "+short(plan.id));
    chooseScope(plan.project);
    await go("plans");
  } else if (action==="clone-task" || action==="depend") {
    if (page!=="task" || !trace) return;
    const t=trace.task;
    seed={project:t.project,seeds:[t.seed],rates:[t.rate],epochs:t.epochs,priority:t.priority,
      ...(action==="depend"?{after:t.id}:{})};
    await go("new");
  } else if (action==="revoke" && page==="agents") {
    const g=grants.find(item=>item.id===value);
    const fragment=location.hash;
    if (!g || !await revokeReview(g,projects) || deferred || location.hash!==fragment) return;
    const {grant}=await control("revoke",{request:once(),grant:g.id});
    if (reportSharing() && (!validGrant(grant) || !grant.revoked || grant.id!==g.id ||
        grant.role!==g.role || grant.project!==g.project || grant.snapshot?.report!==g.snapshot?.report ||
        grant.snapshot?.sha256!==g.snapshot?.sha256 || !watch.same(grant.watch,g.watch) ||
        grant.search?.race!==g.search?.race || grant.search?.digest!==g.search?.digest ||
        (g.role==="race" && grant.expires!==g.expires))) {
      throw new LocalError("GRANT_CHANGED");
    }
    written("该授权已撤销");
    if (deferred || location.hash!==fragment) return;
    await load();
    if (reportSharing()) focusGrant(g.id);
  } else if (action==="diagnostics" && page==="settings" && archival()) {
    const receipt=await control("diagnostics",{});
    const d=receipt.diagnostics;
    if (d.format!=="local-diagnostics-1" || d.build!==health.build ||
        (reportSharing() && (!Number.isSafeInteger(d.active_grants?.report) || d.active_grants.report<0)) ||
        (watch.supported(health) && (!Number.isSafeInteger(d.active_grants?.watch) || d.active_grants.watch<0)) ||
        (racing.observing(health) && (!Number.isSafeInteger(d.active_grants?.race) || d.active_grants.race<0)) ||
        (grids.supported(health) && !grids.validCounts(d.storage)) ||
        d.schema!==health.schema || d.version!==health.version || !/^[a-f0-9]{64}$/.test(receipt.sha256)) {
      throw new LocalError("DIAGNOSTICS_CHANGED");
    }
    if (await diagnosticReview(receipt)) download("diagnostics-"+short(receipt.sha256,16),receipt);
  } else if (action==="pause" || action==="drain" || action==="resume" || action==="stop") {
    if (!await serviceReview(health,action)) return;
    await control(action,{request:once()});
    writing=false;
    if (action==="stop") locked("STOPPING");
    else await load();
  } else if (action==="schedule" && health.queue) {
    const task=page==="task"?trace?.task:tasks.find(item=>item.id===value);
    if (task?.id===value) await adjustSchedule(task);
  } else if (action==="cancel") {
    const t=page==="task"?trace?.task:tasks.find(item=>item.id===value);
    if (t?.id!==value || !await cancellation(t,projects)) return;
    const result=await control("cancel",{request:once(),task:t.id});
    written(result.task.state==="CANCELLED"?"控制器确认已取消":"已请求取消，请核对状态");
    await load();
  } else if (action==="follow") {
    if (tracking()) stopFollow();
    else followUntil=performance.now()+120000;
    await load();
    schedule();
    if (!filePage() && !tracking() && !health.counts.QUEUED && !health.counts.RUNNING) notice("暂无待跟踪任务");
  } else if (action==="clear-selection") {
    selected=[];
    comparisonError="";
    report=null;
    render(false);
  } else if (action==="unselect") {
    selected=selected.filter(t=>t.id!==value);
    await load();
  } else if (action==="compare-local") {
    await go("compare");
  } else if (action==="report-save" && page==="compare" && report && archival()) {
    await saveReport(selected.map(t=>t.id));
  } else if (action==="save-task" && trace?.task.id===value && page==="task" && archival()) {
    await saveReport([value]);
  } else if (action==="paired" && page==="report" && archive && !seriesKey && sinceDev10()) {
    const result=await pairAction(archive,value);
    if (result) download("paired-"+short(result.evidence,16),result);
  } else if (action==="screen" && page==="report" && archive && !seriesKey && screening.supported(health)) {
    if (value==="download") {
      const result=screening.result(archive);
      download("screening-"+short(result.evidence,16),result);
    } else if (value==="draft") {
      const plan=await screening.create(archive,projects,once);
      if (!plan) return;
      written("已创建独立复验草稿 · "+short(plan.id));
      await openExactPlan(plan,"REVIEW_DAMAGED");
    } else if (value==="seeds") byId("screen-seeds").focus();
  } else if (action==="report-export" && page==="report" && archive?.report.id===value) {
    await exportReport(archive.report);
  } else if (action==="export-trace" && trace && page==="task") {
    download("task-"+trace.task.id,{format:"local-trace-1",at:health.at,build:health.build,...trace});
  } else if (action==="export-csv" && trace && page==="task") {
    const keys=/** @type {(keyof LocalPoint)[]} */(["epoch","samples","lr","loss","val_loss","accuracy","f1","uar"]);
    const lines=trace.points.map(point=>keys.map(key=>{
      if (!Number.isFinite(point[key])) throw new LocalError("METRICS_CHANGED");
      return String(point[key]);
    }).join(","));
    const csv=[keys.join(","),...lines,""].join("\r\n");
    save("task-"+trace.task.id+".csv",new Blob([csv],{type:"text/csv;charset=utf-8"}));
  } else if (action==="export-report" && report && page==="compare") {
    download("report-"+short(report.evidence,16),{at:health.at,build:health.build,report,
      tasks:selected.map(t=>({id:t.id,run:t.run,attempt:t.attempt}))});
  }
}

/** @param {string} name @param {object} object */
function download(name,object) {
  save(name+".json",new Blob([JSON.stringify(object,null,2)+"\n"],{type:"application/json"}));
}

/** @param {string} filename @param {Blob} contents */
function save(filename,contents) {
  const url=URL.createObjectURL(contents);
  const anchor=document.createElement("a");
  anchor.download=filename==="measurements.jsonl" || filename==="provenance.json"?filename:"labmoor-"+filename;
  anchor.href=url;
  anchor.click();
  window.setTimeout(()=>URL.revokeObjectURL(url),30000);
}

/** @param {boolean} show */
function menuOpen(show) {
  document.body.classList.toggle("menu-open",show);
  byId("menu-open").setAttribute("aria-expanded",String(show));
  if (show) shell.querySelector("nav [aria-current='page']")?.closest("a")?.focus();
  else byId("menu-open").focus();
}

/** @param {HTMLInputElement} box */
function selectTask(box) {
  const task=tasks.find(t=>t.id===box.value);
  if (!task) return;
  if (!box.checked) selected=selected.filter(t=>t.id!==task.id);
  else if (selected.length>=maxSelection || selected.some(t=>t.project!==task.project)) {
    box.checked=false;
    notice(selected.length>=maxSelection?"最多选择 16 项任务":"请先清空原项目的选择，再比较其他项目");
  } else selected=[...selected,task];
  mount(byId("basket"),basket(selected,tasks));
}

document.addEventListener("click",event=>{
  const el=event.target;
  if (!(el instanceof Element)) return;
  if (el.closest(".skip")) {
    event.preventDefault();
    document.getElementById("main")?.focus();
    return;
  }
  if (el.closest("a[href]")) {
    if (document.body.classList.contains("menu-open")) menuOpen(false);
    return;
  }
  const point=el.closest("[data-sample]");
  const comparison=el.closest("[data-align-point]");
  if (comparison && !busy && !stale && page==="alignment") {
    align.mark(Number(comparison.getAttribute("data-align-point")));
    return;
  }
  const marker=el.closest("[data-series-point]");
  if (marker && !busy && !stale && page==="measurement") {
    void perform(()=>files.point(Number(marker.getAttribute("data-series-point"))));
    return;
  }
  if (point && !busy && !stale) {
    const row=visiblePoints()?.[Number(point.getAttribute("data-sample"))];
    if (row) void sample(row);
    return;
  }
  const target=el.closest("button[data-action]");
  if (!(target instanceof HTMLButtonElement)) return;
  const {action="",value=""}=target.dataset;
  if (action==="series-halt" && busy && page==="measurement") {files.halt(false);return;}
  if (action==="preview-close" && busy && page==="filepreview") {preflight.close();return;}
  if (action==="copy") {void copy(value);return;}
  if (action==="menu") {menuOpen(!document.body.classList.contains("menu-open"));return;}
  if (action==="theme") {
    const root=document.documentElement;
    root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
    for (const item of shell.querySelectorAll('[data-action="theme"]')) {
      item.textContent=root.dataset.theme==="dark"?"浅色":"深色";
    }
    return;
  }
  if (action==="zone" && !busy && !stale) {
    toggleZone();
    if (filePage() || racePage() || ["new","grid","projects","agents","watch"].includes(page) ||
        (page==="report" && reportSharing() && !seriesKey)) {
      target.textContent=zone();
      for (const node of shell.querySelectorAll("time")) {
        node.textContent=stamp(node.dateTime,node.textContent?.length===19);
      }
      byId("as-of").textContent="读取于 "+stamp(health.at,true).slice(11);
      for (const node of shell.querySelectorAll("[data-zone]")) node.textContent=zone();
    } else render(false);
    return;
  }
  void perform(()=>act(action,value));
});

shell.addEventListener("submit",event=>{
  event.preventDefault();
  const form=event.target;
  if (form instanceof HTMLFormElement) void perform(()=>submit(form));
});

shell.addEventListener("input",event=>{
  const field=event.target;
  if (page==="filepreview" && !stale) preflight.edit(field);
  if (!(field instanceof HTMLInputElement || field instanceof HTMLSelectElement)) return;
  if (field.form?.id==="local-grid") {
    if (page==="grid") grids.update(field.form);
    else mount(byId("grid-summary"),gridSummary(field.form,projects));
  }
  if (field.form?.id==="screen-form") screening.clear();
  if (grouped() && !stale) cohort.edit(field);
  if (page==="races" && !stale && field.form?.id==="race-form") racing.edit(field.form);
  if (page==="watch" && !stale && (field.form?.id==="watch-target" || field.form?.id==="watch-share")) {
    watch.edit(field.form);
  }
  if (field.name==="role") byId("role-help").textContent=roleHelp(field.value,hasReviews(health));
});

shell.addEventListener("change",event=>{
  const field=event.target;
  if (page==="filepreview") {
    if (!stale) preflight.edit(field);
    return;
  }
  if (page==="races" && field instanceof HTMLSelectElement && field.id==="race-project") {
    if (stale || writing) { field.value=scope;return; }
    racing.clear();
    chooseScope(field.value);
    location.hash=scope?"races/"+scope:"races";
    return;
  }
  if (page==="races" && (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) &&
      field.form?.id==="race-form") {
    if (!stale) racing.edit(field.form);
    return;
  }
  if (grouped() && (field instanceof HTMLInputElement || field instanceof HTMLSelectElement)) {
    if (!stale) cohort.edit(field);
    return;
  }
  if (page==="grid" && field instanceof HTMLSelectElement && field.id==="grid-version" && grids.supported(health)) {
    const version=Number(field.value);
    field.value=String(gridVersion);
    if (!busy && !stale) void perform(()=>selectVersion(version));
  } else if (page==="alignment" && field instanceof HTMLSelectElement && hasAlignment(health)) {
    if (!busy && !stale) void perform(()=>align.change(field));
    else align.restore(field);
  } else if (filePage() && hasFiles(health) && (field instanceof HTMLInputElement || field instanceof HTMLSelectElement)) {
    if (!busy && !stale) void perform(()=>files.change(field,hasAlignment(health)));
    else files.restore(field);
  } else if (field instanceof HTMLSelectElement && field.id==="local-project") {
    if (busy) {field.value=scope;return;}
    chooseScope(field.value);
    void perform(()=>load());
  } else if (field instanceof HTMLSelectElement && field.id==="review-state" && page==="plans" && hasReviews(health)) {
    if (busy || stale || (field.value && !isReviewState(field.value))) {field.value=reviewState;return;}
    reviewState=isReviewState(field.value)?field.value:"";
    cursors=[0];
    void perform(()=>load());
  } else if (field instanceof HTMLSelectElement && field.id==="task-state") {
    if (busy) {field.value=taskState;return;}
    taskState=/** @type {typeof taskState} */(field.value);
    cursors=[0];
    void perform(()=>load());
  } else if (field instanceof HTMLSelectElement && field.closest("#local-paired") &&
      page==="report" && archive && !seriesKey && sinceDev10()) {
    pairFilter(archive,field,busy || stale);
  } else if (field instanceof HTMLInputElement && field.name==="compare-local") {
    if (busy) {field.checked=selected.some(t=>t.id===field.value);return;}
    selectTask(field);
  }
  else if (field instanceof HTMLInputElement && field.id==="milestones") {
    if (busy) {field.checked=milestones;return;}
    milestones=field.checked;
    cursors=[0];
    void perform(()=>load());
  }
});

window.addEventListener("hashchange",()=>{
  if (!connected) return;
  if (page==="filepreview") preflight.clear();
  if (grouped()) cohort.clear();
  if (racePage()) racing.clear();
  files.halt(true);
  stopFollow();
  if (modal.open) modal.close("close");
  if (busy) {deferred=true;return;}
  void perform(()=>load(true));
});

document.addEventListener("keydown",event=>{
  if (event.key==="Escape" && document.body.classList.contains("menu-open")) menuOpen(false);
  if (!connected || busy || modal.open || event.metaKey || event.altKey || event.ctrlKey || event.isComposing) return;
  const el=event.target;
  if (el instanceof SVGElement && el.id==="align-plot" && !stale && page==="alignment" &&
      ["ArrowLeft","ArrowRight","Home","End","Enter"," "].includes(event.key)) {
    event.preventDefault();
    void perform(()=>align.key(event.key));
    return;
  }
  if (el instanceof SVGElement && el.hasAttribute("data-series-point") && !stale && page==="measurement" &&
      ["ArrowLeft","ArrowRight","Home","End","Enter"," "].includes(event.key)) {
    event.preventDefault();
    void perform(()=>files.key(event.key,Number(el.getAttribute("data-series-point"))));
    return;
  }
  if (el instanceof SVGElement && el.hasAttribute("data-sample") && !stale &&
    (event.key==="Enter" || event.key===" ")) {
    event.preventDefault();
    const row=visiblePoints()?.[Number(el.getAttribute("data-sample"))];
    if (row) void sample(row);
    return;
  }
  if (el instanceof HTMLElement && el.matches("input,textarea,select,[contenteditable]")) return;
  if (event.key==="g") void perform(()=>go("home"));
  if (event.key==="n" && page!=="new") void perform(()=>go("new"));
});

window.addEventListener("pagehide",()=>{stopFollow();files.halt(true);preflight.clear();});
document.addEventListener("visibilitychange",()=>{
  if (page==="filepreview" && document.hidden) preflight.interrupt();
  if (document.visibilityState!=="visible") files.halt(true);
  if (!connected || !trackable()) return;
  if (document.visibilityState!=="visible") stopFollow();
  else if (!busy && !modal.open) void perform(()=>load());
});

void perform(async()=>{
  await pair();
  connected=true;
  await load(true);
});
